#!/usr/bin/env python3
"""Child-only provider launcher. Preserve arguments and terminal descriptors."""

import json
import os
import sys
import time
from pathlib import Path

agent = Path(sys.argv[0]).name
real = os.environ["AGENT_DIAGNOSE_REAL_" + agent.upper()]
cwd = os.getcwd()
os.environ["AGENT_DIAGNOSE_WORKSPACE"] = cwd
record = {
    "kind": "bridge.start",
    "timestamp": time.time_ns() // 1_000_000,
    "cwd": cwd,
    "agent": agent,
}
try:
    path = (
        Path(os.environ["AGENT_DIAGNOSE_TRACE_DIR"])
        / f"events-provider-{os.getpid()}.jsonl"
    )
    with path.open("a", encoding="utf8") as stream:
        stream.write(json.dumps(record) + "\n")
except OSError:
    pass
if os.environ.get("AGENT_DIAGNOSE_BENCH"):
    bench = str(Path(__file__).resolve().parent / "bench_agent.py")
    os.execv(sys.executable, [sys.executable, bench, *sys.argv[1:]])
os.execv(real, [real, *sys.argv[1:]])
