import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest
import tempfile


@unittest.skipUnless(os.name=="nt" and importlib.util.find_spec("qfluentwidgets"),"optional desktop")
class Start(unittest.TestCase):
    def test_short_paths(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable,"-B","-I","-X","utf8","-c",r"""
import sys
sys.path[:0]=['workbench','desktop/ui4']
import center as m
m.bootstrap()
m.call("codex","project_save",dict(project='two',rev=0,title='Two',brief='Demo'))
import view
from PyQt5.QtTest import QTest
from PyQt5.QtCore import Qt
app=view.QApplication(['quick'])
view.setup(app)
board=view.Board()
board.resize(550,550)
board.home()
board.show()
QTest.qWait(130)
w=board.quick
assert w.editor.hasFocus()
w.editor.setPlainText('P01\tP03\nP02\tP04\nP03\tP05')
QTest.keyClick(w.editor, Qt.Key_Return, Qt.ControlModifier)
assert w.output=='P01\nP02\nP03\nP04\nP05' and 'A3、B1' in w.detail.toPlainText()
assert board.api('task_list',view='all')['total']==0
w.editor.clear()
p=m.DB.parent/'sample.csv'
p.write_text("id,count\n004,3\n005,4")
w.attach_files([p])
w.go.click()
assert w.output=="004\n005"
p.write_text("id,count\n009,3")
w.go.click()
assert "变化" in w.issue.text()
w.clear_files()
w.mode.setCurrentIndex(w.mode.findData("manual"))
w.editor.setPlainText("Original draft")
w.project.setCurrentIndex(w.project.findData('two'))
assert not w.editor.toPlainText() and not w.files
w.project.setCurrentIndex(w.project.findData('inbox'))
assert w.editor.toPlainText()=="Original draft"
board.close()
board=view.Board()
board.home()
board.show()
QTest.qWait(90)
w=board.quick
assert w.editor.toPlainText()=="Original draft"
w.go.click()
w.go.click()
assert board.cur['task']['state']=='queued' and board.api('task_list',view='all')['total']==1
from PyQt5.QtWidgets import QPushButton
task=board.cur["task"]
board.routebtn.click()
QTest.qWait(75)
dlg=board.relayDialog
assert dlg.args and dlg.args['version']==task['version']
next(b for b in dlg.findChildren(QPushButton) if b.text()=='确认转交并复制').click()
QTest.qWait(90)
assert board.cur['task']['id']==task['id'] and board.cur['task']['owner']!=task['owner']
board.primary.click()
assert task['id'] in app.clipboard().text() and "task_context" in app.clipboard().text()
assert board.api('worker_status')['started_today']==0
board.close()
"""],cwd=root,env=dict(os.environ,HC_HOME=tmp,QT_QPA_PLATFORM='offscreen'),check=True,timeout=35)
