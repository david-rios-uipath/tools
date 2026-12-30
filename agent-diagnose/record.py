"""Launch an existing local bridge on a private port with per-run tracing."""

import json
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def require(name):
    executable = shutil.which(name)
    if executable is None:
        raise ValueError(f"{name} must be installed on PATH")
    return os.path.abspath(executable)


def record(args, state):
    # Run the ordinary bridge in its own terminal environment; agent and CLI
    # executable lookup are scoped to the child process tree.
    if os.name != "posix":
        raise ValueError("Live recording requires macOS or Linux.")
    if not (ROOT / "node_modules/ws").exists():
        raise ValueError(
            f"Install the local relay dependency with bun install --frozen-lockfile --cwd {ROOT}"
        )
    uip, node = require("uip"), require("node")
    if not 1 <= args.port <= 65535:
        raise ValueError("The editor port must be in 1..65535")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        private = reservation.getsockname()[1]
    if private == args.port:
        raise ValueError(
            "The private port collided with the editor port. Retry recording."
        )
    directory = state / str(uuid.uuid4())
    directory.mkdir(mode=0o700, parents=True)
    with tempfile.TemporaryDirectory(prefix="agent-diagnose-bin-") as scratch:
        bin_dir = Path(scratch)
        (bin_dir / "uip").symlink_to(ROOT / "shim.py")
        env = dict(
            os.environ,
            AGENT_DIAGNOSE_REAL_UIP=uip,
            AGENT_DIAGNOSE_TRACE_DIR=str(directory),
            PATH=str(bin_dir) + os.pathsep + os.environ["PATH"],
        )
        for agent in ("claude", "codex"):
            exe = shutil.which(agent)
            if exe:
                env["AGENT_DIAGNOSE_REAL_" + agent.upper()] = os.path.abspath(exe)
                (bin_dir / agent).symlink_to(ROOT / "provider.py")
        command = [uip, "bridge", "connect", args.code, "--port", str(private)]
        if args.bench:
            env["AGENT_DIAGNOSE_BENCH"] = str(args.bench.expanduser().resolve(strict=True))
            args.agent = "claude"
        if args.agent:
            command.extend(["--agent", args.agent])
        relay = subprocess.Popen(
            [
                node,
                str(ROOT / "relay.mjs"),
                str(args.port),
                str(private),
                str(directory),
            ],
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        bridge = None
        previous_interrupt = signal.getsignal(signal.SIGINT)
        previous_term = signal.getsignal(signal.SIGTERM)

        def stop(_signal, _frame):
            raise SystemExit(143)

        signal.signal(signal.SIGTERM, stop)
        try:
            if (
                not select.select([relay.stdout], [], [], 10)[0]
                or relay.stdout.readline().strip() != "READY"
            ):
                raise ValueError("Could not start trace relay on the editor port.")
            print(f"Recording locally in {directory}", file=sys.stderr, flush=True)
            bridge = subprocess.Popen(command, env=env)
            # The foreground bridge and interactive agent handle terminal interrupts.
            signal.signal(signal.SIGINT, lambda *_: None)
            while bridge.poll() is None and relay.poll() is None:
                time.sleep(0.1)
            if bridge.returncode is None:
                raise RuntimeError("The relay exited during recording.")
            return bridge.returncode
        finally:
            for process in (bridge, relay):
                if process and process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            relay.stdout.close()
            with (directory / "events-launcher.jsonl").open("a") as stream:
                print(
                    json.dumps(
                        {
                            "kind": "bridge.stop",
                            "timestamp": time.time_ns() // 1_000_000,
                        }
                    ),
                    file=stream,
                )
            signal.signal(signal.SIGINT, previous_interrupt)
            signal.signal(signal.SIGTERM, previous_term)
