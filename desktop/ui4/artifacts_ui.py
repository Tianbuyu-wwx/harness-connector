# SPDX-License-Identifier: GPL-3.0-only
from pathlib import Path
from PyQt5.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QListWidget,QPlainTextEdit,QFileDialog,QCheckBox
import artifacts as api
from home_ui import button
import center as m


class Evidence(QDialog):
    def __init__(self,board):
        super().__init__(board)
        self.db=board.path
        task=(board.cur or {}).get("task",{})
        self.project=task.get("project") or board.proj or "inbox"
        self.task=task.get("id","")
        self.setWindowTitle("成果与来源 · "+self.project)
        self.resize(675,510)
        box=QVBoxLayout(self)
        self.bind=QCheckBox("关联当前任务 "+self.task+"，采纳后其他端可见摘要指纹和轮次")
        self.bind.setEnabled(bool(self.task))
        self.list=QListWidget()
        self.detail=QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.status=QLabel("只读检查所选来源，不会执行文件。重名时请逐项核对路径和摘要。")
        self.status.setWordWrap(True)
        for widget in (self.bind,self.list,self.detail,self.status):
            box.addWidget(widget)
        row=QHBoxLayout()
        box.addLayout(row)
        for label,fn in [("选择文件",lambda:self.add(False)),("目录 / Git",lambda:self.add(True)),
                         ("重新核对",self.refresh),("本人采纳",lambda:self.decide(True)),
                         ("撤销来源",lambda:self.decide(False)),("关闭",self.accept)]:
            row.addWidget(button(label,lambda fn=fn:self.run(fn)))
        self.list.currentRowChanged.connect(self.preview)
        self.refresh()

    def run(self,fn):
        try:
            fn()
        except Exception as exc:
            self.status.setText(str(exc)[:140] if type(exc) is ValueError else "无法核验，请检查文件版本、格式、大小或权限。")

    def refresh(self):
        index=max(0,self.list.currentRow())
        self.list.clear()
        self.detail.clear()
        with m.connect(self.db) as c:
            self.rows=api.list_for(c,self.project)
            for r in self.rows:
                r["current"]=api.verify(c,r)
                self.list.addItem(f"#{r['n']}    {Path(r['path']).name}    ·    {r['current']}    ·    {r['digest'][:12]}")
        self.list.setCurrentRow(min(index,len(self.rows)-1))

    def preview(self,i):
        if i<0:
            return
        r=self.rows[i]
        conflicts=[str(x["n"]) for x in self.rows if Path(x["path"]).name.casefold()==Path(r["path"]).name.casefold()
                   and x["digest"]!=r["digest"] and x["status"]!="已撤销"]
        self.detail.setPlainText("\n".join([r["path"],r["digest"],r["note"],
            f"项目版本 {r['rev']} · {r['task']} · 回执 {r['round'] or '未关联'}",
            "登记 "+r["stamp"],"本人采纳 "+(r["accepted"] or "尚未采纳"),
            "同名不同版本 · "+", ".join(conflicts) if conflicts else ""]))

    def add(self,directory):
        name=QFileDialog.getExistingDirectory(self,"选择浅层目录") if directory else QFileDialog.getOpenFileName(self,"选择成果")[0]
        if name:
            with m.connect(self.db,True) as c:
                api.propose(c,self.project,Path(name),self.task if self.bind.isChecked() else "")
            self.refresh()
            self.list.setCurrentRow(0)

    def decide(self,accept):
        if self.list.currentRow()<0:
            return
        with m.connect(self.db,True) as c:
            api.decide(c,self.rows[self.list.currentRow()]["n"],accept)
        self.refresh()
