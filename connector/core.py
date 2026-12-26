"""SQLite-backed serial queue. Return and review are separate transitions."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import tempfile
from threading import Thread
import time

from . import agents, runners, VERSION, MODEL
from .shared import AGENTS, KINDS, HOME, HIDDEN, clean, digest, encode, python, require, Stop

SCHEMA = """
CREATE TABLE IF NOT EXISTS task(
 id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, signature TEXT NOT NULL,
 kind TEXT NOT NULL, title TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL,
 input TEXT NOT NULL, binding TEXT, meter TEXT, receipt TEXT, note TEXT, stop INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS event(
 n INTEGER PRIMARY KEY, id TEXT NOT NULL REFERENCES task(id), stamp REAL, stage TEXT, message TEXT);
CREATE INDEX IF NOT EXISTS timeline ON event(id,n);
CREATE INDEX IF NOT EXISTS queue ON task(state,created);
CREATE INDEX IF NOT EXISTS recent ON task(created DESC);
CREATE TABLE IF NOT EXISTS lease(single INTEGER PRIMARY KEY, key TEXT, beat REAL);
INSERT OR IGNORE INTO lease VALUES(1,'',0);
CREATE TABLE IF NOT EXISTS preference(key TEXT PRIMARY KEY, value TEXT NOT NULL);
PRAGMA user_version=1;
"""


class Center:
    def __init__(self, root=HOME, spawn=True):
        self.root = Path(root)
        self.spawn = spawn
        self.root.mkdir(exist_ok=True, parents=True)
        self.db = self.root / "queue.sqlite3"
        with self.connect() as c:
            ver = c.execute("PRAGMA user_version").fetchone()[0]
            require(ver in (0, 1), "数据库来自较新版本")
            if not ver or not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='preference'").fetchone():
                c.commit()
                c.execute("PRAGMA journal_mode=WAL")
                c.executescript(SCHEMA)

    @contextmanager
    def connect(self, write=False):
        c = sqlite3.connect(self.db, timeout=8, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    @staticmethod
    def event(c, ident, state, msg):
        c.execute("INSERT INTO event(id,stamp,stage,message) VALUES(?,?,?,?)",
                  (ident, time.time(), state, msg))
        c.execute("UPDATE task SET state=? WHERE id=?", (state, ident))

    @staticmethod
    def row(c, ident):
        row = c.execute("SELECT * FROM task WHERE id=?", (ident,)).fetchone()
        require(row is not None, "找不到任务")
        return row

    @staticmethod
    def mode(c):
        row = c.execute("SELECT value FROM preference WHERE key='endpoint'").fetchone()
        return row[0] if row else "auto"

    @classmethod
    def require_enabled(cls, c, end):
        require(cls.mode(c) in ("auto", end), "执行端未启用，请由 Codex 接回或在本机调整接单设置")

    def select_endpoint(self, mode):
        require(mode in ("hermes", "dsh", "auto", "local"), "请选择 hermes、dsh、auto 或 local")
        with self.connect(True) as c:
            if self.mode(c) != mode:
                busy = c.execute("""SELECT 1 FROM task WHERE kind IN ('research','code')
                                    AND state IN ('queued','running') LIMIT 1""").fetchone()
                require(not busy, "模型任务尚未结束，完成或取消后再切换")
                c.execute("INSERT OR REPLACE INTO preference VALUES('endpoint',?)", (mode,))
        return {"endpoint": mode}

    def status(self, meter=None, limit=30, before=None):
        require(type(limit) is int and 1 <= limit <= 50, "页长须在 1 至 50")
        require(not meter or meter in AGENTS.values(), "未知执行端")
        require(before is None or type(before) is int, "分页游标无效")
        with self.connect() as c:
            rows = c.execute("""SELECT rowid AS cursor,id,title,kind,state,created,
                (SELECT message FROM event e WHERE e.id=task.id ORDER BY n DESC LIMIT 1) AS stage
                FROM task WHERE rowid<? ORDER BY rowid DESC LIMIT ?""",
                (before if before is not None else 2**63-1, limit))
            tasks = [dict(r) for r in rows]
            older = bool(tasks and c.execute("SELECT 1 FROM task WHERE rowid<? LIMIT 1",
                                             (tasks[-1]["cursor"],)).fetchone())
            live = c.execute("SELECT beat FROM lease").fetchone()[0] > time.time() - 90
            mode = self.mode(c)
            if meter:
                self.require_enabled(c, meter)
        available = agents.available(mode)
        result = {"version": VERSION, "model": MODEL, "installed": available, "endpoint": mode,
                  "routes": {kind: end for kind, end in AGENTS.items() if available[end]},
                  "worker": live, "tasks": tasks, "has_older": older, "actions": runners.approved_actions()}
        if meter:
            require(available[meter], "未发现接单端，请先核对安装")
            result["quota"] = agents.quota.check(meter)
        return result

    def get(self, id):
        with self.connect() as c:
            t = self.row(c, id)
            data = {k: t[k] for k in ("id", "kind", "title", "state", "created", "note")}
            data["owner"] = AGENTS.get(t["kind"], "local")
            data["reviewer"] = "codex"
            for k in ("meter", "receipt"):
                data[k] = json.loads(t[k]) if t[k] else None
            data["events"] = [dict(e) for e in c.execute(
                "SELECT n,stamp,stage,message FROM event WHERE id=? ORDER BY n", (id,))]
        return data

    def dispatch(self, request_id, kind, title, material="", recipe=""):
        require(isinstance(request_id, str) and re.fullmatch(r"[A-Za-z0-9._-]{4,96}", request_id), "请求编号不合法")
        require(kind in KINDS, "不支持的任务")
        title = clean(title, 240)
        payload = {"title": title, "kind": kind}
        binding = None
        if kind in AGENTS:
            require(not recipe, "模型不直接操作运行配方")
            payload["material"] = clean(material, 12000) if material else ""
        else:
            require(not material, "本机任务不接收额外材料")
            if kind != "demo":
                payload["recipe"] = recipe
        signature = digest(encode(payload).encode())
        with self.connect() as c:
            prior = c.execute("SELECT id,signature FROM task WHERE request_id=?", (request_id,)).fetchone()
        if prior:
            require(prior["signature"] == signature, "请求编号已被其他任务使用")
            self.wake()
            return self.get(prior["id"])
        meter = None
        if kind in AGENTS:
            with self.connect() as c:
                self.require_enabled(c, AGENTS[kind])
            meter = agents.preflight(AGENTS[kind])
        elif kind != "demo":
            spec, binding = runners.approval(recipe, kind)
            if kind == "watch":
                payload["watch_id"] = digest(encode([spec["pid"], spec["birth"]]).encode())
        ident = "HC-" + secrets.token_hex(6)
        with self.connect(True) as c:
            if kind in AGENTS:
                self.require_enabled(c, AGENTS[kind])
            if kind == "watch":
                existing = c.execute("""SELECT id FROM task WHERE kind='watch' AND state IN ('queued','running')
                    AND request_id<>? AND json_extract(input, '$.watch_id')=? LIMIT 1""",
                                     (request_id, payload["watch_id"])).fetchone()
                require(not existing, "已有任务正在监测同一进程，请接续现有记录")
            if binding:
                busy = c.execute("""SELECT id FROM task WHERE binding=? AND request_id<>?
                                    AND state IN ('queued','running') LIMIT 1""", (binding, request_id)).fetchone()
                require(not busy, "同一配方已经在途，请先查看现有任务")
            c.execute("""INSERT OR IGNORE INTO task(id,request_id,signature,kind,title,state,created,input,binding,meter)
                        VALUES(?,?,?,?,?,'queued',?,?,?,?)""",
                      (ident, request_id, signature, kind, title, time.time(), encode(payload), binding,
                       encode(meter) if meter else None))
            actual = c.execute("SELECT id,signature FROM task WHERE request_id=?", (request_id,)).fetchone()
            require(actual and actual["signature"] == signature, "请求编号冲突")
            if ident == actual["id"]:
                self.event(c, ident, "queued", "已排队 · " + AGENTS.get(kind, "本机"))
        self.wake()
        return self.get(actual["id"])

    def cancel(self, id):
        with self.connect(True) as c:
            t = self.row(c, id)
            require(t["state"] in ("queued", "running"), "当前任务无需取消")
            c.execute("UPDATE task SET stop=1,input='{}' WHERE id=?", (id,))
            if t["state"] == "queued":
                self.event(c, id, "cancelled", "已取消，未开始")
            else:
                self.event(c, id, "running", "已请求取消，等待本地执行器确认")
        return self.get(id)

    def review(self, id, decision, note):
        require(decision in ("approve", "return"), "请选择通过或退回")
        note = clean(note, 1200)
        with self.connect(True) as c:
            t = self.row(c, id)
            require(t["state"] == "returned", "只有已返回的结果可以总审")
            c.execute("UPDATE task SET note=? WHERE id=?", (note, id))
            self.event(c, id, "approved" if decision == "approve" else "rejected",
                       "Codex 总审通过" if decision == "approve" else "Codex 已退回，未自动重跑")
        return self.get(id)

    def wait(self, id, seconds=20, emit=None):
        require(type(seconds) is int and 0 <= seconds <= 55, "等待时间超出范围")
        self.wake()
        deadline = time.monotonic() + seconds
        reconnect = time.monotonic() + 8
        n = 0
        while True:
            t = self.get(id)
            if t["state"] == "queued" and time.monotonic() >= reconnect:
                self.wake()
                reconnect = time.monotonic() + 8
            last = t["events"][-1]
            if emit and last["n"] != n:
                n = last["n"]
                emit(n, last["message"])
            if t["state"] not in ("queued", "running") or time.monotonic() >= deadline:
                return t
            time.sleep(min(1.5, max(0, deadline - time.monotonic())))

    def wake(self):
        if not self.spawn:
            return
        with self.connect() as c:
            if not c.execute("SELECT 1 FROM task WHERE state IN ('queued','running') LIMIT 1").fetchone():
                return
            if c.execute("SELECT beat FROM lease").fetchone()[0] > time.time() - 90:
                return
        flags = HIDDEN | (subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
        proc = subprocess.Popen(python("_worker"), cwd=self.root, creationflags=flags,
                                env={**os.environ, "HC_HOME": str(self.root)}, close_fds=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Reap the child in a long-lived server, without tying its lifetime to a short CLI call.
        Thread(target=proc.wait, daemon=True).start()

    def worker(self):
        key = secrets.token_hex(12)
        with self.connect(True) as c:
            if c.execute("SELECT beat FROM lease").fetchone()[0] > time.time() - 90:
                return
            c.execute("UPDATE lease SET key=?,beat=?", (key, time.time()))
            for row in c.execute("SELECT id FROM task WHERE state='running'").fetchall():
                self.event(c, row[0], "blocked", "上次执行中断，状态和用量待核对，未重跑")
                c.execute("UPDATE task SET input='{}' WHERE id=?", (row[0],))
        try:
            # Waiting on an existing process must not occupy the one paid/compute lane.
            # Each live watch holds exactly one wait handle. Idle threads exit with the worker.
            with ThreadPoolExecutor(max_workers=5) as pool:
                pending = {}
                while True:
                    for future in list(pending):
                        if future.done():
                            pending.pop(future)
                            future.result()
                    watches = sum(pending.values())
                    lane_free = len(pending) == watches
                    with self.connect(True) as c:
                        if c.execute("SELECT key FROM lease").fetchone()[0] != key:
                            return
                        t = c.execute("""SELECT * FROM task WHERE state='queued'
                            AND ((kind='watch' AND ?) OR (kind!='watch' AND ?))
                            ORDER BY rowid LIMIT 1""", (watches < 4, lane_free)).fetchone()
                        if not t and not pending:
                            c.execute("UPDATE lease SET key='',beat=0")
                            return
                        if t:
                            self.event(c, t["id"], "running", "已接单")
                    if t:
                        pending[pool.submit(self.execute, t, key)] = t["kind"] == "watch"
                    elif pending:
                        wait(pending, timeout=2.0, return_when=FIRST_COMPLETED)
        finally:
            with self.connect(True) as c:
                c.execute("UPDATE lease SET key='',beat=0 WHERE key=?", (key,))

    def execute(self, t, key):
        ident = t["id"]
        last = [0.0]

        def check():
            stamp = time.time()
            beat = stamp - last[0] >= 10
            with self.connect(beat) as c:
                require(c.execute("SELECT key FROM lease").fetchone()[0] == key, "工作进程已变化")
                require(not self.row(c, ident)["stop"], "请求取消")
                if beat:
                    c.execute("UPDATE lease SET beat=?", (stamp,))
                    last[0] = stamp

        def progress(msg):
            check()
            with self.connect(True) as c:
                self.event(c, ident, "running", msg)

        kind = t["kind"]
        receipt = None
        try:
            check()
            data = json.loads(t["input"])
            if kind in AGENTS:
                end = AGENTS[kind]
                with self.connect() as c:
                    self.require_enabled(c, end)
                progress("复核接单端额度")
                meter = agents.preflight(end)
                with self.connect(True) as c:
                    c.execute("UPDATE task SET meter=? WHERE id=?", (encode(meter), ident))
                with tempfile.TemporaryDirectory(dir=self.root) as wd:
                    def run(cmd, prompt):
                        check()
                        return runners.run_child(cmd, prompt, wd, check, 300, agent=True)
                    receipt = agents.invoke(end, t["title"], data["material"], progress, run)
            elif kind == "demo":
                progress("核对本机示例")
                receipt = {"executor": "local_demo", "answer": "示例完成 · 2 + 3 = 5",
                           "evidence": {"sum": sum([2, 3])}, "model_requested": None}
            else:
                spec, binding = runners.approval(data["recipe"], kind)
                require(binding == t["binding"], "配方已变化，请重新核对")
                receipt = runners.execute(spec, progress, check)
            state, msg = ("blocked", "存在失败或缺项，请核对回执") if receipt.get("blocked") else (
                "returned", "结果已返回，等待 Codex 总审")
        except Stop as error:
            state, msg = "blocked", str(error)
        except Exception as error:
            state, msg = "blocked", "执行中断 · " + type(error).__name__ + "，未自动重跑"
        with self.connect(True) as c:
            if c.execute("SELECT key FROM lease").fetchone()[0] != key:
                return
            if self.row(c, ident)["stop"]:
                state, msg = "cancelled", "本地处理已取消，外部作业与已产生的用量请另核对"
            c.execute("UPDATE task SET input='{}',receipt=? WHERE id=?",
                      (encode(receipt) if receipt else None, ident))
            self.event(c, ident, state, msg)
