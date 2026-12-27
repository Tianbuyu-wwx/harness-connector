import sqlite3
import tempfile
import unittest
import sys
from pathlib import Path
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"workbench"))
import center as m
import local_history as h


class History(unittest.TestCase):
    def test_archive_and_demo(self):
        with tempfile.TemporaryDirectory() as t:
            home = Path(t).resolve()
            db = home/"workbench/center.sqlite3"
            m.init(db)
            m.call("user", "project_save", dict(project="inbox", title="Inbox", brief="Offline", rev=0), db)
            key = h.offline(db)
            record = m.call("user", "task_get", dict(id=key), db)
            self.assertEqual(record["review_state"], "pending")
            self.assertIn("P03", record["task"]["evidence"])
            self.assertIn("5", record["task"]["note"])
            self.assertEqual(len(h.rows(db,"tasks")), 1)
            private = home/"queue.sqlite3"
            with closing(sqlite3.connect(private)) as c, c:
                c.execute("CREATE TABLE task(id TEXT, title TEXT, state TEXT, input TEXT)")
                c.execute("INSERT INTO task VALUES('A','Private','done','hidden')")
            raw = private.read_bytes()
            row, = h.rows(private,"task")
            for _ in range(2):
                ident = h.local_copy(home, "个人队列", row)
            result, = h.rows(home/"history.sqlite3","imports")
            self.assertEqual(result["id"], ident)
            self.assertNotIn("hidden", str(result))
            self.assertEqual(raw, private.read_bytes())
            self.assertFalse(h.rows(db, "tasks", query="Private"))
