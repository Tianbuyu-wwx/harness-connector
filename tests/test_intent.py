import tempfile
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'workbench'))
import center as m
import intent
import lists
import artifacts
import project_ops
import peers


class LocalActions(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.db=self.root/"sample.db"
        m.init(self.db)
        with m.connect(self.db,True) as c:
            m.apply(c,"user","project_save",dict(project="lab",title="Analysis",brief="Demo",root=str(self.root),rev=0))

    def route(self,text,mode="smart"):
        with m.connect(self.db) as c:
            return intent.route(m,c,"lab",text,mode)

    def test_two_lists(self):
        for mode,expect in [("去重","unique"),("对比","compare")]:
            action,_,_,text=self.route(mode+"\na\tb\nc\tc")
            self.assertEqual(action,expect)
            rows=lists.table(text)
            self.assertEqual(lists.compare([lists.column(rows,i) for i in (0,1)])[0],"仅 A 1  ·  仅 B 1  ·  两批都有 1")
        self.assertEqual(self.route("继续上次")[0],"resume")
        self.assertRaises(ValueError,self.route,"执行命令 something")

    def test_no_automatic_model(self):
        self.assertRaises(ValueError,self.route,"unknown")
        self.assertRaises(ValueError,self.route,"请让 Codex 核对并交给 Hermes")
        self.assertEqual(self.route("交给 Hermes 整理","saving")[:2],("manual","hermes"))
        with m.connect(self.db,True) as c:
            c.execute("CREATE TABLE discoveries(peer TEXT PRIMARY KEY,source TEXT,version TEXT,stamp TEXT)")
            c.execute("INSERT INTO discoveries VALUES(?,?,?,?)",("codex","codex",m.VERSION,m.now()))
            peers.register(c,"hermes","Hermes","disabled")
        self.assertEqual(self.route("整理资料")[:2],("manual","codex"))
        self.assertRaises(ValueError,self.route,"让 Hermes 整理资料")

    def test_stale_artifact(self):
        f=self.root/"sample.txt"
        f.write_bytes(b"first")
        self.assertEqual(self.route("打开最近成果")[0],"artifact")
        with m.connect(self.db,True) as c:
            n=artifacts.propose(c,"lab",f)
            artifacts.decide(c,n,True)
            self.assertEqual(intent.latest(m,c,"lab")["n"],n)
            f.write_bytes(b"later")
            self.assertRaises(ValueError,intent.latest,m,c,"lab")

    def test_check_binds_current_grant(self):
        spec=dict(project="lab",root=str(self.root),rights={"hermes":"run"},files={"check.py":"r"},
                  commands={"verify":["check.py"]},image="sha256:"+"1"*64)
        (self.root/"check.py").write_bytes(b"print(1)")
        # The on-disk grant boundary is Windows-only. Exercise the actual guard on Windows
        # and use the same sample bytes to test grant rotation on other systems.
        if sys.platform!="win32":
            source=self.root/"check.py"
            reader=patch.object(project_ops,"on_disk",return_value=(source,source.read_bytes()))
            reader.start()
            self.addCleanup(reader.stop)
        project_ops.grant(m,spec,self.db)
        action,who,plan,_=self.route("运行检查")
        self.assertEqual((action,who),("run","hermes"))
        project_ops.grant(m,spec,self.db)
        with patch("peers.worker_available"),patch("dispatch.wake") as wake:
            self.assertRaises(m.Fault,intent.run,m,self.db,"lab",1,who,plan,"old")
            wake.assert_not_called()
            new=self.route("运行检查")[2]
            result=intent.run(m,self.db,"lab",1,who,new,"new")
            self.assertEqual(result["delivery"]["status"],"waiting")
            with m.connect(self.db) as c:
                self.assertEqual(c.execute("select json_extract(spec,'$.job') from jobs3").fetchone()[0],"run")
