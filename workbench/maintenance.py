# SPDX-License-Identifier: MIT
"""User-initiated Windows updates with an offline rehearsal and an interruption marker."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parent))
import center as m
import recovery as r
import setup_peers
from connector.shared import HIDDEN
from install import replace

ROOT=Path(__file__).resolve().parents[1]
FLAGS=["/VERYSILENT","/SUPPRESSMSGBOXES","/SP-","/NORESTART","/KEEPCLIENTS=1"]
MARK="update-pending.json"


def history(home):
    """Compare persisted records, excluding runtime counters and discovery timestamps."""
    result={}
    for name in r.DATABASES:
        path=r.safe(home/name)
        if not path.is_file():continue
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.6)) as c:
            c.execute("PRAGMA trusted_schema=OFF")
            r.check(c,path.name)
            for table, in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
                if table in ("feed","control","lease","discoveries","responses") or table.startswith("sqlite_"):
                    continue
                if not re.fullmatch("[A-Za-z0-9_]+",table):
                    raise ValueError("无法安全识别历史表")
                h=hashlib.sha256()
                for row in c.execute('SELECT * FROM "'+table+'" ORDER BY rowid'):
                    h.update(repr(row).encode("utf8")+b"\n")
                result[name+"/"+table]=h.hexdigest()
    return result


def compare(snapshot,home):
    old=history(snapshot)
    fresh=history(home)
    if not old or any(fresh.get(k)!=v for k,v in old.items()):
        raise ValueError("历史或配置记录有变化，请保留当前工作区并核对快照")
    return len(old)


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        url=urllib.parse.urlsplit(newurl)
        if url.scheme!="https" or url.hostname not in {"github.com","release-assets.githubusercontent.com",
                                                       "objects.githubusercontent.com"}:
            raise ValueError("下载来源改变，请从发布页手动核对")
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def download(folder,tag,name,digest):
    if not re.fullmatch(r"v\d+\.\d+\.\d+",tag) or name!="Harness-Connector-"+tag[1:]+"-windows-x64.exe":
        raise ValueError("安装包名称不符")
    if not isinstance(digest,str) or not re.fullmatch("sha256:[a-f0-9]{64}",digest):
        raise ValueError("没有可信的安装包摘要，请从发布页核对")
    file=r.safe(folder/name)
    url=f"https://github.com/{r.REPO}/releases/download/{tag}/{name}"
    with urllib.request.build_opener(SecureRedirect).open(url,timeout=35) as response,file.open("xb") as out:
        while block:=response.read(256*1024):
            if out.tell()+len(block)>256*1024**2:raise ValueError("下载大小异常")
            out.write(block)
    r.verify_package(file,digest)
    return file


def trial(file,digest,snapshot,version):
    """Run the new runtime on copies, never on the user's active DB or client profiles."""
    with tempfile.TemporaryDirectory(dir=snapshot.parent) as tmp:
        base=Path(tmp).resolve()
        home=base/"trial"
        app=base/"program"
        for key in r.DATABASES+r.SETTINGS:
            if (snapshot/key).is_file():
                dest=home/key
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(snapshot/key,dest)
        env=dict(os.environ,HC_HOME=str(home),CODEX_HOME=str(base/"codex"),DSH_HOME=str(base/"dsh"),
                 HERMES_HOME=str(base/"hermes"),OPENCODE_CONFIG=str(base/"opencode.jsonc"))
        r.verify_package(file,digest)
        opts=dict(cwd=base,env=env,creationflags=HIDDEN,timeout=240,check=True,capture_output=True)
        subprocess.run([str(file),*FLAGS,"/ISOLATED=1","/DIR="+str(app)],**opts)
        subprocess.run([str(app/"python/python.exe"),"-I","-B","-X","utf8",str(app/"workbench/maintenance.py"),
                        "--trial",version],**opts)
        return compare(snapshot,home)


