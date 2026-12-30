import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import runner, store

INPUTS = {"versions": [{"cli": "1.208.0"}, {"cli": "1.209.0"}], "prompt": "make a flow", "runs": 5,
          "model": "claude-sonnet-5-6", "timeout_s": 600}


class FakeOps:
    def __init__(self, fail=(), build_fails=False, slow=0.0):
        self.fail, self.build_fails, self.slow = set(fail), build_fails, slow
        self.lock = threading.Lock()
        self.running, self.max_running, self.max_per_side, self.started = [], 0, 0, []
        self.removed = 0
        self.kept, self.pruned = None, threading.Event()

    def ensure_machine(self):
        pass

    def build_image(self, side, log):
        if self.build_fails:
            raise RuntimeError("npm could not install @uipath/cli@1.209.0")
        return "agent-bench:" + side.cli

    def resolved_versions(self, tag):
        return {"cli": tag.split(":")[1], "skills": "1.208.0", "sdk": "6", "claude": "2"}

    def sign_in(self, tag):
        pass

    def run_one(self, tag, prompt, model, timeout_s, out, name):
        side = name.split("-")[-2]
        with self.lock:
            self.started.append(name)
            self.running.append(side)
            self.max_running = max(self.max_running, len(self.running))
            self.max_per_side = max(self.max_per_side, self.running.count(side))
        time.sleep(self.slow)
        with self.lock:
            self.running.remove(side)
        if name.endswith(tuple(self.fail)):
            return {"status": "failed", "reason": "pairing timed out"}
        return {"status": "ok", "reason": None, "exit": 0, "automation_opened": 0, "agent_ended": 1000,
                "url": "https://maestro.alpha.uipath.com/automations/s1/edit"}

    def remove_containers(self, prefix="ab-"):
        self.removed += 1

    def prune_images(self, keep):
        self.kept = keep
        self.pruned.set()


