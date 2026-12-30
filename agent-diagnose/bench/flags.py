"""Compare the Automate page's feature flags, as each run saved them, between the two sides."""
import json
from pathlib import Path


def _run_flags(path: Path):
    """{key: shown value} for one run: platform values, then local overrides on top."""
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    flags = {}
    for name, value in saved.items():
        if name.startswith("flow:platform-flags") and isinstance(value, list):
            flags.update({f["key"]: json.dumps(f.get("value")) for f in value if isinstance(f, dict) and "key" in f})
    for key, value in (saved.get("flow:feature-flags") or {}).items():
        flags[key] = f"{json.dumps(value)} (local override)"
    return flags


def side_flags(runs_dir: Path):
    """One row per flag: its value on each side, and whether it differs between sides or runs."""
    seen = {"before": [], "after": []}
    for path in sorted(runs_dir.glob("*/flags.json")):
        side = path.parent.name.split("-")[0]
        if side in seen and not path.is_symlink() and (flags := _run_flags(path)) is not None:
            seen[side].append(flags)
    keys = sorted({k for runs in seen.values() for flags in runs for k in flags})
    rows = []
    for key in keys:
        row = {"key": key}
        for side, runs in seen.items():
            values = sorted({flags.get(key, "–") for flags in runs})
            row[side] = "not recorded" if not runs else values[0] if len(values) == 1 else ", ".join(values) + " (varies)"
        recorded = all(seen.values())
        row["differs"] = (recorded and row["before"] != row["after"]) or "(varies)" in row["before"] + row["after"]
        rows.append(row)
    return rows
