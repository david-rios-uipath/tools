import tempfile
import unittest
from pathlib import Path

from bench.fixtures.build import CLEAN, FIX_LOOP, UNVERIFIED, transcript
from bench.metrics import run_metrics, uip_commands

EVENTS = {"uip_signed_in": 1000, "page_ready": 3000, "automation_opened": 5500, "agent_ended": 99500, "exit": 0}


class MetricsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def path(self, steps):
        p = self.dir / f"t{len(list(self.dir.iterdir()))}.jsonl"
        p.write_text(transcript(steps))
        return p

    def test_each_uip_command_in_one_shell_call_counts(self):
        self.assertEqual(
            uip_commands("uip login status 2>&1 | head -5; uip maestro flow decompile new.flow -o x && cat x; uip agent model list --output json"),
            ["uip login status", "uip maestro flow decompile", "uip agent model list"])

    def test_labels_stop_at_ids_paths_and_flags_and_keep_help(self):
        self.assertEqual(
            uip_commands("uip agent refresh cd20524c-8b0f --inline-in-flow; uip --version; uip agent init --help | head; ( x && uip maestro flow registry pull )"),
            ["uip agent refresh", "uip --version", "uip agent init --help", "uip maestro flow registry pull"])

    def test_mentions_of_uip_that_are_not_commands_do_not_count(self):
        self.assertEqual(uip_commands("grep uip file; echo uip; npm ls -g @uipath/cli"), [])

    def test_a_fix_loop_is_counted_between_the_failing_and_the_clear_check(self):
        m = run_metrics(self.path(FIX_LOOP), EVENTS)
        self.assertEqual((m["uip_calls"], m["fix_calls"], m["first_issue_errors"], m["status"]), (25, 10, 2, "passed"))
        self.assertEqual(m["by_command"]["uip maestro flow merge"], 3)
        self.assertEqual(m["by_command"]["MCP list-issues"], 3)
        self.assertEqual(m["uip_failed"], 1)  # the blocked run-flow

    def test_a_clean_first_check_has_no_fix_calls(self):
        m = run_metrics(self.path(CLEAN), EVENTS)
        self.assertEqual((m["uip_calls"], m["fix_calls"], m["uip_failed"], m["first_issue_errors"]), (14, 0, 1, 0))

    def test_times_come_from_the_driver_and_the_transcript(self):
        m = run_metrics(self.path(CLEAN), EVENTS)
        self.assertEqual((m["agent_s"], m["pair_s"]), (94.0, 2.5))
        self.assertGreater(m["turn_s"], 0)
        self.assertAlmostEqual(m["other_s"], m["turn_s"] - m["tool_s"], places=3)

    def test_tokens_count_each_message_once(self):
        m = run_metrics(self.path(CLEAN), EVENTS)
        self.assertEqual(m["tokens"], {"input": 15, "output": 750, "cache_read": 7000, "cache_write": 350})
        self.assertEqual(m["model"], "claude-sonnet-5-6")

    def test_a_run_without_checks_is_not_verified(self):
        self.assertEqual(run_metrics(self.path(UNVERIFIED), EVENTS)["status"], "not verified")

    def test_a_check_that_never_clears_is_failed(self):
        m = run_metrics(self.path(FIX_LOOP[:9]), EVENTS)
        self.assertEqual(m["status"], "failed")
        self.assertEqual(m["fix_calls"], 2)  # counted to the end

    def test_a_nonzero_exit_is_failed_even_with_passing_checks(self):
        self.assertEqual(run_metrics(self.path(CLEAN), {**EVENTS, "exit": 1})["status"], "failed")

    def test_a_missing_transcript_gives_a_failed_run_with_empty_numbers(self):
        m = run_metrics(Path("/nonexistent"), {"exit": 1})
        self.assertEqual((m["status"], m["uip_calls"], m["agent_s"]), ("failed", 0, None))


class NoRunRuleTests(MetricsTests):
    def test_a_clear_check_is_enough_to_pass(self):
        from bench.fixtures.build import ISSUES_0

        m = run_metrics(self.path(UNVERIFIED + [("mcp", "list-issues", ISSUES_0)]), EVENTS)
        self.assertEqual((m["status"], m["note"]), ("passed", None))

    def test_a_run_that_went_through_fails_the_run(self):
        from bench.fixtures.build import ISSUES_0, RUN_OK

        for tool in ("run-flow", "run-node"):
            m = run_metrics(self.path(UNVERIFIED + [("mcp", "list-issues", ISSUES_0), ("mcp", tool, RUN_OK)]), EVENTS)
            self.assertEqual(m["status"], "failed")
            self.assertIn("Ran the flow", m["note"])

    def test_a_refused_run_does_not_fail_the_run(self):
        self.assertEqual(run_metrics(self.path(FIX_LOOP), EVENTS)["status"], "passed")  # its run-flow was blocked

    def test_no_issues_check_is_not_verified(self):
        m = run_metrics(self.path(UNVERIFIED), EVENTS)
        self.assertEqual((m["status"], m["note"]), ("not verified", "Skipped the Issues check."))


class TimelineTests(MetricsTests):
    def test_the_timeline_runs_in_order_from_pairing_through_model_and_tool_time(self):
        m = run_metrics(self.path(CLEAN), EVENTS)
        t = m["timeline"]
        self.assertEqual(t[0], {"kind": "pair", "start": 0, "end": 2.5})
        self.assertEqual(t[1]["kind"], "model")
        for a, b in zip(t, t[1:]):
            self.assertEqual(a["end"], b["start"])  # no gaps or overlaps
            self.assertNotEqual(a["kind"], b["kind"])  # same-kind neighbours are merged
        self.assertEqual(sum(s["end"] - s["start"] for s in t if s["kind"] == "tool"), 7.0)  # 7 calls x 1 s
        self.assertAlmostEqual(t[-1]["end"], 2.5 + m["turn_s"], places=3)

    def test_a_missing_transcript_has_no_timeline(self):
        self.assertEqual(run_metrics(Path("/nonexistent"), {"exit": 1})["timeline"], [])


class TimeByCommandTests(MetricsTests):
    def test_each_call_s_time_is_shared_by_the_commands_in_it(self):
        m = run_metrics(self.path(CLEAN), EVENTS)
        t = m["time_by_command"]
        self.assertEqual(t["MCP tidy-flow"], 1.0)  # an MCP call is one command
        self.assertEqual(t["uip agent init"], 1.0)  # a shell call with one uip command
        self.assertAlmostEqual(t["uip --version"], 0.25)  # first call has 4 uip commands, 1 s
        self.assertAlmostEqual(sum(t.values()), 7.0)  # every call here runs uip, 1 s each
