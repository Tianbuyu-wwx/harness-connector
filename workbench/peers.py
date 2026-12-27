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
    if len(names) > 2 or len(set(names)) != len(names) or any(
        not re.fullmatch("[a-z][a-z0-9_-]{0,13}", n) or n in (*BUILTINS, "user", "me", "all")
        for n in names
    ):
        raise ValueError("Invalid peers.txt. Use up to two different short mailbox names.")
    return (*BUILTINS, *names)


ENDS = mailboxes()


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
        raise ValueError("外部 MCP 客户端使用 manual 接手，不能自动启动自定义命令。")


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
