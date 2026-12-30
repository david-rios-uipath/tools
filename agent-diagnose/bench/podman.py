"""Podman calls: machine, images, sign-in, one run. Every function takes `run` so tests can fake it."""

import json
import secrets
import re
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from bench.sides import GITHUB, Side, github_build, github_token, image_tag

MACHINE = "agent-bench"
CONTAINER = Path(__file__).resolve().parent / "container"
CONFIG = Path(os.environ.get("AGENT_BENCH_CONFIG", Path.home() / ".config/agent-bench"))
RUN_FLAGS = [
    "--init", "--shm-size=1g",
    "--sysctl", "net.ipv6.conf.all.disable_ipv6=1",
    "--sysctl", "net.ipv6.conf.default.disable_ipv6=1",
]
COOKIE = ".AspNetCore.Identity.Application"
FRESH_S = 2 * 3600
MIN_DISK = 18 * 2**30  # A 20 GiB VM disk gives about 19.4 GiB of filesystem.
_sign_in_lock = threading.Lock()


def _ok(result, what):
    if result.returncode:
        raise RuntimeError(f"{what} failed: {(result.stderr or result.stdout or '').strip()[:400]}")
    return result


def ensure_machine(run=subprocess.run):
    listed = run(["podman", "machine", "ls", "--format", "json"], capture_output=True, text=True)
    machines = {m["Name"].rstrip("*"): m for m in json.loads(listed.stdout or "[]")}
    if MACHINE not in machines:
        raise RuntimeError(
            f"Podman machine {MACHINE} does not exist. Create it with: "
            f'podman machine init {MACHINE} --cpus 8 --memory 16384 --disk-size 20 -v ""'
        )
    if not machines[MACHINE].get("Running"):
        _ok(run(["podman", "machine", "start", MACHINE], capture_output=True, text=True), "Starting the Podman machine")
    # The filesystem, not the VM disk: `machine set --disk-size` alone leaves the filesystem small.
    info = run(["podman", "info", "--format", "{{.Store.GraphRootAllocated}}"], capture_output=True, text=True)
    size = int(info.stdout.strip() or 0)
    if size and size < MIN_DISK:
        raise RuntimeError(
            f"Podman machine {MACHINE} has {size / 2**30:.0f} GiB of disk; builds need 20. Grow it with: "
            f"podman machine stop {MACHINE} && podman machine set --disk-size 20 {MACHINE} && "
            f"podman machine start {MACHINE}, then inside it (podman machine ssh {MACHINE}): "
            '`echo ", +" | sudo sfdisk --no-reread -N 4 /dev/vda`, restart the machine, '
            "then `sudo xfs_growfs /var`"
        )


def build_image(side: Side, log: Path, run=subprocess.run):
    tag = image_tag(side)
    if run(["podman", "image", "exists", tag], capture_output=True).returncode == 0:
        return tag
    dev = github_build(side.cli)
    args = {"UIP": side.cli, "SKILLS": side.skills or "", "SDK": side.sdk, "CLAUDE": side.claude,
            "UIP_REGISTRY": GITHUB if dev else ""}
    log.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        # A secret, not a build arg, so the token stays out of the image and its history.
        npmrc = Path(tmp) / "npmrc"
        npmrc.write_text(github_npmrc() if dev else "")
        # Podman stages the secret in the build context; a temp copy keeps it out of the repo if the build crashes.
        context = Path(tmp) / "context"
        shutil.copytree(CONTAINER, context, ignore=shutil.ignore_patterns("podman-build-secret-*"))
        argv = ["podman", "build", "--jobs", "4", "-t", tag, "--secret", f"id=npmrc,src={npmrc}"]
        for key, value in args.items():
            argv += ["--build-arg", f"{key}={value}"]
        with log.open("w") as stream:
            result = run(argv + [str(context)], stdout=stream, stderr=subprocess.STDOUT, text=True)
    if result.returncode:
        raise RuntimeError(f"Building the image for CLI {side.cli} failed. See {log}")
    return tag


def github_npmrc():
    found = github_token()
    if not found:
        raise RuntimeError("Dev CLI builds come from GitHub Packages. Sign in with: gh auth login --scopes read:packages")
    return f"//npm.pkg.github.com/:_authToken={found}\n"


def resolved_versions(tag, run=subprocess.run):
    out = _ok(run(["podman", "run", "--rm", tag, "cat", "/opt/versions.json"], capture_output=True, text=True), "Reading versions")
    return json.loads(out.stdout)


