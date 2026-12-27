# SPDX-License-Identifier: MIT
"""A persisted checklist over existing deliveries. No implicit execution rights."""
import json
import uuid
import center as m
import peers
import dispatch
import review
import journal

# Each dependency points to an earlier step. Gates always require the desktop user.
TEMPLATES = {
    "资料核对": [("收集第一批资料",[], "manual"), ("收集第二批资料",[], "manual"),
                ("合并去重",[0,1],"manual"), ("独立核对",[2],"independent"),
                ("需要补充说明时整理差异",[3],"optional"), ("交付报告",[4],"manual")],
    "工程修改": [("修改授权副本",[],"edit"),("执行已批准的测试",[0],"run"),
               ("审核证据与差异",[1],"gate"), ("确认实际写回",[2],"publish")]
}


def create(c, project, template):
    rev = m.project(c, project)["rev"]
    key = uuid.uuid4().hex
    c.execute("""CREATE TABLE IF NOT EXISTS flows(id TEXT PRIMARY KEY, project TEXT, rev INTEGER,
                 title TEXT, paused INTEGER, stamp TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS steps(flow TEXT, num INTEGER, title TEXT, deps TEXT, kind TEXT,
                 task TEXT, state TEXT, result TEXT, history TEXT, PRIMARY KEY(flow,num))""")
    c.execute("INSERT INTO flows VALUES(?,?,?,?,0,?)",(key,project,rev,template,m.now()))
    for i,(title,deps,kind) in enumerate(TEMPLATES[template]):
        c.execute("INSERT INTO steps VALUES(?,?,?,?,?,'','ready','','[]')",(key,i,title,m.pack(deps),kind))
    return key


def items(c, project):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='flows'").fetchone():
        return []
    return m.many(c,"SELECT * FROM flows WHERE project=? ORDER BY rowid DESC",project)


def inputs(c,rows,r):
    return [[x["task"],m.task(c,x["task"])["version"],review.scope(c,x["task"])["latest"]]
            for x in rows[:r["num"]] if r["deps"] and x["task"] and x["status"]=="通过"]


def inspect(c,key):
    flow = m.one(c,"SELECT * FROM flows WHERE id=?",key)
    rows = m.many(c,"SELECT * FROM steps WHERE flow=? ORDER BY num",key)
    stale = m.project(c,flow["project"])["rev"] != flow["rev"]
    for r in rows:
        r["deps"] = json.loads(r["deps"])
        r["history"] = json.loads(r["history"])
        state = r["state"]
        if stale:
            state = "项目版本变化"
        elif any(rows[i]["status"] not in ("通过","跳过") for i in r["deps"]):
            state = "等待前置步骤"
        elif r["task"]:
            t = m.task(c,r["task"])
            sc = review.scope(c,r["task"])
            if t["state"]=="cancelled":
                state = "已取消"
            elif not sc or sc["obsolete"] or journal.expired(c,sc["latest"]):
                state = "需要复核"
            elif r["kind"]=="independent" and t["owner"]==m.task(c,rows[2]["task"])["owner"]:
                state = "需要独立复核"
            elif r["history"] and r["history"][-1].get("inputs",[]) != inputs(c,rows,r):
                state = "前序回执已变化"
            elif t["state"]=="done" and sc["verdict"]=="approved":
                state = "通过"
                r["receipt"] = sc["latest"]
            elif t["state"]=="done":
                state = "待验收"
            elif t["state"]=="blocked":
                state = "受阻，核对原任务"
            else:
                state = "执行中"
        elif state=="ready":
            state = "可开始"
        if r["kind"]=="publish" and state=="通过":
            if review.scope(c,rows[0]["task"])["publication"]!="published":
                state = "需核对写回"
        r["status"] = state
    return flow,rows


def act(c,key,num,action,value=""):
    flow, rows = inspect(c,key)
    if action=="pause":
        c.execute("UPDATE flows SET paused=1-paused WHERE id=?",(key,))
        return
    m.good(not flow["paused"],"请先恢复流程")
    m.good(0<=num<len(rows),"选择步骤")
    r = rows[num]
    kind = r["kind"]
    history = r["history"]
    task, state, note = r["task"],r["state"],""
    if action=="retry":
        m.good(r["status"]=="已取消" and len(history)<3,"仅已确认取消的步骤可重新安排，最多两次")
        task = ""
    else:
        m.good(r["status"]=="可开始","请查看原回执、输入版本和前置步骤")
        if action=="skip":
            m.good(kind=="optional" and value.strip(),"仅可跳过条件步骤，请给出判断依据")
            state, note = "跳过",value
        elif kind in ("gate","publish"):
            m.good(action=="confirm" and value.strip(),"需要本人填写核对意见")
            if kind=="publish":
                m.good(review.scope(c,rows[0]["task"])["publication"]=="published",
                       "请先在项目工作台单独核对并确认写回。中断时请先恢复。")
            state, note = "通过",value
        else:
            m.good(sum(x["status"]=="执行中" for x in rows)<2,"同时最多安排两步")
            if kind in ("edit","run"):
                m.good(action=="link","请用原有工程流程明确授权并执行，再关联编号")
                t = m.task(c,value)
                m.good(t["project"]==flow["project"] and t["context_rev"]==flow["rev"],"任务项目或版本不匹配")
                job = m.one(c,"SELECT * FROM jobs3 WHERE n=?",dispatch.last(c,value)["n"])
                m.good(json.loads(job["spec"])["job"] in (kind,"edit_run"),"任务类型不匹配")
                if kind=="run":
                    old = m.one(c,"SELECT * FROM jobs3 WHERE n=?",rows[0]["receipt"])
                    m.good(old["gid"]==job["gid"] and job["seq"]>=old["seq"],"授权或副本版本不一致")
                task = value
            else:
                m.good(action=="start" and value in m.ENDS,"请选择手动执行端")
                peers.check_active(c,"user",{"to":value})
                if kind=="independent":
                    m.good(m.task(c,rows[2]["task"])["owner"]!=value,"独立核对需另选执行端")
                deps = [x["task"] for x in rows[:num] if r["deps"] and x["task"] and x["status"]=="通过"]
                data = dict(project=flow["project"],rev=flow["rev"],to=value,title=r["title"],
                    goal=r["title"]+"。先核对已选前序任务编号与版本。",criteria="提交可复核结果及依据",
                    mode="manual",request_id=f"flow-{key}-{num}-{len(history)}")
                if deps:
                    data["materials"]="前序任务 "+" ".join(deps)
                m.validate("task_create",data)
                task=dispatch.call_locked(m,c,"user","task_create",data)["task"]["id"]
            history.append(dict(task=task,rev=flow["rev"],round=dispatch.last(c,task)["n"],
                                inputs=inputs(c, rows, r), budget="manual" if kind not in ("edit","run") else "original",
                                mode=dispatch.last(c,task)["mode"],stamp=m.now()))
    c.execute("UPDATE steps SET task=?,state=?,result=?,history=? WHERE flow=? AND num=?",
              (task,state,note,m.pack(history),key,num))
    return task
