"""Comparisons and their runs on disk."""

import json
import os
import re
import secrets
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "agent-diagnose" / "bench"
ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")
SIDES = ("before", "after", "a", "b", "c")  # before and after: comparisons made before versions a to c


def _path(comparison_id):
    if not ID.match(comparison_id or ""):
        raise KeyError(comparison_id)
    return ROOT / comparison_id / "comparison.json"


def save_comparison(comparison):
    path = _path(comparison["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as stream:
        json.dump(comparison, stream, indent=1)
    os.replace(temp, path)


def new_comparison(inputs):
    now = datetime.now()
    comparison = {**inputs, "id": now.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2),
                  "created": now.isoformat(timespec="microseconds"), "status": "building", "runs_state": []}
    save_comparison(comparison)
    return comparison


def load_comparison(comparison_id):
    path = _path(comparison_id)
    if not path.exists():
        raise KeyError(comparison_id)
    return json.loads(path.read_text())


def list_comparisons():
    found = []
    for path in ROOT.glob("*/comparison.json") if ROOT.exists() else []:
        try:
            found.append(json.loads(path.read_text()))
        except ValueError:
            continue
    return sorted(found, key=lambda c: (c.get("created", ""), c["id"]), reverse=True)


def run_dir(comparison_id, side, n):
    if side not in SIDES or not isinstance(n, int) or n < 1:
        raise ValueError(f"no run {side}-{n}")
    return _path(comparison_id).parent / "runs" / f"{side}-{n}"
