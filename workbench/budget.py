# SPDX-License-Identifier: MIT
"""Local caps count starts, including uncertain and cancelled work. No currency inference."""
import json
import sqlite3
import peers
import executors

MODEL_STARTS = """ FROM deliveries d JOIN tasks t USING(id) LEFT JOIN jobs3 j USING(n)
    WHERE d.mode='auto' AND date(d.started,'localtime')=date('now','localtime')
    AND (j.n IS NULL OR (json_extract(j.spec,'$.job')!='run'
    AND json_type(j.spec,'$.after') IS NULL AND json_type(j.spec,'$.batch') IS NULL))"""


def set_limit(c, scope, key, ceiling, strict):
    if scope not in ("project","executor") or type(ceiling) != int or not -1 <= ceiling <= 100000:
        raise ValueError("上限无效")
    c.execute("""CREATE TABLE IF NOT EXISTS budgets(scope TEXT, name TEXT, ceiling INTEGER,
                 strict INTEGER, PRIMARY KEY(scope,name))""")
    c.execute("INSERT OR REPLACE INTO budgets VALUES(?,?,?,?)",(scope,key,ceiling,int(strict)))


def meter(c, scope, key):
    col = {"project":"t.project", "executor":"d.owner"}[scope]
    used = c.execute("SELECT count(*)"+MODEL_STARTS+" AND "+col+"=?", (key,)).fetchone()[0]
    config = None
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='budgets'").fetchone():
        config = c.execute("SELECT ceiling,strict FROM budgets WHERE scope=? AND name=?", (scope,key)).fetchone()
    return (used, *(config or (-1,0)))


def check(c, project, end):
    cfg = executors.profile(c, end)
    free = bool(end not in peers.BUILTINS and cfg and cfg["enabled"])
    for scope, key in (("project",project),("executor",end)):
        used, limit, strict = meter(c,scope,key)
        if limit >= 0 and used >= limit:
            raise ValueError("项目或执行器今日次数已达上限，未启动")
        if strict and not free:
            raise ValueError("无法保证零费用，已停止自动执行。请改为手动或核对预算")


def start(c, project, end, n, stamp, local=False):
    # The caller owns BEGIN IMMEDIATE. Checking and marking the delivery are atomic.
    if not c.in_transaction:
        raise ValueError("需要事务")
    if not local:
        check(c, project, end)
    if c.execute("UPDATE deliveries SET status='running',started=? WHERE n=? AND status='waiting' AND owner=? "
                 "AND id IN (SELECT id FROM tasks WHERE project=?)", (stamp,n,end,project)).rowcount != 1:
        raise ValueError("该轮次已启动或失效")


def recommend(m, c, project, kind="text", auto=False, private=False, preferred="", file="", command=""):
    import project_ops
    import dispatch
    rows = peers.registry(c)
    usage = dispatch.status(m,c)
    busy = {k:n for k,n in c.execute("""SELECT owner,count(*) FROM tasks WHERE state NOT IN
                                        ('done','cancelled') GROUP BY owner""")}
    loaded = set()
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='discoveries'").fetchone():
        loaded = {r[0] for r in c.execute("""SELECT peer FROM discoveries WHERE version=?
                    AND datetime(stamp)>=datetime('now','-1 day')""", (m.VERSION,))}
    result, excluded = [], []
    for k in m.ENDS:
        try:
            if not peers.available(k,rows):
                raise ValueError("已停用")
            local = kind=="run"
            cfg = executors.profile(c,k)
            free = local or (auto and cfg and cfg["enabled"] and k not in peers.BUILTINS)
            if private and not free:
                raise ValueError("未限定为本机执行")
            if kind!="text":
                grant,_ = project_ops.get(m,c,project,k,"full" if kind=="edit_run" else kind)
                if not local and k not in peers.BUILTINS:
                    raise ValueError("未开放工程执行器")
                if "run" in kind and command not in json.loads(grant["commands"]):
                    raise ValueError("未批准此命令")
                if not local:
                    item = c.execute("SELECT editable FROM files3 WHERE gid=? AND path=?",(grant["gid"],file)).fetchone()
                    if not item or ("edit" in kind and not item[0]):
                        raise ValueError("文件缺失或权限不足")
            if auto or kind!="text":
                if usage["paused"]:
                    raise ValueError("已暂停接单")
                if not local:
                    if usage["started_today"] >= usage["daily_limit"]:
                        raise ValueError("今日上限")
                    check(c,project,k)
                    if k not in peers.BUILTINS:
                        executors.check(cfg)
            elif k not in loaded:
                raise ValueError("近一天无本版本工具发现记录，可自行选择并确认")
            why = "本机命令" if local else ("已声明免费" if free else
                   ("实际费用未知，派发前另做预检" if auto or kind!="text" else "近期工具发现，当前会话待核对"))
            result.append(((not free,busy.get(k,0),k!=preferred,k),k,why+f" · 未结 {busy.get(k,0)}"))
        except (ValueError,m.Fault) as exc:
            excluded.append(k+" · "+str(exc))
    return [(k,why) for _,k,why in sorted(result)], excluded
