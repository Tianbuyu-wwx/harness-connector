# SPDX-License-Identifier: MIT
"""Local snapshots, trial migration and recovery into a new, paused workspace."""
from contextlib import closing, ExitStack
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import time
import uuid
import center as m
import connections
import storage
from connector.shared import PRIVATE
from install import replace

DATABASES = ("workbench/center.sqlite3","queue.sqlite3","history.sqlite3")
SETTINGS = ("workbench/peers.txt","workbench/display.json","workbench/view08.json","workbench/center.sqlite3.draft.json")
ASSETS = ("workbench/results","workbench/originals")
REPO = "Tianbuyu-wwx/harness-connector"


def safe(p):
    if not p.is_absolute() or p.resolve()!=p or str(p).startswith(("//","\\\\")):
        raise ValueError("只接受本机无链接的绝对路径")
    return p


def check(db, key):
    storage.configure(db)
    if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
        raise ValueError("数据库完整性检查失败")
    version=storage.version(db)
    if key=="center.sqlite3":
        if version not in (0,storage.VERSION):
            raise ValueError("任务库版本不兼容")
        tables={x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"tasks","projects","deliveries","control"}<=tables:
            raise ValueError("任务库不完整")
        if (db.execute("SELECT 1 FROM deliveries WHERE status IN ('waiting','running')").fetchone()
                or db.execute("SELECT 1 FROM control WHERE beat>?",(time.time()-15,)).fetchone()
                or ("releases50" in tables and db.execute(
                    "SELECT 1 FROM releases50 WHERE state IN ('writing','undoing')").fetchone())):
            raise ValueError("存在自动任务、工作进程或写回，请先核对原任务")
    elif key=="queue.sqlite3":
        if version!=1 or db.execute("SELECT 1 FROM lease WHERE beat>?",(time.time()-20,)).fetchone():
            raise ValueError("个人队列版本不兼容或仍在运行")
    elif version:
        raise ValueError("本机归档版本不兼容")


def inventory(home):
    files=[home/n for n in SETTINGS if (home/n).is_file()]
    for name in ASSETS:
        folder=safe(home/name)
        if folder.is_dir():
            for parent,dirs,names in os.walk(folder):
                for child in dirs+names:
                    safe(Path(parent)/child)
                files.extend(Path(parent)/item for item in names)
    return files


def local_profiles(home):
    files=connections.wc.profiles()
    files["opencode"]=connections.default_profile()
    path=home/DATABASES[0]
    if path.is_file():
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.4)) as db:
            import peers
            for key,row in peers.registry(db).items():
                if row["kind"]=="opencode" and row["profile"]:
                    files["oc-"+peers.identity(key)]=Path(row["profile"])
    return files


