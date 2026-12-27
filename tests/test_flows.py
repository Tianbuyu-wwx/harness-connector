import sys
from pathlib import Path
import unittest
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"workbench"))
import center as m
import flows


class Steps(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.db=Path(t.name).resolve()/"db"
        m.init(self.db)
        self.call("user","project_save",project="demo",title="Demo",brief="Sample",rev=0)
        with m.connect(self.db,True) as c:
            self.key=flows.create(c,"demo","资料核对")

    def call(self,who,op,**kw):
        return m.call(who,op,kw,self.db)

    def act(self,i,what="start",who="hermes"):
        with m.connect(self.db,True) as c:
            return flows.act(c,self.key,i,what,who)

    def approve(self,key,owner):
        for version,action in enumerate(("accept","finish"),1):
            out=self.call(owner,"task_update",id=key,action=action,version=version,rev=1,
                          note="Checked",evidence="Compare list")
        self.call("user","task_review",id=key,version=3,rev=1,decision="approve",checks="Rows matched",
                  note="Approved",round=out["delivery"]["n"],request_id="check-"+key)

    def test_resume_and_branch(self):
        a,b=self.act(0),self.act(1)
        self.assertRaises(ValueError,self.act,0)
        self.assertRaises(ValueError,self.act,2)
        self.approve(a,"hermes")
        self.approve(b,"hermes")
        self.act(2,"pause")
        self.assertRaises(ValueError,self.act,2)
        self.act(2,"pause")
        self.approve(self.act(2),"hermes")
        self.assertRaises(ValueError,self.act,3)
        self.approve(self.act(3,"start","codex"),"codex")
        self.act(4,"skip","No difference")
        self.approve(self.act(5),"hermes")
        with m.connect(self.db) as c:
            self.assertTrue(all(r["status"] in ("通过","跳过") for r in flows.inspect(c,self.key)[1]))
            self.assertEqual(c.execute("SELECT count(*) FROM tasks").fetchone()[0],5)

    def test_before_commit_and_retry_bound(self):
        with self.assertRaises(RuntimeError):
            with m.connect(self.db,True) as c:
                flows.act(c,self.key,0,"start","dsh")
                raise RuntimeError()
        for i in range(3):
            key=self.act(0)
            self.call("user","task_update",id=key,version=1,rev=1,action="cancel",note="Stop")
            if i<2:
                self.act(0,"retry")
        self.assertRaises(ValueError,self.act,0,"retry")
        with m.connect(self.db,True) as c:
            key=flows.create(c,"demo","工程修改")
            self.assertRaises(ValueError,flows.act,c,key,0,"start","dsh")
            self.assertRaises(ValueError,flows.act,c,key,3,"confirm","Ready")
            self.assertFalse(c.execute("SELECT * FROM grants3").fetchall())