def wait_done(cid, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        c = store.load_comparison(cid)
        if c["status"] in ("done", "stopped", "interrupted"):
            return c
        time.sleep(0.01)
    raise AssertionError("comparison did not finish")


class RunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for target, value in ((store, Path(tmp.name)),):
            p = patch.object(target, "ROOT", value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(runner, "parse_side", lambda data: runner.Side(data["cli"], None, "6", "2"))
        p.start()
        self.addCleanup(p.stop)

    def test_five_runs_per_side_all_complete_and_never_more_than_one_per_side_at_once(self):
        ops = FakeOps(slow=0.02)
        c = wait_done(runner.start(INPUTS, ops=ops))
        self.assertEqual(c["status"], "done")
        self.assertEqual(len(ops.started), 10)
        self.assertEqual((ops.max_running, ops.max_per_side), (2, 1))
        self.assertEqual({r["status"] for r in c["runs_state"]}, {"failed"})  # fake runs have no transcript
        self.assertEqual(c["sides"]["b"]["resolved"]["cli"], "1.209.0")

    def test_three_versions_run_side_by_side_in_order(self):
        c = wait_done(runner.start({**INPUTS, "runs": 2, "versions": [{"cli": "1"}, {"cli": "2"}, {"cli": "3"}]}, ops=FakeOps()))
        self.assertEqual(list(c["sides"]), ["a", "b", "c"])
        self.assertEqual(sorted((r["side"], r["n"]) for r in c["runs_state"]), [(s, n) for s in "abc" for n in (1, 2)])
        self.assertEqual(c["sides"]["c"]["resolved"]["cli"], "3")
        for run in c["runs_state"]:
            self.assertLessEqual(run["started"], run["ended"])  # the UI shows elapsed time

    def test_a_failed_run_is_kept_and_not_retried(self):
        ops = FakeOps(fail=["a-2"])
        c = wait_done(runner.start(INPUTS, ops=ops))
        self.assertEqual(len(ops.started), 10)
        run = next(r for r in c["runs_state"] if (r["side"], r["n"]) == ("a", 2))
        self.assertEqual((run["status"], run["reason"]), ("failed", "pairing timed out"))

    def test_a_build_failure_ends_the_comparison_before_any_run(self):
        ops = FakeOps(build_fails=True)
        c = wait_done(runner.start(INPUTS, ops=ops))
        self.assertEqual(ops.started, [])
        self.assertEqual(c["status"], "stopped")
        self.assertIn("npm could not install", c["reason"])

    def test_stop_prevents_queued_runs_from_starting(self):
        ops = FakeOps(slow=0.2)
        cid = runner.start(INPUTS, ops=ops)
        time.sleep(0.1)
        runner.stop(cid, ops=ops)
        c = wait_done(cid)
        self.assertEqual(c["status"], "stopped")
        self.assertLessEqual(len(ops.started), 4)
        self.assertTrue(all(r["status"] != "queued" for r in c["runs_state"]))

    def test_recover_marks_interrupted_runs_and_removes_containers(self):
        c = store.new_comparison({**INPUTS, "sides": {}})
        c.update(status="running", runs_state=[{"side": "a", "n": 1, "status": "running"},
                                              {"side": "b", "n": 1, "status": "queued"},
                                              {"side": "a", "n": 2, "status": "passed"}])
        store.save_comparison(c)
        ops = FakeOps()
        runner.recover(ops=ops)
        c = store.load_comparison(c["id"])
        self.assertEqual(c["status"], "interrupted")
        self.assertEqual([r["status"] for r in c["runs_state"]], ["interrupted", "interrupted", "passed"])
        self.assertEqual(ops.removed, 1)

    def test_a_finished_comparison_keeps_only_the_latest_two_comparisons_images(self):
        for cli in ("old", "mid"):
            store.save_comparison({**store.new_comparison({**INPUTS, "sides": {"b": {"tag": f"agent-bench:{cli}"}}}),
                                   "status": "done"})
            time.sleep(0.002)  # distinct created times
        ops = FakeOps()
        wait_done(runner.start(INPUTS, ops=ops))
        self.assertTrue(ops.pruned.wait(2))
        self.assertEqual(ops.kept, {"agent-bench:1.208.0", "agent-bench:1.209.0", "agent-bench:mid"})

    def test_a_failed_build_still_prunes_its_leftovers(self):
        ops = FakeOps(build_fails=True)
        wait_done(runner.start(INPUTS, ops=ops))
        self.assertTrue(ops.pruned.wait(2))

    def test_nothing_is_pruned_while_another_comparison_is_building(self):
        store.new_comparison({**INPUTS, "sides": {}})  # status "building"
        ops = FakeOps()
        runner.recover(ops=ops)  # marks it interrupted, so pruning may run
        self.assertTrue(ops.pruned.is_set())
        store.new_comparison({**INPUTS, "sides": {}})
        ops = FakeOps()
        runner._prune(ops)
        self.assertFalse(ops.pruned.is_set())

    def test_invalid_inputs_are_refused(self):
        one, four = [{"cli": "1"}], [{"cli": "1"}] * 4
        for bad in ({"runs": 0}, {"runs": 21}, {"prompt": "  "}, {"timeout_s": 10}, {"model": "a b"},
                    {"versions": one}, {"versions": four}, {"versions": None}):
            with self.assertRaises(ValueError):
                runner.start({**INPUTS, **bad}, ops=FakeOps())


class DeleteAutomationsTests(RunnerTests):
    def test_runs_without_a_url_are_skipped_and_deleted_runs_are_marked(self):
        a, b = "00000000-0000-4000-8000-000000000002", "95963492-0000-4000-8000-000000000001"
        c = store.new_comparison({**INPUTS, "sides": {"a": {"tag": "agent-bench:1"}, "b": {"tag": "agent-bench:2"}}})
        base = "https://maestro.alpha.uipath.com/automations/"
        c["runs_state"] = [
            {"side": "a", "n": 1, "status": "passed", "url": base + a + "/edit?project=p", "deleted": False},
            {"side": "b", "n": 1, "status": "failed", "url": None, "deleted": False},
            {"side": "b", "n": 2, "status": "passed", "url": base + b + "/edit", "deleted": False},
            {"side": "a", "n": 2, "status": "passed", "url": "https://evil.example/automations/" + a + "/edit", "deleted": False},
        ]
        c["status"] = "done"
        store.save_comparison(c)
        seen = []

        def deleter(tag, ids):
            seen.append(ids)
            return {a: True, b: False}

        result = runner.delete_automations(c["id"], deleter=deleter)
        self.assertEqual(seen, [[a, b]])
        self.assertEqual(result, {"deleted": 1, "failed": 1})
        runs = store.load_comparison(c["id"])["runs_state"]
        self.assertEqual([r["deleted"] for r in runs], [True, False, False, False])


class RobustnessTests(RunnerTests):
    def test_a_crash_while_recording_a_run_fails_only_that_run(self):
        real = runner.run_metrics
        calls = []

        def flaky(*a):
            calls.append(1)
            if len(calls) == 1:
                raise KeyError("boom")
            return real(*a)

        with patch.object(runner, "run_metrics", flaky):
            c = wait_done(runner.start(INPUTS, ops=FakeOps()))
        reasons = [r["reason"] or "" for r in c["runs_state"]]
        self.assertEqual(sum("boom" in x for x in reasons), 1)
        self.assertFalse(any("Stopped" in x for x in reasons))

    def test_a_recorded_url_that_is_not_an_automation_is_dropped(self):
        ops = FakeOps()
        original = ops.run_one

        def bad(*a, **k):
            return {**original(*a, **k), "url": "javascript:alert(1)"}

        ops.run_one = bad
        c = wait_done(runner.start(INPUTS, ops=ops))
        self.assertEqual({r["url"] for r in c["runs_state"]}, {None})

    def test_deleting_while_runs_are_going_is_refused(self):
        c = store.new_comparison({**INPUTS, "sides": {}})
        c["status"] = "running"
        store.save_comparison(c)
        with self.assertRaises(ValueError):
            runner.delete_automations(c["id"], deleter=lambda tag, ids: {})


class PhaseTests(RunnerTests):
    def test_each_step_records_when_it_started_and_ended(self):
        c = wait_done(runner.start(INPUTS, ops=FakeOps()))
        self.assertEqual([p["name"] for p in c["phases"]], ["build", "sign_in", "runs"])
        for p in c["phases"]:
            self.assertLessEqual(p["started"], p["ended"])


class NoteTests(RunnerTests):
    def test_a_not_verified_run_carries_its_reason(self):
        with patch.object(runner, "run_metrics", lambda *a: {"status": "not verified", "note": "Skipped the test run: the flow was never run."}):
            with patch.object(runner.Path, "exists", lambda self: True):
                c = wait_done(runner.start(INPUTS, ops=FakeOps()))
        self.assertEqual({r["reason"] for r in c["runs_state"]}, {"Skipped the test run: the flow was never run."})
