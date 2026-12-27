# SPDX-License-Identifier: MIT
"""Known profile previews. Fetch and verify only the bundled stdio service."""
import hashlib
import json
import os
from pathlib import Path
import stat

import center as m
import connections as api
import peers
import recovery

wc=api.wc


def inspect_profile(name,path,state):
    raw=wc.read(path)
    stamp=hashlib.sha256(raw).hexdigest() if raw is not None else None
    if name=="opencode":
        doc=api.decode(raw.decode("utf-8-sig"))[1] if raw and raw.strip() else {}
        item=api.servers(doc).get(wc.SERVER)
        if item==api.entry("opencode"):
            return "ready",stamp
        if item is not None or (state/"oc-opencode.json").exists():
            return "conflict",stamp
        api.splice(raw or b"","opencode")
    else:
        text=(raw or b"").decode("utf-8-sig")
        entry=wc.entry(name)
        if text.strip():
            doc=wc.parse(name,text)
            if name in ("codex","hermes"):
                if all(doc.get("mcp_servers",{}).get(k)==v for k,v in entry.items()):
                    return "ready",stamp
            elif entry in doc:
                return "ready",stamp
        wc.insert(name,text)
    if path.exists() and not (path.stat().st_mode & stat.S_IWRITE):
        return "locked",stamp
    return "missing",stamp


def scan(home):
    paths=wc.profiles()
    found=wc.detect(paths)
    with m.connect(home/recovery.DATABASES[0]) as c:
        registry=peers.registry(c)
        def last(table):
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                return {}
            return {r[0]:dict(version=r[1],stamp=r[2]) for r in c.execute("SELECT peer,version,stamp FROM "+table)}
        discoveries=last("discoveries")
        replies=last("responses")
    oc=registry.get("opencode",{})
    profile=Path(oc.get("profile") or api.default_profile())
    if oc or profile.is_file() or next(api.candidates(),None):
        paths["opencode"]=profile
        found.add("opencode")
    rows={}
    state=home/"registration"
    for name,path in paths.items():
        key="dsh" if name in ("desktop","acp") else name
        if key not in found and not (state/(name+".json")).is_file():
            continue
        try:
            status,stamp=inspect_profile(name,path,state)
        except Exception:
            status,stamp="conflict",None
        if not peers.available(key,registry):
            status="disabled"
        if name=="opencode":
            if oc and oc["kind"]!="opencode":status="conflict"
            if not oc and status=="ready":status="register"
        rows[name]=dict(name=name,key=key,label=wc.LABELS.get(name,"OpenCode"),path=path,stamp=stamp,
                        state=status,seen=discoveries.get(key),reply=replies.get(key))
    return rows


def apply(home,selection):
    if not selection:return {}
    fresh=scan(home)
    for row in selection:
        new=fresh.get(row["name"])
        if not new or any(new[k]!=row[k] for k in ("path","state","key","stamp")):
            raise ValueError("配置或接入状态已改变，请刷新后重新确认")
        if row["state"] not in ("missing","register","ready"):
            raise ValueError("未修改有冲突、只读或已停用的配置")
    changed=[row for row in selection if row["state"]!="ready"]
    if changed:
        recovery.snapshot(home,{r["name"]:r["path"] for r in changed})
    report={}
    for row in selection:
        key,name,path=row["key"],row["name"],row["path"]
        try:
            state=home/"registration"
            if inspect_profile(name,path,state)[1]!=row["stamp"]:
                raise ValueError("文件已更改")
            if row in changed and key=="opencode":
                with m.connect(home/recovery.DATABASES[0],True) as c:
                    if key not in peers.registry(c):
                        peers.register(c,key,"OpenCode",kind=key,profile=str(path))
                    if row["state"]=="missing":api.change(key,path,state=state)
            elif row in changed:
                wc.configure(name,path,state)
            if inspect_profile(name,path,state)[0]!="ready":
                raise ValueError("配置未匹配")
            report[name]=api.probe(key,home)
        except Exception:
            report[name]="未通过，请核对配置和占用状态。原备份已保留。"
    return report


def explain(row):
    status={"missing":"待接入","ready":"已配置","disabled":"已停用","locked":"文件只读，请检查写入权限",
            "register":"待登记身份","conflict":"存在冲突，已保留原文件"}[row["state"]]
    seen=row["seen"]
    reply=row["reply"]
    if seen:
        status+=" · 发现 v"+seen["version"]+" "+seen["stamp"][:10]
    if reply:
        status+=" · 最近响应 v"+reply["version"]+" "+reply["stamp"][:16].replace("T"," ")+" UTC"
    elif row["state"]=="ready":
        status+=" · 会话待确认"
    if row["state"]=="ready" and any(a and a["version"]!=m.VERSION for a in (seen,reply)):
        status+=" · 请重连或重开 "+row["label"]+" 的旧会话"
    return status
