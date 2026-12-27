# SPDX-License-Identifier: MIT
"""Local navigation. Imports live outside the shared store and cannot enqueue work."""
import hashlib
import json
import sqlite3
from pathlib import Path
from contextlib import closing
from connections import sources
import center as m
import peers

TEMPLATES = {
    "资料核对": ("比对两批记录，列出重复项和唯一标识。", "给出每批总数、去重数与差异依据"),
    "代码检查": ("检查选中代码的边界条件与回归风险，先不修改。", "附触发条件、位置和可复现步骤"),
    "文档交付": ("核对文档版本与修改要求，整理交付清单。", "注明版本、已核对段落和未验证项"),
}


def offline(path):
    with m.connect(path, True) as c:
        import dispatch
        owner = next((k for k in m.ENDS if peers.available(k, peers.registry(c))), None)
        if not owner:
            raise ValueError("请启用一个演示身份")
        project = m.project(c, "inbox")
        def call(who, op, **kw):
            m.validate(op, kw)
            return dispatch.call_locked(m, c, who, op, kw)
        t = call("user", "task_create", project="inbox", to=owner, rev=project["rev"],
                 title="离线示例 · 两批资料去重", mode="manual", goal="统计唯一编号",
                 materials="A = P01 P02 P03\nB = P03 P04 P05", criteria="核对唯一编号数量和重复项")["task"]
        batches = "P01 P02 P03 P03 P04 P05".split()
        repeated = sorted({x for x in batches if batches.count(x) > 1})
        for action, note in (("accept","离线演示 · 本机计算，未启动客户端"),
                             ("finish",f"离线演示 · 共 {len(batches)} 条，去重后 {len(set(batches))} 条")):
            t = call(owner, "task_update", id=t["id"], rev=project["rev"], version=t["version"],
                     action=action, note=note, evidence="重复编号 "+" ".join(repeated))["task"]
        return t["id"]


def rows(file, table, offset=0, query=""):
    if table not in ("tasks", "task", "imports") or not file.is_file():
        return []
    with closing(sqlite3.connect(file.resolve().as_uri()+"?mode=ro", uri=True, timeout=1)) as c:
        c.execute("PRAGMA trusted_schema=OFF")
        c.row_factory = sqlite3.Row
        fields = {r[1] for r in c.execute("PRAGMA table_info("+table+")")}
        names = [k for k in ("id","title","state","project","note","goal","criteria","evidence","source","origin")
                 if k in fields]
        if not {"id","title","state"} <= fields:
            raise ValueError("旧库字段不兼容，请用原程序查看")
        return [dict(r) for r in c.execute("SELECT "+",".join(names)+" FROM "+table+
                " WHERE instr(lower(id||' '||title), lower(?)) ORDER BY rowid DESC LIMIT 50 OFFSET ?",
                (query, offset))]


def local_copy(home, source, row):
    if source not in list(sources(home))[1:]:
        raise ValueError("仅接受个人或旧版历史")
    record = {k:str(row.get(k,"")) for k in ("id","title","state","project","note","goal","criteria","evidence")}
    marker = json.dumps([source, record], ensure_ascii=False)
    ident = "archive-" + hashlib.sha256(marker.encode()).hexdigest()[:24]
    with closing(sqlite3.connect(home/"history.sqlite3")) as c, c:
        c.execute("""CREATE TABLE IF NOT EXISTS imports(id TEXT PRIMARY KEY, source TEXT, origin TEXT,
                   title TEXT, state TEXT, project TEXT, note TEXT, goal TEXT, criteria TEXT, evidence TEXT)""")
        c.execute("INSERT OR IGNORE INTO imports VALUES(?,?,?,?,?,?,?,?,?,?)", (ident,source,*record.values()))
    return ident
