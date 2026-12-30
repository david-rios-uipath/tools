"""Local web server: a JSON API for comparisons and the built UI. Bound to 127.0.0.1 only."""

import hmac
import json
import mimetypes
import os
import re
import secrets
import threading
import time
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from bench.flags import side_flags
from bench.terminal import steps
from bench import compare, runner as default_runner, store
from bench import podman
from bench.podman import copy_live
from bench.sides import all_versions

DIST = Path(__file__).resolve().parent / "ui" / "dist"
FILES = {"video.webm": "video/webm", "final.png": "image/png", "live.png": "image/png",
         "agent.txt": "text/plain; charset=utf-8", "report.html": "text/html; charset=utf-8",
         "steps.json": "application/json"}
COMPARISON = r"(\d{8}-\d{6}-[0-9a-f]{4})"
ROUTES = {
    "comparison": re.compile(rf"^/api/comparisons/{COMPARISON}$"),
    "stop": re.compile(rf"^/api/comparisons/{COMPARISON}/stop$"),
    "delete": re.compile(rf"^/api/comparisons/{COMPARISON}/delete-automations$"),
    "file": re.compile(rf"^/files/{COMPARISON}/([a-z]+)-(\d{{1,2}})/([a-z]+\.[a-z]+)$"),
}
NO_UI = b"The UI is not built yet. Run: cd bench/ui && bun install --frozen-lockfile && bun run build"


def _cached(fn, seconds):
    cache = {}

    def wrapper():
        if not cache or time.time() - cache["at"] > seconds:
            cache.update(at=time.time(), value=fn())
        return cache["value"]
    return wrapper


def _summary(c):
    data = compare.report(c)
    changes = [v for v in data["headline"][0]["changes"].values() if v]
    return {k: c.get(k) for k in ("id", "created", "prompt", "status", "runs")} | {
        "completed": data["completed"], "headline_change": " / ".join(changes) or None}


def _build_tail(cid, sides):
    """The last line of each side's build log, so a long build shows it is moving."""
    tail = {}
    for side in sides:
        log = store.ROOT / cid / f"build-{side}.log"
        lines = [l for l in log.read_text(errors="replace").splitlines() if l.strip()] if log.is_file() else []
        tail[side] = lines[-1][:200] if lines else None
    return tail


