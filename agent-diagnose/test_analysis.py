import unittest

from analysis import inspect_turn, summarize, union_ms


class AnalysisTest(unittest.TestCase):
    def test_overlaps_count_once_when_two_findings_cover_the_same_turn(self):
        turn = {
            "findings": [
                {"rule": "a", "window": [0, 5]},
                {"rule": "b", "window": [3, 8]},
            ]
        }
        report = summarize([{"turns": [turn], "id": "s", "path": "p"}])
        self.assertEqual(report["recovery_ms"], 8)
        self.assertEqual(union_ms([[0, None]]), 0)

    def test_recovery_ends_when_a_merge_of_the_same_original_succeeds(self):
        def call(original, result, i):
            return {
                "command": "uip maestro flow merge src --original " + original,
                "name": "Bash",
                "result": result,
                "line": i,
                "result_line": i + 1,
                "start": i,
                "end": i + 1,
            }

        calls = [
            call("a.flow", '{"Code":"MERGE_ORIGINAL_CHANGED"}', 1),
            call("b.flow", "flow-merge: wrote b.flow (3 nodes, 2 edges)", 5),
            call("a.flow", "flow-merge: wrote merged.flow (3 nodes, 2 edges)", 9),
        ]
        findings = inspect_turn({"calls": calls})
        self.assertEqual(findings[0]["window"], [1, 10])
        self.assertEqual(findings[1]["rule"], "Alternate merge destination")


class TraceTest(unittest.TestCase):
    def test_reload_identifies_the_changed_field_when_a_previous_value_returns(self):
        from diagnose import trace_findings

        def event(kind, before, after):
            return {
                "kind": kind,
                "evidence": "editor-probe",
                "sourceType": "bridge-companion",
                "fields": [
                    {
                        "nodeId": "hashednode",
                        "field": "systemPrompt",
                        "before": before,
                        "after": after,
                    }
                ],
            }

        first = event("editor.merge", "aaa", "bbb")
        second = event("editor.reload", "bbb", "aaa")
        findings = trace_findings([first, second])
        self.assertEqual(findings[-1]["rule"], "Field returned to an earlier value")
        self.assertEqual(findings[-1]["trace"], [first, second])

    def test_conflict_note_and_canvas_gesture_keep_their_own_evidence(self):
        from diagnose import trace_findings

        events = [
            {
                "kind": "ui.gesture",
                "fields": [{"nodeId": "abc", "field": "userPrompt"}],
            },
            {
                "kind": "editor.merge",
                "evidence": "wire-clash",
                "fields": [{"nodeId": "abc", "field": "userPrompt"}],
            },
        ]
        self.assertEqual(
            [f["trace"] for f in trace_findings(events)], [[events[0]], [events[1]]]
        )


class ReportTest(unittest.TestCase):
    def test_a_reused_folder_only_matches_a_recording_for_the_same_provider_and_time(
        self,
    ):
        from pathlib import Path

        from diagnose import make_report
        from history import load

        session = load(Path(__file__).parent / "fixtures/inline-agent.jsonl")
        start = session["turns"][0]["start"]

        def group(agent, stamp):
            return [
                {
                    "kind": "bridge.start",
                    "agent": agent,
                    "timestamp": stamp,
                    "cwd": session["cwd"],
                },
                {"kind": "bridge.stop", "timestamp": stamp + 500},
            ]

        for groups in (
            [group("codex", start)],
            [group("claude", start - 10000)],
            [group("claude", start), group("claude", start)],
        ):
            self.assertEqual(
                make_report(session, groups)["coverage"], "transcript only"
            )
        self.assertEqual(
            make_report(session, [group("claude", start)])["coverage"], "partial trace"
        )
