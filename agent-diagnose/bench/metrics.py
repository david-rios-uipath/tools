"""Per-run numbers from a transcript and the driver's events."""

import json
import re
import shlex
from pathlib import Path

from history import load

SPLIT = re.compile(r";|&&|\|\||\||\n|\$\(|`")
WORD = re.compile(r"^[a-z][a-z-]*$")
PREFIXES = {"time", "sudo", "exec", "command"}
RUNTIME = {"MCP run-flow", "MCP run-node"}


def uip_commands(command):
    """A label per `uip` invocation in a shell command."""
    labels = []
    for segment in SPLIT.split(command or ""):
        try:
            tokens = shlex.split(segment.replace("(", " ").replace(")", " "))
        except ValueError:
            tokens = segment.replace("(", " ").replace(")", " ").split()
        while tokens and ("=" in tokens[0] and not tokens[0].startswith("-") or tokens[0] in PREFIXES):
            tokens = tokens[1:]
        if tokens[:1] == ["timeout"]:
            tokens = tokens[2:]
        if not tokens or tokens[0].rsplit("/", 1)[-1] != "uip":
            continue
        # A label is at most the command path: `maestro <product>` groups go one level deeper.
        depth = 4 if tokens[1:2] == ["maestro"] else 3
        words = []
        for token in tokens[1:]:
            if not WORD.match(token) or len(words) == depth:
                break
            words.append(token)
        if not words and len(tokens) > 1 and tokens[1].startswith("-"):
            words.append(tokens[1])
        if "--help" in tokens and "--help" not in words:
            words.append("--help")
        labels.append(" ".join(["uip", *words]))
    return labels


def _json(text):
    """Parses a tool result, unwrapping MCP text blocks."""
    try:
        data = json.loads(text or "")
    except ValueError:
        return None
    if isinstance(data, list):
        joined = "".join(b.get("text", "") for b in data if isinstance(b, dict))
        return _json(joined) if joined else None
    return data


def _issues(call):
    data = _json(call["result"])
    issues = data.get("Response", {}).get("issues") if isinstance(data, dict) else None
    return issues if isinstance(issues, list) else None


def _empty(events):
    return {
        "agent_s": None, "pair_s": None, "turn_s": None, "tool_s": None, "other_s": None,
        "uip_calls": 0, "uip_failed": 0, "by_command": {}, "fix_calls": 0, "first_issue_errors": 0,
        "tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}, "status": "failed", "model": None, "note": None, "timeline": [], "time_by_command": {},
    }


def _seconds(events, start, end):
    if isinstance(events.get(start), (int, float)) and isinstance(events.get(end), (int, float)):
        return round((events[end] - events[start]) / 1000, 3)
    return None


def _timeline(turns, pair_s):
    """Pairing, then model and tool time in the order they happened, in seconds from the start of pairing."""
    segments = [{"kind": "pair", "start": 0, "end": pair_s}] if pair_s else []
    offset = pair_s or 0
    first = min((t["start"] for t in turns if t.get("start")), default=None)
    if first is None:
        return segments

    def add(kind, start_ms, end_ms):
        start, end = round(offset + (start_ms - first) / 1000, 3), round(offset + (end_ms - first) / 1000, 3)
        if end <= start:
            return
        if segments and segments[-1]["kind"] == kind and segments[-1]["end"] >= start:
            segments[-1]["end"] = max(segments[-1]["end"], end)
        else:
            if segments and segments[-1]["end"] < start:  # model time fills any gap
                add("model", first + (segments[-1]["end"] - offset) * 1000, start_ms)
            segments.append({"kind": kind, "start": start, "end": end})

    for turn in turns:
        cursor = turn["start"]
        for call in sorted(turn["calls"], key=lambda c: c["start"] or 0):
            if not call.get("start") or not call.get("end"):
                continue
            add("model", cursor, call["start"])
            add("tool", max(call["start"], cursor), call["end"])
            cursor = max(cursor, call["end"])
        if turn.get("end"):
            add("model", cursor, turn["end"])
    return segments


def run_metrics(transcript: Path, events: dict):
    m = _empty(events)
    m["agent_s"] = _seconds(events, "automation_opened", "agent_ended")
    m["pair_s"] = _seconds(events, "page_ready", "automation_opened")
    if not Path(transcript).is_file():
        return m
    turns = load(transcript)["turns"]
    calls = [c for t in turns for c in t["calls"]]
    turn_ms = sum(t["duration_ms"] or 0 for t in turns)
    tool_ms = sum(t["tool_ms"] or 0 for t in turns)
    m["turn_s"] = round(turn_ms / 1000, 3) if turn_ms else None
    m["tool_s"] = round(tool_ms / 1000, 3)
    m["other_s"] = round((turn_ms - tool_ms) / 1000, 3) if turn_ms else None
    for key in m["tokens"]:
        m["tokens"][key] = sum(t["usage"][key] for t in turns)
    m["model"] = next((t["model"] for t in turns if t.get("model")), None)
    m["timeline"] = _timeline(turns, m["pair_s"])

    # One entry per uip call, in order; checks keep their call for later.
    sequence = []
    times = m["time_by_command"]

    def spend(labels, call):
        # A shell call is timed as a whole, so its commands share its time evenly.
        if call.get("start") and call.get("end") and labels:
            share = (call["end"] - call["start"]) / 1000 / len(labels)
            for label in labels:
                times[label] = round(times.get(label, 0) + share, 3)

    for call in calls:
        if call["name"].startswith("mcp__uip__"):
            label = "MCP " + call["name"].removeprefix("mcp__uip__")
            sequence.append((label, call))
            spend([label], call)
            if call["is_error"]:
                m["uip_failed"] += 1
        elif call["name"] == "Bash":
            labels = uip_commands(call["command"])
            sequence += [(label, call) for label in labels]
            spend(labels, call)
            if labels and '"Result": "Failure"' in (call["result"] or ""):
                m["uip_failed"] += 1
    m["uip_calls"] = len(sequence)
    for label, _ in sequence:
        m["by_command"][label] = m["by_command"].get(label, 0) + 1

    checks = [(i, _issues(c)) for i, (label, c) in enumerate(sequence) if label == "MCP list-issues"]
    checks = [(i, issues) for i, issues in checks if issues is not None]
    if checks:
        m["first_issue_errors"] = len(checks[0][1])
        failing = next((i for i, issues in checks if issues), None)
        if failing is not None and failing == checks[0][0]:
            clear = next((i for i, issues in checks if i > failing and not issues), len(sequence) - 1)
            m["fix_calls"] = clear - failing

    # A refused or blocked run is a tool error and cost no runtime.
    ran = any(label in RUNTIME and not c["is_error"] for label, c in sequence)
    if events.get("exit") != 0 or "agent_ended" not in events:
        m["status"] = "failed"
    elif ran:
        m["status"] = "failed"
        m["note"] = "Ran the flow, which the bench forbids: its time includes the alpha runtime."
    elif checks and checks[-1][1]:
        m["status"] = "failed"
    elif checks:
        m["status"] = "passed"
    else:
        m["status"] = "not verified"
        m["note"] = "Skipped the Issues check."
    return m
