import unittest
import tempfile
import threading
import json
import time
import subprocess
import sys
import os
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"workbench"))
import center as m
import peers
import executors as ex
import adapter


class Loopback(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.count += 1
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.last = body
        if self.server.code == 0:
            self.close_connection = True
            return
        self.send_response(self.server.code)
        self.end_headers()
        if self.server.code != 200:
            return
        result = dict(status="done", answer="5", evidence="6 minus one", next_step="")
        self.wfile.write(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(result)))])).encode())


class Executors(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.db = self.home/"workbench/center.sqlite3"
        m.init(self.db)
        self.server = server = ThreadingHTTPServer(("127.0.0.1", 0), Loopback)
        server.code = 200
        server.count = 0
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
        with m.connect(self.db, True) as c:
            peers.register(c, "lab", "Local")
            ex.save(c, "lab", "mock", self.url, enabled=True)
            self.p = ex.profile(c, "lab")

    def test_cancelled_while_queued(self):
        with m.connect(self.db, True) as c:
            m.apply(c, 'user', 'project_save', dict(project="lab", rev=0, title="Mock", brief="Count"))
            data = dict(project="lab", rev=1, to="lab", mode="auto", title="Count", goal="Sum", criteria="Check")
            import dispatch
            t = dispatch.call_locked(m, c, "user", "task_create", data)["task"]
        m.call('user', 'task_update', dict(id=t["id"], action="cancel", version=t["version"], rev=1, note="Stop"), self.db)
        with m.connect(self.db) as c:
            self.assertEqual(dispatch.last(c, t["id"])["status"], "cancelled")
        self.assertEqual(self.server.count, 0)

    def test_binding(self):
        with m.connect(self.db, True) as c:
            self.assertRaises(ValueError, ex.bind, c, 1, "lab", "codex", None)
            self.assertRaises(ValueError, ex.bind, c, 1, "lab", "user", "edit")
            ex.bind(c, 1, "lab", "user", None)
            self.assertEqual(ex.resolve(c, 1, "lab"), self.p)
            ex.save(c, "lab", "other", self.url, enabled=True)
            self.assertRaises(ValueError, ex.resolve, c, 1, "lab")
            peers.register(c, "lab", "Local", "disabled")
            peers.register(c, "lab", "Local")
            self.assertFalse(ex.profile(c, "lab")["enabled"])
        self.assertRaises(ValueError, ex.validate, "mock", self.url.replace("127.0.0.1", "example.org"), "", 2)
        self.assertRaises(ValueError, ex.check, dict(self.p, account="HC_MODEL_UNSET"))
        with patch("http.client.HTTPConnection.request", side_effect=TimeoutError()):
            self.assertRaises(ValueError, ex.request, self.p, "count", 1)

    def test_mock_reply_and_refusal(self):
        self.assertEqual(adapter.parse(ex.request(self.p, "count", 1))["answer"], "5")
        self.assertEqual(self.server.last["model"], "mock")
        for code in [401, 403, 429, 302, 500, 0]:
            self.server.code = code
            self.assertRaises(ValueError, ex.request, self.p, "x", 2)
        self.assertEqual(self.server.count, 7)

    @unittest.skipUnless(os.name=="nt" and __import__("importlib.util").util.find_spec("win32job"), "worker")
    def test_real_worker_one_request(self):
        script = """
import sys
sys.path.insert(0, 'workbench')
import center as m
m.bootstrap()
a=dict(project='inbox',rev=1,to='lab',mode='auto',title='Check',goal='Total',criteria='Sum',request_id='once')
t=m.call('user','task_create',a)['task']
assert m.call('user','task_create',a)['reused']
out=m.call('user','task_wait',dict(id=t['id'],seconds=20))
assert out['state']=='done' and out['result']=='5',out
"""
        env = dict(os.environ, HC_HOME=str(self.home))
        p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", script], cwd=ROOT,
                           capture_output=True, encoding="utf8", timeout=45, env=env)
        for i in range(150):
            try:
                (self.db.parent/"worker.lock").unlink(missing_ok=True)
                break
            except PermissionError:
                time.sleep(.1)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.server.count, 1)
