# SPDX-License-Identifier: MIT
"""Upgrade only the shared store. No implicit downgrade, replay or profile edits."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import time
import uuid

VERSION = 8
EXTRA = """
CREATE TABLE goals(
 gid TEXT PRIMARY KEY, project TEXT REFERENCES projects(project), rev INTEGER, title TEXT,
 criteria TEXT, rules TEXT, state TEXT, updated TEXT, editor TEXT);
CREATE INDEX goal_project ON goals(project, updated);
CREATE TABLE goal_history(gid TEXT,rev INTEGER,snapshot TEXT,PRIMARY KEY(gid,rev));
CREATE TABLE scope(
 id TEXT PRIMARY KEY REFERENCES tasks(id), gid TEXT, revision INTEGER, policy TEXT, reviewer TEXT,
 work TEXT, signature TEXT, verdict TEXT, latest INTEGER, publication TEXT DEFAULT '',
 obsolete TEXT DEFAULT '', resolved TEXT DEFAULT '', priority INTEGER DEFAULT 2);
CREATE TABLE reused_requests(sender TEXT,request TEXT,signature TEXT,id TEXT REFERENCES tasks(id),
 PRIMARY KEY(sender,request));
CREATE TABLE independent_tasks(id TEXT PRIMARY KEY,related TEXT,reason TEXT);
CREATE TABLE desktop_filters(name TEXT PRIMARY KEY,params TEXT);
CREATE TABLE published_tasks(release TEXT,id TEXT, PRIMARY KEY(release,id));
CREATE TABLE listed(id TEXT PRIMARY KEY, owner TEXT, priority INTEGER, stamp TEXT, ord INTEGER);
CREATE INDEX listed_owner ON listed(priority,owner);
CREATE INDEX listed_order ON listed(priority,stamp DESC,ord DESC);
CREATE INDEX scope_goal ON scope(gid,verdict);
CREATE INDEX scope_work ON scope(work) WHERE work!='';
CREATE TABLE rounds(n INTEGER PRIMARY KEY REFERENCES deliveries(n), gid TEXT, revision INTEGER,
 summary TEXT, requirements TEXT, digest TEXT, items TEXT DEFAULT '', source TEXT);
CREATE TABLE reviews(n INTEGER REFERENCES deliveries(n), reviewer TEXT, decision TEXT, note TEXT,
 checks TEXT, stamp TEXT, request TEXT, fingerprint TEXT, PRIMARY KEY(reviewer,request));
CREATE INDEX reviews_round ON reviews(n);
CREATE TABLE notes(k INTEGER PRIMARY KEY, project TEXT REFERENCES projects(project), gid TEXT,
 kind TEXT, body TEXT, source TEXT, status TEXT, replaces INTEGER, editor TEXT, stamp TEXT,
 checked_by TEXT, checked TEXT, revision INTEGER, task TEXT, round_n INTEGER, binding TEXT);
CREATE INDEX notes_project ON notes(project,status,k);
CREATE TABLE references_local(k INTEGER PRIMARY KEY,project TEXT,path TEXT,digest TEXT,checked TEXT,
 status TEXT, UNIQUE(project,path));
