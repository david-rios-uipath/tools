"""Read local Claude Code and Codex JSONL history. Times are Unix milliseconds."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path


def _timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        return round(stamp.timestamp() * 1000)
    except (ValueError, OverflowError, OSError):
        return None


def _string(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            b["text"]
            for b in content
            if isinstance(b, dict) and isinstance(b.get("text"), str)
        )
    return ""


def _command(args):
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return args
    if isinstance(args, dict):
        for key in ("command", "cmd"):
            if key in args:
                return _string(args[key])
    return _string(args)


def _tool_time(calls, lower, upper):
    intervals = []
    for call in calls:
        a, b = call["start"], call["end"]
        if a is None or b is None:
            continue
        a = max(a, lower) if lower is not None else a
        b = min(b, upper) if upper is not None else b
        if b > a:
            intervals.append((a, b))
    total = 0
    last_end = float("-inf")
    for a, b in sorted(intervals):
        total += max(0, b - max(a, last_end))
        last_end = max(last_end, b)
    return total


class _Reader:
    def __init__(self, path):
        self.session = {
            "path": str(path),
            "id": path.stem,
            "provider": None,
            "cwd": None,
            "turns": [],
        }
        self.turn = None
        self.calls = {}
        self.seen = set()
        self.turn_id = None

    def begin(self, prompt, stamp):
        self.turn = {
            "prompt": prompt,
            "start": stamp,
            "end": None,
            "duration_ms": None,
            "duration_source": None,
            "calls": [],
            "tool_ms": 0,
            "provider_timings": {},
            "usage": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0},
            "model": None,
        }
        self.usage_seen = set()
        self.session["turns"].append(self.turn)

    def finish(self, stamp, duration):
        if self.turn is None:
            return
        self.turn["end"] = stamp
        if isinstance(duration, (float, int)) and duration >= 0:
            self.turn["duration_ms"] = round(duration)
            self.turn["duration_source"] = "provider duration"
        elif stamp is not None and self.turn["start"] is not None:
            self.turn["duration_ms"] = max(0, stamp - self.turn["start"])
            self.turn["duration_source"] = "completion timestamp"
        self.turn = None

    def call(self, ident, name, args, stamp, line):
        if not ident or ident in self.calls:
            return
        if self.turn is None:
            self.begin("", None)
        call = {
            "id": ident,
            "name": name or "unknown",
            "command": _command(args),
            "line": line,
            "result_line": None,
            "result": None,
            "start": stamp,
            "end": None,
            "is_error": None,
        }
        self.turn["calls"].append(call)
        self.calls[ident] = call

    def result(self, ident, output, stamp, line, error=None):
        call = self.calls.get(ident)
        if call is not None and call["result_line"] is None:
            call.update(
                result=_string(output), result_line=line, end=stamp, is_error=error
            )

    def claude(self, row, stamp, line):
        kind = row.get("type")
        if row.get("isSidechain") or kind not in ("user", "assistant", "system"):
            return
        self.session["provider"] = "claude"
        if row.get("version"):
            self.session["agentVersion"] = row["version"]
        for key, field in (("id", "sessionId"), ("cwd", "cwd")):
            if row.get(field):
                self.session[key] = row[field]
        uuid = row.get("uuid")
        if uuid and uuid in self.seen:
            return
        if uuid:
            self.seen.add(uuid)
        if kind == "system":
            if row.get("subtype") == "turn_duration":
                self.finish(stamp, row.get("durationMs"))
            return
        message = row.get("message")
        if not isinstance(message, dict):
            return
        content = message.get("content", [])
        blocks = content if isinstance(content, list) else []
        has_result = False
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if kind == "assistant" and block.get("type") == "tool_use":
                self.call(
                    block.get("id"), block.get("name"), block.get("input"), stamp, line
                )
            if kind == "user" and block.get("type") == "tool_result":
                has_result = True
                self.result(
                    block.get("tool_use_id"),
                    block.get("content"),
                    stamp,
                    line,
                    bool(block.get("is_error")),
                )
        if kind == "assistant" and self.turn is not None:
            self.add_usage(message)
            if message.get("stop_reason") == "end_turn" and any(
                isinstance(block, dict) and block.get("type") == "text"
                for block in blocks
            ):
                self.turn["_final_text_time"] = stamp
            else:
                self.turn.pop("_final_text_time", None)
            for field in ("thinkingDurationMs", "toolInputStreamMs"):
                value = row.get(field)
                if type(value) is int and value >= 0:
                    entry = self.turn["provider_timings"].setdefault(
                        field, {"total_ms": 0, "lines": []}
                    )
                    entry["total_ms"] += value
                    entry["lines"].append(line)
        if kind == "user" and not has_result and not row.get("isMeta"):
            prompt = _text(content)
            if prompt and not prompt.startswith(
                (
                    "<command-name>",
                    "<local-command-",
                    "<command-message>",
                    "<system-reminder>",
                )
            ):
                self.begin(prompt, stamp)

    def add_usage(self, message):
        """Streamed rows repeat a message's id and usage: count each message once."""
        ident, usage = message.get("id"), message.get("usage")
        if message.get("model") and not self.turn["model"]:
            self.turn["model"] = message["model"]
        if not ident or not isinstance(usage, dict) or ident in self.usage_seen:
            return
        self.usage_seen.add(ident)
        for key, field in (
            ("input", "input_tokens"),
            ("output", "output_tokens"),
            ("cache_read", "cache_read_input_tokens"),
            ("cache_write", "cache_creation_input_tokens"),
        ):
            value = usage.get(field)
            if type(value) is int:
                self.turn["usage"][key] += value

    def codex(self, row, stamp, line):
        self.session["provider"] = "codex"
        payload = row.get("payload", {})
        kind, event = row.get("type"), payload.get("type")
        if kind == "session_meta":
            if payload.get("cli_version"):
                self.session["agentVersion"] = payload["cli_version"]
            self.session["id"] = (
                payload.get("id") or payload.get("session_id") or self.session["id"]
            )
            self.session["cwd"] = payload.get("cwd")
        elif kind == "event_msg":
            if event == "task_started":
                turn_id = payload.get("turn_id")
                if self.turn is None or not turn_id or turn_id != self.turn_id:
                    self.begin("", stamp)
                    self.turn_id = turn_id
            elif event in ("task_complete", "turn_aborted"):
                self.finish(stamp, payload.get("duration_ms"))
            elif event == "user_message":
                self.codex_prompt(payload.get("message"), stamp)
            elif event == "item_completed":
                item = payload.get("item", {})
                if isinstance(item, dict) and item.get("type") == "UserMessage":
                    self.codex_prompt(_text(item.get("content")), stamp)
        elif kind == "response_item":
            if event == "message" and payload.get("role") == "user":
                prompt = _text(payload.get("content"))
                if not prompt.startswith(
                    (
                        "# AGENTS.md instructions",
                        "<environment_context>",
                        "<permissions instructions>",
                        "<skills_instructions>",
                    )
                ):
                    self.codex_prompt(prompt, stamp)
            elif event in ("function_call", "custom_tool_call", "local_shell_call"):
                self.call(
                    payload.get("call_id") or payload.get("id"),
                    payload.get("name") or event,
                    payload.get(
                        "arguments", payload.get("input", payload.get("action"))
                    ),
                    stamp,
                    line,
                )
            elif event in ("function_call_output", "custom_tool_call_output"):
                self.result(payload.get("call_id"), payload.get("output"), stamp, line)

    def codex_prompt(self, prompt, stamp):
        if isinstance(prompt, str) and prompt:
            if self.turn is None:
                self.begin(prompt, stamp)
            else:
                self.turn["prompt"] = prompt


