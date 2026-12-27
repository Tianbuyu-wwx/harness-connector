# SPDX-License-Identifier: MIT
"""One local background dispatcher per task store. No shell, no network listener."""
import sys,os,json,time,threading,subprocess as sp,msvcrt,sqlite3,concurrent.futures
from pathlib import Path
BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent))
sys.path.insert(0,str(BASE))
import center as m
import dispatch,adapter,project_ops,operate,surface
import review, journal, storage

TIMEOUT=300
DATA=m.DB.parent

def note_error(kind):
    try:
        with (DATA/'worker.log').open('a',encoding='utf8') as f:
            f.write(m.now()+' '+kind[:75]+'\n')
    except OSError:pass
def write_event(c,t,action,txt,pct,step='',evidence=''):
    state={'accept':'running','progress':'running','finish':'done','block':'blocked'}[action]
    c.execute("""UPDATE tasks SET state=?,version=version+1,pct=?,note=?,next_step=?,evidence=?,updated=? WHERE id=?""",
              (state,pct,txt,step,evidence or t['evidence'],m.now(),t['id']))
    out=m.task(c,t['id'])
    m.log(c,out,t['owner'],action,evidence)
    review.rank(c,t['id'])
    return out
def stop(c,d,reason):
    t=m.task(c,d['id'])
    if t['owner']==d['owner'] and t['state'] in m.OPEN:
        write_event(c,t,'block',reason,t['pct'],'核对材料、版本或客户端状态后，按需手动重试。')
    c.execute("UPDATE deliveries SET status='blocked',ended=?,result=? WHERE n=?",(m.now(),reason,d['n']))
def claim(end):
    with m.connect(write=True) as c:
        ctl=dispatch.status(m,c)
        if ctl['paused']:return
        raw=c.execute("""SELECT d.* FROM deliveries d JOIN tasks t USING(id) JOIN projects p ON t.project=p.project
            WHERE d.owner=? AND d.status='waiting' AND p.archived=0 ORDER BY d.n LIMIT 1""",(end,)).fetchone()
        if not raw:return
        d=dict(raw)
        t=m.task(c,d['id'])
        if t['version']!=d['epoch'] or t['owner']!=end or t['state'] not in ('queued','handoff'):
            c.execute("UPDATE deliveries SET status='superseded', ended=? WHERE n=?",(m.now(),d['n']))
            return
        p=m.project(c,t['project'])
        if not review.valid(c,t['id']):
            stop(c,d,'目标已暂停或修订已变化，请核对。')
            return
        if p['rev']!=d['rev']:
            stop(c,d,'派发后项目卡已变化，请先核对新版。')
            return
        d['project']=t['project']
        j=c.execute('SELECT spec FROM jobs3 WHERE n=?',(d['n'],)).fetchone()
        if j:
            d['spec']=json.loads(j[0])
            if not project_ops.current(m,c,d):
                stop(c,d,'项目授权、工作副本或版本已经变化，已停止。')
                return
        local=j and (d['spec']['job']=='run' or 'after' in d['spec'] or 'batch' in d['spec'])
        if not local and ctl['started_today']>=ctl['daily_limit']:
            stop(c,d,'今日自动执行次数已达本机上限，未启动模型。')
            return
        inputs={'id':t['id'],'title':t['title'],'goal':t['goal'],'criteria':t['criteria'],
                'project':{k:p[k] for k in ('project','title','rev','brief','refs')},'materials':d['materials']}
        sc=review.scope(c,t['id'])
        if sc and sc['gid']:
            inputs['criteria']=journal.requirements(m,c,t,sc)
        if t['state']=='handoff':
            inputs['handoff']={k:t[k] for k in ('note','evidence','next_step')}
        import budget
        try:
            budget.start(c,t['project'],end,d['n'],m.now(),local)
        except ValueError as exc:
            stop(c,d,str(exc))
            return
        write_event(c,t,'accept','已自动接单，正在核对任务与项目卡。',max(t['pct'],5),'准备后台执行')
        return d,inputs
def active(c,d):
    r=dispatch.last(c,d['id'])
    if not r or r['n']!=d['n'] or r['status']!='running':return None
    t=m.task(c,d['id'])
    if t['state']!='running' or t['owner']!=d['owner']:return None
    if 'spec' in d and not project_ops.current(m,c,d):return False
    if m.project(c,t['project'])['rev']!=d['rev']:return False
    return t
def milestone(d,note,pct):
    with m.connect(write=True) as c:
        t=active(c,d)
        if t is False:stop(c,d,'执行期间授权、项目卡或副本已变化，已丢弃过期输出。')
        if not t:return False
        write_event(c,t,'progress',note,max(pct,t['pct']),'等待结果与验收依据')
        return True
