# SPDX-License-Identifier: MIT
"""Run approved Python entry points only, in a disposable, networkless local container."""
import os,sys,time,json,base64,subprocess as sp,threading,secrets
from pathlib import Path
from project_ops import check,safe_bytes
DOCKER=Path(os.environ.get('ProgramFiles',str(Path.home().anchor))) / 'Docker/Docker/resources/bin/docker.exe'
LOCAL=[str(DOCKER),'--host','npipe:////./pipe/dockerDesktopLinuxEngine']
BOOT="""import base64,sys,os,json,pathlib
files,argv=json.load(sys.stdin)
p=pathlib.Path('/tmp/job')
p.mkdir()
os.chdir(p)
for k,v in files.items():
    f=pathlib.Path(k)
    f.parent.mkdir(parents=True,exist_ok=True)
    f.write_bytes(base64.b64decode(v))
os.dup2(1,2)
os.execv(sys.executable,[sys.executable,'-B','-E','-s','-u','-X','utf8',*argv])
"""
# The single supervisor owns this state. No service, persistent lease or startup entry.
_gate=threading.Lock()
_session=None
def _processes():
    import psutil
    desktop={};clients=False
    for p in psutil.process_iter(['name']):
        n=(p.info['name'] or '').casefold()
        if n in ('docker desktop.exe','com.docker.backend.exe'):
            try:desktop[(p.pid,p.create_time())]=n
            except psutil.NoSuchProcess:continue
            except psutil.Error:desktop[(p.pid,0)]=n
        if n in ('docker.exe','docker-buildx.exe','docker-compose.exe','docker-build.exe'):
            clients=True
    return desktop,clients
def _engine_identity():
    desktop,_=_processes()
    return frozenset(i for i,n in desktop.items() if n=='com.docker.backend.exe' and i[1])
def _cli(argv,timeout):
    try:
        p=sp.run(argv,env=_env(),stdin=sp.DEVNULL,capture_output=True,timeout=timeout,creationflags=sp.CREATE_NO_WINDOW)
        if p.returncode==0:return p.stdout.decode('utf8','replace').strip()
    except (sp.TimeoutExpired,OSError):pass
    return None
def _env():
    return {k:v for k,v in os.environ.items() if k.upper() in ['SYSTEMROOT','WINDIR','PATH','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','PROGRAMFILES','SYSTEMDRIVE','COMSPEC','PATHEXT']}
def _version():
    return _cli(LOCAL+['version','--format','{{.Server.Version}}'],5)
def _stamp(state,seconds=0):
    from center import DB
    path=DB.parent/'docker-idle.json'
    if not path.parent.exists():return
    try:
        if path.resolve()!=path:return
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile(dir=path.parent,delete=False) as f:
            f.write(json.dumps({'at':time.time(),'action':state,'seconds':round(seconds,2)}).encode())
        os.replace(f.name,path)
    except OSError:pass
def ensure_engine(allowed,valid,notify):
    global _session
    with _gate:
        check(valid(),'任务或授权已变化')
        started=time.monotonic()
        version=_version()
        if version:
            return {'startup':'reused' if _session and _session==_engine_identity() else 'existing','engine':version,'wait_s':round(time.monotonic()-started,2)}
        check(allowed,'本项目未允许按需启动 Docker，请先打开 Docker Desktop。')
        check(valid() and notify('正在按需启动 Docker，等待本地引擎就绪。',53),'任务或授权已变化')
        existing,client=_processes()
        own=not existing and not client
        _session=None
        # Start is idempotent even when Desktop is still booting. Never stop a pre-existing session.
        code=_cli([str(DOCKER),'desktop','start','--timeout','90'],100)
        if own and code is not None:_session=_engine_identity() or None
        deadline=time.monotonic()+ (25 if code is not None else 12)
        while time.monotonic()<deadline:
            check(valid(),'任务已取消或授权已变更')
            version=_version()
            if version:break
            time.sleep(1.1)
        check(version,'Docker Linux 引擎未就绪。请检查 Docker Desktop 和 WSL 状态。')
        if own and code is not None:_session=_engine_identity() or None
        elapsed=round(time.monotonic()-started,2)
        _stamp('started' if _session else 'shared',elapsed)
        return {'startup':'cold' if _session else 'shared','engine':version,'wait_s':elapsed}