def load(path):
    """Parse one transcript, preserving observed input/output and source line numbers."""
    path = Path(path).expanduser()
    reader = _Reader(path)
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line, raw in enumerate(stream, 1):
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            stamp = _timestamp(row.get("timestamp"))
            if row.get("type") in (
                "session_meta",
                "response_item",
                "event_msg",
                "turn_context",
            ):
                if isinstance(row.get("payload"), dict):
                    reader.codex(row, stamp, line)
            else:
                reader.claude(row, stamp, line)
    turns = reader.session["turns"]
    for i, turn in enumerate(turns):
        final_text = turn.pop("_final_text_time", None)
        if turn["end"] is None and final_text is not None:
            turn["end"] = final_text
            if turn["start"] is not None and final_text >= turn["start"]:
                turn["duration_ms"] = final_text - turn["start"]
                turn["duration_source"] = "final assistant message"
        upper = turn["end"]
        if upper is None and i + 1 < len(turns):
            upper = turns[i + 1]["start"]
        turn["tool_ms"] = _tool_time(turn["calls"], turn["start"], upper)
    return reader.session


def _bridge(name):
    return name.startswith(("uip-agent-", "agent-bridge-"))


def discover():
    """Yield plain JSONL rollouts with bridge scratch cwd, including deleted workspaces."""
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    projects = claude / "projects"
    if projects.is_dir():
        for folder in sorted(projects.iterdir()):
            if "-uip-agent-" in folder.name or "-agent-bridge-" in folder.name:
                yield from sorted(folder.glob("*.jsonl"))
    codex = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    for directory in (codex / "sessions", codex / "archived_sessions"):
        for path in sorted(directory.rglob("*.jsonl")):
            # The session_meta header carries cwd even when the workspace was removed.
            # Scan the header alone so unindexed rollouts are found without reading chats.
            try:
                with path.open("rb") as stream:
                    meta = json.loads(stream.readline())
                if isinstance(meta, dict) and meta.get("type") == "session_meta":
                    header = meta.get("payload")
                    cwd = header.get("cwd") if isinstance(header, dict) else None
                    if isinstance(cwd, str) and _bridge(Path(cwd).name):
                        yield path
            except (ValueError, OSError):
                continue