def finish(d,r,receipt=None,edit=None):
    with m.connect(write=True) as c:
        t=active(c,d)
        if t is False:stop(c,d,'授权、项目卡或副本变化，未采用过期输出。')
        if not t:return
        if receipt:operate.commit(m,c,d,receipt,edit)
        ok=r['status']=='done'
        if ok:
            review.finish(c,t['id'],receipt)
            if t['sender']=='user' and (t['request_id'] or '').startswith('fix-delivery-') and receipt and receipt.get('verified_seq')==receipt['seq']+1:
                c.execute("UPDATE scope SET resolved=?,priority=6 WHERE latest=?",(t['id'],t['request_id'][13:]))
        if receipt and receipt.get('snapshot') and not receipt.get('proof',{}).get('passed'):
            review.invalidate_proof(c,d['n'],receipt)
        evidence=r['evidence']
        msg=r['answer']
        step='' if ok else r.get('next_step') or '补充材料或在交互会话中处理。'
        write_event(c,t,'finish' if ok else 'block',msg if len(msg)<=1600 else msg[:1560]+'… 完整内容见自动结果。',100 if ok else t['pct'],step,evidence)
        c.execute('UPDATE deliveries SET status=?,ended=?,result=?,evidence=? WHERE n=?',(r['status'],m.now(),msg,evidence,d['n']))
    try:
        folder=DATA/'results'
        if folder.resolve()!=folder:raise OSError
        folder.mkdir(exist_ok=True)
        path=folder/(d['id']+'-'+str(d['epoch'])+'.txt')
        if path.resolve().parent!=folder:raise OSError
        with path.open('x',encoding='utf-8-sig') as f:
            f.write('\n'.join([t['title'],d['id']+'   '+d['owner']+'   '+r['status'],'',msg,'','核验依据',evidence,step]))
        with m.connect(write=True) as c:c.execute('UPDATE deliveries SET written=1 WHERE n=?',(d['n'],))
    except Exception as e:note_error('file '+type(e).__name__)
def attach_job(p):
    import win32job,win32api,win32con
    job=win32job.CreateJobObject(None,'')
    info=win32job.QueryInformationJobObject(job,win32job.JobObjectExtendedLimitInformation)
    info['BasicLimitInformation']['LimitFlags']|=win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job,win32job.JobObjectExtendedLimitInformation,info)
    handle=win32api.OpenProcess(win32con.PROCESS_SET_QUOTA|win32con.PROCESS_TERMINATE,False,p.pid)
    try:win32job.AssignProcessToJobObject(job,handle)
    finally:handle.Close()
    return job
def runner(d,inputs,part=False):
    import peers
    peers.preflight(d['owner'])
    folder=DATA/'sessions'/str(d['n'])
    if folder.resolve()!=folder:raise OSError('unsafe folder')
    folder.mkdir(parents=True,exist_ok=False)
    env={k:v for k,v in os.environ.items() if k.upper() in {
      'PATH','PATHEXT','SYSTEMROOT','WINDIR','SYSTEMDRIVE','PROGRAMFILES','PROGRAMFILES(X86)','PROGRAMDATA','COMSPEC',
      'ALLUSERSPROFILE','APPDATA','LOCALAPPDATA','PUBLIC','USERPROFILE','HOMEDRIVE','HOMEPATH','HOME','OS','USERDOMAIN',
      'USERNAME','COMPUTERNAME','TEMP','TMP','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE','HTTP_PROXY','HTTPS_PROXY',
      'ALL_PROXY','NO_PROXY','SSL_CERT_FILE','NODE_EXTRA_CA_CERTS','PSMODULEPATH','COMMONPROGRAMFILES','COMMONPROGRAMFILES(X86)'}}
    if d['owner'] not in peers.BUILTINS:
        import executors
        with m.connect() as c:
            config=executors.resolve(c,d['n'],d['owner'])
        if config['account']:
            env[config['account']]=os.environ[config['account']]
        inputs={**inputs,'__executor':config,'__request':d['n']}
    env['HC_HOME']=str(m.DB.parent.parent)
    env['LOCALAPPDATA']=str(Path.home()/'AppData/Local')
    env['APPDATA']=str(Path.home()/'AppData/Roaming')
    p=sp.Popen([str(Path(sys.executable).with_name('python.exe')),'-I','-B','-X','utf8',str(BASE/'adapter.py'),d['owner']],env=env,
               cwd=folder,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE,creationflags=sp.CREATE_NO_WINDOW)
    job=None
    try:
        job=attach_job(p)
        if not milestone(d,'接收端进程已启动，正在执行。',25):return
        started=time.monotonic()
        payload=m.pack(inputs).encode('utf8')
        reminder=45
        while True:
            try:
                out,err=p.communicate(payload,timeout=1.6)
                break
            except sp.TimeoutExpired:
                payload=None
                with m.connect() as c:valid=active(c,d)
                if valid is None:return
                if valid is False:raise adapter.Failure('项目卡已变化，已停止本轮。')
                elapsed=time.monotonic()-started
                if elapsed>TIMEOUT:raise adapter.Failure('执行超过 300 秒，已终止本轮，未自动重试。')
                if elapsed>=reminder:
                    if not milestone(d,'正在等待接收端返回结果，已用时 '+str(int(elapsed))+' 秒。',25):return
                    reminder+=60
        if p.returncode:
            err=err.decode('utf8','replace').strip()
            if p.returncode==2 and len(err)<=110 and '\n' not in err and not any(k in err.lower() for k in ('http','key','token','credentials','secret','password')):raise adapter.Failure(err)
            raise adapter.Failure('本机执行器异常退出，代码 '+str(p.returncode))
        if not milestone(d,'已收到接收端回复，正在核对结果。',45 if part else 85):return
        if part:
            raw=out.decode('utf8')
            return adapter.patch_parse(raw) if inputs.get('__project_edit') else adapter.parse(raw)
        try:result=adapter.parse(out.decode('utf8'))
        except (ValueError,UnicodeError):raise adapter.Failure('返回内容无法校验。')
        finish(d,result)
    finally:
        if job is not None:job.Close()
        if p.poll() is None:
            try:p.kill()
            except OSError:pass
        p.wait(6)
