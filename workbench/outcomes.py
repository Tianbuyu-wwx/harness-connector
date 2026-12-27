# SPDX-License-Identifier: MIT
"""User acceptance is local and never counts as verification."""
import journal
import review

DEFAULT="返回具体结果、核验依据和未验证项。"
CHECK="报告退出码、耗时和命令输出。"


def eligible(c,t,s):
    return bool(t["state"]=="done" and t["sender"]=="user" and t["criteria"]==DEFAULT
                and (t["request_id"] or "").startswith("quick-")
                and s["reviewer"]=="user" and s["policy"]=="required" and not s["work"]
                and not (s["gid"] or s["publication"] or s["obsolete"] or s["resolved"])
                and s["verdict"] in ("pending","adopted") and not c.execute(
                "SELECT 1 FROM deliveries d JOIN jobs3 j USING(n) WHERE d.id=?",(t["id"],)).fetchone())


def record(m,path,key,version,rev,n,undo=False):
    """Called only from the desktop. Bind the click to the visible delivery."""
    with m.connect(path,True) as c:
        t=m.task(c,key)
        s=review.scope(c,key)
        p=m.project(c,t["project"])
        m.good(version==t["version"] and s["latest"]==n and not p["archived"] and
               t["context_rev"]==rev==p["rev"] and eligible(c,t,s) and
               (s["verdict"]=="adopted")==undo,"任务或依据已改变，请刷新后重新核对")
        verdict,decision,note=("pending","unadopt","已撤销采纳") if undo else (
                                "adopted","adopt","用户收下结果，未独立核验")
        stamp=m.now()
        req="desktop-"+decision+"-"+key+"-"+str(version)
        c.execute("INSERT INTO reviews VALUES(?,?,?,?,?,?,?,?)",
                  (n,"user",decision,note,"",stamp,req,review.digest([req,rev,n])))
        c.execute("UPDATE scope SET verdict=? WHERE id=?",(verdict,key))
        c.execute("UPDATE tasks SET version=version+1,updated=? WHERE id=?",(stamp,key))
        m.log(c,dict(m.task(c,key),note=note),"user",decision,"")
        review.rank(c,key)


def facts(criteria,receipt,stale):
    """Only exact, machine-readable conditions can receive automatic evidence."""
    run=receipt.get("run") or {}
    proof=receipt.get("proof") or {}
    index={}
    if not stale and type(run.get("exit")) is int:
        status="退出码 "+str(run["exit"])
        if run["exit"]==0:index.update({"退出码为 0":status,"命令成功":status})
        if type(run.get("seconds")) in (int,float):
            index[CHECK]=status+" · "+str(run["seconds"])+" 秒 · 输出见本轮原文"
        if proof.get("passed") and type(proof.get("count")) is int:
            index["测试通过"]=status+" · "+proof["reason"]+" · "+str(proof["count"])+" 项"
    return [index.get(line,"") for line in journal.lines(criteria)]
