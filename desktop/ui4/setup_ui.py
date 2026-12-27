# SPDX-License-Identifier: GPL-3.0-only
"""Preview only known clients. Never send commands to a chat."""
from PyQt5.QtCore import Qt,QThread,pyqtSignal
from PyQt5.QtWidgets import QCheckBox,QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPlainTextEdit
from home_ui import button
import center as m
import setup_peers as api


class Operation(QThread):
    done=pyqtSignal(object)
    def __init__(self,parent,fn):
        super().__init__(parent)
        self.fn=fn

    def run(self):
        try:
            result=self.fn()
        except Exception as exc:
            result=exc
        self.done.emit(result)


def label(text):
    value=QLabel(text)
    value.setTextFormat(Qt.PlainText)
    value.setWordWrap(True)
    return value


class Setup(QDialog):
    def __init__(self,board):
        super().__init__(board)
        self.board=board
        self.home=board.path.parent.parent
        self.setWindowTitle("连接与复测")
        self.setStyleSheet("""QDialog{background:#f8f9fd;color:#252c45}
            QCheckBox{color:#262e46;font-size:14px;font-weight:600;min-width:108px}
            QPlainTextEdit{border:1px solid #e0e4f0;border-radius:9px;background:white;padding:8px;color:#34415b}
            QLabel{color:#34415b;font-size:13px}
            QPushButton{border:1px solid #dadeeb;border-radius:8px;background:white;font-size:13px;
            color:#34415b;padding:0 8px} QPushButton:hover{background:#edebff}
            QPushButton:disabled{background:#f2f3f7;color:#8991a5}
            QPushButton#connect{background:#554ad9;color:white;border:0}
            QPushButton#connect:hover{background:#4237bd}""")
        self.setMinimumWidth(580)
        self.resize(675,515)
        box=QVBoxLayout(self)
        box.setContentsMargins(22,20,22,18)
        box.setSpacing(10)
        title=label("连接本机客户端")
        title.setStyleSheet("font-weight:600;font-size:21px;color:#202641")
        box.addWidget(title)
        box.addWidget(label("只接入勾选的客户端。先在本机备份，保留其他服务。不会启动模型或自动发送消息。"))
        self.rows=api.scan(self.home)
        self.checks={}
        self.busy=False
        self.lines={}
        for key,row in self.rows.items():
            check=QCheckBox(row["label"])
            check.setAccessibleName(row["label"])
            check.setChecked(row["state"] in ("missing","register"))
            check.setEnabled(row["state"] in ("missing","register","ready"))
            self.checks[key]=check
            line=QHBoxLayout()
            line.addWidget(check)
            text=label(api.explain(row))
            self.lines[key]=text
            line.addWidget(text,1)
            box.addLayout(line)
            path=str(row["path"])
            loc=label(path if len(path)<=72 else "…"+path[-70:])
            loc.setToolTip(path)
            loc.setStyleSheet("color:#646e89;font-size:12px")
            box.addWidget(loc)
        self.log=QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlainText(("复测仅验证工作台服务。需要核对旧聊天时，在该端调用 connection_status。"
                               if self.rows else "未发现支持的客户端。可以先用本机功能，或进入高级设置。"))
        box.addWidget(self.log)
        line=QHBoxLayout()
        self.more=button("高级设置",self.advanced)
        self.check=button("复测已配置端",lambda:self.start(True))
        self.confirm=button("备份并连接所选端",lambda:self.start(False))
        self.confirm.setObjectName("connect")
        self.closebtn=button("关闭",self.reject)
        for b in (self.more,self.check,self.confirm,self.closebtn):line.addWidget(b)
        box.addLayout(line)
        self.refresh()

    def refresh(self):
        self.check.setEnabled(any(r["state"]=="ready" for r in self.rows.values()))
        self.confirm.setVisible(any(r["state"] in ("missing","register") for r in self.rows.values()))

    def advanced(self):
        from connections_ui import Manager
        self.accept()
        Manager(self.board).exec_()

    def reject(self):
        if not self.busy:super().reject()

    def start(self,test):
        if self.busy:return
        chosen=[r for k,r in self.rows.items() if self.checks[k].isChecked()]
        rows=([r for r in self.rows.values() if r["state"]=="ready" and
              (not any(x["state"]=="ready" for x in chosen) or r in chosen)] if test else chosen)
        if not rows:
            self.log.setPlainText("请先勾选要处理的客户端。")
            return
        self.busy=True
        self.setEnabled(False)
        self.log.setPlainText("正在复测本机服务…" if test else "正在备份和连接…")
        self.job=Operation(self,lambda:api.apply(self.home,rows))
        self.job.done.connect(self.finished_check)
        self.job.start()

    def finished_check(self,report):
        self.job.wait()
        self.busy=False
        self.setEnabled(True)
        if isinstance(report,Exception):
            self.log.setPlainText(str(report) if type(report) is ValueError else "操作未完成，请核对权限和配置。")
            return
        try:
            self.rows=api.scan(self.home)
            for key,row in self.rows.items():
                if key not in self.lines:continue
                self.lines[key].setText(api.explain(row))
                self.checks[key].setChecked(row["state"] in ("missing","register"))
            self.refresh()
        except Exception:
            self.log.setPlainText("状态已变化，请重新打开连接页。")
            return
        self.log.setPlainText("\n".join(self.rows[k]["label"]+" · "+v for k,v in report.items() if k in self.rows))
        if "opencode" in report and "opencode" not in m.ENDS and self.rows.get("opencode",{}).get("state")=="ready":
            self.log.appendPlainText("OpenCode 已登记。关闭此页后工作台将刷新，其他聊天不会被关闭。")
            self.board.reload_peers=True
