"""One local trust domain. Client identities are selected at process startup."""
from importlib.util import find_spec
import os
from pathlib import Path
import re
import shutil
import sys

from connector import agents
from connector.shared import HOME, Stop

BUILTINS = ("codex", "hermes", "dsh")


def mailboxes():
    file = HOME / "workbench" / "peers.txt"
    if not file.is_file():
        return BUILTINS
    names = [line.strip() for line in file.read_text("utf-8-sig").splitlines() if line.strip()]
    if len(set(names)) != len(names) or any(
        not re.fullmatch("[a-z][a-z0-9_-]{0,13}", n) or n in (*BUILTINS, "user", "me", "all")
        for n in names
    ):
        raise ValueError("Invalid peers.txt. Use different short mailbox names.")
    return (*BUILTINS, *names)


def identity(key):
    if not re.fullmatch("[a-z][a-z0-9_-]{0,13}", key) or key in ("user", "me", "all"):
        raise ValueError("身份应以小写字母开头，限 14 个小写字母、数字、横线或下划线")
    return key


def registry(c):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='clients'").fetchone():
        return {}
    return {r[0]: dict(label=r[1], state=r[2], kind=r[3], profile=r[4], program=r[5])
            for r in c.execute("SELECT id,label,state,kind,profile,program FROM clients ORDER BY rowid")}


def current():
    import sqlite3
    from contextlib import closing
    path = HOME / "workbench/center.sqlite3"
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as c:
        return registry(c)


def register(c, key, label, state="active", kind="manual", profile="", program=""):
    identity(key)
    if state not in ("active", "disabled", "removed") or kind not in ("manual", "opencode"):
        raise ValueError("类型或状态无效")
    if not label.strip() or len(label) > 28 or not label.isprintable():
        raise ValueError("请输入 1–28 字的名称")
    old = registry(c)
    labels = {"codex":"Codex", "hermes":"Hermes", "dsh":"DSH", "user":"我"}
    labels.update({k:k for k in mailboxes() if k not in labels})
    labels.update({k:v["label"] for k,v in old.items()})
    if any(k != key and title.casefold() == label.strip().casefold() for k,title in labels.items()):
        raise ValueError("显示名称与其他身份重复，请换一个名称")
    if (key in BUILTINS and kind != "manual") or (key in old and old[key]["kind"] != kind):
        raise ValueError("已有身份的客户端类型不能修改")
    if state != "active" and c.execute("""SELECT 1 FROM tasks WHERE (owner=? OR sender=?)
        AND state NOT IN ('done','cancelled') LIMIT 1""", (key, key)).fetchone():
        raise ValueError("仍有在途任务，请先转交或结项")
    c.execute("""CREATE TABLE IF NOT EXISTS clients(id TEXT PRIMARY KEY,label TEXT,state TEXT,
                kind TEXT,profile TEXT,program TEXT)""")
    if state != "active" and c.execute("SELECT 1 FROM sqlite_master WHERE name='profiles'").fetchone():
        c.execute("UPDATE profiles SET enabled=0 WHERE peer=?", (key,))
    c.execute("INSERT OR REPLACE INTO clients VALUES(?,?,?,?,?,?)",
              (key, label.strip(), state, kind, profile, program))


def available(key, rows):
    return rows.get(key, {}).get("state", "active") == "active"


def check_active(c, actor, a):
    rows = registry(c)
    for key in (actor, a.get("to"), a.get("reviewer")):
        if key and not available(key, rows):
            raise ValueError("该端已停用，请在连接管理中重新启用或手动改派")


CLIENTS = current()
ENDS = tuple(dict.fromkeys((*mailboxes(), *CLIENTS)))


def console():
    p = Path(sys.executable)
    return p.with_name("python.exe") if p.name.lower() == "pythonw.exe" else p


def worker_available(engineering=False):
    if os.name != "nt":
        raise ValueError("自动执行需要 Windows。请使用 manual 交接。")
    if engineering and find_spec("psutil") is None:
        raise ValueError("工程执行需要本机工作进程依赖。请用 -Worker 安装。")
    if not engineering and find_spec("win32job") is None:
        raise ValueError("自动接单需要本机工作进程依赖。请用 -Worker 安装。")


def preflight(end):
    worker_available()
    from connector.core import Center
    center = Center(spawn=False)
    with center.connect() as db:
        mode = center.mode(db)
    if mode not in ("auto", end):
        raise ValueError("本机自动执行设置未启用该端。仍可手动交接。")
    if end == "codex":
        if not shutil.which("codex.exe"):
            raise ValueError("未找到 Codex CLI，改用手动交接或检查 PATH。")
    elif end in ("hermes", "dsh"):
        try:
            return agents.preflight(end)
        except Stop as exc:
            raise ValueError(str(exc)) from None
    else:
        import executors, center as m
        if end not in ENDS or not m.DB.is_file():
            raise ValueError("请先登记并启用执行器")
        with m.connect() as c:
            executors.check(executors.profile(c, end))


def local_job(spec):
    return spec.get("job") == "run" or "after" in spec or "batch" in spec


def check_delivery(m, path, actor, name, a):
    """Check before taking the write lock. The worker checks again before inference."""
    if name not in ("task_create", "task_retry", "task_update"):
        return
    if name == "task_update" and a["action"] != "transfer":
        return
    if name == "task_create":
        if a.get("mode", "auto" if a.get("job") else "manual") != "auto":
            return
        if a.get("request_id"):
            with m.connect(path) as c:
                if c.execute("SELECT 1 FROM tasks WHERE sender=? AND request_id=?",
                             (actor, a["request_id"])).fetchone():
                    return
        end, spec = a["to"], a
    else:
        import dispatch, json
        with m.connect(path) as c:
            t = m.task(c, a["id"])
            d = dispatch.last(c, t["id"])
            if name == "task_update" and a.get("mode", (d or {}).get("mode", "manual")) != "auto":
                return
            end = a.get("to", t["owner"])
            previous = c.execute("SELECT spec FROM jobs3 WHERE n=?", (d["n"],)).fetchone() if d else None
            spec = json.loads(previous[0]) if previous and not a.get("job") else a
    if spec.get("job"):
        worker_available(True)
    if not local_job(spec):
        preflight(end)
