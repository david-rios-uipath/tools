"""Turn a run's transcript into timed terminal lines that play beside its browser video."""
import json
from pathlib import Path

from history import _string, _text, _timestamp

LIMIT = 2000


def _cut(text):
    return text if len(text) <= LIMIT else text[:LIMIT] + "…"


def _call(block):
    name, args = block.get("name", ""), block.get("input") or {}
    if name.startswith("mcp__uip__"):
        return f"MCP {name.removeprefix('mcp__uip__')} {json.dumps(args)}"
    if isinstance(args.get("command"), str):
        return "$ " + args["command"]
    return f"{name} {json.dumps(args)}"


def steps(transcript: Path, video_start_ms: int):
    """Lines of kind text/call/result, each `t` seconds into the video."""
    out = []
    for raw in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        stamp = _timestamp(row.get("timestamp")) if isinstance(row, dict) else None
        if stamp is None or row.get("isSidechain") or row.get("type") not in ("user", "assistant"):
            continue
        blocks = (row.get("message") or {}).get("content")
        t = round(max(0, stamp - video_start_ms) / 1000, 1)
        for b in blocks if isinstance(blocks, list) else []:
            kind = b.get("type") if isinstance(b, dict) else None
            if row["type"] == "assistant" and kind == "text" and b.get("text", "").strip():
                out.append({"t": t, "kind": "text", "text": _cut(b["text"].strip()), "error": False})
            elif row["type"] == "assistant" and kind == "tool_use":
                out.append({"t": t, "kind": "call", "text": _cut(_call(b)), "error": False})
            elif row["type"] == "user" and kind == "tool_result":
                out.append({"t": t, "kind": "result", "text": _cut((_text(b.get("content")) if isinstance(b.get("content"), list) else _string(b.get("content"))) or ""), "error": bool(b.get("is_error"))})
    return out
