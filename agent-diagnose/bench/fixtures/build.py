"""Synthetic Claude transcripts with the shapes of real bench runs. Invented prompts and outputs only."""

import json
from datetime import UTC, datetime, timedelta

START = datetime(2026, 1, 1, tzinfo=UTC)
ISSUES_2 = json.dumps({"Response": {"issues": [{"type": "Error", "title": "a"}, {"type": "Error", "title": "b"}]}, "Notes": []})
ISSUES_0 = json.dumps({"Response": {"issues": []}, "Notes": []})
RUN_OK = json.dumps({"Response": {"status": "Completed", "nodes": []}, "Notes": []})
TIDIED = json.dumps({"Response": {"tidied": True}, "Notes": []})
BLOCKED = "Debug is blocked until every issue in the project is resolved"
FAILURE = '{\n  "Result": "Failure",\n  "ErrorCode": "not_supported"\n}'


def transcript(steps, prompt="make a flow"):
    """steps: ("bash", command, result) | ("mcp", tool, result, is_error)."""
    t = START
    rows = [{"type": "user", "timestamp": t.isoformat(), "sessionId": "s", "cwd": "/tmp/uip-agent-x",
             "message": {"content": prompt}}]
    for i, step in enumerate(steps, 1):
        t += timedelta(seconds=2)
        name, args = ("Bash", {"command": step[1]}) if step[0] == "bash" else ("mcp__uip__" + step[1], {})
        rows.append({"type": "assistant", "timestamp": t.isoformat(), "message": {
            "id": f"m{i}", "model": "claude-sonnet-5-6",
            "content": [{"type": "tool_use", "id": f"c{i}", "name": name, "input": args}],
            "usage": {"input_tokens": 2, "output_tokens": 100, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 50}}})
        # A streamed message repeats its id: usage must count once.
        rows.append({"type": "assistant", "timestamp": t.isoformat(), "message": {
            "id": f"m{i}", "model": "claude-sonnet-5-6", "content": [{"type": "text", "text": "..."}],
            "usage": {"input_tokens": 2, "output_tokens": 100, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 50}}})
        t += timedelta(seconds=1)
        error = step[3] if step[0] == "mcp" and len(step) > 3 else False
        rows.append({"type": "user", "timestamp": t.isoformat(), "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"c{i}", "is_error": error,
             # MCP results arrive as text blocks; a refused call as a plain string.
             "content": step[2] if step[0] == "bash" or error else [{"type": "text", "text": step[2]}]}]}})
    t += timedelta(seconds=5)
    rows.append({"type": "assistant", "timestamp": t.isoformat(), "message": {
        "id": "final", "model": "claude-sonnet-5-6", "stop_reason": "end_turn",
        "content": [{"type": "text", "text": "Done."}],
        "usage": {"input_tokens": 1, "output_tokens": 50, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}})
    rows.append({"type": "system", "subtype": "turn_duration", "timestamp": t.isoformat(),
                 "durationMs": int((t - START).total_seconds() * 1000)})
    return "".join(json.dumps(r) + "\n" for r in rows)


# The 2026-12-29 "before" session's shape: 25 uip calls, a 2-error first check, 10 fix calls.
FIX_LOOP = [
    ("bash", "ls -la && uip login status 2>&1 | head -5; uip maestro flow decompile new.flow -o .flow-sdk/new.flow.ts --no-pipeline && cat x; uip agent model list --output json | grep gpt", "ok"),
    ("bash", "head -c 1500 a.json; uip agent init --help 2>&1 | head -30; uip agent model list --output json", "ok"),
    ("bash", "uip agent init . --inline-in-flow --model gpt-5.4 --output json | tail; uip agent refresh --help | sed -n 1,25p", "ok"),
    ("bash", "python3 - <<'EOF'\nprint(1)\nEOF\nuip maestro flow check .flow-sdk/new.flow.ts --source --baseline new.flow", "ok"),
    ("bash", "uip maestro flow registry pull >/dev/null 2>&1; uip maestro flow check .flow-sdk/new.flow.ts --source && ( head -n 1 x && uip maestro flow merge .flow-sdk/new.flow.ts --original new.flow ) && uip agent refresh cd20524c-8b0f --inline-in-flow && grep -c a b; uip maestro flow validate new.flow", "ok"),
    ("mcp", "list-issues", ISSUES_2),
    ("bash", "python3 -c 'print(1)'; ls cd20524c", "no uip here"),
    ("mcp", "list-issues", ISSUES_2),
    ("bash", "cd /skills && sed -n 45,70p ref.md; uip agent refresh --help 2>&1 | grep -i shell", "ok"),
    ("bash", "uip maestro flow decompile new.flow -o .flow-sdk/new.flow.ts --no-pipeline >/dev/null 2>&1; sed -n p x", "ok"),
    ("mcp", "run-flow", BLOCKED, True),
    ("bash", "uip maestro flow merge .flow-sdk/new.flow.ts --original new.flow 2>&1 | grep -E 'Result'", "ok"),
    ("bash", "T=$(mktemp -d) && uip maestro flow compile .flow-sdk/new.flow.ts -o $T/x.flow; uip --version; npm ls -g", "ok"),
    ("bash", "sed -i '' 's/a/b/' x && uip maestro flow check .flow-sdk/new.flow.ts --source | grep ok; uip maestro flow merge .flow-sdk/new.flow.ts --original new.flow", "ok"),
    ("mcp", "list-issues", ISSUES_0),
    ("mcp", "tidy-flow", TIDIED),
]

# The 2026-12-29 "after" session's shape: 14 uip calls, a clean first check, one refused refresh.
CLEAN = [
    ("bash", "cd /x; uip login status --output json | head -20; uip --version; uip maestro flow decompile new.flow -o .flow-sdk/new.flow.ts --no-pipeline && cat x; uip agent init --help | head -30", "ok"),
    ("bash", "uip agent init . --inline-in-flow --system-prompt \"Be helpful.\" --output json", "ok"),
    ("bash", "python3 - <<'EOF'\nx\nEOF\nuip maestro flow check .flow-sdk/new.flow.ts --source --baseline new.flow", "ok"),
    ("bash", "cp x /tmp/y; uip maestro flow check .flow-sdk/new.flow.ts --source 2>/dev/null | head -3 && uip maestro flow merge .flow-sdk/new.flow.ts --original new.flow", "ok"),
    ("bash", "uip maestro flow check .flow-sdk/new.flow.ts --source && uip maestro flow merge .flow-sdk/new.flow.ts --original new.flow | grep -E 'Result'; uip agent refresh b80b5adc --inline-in-flow --output json | head; uip maestro flow validate new.flow --output json", FAILURE),
    ("mcp", "list-issues", ISSUES_0),
    ("mcp", "tidy-flow", TIDIED),
]

UNVERIFIED = [
    ("bash", "uip login status; uip --version", "ok"),
    ("bash", "uip maestro flow init demo", "ok"),
]
