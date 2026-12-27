import tempfile
import sys
import os
import json
import subprocess
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"workbench"))
import center as m
import peers


class Contract(unittest.TestCase):
    def test_single_opencode_and_reconnect(self):
        with tempfile.TemporaryDirectory() as t:
            home=Path(t).resolve()
            env=dict(os.environ,HC_HOME=str(home))
            db=home/"workbench/center.sqlite3"
            m.init(db)
            with m.connect(db,True) as c:
                for key in peers.BUILTINS:
                    peers.register(c,key,key,"disabled")
                peers.register(c,"opencode","OpenCode",kind="opencode")
            script="""
import sys
sys.path.insert(0,'workbench')
import center as m
m.bootstrap()
a=dict(project='inbox',rev=1,to='opencode',title='Only one',goal='Count',criteria='Count',request_id='single')
t=m.call('user','task_create',a)['task']
print(t['id'])
"""
            def run(*args):
                p=subprocess.run([sys.executable,"-B","-I","-X","utf8",*args],env=env,cwd=ROOT,
                                 capture_output=True,check=True,timeout=15,encoding="utf8")
                return p.stdout.strip()
            key=run("-c",script)
            def update(action,version):
                return json.loads(run(str(ROOT/"workbench/center.py"),"--client","opencode","task_update",
                                      json.dumps(dict(id=key,action=action,version=version,rev=1,
                                                      note="Count 5",evidence="Six minus one"))))
            update("accept",1)
            self.assertRaises(subprocess.CalledProcessError,update,"finish",1)
            result=update("finish",2)
            m.call("user","task_review",dict(id=key,rev=1,version=3,round=result["delivery"]["n"],
                decision="approve",note="Verified",checks="Compared counts",request_id="approval"),db)
            with m.connect(db,True) as c:
                peers.register(c,"opencode","OpenCode","removed",kind="opencode")
            self.assertRaises(m.Fault,m.call,"codex","task_wait",dict(id=key,seconds=0),db)
            with m.connect(db,True) as c:
                peers.register(c,"opencode","Reconnected",kind="opencode")
            self.assertEqual(run("-c",script),key)
            with m.connect(db,True) as c:
                self.assertRaises(ValueError,peers.register,c,"mimic","Reconnected")
            self.assertEqual(m.call("user","task_get",dict(id=key),db)["review_state"],"approved")
