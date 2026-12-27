# SPDX-License-Identifier: GPL-3.0-only
"""Local decisions on the displayed delivery only."""
import difflib
import sqlite3
import uuid

import center as m
import outcomes


def adopt(board):
    o=board.cur
    t=o["task"]
    undo=o["review_state"]=="adopted"
    try:
        outcomes.record(m,board.path,t["id"],t["version"],o["project"]["rev"],o["delivery"]["n"],undo)
        board.refresh(t["id"])
        board.notice("已撤销，等待核对" if undo else "已收下，未标记为通过验收")
    except (ValueError,sqlite3.Error) as exc:
        board.notice(str(exc))


def request(board):
    from view import Form
    from PyQt5.QtWidgets import QLineEdit
    o=board.cur
    t=o["task"]
    dialog=Form(board,"让它补充",450)
    board.revisionDialog=dialog
    dialog.note=QLineEdit()
    dialog.note.setMaxLength(1200)
    dialog.note.setPlaceholderText("例如，补上数据来源和对应的页码")
    dialog.field("沿用原编号，等待原负责端手动接手",dialog.note)
    nonce=uuid.uuid4().hex

    def send():
        board.api("task_review",id=t["id"],rev=o["project"]["rev"],version=t["version"],
                  round=o["delivery"]["n"],decision="return",request_id=nonce,note=dialog.note.text().strip())
        board.refresh(t["id"])
        board.notice("已退回，等待手动接手")
    dialog.finish("退回补充",send)
    from PyQt5.QtWidgets import QPushButton
    button=next(b for b in dialog.findChildren(QPushButton) if b.text()=="退回补充")
    dialog.note.returnPressed.connect(button.click)
    dialog.note.setFocus()


def snippet(c,obj):
    rc=obj.get("project_receipt") or {}
    size=len(rc.get("group",{})) or int(bool(rc.get("candidate_sha256")))
    if not size or obj["task"]["state"]!="done":
        return ""
    rows=c.execute("""SELECT h.path,h.previous,h.updated FROM jobs3 j JOIN history3 h USING(gid)
                       WHERE j.n=? AND h.seq>j.seq AND h.seq<=j.seq+? AND h.task=? ORDER BY h.seq LIMIT 4""",
                   (obj["delivery"]["n"],size,obj["task"]["id"])).fetchall()
    result=[]
    for name,old,new in rows:
        def lines(v):
            return (v or b"").decode("utf-8-sig","replace").splitlines()
        changes=difflib.unified_diff(lines(old),lines(new),name,name,n=1,lineterm="")
        for line in changes:
            result.append(line[:180])
            if len(result)>=16:
                break
        if len(result)>=16:
            break
    if len(result)>=16 or size>len(rows):
        result.append("… 完整差异见审核改动")
    return "\n".join(result)
