"""Runs a comparison: builds each version's image, signs in once, then each side's runs in order, one per side at a time."""

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from bench import podman, store
from bench.metrics import run_metrics
from bench.sides import Side, parse_side

MODEL = re.compile(r"^[\w.-]+$")
FINAL = ("done", "stopped", "interrupted")
SIDE_IDS = "abc"  # 2 to 3 versions; the first is the baseline
KEEP_IMAGES_FOR = 2  # comparisons
# Added to every prompt: the run tools are blocked too, this stops the agent hunting for another way.
NO_RUN = "\n\nDo not run, debug or test the flow or any of its nodes. Finish once the Issues check is clear."
_locks: dict[str, threading.Lock] = {}
_stopped: set[str] = set()


def _lock(cid):
    return _locks.setdefault(cid, threading.Lock())


def _update(cid, change):
    with _lock(cid):
        comparison = store.load_comparison(cid)
        change(comparison)
        store.save_comparison(comparison)
        return comparison


def _validate(inputs):
    runs, timeout = inputs.get("runs"), inputs.get("timeout_s", 600)
    if not isinstance(runs, int) or not 1 <= runs <= 20:
        raise ValueError("Runs per side must be a whole number from 1 to 20.")
    if not isinstance(timeout, int) or not 60 <= timeout <= 1800:
        raise ValueError("The time limit must be from 60 to 1800 seconds.")
    if not str(inputs.get("prompt") or "").strip():
        raise ValueError("A prompt is required.")
    if not MODEL.match(str(inputs.get("model") or "")):
        raise ValueError("The model name is not valid.")
    versions = inputs.get("versions")
    if not isinstance(versions, list) or not 2 <= len(versions) <= len(SIDE_IDS):
        raise ValueError(f"Compare 2 to {len(SIDE_IDS)} versions.")


def start(inputs, ops=podman):
    _validate(inputs)
    with ThreadPoolExecutor() as pool:
        futures = {s: pool.submit(parse_side, v or {}) for s, v in zip(SIDE_IDS, inputs["versions"])}
        sides = {s: f.result() for s, f in futures.items()}
    runs = inputs["runs"]
    comparison = store.new_comparison({
        "prompt": inputs["prompt"].strip(), "runs": runs, "model": inputs["model"],
        "timeout_s": inputs.get("timeout_s", 600), "reason": None, "no_run": True,  # older comparisons lack it
        "sides": {s: {**vars(side), "tag": None, "resolved": None} for s, side in sides.items()},
    })
    cid = comparison["id"]
    _update(cid, lambda c: c.update(runs_state=[
        {"side": s, "n": n, "status": "queued", "reason": None, "metrics": None, "url": None, "deleted": False}
        for n in range(1, runs + 1) for s in sides]))
    threading.Thread(target=_execute, args=(cid, sides, ops), daemon=True).start()
    return cid


def stop(cid, ops=podman):
    _stopped.add(cid)
    ops.remove_containers(f"ab-{cid}-")


def _set_run(cid, side, n, **fields):
    def change(c):
        for run in c["runs_state"]:
            if (run["side"], run["n"]) == (side, n):
                run.update(fields)
    _update(cid, change)


def _phase(cid, name, edge):
    """Records when a step (build, sign_in, runs) started or ended, for the progress page."""
    def change(c):
        phases = c.setdefault("phases", [])
        if edge == "started":
            phases.append({"name": name, "started": time.time(), "ended": None})
        else:
            for p in phases:
                if p["name"] == name and p["ended"] is None:
                    p["ended"] = time.time()
    _update(cid, change)


def _execute(cid, sides, ops):
    try:
        _phase(cid, "build", "started")
        ops.ensure_machine()
        tags, errors = {}, []

        def build(s):
            try:
                tags[s] = ops.build_image(sides[s], store.ROOT / cid / f"build-{s}.log")
            except Exception as exc:  # noqa: BLE001 - shown to the user as the reason
                errors.append(str(exc))

        builders = [threading.Thread(target=build, args=(s,)) for s in sides]
        for t in builders:
            t.start()
        for t in builders:
            t.join()
        if errors:
            raise RuntimeError(errors[0])
        resolved = {s: ops.resolved_versions(tags[s]) for s in sides}

        def record(c):
            for s in sides:
                c["sides"][s].update(tag=tags[s], resolved=resolved[s])
            c["status"] = "running"
        _update(cid, record)
        _phase(cid, "build", "ended")
        _phase(cid, "sign_in", "started")
        ops.sign_in(tags[next(iter(sides))])
        _phase(cid, "sign_in", "ended")
        _phase(cid, "runs", "started")
        comparison = store.load_comparison(cid)
        workers = [threading.Thread(target=_side_worker, args=(cid, s, tags[s], comparison, ops)) for s in sides]
        for t in workers:
            t.start()
        for t in workers:
            t.join()
        _phase(cid, "runs", "ended")
        _finish(cid, "stopped" if cid in _stopped else "done")
    except Exception as exc:  # noqa: BLE001 - shown to the user as the reason
        _finish(cid, "stopped", str(exc))
    _prune(ops)