def run(d,inputs):
    try:
        if 'spec' in d:operate.job(sys.modules[__name__],d,inputs)
        else:runner(d,inputs)
    except Exception as e:
        msg=str(e) if isinstance(e,(adapter.Failure,ValueError)) else '后台执行器异常 '+type(e).__name__+'，未自动重试。'
        note_error(d['id']+' '+type(e).__name__)
        with m.connect(write=True) as c:
            if active(c,d) is not None:stop(c,d,msg)
def no_more_work():
    with m.connect() as c:
        s=dispatch.status(m,c)
        return s['paused'] or not s['queue']
def release_engine():
    # Docker shutdown can exceed the heartbeat interval. Keep the worker visible
    # until it has finished and any newly queued deliveries have been checked.
    done=threading.Event()
    def heartbeat():
        while not done.wait(3):
            with m.connect(write=True) as c:
                c.execute('UPDATE control SET beat=? WHERE single=1',(time.time(),))
    if not operate.box.owns_engine():return
    ticker=threading.Thread(target=heartbeat,daemon=True)
    ticker.start()
    try:operate.box.release_idle(no_more_work)
    finally:
        done.set()
        ticker.join()

def supervise():
    lock=(DATA/'worker.lock').open('a+b')
    lock.seek(0)
    try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:
        lock.close()
        return
    notice=surface.Notice(m.DB)
    try:
        with m.connect(write=True) as c:
            for d in m.many(c,"SELECT * FROM deliveries WHERE status='running'"):
                stop(c,d,'后台执行中断，未知是否已消耗额度。为防重复执行，请核对后手动重试。')
        jobs={}
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            beat=idle=0
            while True:
                if time.monotonic()-beat>3:
                    with m.connect(write=True) as c:
                        c.execute('UPDATE control SET beat=? WHERE single=1',(time.time(),))
                    beat=time.monotonic()
                with m.connect() as c:
                    ready=[x[0] for x in c.execute("SELECT owner FROM deliveries WHERE status='waiting' AND (SELECT paused FROM control)=0 GROUP BY owner ORDER BY min(n)")]
                for end in list(jobs):
                    if jobs[end].done():jobs.pop(end).result()
                prefs=surface.settings(m.DB)
                for end in ready:
                    if prefs['compact'] and jobs:break
                    if end in jobs:continue
                    bundle=claim(end)
                    if bundle:
                        notice.add(bundle[0]['id'])
                        jobs[end]=pool.submit(run,*bundle)
                if notice.ids and (jobs or not idle or ready):
                    try:
                        with m.connect() as c:notice.update(c,prefs['popup'])
                    except Exception as exc:note_error('notice '+type(exc).__name__)
                if jobs:idle=0
                else:idle+=1
                if idle>=9:
                    release_engine()
                    with m.connect(write=True) as c:
                        s=dispatch.status(m,c)
                        if s['paused'] or not s['queue']:
                            c.execute('UPDATE control SET beat=0 WHERE single=1')
                            return
                    idle=0
                time.sleep(.9)
    finally:
        with m.connect(write=True) as c:c.execute('UPDATE control SET beat=0 WHERE single=1')
        try:operate.box.release_idle(no_more_work)
        finally:
            lock.close()
            notice.stop()
if __name__=='__main__':
    try:
        m.init()
        supervise()
    except Exception as exc:note_error('supervisor '+type(exc).__name__)
