import io
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from connector import agents, runners
from connector.core import Center
from connector.shared import Stop, encode, python, HIDDEN


class Integration(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="hc space 测试 ")
        self.home = Path(directory.name)
        def cleanup():
            deadline = time.monotonic() + 6
            while True:
                try:
                    directory.cleanup()
                    break
                except PermissionError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.1)
        self.addCleanup(cleanup)
        self.env = {**os.environ, "HC_HOME": str(self.home)}
        self.env.pop("OPENCODE_GO_API_KEY", None)

    def invoke(self, *args, stdin="", ok=True):
        p = sp.run(python(*args), input=stdin, encoding="utf-8", capture_output=True,
                   env=self.env, timeout=40, creationflags=HIDDEN)
        self.assertEqual(p.returncode, 0 if ok else 2, p.stderr + p.stdout[:200])
        return p.stdout

    def call(self, op, **args):
        return json.loads(self.invoke(op, "-", stdin=encode(args)))

    def result(self, item):
        result = self.call("task_wait", id=item["id"], seconds=15)
        self.assertNotIn(result["state"], ("running", "queued"))
        for _ in range(30):
            if not self.call("connector_status")["worker"]:
                break
            time.sleep(0.1)
        self.assertFalse(self.call("connector_status")["worker"])
        return result

    def test_stdio(self):
        lines = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
                 {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
                 {"id": 3, "method": "tools/call", "params": {"name": "connector_status"}},
                 {"id": 4, "method": "tools/call", "params": {"name": "allow"}}]
        data = self.invoke("serve", stdin="".join(encode({"jsonrpc": "2.0", **v}) + "\n" for v in lines))
        rows = [json.loads(x)["result"] for x in data.splitlines()]
        self.assertEqual(rows[0]["protocolVersion"], "2025-11-25")
        self.assertEqual(len(rows[1]["tools"]), 6)
        self.assertEqual(json.loads(rows[2]["content"][0]["text"])["tasks"], [])
        self.assertTrue(rows[3]["isError"])

    def test_roundtrip_after_cli_exit(self):
        item = self.call("dispatch", kind="demo", title="测试", request_id="example-1")
        self.assertEqual(self.result(item)["state"], "returned")
        reviewed = self.call("review", id=item["id"], decision="approve", note="checked")
        self.assertEqual(reviewed["state"], "approved")
        self.assertFalse(self.call("connector_status")["worker"])

    def test_command_and_revoke(self):
        f = self.home / "验证.py"
        f.write_text("print(sum([2, 3]))\n", "utf8")
        self.invoke("allow", "unit", "run", "60", str(f))
        run = dict(kind="run", recipe="unit", title="unit")
        t = self.result(self.call("dispatch", request_id="run-1", **run))
        self.assertEqual(t["receipt"]["log_tail"].strip(), "5")
        self.assertEqual(t["receipt"]["exit"], 0)
        self.assertIsNone(t["receipt"]["model_requested"])
        f.write_text("print(0)\n", "utf8")
        self.invoke("dispatch", "-", stdin=encode(dict(request_id="run-2", **run)), ok=False)
        self.invoke("revoke", "unit")
        self.invoke("dispatch", "-", stdin=encode(dict(request_id="run-3", **run)), ok=False)

    @unittest.skipUnless(os.name == "nt", "Windows process handles")
    def test_watch_external(self):
        job = sp.Popen([sys.executable, "-I", "-c", "import time; time.sleep(5)"], creationflags=HIDDEN)
        try:
            self.invoke("allow", "watcher", "watch", "60", str(job.pid))
            t = self.result(self.call("dispatch", request_id="external", kind="watch",
                                      title="watch", recipe="watcher"))
            self.assertEqual(t["state"], "returned", t)
            self.assertEqual(t["receipt"]["exit"], 0)
        finally:
            job.wait(timeout=8)

    def test_cache_and_invalid_body(self):
        url = "https://example.org/paper.pdf"
        class MockFile(io.BytesIO):
            status = 200
            headers = {}

            def geturl(self):
                return url

        class Origin:
            def open(self, url, timeout):
                return MockFile(b"%PDF-1.6\nexample\n%%EOF")

        def go():
            return runners.download([{"url": url, "type": "pdf"}], lambda m: None, lambda: None, Origin())
        with patch.object(runners, "HOME", self.home):
            self.assertEqual(go()["items"][0]["state"], "saved")
            self.assertEqual(go()["items"][0]["state"], "cached")
            next((self.home / "artifacts").glob("*.pdf")).write_bytes(b"broken")
            with patch.object(Origin, "open", return_value=MockFile(b"<html>error")):
                self.assertTrue(go()["blocked"])

    def test_framed_answer(self):
        raw = {"answer": "one", "evidence": "source", "status": "done"}
        answer = "```json\n" + encode(raw) + "\n```\n💭 **推理**\nnever expose"
        def run(*a):
            return "client startup\nHC_RESULT=" + json.dumps(answer) + "\n"
        res = agents.invoke("hermes", "evaluate", "item", lambda m: None, run)
        self.assertEqual(res["answer"], "one")
        self.assertNotIn("never expose", encode(res))
        with self.assertRaises(Stop):
            agents.invoke("dsh", "evaluate", "item", lambda m: None, lambda *x: "garbage")

    def test_single_end_discovery(self):
        file = self.home / "file"
        file.touch()
        (self.home / "run_agent.py").touch()
        with patch.object(agents, "HPY", file), patch.object(agents, "HROOT", self.home), \
                patch.object(agents, "dsh_path", return_value=self.home):
            self.assertEqual(agents.available(), {"hermes": True, "dsh": False})
        with patch.object(agents, "HPY", self.home), patch.object(agents, "dsh_path", return_value=file):
            self.assertEqual(agents.available(), {"hermes": False, "dsh": True})

    def test_plain_result_does_not_invent_evidence(self):
        raw = "HC_RESULT=" + json.dumps("unverified")
        r = agents.invoke("hermes", "x", "y", lambda x: None, lambda *a: raw)
        self.assertIsNone(r["evidence"])
        self.assertEqual(r["format"], "unverified_text")

    def test_tool_markup_is_never_a_result(self):
        for content in ["<｜DSML｜ calls>", "<tool_call>", "<think>private</think>", "<function_call>"]:
            framed = "HC_RESULT=" + json.dumps(content)
            with self.assertRaises(Stop):
                agents.invoke("hermes", "x", "y", lambda x: None, lambda *a: framed)

    def test_boot_before_input(self):
        from connector.main import main
        events = []
        class Input:
            def read(self):
                events.append("input")
                return "sample"
        def reply(data):
            events.append(data)
            return "ok"
        with patch.object(agents, "hermes_boot", side_effect=lambda: events.append("boot")), \
             patch.object(agents, "hermes", side_effect=reply), patch("sys.stdin", Input()), \
             patch("sys.stdout", io.StringIO()):
            self.assertEqual(main(["_agent", "hermes"]), 0)
        self.assertEqual(events, ["boot", "input", "sample"])

    def test_empty_material_before_import(self):
        with self.assertRaises(Stop):
            agents.hermes("")