def make_server(port, key, runner=default_runner, versions=_cached(all_versions, 600),
                models=_cached(podman.claude_models, 600)):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    # Cookies reach every localhost port, so the cookie holds a read-only token, never the key; it dies with the server.
    reader = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, body=b"", content_type="application/json", extra=()):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(status)
            for name, value in extra:
                self.send_header(name, value)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            # The UI sends the header; img, video and link requests carry the cookie it got from /api/session.
            if hmac.compare_digest(self.headers.get("X-Bench-Key", "").encode(), key.encode()):
                return True
            jar = SimpleCookie(self.headers.get("Cookie", ""))
            return "bench" in jar and hmac.compare_digest(jar["bench"].value.encode(), reader.encode())

        def allowed_host(self):
            actual = self.server.server_address[1]
            return self.headers.get("Host") in (hosts | {f"127.0.0.1:{actual}", f"localhost:{actual}"})

        def do_GET(self):
            if not self.allowed_host():
                return self.send(403, {"error": "Forbidden"})
            path = urlsplit(self.path).path
            if path.startswith(("/api/", "/files/")) and not self.authorized():
                return self.send(403, {"error": "Forbidden"})
            try:
                if path == "/api/versions":
                    return self.send(200, versions())
                if path == "/api/models":
                    return self.send(200, models())
                if path == "/api/comparisons":
                    return self.send(200, [_summary(c) for c in store.list_comparisons()])
                if m := ROUTES["comparison"].match(path):
                    c = store.load_comparison(m[1])
                    return self.send(200, {"comparison": c, "report": compare.report(c), "build_tail": _build_tail(m[1], c["sides"]),
                                          "flags": side_flags(store.ROOT / m[1] / "runs", list(c["sides"]))})
                if m := ROUTES["file"].match(path):
                    return self.file(m[1], m[2], int(m[3]), m[4])
            except (KeyError, ValueError):
                return self.send(404, {"error": "Not found"})
            except Exception as exc:  # noqa: BLE001
                return self.send(500, {"error": str(exc)})
            if path.startswith(("/api/", "/files/")):
                return self.send(404, {"error": "Not found"})
            return self.static(path)

        def file(self, cid, side, n, name):
            if name not in FILES:
                return self.send(404, {"error": "Not found"})
            comparison = store.load_comparison(cid)
            folder = store.run_dir(cid, side, n)
            running = any((r["side"], r["n"], r["status"]) == (side, n, "running") for r in comparison["runs_state"])
            if name == "live.png" and running:
                shot = folder / "live.png"
                if not shot.exists() or time.time() - shot.stat().st_mtime > 4:
                    copy_live(f"ab-{cid}-{side}-{n}", folder)
            if name == "report.html":
                transcript = folder / "transcript.jsonl"
                if transcript.is_symlink() or not transcript.is_file():
                    return self.send(404, {"error": "Not found"})
                from diagnose import make_report
                from history import load
                from render import render
                return self.send(200, render(make_report(load(transcript), [])).encode(), FILES[name])
            if name == "steps.json":
                transcript, events = folder / "transcript.jsonl", folder / "events.json"
                if any(p.is_symlink() or not p.is_file() for p in (transcript, events)):
                    return self.send(404, {"error": "Not found"})
                # The browser video starts with the page, opened right after uip signs in.
                start = json.loads(events.read_text()).get("uip_signed_in")
                if not isinstance(start, (int, float)):
                    return self.send(404, {"error": "Not found"})
                return self.send(200, steps(transcript, start))
            target = folder / name
            if target.is_symlink() or not target.is_file():
                return self.send(404, {"error": "Not found"})
            data = target.read_bytes()
            # Players need byte ranges to seek in a video.
            if m := re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", "")):
                start, end = int(m[1]), min(int(m[2] or len(data) - 1), len(data) - 1)
                if start <= end:
                    return self.send(206, data[start:end + 1], FILES[name],
                                     [("Accept-Ranges", "bytes"), ("Content-Range", f"bytes {start}-{end}/{len(data)}")])
            return self.send(200, data, FILES[name], [("Accept-Ranges", "bytes")])

        def static(self, path):
            if not DIST.exists():
                return self.send(503, NO_UI, "text/plain; charset=utf-8")
            target = (DIST / unquote(path).lstrip("/")).resolve()
            if not target.is_relative_to(DIST) or not target.is_file():
                target = DIST / "index.html"
            kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            return self.send(200, target.read_bytes(), kind)

        def do_POST(self):
            if not self.allowed_host() or not hmac.compare_digest(self.headers.get("X-Bench-Key", "").encode(), key.encode()):
                return self.send(403, {"error": "Forbidden"})
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                return self.send(415, {"error": "Send JSON"})
            try:
                length = min(int(self.headers.get("Content-Length") or 0), 1_000_000)
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self.send(400, {"error": "The request is not valid JSON."})
            path = urlsplit(self.path).path
            try:
                if path == "/api/session":
                    return self.send(200, {"ok": True}, extra=[("Set-Cookie", f"bench={reader}; HttpOnly; SameSite=Strict; Path=/")])
                if path == "/api/comparisons":
                    return self.send(200, {"id": runner.start(body)})
                if m := ROUTES["stop"].match(path):
                    store.load_comparison(m[1])
                    runner.stop(m[1])
                    return self.send(200, {"ok": True})
                if m := ROUTES["delete"].match(path):
                    return self.send(200, runner.delete_automations(m[1]))
            except ValueError as exc:
                return self.send(400, {"error": str(exc)})
            except KeyError:
                return self.send(404, {"error": "Not found"})
            except Exception as exc:  # noqa: BLE001 - the UI shows the reason instead of a dropped connection
                return self.send(500, {"error": str(exc)})
            return self.send(404, {"error": "Not found"})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def load_key(path):
    """One key per machine, kept private: bookmarks and reloads keep working across restarts."""
    path = Path(path)
    if path.exists():
        return path.read_text().strip()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = secrets.token_urlsafe(24)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(key)
    return key


def serve(port, open_browser=True):
    from bench.podman import CONFIG

    key = load_key(CONFIG / "ui-key")
    httpd = make_server(port, key)  # bind first: a second instance must not touch the first one's runs
    default_runner.recover()
    url = f"http://127.0.0.1:{port}/#key={key}"
    print(f"Agent bench: {url}", flush=True)
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        default_runner.recover()  # stop the containers and mark unfinished runs interrupted
