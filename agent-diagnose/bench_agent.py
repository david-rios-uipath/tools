#!/usr/bin/env python3
"""A scripted stand-in for the coding agent: calls the page's tools in order, with no model, and writes a transcript the report reads."""

import json
import os
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

TOOLS_WAIT_S = 30
CALL_WAIT_S = 120


def main():
    argv = sys.argv[1:]
    config = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text())
    server = config["mcpServers"]["uip"]
    steps = json.loads(Path(os.environ["AGENT_DIAGNOSE_BENCH"]).read_text())
    transcript = Path(os.environ["AGENT_DIAGNOSE_TRACE_DIR"]) / "bench-transcript.jsonl"
    session = str(uuid.uuid4())

    def row(kind, **data):
        stamp = datetime.now(UTC).isoformat()
        with transcript.open("a", encoding="utf8") as stream:
            entry = dict(type=kind, timestamp=stamp, sessionId=session, cwd=os.getcwd(), uuid=str(uuid.uuid4()), **data)
            stream.write(json.dumps(entry) + "\n")

    mcp = subprocess.Popen(
        [server["command"], *server.get("args", [])],
        env={**os.environ, **server.get("env", {})},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    ids = iter(range(1, 1_000_000))

    def ask(method, params=None):
        ident = next(ids)
        mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "id": ident, "method": method, "params": params or {}}) + "\n")
        mcp.stdin.flush()
        deadline = time.monotonic() + CALL_WAIT_S
        while time.monotonic() < deadline:
            line = mcp.stdout.readline()
            if not line:
                raise SystemExit("The uip MCP server closed.")
            try:
                reply = json.loads(line)
            except ValueError:
                continue
            if reply.get("id") == ident:
                return reply
        raise SystemExit(f"No reply to {method}.")

    ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "agent-diagnose-bench", "version": "1"}})
    mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    mcp.stdin.flush()

    wanted = {step["tool"] for step in steps if "tool" in step}
    deadline = time.monotonic() + TOOLS_WAIT_S
    while True:
        listed = {tool["name"] for tool in ask("tools/list").get("result", {}).get("tools", [])}
        if wanted <= listed:
            break
        if time.monotonic() > deadline:
            raise SystemExit(f"The page doesn't offer: {', '.join(sorted(wanted - listed))}.")
        time.sleep(0.5)

    row("user", message={"content": "Scripted benchmark: " + ", ".join(step.get("tool", "wait") for step in steps)})
    started = time.monotonic()
    for step in steps:
        if "wait_ms" in step:
            time.sleep(step["wait_ms"] / 1000)
            continue
        ident = "bench_" + uuid.uuid4().hex
        args = step.get("args", {})
        row("assistant", message={"content": [{"type": "tool_use", "id": ident, "name": "mcp__uip__" + step["tool"], "input": args}]})
        reply = ask("tools/call", {"name": step["tool"], "arguments": args})
        result = reply.get("result", {})
        failed = "error" in reply or bool(result.get("isError"))
        content = result.get("content") or json.dumps(reply.get("error"))
        row("user", message={"content": [{"type": "tool_result", "tool_use_id": ident, "content": content, "is_error": failed}]})
        print(f"{step['tool']}: {'failed' if failed else 'ok'}", flush=True)
    row("system", subtype="turn_duration", durationMs=round((time.monotonic() - started) * 1000))
    mcp.stdin.close()
    mcp.terminate()
    print(f"Transcript: {transcript}", flush=True)


if __name__ == "__main__":
    main()
