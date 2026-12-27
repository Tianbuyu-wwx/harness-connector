"""Check the selector against a reopened registry, without importing a user's account."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(os.name=="nt" and importlib.util.find_spec("qfluentwidgets"),"optional desktop")
class Selector(unittest.TestCase):
    def test_only_opencode_available(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            env=dict(os.environ,HC_HOME=tmp,QT_QPA_PLATFORM="offscreen")
            def run(script):
                subprocess.run([sys.executable,"-B","-I","-X","utf8","-c",
                                "import sys;sys.path[:0]=['workbench','desktop/ui4'];import center as m,peers\n"+script],
                               env=env,cwd=root,timeout=25,check=True)
            run("""
m.bootstrap()
with m.connect(write=True) as c:
    for k in m.ENDS:
        peers.register(c,k,k,'disabled')
    peers.register(c,'opencode','OpenCode',kind='opencode')
    peers.register(c,'five','Fifth','removed')
    peers.register(c,'six','Sixth','disabled')
""")
            run("""
import view
from PyQt5.QtTest import QTest
app=view.QApplication(['test'])
view.setup(app)
board=view.Board()
board.show()
board.create()
QTest.qWait(100)
w=board.dispatchDialog
assert not w.to.isHidden() and m.ENDS[w.to.currentIndex()]=='opencode'
assert w.auto.isHidden() and w.send.isEnabled()
assert sum(w.to.model().item(i).isEnabled() for i in range(len(m.ENDS)))==1
w.accept()
board.close()
app.processEvents()
""")
