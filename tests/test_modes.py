"""No credentials or live providers required."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch

from connector import agents, runners
from connector.core import Center
from connector.main import call
from connector.shared import HIDDEN, ROOT, Stop, encode
from tools.install import register


class ModeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.c = Center(self.root, spawn=False)

    def test_no_probe_or_inference_on_disabled_end(self):
        with patch.object(agents, "installed", return_value=True) as probe, \
             patch("connector.quota.check") as quota:
            for mode, end, kind in (("hermes", "dsh", "code"), ("dsh", "hermes", "research"),
                                    ("local", "hermes", "research"), ("local", "dsh", "code")):
                self.c.select_endpoint(mode)
                probe.reset_mock()
                s = self.c.status()
                self.assertFalse(s["installed"][end])
                if mode == "local":
                    probe.assert_not_called()
                else:
                    probe.assert_called_once_with(mode)
                with self.assertRaises(Stop):
                    self.c.status(meter=end)
                with self.assertRaises(Stop):
                    self.c.dispatch("blocked-1", kind, "test")
                quota.assert_not_called()
            self.assertFalse(self.c.status()["tasks"])

    def test_authority_and_change_while_active(self):
        with self.assertRaises(Stop):
            call(self.c, "endpoint", {"mode": "auto"})
        with self.assertRaises(Stop):
            self.c.select_endpoint("other")
        with patch.object(agents, "preflight", return_value={"decision": "meter_ok", "reason": "ok"}):
            t = self.c.dispatch("id-a", "research", "Example")
        with self.assertRaises(Stop):
            self.c.select_endpoint("local")
        self.c.cancel(t["id"])
        self.c.select_endpoint("local")
        self.assertEqual(Center(self.root).status()["endpoint"], "local")

    def test_migrate_without_losing_history(self):
        t = self.c.dispatch("old-demo", "demo", "History")
        self.c.worker()
        with self.c.connect(True) as c:
            c.execute("DROP TABLE preference")
        upgraded = Center(self.root)
        self.assertEqual(upgraded.status()["endpoint"], "auto")
        self.assertEqual(upgraded.get(t["id"])["state"], "returned")
        upgraded.select_endpoint("hermes")
        with patch.dict(os.environ, {"HC_HOME": str(self.root)}):
            register(self.root / "profile")
        self.assertEqual(upgraded.status()["endpoint"], "hermes")

    def test_only_selected_route_dispatches(self):
        with patch.object(agents, "installed", return_value=True), \
             patch("connector.quota.check", return_value={"decision": "meter_ok", "reason": "ok"}) as meter, \
             patch.object(agents, "invoke", return_value={"answer": "sample", "evidence": "brief"}) as invoke:
            for end, kind in (("hermes", "research"), ("dsh", "code")):
                self.c.select_endpoint(end)
                self.assertEqual(self.c.status()["routes"], {kind: end})
                t = self.c.dispatch("sample-" + end, kind, "task")
                self.c.worker()
                self.assertEqual(invoke.call_args.args[0], end)
                self.assertEqual([x.args[0] for x in meter.call_args_list], [end, end])
                meter.reset_mock()
                self.assertEqual(self.c.review(t["id"], "approve", "checked")["state"], "approved")

    def test_packaged_mcp_respects_selection(self):
        for selected, disabled in (("hermes", "code"), ("dsh", "research"), ("local", "code")):
            base = self.root / selected
            env = {**os.environ, "HC_HOME": str(base / "state")}
            cmd = [sys.executable, "-I", "-B", str(ROOT / "tools/install.py"), "--codex-home",
                   str(base), "--endpoint", selected]
            subprocess.run(cmd, env=env, check=True, capture_output=True, timeout=15)
            cfg = tomllib.loads((base / "config.toml").read_text("utf8"))["mcp_servers"]["harness_connector"]
            requests = [{"name": "connector_status"}, {"name": "dispatch", "arguments": {
                "request_id": "test-01", "kind": disabled, "title": "example"}}]
            lines = "".join(encode({"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": args}) + "\n"
                            for n, args in enumerate(requests))
            proc = subprocess.run([cfg["command"], *cfg["args"]], env=env, input=lines, capture_output=True,
                                  timeout=15, check=True, encoding="utf8")
            one, two = [json.loads(line)["result"] for line in proc.stdout.splitlines()]
            self.assertEqual(json.loads(one["content"][0]["text"])["endpoint"], selected)
            self.assertTrue(two["isError"])
            self.assertIn("未启用", two["content"][0]["text"])

    @unittest.skipUnless(os.name == "nt", "Real process handle")
    def test_watch_does_not_block_work_or_duplicate(self):
        # Stop the observer without terminating the independent process.
        p = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(45)"],
                             creationflags=HIDDEN)
        try:
            with patch.object(runners, "HOME", self.root):
                runners.allow("first", "watch", [str(p.pid)], 65)
                runners.allow("alias", "watch", [str(p.pid)], 90)
                w = self.c.dispatch("watch-a", "watch", "existing", recipe="first")
                with self.assertRaises(Stop):
                    self.c.dispatch("watch-b", "watch", "duplicate", recipe="alias")
                self.c.spawn = True
                self.c.wake()
                until = time.monotonic() + 12
                while len(self.c.get(w["id"])["events"]) < 3 and time.monotonic() < until:
                    time.sleep(0.1)
                self.assertEqual(self.c.get(w["id"])["state"], "running")
                job = self.c.dispatch("other", "demo", "short")
                got = self.c.wait(job["id"], seconds=12)
                self.assertEqual(got["state"], "returned")
                self.assertEqual(self.c.get(w["id"])["state"], "running")
                self.c.cancel(w["id"])
                self.assertEqual(self.c.wait(w["id"], 10)["state"], "cancelled")
                self.assertIsNone(p.poll())
                until = time.monotonic() + 8
                while self.c.status()["worker"] and time.monotonic() < until:
                    time.sleep(0.1)
                self.assertFalse(self.c.status()["worker"])
        finally:
            if p.poll() is None:
                p.terminate()
            p.wait(timeout=6)
            time.sleep(0.3)
