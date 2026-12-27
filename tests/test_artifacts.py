import sys
from pathlib import Path
import unittest
import tempfile
import zipfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"workbench"))
import center as m
import artifacts as api
import local_history


class Evidence(unittest.TestCase):
    def test_same_name_offline_and_revocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp).resolve()
            db=folder/"center.sqlite3"
            m.init(db)
            m.call("user","project_save",dict(project="inbox",title="Test",brief="Sample",rev=0),db)
            key=local_history.offline(db)
            a,b=folder/"final.md",folder/"old"/"final.md"
            b.parent.mkdir()
            a.write_text("One")
            b.write_text("Two")
            with m.connect(db,True) as c:
                i=api.propose(c,"inbox",a,key)
                j=api.propose(c,"inbox",b)
                self.assertRaises(ValueError,api.decide,c,i,True)
                api.decide(c,j,True)
                old,new=api.list_for(c,"inbox")
                self.assertNotEqual(old["digest"],new["digest"])
            t=m.call("user","task_get",dict(id=key),db)
            m.call("user","task_review",dict(id=key,rev=1,round=t["delivery"]["n"],version=t["task"]["version"],
                   checks="Count checked",note="Approved",decision="approve",request_id="check"),db)
            with m.connect(db,True) as c:
                api.decide(c,i,True)
            out=m.call("hermes","task_get",dict(id=key),db)
            self.assertEqual(len(out["artifacts"]),1)
            self.assertNotIn(str(a),str(out))
            a.write_text("Revision")
            with m.connect(db,True) as c:
                old,new=api.list_for(c,"inbox")
                self.assertEqual(api.verify(c,new),"内容已变化")
                self.assertEqual(api.verify(c,old),"已采纳")
                b.unlink()
                self.assertEqual(api.verify(c,old),"不可读或离线")
                api.decide(c,i,False)
                self.assertFalse(api.public(c,out["task"]))

    def test_file_types_and_git_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp).resolve()
            meta=folder/".git"
            meta.mkdir()
            (meta/"HEAD").write_text("a"*40)
            self.assertIn("HEAD",api.examine(folder)[1])
            doc=folder/"a.docx"
            with zipfile.ZipFile(doc,"w") as z:
                z.writestr("word/document.xml","<doc><p/></doc>")
                z.writestr("docProps/app.xml","<root><Pages>4</Pages></root>")
            self.assertIn("页数 4",api.examine(doc)[1])
            self.assertIn("数据 1 行",api.summary(Path("sample.csv"),b"x,y\n1,2"))
            self.assertRaises(ValueError,api.summary,Path("sample.csv"),b"x,y\n1")
            self.assertRaises(ValueError,api.summary,Path("sample.exe"),b"x")
            self.assertIn("未运行",api.summary(Path("sample.py"),b"raise RuntimeError()"))