def _side_worker(cid, side, tag, comparison, ops):
    for n in range(1, comparison["runs"] + 1):
        if cid in _stopped:
            return
        _set_run(cid, side, n, status="running", started=time.time())
        try:
            out = store.run_dir(cid, side, n)
            out.mkdir(parents=True, exist_ok=True)
            try:
                result = ops.run_one(tag, comparison["prompt"] + NO_RUN, comparison["model"], comparison["timeout_s"],
                                     out, f"ab-{cid}-{side}-{n}")
            except Exception as exc:  # noqa: BLE001 - one run failing never ends the comparison
                result = {"status": "failed", "reason": str(exc)}
            metrics = run_metrics(Path(out) / "transcript.jsonl", result)
            if cid in _stopped:
                status, reason = "failed", "Stopped."
            elif result.get("status") != "ok":
                status, reason = "failed", result.get("reason") or f"The agent exited with code {result.get('exit')}."
            else:
                status = metrics["status"]
                reason = metrics.get("note") if (Path(out) / "transcript.jsonl").exists() else "No transcript was saved."
            # The agent can write /out, so only a real automation address is kept.
            url = result.get("url") if _solution_id(result.get("url")) else None
            _set_run(cid, side, n, status=status, reason=reason, metrics=metrics, url=url, ended=time.time())
        except Exception as exc:  # noqa: BLE001 - recording one run must not end the side
            _set_run(cid, side, n, status="failed", reason=f"Could not record this run: {exc!r}", ended=time.time())

def _finish(cid, status, reason=None):
    def change(c):
        c["status"] = status
        if reason:
            c["reason"] = reason
        for run in c["runs_state"]:
            if run["status"] in ("queued", "running"):
                run.update(status="failed", reason="Stopped before it finished.")
    _update(cid, change)
    _stopped.discard(cid)


def recover(ops=podman):
    ops.remove_containers()
    for comparison in store.list_comparisons():
        if comparison["status"] not in FINAL:
            def change(c):
                c["status"] = "interrupted"
                for run in c["runs_state"]:
                    if run["status"] in ("queued", "running"):
                        run.update(status="interrupted", reason="The server stopped during this run.")
            _update(comparison["id"], change)
    _prune(ops)


def _prune(ops):
    """Keeps the images of the latest comparisons only; an older one rebuilds when needed."""
    comparisons = store.list_comparisons()
    if any(c["status"] not in FINAL for c in comparisons):
        return  # another comparison may be building
    keep = {s.get("tag") for c in comparisons[:KEEP_IMAGES_FOR] for s in c.get("sides", {}).values()}
    ops.prune_images(keep - {None})


AUTOMATION = re.compile(r"^/automations/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/")
HOSTS = {"maestro.alpha.uipath.com"}


def _solution_id(url):
    parts = urlsplit(url or "")
    match = AUTOMATION.match(parts.path)
    return match[1] if parts.scheme == "https" and parts.hostname in HOSTS and match else None


def delete_automations(cid, deleter=None, ops=podman):
    """Deletes the automations this comparison's runs made, found by their recorded URLs."""
    comparison = store.load_comparison(cid)
    if comparison["status"] not in FINAL:
        raise ValueError("Wait until the comparison has finished, or stop it, before deleting its automations.")
    ids = [i for r in comparison["runs_state"] if not r.get("deleted") and (i := _solution_id(r.get("url")))]
    if not ids:
        return {"deleted": 0, "failed": 0}
    tag = next((s["tag"] for s in reversed(comparison["sides"].values()) if s.get("tag")), None)
    if deleter is None:
        ops.ensure_machine()
        # The image may have been pruned since: rebuilding the last side is a no-op when it exists.
        last = list(comparison["sides"].values())[-1]
        tag = ops.build_image(Side(last["cli"], last.get("skills"), last["sdk"], last["claude"]),
                              store.ROOT / cid / "build-delete.log")
        ops.sign_in(tag)
        deleter = ops.delete_automations
    done = deleter(tag, ids)

    def mark(c):
        for run in c["runs_state"]:
            if done.get(_solution_id(run.get("url"))):
                run["deleted"] = True
    _update(cid, mark)
    deleted = sum(done.get(i) is True for i in ids)
    return {"deleted": deleted, "failed": len(ids) - deleted}
