import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import podman


class Fake:
    """Records podman argv lists; answers a few commands."""

    def __init__(self, exists=True, start_raises=None, images="", plant=None):
        self.calls, self.exists, self.start_raises, self.images = [], exists, start_raises, images
        self.plant = plant

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        out = ""
        code = 0
        if argv[:3] == ["podman", "image", "exists"]:
            code = 0 if self.exists else 1
        if argv[:2] == ["podman", "start"] and self.start_raises:
            raise self.start_raises
        if argv[:2] == ["podman", "images"]:
            out = self.images
        if argv[:2] == ["podman", "cp"] and argv[2].endswith(":/out/deleted.json"):
            ids = json.loads(kw["env"]["DELETE_IDS"])
            (Path(argv[3]) / "deleted.json").write_text(json.dumps({i: True for i in ids}))
        if argv[:2] == ["podman", "cp"] and argv[2].endswith(":/out/."):
            dest = Path(argv[3])
            (dest / "events.json").write_text(json.dumps({"automation_opened": 1, "agent_ended": 2, "exit": 0}))
            (dest / "agent.txt").write_text("done with sk-ant-oat-SECRET")
            (dest / "transcript.jsonl").write_text(json.dumps({"text": "got v1.REFRESH-SECRET-abcdefgh back"}))
            (dest / "trap.log").mkdir()
            (dest / "flags.json").write_text(json.dumps({"canvas.url": "https://flag-value.example/long"}))
            (dest / "run.log").write_text("cookie COOKIE-SECRET-0123456789 flag true org 00000000-0000-4000-8000-00000000c0de")
            if self.plant:
                (dest / "planted.txt").symlink_to(self.plant)
        return subprocess.CompletedProcess(argv, code, out, "")


class PodmanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        config = self.root / "config"
        config.mkdir()
        (config / "claude-token").write_text("sk-ant-oat-SECRET")
        (config / "alpha-auth.json").write_text(json.dumps({"cookies": [
            {"name": "session", "value": "COOKIE-SECRET-0123456789"},
            {"name": "flag", "value": "true"},
            {"name": "org", "value": "00000000-0000-4000-8000-00000000c0de"}],
            "origins": [{"origin": "https://alpha.uipath.com", "localStorage": [
                {"name": "@@auth0spajs@@", "value": json.dumps({"body": {"refresh_token": "v1.REFRESH-SECRET-abcdefgh"}})},
                {"name": "flow:platform-flags:x", "value": json.dumps({"canvas.url": "https://flag-value.example/long"})}]}]}))
        patcher = patch.object(podman, "CONFIG", config)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_ensure_machine_rejects_a_small_disk(self):
        def fake(size):
            def run(argv, **kw):
                out = json.dumps([{"Name": "agent-bench*", "Running": True}]) if argv[1] == "machine" else str(size)
                return subprocess.CompletedProcess(argv, 0, out, "")
            return run
        with self.assertRaisesRegex(RuntimeError, "has 9 GiB of disk"):
            podman.ensure_machine(fake(10_200_000_000))
        podman.ensure_machine(fake(20_869_787_648))

    def fake_run_one(self, **kw):
        fake = Fake(**kw)
        out = self.root / "out"
        out.mkdir(exist_ok=True)
        result = podman.run_one("agent-bench:abc", "make a flow", "claude-sonnet-5-6", 600, out, "ab-x-before-1", run=fake)
        return fake.calls, result, out

    def test_a_run_never_mounts_host_folders_and_turns_ipv6_off(self):
        calls, _, _ = self.fake_run_one()
        create = next(c for c in calls if c[:2] == ["podman", "create"])
        self.assertNotIn("-v", create)
        self.assertNotIn("--volume", create)
        self.assertIn("net.ipv6.conf.all.disable_ipv6=1", create)
        self.assertIn("net.ipv6.conf.default.disable_ipv6=1", create)
        self.assertIn("--shm-size=1g", create)
        self.assertIn("--init", create)

    def test_the_token_is_passed_by_name_never_by_value(self):
        calls, _, _ = self.fake_run_one()
        self.assertFalse(any("sk-ant-oat-SECRET" in part for c in calls for part in c))
        create = next(c for c in calls if c[:2] == ["podman", "create"])
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", create)

    def test_the_container_is_removed_when_the_run_times_out(self):
        calls, result, _ = self.fake_run_one(start_raises=subprocess.TimeoutExpired("podman", 1))
        self.assertEqual(calls[-1][:3], ["podman", "rm", "-f"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("time limit", result["reason"])

    def test_a_finished_run_returns_its_events_and_saved_logs_have_the_token_removed(self):
        _, result, out = self.fake_run_one()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["exit"], 0)
        self.assertNotIn("sk-ant-oat-SECRET", (out / "agent.txt").read_text())

    def test_saved_logs_have_the_sign_in_cookies_removed_but_keep_short_values_and_ids(self):
        _, _, out = self.fake_run_one()
        self.assertEqual((out / "run.log").read_text(),
                         "cookie [redacted] flag true org 00000000-0000-4000-8000-00000000c0de")
        self.assertNotIn("REFRESH-SECRET", (out / "transcript.jsonl").read_text())
        self.assertIn("flag-value.example", (out / "flags.json").read_text())

    def test_saved_logs_have_secrets_removed(self):
        self.assertEqual(podman.redact("a sk-ant-oat-X b pw", ["sk-ant-oat-X", "pw"]), "a [redacted] b [redacted]")
        self.assertEqual(podman.redact("text", ["", None]), "text")

    def test_tokens_minted_in_the_container_are_removed(self):
        jwt = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXZhbHVl"
        self.assertEqual(podman.redact(f"token {jwt} end", []), "token [redacted] end")
        self.assertEqual(podman.redact("Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123", []), "Authorization: [redacted]")
        self.assertEqual(podman.redact('{"refresh_token": "opaque"}', []), '{"[redacted]}')
        nested = json.dumps({"text": json.dumps({"refresh_token": "opaque", "ok": 1})})
        self.assertNotIn("opaque", podman.redact(nested, []))
        self.assertIn('ok', podman.redact(nested, []))
        self.assertEqual(podman.redact("UIPATH_REFRESH_TOKEN=opaque rest", []), "[redacted] rest")
        self.assertEqual(podman.redact('say \\"pw\\" x', ['"pw"']), "say [redacted] x")

    def test_an_existing_image_is_not_rebuilt(self):
        fake = Fake(exists=True)
        from bench.sides import Side
        tag = podman.build_image(Side("1.2.3", None, "6.1.1", "2.1.3"), self.root / "build.log", run=fake)
        self.assertTrue(tag.startswith("agent-bench:"))
        self.assertFalse(any(c[:2] == ["podman", "build"] for c in fake.calls))

    def test_a_missing_image_is_built_with_the_side_pins(self):
        fake = Fake(exists=False)
        from bench.sides import Side
        podman.build_image(Side("1.2.3", None, "6.1.1", "2.1.3"), self.root / "build.log", run=fake)
        build = next(c for c in fake.calls if c[:2] == ["podman", "build"])
        for arg in ("UIP=1.2.3", "SKILLS=", "SDK=6.1.1", "CLAUDE=2.1.3"):
            self.assertIn(arg, build)

    def test_a_dev_build_installs_from_github_with_the_token_as_a_secret(self):
        fake = Fake(exists=False)
        from bench.sides import Side
        seen = {}
        real = fake.__call__

        def spy(argv, **kw):
            if argv[:2] == ["podman", "build"]:
                src = argv[argv.index("--secret") + 1].split("src=")[1]
                seen["npmrc"] = Path(src).read_text()
                seen["context"] = sorted(p.name for p in Path(argv[-1]).iterdir())
            return real(argv, **kw)

        with patch.object(podman, "github_token", return_value="ghp_T"):
            podman.build_image(Side("1.211.0-dev.1", None, "6.1.1", "2.1.3"), self.root / "build.log", run=spy)
        build = next(c for c in fake.calls if c[:2] == ["podman", "build"])
        self.assertIn("UIP_REGISTRY=https://npm.pkg.github.com", build)
        self.assertNotIn("ghp_T", " ".join(build))
        self.assertEqual(seen["npmrc"], "//npm.pkg.github.com/:_authToken=ghp_T\n")
        context = Path(build[-1])
        self.assertFalse(context.is_relative_to(podman.CONTAINER))  # secret is staged outside the repo
        self.assertFalse(context.exists())  # and removed with the temp folder
        self.assertEqual(seen["context"], sorted(p.name for p in podman.CONTAINER.iterdir()
                                                 if not p.name.startswith("podman-build-secret-")))

    def test_a_dev_build_without_a_gh_sign_in_says_how_to_sign_in(self):
        with patch.object(podman, "github_token", return_value=None), \
                self.assertRaisesRegex(RuntimeError, "gh auth login --scopes read:packages"):
            podman.github_npmrc()

    def test_pruning_removes_only_agent_bench_images_not_in_use(self):
        fake = Fake(images="agent-bench:aaa\nagent-bench:bbb\ndocker.io/library/node:22\n")
        podman.prune_images({"agent-bench:aaa"}, run=fake)
        removed = [c for c in fake.calls if c[:2] == ["podman", "rmi"]]
        self.assertEqual(removed, [["podman", "rmi", "agent-bench:bbb"]])
        self.assertEqual(fake.calls[-1], ["podman", "image", "prune", "-f"])  # failed-build layers

    def test_a_fresh_session_is_not_signed_in_again(self):
        cookie = {"name": ".AspNetCore.Identity.Application", "expires": time.time() + 3 * 3600}
        (podman.CONFIG / "alpha-auth.json").write_text(json.dumps({"cookies": [cookie]}))
        fake = Fake()
        podman.sign_in("agent-bench:abc", run=fake)
        self.assertEqual(fake.calls, [])

    def test_a_session_close_to_expiry_is_signed_in_again(self):
        cookie = {"name": ".AspNetCore.Identity.Application", "expires": time.time() + 3600}
        (podman.CONFIG / "alpha-auth.json").write_text(json.dumps({"cookies": [cookie]}))
        env = self.root / ".env"
        env.write_text("PLAYWRIGHT_PASSWORD=pw-SECRET\n")
        fake = Fake()
        with patch.dict(os.environ, {"AGENT_BENCH_ENV_FILE": str(env)}), self.assertRaises(RuntimeError):
            podman.sign_in("agent-bench:abc", run=fake)  # the fake writes no new session
        self.assertTrue(any(c[:2] == ["podman", "create"] for c in fake.calls))
        self.assertFalse(any("pw-SECRET" in p for c in fake.calls for p in c))


if __name__ == "__main__":
    unittest.main()


ID_A = "00000000-0000-4000-8000-000000000002"
ID_B = "95963492-0000-4000-8000-000000000001"


class DeleteTests(PodmanTests):
    def test_only_the_recorded_solution_ids_are_passed_to_the_delete_driver(self):
        fake = Fake()
        result = podman.delete_automations("agent-bench:abc", [ID_A, ID_B], run=fake)
        self.assertEqual(result, {ID_A: True, ID_B: True})
        create = next(c for c in fake.calls if c[:2] == ["podman", "create"])
        self.assertIn("DELETE_IDS", create)
        self.assertEqual(fake.calls[-1][:3], ["podman", "rm", "-f"])

    def test_an_id_that_is_not_a_solution_id_is_refused(self):
        fake = Fake()
        with self.assertRaises(ValueError):
            podman.delete_automations("agent-bench:abc", [ID_A, "../all"], run=fake)
        self.assertEqual(fake.calls, [])


class SymlinkTests(PodmanTests):
    def test_a_link_the_agent_plants_in_out_never_touches_the_host_file(self):
        host = self.root / "host-file.txt"
        host.write_text("host data with sk-ant-oat-SECRET")
        _, _, out = self.fake_run_one(plant=str(host))
        self.assertEqual(host.read_text(), "host data with sk-ant-oat-SECRET")
        self.assertFalse((out / "planted.txt").exists() or (out / "planted.txt").is_symlink())


class DeleteNameTests(PodmanTests):
    def test_two_deletions_use_different_containers(self):
        names = []
        for _ in range(2):
            fake = Fake()
            podman.delete_automations("agent-bench:abc", [ID_A], run=fake)
            names.append(next(c for c in fake.calls if c[:2] == ["podman", "create"])[3])
        self.assertNotEqual(names[0], names[1])


class LiveTests(PodmanTests):
    def test_the_live_screenshot_is_copied_out_of_the_running_container(self):
        fake = Fake()
        folder = self.root / "run"
        folder.mkdir()
        podman.copy_live("ab-x-before-1", folder, run=fake)
        self.assertEqual(fake.calls[0][:3], ["podman", "cp", "ab-x-before-1:/out/live.png"])

    def test_a_planted_link_is_never_kept(self):
        folder = self.root / "run"
        folder.mkdir()
        target = self.root / "secret.txt"
        target.write_text("x")

        def plant(argv, **kw):
            (Path(argv[3]) / "live.png").symlink_to(target)
            return subprocess.CompletedProcess(argv, 0, "", "")

        podman.copy_live("ab-x-before-1", folder, run=plant)
        self.assertFalse((folder / "live.png").exists() or (folder / "live.png").is_symlink())


class SeekableTests(unittest.TestCase):
    def test_the_video_is_rewritten_with_a_seek_index_in_place(self):
        from bench.podman import make_seekable

        folder = Path(tempfile.mkdtemp())
        video = folder / "video.webm"
        video.write_bytes(podman.WEBM_MAGIC + b"raw")
        calls = []

        def fake(cmd, **kw):
            calls.append(cmd)
            Path(cmd[-1]).write_bytes(b"indexed")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        make_seekable(video, run=fake)
        self.assertEqual(calls[0][:4], ["ffmpeg", "-y", "-loglevel", "error"])
        self.assertEqual(calls[0][4:9], ["-protocol_whitelist", "file", "-f", "matroska", "-i"])
        self.assertIn("copy", calls[0])
        self.assertEqual(video.read_bytes(), b"indexed")
        self.assertEqual([p.name for p in folder.iterdir()], ["video.webm"])

    def test_a_failed_rewrite_keeps_the_original(self):
        from bench.podman import make_seekable

        video = Path(tempfile.mkdtemp()) / "video.webm"
        video.write_bytes(podman.WEBM_MAGIC + b"raw")
        make_seekable(video, run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "bad"))
        make_seekable(video, run=lambda cmd, **kw: (_ for _ in ()).throw(FileNotFoundError()))
        self.assertEqual(video.read_bytes(), podman.WEBM_MAGIC + b"raw")

    def test_an_unreadable_video_is_skipped_without_raising(self):
        from bench.podman import make_seekable

        make_seekable(Path(tempfile.mkdtemp()) / "missing.webm", run=lambda cmd, **kw: self.fail("ffmpeg ran"))

    def test_a_file_that_is_not_a_webm_never_reaches_ffmpeg(self):
        from bench.podman import make_seekable

        video = Path(tempfile.mkdtemp()) / "video.webm"
        video.write_bytes(b"#EXTM3U\nfile:///etc/passwd")
        make_seekable(video, run=lambda cmd, **kw: self.fail("ffmpeg ran"))
        self.assertEqual(video.read_bytes(), b"#EXTM3U\nfile:///etc/passwd")