# Tokens uip or the browser mint inside the container, which the host never sees.
TOKEN_PATTERNS = re.compile(
    r"eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]*|(?i:bearer)\s+[\w.~+/-]{20,}=*"
    r"|(?:refresh|access|id)_token\\*[\"']\s*:\s*\\*[\"'][^\"'\\]+\\*[\"']"  # also JSON inside JSON strings
    r"|(?i:UIPATH_(?:REFRESH|ACCESS)_TOKEN)\s*[=:]\s*\S+")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def redact(text, secrets):
    for secret in secrets:
        if secret:
            # Transcripts are JSON, so a secret may appear escaped.
            for form in {secret, json.dumps(secret)[1:-1]}:
                text = text.replace(form, "[redacted]")
    return TOKEN_PATTERNS.sub("[redacted]", text)


def _strings(value):
    """Every string in a value, including ones inside JSON-encoded strings (auth0 keeps its tokens that way)."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    if not isinstance(value, str):
        return []
    try:
        inner = json.loads(value)
    except ValueError:
        return [value]
    return [value, *_strings(inner)] if isinstance(inner, (dict, list)) else [value]


def _auth_secrets():
    """Cookie and localStorage values from the alpha sign-in, plus the e2e password: all of them reach the container."""
    try:
        auth = json.loads((CONFIG / "alpha-auth.json").read_text())
    except (OSError, ValueError):
        auth = {}
    values = [c.get("value") for c in auth.get("cookies", [])]
    # flow: entries are the portal's flag cache: masking them would hide flag values in the Flags tab.
    values += [i.get("value") for o in auth.get("origins", []) for i in o.get("localStorage", [])
               if not str(i.get("name", "")).startswith(("flow:", "flow-portal."))]
    # Short values ("true") and plain ids would mangle the logs without hiding anything.
    found = [s for s in _strings(values) if len(s) >= 20 and not UUID.fullmatch(s)]
    try:
        found.append(_password())
    except RuntimeError:
        pass
    return found


def _drop_links(folder):
    """Copied-out files come from the agent's container: remove links and special files before any host read."""
    for path in sorted(Path(folder).rglob("*"), reverse=True):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            path.unlink()


def _token():
    path = CONFIG / "claude-token"
    if not path.exists():
        raise RuntimeError(f"No Claude token at {path}. Create one with `claude setup-token` and save it there.")
    return path.read_text().strip()


