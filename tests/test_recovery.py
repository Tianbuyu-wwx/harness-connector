import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
import sys
import sqlite3
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"workbench"))
import center as m
import recovery as r
import local_history
from connector.core import Center


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.db=self.home/"workbench/center.sqlite3"
        m.init(self.db)
        m.call("user","project_save",dict(project="inbox",title="Inbox",brief="Sample",rev=0),self.db)
        Center(self.home,spawn=False)
        self.key=local_history.offline(self.db)

    def test_restore_preserves_new_work(self):
        profile=self.home/"sample.toml"
        profile.write_bytes(b"# original\r\n")
        old=r.snapshot(self.home,{"sample":profile})
        self.assertEqual((old/"profiles/sample.bak").read_bytes(),profile.read_bytes())
        newer=local_history.offline(self.db)
        target,saved=r.restore(self.home,old)
        self.assertFalse((target/"profiles").exists())
        self.assertEqual(r.diagnostics(target)["tasks"]["done"],1)
        self.assertTrue(r.diagnostics(target)["paused"])
        for root in (saved,self.home):
            with m.connect(root/r.DATABASES[0]) as c:
                self.assertEqual({self.key,newer},{row[0] for row in c.execute("SELECT id FROM tasks")})
        self.assertNotIn("sample",str(r.diagnostics(self.home)))
        (old/"profiles/sample.bak").write_bytes(b"changed")
        self.assertRaises(ValueError,r.restore,self.home,old)
        self.assertRaises(ValueError,r.verify_package,profile,"0"*64)

    def test_transfer_filter_and_online_metadata(self):
        v=dict(id="original",title="Example",state="done",credentials="hidden")
        item=r.portable("共享工作台",v)
        self.assertNotIn("hidden",str(item))
        a=r.migration_copy(self.home,**item)
        self.assertEqual(a,r.migration_copy(self.home,**item))
        self.assertRaises(ValueError,r.portable,"共享工作台",dict(v,note="sk"+"-"+"x"*25))
        with patch("recovery.http.client.HTTPSConnection") as client:
            reply=client.return_value.getresponse.return_value
            reply.status=200
            reply.read.return_value=b'{"tag_name":"v1.2.3","body":"Demo","assets":[{"name":"Harness-Connector-1.2.3-windows-x64.exe","digest":"test"}]}'
            self.assertEqual(r.latest()[0],"v1.2.3")

    def test_locks_space_future_and_running(self):
        with patch("recovery.shutil.disk_usage",return_value=SimpleNamespace(free=0)):
            self.assertRaises(ValueError,r.snapshot,self.home)
        with m.connect(self.db,True) as c:
            self.assertRaises(sqlite3.OperationalError,r.snapshot,self.home)
            c.execute("UPDATE deliveries SET status='running'")
        self.assertRaises(ValueError,r.snapshot,self.home)
        with closing(sqlite3.connect(self.db)) as c,c:
            c.execute("PRAGMA user_version=900")
        self.assertRaises(ValueError,r.snapshot,self.home)
