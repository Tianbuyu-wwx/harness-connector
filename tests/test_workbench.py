"""Exercise real stdio processes on a disposable shared workbench."""
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "workbench"))
import center as m
import peers
import project_ops as ops
import proof50
from connector.shared import Stop


class Mailboxes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.env = dict(os.environ, HC_HOME=str(self.home))
        self.db = self.home / "workbench" / "center.sqlite3"
        m.init(self.db)
        self.call("dsh", "project_save", project="sample", title="Paper index", brief="Scope", rev=0)

    def call(self, actor, op, **args):
        return m.call(actor, op, args, self.db)

    def rpc(self, client, op, **args):
        requests = [
            dict(id=1, method="initialize", params=dict(protocolVersion="2025-06-18")),
            dict(method="notifications/initialized"),
            dict(id=2, method="tools/list"),
            dict(id=3, method="tools/call", params=dict(name=op, arguments=args)),
        ]
        raw = "".join(json.dumps(dict(jsonrpc="2.0", **msg)) + "\n" for msg in requests)
        p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "workbench/center.py"),
                            "--client", client, "serve"], cwd=self.home, env=self.env, input=raw,
                           capture_output=True, check=True, timeout=15, encoding="utf8")
        hello, tools, reply = [json.loads(line)["result"] for line in p.stdout.splitlines()]
        self.assertEqual(hello["serverInfo"]["name"], "harness_workbench")
        self.assertIn(op, {item["name"] for item in tools["tools"]})
        self.assertFalse(reply["isError"], reply)
        return json.loads(reply["content"][0]["text"])

    def test_any_two_stdio(self):
        for sender, owner in itertools.permutations(peers.BUILTINS, 2):
            with self.subTest(sender=sender, owner=owner):
                data = dict(project="sample", rev=1, title="Index", goal="Count", criteria="Total", to=owner,
                            request_id=sender + owner)
                receipt = self.rpc(sender, "task_create", **data)
                self.assertEqual(receipt["delivery"]["status"], "manual")
                ident = receipt["task"]["id"]
                self.assertTrue(self.call(sender, "task_create", **data)["reused"])
                progress = self.rpc(owner, "task_update", id=ident, version=1, rev=1, action="accept", note="Started")
                self.assertTrue(progress["delivery"]["started"])
                self.rpc(owner, "task_update", id=ident, version=2, rev=1, action="finish",
                         note="Five", evidence="6 minus 1")
                result = self.rpc(sender, "task_wait", id=ident, seconds=0)
                self.assertEqual((result["result"], result["evidence"], result["pct"]), ("Five", "6 minus 1", 100))
        status = self.call("hermes", "worker_status")
        self.assertEqual(status["started_today"], 0)
        self.assertFalse(status["online"])

    def test_custom_peer_takeover_and_revision_guards(self):
        (self.db.parent / "peers.txt").write_text("editor\n", "utf8")
        task = self.rpc("editor", "task_create", project="sample", rev=1, to="hermes", title="Count",
                        goal="Index", criteria="Total", materials="Duplicate P03")["task"]
        key = dict(id=task["id"], rev=1)
        self.assertRaises(m.Fault, self.call, "codex", "task_update", **key, action="accept", version=1, note="Wrong")
        self.rpc("hermes", "task_update", **key, action="accept", version=1, note="Start")
        self.rpc("hermes", "task_update", **key, action="progress", version=2, note="Checked", pct=55, next_step="Sum")
        self.rpc("hermes", "task_update", **key, action="transfer", version=3, note="Part 1", next_step="Sum", to="editor")
        latest = self.rpc("editor", "task_get", id=task["id"])
        self.assertEqual(latest["task"]["pct"], 55)
        self.assertNotIn("materials", latest)
        self.assertEqual(latest["task"]["state"], "handoff")
        self.rpc("editor", "task_update", **key, action="accept", version=4, note="Resumed")
        self.rpc("editor", "task_update", **key, action="finish", version=5, note="Done", evidence="Check")
        self.assertEqual(len(self.rpc("hermes", "task_get", id=task["id"])["events"]), 6)
        self.call("codex", "project_save", project="sample", rev=1, title="Next", brief="New")
        self.assertTrue(self.rpc("hermes", "task_get", id=task["id"])["context_changed"])
        self.assertRaises(m.Fault, self.call, "dsh", "task_create", project="sample", rev=1, to="hermes",
                          title="Old", goal="Old", criteria="Old")

    def test_no_worker_or_grants_implicitly(self):
        args = dict(project="sample", rev=1, title="Index", goal="Count", criteria="Total", to="dsh")
        with patch("peers.preflight", side_effect=ValueError("quota hold")) as probe:
            a = self.call("codex", "task_create", **args)
            probe.assert_not_called()
            with self.assertRaisesRegex(m.Fault, "quota hold"):
                self.call("codex", "task_create", **args, mode="auto")
            probe.assert_called_once_with("dsh")
            self.assertRaises(m.Fault, self.call, "codex", "project_access", project="sample")
            self.assertRaises(m.Fault, self.call, "dsh", "task_update", id=a["task"]["id"], version=2, rev=1,
                              action="accept", note="Stale")
            self.assertEqual(self.call("dsh", "task_list")["total"], 1)

    def test_quota_stops_before_delivery(self):
        from connector.core import Center
        isolated = Center(self.home, spawn=False)
        with patch("connector.core.Center", return_value=isolated), patch("peers.worker_available"), \
                patch("peers.agents.preflight", side_effect=Stop("hold")) as meter:
            self.assertRaisesRegex(ValueError, "hold", peers.preflight, "hermes")
            meter.assert_called_once_with("hermes")
            self.assertRaises(ValueError, peers.preflight, "editor")

    def test_proof(self):
        ok = dict(output="Ran 2 tests in 0.012s\n\nOK", exit=0)
        self.assertTrue(proof50.assess(ok, 2)["passed"])
        for update in (dict(exit=1), dict(truncated=True), dict(output="0 passed in 0.03s"),
                       dict(output=ok["output"] + " (skipped=1)")):
            self.assertFalse(proof50.assess(dict(ok, **update))["passed"])
        for path in ("../a.py", ".env", "token.json", "folder/../data.py"):
            self.assertRaises(ValueError, ops.pathkey, path)

    @unittest.skipUnless(sys.platform == "win32", "Windows file grants")
    def test_grant_and_patch_isolation(self):
        file = self.home / "demo.py"
        file.write_bytes(b"count = 1\n")
        self.call("hermes", "project_save", project="sample", title="Test", brief="Test", rev=1, root=str(self.home))
        ops.grant(m, dict(project="sample", root=str(self.home), rights={"hermes":"edit","dsh":"read"},
                          files={"demo.py":"w"}), self.db)
        view = self.call("dsh", "project_access", project="sample", file="demo.py")
        self.assertEqual(view["text"], "count = 1\n")
        self.assertRaises(m.Fault, self.call, "codex", "project_access", project="sample")
        with patch("peers.worker_available"):
            self.assertRaises(ValueError, self.call, "dsh", "task_create", project="sample", title="Edit", rev=2,
                              goal="Edit", criteria="Check", to="hermes", job="edit", file="demo.py",
                              before="1", after="2", sha256=view["sha256"])
        ops.revoke(m, "sample", self.db)
        self.assertRaises(m.Fault, self.call, "hermes", "project_access", project="sample")
        self.assertEqual(file.read_bytes(), b"count = 1\n")
