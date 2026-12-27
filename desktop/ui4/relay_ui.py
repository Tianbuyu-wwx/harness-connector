# SPDX-License-Identifier: GPL-3.0-only
"""Manual relay with one visible preview and an explicit send."""
import sqlite3
import subprocess

from PyQt5.QtWidgets import QPlainTextEdit, QMessageBox
import center as m
import peers
from desk_ui import button, txt, add, box, MUTED
from view import Form, ACTOR


def phrase(t):
    return (f"用 harness_workbench 的 task_context 查看 {t['id']}。先核对当前身份应为 "
            f"{ACTOR[t['owner']]}，再用 task_get 读取要求和已授权范围。如已完成只报告结果；"
            "若仍需接手则沿用原编号，按实际情况更新。不要重复派单或自行扩大授权。")


def open_receiver(board):
    from app_icons import desktop_exe
    if not board.cur:
        return
    task=board.cur["task"]
    actor=task["owner"]
    exe=desktop_exe(actor)
    if not exe:
        board.copy()
        board.notice("已复制接手指令，请到接收端粘贴。未发送消息。")
        return
    if QMessageBox.question(board,"打开接收端","复制接手指令并打开以下本机程序？\n"+str(exe)+
                            "\n不会自动粘贴或发送消息。",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
        return
    board.copy()
    try:
        subprocess.Popen([str(exe)],cwd=exe.parent)
    except OSError:
        board.notice("程序未打开。接手指令已复制，请手动粘贴。")


def relay(board):
    from panels import agent_choice
    t=board.cur["task"]
    d=board.cur.get("delivery") or {}
    returned=t["state"]=="done"
    if not returned and (d.get("mode")!="manual" or d.get("status")!="manual"):
        board.transfer()
        return
    with m.connect(board.path) as c:
        rows=peers.registry(c)
    ends=[k for k in m.ENDS if k!=t["owner"] and peers.available(k,rows)]
    if not ends:
        board.notice("没有其他可用端，请先检查连接。")
        return
    dlg=Form(board,"手动转交",554)
    board.relayDialog=dlg
    dlg.target=agent_choice(ends)
    dlg.field("接收端",dlg.target)
    if returned:
        from PyQt5.QtWidgets import QLineEdit
        note=QLineEdit("请核对上轮结果并补充依据")
        note.setMaxLength(1200)
        dlg.field("补充要求",note)
    preview=QPlainTextEdit()
    preview.setReadOnly(True)
    preview.setFixedHeight(194)
    dlg.field("接收端可见内容",preview)
    dlg.layout().addWidget(txt("保留任务编号。旧材料不自动转发，不启动模型。",13,400,MUTED,True))

    def change():
        dlg.args=None
        try:
            extra=dict(next_step=note.text()) if returned else {}
            result=board.api("task_context",id=t["id"],to=ends[dlg.target.currentIndex()],**extra)
            key="revise" if returned else "transfer"
            if not result.get(key) or result["version"]!=t["version"]:
                raise ValueError("任务有变化，请返回刷新。")
            fields=result["receiver"]
            names={"title":"任务","goal":"目标","requirements":"要求","evidence":"原有依据",
                   "project_brief":"项目","refs":"参考","note":"进度","next_step":"下一步"}
            preview.setPlainText("\n\n".join(n+"　"+fields[k] for k,n in names.items() if fields.get(k)))
            dlg.args=result[key]
        except (ValueError,m.Fault,sqlite3.Error) as e:
            preview.setPlainText(str(e))
    dlg.target.currentIndexChanged.connect(change)
    if returned:note.textChanged.connect(change)
    change()

    def advanced():
        dlg.reject()
        board.transfer()
    if not returned:dlg.layout().addWidget(button("补充材料或更改方式",None,advanced,"ghost"))

    def send():
        if not dlg.args:
            raise ValueError("当前无法直接转交，请重新核对。")
        board.api("task_review" if returned else "task_update",**dlg.args)
        board.refresh(t["id"])
        if board.cur and board.cur["task"]["id"]==t["id"]:
            board.copy()
            board.notice("已复制接手指令，等待 "+ACTOR[dlg.args["to"]]+" 接手")
    dlg.finish("确认转交并复制",send)
