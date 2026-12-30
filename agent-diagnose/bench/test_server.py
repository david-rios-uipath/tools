import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import server, store

KEY = "k" * 32


class FakeRunner:
    def __init__(self):
        self.started = []

    def start(self, inputs):
        if inputs.get("runs") == 0:
            raise ValueError("Runs per side must be a whole number from 1 to 20.")
        self.started.append(inputs)
        return store.new_comparison({"prompt": inputs["prompt"], "runs": 1, "sides": {
            "before": {"resolved": {}}, "after": {"resolved": {}}}})["id"]

    def stop(self, cid):
        self.stopped = cid

    def delete_automations(self, cid):
        self.deleted = cid
        return {"deleted": 2, "failed": 0}


class ServerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(store, "ROOT", Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)
        self.runner = FakeRunner()
        self.httpd = server.make_server(0, KEY, runner=self.runner, versions=lambda: {"tags": {}, "versions": []})
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, path, body=None, host=None, key=KEY, content_type="application/json"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if key:
            headers["X-Bench-Key"] = key
        if body is not None:
            headers["Content-Type"] = content_type
            body = json.dumps(body)
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response.status, data, dict(response.getheaders())

    def test_a_request_with_another_host_header_is_refused(self):
        status, _, _ = self.request("GET", "/api/comparisons", host="evil.example")
        self.assertEqual(status, 403)

    def test_reads_need_the_key_or_the_session_cookie(self):
        for path in ("/api/comparisons", "/api/versions", "/files/x/before-1/agent.txt"):
            self.assertEqual(self.request("GET", path, key=None)[0], 403, path)
            self.assertEqual(self.request("GET", path, key="wrong")[0], 403, path)
        self.assertEqual(self.request("POST", "/api/session", {}, key=None)[0], 403)
        status, _, headers = self.request("POST", "/api/session", {})
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/api/comparisons", headers={"Host": f"127.0.0.1:{self.port}", "Cookie": cookie.split(";")[0]})
        self.assertEqual(conn.getresponse().status, 200)
        conn.close()
        self.assertNotIn(KEY, cookie)
        self.assertEqual(self.request("GET", "/api/comparisons", key=KEY + "x")[0], 403)

    def test_the_session_cookie_cannot_write(self):
        _, _, headers = self.request("POST", "/api/session", {})
        token = headers["Set-Cookie"].split(";")[0].split("=", 1)[1]
        self.assertEqual(self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1}, key=token)[0], 403)
        self.assertEqual(self.runner.started, [])

    def test_a_post_without_the_key_is_refused_and_starts_nothing(self):
        status, _, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1}, key=None)
        self.assertEqual(status, 403)
        status, _, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1}, key="wrong")
        self.assertEqual(status, 403)
        self.assertEqual(self.runner.started, [])

    def test_a_post_that_is_not_json_is_refused(self):
        status, _, _ = self.request("POST", "/api/comparisons", {"prompt": "x"}, content_type="text/plain")
        self.assertEqual(status, 415)
        self.assertEqual(self.runner.started, [])

    def test_a_post_with_the_key_starts_a_comparison_that_then_lists(self):
        status, data, headers = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        self.assertEqual(status, 200)
        cid = json.loads(data)["id"]
        status, data, _ = self.request("GET", "/api/comparisons")
        self.assertEqual([c["id"] for c in json.loads(data)], [cid])
        self.assertNotIn("Access-Control-Allow-Origin", headers)

    def test_bad_inputs_return_a_400_with_the_reason(self):
        status, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 0})
        self.assertEqual(status, 400)
        self.assertIn("Runs per side", json.loads(data)["error"])

    def test_a_comparison_returns_its_report(self):
        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        status, data, _ = self.request("GET", f"/api/comparisons/{cid}")
        self.assertEqual(status, 200)
        self.assertIn("headline", json.loads(data)["report"])

    def test_a_file_path_cannot_leave_the_run_folder(self):
        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        for path in (f"/files/{cid}/before-1/..%2F..%2Fcomparison.json", f"/files/{cid}/../comparison.json",
                     f"/files/..%2F{cid}/before-1/agent.txt"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_an_unknown_file_name_is_refused_and_a_known_one_is_served(self):
        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        folder = store.run_dir(cid, "before", 1)
        folder.mkdir(parents=True)
        (folder / "agent.txt").write_text("hello")
        (folder / "transcript.jsonl").write_text("{}")
        self.assertEqual(self.request("GET", f"/files/{cid}/before-1/transcript.jsonl")[0], 404)
        status, data, headers = self.request("GET", f"/files/{cid}/before-1/agent.txt")
        self.assertEqual((status, data), (200, b"hello"))
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))

    def test_stop_needs_the_key(self):
        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        self.assertEqual(self.request("POST", f"/api/comparisons/{cid}/stop", {}, key=None)[0], 403)
        self.assertEqual(self.request("POST", f"/api/comparisons/{cid}/stop", {})[0], 200)
        self.assertEqual(self.runner.stopped, cid)


class RunReportTests(ServerTests):
    def test_a_run_report_renders_from_its_transcript(self):
        from bench.fixtures.build import CLEAN, transcript

        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        folder = store.run_dir(cid, "after", 1)
        folder.mkdir(parents=True)
        self.assertEqual(self.request("GET", f"/files/{cid}/after-1/report.html")[0], 404)
        (folder / "transcript.jsonl").write_text(transcript(CLEAN))
        status, data, headers = self.request("GET", f"/files/{cid}/after-1/report.html")
        self.assertEqual(status, 200, data[:300])
        self.assertIn(b"<html", data.lower())