CREATE TABLE feed(seq INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT,object TEXT);
CREATE INDEX daily ON deliveries(mode,started);
CREATE INDEX latest_delivery ON deliveries(id,n DESC);
CREATE INDEX task_order ON tasks(updated DESC,id DESC);
CREATE INDEX request_lookup ON tasks(request_id);
CREATE INDEX task_states ON tasks(state,project,owner);
CREATE INDEX action_history ON history3(task);
"""


def configure(c):
    c.execute('PRAGMA trusted_schema=OFF')
    c.execute('PRAGMA foreign_keys=ON')
    # Old writers lack this connection-local collation. The guard is a compatibility
    # fence, not authentication. Every 0.8 writer must go through configure().
    c.create_collation("hc_writer_8", lambda a, b: (a > b) - (a < b))


def version(c):
    return c.execute('PRAGMA user_version').fetchone()[0]


def verify(c):
    if version(c) != VERSION:
        raise ValueError('任务库版本不兼容，请先备份并打开对应版本。')


def backup(path, c, tables):
    if path.resolve()!=path:
        raise ValueError('请先核对任务库路径')
    if 'releases50' in tables and c.execute(
            "SELECT 1 FROM releases50 WHERE state IN ('writing','undoing')").fetchone():
        raise ValueError('请先使用旧版恢复未结束的写回。')
    if c.execute("SELECT 1 FROM deliveries WHERE status='running'").fetchone() or c.execute(
            "SELECT 1 FROM control WHERE beat>?", (time.time()-15,)).fetchone():
        raise ValueError('旧版仍在工作，请结束任务并关闭旧版再升级。')
    folder = path.parent / ('before-08-' + uuid.uuid4().hex)
    folder.mkdir()
    dest = folder / path.name
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as src, \
            closing(sqlite3.connect(dest)) as out:
        src.backup(out)
        if out.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("备份完整性检查失败")
    items = [dest]
    for name in ('originals','display.json','peers.txt','results'):
        root = path.parent / name
        if not root.exists():
            continue
        for f in ([root] if root.is_file() else root.rglob('*')):
            if f.resolve()!=f or root.resolve()!=root:
                raise ValueError('备份中含有链接，请先核对旧目录。')
            if f.is_file():
                target = folder / f.relative_to(path.parent)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f,target)
                if digest(f)!=digest(target):
                    raise ValueError('备份内容不一致')
                items.append(target)
    manifest = {f.relative_to(folder).as_posix():digest(f) for f in items}
    (folder/'manifest.json').write_text(json.dumps(manifest,indent=2),'utf8')


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def init(path, base):
    path = Path(path).absolute()
    path.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path,timeout=30,isolation_level=None)) as c:
        configure(c)
        if version(c):
            verify(c)
            return
        c.execute("BEGIN IMMEDIATE")
        try:
            if version(c):
                verify(c)
                return
            tables = {x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            legacy = bool(tables)
            if legacy:
                if not {'tasks','projects','events','deliveries','control','jobs3','grants3'} <= tables or 'scope' in tables:
                    raise ValueError('无法识别旧库，未升级')
                backup(path,c,tables)
            # executescript would commit before migrating.
            for statement in (base+EXTRA).split(';'):
                if statement.strip():
                    c.execute(statement)
            c.execute("""CREATE TRIGGER list_insert AFTER INSERT ON scope BEGIN
                INSERT INTO listed SELECT id,owner,new.priority,updated,rowid FROM tasks WHERE id=new.id; END""")
            c.execute("""CREATE TRIGGER list_rank AFTER UPDATE OF priority ON scope BEGIN
                UPDATE listed SET priority=new.priority WHERE id=new.id; END""")
            c.execute("""CREATE TRIGGER list_change AFTER UPDATE OF owner,updated ON tasks BEGIN
                UPDATE listed SET owner=new.owner,stamp=new.updated WHERE id=new.id; END""")
            if legacy:
                c.execute("""INSERT INTO scope(id,policy,reviewer,work,signature,verdict,latest)
                    SELECT id,'required',sender,'','',CASE state WHEN 'done' THEN 'legacy' ELSE 'open' END,
                    (SELECT max(n) FROM deliveries d WHERE d.id=t.id) FROM tasks t""")
                c.execute("""INSERT INTO rounds(n,summary,requirements,digest,source)
                    SELECT n,'',criteria,'','legacy' FROM deliveries JOIN tasks USING(id)""")
                for n,ident in c.execute("SELECT n,id FROM deliveries WHERE status='waiting'").fetchall():
                    msg = '升级前已排队，请核对后手动重试'
                    c.execute("UPDATE deliveries SET status='blocked',ended=datetime('now'),result=? WHERE n=?",(msg,n))
                    c.execute("""UPDATE tasks SET state='blocked',version=version+1,note=?,next_step='核对原任务后决定是否继续'
                        WHERE id=? AND state IN ('queued','handoff')""",(msg,ident))
                    c.execute("""INSERT OR IGNORE INTO events SELECT id,version,'user','block',owner,state,pct,
                        context_rev,note,next_step,'',datetime('now') FROM tasks WHERE id=?""",(ident,))
                c.execute("""UPDATE scope SET resolved=coalesce((SELECT t.id FROM tasks t
                  JOIN jobs3 j ON j.n=(SELECT max(n) FROM deliveries WHERE id=t.id)
                  WHERE t.request_id='fix-delivery-'||scope.latest AND t.sender='user' AND t.state='done'
                  AND json_extract(j.receipt,'$.verified_seq')=j.seq+1),'')
                  WHERE id IN (SELECT id FROM tasks WHERE state='blocked')""")
            if legacy:
                import review
                for ident, in c.execute('SELECT id FROM scope').fetchall():
                    review.rank(c,ident)
            c.execute("""CREATE TRIGGER revoked_grant AFTER UPDATE OF invalid ON grants3 WHEN new.invalid!=0 BEGIN
              UPDATE scope SET obsolete='授权已失效', priority=0 WHERE latest IN
              (SELECT n FROM jobs3 WHERE gid=new.gid) AND priority<6;
              END""")
            c.execute("""CREATE TRIGGER changed_card AFTER UPDATE OF rev ON projects BEGIN
              UPDATE scope SET obsolete='项目卡已变化',priority=0 WHERE id IN
              (SELECT id FROM tasks WHERE project=new.project AND state!='cancelled') AND verdict!='legacy';
              END""")
            for table,key in [('tasks','id'),('scope','id'),('goals','project'),('projects','project'),
                              ('notes','project'),('grants3','project'),('deliveries','id')]:
                for op in ('INSERT','UPDATE','DELETE'):
                    ref = 'old' if op=='DELETE' else 'new'
                    c.execute(f"""CREATE TRIGGER notify_{table}_{op} AFTER {op} ON {table} BEGIN
                        INSERT INTO feed(kind,object) VALUES('{table}',{ref}.{key}); END""")
            for table in ('control','events','revisions','projects','tasks','deliveries','grants3','files3','history3','audit3','jobs3'):
                for op in ('INSERT','UPDATE','DELETE'):
                    c.execute(f"""CREATE TRIGGER guard_{table}_{op} BEFORE {op} ON {table}
                        BEGIN SELECT 'v' = 'v' COLLATE hc_writer_8; END""")
            c.execute("""CREATE TRIGGER trim_feed AFTER INSERT ON feed WHEN new.seq%512=0
                BEGIN DELETE FROM feed WHERE seq<=new.seq-4096; END""")
            if c.execute('PRAGMA foreign_key_check').fetchone() or c.execute('PRAGMA quick_check').fetchone()[0]!='ok':
                raise ValueError('任务库检查失败，保留原库')
            c.execute(f'PRAGMA user_version={VERSION}')
            c.commit()
        finally:
            if c.in_transaction:
                c.rollback()
        if not legacy:
            c.execute('PRAGMA journal_mode=WAL')
