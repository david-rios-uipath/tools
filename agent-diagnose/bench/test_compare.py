import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import store
from bench.compare import report

PINS = {"cli": "1.208.0", "skills": "1.208.0", "sdk": "6.141.13", "claude": "2.1.358"}


def metrics(calls, time, fix=0, errors=0, out=1000, status="passed"):
    return {"uip_calls": calls, "agent_s": time, "fix_calls": fix, "first_issue_errors": errors,
            "tokens": {"input": 1, "output": out, "cache_read": 0, "cache_write": 0},
            "by_command": {"uip maestro flow merge": calls // 5, "MCP list-issues": 1},
            "tool_s": time / 2, "other_s": time / 2, "pair_s": 2.0, "status": status}


def comparison(before_calls=(25,), after_calls=(14,), before_time=None, after_time=None,
               after_status="passed", skills=("1.208.0", "1.208.0"), fix=((0,), (0,))):
    runs = []
    for side, calls, times, status, fixes in (
        ("before", before_calls, before_time, "passed", fix[0]),
        ("after", after_calls, after_time, after_status, fix[1]),
    ):
        times = times or [100] * len(calls)
        for n, c in enumerate(calls or [0], 1):
            st = status if calls else after_status
            m = metrics(c, times[n - 1] if n <= len(times) else 100, fix=fixes[(n - 1) % len(fixes)], status=st)
            runs.append({"side": side, "n": n, "status": st, "metrics": m})
    return {"id": "x", "prompt": "p", "runs": len(before_calls),
            "sides": {"before": {"resolved": {**PINS, "skills": skills[0]}},
                      "after": {"resolved": {**PINS, "cli": "1.209.0", "skills": skills[1]}}},
            "runs_state": runs}


class ReportTests(unittest.TestCase):
    def row(self, r, measure):
        return next(h for h in r["headline"] if h["measure"] == measure)

    def test_medians_changes_and_ranges(self):
        r = report(comparison(before_calls=[25, 27, 24, 30, 25], after_calls=[14, 15, 14, 13, 16]))
        row = self.row(r, "uip calls")
        self.assertEqual((row["values"], row["changes"], row["ranges"]["before"]),
                         ({"before": 25, "after": 14}, {"after": "-44%"}, "24 to 30"))

    def test_headline_measures_come_in_order(self):
        self.assertEqual([h["measure"] for h in report(comparison())["headline"]],
                         ["uip calls", "Fix calls", "Errors in the first Issues check", "Agent time", "Tokens (output)", "Runs passed"])

    def test_a_side_with_no_completed_runs_reports_that_and_does_not_crash(self):
        r = report(comparison(before_calls=[25], after_calls=[], after_status="failed"))
        self.assertEqual(r["completed"], {"before": 1, "after": 0})
        self.assertIsNone(r["headline"][0]["values"]["after"])
        self.assertIsNone(r["headline"][0]["changes"]["after"])
        self.assertIn("no completed runs", r["trust"])

    def test_overlapping_time_ranges_are_called_out(self):
        self.assertIn("overlap", report(comparison(before_calls=[25, 25, 25], after_calls=[14, 14, 14],
                                                   before_time=[90, 130, 110], after_time=[100, 120, 105]))["trust"])

    def test_separate_time_ranges_are_called_out(self):
        r = report(comparison(before_calls=[25, 25, 25], after_calls=[14, 14, 14], before_time=[120, 130, 125], after_time=[60, 70, 65]))
        self.assertIn("Every after run was faster than every before run", r["trust"])

    def test_a_zero_before_median_gives_a_difference_not_a_percentage(self):
        row = self.row(report(comparison(fix=((0,), (0,)))), "Fix calls")
        self.assertEqual(row["changes"]["after"], "0")
        row = self.row(report(comparison(fix=((10,), (0,)))), "Fix calls")
        self.assertEqual(row["changes"]["after"], "-10")

    def test_runs_passed_counts_all_runs_on_each_side(self):
        row = self.row(report(comparison(before_calls=[25, 25], after_calls=[14, 14], after_status="not verified")), "Runs passed")
        self.assertEqual(row["values"], {"before": "2 of 2", "after": "0 of 2"})

    def test_calls_by_command_are_sorted_by_the_larger_side(self):
        r = report(comparison(before_calls=[25], after_calls=[14]))
        self.assertEqual(r["by_command"][0], {"command": "uip maestro flow merge", "calls": {"before": 5, "after": 2},
                                              "seconds": {"before": 0, "after": 0}})

    def test_three_versions_each_compare_against_the_first(self):
        c = comparison(before_calls=[20, 20, 20], after_calls=[10, 10, 10], before_time=[100] * 3, after_time=[50] * 3)
        c["sides"] = {"a": c["sides"]["before"], "b": c["sides"]["after"], "c": c["sides"]["after"]}
        for r in c["runs_state"]:
            r["side"] = {"before": "a", "after": "b"}[r["side"]]
        c["runs_state"] += [{**r, "side": "c", "metrics": {**r["metrics"], "uip_calls": 30, "agent_s": 100}}
                            for r in c["runs_state"] if r["side"] == "b"]
        r = report(c)
        self.assertEqual(r["sides"], ["a", "b", "c"])
        row = self.row(r, "uip calls")
        self.assertEqual((row["values"], row["changes"]), ({"a": 20, "b": 10, "c": 30}, {"b": "-50%", "c": "+50%"}))
        self.assertIn("3 of 3 A runs, 3 of 3 B runs and 3 of 3 C runs completed.", r["trust"])
        self.assertIn("Every B run was faster than every A run.", r["trust"])
        self.assertIn("The C and A time ranges overlap", r["trust"])


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(store, "ROOT", Path(tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_comparison_round_trips_and_lists_newest_first(self):
        a = store.new_comparison({"prompt": "a"})
        b = store.new_comparison({"prompt": "b"})
        b["status"] = "done"
        store.save_comparison(b)
        self.assertEqual(store.load_comparison(b["id"])["status"], "done")
        self.assertEqual([c["id"] for c in store.list_comparisons()], [b["id"], a["id"]])

    def test_an_id_that_is_not_a_comparison_id_is_refused(self):
        with self.assertRaises(KeyError):
            store.load_comparison("../etc")

    def test_run_folders_live_under_the_comparison(self):
        c = store.new_comparison({"prompt": "a"})
        self.assertEqual(store.run_dir(c["id"], "before", 2), store.ROOT / c["id"] / "runs" / "before-2")
        with self.assertRaises(ValueError):
            store.run_dir(c["id"], "../x", 1)


class TrustTests(unittest.TestCase):
    def test_one_run_per_side_is_too_few_to_call_a_time_difference(self):
        r = report(comparison(before_calls=[25], after_calls=[14], before_time=[130], after_time=[60]))
        self.assertNotIn("Every after run", r["trust"])
        self.assertIn("too few", r["trust"])

    def test_a_side_with_more_failures_gets_a_warning_about_medians(self):
        c = comparison(before_calls=[25, 25, 25, 25], after_calls=[14, 14, 14, 14])
        c["runs_state"][-1]["status"] = "failed"
        self.assertIn("only completed runs", report(c)["trust"])


class TimelinePickTests(unittest.TestCase):
    def test_each_side_shows_the_timeline_of_its_median_length_run(self):
        c = comparison(before_calls=[25, 25, 25], after_calls=[14, 14, 14], before_time=[90, 130, 110], after_time=[60, 70, 65])
        for r in c["runs_state"]:
            r["metrics"]["timeline"] = [{"kind": "model", "start": 0, "end": r["metrics"]["agent_s"]}]
        t = report(c)["timelines"]
        self.assertEqual((t["before"]["n"], t["after"]["n"]), (3, 3))
        self.assertEqual(t["before"]["segments"][0]["end"], 110)


class TimeByCommandReportTests(unittest.TestCase):
    def test_rows_carry_median_seconds_per_side(self):
        c = comparison(before_calls=[25, 25, 25], after_calls=[14, 14, 14])
        for r in c["runs_state"]:
            r["metrics"]["time_by_command"] = {"uip maestro flow merge": 4.0 if r["side"] == "before" else 1.0}
        row = next(r for r in report(c)["by_command"] if r["command"] == "uip maestro flow merge")
        self.assertEqual(row["seconds"], {"before": 4.0, "after": 1.0})