def owns_engine():
    return bool(_session)

def release_idle(idle):
    global _session
    with _gate:
        if not _session or not idle():return
        owner=_session
        _session=None
        start=time.monotonic()
        try:
            if owner!=_engine_identity():return _stamp('keep-other-session')
            # A non-empty response or any error defers to the operator. Never run stop --force.
            for i in range(2):
                if _processes()[1] or _cli(LOCAL+['ps','--quiet'],5)!='':return _stamp('keep-busy')
                if not i:time.sleep(.8)
            if not idle():
                _session=owner
                return
            if _processes()[1] or owner!=_engine_identity():return _stamp('keep-other-session')
            rc=_cli([str(DOCKER),'desktop','stop','--timeout','45'],52)
            _stamp('stopped' if rc is not None and not _version() else 'stop-unconfirmed',time.monotonic()-start)
        except Exception:
            _stamp('keep-unconfirmed')

def execute(g,files,command,valid,notify=lambda *a:True):
    import hashlib
    opts=json.loads(g['options'])
    cmd=json.loads(g['commands'])[command]
    timeout=int(opts['timeout'])
    ram=str(opts['memory'])+'m'
    name='harnesscenter-'+secrets.token_hex(12)
    check(DOCKER.is_file(),'找不到已登记的 Docker Desktop')
    env=_env()
    def docker(args,limit):
        return sp.run(args,env=env,stdin=sp.DEVNULL,capture_output=True,timeout=limit,creationflags=sp.CREATE_NO_WINDOW)
    engine=ensure_engine(opts['start_docker'],valid,notify)
    check(valid() and notify('Docker 已就绪，正在离线运行 '+command+'。',60),'任务或授权已变化')
    argv=LOCAL+['run','--rm','--pull=never','--name',name,'-i','--network=none','--read-only',
        '--log-driver=none','--cap-drop=ALL','--security-opt=no-new-privileges','--pids-limit=48','--cpus=1',
        '--memory='+ram,'--memory-swap='+ram,'--user=65534:65534','--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=67108864,mode=1777',
        '--workdir=/tmp','--entrypoint=/usr/bin/timeout',g['image'],'-k','2',str(timeout),'/usr/local/bin/python','-I','-S','-B','-c',BOOT]
    data=json.dumps([{k:base64.b64encode(v).decode() for k,v in files.items()},cmd]).encode()
    p=sp.Popen(argv,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.STDOUT,env=env,creationflags=sp.CREATE_NO_WINDOW)
    start=time.monotonic()
    log=bytearray()
    overflow=threading.Event()
    def feed():
        try:p.stdin.write(data)
        except OSError:pass
        finally:
            try:p.stdin.close()
            except OSError:pass
    def receive():
        while True:
            chunk=p.stdout.read1(4096)
            if not chunk:break
            if len(log)+len(chunk)>131072:
                overflow.set()
                break
            log.extend(chunk)
    sender=threading.Thread(target=feed,daemon=True)
    reader=threading.Thread(target=receive,daemon=True)
    sender.start();reader.start()
    try:
        while p.poll() is None:
            check(not overflow.is_set(),'日志超过 128 KiB，已停止实验')
            check(time.monotonic()-start<timeout+12,'实验执行超时')
            check(valid(),'任务取消、版本变化或权限撤销')
            try:p.wait(1)
            except sp.TimeoutExpired:pass
        reader.join(2)
        check(not overflow.is_set(),'输出超限，未接受实验结果')
    finally:
        if p.poll() is None:
            try:docker(LOCAL+['rm','-f',name],10)
            finally:
                if p.poll() is None:p.kill()
                p.wait(5)
    check(p.returncode!=125,'容器启动失败，核对镜像 ID、可用内存与本机 Docker 状态')
    text=bytes(log).decode('utf8','replace').replace('\x00','')
    safe_bytes(text.encode())
    import re
    text=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','',text)
    return dict(docker=engine,exit=p.returncode,seconds=round(time.monotonic()-start,3),command=command,argv=cmd,
        output=text if len(text)<=9600 else text[:400]+'\n… 已截断 …\n'+text[-9000:],
        log_sha256=hashlib.sha256(log).hexdigest(),image=g['image'])
