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


LEGACY = {"before": "before", "after": "after"}


def side_name(side):
    """Old comparisons have before and after; new ones have versions a, b and c."""
    return LEGACY.get(side, side.upper())


def _runs(comparison):
    runs = {s: [] for s in comparison["sides"]}
    for run in comparison.get("runs_state", []):
        runs.setdefault(run["side"], []).append(run)
    return runs


def report(comparison):
    """Every version's medians; each later version also gets its change against the first, the baseline."""
    runs = _runs(comparison)
    sides = list(runs)
    base, others = sides[0], sides[1:]
    done = {s: [r["metrics"] for r in rs if r["status"] in COMPLETED and r.get("metrics")] for s, rs in runs.items()}
    headline = []
    for measure, pick, kind in MEASURES:
        values = {s: [pick(m) for m in done[s]] for s in sides}
        medians = {s: _median(values[s]) for s in sides}
        headline.append({"measure": measure, "values": medians, "ranges": {s: _range(values[s]) for s in sides},
                         "changes": {s: _change(medians[base], medians[s], kind) for s in others}})
    headline.append({"measure": "Runs passed", "changes": {}, "ranges": {s: None for s in sides},
                     "values": {s: f"{sum(r['status'] == 'passed' for r in runs[s])} of {len(runs[s])}" for s in sides}})

    commands = {}
    for side in sides:
        names = {k for m in done[side] for k in (*m["by_command"], *m.get("time_by_command", {}))}
        for name in names:
            row = commands.setdefault(name, {"command": name, "calls": dict.fromkeys(sides, 0), "seconds": dict.fromkeys(sides, 0)})
            row["calls"][side] = _median([m["by_command"].get(name, 0) for m in done[side]])
            row["seconds"][side] = _median([m.get("time_by_command", {}).get(name, 0) for m in done[side]])
    by_command = sorted(commands.values(), key=lambda c: (-max(c["calls"].values()), c["command"]))

    time_split = {s: {"tool_s": _median([m.get("tool_s") for m in done[s]]),
                      "other_s": _median([m.get("other_s") for m in done[s]]),
                      "pair_s": _median([m.get("pair_s") for m in done[s]])} for s in sides}
    completed = {s: len(done[s]) for s in sides}
    timelines = {}
    for side in sides:
        timed = sorted((r for r in runs[side] if r["status"] in COMPLETED and (r.get("metrics") or {}).get("timeline")),
                       key=lambda r: r["metrics"].get("agent_s") or 0)
        if timed:
            pick = timed[(len(timed) - 1) // 2]  # the median-length run, lower middle for even counts
            timelines[side] = {"n": pick["n"], "segments": pick["metrics"]["timeline"]}
    return {"sides": sides, "timelines": timelines, "headline": headline, "by_command": by_command, "time_split": time_split,
            "completed": completed, "trust": _trust(done, completed, runs)}


def _list(parts):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _trust(done, completed, runs):
    sides = list(runs)
    base, others = sides[0], sides[1:]
    counts = _list([f"{completed[s]} of {len(runs[s])} {side_name(s)} runs" for s in sides]) + " completed."
    empty = [side_name(s) for s in sides if not completed[s]]
    if empty:
        return f"{counts} The {_list(empty)} side{'s have' if len(empty) > 1 else ' has'} no completed runs, so there is nothing to compare yet."
    failed = {s: len(runs[s]) - completed[s] for s in sides}
    caveat = (" Medians use only completed runs, and the sides failed a different number of times: check Runs passed."
              if len(set(failed.values())) > 1 else "")
    if min(completed.values()) < 3:
        return f"{counts} With fewer than 3 completed runs on a side there are too few runs to tell a real difference from noise.{caveat}"
    times = {s: [m["agent_s"] for m in done[s] if m.get("agent_s") is not None] for s in sides}
    if not all(times.values()):
        return counts + caveat
    found = []
    for s in others:
        b, o = side_name(base), side_name(s)
        if max(times[s]) < min(times[base]):
            found.append(f"Every {o} run was faster than every {b} run.")
        elif max(times[base]) < min(times[s]):
            found.append(f"Every {o} run was slower than every {b} run.")
        elif len(others) == 1:
            found.append("The time ranges overlap, so the time difference could be noise.")
        else:
            found.append(f"The {o} and {b} time ranges overlap, so that time difference could be noise.")
    return f"{counts} {' '.join(found)}{caveat}"