class ClaudeModelsTests(unittest.TestCase):
    def listed(self, stdout):
        fake = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, stdout, "")  # noqa: E731
        with patch.object(podman, "_token", lambda: "t"):
            return podman.claude_models(run=fake)

    def test_the_handshake_s_models_are_listed_without_default_or_unsafe_names(self):
        row = {"type": "control_response", "response": {"response": {"models": [
            {"value": "default", "displayName": "Default"}, {"value": "opus", "displayName": "Opus 5.6"},
            {"value": "claude-opus-5-5", "displayName": "Opus 5.5"}, {"value": "bad name; rm", "displayName": "x"}]}}}
        self.assertEqual(self.listed('{"type":"system"}\nnot json\n' + json.dumps(row) + "\n"),
                         [{"value": "opus", "label": "Opus 5.6 · opus"}, {"value": "claude-opus-5-5", "label": "Opus 5.5 · claude-opus-5-5"}])

    def test_no_answer_falls_back_to_the_aliases(self):
        self.assertEqual(self.listed(""), podman.ALIASES)

    def test_a_missing_claude_falls_back_to_the_aliases(self):
        def missing(argv, **kw):
            raise FileNotFoundError("claude")
        with patch.object(podman, "_token", lambda: "t"):
            self.assertEqual(podman.claude_models(run=missing), podman.ALIASES)
