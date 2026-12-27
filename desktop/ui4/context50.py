# SPDX-License-Identifier: GPL-3.0-only
"""Calibrate project cards against the active, explicitly approved snapshot only."""
from pathlib import Path
import time

import center as m
import project_ops as ops
import relocate
from project_ops import check


def assess(db, key, deep=False):
    with m.connect(db) as c:
        card = m.project(c, key)
        busy = relocate._busy(c, key)
        grant = c.execute("SELECT * FROM grants3 WHERE project=? AND invalid=0", (key,)).fetchone()
        active = bool(grant and grant["root"] == card["root"] and grant["until_ts"] > time.time())
        files = m.many(c, "SELECT path,original,current FROM files3 WHERE gid=? ORDER BY path",
                       grant["gid"]) if active else []
    alerts, facts, hashes = [], [], {}
    refs = card["refs"].splitlines()
    paths = [f["path"] for f in files]
    if busy:
        alerts.append("项目有任务在途，请完成后再更新项目卡。")
    if not active:
        alerts.append("当前可以交接任务。需要操作工程时，请在项目权限中选择目录、文件和执行端。")
    else:
        changed = sum(row["current"] != (row["original"] or b"") for row in files)
        facts.append(("授权范围", f"{len(files)} 个文件，工作副本 v{grant['seq']}，{changed} 项待审核。"))
        if deep:
            for item in files:
                path = item["path"]
                _, data = ops.on_disk(Path(grant["root"]), path, item["original"] is None)
                check(data == item["original"], "文件与基线不同，请先进行版本对比。")
                hashes[path] = ops.sha(data or b"")
            facts.append(("核验依据", "\n".join(f"{name}   {digest[:12]}" for name,digest in hashes.items())))
        facts.append(("授权文件", "\n".join(paths)))
    if refs:
        facts.append(("项目卡入口", "\n".join(refs)))
    # Never expose new paths or script output through a shared card.
    proposed = []
    for ref in refs:
        target = "docs/" + ref
        if "/" not in ref and ref not in paths and target in paths:
            proposed.append(target)
            alerts.append("授权列表中找到新入口，请核对 " + target)
        else:
            proposed.append(ref)
    args = dict(project=key, title=card["title"], brief=card["brief"],
                refs="\n".join(proposed) or "-", rev=card["rev"])
    return dict(card=card, title=card["title"], line=f"项目卡 v{card['rev']}  ·  {key}",
                level="已核对基线" if hashes else "已授权" if active else "仅共享项目卡",
                facts=facts, alerts=alerts, deep=bool(files), evidence=hashes,
                basis=(grant["gid"], grant["seq"], paths) if active else None,
                args=args, changed=not busy and refs != proposed)


def confirm(db, prev):
    obj = assess(db, prev["card"]["project"])
    check(obj["changed"] and obj["args"] == prev["args"] and obj["basis"] == prev["basis"],
          "授权或项目卡已变化，请刷新。")
    m.validate("project_save", obj["args"])
    with m.connect(db, True) as c:
        check(not relocate._busy(c, obj["card"]["project"]), relocate.BUSY)
        g, _ = ops.get(m, c, obj["card"]["project"], "user")
        check((g["gid"], g["seq"]) == obj["basis"][:2], "授权已变化")
        return m.apply(c, "user", "project_save", obj["args"])
