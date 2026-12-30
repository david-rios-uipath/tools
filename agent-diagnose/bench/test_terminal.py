import json
import tempfile
import unittest
from pathlib import Path

from bench.terminal import steps

ROWS = [
    {"type": "assistant", "timestamp": "2026-12-29T22:31:30.000Z", "message": {"content": [
        {"type": "text", "text": "Checking login."},
        {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "uip login status"}}]}},
    {"type": "user", "timestamp": "2026-12-29T22:31:31.500Z", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "a", "content": "Logged in\n" + "x" * 5000}]}},
    {"type": "assistant", "timestamp": "2026-12-29T22:31:32.000Z", "message": {"content": [
        {"type": "tool_use", "id": "b", "name": "mcp__uip__run-flow", "input": {"path": "f.flow"}}]}},
    {"type": "user", "timestamp": "2026-12-29T22:31:40.000Z", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "b", "is_error": True, "content": [{"type": "text", "text": "boom"}]}]}},
    {"type": "assistant", "isSidechain": True, "timestamp": "2026-12-29T22:31:41.000Z", "message": {"content": [
        {"type": "text", "text": "subagent chatter"}]}},
]
START = 1798583485000  # 2026-12-29T22:31:25.000Z


class StepsTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "t.jsonl"
        self.path.write_text("\n".join(json.dumps(r) for r in ROWS) + "\nnot json\n")

    def test_lines_are_timed_from_the_video_start_in_order(self):
        s = steps(self.path, START)
        self.assertEqual([(x["t"], x["kind"]) for x in s], [
            (5.0, "text"), (5.0, "call"), (6.5, "result"), (7.0, "call"), (15.0, "result")])
        self.assertEqual(s[1]["text"], "$ uip login status")
        self.assertEqual(s[3]["text"], "MCP run-flow {\"path\": \"f.flow\"}")

    def test_long_output_is_cut_and_errors_are_flagged(self):
        s = steps(self.path, START)
        self.assertLess(len(s[2]["text"]), 2100)
        self.assertTrue(s[2]["text"].endswith("…"))
        self.assertEqual((s[4]["text"], s[4]["error"]), ("boom", True))
        self.assertFalse(s[2]["error"])
