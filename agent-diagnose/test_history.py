import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from history import discover, load

FIXTURE = Path(__file__).parent / "fixtures" / "inline-agent.jsonl"


class TranscriptTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, name, rows):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return path

    def test_tool_time_counts_overlapping_calls_once_when_the_agent_edits_a_flow(self):
        session = load(FIXTURE)
        (turn,) = session["turns"]
        self.assertEqual(session["provider"], "claude")
        self.assertEqual(turn["prompt"], "add an inline agent and an end node")
        self.assertEqual(len(turn["calls"]), 21)
        self.assertEqual(turn["duration_ms"], 82033)
        self.assertEqual(turn["tool_ms"], 20703)
        self.assertEqual(
            turn["provider_timings"]["thinkingDurationMs"]["total_ms"], 19349
        )
        self.assertEqual(
            turn["provider_timings"]["toolInputStreamMs"]["total_ms"], 29219
        )
        call = turn["calls"][8]
        self.assertIn("demo.flow changed", call["result"])
        self.assertEqual(
            json.loads(FIXTURE.read_text().splitlines()[call["result_line"] - 1])[
                "message"
            ]["content"][0]["tool_use_id"],
            call["id"],
        )

    def test_unfinished_calls_keep_their_source_when_the_log_ends_mid_write(self):
        record = {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "name": "Bash",
                        "id": "c",
                        "input": {"command": "ls"},
                    }
                ]
            },
        }
        path = self.write("active.jsonl", [record, record])
        with path.open("a") as active:
            active.write('{"type":')
        (turn,) = load(path)["turns"]
        (call,) = turn["calls"]
        self.assertEqual((turn["duration_ms"], turn["tool_ms"]), (None, 0))
        self.assertEqual(
            (call["command"], call["line"], call["result_line"]), ("ls", 1, None)
        )

    def test_codex_pairs_results_with_the_original_call_when_the_next_turn_starts(self):
        def row(kind, second, **payload):
            return {
                "type": kind,
                "timestamp": f"2026-01-01T00:00:{second:02}Z",
                "payload": payload,
            }

        path = self.write(
            "codex.jsonl",
            [
                row("session_meta", 0, id="session", cwd="/tmp/uip-agent-removed"),
                row("event_msg", 1, type="task_started", turn_id="one"),
                row("event_msg", 2, type="user_message", message="Check the flow"),
                row(
                    "response_item",
                    3,
                    type="function_call",
                    arguments='{"cmd":"ls"}',
                    call_id="first",
                    name="exec_command",
                ),
                row("event_msg", 4, type="turn_aborted"),
                row("event_msg", 5, type="task_started", turn_id="two"),
                row(
                    "event_msg",
                    6,
                    type="item_completed",
                    item={
                        "type": "UserMessage",
                        "content": [{"type": "text", "text": "Retry"}],
                    },
                ),
                row(
                    "response_item",
                    7,
                    type="function_call_output",
                    call_id="first",
                    output="demo.flow",
                ),
                row("event_msg", 8, type="task_complete", duration_ms=3001),
            ],
        )
        session = load(path)
        first, second = session["turns"]
        self.assertEqual((session["id"], session["provider"]), ("session", "codex"))
        self.assertEqual(
            (first["prompt"], second["prompt"]), ("Check the flow", "Retry")
        )
        self.assertEqual(first["calls"][0]["result"], "demo.flow")
        self.assertEqual(first["calls"][0]["result_line"], 8)
        self.assertEqual(first["tool_ms"], 1000)
        self.assertEqual(second["duration_ms"], 3001)
        self.assertEqual(second["calls"], [])

    def test_elapsed_time_ends_at_the_final_reply_when_claude_omits_its_duration(self):
        path = self.write(
            "older.jsonl",
            [
                {
                    "type": "user",
                    "message": {"content": "Check the flow"},
                    "timestamp": "2026-01-01T12:00:00Z",
                },
                {
                    "type": "assistant",
                    "message": {
                        "content": [{"type": "text", "text": "Checked"}],
                        "stop_reason": "end_turn",
                    },
                    "timestamp": "2026-01-01T12:00:03Z",
                },
            ],
        )
        (turn,) = load(path)["turns"]
        self.assertEqual(turn["duration_ms"], 3000)
        self.assertEqual(turn["duration_source"], "final assistant message")

    def test_discovery_finds_deleted_workspaces_when_only_history_remains(self):
        claude = self.write("claude/projects/-tmp-uip-agent-example/run.jsonl", [])
        codex = self.write(
            "codex/archived_sessions/run.jsonl",
            [{"type": "session_meta", "payload": {"cwd": "/tmp/uip-agent-gone"}}],
        )
        self.write(
            "codex/sessions/2026/unrelated.jsonl",
            [{"type": "session_meta", "payload": {"cwd": "/home/me/other"}}],
        )
        self.write("claude/projects/-tmp-other/run.jsonl", [])
        with patch.dict(
            os.environ,
            {
                "CLAUDE_CONFIG_DIR": str(self.root / "claude"),
                "CODEX_HOME": str(self.root / "codex"),
            },
        ):
            self.assertEqual(set(discover()), {claude, codex})


if __name__ == "__main__":
    unittest.main()


class UsageTests(unittest.TestCase):
    def test_token_usage_is_summed_once_per_assistant_message(self):
        from bench.fixtures.build import UNVERIFIED, transcript

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.jsonl"
            path.write_text(transcript(UNVERIFIED))
            (turn,) = load(path)["turns"]
        self.assertEqual(turn["usage"], {"input": 5, "output": 250, "cache_read": 2000, "cache_write": 100})
        self.assertEqual(turn["model"], "claude-sonnet-5-6")
