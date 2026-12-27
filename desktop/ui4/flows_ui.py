# SPDX-License-Identifier: GPL-3.0-only
from PyQt5.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QListWidget,QComboBox,
                             QLineEdit,QPlainTextEdit)
import flows
import center as m
from home_ui import button


class Workflow(QDialog):
    def __init__(self,board):
        super().__init__(board)
        self.board = board
        self.setWindowTitle("多步工作流 · 本机控制")
        self.resize(670,565)
        layout = QVBoxLayout(self)
        self.project,self.template,self.pick,self.end = [QComboBox() for _ in range(4)]
        self.project.addItems(board.projects.keys())
        self.project.setCurrentText(board.proj or "inbox")
        self.template.addItems(flows.TEMPLATES.keys())
        self.end.addItems(m.ENDS)
        self.list = QListWidget()
        self.note = QLineEdit()
        self.note.setPlaceholderText("工程任务编号 / 核对意见 / 跳过理由")
        self.summary = QPlainTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setMaximumHeight(95)
        self.pause = button("暂停",lambda:self.act("pause"))
        self.state = QLabel()
        self.state.setWordWrap(True)
        def line(*items):
            row=QHBoxLayout()
            for x in items:
                row.addWidget(x)
            layout.addLayout(row)
        line(self.project,self.template,button("创建流程",self.new))
        line(self.pick,self.pause,button("刷新",self.reload))
        for widget in (self.state,self.list,self.summary):
            layout.addWidget(widget)
        line(self.end,self.note)
        line(button("手动派发",lambda:self.act("start")),button("关联工程任务",lambda:self.act("link")),
             button("本人确认",lambda:self.act("confirm")),button("条件不符，跳过",lambda:self.act("skip")))
        line(button("查看原任务",self.open_task),button("重新安排已取消步骤",lambda:self.act("retry")),button("关闭",self.accept))
        self.project.currentIndexChanged.connect(lambda *_:self.refresh())
        self.pick.currentIndexChanged.connect(lambda *_:self.reload())
        self.list.currentRowChanged.connect(self.detail)
        self.refresh()

    def refresh(self):
        self.pick.blockSignals(True)
        self.pick.clear()
        with m.connect(self.board.path) as c:
            for r in flows.items(c,self.project.currentText()):
                self.pick.addItem(r["title"]+" · "+r["stamp"]+" · "+r["id"][:6],r["id"])
        self.pick.blockSignals(False)
        self.reload()

    def new(self):
        with m.connect(self.board.path, True) as c:
            flows.create(c,self.project.currentText(),self.template.currentText())
        self.refresh()

    def reload(self):
        i = max(self.list.currentRow(),0)
        self.list.clear()
        self.summary.clear()
        self.rows=[]
        self.state.setText("请选择项目和模板。创建流程不会启动模型、授予权限或写回。")
        if self.pick.currentData():
            with m.connect(self.board.path) as c:
                f,self.rows=flows.inspect(c,self.pick.currentData())
            self.pause.setText("继续" if f["paused"] else "暂停")
            done=sum(r["status"] in ("通过","跳过") for r in self.rows)
            self.state.setText(f"{done} / {len(self.rows)} 已完成 · 项目 v{f['rev']} · 暂停只阻止新步骤，已派任务请在原单取消。")
            self.list.addItems([f"{r['num']+1}   {r['title']}     ·     {r['status']}    {r['task']}" for r in self.rows])
            self.list.setCurrentRow(min(i,len(self.rows)-1))

    def detail(self,i):
        if i>=0:
            r=self.rows[i]
            self.summary.setPlainText(r["result"]+"\n"+"\n".join(
                f"{a['stamp']} · {a['task']} · 轮次 {a['round']} · {a['mode']}" for a in r["history"]))

    def act(self,action):
        if not self.rows:
            return
        try:
            with m.connect(self.board.path, True) as c:
                flows.act(c,self.pick.currentData(),self.list.currentRow(),action,
                          self.end.currentText() if action=="start" else self.note.text())
            self.note.clear()
            self.reload()
        except (ValueError,m.sqlite3.Error) as err:
            self.state.setText(str(err)[:170])

    def open_task(self):
        if self.rows and self.rows[self.list.currentRow()]["task"]:
            self.board.reset(self.rows[self.list.currentRow()]["task"])
            self.accept()
