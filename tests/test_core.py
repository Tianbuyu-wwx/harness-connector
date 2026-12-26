import concurrent.futures
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from connector import agents, quota
from connector.core import Center
from connector.main import call
from connector.shared import Stop


class QueueTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.c = Center(d.name, spawn=False)

    def demo(self):
        return self.c.dispatch("unit-1", "demo", "合成示例")

    def test_return_is_not_review(self):
        item = self.demo()
        self.assertEqual(item["state"], "queued")
        with self.assertRaises(Stop):
            self.c.review(item["id"], "approve", "premature")
        self.c.worker()
        out = self.c.get(item["id"])
        self.assertEqual(out["state"], "returned")
        self.assertEqual(out["receipt"]["evidence"], {"sum": 5})
        self.assertEqual(self.c.review(item["id"], "approve", "verified")["state"], "approved")
        with self.assertRaises(Stop):
            self.c.review(item["id"], "return", "stale")
        self.assertFalse(self.c.status()["worker"])

    def test_conflicting_id(self):
        self.demo()
        with self.assertRaises(Stop):
            self.c.dispatch("unit-1", "demo", "different")

    def test_race(self):
        with concurrent.futures.ThreadPoolExecutor(5) as pool:
            ids = [a["id"] for a in pool.map(lambda _: self.demo(), range(10))]
            list(pool.map(lambda _: self.c.worker(), range(3)))
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(len(self.c.get(ids[0])["events"]), 4)

    def test_cancellation(self):
        item = self.demo()
        self.c.cancel(item["id"])
        self.c.worker()
        self.assertEqual(self.demo()["state"], "cancelled")

    def test_crash_never_replays(self):
        ident = self.demo()["id"]
        with self.c.connect(True) as c:
            self.c.event(c, ident, "running", "before interruption")
        self.c.worker()
        self.assertEqual(self.demo()["state"], "blocked")
        self.assertIsNone(self.demo()["receipt"])

    def test_paging(self):
        for i in range(55):
            self.c.dispatch("page-" + str(i), "demo", "task")
        page = self.c.status(limit=50)["tasks"]
        self.assertEqual(len(page), 50)
        self.assertTrue(self.c.status(limit=50)["has_older"])
        self.assertFalse(self.c.status(limit=50, before=51)["has_older"])
        self.assertEqual(len(self.c.status(before=page[-1]["cursor"])["tasks"]), 5)

    def test_authority(self):
        for name, args in [("allow", {}), ("dispatch", {"owner": "dsh"}), ("review", {"decision": "approve"}),
                           ("task_wait", {"id": "x", "seconds": True}), ("dispatch", {"kind": "shell"})]:
            with self.assertRaises(Stop):
                call(self.c, name, args)
        with self.assertRaises(Stop):
            self.c.dispatch("file-check", "run", "unsafe", recipe="../script")

    @patch.object(agents, "preflight", side_effect=Stop("quota unavailable"))
    def test_preflight(self, check):
        with self.assertRaises(Stop):
            self.c.dispatch("live-1", "research", "brief")
        check.assert_called_once_with("hermes")
        self.assertEqual(self.c.status()["tasks"], [])

    @patch.object(agents, "invoke")
    @patch.object(agents, "preflight", side_effect=[{"decision": "meter_ok"}, Stop("quota changed")])
    def test_quota_changes_while_queued(self, check, model):
        t = self.c.dispatch("live-2", "code", "debug")
        self.c.worker()
        self.assertEqual(self.c.get(t["id"])["state"], "blocked")
        self.assertEqual(check.call_count, 2)
        model.assert_not_called()

    @patch.object(agents, "invoke", return_value={"answer": "item", "evidence": "line 1"})
    @patch.object(agents, "preflight", return_value={"decision": "meter_ok"})
    def test_end_and_no_duplication(self, check, model):
        for i, (kind, end) in enumerate([("research", "hermes"), ("code", "dsh")]):
            args = ("req-" + str(i), kind, "test", "example")
            t = self.c.dispatch(*args)
            self.c.worker()
            self.assertEqual(self.c.dispatch(*args)["state"], "returned")
            self.assertEqual(model.call_args.args[0], end)
            self.assertEqual(self.c.review(t["id"], "return", "incomplete")["state"], "rejected")
            with self.c.connect() as c:
                self.assertEqual(self.c.row(c, t["id"])["input"], "{}")
        self.assertEqual(model.call_count, 2)

    def test_actions_disclose_no_paths_and_busy_owner(self):
        from connector import runners
        with patch.object(runners, "HOME", self.c.root):
            f = self.c.root / "test.py"
            f.write_text("print(1)", "utf8")
            runners.allow("verify", "run", [str(f), "hidden-arg"], 60)
            actions = self.c.status()["actions"]
            self.assertEqual(set(actions[0]), {"name", "kind", "expires"})
            self.assertEqual(actions[0]["name"], "verify")
            self.assertNotIn("hidden-arg", json.dumps(actions))
            one = self.c.dispatch("check-1", "run", "check", recipe="verify")
            self.assertEqual(self.c.dispatch("check-1", "run", "check", recipe="verify")["id"], one["id"])
            with self.assertRaises(Stop):
                self.c.dispatch("check-2", "run", "check", recipe="verify")
            runners.recipe("verify").unlink()
            self.assertEqual(self.c.status()["actions"], [])
            self.c.worker()
            self.assertEqual(self.c.get(one["id"])["state"], "blocked")

    def test_no_credentials_in_prompt(self):
        with self.assertRaises(Stop):
            self.c.dispatch("secret", "research", "review", "api_key=" + "X" * 24)


class QuotaTest(unittest.TestCase):
    def sample(self):
        return {"usage": {k: {"status": "ok", "percent": 10, "resetsAt": "2099-01-01T00:00:00Z"}
                          for k in quota.WINDOWS}}

    def check(self, data):
        with patch.object(quota, "binding", return_value="fixture"), patch.object(quota, "query", return_value=data):
            return quota.check("hermes")["decision"]

    def test_all_meters(self):
        self.assertEqual(self.check(self.sample()), "meter_ok")
        for name in quota.WINDOWS:
            for k, v in [("percent", 90), ("percent", 100), ("percent", True), ("percent", -1),
                         ("status", "rate-limited"), ("status", "other"), ("resetsAt", "2000-01-01T00:00:00Z")]:
                d = self.sample()
                d["usage"][name][k] = v
                with self.subTest(name=name, field=k, value=v):
                    self.assertEqual(self.check(d), "hold")
            d = self.sample()
            del d["usage"][name]
            self.assertEqual(self.check(d), "hold")

    def test_error_redaction(self):
        with patch.object(quota, "binding", side_effect=OSError("do-not-leak")):
            result = quota.check("dsh")
            self.assertEqual(result["decision"], "hold")
            self.assertNotIn("do-not-leak", json.dumps(result))