ALIASES = [{"value": m, "label": m} for m in ("opus", "fable", "sonnet", "haiku")]
INITIALIZE = json.dumps({"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}}) + "\n"


def claude_models(run=subprocess.run):
    """The models Claude Code offers the bench token, as [{value, label}]. Aliases alone when it can't say."""
    try:
        # The start-up handshake of Claude Code's stream mode lists them; no prompt is sent, so it costs nothing.
        done = run(["claude", "-p", "--setting-sources", "", "--no-session-persistence", "--verbose",
                    "--input-format", "stream-json", "--output-format", "stream-json"],
                   input=INITIALIZE, capture_output=True, text=True, timeout=30, cwd=tempfile.gettempdir(),
                   env={**os.environ, "CLAUDE_CODE_OAUTH_TOKEN": _token()})
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return ALIASES
    for line in (done.stdout or "").splitlines():
        try:
            row = json.loads(line)
            listed = row["response"]["response"]["models"] if row.get("type") == "control_response" else None
        except (ValueError, KeyError, TypeError):
            continue
        models = [{"value": m["value"], "label": f"{m.get('displayName') or m['value']} · {m['value']}"}
                  for m in listed or [] if isinstance(m, dict) and re.fullmatch(r"[\w.-]+", str(m.get("value") or ""))
                  and m["value"] != "default"]
        if models:
            return models
    return ALIASES


def _password():
    env = Path(os.environ.get("AGENT_BENCH_ENV_FILE", Path.home() / "code/flow-workbench2/.env")).expanduser()
    for line in env.read_text().splitlines() if env.exists() else []:
        key, _, value = line.partition("=")
        if key.strip() == "PLAYWRIGHT_PASSWORD":
            return value.strip().strip("'\"")
    raise RuntimeError(f"PLAYWRIGHT_PASSWORD not found in {env}. Set AGENT_BENCH_ENV_FILE to the e2e env file.")


def _session_fresh():
    path = CONFIG / "alpha-auth.json"
    try:
        cookies = json.loads(path.read_text()).get("cookies", [])
    except (OSError, ValueError):
        return False
    return any(c.get("name") == COOKIE and c.get("expires", 0) - time.time() >= FRESH_S for c in cookies)


def _copy_in(name, files, run):
    """files: {container path: host path}. Copied as world-readable temp copies, so the container user can read them."""
    with tempfile.TemporaryDirectory() as scratch:
        for target, source in files.items():
            temp = Path(scratch) / Path(target).name
            if Path(source).is_dir():
                shutil.copytree(source, temp)
            else:
                shutil.copy(source, temp)
                temp.chmod(0o755 if os.access(source, os.X_OK) else 0o644)
            _ok(run(["podman", "cp", str(temp), f"{name}:{target}"], capture_output=True, text=True), f"Copying {target}")


def _empty_out(name, run):
    with tempfile.TemporaryDirectory() as scratch:
        Path(scratch).chmod(0o777)
        _ok(run(["podman", "cp", scratch, f"{name}:/out"], capture_output=True, text=True), "Preparing /out")


def sign_in(tag, run=subprocess.run):
    with _sign_in_lock:
        if _session_fresh():
            return
        password, email = _password(), os.environ.get("E2E_EMAIL", "uip-experiences-tester@outlook.com")
        name = f"ab-signin-{os.getpid()}"
        env = {**os.environ, "PLAYWRIGHT_PASSWORD": password, "E2E_EMAIL": email}
        try:
            _ok(run(["podman", "create", "--name", name, *RUN_FLAGS, "-e", "PLAYWRIGHT_PASSWORD", "-e", "E2E_EMAIL",
                     tag, "node", "/tmp/signin.js"], capture_output=True, text=True, env=env), "Creating the sign-in container")
            _copy_in(name, {"/tmp/signin.js": CONTAINER / "signin.js"}, run)
            _empty_out(name, run)
            run(["podman", "start", "-a", name], capture_output=True, text=True, timeout=180)
            with tempfile.TemporaryDirectory() as scratch:
                run(["podman", "cp", f"{name}:/out/auth.json", scratch], capture_output=True, text=True)
                _drop_links(scratch)
                saved = Path(scratch) / "auth.json"
                if not saved.exists():
                    raise RuntimeError("Signing the test account in failed: no session was saved.")
                target = CONFIG / "alpha-auth.json"
                shutil.copy(saved, target)
                target.chmod(0o600)
        finally:
            run(["podman", "rm", "-f", name], capture_output=True, text=True)
        if not _session_fresh():
            raise RuntimeError("Signing the test account in failed: the saved session is not signed in.")


WEBM_MAGIC = b"\x1a\x45\xdf\xa3"


def make_seekable(video: Path, run=subprocess.run):
    """Playwright's recordings have no seek index; copy the streams into a file that has one."""
    fixed = video.with_name("seekable.webm")
    # The file comes from the agent's container: only hand ffmpeg a WebM, read as one, from a local file.
    try:
        with video.open("rb") as f:
            if f.read(4) != WEBM_MAGIC:
                return
        done = run(["ffmpeg", "-y", "-loglevel", "error", "-protocol_whitelist", "file", "-f", "matroska",
                    "-i", str(video), "-c", "copy", str(fixed)],
                   capture_output=True, text=True, timeout=120)
        if done.returncode == 0 and fixed.is_file():
            fixed.replace(video)
    except (OSError, subprocess.TimeoutExpired):
        pass  # no ffmpeg: the video still plays, it just can't seek
    fixed.unlink(missing_ok=True)


def run_one(tag, prompt, model, timeout_s, out: Path, name, run=subprocess.run):
    token = _token()
    secrets = [token, *_auth_secrets()]
    env = {**os.environ, "CLAUDE_CODE_OAUTH_TOKEN": token, "MODEL": model, "TIMEOUT_S": str(timeout_s)}
    result = {"status": "failed", "reason": None}
    try:
        _ok(run(["podman", "create", "--name", name, *RUN_FLAGS,
                 "-e", "CLAUDE_CODE_OAUTH_TOKEN", "-e", "DISABLE_AUTOUPDATER=1", "-e", "MODEL", "-e", "TIMEOUT_S",
                 tag, "node", "/tmp/run.js"], capture_output=True, text=True, env=env), "Creating the run container")
        with tempfile.TemporaryDirectory() as scratch:
            prompt_file = Path(scratch) / "prompt.txt"
            prompt_file.write_text(prompt)
            shim = Path(scratch) / "shim"
            shim.mkdir()
            shutil.copy(CONTAINER / "claude-shim", shim / "claude")
            (shim / "claude").chmod(0o755)
            _copy_in(name, {
                "/tmp/auth.json": CONFIG / "alpha-auth.json",
                "/tmp/prompt.txt": prompt_file,
                "/tmp/run.js": CONTAINER / "run.js",
                "/tmp/uip-login.js": CONTAINER / "uip-login.js",
                "/tmp/shim": shim,
            }, run)
        _empty_out(name, run)
        with (out / "run.log").open("w") as log:
            run(["podman", "start", "-a", name], stdout=log, stderr=subprocess.STDOUT, text=True, timeout=timeout_s + 120)
        result["status"] = "ok"
    except subprocess.TimeoutExpired:
        result["reason"] = "The run went past its time limit."
    except RuntimeError as exc:
        result["reason"] = str(exc)
    finally:
        run(["podman", "cp", f"{name}:/out/.", str(out)], capture_output=True, text=True)
        _drop_links(out)
        with tempfile.TemporaryDirectory() as scratch:
            run(["podman", "cp", f"{name}:/home/node/.claude/projects", scratch], capture_output=True, text=True)
            _drop_links(scratch)
            found = sorted(Path(scratch).glob("projects/*/*.jsonl"))
            if found:
                (out / "transcript.jsonl").unlink(missing_ok=True)
                shutil.copy(found[0], out / "transcript.jsonl", follow_symlinks=False)
        run(["podman", "rm", "-f", name], capture_output=True, text=True)
    for path in out.iterdir():
        if path.suffix in (".txt", ".log", ".err", ".json", ".jsonl"):
            if not path.is_file():
                shutil.rmtree(path, ignore_errors=True)
                continue
            try:
                text = path.read_text(errors="replace")
                cleaned = redact(text, secrets)
                if cleaned != text:
                    path.write_text(cleaned)
            except OSError:
                try:
                    path.unlink(missing_ok=True)  # a file that can't be cleaned is not kept
                except OSError:
                    pass
    if (out / "video.webm").is_file():
        make_seekable(out / "video.webm")
    try:
        events = json.loads((out / "events.json").read_text())
    except (OSError, ValueError):
        events = {}
    if result["status"] == "ok" and events.get("error"):
        result.update(status="failed", reason=events["error"])
    return {**events, **result}


def copy_live(name, folder, run=subprocess.run):
    """Copies the latest live screenshot out of a running container (runs share no folders with the Mac)."""
    folder = Path(folder)
    with tempfile.TemporaryDirectory() as scratch:
        run(["podman", "cp", f"{name}:/out/live.png", scratch], capture_output=True, text=True, timeout=15)
        _drop_links(scratch)
        shot = Path(scratch) / "live.png"
        if shot.is_file():
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "live.png").unlink(missing_ok=True)
            shutil.copy(shot, folder / "live.png", follow_symlinks=False)


UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def delete_automations(tag, solution_ids, run=subprocess.run):
    """Deletes exactly these solutions in the test account. Returns id -> deleted."""
    if not all(UUID.match(i) for i in solution_ids):
        raise ValueError("Only solution IDs can be deleted.")
    name = f"ab-delete-{secrets.token_hex(4)}"
    env = {**os.environ, "DELETE_IDS": json.dumps(solution_ids)}
    try:
        _ok(run(["podman", "create", "--name", name, *RUN_FLAGS, "-e", "DELETE_IDS", tag, "node", "/tmp/delete.js"],
                capture_output=True, text=True, env=env), "Creating the delete container")
        _copy_in(name, {"/tmp/auth.json": CONFIG / "alpha-auth.json", "/tmp/delete.js": CONTAINER / "delete.js",
                        "/tmp/uip-login.js": CONTAINER / "uip-login.js"}, run)
        _empty_out(name, run)
        run(["podman", "start", "-a", name], capture_output=True, text=True, timeout=120 + 30 * len(solution_ids))
        with tempfile.TemporaryDirectory() as scratch:
            run(["podman", "cp", f"{name}:/out/deleted.json", scratch], capture_output=True, text=True, env=env)
            _drop_links(scratch)
            saved = Path(scratch) / "deleted.json"
            done = json.loads(saved.read_text()) if saved.exists() else {}
    finally:
        run(["podman", "rm", "-f", name], capture_output=True, text=True)
    return {i: done.get(i) is True for i in solution_ids}


def remove_containers(prefix="ab-", run=subprocess.run):
    listed = run(["podman", "ps", "-a", "--format", "{{.Names}}"], capture_output=True, text=True)
    for name in (listed.stdout or "").split():
        if name.startswith(prefix):
            run(["podman", "rm", "-f", name], capture_output=True, text=True)


def prune_images(keep, run=subprocess.run):
    listed = run(["podman", "images", "--format", "{{.Repository}}:{{.Tag}}"], capture_output=True, text=True)
    for tag in (listed.stdout or "").split():
        tag = tag.removeprefix("localhost/")
        if tag.startswith("agent-bench:") and tag not in keep:
            run(["podman", "rmi", tag], capture_output=True, text=True)
    # Layers left by failed builds and replaced tags.
    run(["podman", "image", "prune", "-f"], capture_output=True, text=True)