def snapshot(home,profiles=None):
    safe(home)
    dbs=[home/n for n in DATABASES if (home/n).is_file()]
    if home/DATABASES[0] not in dbs:
        raise ValueError("未找到共享任务库")
    files=inventory(home)
    folder=safe(home/"backups")
    folder.mkdir(exist_ok=True)
    extras={"profiles/"+k+".bak":safe(p) for k,p in (profiles or {}).items()
            if re.fullmatch("[a-z0-9_-]+",k) and p.is_file()}
    for f in (home/"registration").glob("*.json"):
        if re.fullmatch(r"[a-z0-9_-]+\.json",f.name):
            extras["registration/"+f.name]=safe(f)
    need=sum(safe(p).stat().st_size for p in [*dbs,*files,*extras.values()])
    if shutil.disk_usage(folder).free<need*3+32*1024**2:
        raise ValueError("空间不足，至少预留快照大小的三倍和 32 MiB")
    dest=folder/("snapshot-"+time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:8])
    with tempfile.TemporaryDirectory(dir=folder) as tmp, ExitStack() as locks:
        root=Path(tmp)/"snapshot"
        for db in dbs:
            lock=locks.enter_context(closing(sqlite3.connect(db.as_uri()+"?mode=rw",uri=True,timeout=.5)))
            lock.execute("BEGIN IMMEDIATE")
            check(lock,db.name)
            dst=root/db.relative_to(home)
            dst.parent.mkdir(exist_ok=True,parents=True)
            with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as src, closing(sqlite3.connect(dst)) as out:
                src.backup(out)
                check(out,db.name)
        for rel,p in [*((p.relative_to(home),p) for p in files),*extras.items()]:
            dst=root/rel
            dst.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(p,dst)
            if storage.digest(p)!=storage.digest(dst):
                raise ValueError("文件在备份期间发生变化")
        sums={p.relative_to(root).as_posix():storage.digest(p) for p in root.rglob("*") if p.is_file()}
        data=dict(version=m.VERSION,files=sums,profiles={k:str(v) for k,v in extras.items() if k.startswith("profiles/")})
        (root/"manifest.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),"utf8")
        validate(root)
        trial=Path(tmp)/"trial"
        trial.mkdir()
        sample=trial/"center.sqlite3"
        shutil.copyfile(root/DATABASES[0],sample)
        m.init(sample)
        with m.connect(sample) as c:
            check(c,sample.name)
        root.rename(dest)
    return dest


def validate(root):
    safe(root)
    data=json.loads(safe(root/"manifest.json").read_text("utf8"))
    if DATABASES[0] not in data["files"]:
        raise ValueError("清单缺失")
    for name,want in data["files"].items():
        path=safe(root/name)
        if (not path.is_relative_to(root) or path.relative_to(root).as_posix()!=name
                or ":" in name or not path.is_file() or storage.digest(path)!=want):
            raise ValueError("备份损坏或路径不符")
        if name in DATABASES:
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
                check(db,path.name)
    return data


def restore(home,root,profiles=None):
    if safe(root).parent!=safe(home/"backups"):
        raise ValueError("仅可还原本机备份。换机请使用历史导入")
    data=validate(root)
    saved=snapshot(home,profiles)
    target=safe(home/"recovered")/uuid.uuid4().hex
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        folder=Path(tmp)/"copy"
        for name,want in data["files"].items():
            if name not in DATABASES+SETTINGS and not any(name.startswith(x+"/") for x in ASSETS):
                continue
            dest=folder/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(root/name,dest)
            if storage.digest(dest)!=want:
                raise ValueError("恢复校验失败")
        db=folder/DATABASES[0]
        m.init(db)
        with m.connect(db,True) as c:
            c.execute("UPDATE control SET paused=1,beat=0")
            c.execute("UPDATE grants3 SET invalid=1")
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='profiles'").fetchone():
                c.execute("UPDATE profiles SET enabled=0")
        folder.rename(target)
    return target,saved


def diagnostics(home):
    with m.connect(home/DATABASES[0]) as db:
        state=dict(db.execute("SELECT state,count(*) FROM tasks GROUP BY state"))
        return dict(version=m.VERSION,schema=storage.version(db),tasks={k:state.get(k,0) for k in m.STATES},
                    paused=bool(db.execute("SELECT paused FROM control").fetchone()[0]),
                    free_mib=shutil.disk_usage(home).free//1048576)


def latest():
    conn=http.client.HTTPSConnection("api.github.com",timeout=7)
    try:
        conn.request("GET","/repos/"+REPO+"/releases/latest",headers={"User-Agent":"Harness-Connector"})
        r=conn.getresponse()
        if r.status!=200:
            raise ValueError("无法读取发布信息")
        data=json.loads(r.read(1048576))
        tag=data["tag_name"]
        if not re.fullmatch(r"v\d+\.\d+\.\d+",tag):
            raise ValueError("无法确认稳定版")
        name="Harness-Connector-"+tag[1:]+"-windows-x64.exe"
        asset,=[i for i in data["assets"] if i["name"]==name]
        return tag,data["body"][:1500],name,asset["digest"]
    finally:
        conn.close()


def verify_package(path,digest):
    expected=digest.removeprefix("sha256:").lower()
    if not re.fullmatch("[a-f0-9]{64}",expected) or storage.digest(safe(path))!=expected:
        raise ValueError("安装包与独立校验值不符")
    return True


def portable(source,record):
    fields=("id","title","state","project","goal","criteria","note","evidence")
    if source not in connections.sources() or not isinstance(record,dict):
        raise ValueError("不支持的来源")
    out={k:record.get(k,"") for k in fields}
    if (not all(isinstance(v,str) and len(v)<=5000 for v in out.values()) or not out["id"]
            or not out["title"] or PRIVATE.search(m.pack(out))):
        raise ValueError("请先移除敏感字段或检查内容长度")
    return {"source":source,"record":out}


def migration_copy(home,source,record):
    from local_history import local_copy
    item=portable(source,record)
    return local_copy(home,item["source"],item["record"])


def processes():
    if os.name!="nt":
        return []
    import psutil
    own=Path(m.__file__).resolve().parents[1]
    result=[]
    for p in psutil.process_iter(["pid","name"]):
        try:
            if p.pid==os.getpid() or p.name().lower() not in ("python.exe","pythonw.exe"):
                continue
            if any(Path(arg).is_absolute() and Path(arg).is_relative_to(own)
                   for arg in p.cmdline()[1:] if arg.lower().endswith(".py")):
                result.append(p.pid)
        except (OSError,psutil.Error):
            continue
    return result
