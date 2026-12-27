# SPDX-License-Identifier: MIT
"""Durable per-delivery queue and return channel. No user-specified executable."""
import sys,time,os,json,subprocess as sp
from pathlib import Path
import project_ops as ops
import peers
import review
ROOT=Path(__file__).resolve().parent
SETUP="""
CREATE TABLE IF NOT EXISTS control(single INTEGER PRIMARY KEY, paused INTEGER NOT NULL, beat REAL NOT NULL, daily_limit INTEGER NOT NULL);
INSERT OR IGNORE INTO control VALUES(1,0,0,36);
CREATE TABLE IF NOT EXISTS deliveries(
 n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL REFERENCES tasks(id), epoch INTEGER NOT NULL,
 owner TEXT NOT NULL, rev INTEGER NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL,
 materials TEXT NOT NULL, created TEXT NOT NULL, started TEXT, ended TEXT, result TEXT, evidence TEXT,
 written INTEGER NOT NULL DEFAULT 0, UNIQUE(id,epoch));
CREATE INDEX IF NOT EXISTS pending ON deliveries(status,n);
"""
def install(m):
    m.DDL+=SETUP
    for name in ('task_create','task_update'):
        spec=m.TOOLS[name]
        spec['inputSchema']['properties']['mode']=m.choice(['auto','manual'])
        spec['inputSchema']['properties']['materials']=m.string(18000,'经授权交给接收端的必要摘录。禁止凭据或整段聊天。')
    m.TOOLS['task_create']['description']='默认手动接手。只有明确授权才设 mode=auto，会调用目标端模型或执行已授权的工程任务。复用 request_id 防重。用 task_wait 取回结果。'
    m.TOOLS['task_update']['description']+=' 手动转交默认不带旧材料。自动轮次转交须明确 mode，建议先 task_handoff_preview。'
    m.TOOLS['task_wait']=m.spec('等待当前任务的自动结果。默认最多 20 秒。pending=true 时继续等待同一 ID，不重派。完成后向用户转述 result 和 evidence。',dict(id=m.ID,seconds=m.number(0,25)),'id')
    m.TOOLS['task_retry']=m.spec('仅在用户要求重新执行受阻任务时使用。会再次消耗额度。可补充材料。',dict(id=m.ID,version=m.number(),rev=m.number(),materials=m.string(18000)),'id version rev',True)
    m.TOOLS['worker_status']=m.spec('查看自动接单是否暂停、额度及三端队列。',{})
def last(c,i):
    v=c.execute('SELECT * FROM deliveries WHERE id=? ORDER BY epoch DESC LIMIT 1',(i,)).fetchone()
    return dict(v) if v else None
def visible(d):
    if not d:return None
    return {k:d[k] for k in ('n','epoch','owner','mode','status','started','ended','result','evidence','written')}
def status(m,c):
    r=m.one(c,'SELECT * FROM control WHERE single=1')
    used=c.execute("SELECT count(*) FROM deliveries d LEFT JOIN jobs3 j USING(n) WHERE d.mode='auto' AND date(started,'localtime')=date('now','localtime') AND (j.n IS NULL OR (json_extract(j.spec,'$.job')!='run' AND json_type(j.spec,'$.after') IS NULL AND json_type(j.spec,'$.batch') IS NULL))").fetchone()[0]
    return dict(paused=bool(r['paused']),online=time.time()-r['beat']<12,daily_limit=r['daily_limit'],started_today=used,
      queue=m.many(c,"SELECT owner,status,count(*) AS count FROM deliveries WHERE status IN ('waiting','running') GROUP BY owner,status"))
def queue(m,c,t,a,actor,prior=None):
    mode=a.get('mode',prior['mode'] if prior else ('auto' if a.get('job') else 'manual'))
    status='waiting' if mode=='auto' else 'manual'
    materials=a.get('materials','')
    c.execute("""INSERT INTO deliveries(id,epoch,owner,rev,mode,status,materials,created)
                   VALUES(?,?,?,?,?,?,?,?)""",(t['id'],t['version'],t['owner'],t['context_rev'],mode,status,materials,m.now()))
    n=c.execute('SELECT last_insert_rowid()').fetchone()[0]
    if mode=='auto' and not peers.local_job(a):
        import executors
        import budget
        budget.check(c,t['project'],t['owner'])
        executors.bind(c,n,t['owner'],actor,a.get('job'))
    review.snapshot(m,c,t,n,{**a,'mode':mode})
    if set(a).intersection(ops.KEYS):
        ops.build(m,c,t,{**a,'mode':mode},n,actor)
