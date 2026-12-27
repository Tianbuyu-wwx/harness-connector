"""Windows workbench smoke test with no real profiles, model or Docker."""
import importlib.util
import os
from pathlib import Path
from unittest.mock import patch
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "desktop/ui4"


@unittest.skipUnless(sys.platform == "win32" and importlib.util.find_spec("qfluentwidgets"), "optional desktop")
class WorkbenchDesktop(unittest.TestCase):
    def test_dispatch_progress_return(self):
        sys.path[:0] = [str(UI), str(ROOT / "workbench")]
        from PyQt5.QtCore import Qt
        from PyQt5.QtTest import QTest
        import center as m
        import view
        import panels
        import studio50
        import versions_ui
        import merge_ui
        import diagnosis_ui
        app = view.QApplication.instance() or view.QApplication([])
        view.setup(app)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            db = root / "center.sqlite3"
            m.init(db)
            m.call("hermes", "project_save", dict(project="paper", title="Paper", root=str(root),
                                                    brief="Deduplicate", rev=0), db)
            board = view.Board(db)
            board.setAttribute(Qt.WA_DontShowOnScreen)
            board.resize(1240, 780)
            board.show()
            try:
                QTest.qWait(50)
                self.assertEqual(set(board.agents), set(m.ENDS))
                dlg = panels.Dispatch(board)
                dlg.setAttribute(Qt.WA_DontShowOnScreen)
                dlg.open()
                dlg.agentButtons[m.ENDS.index("dsh")].click()
                self.assertFalse(dlg.auto.isChecked())
                dlg.goal.setPlainText("Find duplicate papers")
                dlg.send.click()
                task = board.cur["task"]
                self.assertEqual(task["owner"], "dsh")
                self.assertEqual(board.cur["delivery"]["mode"], "manual")
                for version, (action, fields) in enumerate([
                    ("accept", {}), ("progress", dict(pct=60, next_step="Check")),
                    ("finish", dict(evidence="Counted"))], 1):
                    m.call("dsh", "task_update", dict(id=task["id"], rev=1, version=version, action=action,
                                                       note="Checked", **fields), db)
                    board.refresh()
                    self.assertEqual(board.cur["task"]["version"], version + 1)
                self.assertEqual(board.cur["delivery"]["result"], "Checked")
                import continuity
                from PyQt5.QtWidgets import QLineEdit, QPlainTextEdit, QPushButton
                board.primary_action()
                dialog = board.reviewDialog
                for entry in dialog.findChildren(QLineEdit):
                    entry.setText("Checked six rows")
                for entry in dialog.findChildren(QPlainTextEdit):
                    if not entry.isReadOnly():
                        entry.setPlainText("Count verified")
                next(b for b in dialog.findChildren(QPushButton) if b.text()=="确认决定").click()
                self.assertEqual(board.cur["review_state"], "approved")
                board.overview()
                overview = board.overviewDialog
                overview.edit_goal(True)
                form = overview.findChildren(view.Form)[-1]
                form.findChildren(continuity.QComboBox)[0].setCurrentIndex(1)
                next(b for b in form.findChildren(QPushButton) if b.text()=="应用模板").click()
                next(b for b in form.findChildren(QPushButton) if b.text()=="保存目标").click()
                self.assertEqual(overview.g["title"], "核对两批文献")
                summary=continuity.anonymous(overview.api("project_resume"))
                self.assertNotIn("文献",summary)
                self.assertNotIn(task["id"],summary)
                overview.reject()
                self.assertFalse(board.grab().isNull())
                board.resize(600, 560)
                QTest.qWait(50)
                self.assertFalse(board.side.isVisible())
                with patch.object(m, "ENDS", (*m.ENDS, "editor")), patch.dict(view.ACTOR, editor="editor"):
                    grant = panels.Permit(board, db, "paper")
                    grant.apply_preset(3)
                    self.assertEqual(grant.roles["editor"].currentIndex(), 0)
                    grant.apply_preset(4)
                self.assertTrue(all(w.currentIndex() == 0 for w in grant.roles.values()))
                self.assertFalse(grant.start.isChecked())
                grant.accept()
                probe = panels.Dispatch(board)
                probe.setAttribute(Qt.WA_DontShowOnScreen)
                probe.open()
                probe.agentButtons[m.ENDS.index("hermes")].click()
                probe.auto.setChecked(True)
                probe.goal.setPlainText("Quota test")
                with patch("panels.ask", return_value=True) as preview, patch("peers.preflight", side_effect=ValueError("hold")):
                    probe.send.click()
                    for _ in range(50):
                        QTest.qWait(25)
                        if not probe.pending:
                            break
                    preview.assert_called_once()
                    self.assertIn("hold", probe.note.text())
                    self.assertTrue(probe.send.isEnabled())
                    self.assertEqual(len(board.tasks), 1)
                probe.accept()
                self.assertIsNotNone(view.fluent())
            finally:
                board.close()
                app.processEvents()

    def test_merge_and_python_contracts(self):
        sys.path[:0] = [str(UI), str(ROOT / "workbench")]
        import line_merge
        import contracts
        base = b"first\nmiddle\nlast\n"
        plan = line_merge.plan(base, {"left": b"a\nmiddle\nlast\n", "right": b"first\nmiddle\nb\n"})
        self.assertEqual(line_merge.render(plan, {}), b"a\nmiddle\nb\n")
        clash = line_merge.plan(base, {"left": b"a\nmiddle\nlast\n", "right": b"b\nmiddle\nlast\n"})
        self.assertRaises(ValueError, line_merge.render, clash, {})
        self.assertEqual(line_merge.render(clash, {0: "right"}), b"b\nmiddle\nlast\n")
        files = {"count.py": b"def total(values): return len(values)\n",
                 "main.py": b"from count import total\nprint(total(items=[]))\n"}
        result = contracts.check(files)
        self.assertTrue(result["issues"], result)

    def test_icon_fallback_reaches_text_and_personal_queue(self):
        sys.path[:0] = [str(UI), str(ROOT / "workbench"), str(ROOT / "desktop")]
        import app_icons
        import board
        import desk_ui
        import view
        app = view.QApplication.instance() or view.QApplication([])
        def clear():
            for fn in (desk_ui.icon, desk_ui.app_pixmap, desk_ui.logo_html, app_icons.codex_logo):
                fn.cache_clear()
        clear()
        self.addCleanup(clear)
        with patch.object(app_icons, "desktop_exe", return_value=None):
            pictures = set()
            for key in app_icons.DESKTOP_NAMES:
                self.assertIsNone(desk_ui.app_pixmap(key))
                self.assertFalse(board.icon(key).isNull())
                self.assertFalse(desk_ui.icon(key, s=23).isNull())
                markup = view.logo_html(key)
                self.assertIn("data:image/png;base64,", markup)
                self.assertNotIn("file:", markup)
                pictures.add(markup)
            self.assertEqual(len(pictures), 3)
            self.assertEqual(view.logo_html("editor"), "")
            self.assertEqual(desk_ui.app_pixmap.cache_info().misses, 3)
        app.processEvents()