def check_profiles(home,snapshot):
    data=r.validate(snapshot)
    for key,path in r.local_profiles(home).items():
        label="profiles/"+key+".bak"
        if data["files"].get(label)!=(r.storage.digest(r.safe(path)) if path.is_file() else None):
            raise ValueError(key+" 配置发生变化，请先核对，未自动覆盖")


def prepare(home,release):
    if os.name!="nt" or not (ROOT/"python/pythonw.exe").is_file() or not (ROOT/"unins000.exe").is_file():
        raise ValueError("此入口仅适用于 Windows 安装版。请从发布页下载。")
    if os.getenv("HC_HOME") or home!=m.HOME or home.parent.name=="recovered":
        raise ValueError("自定义或恢复工作区请使用手动安装")
    tag,_,name,digest=release
    if tuple(map(int,tag[1:].split(".")))<=tuple(map(int,m.VERSION.split("."))):
        raise ValueError("当前已是最新版本")
    if r.processes():
        raise ValueError("仍有旧进程，先断开占用的工作台连接。不会强退客户端。")
    if (home/MARK).exists():
        raise ValueError("上次升级尚未核对，请先复验或手动安装")
    if shutil.disk_usage(home).free<1024**3 or shutil.disk_usage(ROOT).free<512*1024**2:
        raise ValueError("升级演练空间不足，请释放空间后重试")
    folder=r.safe(home/"updates"/uuid.uuid4().hex)
    folder.mkdir(parents=True)
    file=download(folder,tag,name,digest)
    if r.latest()[2:]!=(name,digest):raise ValueError("发布信息发生改变")
    snapshot=r.snapshot(home,r.local_profiles(home))
    trial(file,digest,snapshot,tag[1:])
    return file,digest,snapshot,tag[1:]


def launch(home,prepared):
    file,digest,snapshot,version=prepared
    check_profiles(home,snapshot)
    compare(snapshot,home)
    if r.processes():raise ValueError("有新连接占用，未安装，请关闭后重试")
    r.verify_package(file,digest)
    with r.safe(home/MARK).open("xb") as f:
        f.write(json.dumps(dict(snapshot=snapshot.name,version=version)).encode())
    subprocess.Popen([str(file),*FLAGS,"/HCVERIFY=1","/DIR="+str(ROOT)],cwd=file.parent,creationflags=HIDDEN)


def postcheck(home):
    marker=r.safe(home/MARK)
    info=json.loads(marker.read_text("utf8"))
    name=info["snapshot"]
    if not re.fullmatch(r"snapshot-\d{8}-\d{6}-[a-f0-9]{8}",name):
        raise ValueError("找不到可核对的升级快照")
    snapshot=r.safe(home/"backups"/name)
    if info["version"]!=m.VERSION:
        raise ValueError("安装中断或版本不符。请核对发布页安装包，保留当前任务和快照 "+str(snapshot))
    check_profiles(home,snapshot)
    count=compare(snapshot,home)
    rows=setup_peers.scan(home)
    ready=[row for row in rows.values() if row["state"]=="ready"]
    checked=setup_peers.apply(home,ready)
    problems=[row["label"] for k,row in rows.items() if row["state"]!="disabled" and
              "服务可用" not in checked.get(k,"")]
    summary=f"v{m.VERSION} · {count} 张表核对通过 · 配置保持原样 · 本机服务复测 {len(ready)} 项"
    if problems:summary+="\n请打开连接页核对 "+"、".join(problems)
    summary+="\n快照 "+str(snapshot)
    replace(home/"last-update.txt",summary.encode("utf8"))
    marker.rename(snapshot/"update-complete.json")
    return summary


if __name__=="__main__":
    if sys.argv[1:]!=["--trial",m.VERSION] or m.HOME.name!="trial":
        raise SystemExit(2)
    m.init(m.DB)
    history(m.HOME)
    print(m.VERSION)