class DeleteRouteTests(ServerTests):
    def test_the_delete_route_needs_the_key_and_returns_the_counts(self):
        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        path = f"/api/comparisons/{cid}/delete-automations"
        self.assertEqual(self.request("POST", path, {}, key=None)[0], 403)
        self.assertFalse(hasattr(self.runner, "deleted"))
        status, data, _ = self.request("POST", path, {})
        self.assertEqual((status, json.loads(data)), (200, {"deleted": 2, "failed": 0}))


class FailureTests(ServerTests):
    def test_an_unexpected_error_returns_500_with_its_message(self):
        def broken(cid):
            raise RuntimeError("The Podman machine is stopped.")

        self.runner.delete_automations = broken
        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        status, data, _ = self.request("POST", f"/api/comparisons/{cid}/delete-automations", {})
        self.assertEqual((status, json.loads(data)["error"]), (500, "The Podman machine is stopped."))


class BusyPortTests(unittest.TestCase):
    def test_a_second_server_on_a_busy_port_changes_nothing(self):
        import socket
        from unittest.mock import Mock

        busy = socket.socket()
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        self.addCleanup(busy.close)
        recover = Mock()
        with patch.object(server.default_runner, "recover", recover):
            with self.assertRaises(OSError):
                server.serve(busy.getsockname()[1], open_browser=False)
        recover.assert_not_called()


class KeyFileTests(unittest.TestCase):
    def test_the_key_is_created_private_once_and_then_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "ui-key"
            first = server.load_key(path)
            self.assertGreaterEqual(len(first), 32)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(server.load_key(path), first)


class LiveRouteTests(ServerTests):
    def test_a_running_run_fetches_its_live_screenshot_from_the_container(self):
        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        c = store.load_comparison(cid)
        c["runs_state"] = [{"side": "before", "n": 1, "status": "running"}]
        store.save_comparison(c)
        copied = []

        def fake_copy(name, folder):
            copied.append(name)
            Path(folder).mkdir(parents=True, exist_ok=True)
            (Path(folder) / "live.png").write_bytes(b"png")

        with patch.object(server, "copy_live", fake_copy):
            status, data, _ = self.request("GET", f"/files/{cid}/before-1/live.png")
        self.assertEqual((status, data, copied), (200, b"png", [f"ab-{cid}-before-1"]))


class BuildTailTests(ServerTests):
    def test_a_building_comparison_shows_the_last_line_of_each_build_log(self):
        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        (store.ROOT / cid / "build-before.log").write_text("STEP 1/15\nSTEP 7/15: RUN npm i\n\n")
        _, data, _ = self.request("GET", f"/api/comparisons/{cid}")
        self.assertEqual(json.loads(data)["build_tail"], {"before": "STEP 7/15: RUN npm i", "after": None})


class StepsRouteTests(ServerTests):
    def test_a_run_s_terminal_lines_are_timed_from_sign_in(self):
        from bench.fixtures.build import CLEAN, transcript

        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        folder = store.run_dir(cid, "after", 1)
        folder.mkdir(parents=True)
        self.assertEqual(self.request("GET", f"/files/{cid}/after-1/steps.json")[0], 404)
        (folder / "transcript.jsonl").write_text(transcript(CLEAN))
        (folder / "events.json").write_text(json.dumps({"uip_signed_in": 0}))
        status, data, headers = self.request("GET", f"/files/{cid}/after-1/steps.json")
        self.assertEqual(status, 200, data[:300])
        lines = json.loads(data)
        self.assertTrue(any(x["kind"] == "call" and x["text"].startswith("$ uip") for x in lines))


class RangeTests(ServerTests):
    def test_a_video_is_served_in_parts_so_the_player_can_seek(self):
        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        folder = store.run_dir(cid, "after", 1)
        folder.mkdir(parents=True)
        (folder / "video.webm").write_bytes(bytes(range(100)))
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", f"/files/{cid}/after-1/video.webm", headers={"Host": f"127.0.0.1:{self.port}", "Range": "bytes=10-19", "X-Bench-Key": KEY})
        r = conn.getresponse()
        body = r.read()
        conn.close()
        self.assertEqual((r.status, body, r.getheader("Content-Range")), (206, bytes(range(10, 20)), "bytes 10-19/100"))
        status, body, headers = self.request("GET", f"/files/{cid}/after-1/video.webm")
        self.assertEqual((status, len(body), headers.get("Accept-Ranges")), (200, 100, "bytes"))


class FlagsRouteTests(ServerTests):
    def test_the_comparison_carries_its_runs_flags(self):
        _, data, _ = self.request("POST", "/api/comparisons", {"prompt": "x", "runs": 1})
        cid = json.loads(data)["id"]
        folder = store.run_dir(cid, "after", 1)
        folder.mkdir(parents=True)
        (folder / "flags.json").write_text(json.dumps({"flow:platform-flags:x": [{"key": "a", "value": True}]}))
        _, data, _ = self.request("GET", f"/api/comparisons/{cid}")
        self.assertEqual(json.loads(data)["flags"], [{"key": "a", "values": {"before": "not recorded", "after": "true"}, "differs": False}])
