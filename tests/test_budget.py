import concurrent.futures
import tempfile
from pathlib import Path
import unittest
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"workbench"))
import center as m
import budget
import dispatch
import peers
import executors


class Limits(unittest.TestCase):
    def test_atomic_capacity_and_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()/"queue.db"
            m.init(path)
            with m.connect(path,True) as c:
                m.apply(c,"user","project_save",dict(project="lab",rev=0,title="Lab",brief="Demo"))
                for k in ("codex","dsh"):
                    dispatch.call_locked(m,c,"user","task_create",dict(project="lab",to=k,title=k,rev=1,
                                         goal="Demo",criteria="Count",mode="auto"))
                budget.set_limit(c,"project","lab",1,False)
                candidates = list(c.execute("SELECT n,owner FROM deliveries"))
                self.assertFalse(budget.recommend(m,c,"lab",auto=True,private=True)[0])
                self.assertFalse(budget.recommend(m,c,"lab",kind="run")[0])
                self.assertEqual(budget.recommend(m,c,"lab",auto=True)[0][0][0],"hermes")
            def start(row):
                try:
                    with m.connect(path,True) as c:
                        budget.start(c,"lab",row[1],row[0],m.now())
                    return True
                except ValueError:
                    return False
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                self.assertEqual(sum(pool.map(start,candidates)),1)
            with m.connect(path,True) as c:
                self.assertEqual(budget.meter(c,"project","lab")[0],1)
                budget.set_limit(c,"project","lab",-1,True)
                self.assertRaises(ValueError,budget.check,c,"lab","codex")
                peers.register(c,"lab","Loopback")
                executors.save(c,"lab","mock","http://127.0.0.1:1234/v1/chat/completions",enabled=True)
                budget.check(c,"lab","lab")
                budget.set_limit(c,"executor","lab",0,False)
                self.assertRaises(ValueError,budget.check,c,"lab","lab")
                self.assertFalse(budget.recommend(m,c,"lab",auto=True)[0])