def call_locked(m,c,actor,name,a):
    if name=='connection_status':return dict(client=actor,version=m.VERSION,responded=m.now())
    if name=='task_context':return m.work_context.resolve(m,c,actor,a)
    if name=='task_link_goal':return review.link(m,c,actor,a)
    if name=='task_review':return review.decide(m,c,actor,a)
    if name=='task_handoff_preview':return review.preview(m,c,actor,a)
    if name=='project_access':return ops.info(m,c,actor,a)
    if name=='worker_status':return status(m,c)
    if name=='task_get':
        output=m.apply(c,actor,name,a)
        d=last(c,a['id'])
        if d:
            output['delivery']=visible(d)
            j=c.execute('SELECT receipt FROM jobs3 WHERE n=?',(d['n'],)).fetchone()
            if j and j[0]:output['project_receipt']=json.loads(j[0])
            if d['materials'] and actor in ('user',d['owner'],output['task']['sender']):output['materials']=d['materials']
        import artifacts
        output["artifacts"]=artifacts.public(c,output["task"])
        return review.detail(m,c,output,a)
    if name=='task_retry':
        t=m.task(c,a['id'])
        d=last(c,t['id'])
        m.good(review.valid(c,t['id']),'目标已变化')
        m.good(t['state']=='blocked' and d and d['status']=='blocked','只能重试自动执行受阻的任务')
        m.good(actor in (t['sender'],t['owner'],'user'),'请由发起端或负责端重试')
        m.good(t['version']==a['version'],'版本已变化，请重读')
        m.checkrev(m.project(c,t['project']),a)
        c.execute("UPDATE tasks SET state='queued',version=version+1,pct=0,context_rev=?,note='用户要求重试',next_step='等待自动接单',updated=? WHERE id=?",(a['rev'],m.now(),a['id']))
        t=m.task(c,a['id'])
        m.log(c,t,actor,'retry','')
        c.execute("UPDATE scope SET obsolete='' WHERE id=? AND obsolete='项目卡已变化'",(t['id'],))
        old=c.execute('SELECT gid,spec FROM jobs3 WHERE n=?',(d['n'],)).fetchone()
        extra={}
        if old:
            g,_=ops.get(m,c,t['project'],actor)
            m.good(g['gid']==old['gid'],'授权已经替换，需重新派单')
            extra=json.loads(old['spec'])
        queue(m,c,t,dict(mode='auto',materials=a.get('materials',d['materials']),**extra),actor)
        return dict(task=t,delivery=visible(last(c,t['id'])))
    if name=='task_update':
        if a['action']!='transfer':m.good(not ('mode' in a or 'materials' in a or set(a).intersection(ops.KEYS)),'仅转交时可以指定执行方式与材料')
        prior=last(c,a['id'])
        if 'preview' in a:
            m.good(not set(a).intersection(ops.KEYS),'预览后不能替换工程操作')
            m.good(a['action']=='transfer' and review.preview(m,c,actor,a)['preview']==a['preview'],'交接范围已变化，请重新预览')
        m.good(a['action']=='finish' or 'items' not in a,'只在返回时提交核验项')
        if a['action']=='transfer':
            m.good(not prior or prior['status']!='running','后台执行中，请先等待结果或取消。')
            if prior and prior['mode']=='auto':
                m.good('mode' in a,'请明确本次转交方式')
        if prior and prior['status']=='blocked' and prior['mode']=='auto':
            m.good(a['action'] in ('cancel','transfer'),'此轮自动执行已结束，请转交或明确重试')
        if prior and prior['status']=='running':
            m.good(a['action'] in ('transfer','cancel'),'后台执行中，请先取消或转交，避免双写')
    output=m.apply(c,actor,name,a)
    if name=='task_create':
        t=output['task']
        if not output.get('reused'):queue(m,c,t,a,actor)
        elif not output.get('reason'):
            first=c.execute('SELECT * FROM deliveries WHERE id=? AND epoch=1',(t['id'],)).fetchone()
            if first:
                row=c.execute('SELECT spec FROM jobs3 WHERE n=?',(first['n'],)).fetchone()
                m.good((json.loads(row[0]) if row else {})=={k:a[k] for k in ops.KEYS if k in a},'请求号与原项目操作冲突')
            if first:m.good(first['materials']==a.get('materials','') and first['mode']==a.get('mode','auto' if a.get('job') else 'manual'),'请求号与旧材料或模式冲突')
        output['delivery']=visible(last(c,t['id']))
    if name=='task_update':
        t=output['task']
        if prior and prior['status'] in ('waiting','running','manual'):
            s={'cancel':'cancelled','transfer':'transferred','accept':'manual','finish':'done'}.get(a['action'],'manual')
            c.execute('UPDATE deliveries SET status=?,ended=? WHERE n=?',(s,m.now() if s!='manual' else None,prior['n']))
            if a['action']=='accept':
                c.execute('UPDATE deliveries SET started=? WHERE n=?',(m.now(),prior['n']))
            elif a['action']=='finish':
                c.execute('UPDATE deliveries SET result=?,evidence=? WHERE n=?',(a['note'],a['evidence'],prior['n']))
        if a['action']=='finish':
            review.finish(c,t['id'],items=a.get('items',''))
        if a['action']=='transfer':
            if prior and a.get('mode',prior['mode'])=='auto' and not set(ops.KEYS).intersection(a):
                prev=c.execute('SELECT spec,gid FROM jobs3 WHERE n=?',(prior['n'],)).fetchone()
                if prev:
                    g,_=ops.get(m,c,t['project'],actor)
                    m.good(g['gid']==prev['gid'],'项目授权已变化，请重新派单')
                    a={**json.loads(prev['spec']),**a}
            queue(m,c,t,a,actor,prior)
        output['delivery']=visible(last(c,t['id']))
    return output
