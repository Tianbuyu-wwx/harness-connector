# SPDX-License-Identifier: MIT
"""Resolve a reference supplied by the current conversation. Never record chat text."""
import peers
import review
import journal


def install(m):
    m.TOOLS["task_context"] = m.spec(
        "原聊天查进度、接手、取结果或预览手动交接。优先传本轮对话已有 id 或自己派单的 request_id，否则给 project 和可选 search。"
        "有候选时请用户选择，不能猜最近一条。传 to 只预览，必须核对用户授权再调用 task_update。",
        dict(id=m.ID, request_id=m.string(100), project=m.KEY, search=m.string(140),
             to=m.choice(m.ENDS), next_step=m.string(1200)))


def resolve(m,c,actor,a):
    import dispatch
    m.good(any(a.get(k) for k in ("id","request_id","project")), "请指定当前任务或项目")
    m.good("next_step" not in a or "to" in a,"请指定接手端")
    where=["p.archived=0"]
    values=[]
    for k in ("id","request_id","project"):
        if k in a:
            if k=="request_id":
                where.append("(t.request_id=? OR t.id IN (SELECT id FROM reused_requests WHERE sender=? AND request=?))")
                values.extend((a[k],actor,a[k]))
            else:
                where.append("t."+k+"=?")
                values.append(a[k])
    if "request_id" in a:
        where.append("t.sender=?")
        values.append(actor)
    if "search" in a:
        where.append("instr(lower(t.title),lower(?))>0")
        values.append(a["search"])
    if actor!="user":
        where.append("""(t.sender=? OR t.owner=? OR s.reviewer=? OR EXISTS
                    (SELECT 1 FROM deliveries d WHERE d.id=t.id AND d.owner=?))""")
        values.extend([actor]*4)
    rows=m.many(c,"""SELECT t.id,t.title,t.project,t.state,t.owner FROM tasks t
                JOIN projects p USING(project) LEFT JOIN scope s ON s.id=t.id WHERE """
                +" AND ".join(where)+" ORDER BY t.updated DESC,t.rowid DESC LIMIT 11",*values)
    if len(rows)!=1:
        return dict(matched=False, choices=rows[:10],more=len(rows)>10,
                    hint="请按标题选择或缩小范围" if rows else "没有关联任务，请核对编号与项目")
    key=rows[0]["id"]
    detail=dispatch.call_locked(m,c,actor,"task_get",dict(id=key))
    t=detail["task"]
    d=detail.get("delivery") or {}
    common=dict(id=key,version=t["version"],rev=detail["project"]["rev"])
    out=dict(matched=True,client=actor,**common,project=t["project"],title=t["title"],
             state=t["state"],owner=t["owner"],progress=t["pct"],next_step=t["next_step"],
             round=d.get("n"),review_state=detail.get("review_state"),label=detail.get("label"),
             context_changed=detail["context_changed"],next_action=detail.get("next_action"))
    if t["state"]=="done":
        out.update(result=d.get("result") or t["note"],evidence=t["evidence"],
                   verification=detail.get("verification_state"))
    if d.get("status") in ("running","waiting"):
        out["wait"]=dict(id=key,seconds=20)
        out["next_action"]="调用 task_wait 查询原编号，勿另行派发"
    if t["owner"]==actor and t["state"] in ("queued","handoff") and d.get("mode")=="manual":
        out["next_action"]="先用 task_get 核对权限和要求，确认后按原编号接单"
        out["accept"]=dict(**common,action="accept",note="已接手")
    if a.get("to"):
        m.good(peers.available(a["to"],peers.registry(c)) and a["to"]!=t["owner"],"请选择其他可用端")
        if t["state"]=="done":
            fields=return_scope(m,c,t,actor,a["to"],a.get("next_step","请核对上轮结果并补充依据"))
            sign=review.digest([actor,fields,common,d["n"]])
            out.update(receiver=fields,revise=dict(**common,to=a["to"],decision="return",round=d["n"],
                       note=fields["next_step"],preview=sign,request_id="relay-"+sign),
                       next_action="核对可见内容，确认后将 revise 原样提交到 task_review，原编号手动补充。")
            return out
        m.good(actor=="user" or t["state"] not in ("queued","handoff"),"请先接手，再转交")
        m.good(d.get("mode")=="manual" and d.get("status")=="manual","仅限等待或进行中的手动任务")
        m.good(not detail["context_changed"] and not detail.get("obsolete"),"原要求有变化，请重新核对")
        args=dict(**common,to=a["to"],mode="manual",note="沿用原任务，按已记录的进度继续",
                  next_step=a.get("next_step") or t["next_step"] or "核对原任务后继续")
        m.validate("task_handoff_preview",args)
        preview=review.preview(m,c,actor,args)
        m.good(preview["valid_goal"],"目标已暂停或变化")
        out.update(receiver=preview["receiver"],transfer=dict(**args,action="transfer",preview=preview["preview"]),
                   next_action="核对接收端与共享范围，确认后用 task_update 提交 transfer 中的参数。未附旧材料。")
    return out

def return_scope(m,c,t,actor,to,note):
    s=review.scope(c,t["id"])
    p=m.project(c,t["project"])
    m.good(t["state"]=="done" and s["verdict"]=="pending" and t["owner"]!=to and
           (actor=="user" or (actor==s["reviewer"] and actor!=t["owner"])),"仅限本机或指定审核者转交待审结果")
    m.good(not s["publication"] and not s["obsolete"] and not s["gid"] and t["context_rev"]==p["rev"]
           and not journal.expired(c,s["latest"]) and not c.execute(
               "SELECT 1 FROM jobs3 JOIN deliveries USING(n) WHERE deliveries.id=?",(t["id"],)).fetchone(),
           "涉及目标、项目操作或原依据已变化，请逐项核对")
    return dict(to=to,title=t["title"],goal=t["goal"],requirements=t["criteria"],project_brief=p["brief"],
                refs=p["refs"],next_step=note,note=t["note"],evidence=t["evidence"],materials="")
