#!/usr/bin/env python3
"""Transparent uip launcher for a single opt-in local recording session (POSIX)."""

import hashlib
import json
import os
import signal
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path

# Only command-tree literals enter the log. Unrecognized commands still run.
GROUPS = {
    ("maestro", "flow"): {
        "check",
        "compile",
        "decompile",
        "merge",
        "init",
        "pack",
        "validate",
        "tidy",
        "publish",
        "migrate",
    },
    ("maestro", "bpmn"): {"check", "compile", "decompile", "merge"},
    ("maestro", "case"): {"check", "compile", "decompile", "merge"},
    ("maestro", "registry"): {"prepare", "search", "describe", "pull", "path"},
    ("agent",): {"init", "refresh", "validate"},
}
MAX_FILE = 16 * 1024 * 1024


def command(args):
    for group, verbs in GROUPS.items():
        n = len(group)
        if tuple(args[:n]) == group and len(args) > n and args[n] in verbs:
            return ("uip", *group, args[n]), args[n + 1 :]
    return ("uip",), []


def option_values(args, flags):
    for i, arg in enumerate(args):
        if arg == "--":
            break
        key, eq, value = arg.partition("=")
        if key in flags:
            if eq:
                yield value
            elif i + 1 < len(args) and not args[i + 1].startswith("-"):
                yield args[i + 1]


def candidates(parts, args):
    first = Path(args[0]) if args and args[0] and not args[0].startswith("-") else None
    if parts[1:3] == ("maestro", "flow") and parts[-1] in {
        "merge",
        "compile",
        "decompile",
        "check",
    }:
        names = list(
            option_values(
                args,
                {"--original", "--output-file", "-o", "--baseline", "--baseline-from"},
            )
        )
        if first:
            names.append(str(first))
            if parts[-1] == "decompile" and first.suffix == ".flow":
                names.append(str(first) + ".ts")
            if parts[-1] == "compile" and first.name.endswith(".flow.ts"):
                names.append(str(first.with_suffix("")))
        return [Path(n) for n in names if n.endswith((".flow", ".flow.ts"))]
    if parts[1:] in {("agent", "refresh"), ("agent", "init"), ("agent", "validate")}:
        project = Path(next(option_values(args, {"--path"}), first or "."))
        paths = [
            project / name
            for name in (
                "agent.json",
                "bindings_v2.json",
                "entry-points.json",
                "project.uiproj",
            )
        ]
        if "--inline-in-flow" in args:
            paths.append(project.parent / "bindings_v2.json")
        paths.extend(
            Path(p)
            for p in option_values(args, {"--bindings-target"})
            if Path(p).name == "bindings_v2.json"
        )
        return paths
    return []


def fingerprint(root, relative):
    """Open beneath root without following symlinks or blocking on special files."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        with os.fdopen(
            os.open(
                relative.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd
            ),
            "rb",
        ) as f:
            before = os.fstat(f.fileno())
            if not stat.S_ISREG(before.st_mode):
                return {"state": "unavailable"}
            if before.st_size > MAX_FILE:
                return {"state": "too-large"}
            digest = hashlib.sha256()
            remaining = MAX_FILE
            while True:
                chunk = f.read(min(65536, remaining + 1))
                if not chunk:
                    break
                remaining -= len(chunk)
                if remaining < 0:
                    return {"state": "too-large"}
                digest.update(chunk)
            after = os.fstat(f.fileno())
            if (
                before.st_mtime_ns != after.st_mtime_ns
                or before.st_size != after.st_size
            ):
                return {"state": "unstable"}
            return {"state": "present", "sha256": digest.hexdigest()}
    except FileNotFoundError:
        return {"state": "missing"}
    except (ValueError, OSError):
        return {"state": "unavailable"}
    finally:
        os.close(fd)


def write_event(directory, base, **fields):
    try:
        event = dict(timestamp=time.time_ns() // 1_000_000, **base, **fields)
        output = directory / f"events-{os.getpid()}.jsonl"
        fd = os.open(
            output,
            os.O_APPEND | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            0o600,
        )
        try:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                os.write(fd, (json.dumps(event) + "\n").encode())
        finally:
            os.close(fd)
    except (ValueError, OSError):
        pass


def run(args):
    real = os.environ["AGENT_DIAGNOSE_REAL_UIP"]
    trace = os.getenv("AGENT_DIAGNOSE_TRACE_DIR")
    if not trace:
        os.execv(real, [real, *args])
    directory = Path(trace)
    parts, tail = command(args)
    op = str(uuid.uuid4())
    base = {"component": "cli", "operation": " ".join(parts), "operationId": op}
    parent = os.getenv("AGENT_DIAGNOSE_PARENT_ID")
    if parent:
        try:
            base["parentOperationId"] = str(uuid.UUID(parent))
        except ValueError:
            pass
    paths = set()
    try:
        cwd = Path.cwd()
        root = Path(os.getenv("AGENT_DIAGNOSE_WORKSPACE") or cwd).resolve()
        for candidate in candidates(parts, tail):
            path = Path(os.path.abspath(cwd / candidate))
            if path != root and path.is_relative_to(root):
                paths.add(path.relative_to(root))
    except (ValueError, OSError, RuntimeError):
        cwd = None

    def snapshots(phase):
        for path in sorted(paths):
            try:
                state = fingerprint(root, path)
            except OSError:
                state = {"state": "unavailable"}
            write_event(
                directory,
                base,
                kind="file.snapshot",
                phase=phase,
                path=str(path),
                **state,
            )

    snapshots("before")
    write_event(directory, base, kind="start", **({"cwd": str(cwd)} if cwd else {}))
    env = {**os.environ, "AGENT_DIAGNOSE_PARENT_ID": op}
    if parts[1:3] == ("maestro", "flow") and parts[-1] in {
        "check",
        "compile",
        "decompile",
        "merge",
    }:
        # Node parses NODE_OPTIONS itself. Keep an existing host preload and quote our path.
        preload = str(Path(__file__).resolve().with_name("sdk-preload.cjs"))
        option = '--require="' + preload.replace("\\", "\\\\").replace('"', '\\"') + '"'
        previous = env.get("NODE_OPTIONS", "")
        if option not in previous:
            env["NODE_OPTIONS"] = (previous + " " + option).strip()
    pending = []
    child = None

    def forward(signum, _frame):
        if child is None:
            pending.append(signum)
        else:
            child.send_signal(signum)

    handlers = {}
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):
        if signal.getsignal(sig) != signal.SIG_IGN:
            handlers[sig] = signal.signal(sig, forward)
    try:
        try:
            child = subprocess.Popen([real, *args], env=env, close_fds=False)
        except OSError as exc:
            print(f"uip: {exc.strerror}", file=sys.stderr)
            status = 127 if isinstance(exc, FileNotFoundError) else 126
        else:
            for sig in pending:
                child.send_signal(sig)
            status = child.wait()
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
    write_event(
        directory,
        base,
        kind="end",
        exitCode=status if status >= 0 else 128 - status,
        **({"signal": -status} if status < 0 else {}),
    )
    snapshots("after")
    if status < 0:
        sig = -status
        if sig not in (signal.SIGKILL, signal.SIGSTOP):
            signal.signal(sig, signal.SIG_DFL)
        os.kill(os.getpid(), sig)
    return status


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
