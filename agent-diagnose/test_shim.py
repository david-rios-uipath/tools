import hashlib
import json
import os
import pty
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

SHIM = Path(__file__).resolve().with_name("shim.py")


class ShimTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.trace = self.work / "trace"
        self.trace.mkdir()
        self.real = self.work / "real"
        self.uip = self.work / "uip"
        self.uip.symlink_to(SHIM)
        self.env = dict(
            os.environ,
            AGENT_DIAGNOSE_TRACE_DIR=str(self.trace),
            AGENT_DIAGNOSE_WORKSPACE=str(self.work),
            AGENT_DIAGNOSE_REAL_UIP=str(self.real),
            PATH=str(self.work) + os.pathsep + os.environ["PATH"],
        )

    def script(self, body):
        self.real.write_text("#!/usr/bin/env python3\n" + body)
        self.real.chmod(0o700)

    def events(self):
        return [
            json.loads(line)
            for path in self.trace.glob("events-*.jsonl")
            for line in path.read_text().splitlines()
        ]

    def invoke(self, args, **kw):
        return subprocess.run(
            [self.uip, *args], check=False, env=self.env, cwd=self.work, **kw
        )

    def test_preserves_binary_streams_and_exit_status_when_a_merge_fails(self):
        self.script("""
import sys
from pathlib import Path
assert sys.argv[1:] == ["maestro", "flow", "merge", "Draft.flow.ts", "--original", "Main.flow", "--secret", "private-argument"]
sys.stdout.buffer.write(sys.stdin.buffer.read())
sys.stderr.buffer.write(b"error\\xff")
Path("Main.flow").write_bytes(b"new")
sys.exit(23)
""")
        (self.work / "Main.flow").write_bytes(b"old")
        result = self.invoke(
            [
                "maestro",
                "flow",
                "merge",
                "Draft.flow.ts",
                "--original",
                "Main.flow",
                "--secret",
                "private-argument",
            ],
            input=b"pipe\x00\xff",
            capture_output=True,
        )
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (23, b"pipe\x00\xff", b"error\xff"),
        )
        events = self.events()
        self.assertFalse(any("private-argument" in str(e) for e in events))
        self.assertTrue(all(e["operation"] == "uip maestro flow merge" for e in events))
        self.assertEqual([e["exitCode"] for e in events if e["kind"] == "end"], [23])
        self.assertEqual(
            [(e["phase"], e["sha256"]) for e in events if e.get("path") == "Main.flow"],
            [
                (phase, hashlib.sha256(value).hexdigest())
                for phase, value in [("before", b"old"), ("after", b"new")]
            ],
        )
        self.assertFalse(any("writer" in e for e in events))

    def test_keeps_a_terminal_and_links_nested_invocations_without_logging_unknown_commands(
        self,
    ):
        self.script("""
import sys, os, subprocess
if sys.argv[1] == "agent":
    assert all(os.isatty(fd) for fd in (0, 1, 2))
    sys.exit(subprocess.run(["uip", "private-command"]).returncode)
""")
        master, slave = pty.openpty()
        try:
            result = self.invoke(
                ["agent", "refresh"], stdin=slave, stdout=slave, stderr=slave
            )
        finally:
            os.close(master)
            os.close(slave)
        self.assertEqual(result.returncode, 0)
        events = self.events()
        starts = {e["operation"]: e for e in events if e["kind"] == "start"}
        self.assertEqual(
            starts["uip"]["parentOperationId"],
            starts["uip agent refresh"]["operationId"],
        )
        self.assertNotIn("private-command", str(events))

    def test_returns_the_child_signal_when_the_shim_receives_termination(self):
        self.script("import os, signal\nos.write(1, b'ready\\n')\nsignal.pause()")
        with subprocess.Popen(
            [self.uip], cwd=self.work, env=self.env, stdout=subprocess.PIPE
        ) as child:
            self.assertEqual(child.stdout.readline(), b"ready\n")
            child.terminate()
            self.assertEqual(child.wait(timeout=5), -signal.SIGTERM)
        self.assertEqual(
            [e["signal"] for e in self.events() if e["kind"] == "end"], [signal.SIGTERM]
        )

    def test_skips_external_files_and_keeps_running_when_trace_writes_fail(self):
        self.script("import sys\nsys.exit(4)")
        (self.work / "Link.flow").symlink_to("/etc/hosts")
        args = [
            "maestro",
            "flow",
            "merge",
            "Link.flow",
            "--original",
            "../private.flow",
        ]
        self.assertEqual(self.invoke(args).returncode, 4)
        events = self.events()
        self.assertNotIn("private.flow", str(events))
        self.assertTrue(
            all(
                e.get("state") == "unavailable"
                for e in events
                if e["kind"] == "file.snapshot"
            )
        )
        self.env["AGENT_DIAGNOSE_TRACE_DIR"] = str(self.real)
        self.assertEqual(self.invoke(args).returncode, 4)

    def test_times_only_the_matching_sdk_process_and_preserves_existing_node_options(
        self,
    ):
        for name, package in (
            ("same-layout", "another-package"),
            ("sdk", "@uipath/maestro-builder-sdk"),
        ):
            root = self.work / name
            entry = root / "dist" / "cli" / "index.js"
            entry.parent.mkdir(parents=True)
            entry.write_text(
                "process.stdout.write(process.env.OTHER_PRELOAD || 'missing');"
            )
            (root / "package.json").write_text(
                json.dumps({"name": package, "version": "1.2.3-private-suffix"})
            )
        existing = self.work / "existing.cjs"
        existing.write_text("process.env.OTHER_PRELOAD = 'present';")
        self.env["NODE_OPTIONS"] = f'--require="{existing}"'
        self.script("""
import subprocess
for name in ('same-layout', 'sdk'):
    subprocess.run(['node', name + '/dist/cli/index.js', 'flow','check','secret-file-name'],check=True)
""")
        result = self.invoke(["maestro", "flow", "check"], capture_output=True)
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (0, b"presentpresent", b""),
        )
        events = self.events()
        sdk = sorted(
            [e for e in events if e["component"] == "sdk"], key=lambda e: e["timestamp"]
        )
        self.assertEqual([e["kind"] for e in sdk], ["start", "end"])
        self.assertEqual(
            sdk[0]["parentOperationId"],
            next(e["operationId"] for e in events if e["component"] == "cli"),
        )
        self.assertEqual(sdk[0]["operation"], "flow check")
        self.assertEqual(sdk[1]["sdkVersion"], "1.2.3")
        self.assertEqual(sdk[1]["exitCode"], 0)
        self.assertNotIn("secret-file-name", str(events))
        self.assertNotIn("private-suffix", str(events))
