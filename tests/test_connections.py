import itertools
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"workbench"))
import center as m
import connections as oc
import peers


class Connections(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.db = self.home / "workbench/center.sqlite3"
        m.init(self.db)

    def test_client_lifecycle(self):
        with m.connect(self.db, True) as db:
            for key in ("opencode", "fifth", "sixth"):
                peers.register(db, key, key)
            self.assertRaises(ValueError,peers.register,db,"sixth","Codex")
            peers.register(db, "sixth", "新名称", "removed")
            peers.register(db, "codex", "Code", "disabled")
            self.assertEqual(len(peers.registry(db)), 4)
            self.assertRaises(ValueError, peers.check_active, db, "codex", {})
            peers.register(db, "sixth", "新名称")
            peers.check_active(db, "sixth", {})
        self.assertIn("sixth", oc.probe("sixth", self.home))
        self.assertRaises(Exception, oc.probe, "codex", self.home)

    def test_added_sibling_is_preserved(self):
        file=self.home/"config.jsonc"
        oc.change("oc",file,state=self.home)
        text=file.read_text("utf8")
        file.write_text(text[:-2]+', "second": {"enabled": false}}}',"utf8")
        oc.change("oc",file,True,self.home)
        self.assertEqual(oc.decode(file.read_text("utf8"))[1],{"mcp":{"second":{"enabled":False}}})

    def test_jsonc_round_trip(self):
        for data in ("", "{}", '{"model":"x"}', '{"mcp":{/* here */"a":{"url":"//"},},}',
                     '{"mcp":{"servers":{}}}', '{"x":{"mcp":1},"mcp":{}}'):
            file = self.home/"非默认 path"/"opencode.jsonc"
            file.parent.mkdir(exist_ok=True)
            raw = b"\xef\xbb\xbf"+("// title\r\n"+data if data else data).encode()
            file.write_bytes(raw)
            oc.change("oc", file, state=self.home)
            self.assertEqual(oc.change("oc", file, state=self.home), "配置已匹配")
            file.write_bytes(file.read_bytes()+b"  ")
            oc.change("oc", file, True, self.home)
            self.assertEqual(file.read_bytes(), raw+b"  ")
        for data in ('{"mcp":0}', '{"mcp":{},"mcp":{}}', '{"mcp":{"harness_workbench":{}}}', "{"):
            file.write_text(data, "utf8")
            self.assertRaises(ValueError, oc.change, "oc", file, False, self.home)
            self.assertEqual(file.read_text("utf8"), data)
