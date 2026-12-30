"""The numbers a comparison's report shows. The UI only displays them."""

from statistics import median

COMPLETED = ("passed", "not verified")
MEASURES = [
    ("uip calls", lambda m: m["uip_calls"], "percent"),
    ("Fix calls", lambda m: m["fix_calls"], "difference"),
    ("Errors in the first Issues check", lambda m: m["first_issue_errors"], "difference"),
    ("Agent time", lambda m: m["agent_s"], "percent"),
    ("Tokens (output)", lambda m: m["tokens"]["output"], "percent"),
]


def _number(value):
    return round(value, 1) if isinstance(value, float) and value != int(value) else int(value)


def _median(values):
    values = [v for v in values if v is not None]
    return _number(median(values)) if values else None


def _range(values):
    values = [v for v in values if v is not None]
    return f"{_number(min(values))} to {_number(max(values))}" if values else None


def _change(before, after, kind):
    if before is None or after is None:
        return None
    if kind == "percent" and before:
        return f"{round((after - before) / before * 100):+d}%".replace("+0%", "0%")
    diff = _number(after - before)
    return f"{diff:+}" if diff else "0"


def _sides(comparison):
    runs = {"before": [], "after": []}
    for run in comparison.get("runs_state", []):
        runs[run["side"]].append(run)
    return runs


def report(comparison):
    runs = _sides(comparison)
    done = {s: [r["metrics"] for r in rs if r["status"] in COMPLETED and r.get("metrics")] for s, rs in runs.items()}
    headline = []
    for measure, pick, kind in MEASURES:
        values = {s: [pick(m) for m in done[s]] for s in done}
        b, a = _median(values["before"]), _median(values["after"])
        headline.append({"measure": measure, "before": b, "after": a, "change": _change(b, a, kind),
                         "before_range": _range(values["before"]), "after_range": _range(values["after"])})
    passed = {s: sum(r["status"] == "passed" for r in rs) for s, rs in runs.items()}
    headline.append({"measure": "Runs passed", "before": f"{passed['before']} of {len(runs['before'])}",
                     "after": f"{passed['after']} of {len(runs['after'])}", "change": None,
                     "before_range": None, "after_range": None})

    commands = {}
    for side in ("before", "after"):
        names = {k for m in done[side] for k in (*m["by_command"], *m.get("time_by_command", {}))}
        for name in names:
            commands.setdefault(name, {"command": name, "before": 0, "after": 0, "before_s": 0, "after_s": 0})
            commands[name][side] = _median([m["by_command"].get(name, 0) for m in done[side]])
            commands[name][f"{side}_s"] = _median([m.get("time_by_command", {}).get(name, 0) for m in done[side]])
    by_command = sorted(commands.values(), key=lambda c: (-max(c["before"], c["after"]), c["command"]))

    time_split = {s: {"tool_s": _median([m.get("tool_s") for m in done[s]]),
                      "other_s": _median([m.get("other_s") for m in done[s]]),
                      "pair_s": _median([m.get("pair_s") for m in done[s]])} for s in done}
    completed = {s: len(done[s]) for s in done}
    timelines = {}
    for side in ("before", "after"):
        timed = sorted((r for r in runs[side] if r["status"] in COMPLETED and (r.get("metrics") or {}).get("timeline")),
                       key=lambda r: r["metrics"].get("agent_s") or 0)
        if timed:
            pick = timed[(len(timed) - 1) // 2]  # the median-length run, lower middle for even counts
            timelines[side] = {"n": pick["n"], "segments": pick["metrics"]["timeline"]}
    return {"timelines": timelines, "headline": headline, "by_command": by_command, "time_split": time_split,
            "completed": completed, "trust": _trust(done, completed, runs)}


def _trust(done, completed, runs):
    counts = f"{completed['before']} of {len(runs['before'])} before runs and {completed['after']} of {len(runs['after'])} after runs completed."
    empty = [s for s in ("before", "after") if not completed[s]]
    if empty:
        return f"{counts} The {' and '.join(empty)} side has no completed runs, so there is nothing to compare yet."
    failed = {s: len(runs[s]) - completed[s] for s in runs}
    caveat = (" Medians use only completed runs, and the sides failed a different number of times: check Runs passed."
              if failed["before"] != failed["after"] else "")
    if min(completed.values()) < 3:
        return f"{counts} With fewer than 3 completed runs on a side there are too few runs to tell a real difference from noise.{caveat}"
    times = {s: [m["agent_s"] for m in done[s] if m.get("agent_s") is not None] for s in done}
    if not times["before"] or not times["after"]:
        return counts + caveat
    if max(times["after"]) < min(times["before"]):
        return f"{counts} Every after run was faster than every before run.{caveat}"
    if max(times["before"]) < min(times["after"]):
        return f"{counts} Every after run was slower than every before run.{caveat}"
    return f"{counts} The time ranges overlap, so the time difference could be noise.{caveat}"
