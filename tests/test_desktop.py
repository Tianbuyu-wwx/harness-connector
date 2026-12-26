"""Offline tests of the optional desktop against a disposable real CLI."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from connector.core import Center


@unittest.skipUnless(importlib.util.find_spec("PyQt5") and sys.platform == "win32", "optional Windows desktop")
class BoardFlow(unittest.TestCase):
    def test_view(self):
        from PyQt5.QtCore import Qt
        from PyQt5.QtTest import QTest
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
        import board
        app = board.QApplication.instance() or board.QApplication([])
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"HC_HOME": d}), \
                patch.object(board, "HOME", Path(d)):
            w = board.Board()
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.resize(610, 535)
            w.show()
            def until(condition):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    QTest.qWait(80)
                    if not w.jobs and condition():
                        return
                self.fail("window did not reach expected state")
            try:
                until(lambda: w.demo.isVisible())
                self.assertFalse(w.rail.isVisible())
                w.probe.click()
                menu = w.findChild(board.QMenu, "endpoints")
                self.assertTrue(menu)
                choice = next(a for a in menu.actions() if a.data() == "local")
                choice.trigger()
                menu.close()
                until(lambda: w.mode == "local")
                self.assertFalse(any(w.ends.values()))
                self.assertEqual(Center(d, spawn=False).status()["endpoint"], "local")
                w.demo.click()
                until(lambda: w.current and w.current["state"] == "returned")
                self.assertIn("2 + 3", w.body.toPlainText())
                self.assertTrue(w.action.isVisible())
                w.back.click()
                self.assertTrue(w.rail.isVisible())
                w.resize(1090, 680)
                w.open_item()
                self.assertTrue(w.paper.isVisible() and w.rail.isVisible())
                center = Center(d, spawn=False)
                center.review(w.current["id"], "approve", "verified")
                w.refresh()
                until(lambda: w.current["state"] == "approved")
                self.assertFalse(w.action.isVisible())
                w.search.setText("not-a-match")
                self.assertEqual(w.listing.count(), 0)
                w.search.clear()
                until(lambda: w.listing.count() == 1)
                from connector import runners
                script = Path(d) / "sample.py"
                script.write_text("print(1234)", encoding="utf8")
                with patch.object(runners, "HOME", Path(d)):
                    runners.allow("sample", "run", [str(script)], 60)
                w.compose.click()
                until(lambda: bool(w.findChildren(board.QDialog)))
                win = w.findChildren(board.QDialog)[0]
                choice = win.findChild(board.QComboBox)
                self.assertEqual(choice.itemData(1)["name"], "sample")
                choice.setCurrentIndex(1)
                next(b for b in win.findChildren(board.QPushButton) if b.text() == "确认执行").click()
                until(lambda: w.current["kind"] == "run" and w.current["state"] == "returned")
                self.assertIn("1234", w.body.toPlainText())
            finally:
                w.close()
                QTest.qWait(200)