def wake(m,path,force=False):
    if path!=m.DB or not (ROOT/'worker.py').is_file():return
    try:
        with m.connect(path) as c:
            s=status(m,c)
            if s['online'] or s['paused'] or (not s['queue'] and not force):return
        proc=sp.Popen([str(peers.console()),'-I','-B','-X','utf8',str(ROOT/'worker.py')],cwd=ROOT,
         stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL,close_fds=True,creationflags=sp.CREATE_NO_WINDOW|sp.CREATE_NEW_PROCESS_GROUP)
        import threading
        threading.Thread(target=proc.wait,daemon=True).start()
    except (OSError,m.sqlite3.Error):return
def wait(m,path,a,progress=None,actor="user"):
    deadline=time.monotonic()+a.get('seconds',20)
    seen=None
    while True:
        with m.connect(path) as c:
            peers.check_active(c,actor,{})
            t=m.task(c,a['id'])
            d=last(c,a['id'])
            s=status(m,c)
            scope=review.scope(c,t['id']) or {}
        pending=bool(d and d['status'] in ('waiting','running') and t['state'] in m.OPEN)
        if progress and t['version']!=seen:
            progress(t)
            seen=t['version']
        if not pending or s['paused'] or time.monotonic()>=deadline:
            return dict(review_state=scope.get('verdict'),round=scope.get('latest'),id=t['id'],state=t['state'],owner=t['owner'],version=t['version'],pct=t['pct'],note=t['note'],next_step=t['next_step'],
                        pending=pending and not s['paused'],paused=s['paused'],online=s['online'],
                        result=(d or {}).get('result') or (t['note'] if t['state']=='done' else ''),evidence=t['evidence'],delivery=(d or {}).get('status'))
        if not s['online']:wake(m,path)
        time.sleep(min(1.4,max(.05,deadline-time.monotonic())))
def invoke(m,actor,name,a,path,guard=None):
    if name=='task_wait':return wait(m,path,a,actor=actor)
    if name=='task_create':
        with m.connect(path,True) as c:
            peers.check_active(c,actor,a)
            found=review.existing(m,c,actor,a)
            if found:
                return dict(**found,delivery=visible(last(c,found['task']['id'])))
    peers.check_delivery(m,path,actor,name,a)
    with m.connect(path,not m.TOOLS[name]['annotations']['readOnlyHint']) as c:
        peers.check_active(c,actor,a)
        if guard:guard(c)
        out=call_locked(m,c,actor,name,a)
    if (out.get('delivery') or {}).get('status')=='waiting':wake(m,path)
    return out
