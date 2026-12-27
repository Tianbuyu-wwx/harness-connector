"""Only synthetic profiles. No model or online downloads."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import json

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"workbench"))
import center as m
import maintenance as u
import recovery as r
import setup_peers as s


class Setup(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.db=self.home/r.DATABASES[0]
        m.init(self.db)
        m.call("user","project_save",dict(project="inbox",rev=0,title="Work",brief="Sample"),self.db)
        self.path=self.home/"config.toml"
        self.path.write_bytes(b"# preserved\r\n")
        self.oc=self.home/"opencode.jsonc"
        self.oc.write_bytes(b'{// original\n"mcp":{}}')
        patches=[patch.object(s.wc,"profiles",return_value={"codex":self.path}),
                 patch.object(s.wc,"detect",return_value={"codex"}),
                 patch.object(s.api,"default_profile",return_value=self.oc),
                 patch.object(s.api,"candidates",side_effect=lambda:iter([])),
                 patch.object(s.api,"probe",return_value="服务可用")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_selection_and_conflict(self):
        rows=s.scan(self.home)
        self.assertEqual(set(rows),{"codex","opencode"})
        original=self.oc.read_bytes()
        self.assertEqual(s.apply(self.home,[rows["codex"]]),{"codex":"服务可用"})
        self.assertEqual(self.oc.read_bytes(),original)
        self.assertRaises(ValueError,s.apply,self.home,[rows["codex"]])
        before=self.path.read_bytes()
        self.assertEqual(s.apply(self.home,[rows["opencode"]]),{"opencode":"服务可用"})
        self.assertEqual(self.path.read_bytes(),before)
        self.assertTrue(all(v["state"]=="ready" for v in s.scan(self.home).values()))
        self.oc.write_bytes(b'{"mcp":{"harness_workbench":{"enabled":false}}}')
        new=s.scan(self.home)
        self.assertEqual(new["opencode"]["state"],"conflict")
        self.assertRaises(ValueError,s.apply,self.home,[new["opencode"]])
        self.assertIn(b"false",self.oc.read_bytes())
        self.assertEqual(self.path.read_bytes(),before)

    def test_missing_locked_and_prior_session(self):
        self.oc.unlink()
        self.path.chmod(0o444)
        self.addCleanup(self.path.chmod,0o600)
        row=s.scan(self.home)
        self.assertEqual(list(row),["codex"])
        self.assertEqual(row["codex"]["state"],"locked")
        old=dict(row["codex"],state="ready",seen=dict(version="0.8.0",stamp="2026-01-01"))
        self.assertIn("重连",s.explain(old))
        self.assertIn("待确认",s.explain(old))

    def test_interrupted_and_retained(self):
        draft=self.home/r.SETTINGS[-1]
        draft.write_text("keep","utf8")
        folder=r.snapshot(self.home,r.local_profiles(self.home))
        self.assertEqual((folder/r.SETTINGS[-1]).read_text("utf8"),"keep")
        marker=self.home/u.MARK
        marker.write_text(json.dumps(dict(snapshot=folder.name,version="0.9.0")),"utf8")
        self.assertRaisesRegex(ValueError,"安装中断",u.postcheck,self.home)
        self.assertTrue(marker.exists())
        marker.write_text(json.dumps(dict(snapshot=folder.name,version=m.VERSION)),"utf8")
        self.path.write_bytes(b"# changed")
        self.assertRaises(ValueError,u.postcheck,self.home)
        self.assertEqual(self.path.read_bytes(),b"# changed")
        self.path.write_bytes(b"# preserved\r\n")
        self.assertIn("核对通过",u.postcheck(self.home))
        self.assertFalse(marker.exists())
        m.call("user","task_create",dict(project="inbox",rev=1,title="New",goal="New",criteria="Keep",to="dsh"),self.db)
        self.assertRaises(ValueError,u.compare,folder,self.home)
        self.assertRaises(ValueError,u.download,self.home,"v2.0.0","fake.exe","bad")
        self.assertRaises(ValueError,u.SecureRedirect().redirect_request,None,None,302,"",{},"http://invalid.example/")
