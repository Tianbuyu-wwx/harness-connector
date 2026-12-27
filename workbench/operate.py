# SPDX-License-Identifier: MIT
"""Worker-side project transaction. Model input is limited to the selected snippet."""
import json,sys,os
from project_ops import check,sha,record,excerpt,update_file,MAX_TOTAL
import box,proof50
def job(w,d,inputs):
    m=w.m
    with m.connect() as c:
        if not w.active(c,d):raise ValueError('权限、项目或版本已变化')
        j=m.one(c,'SELECT * FROM jobs3 WHERE n=?',d['n'])
        g=m.one(c,'SELECT * FROM grants3 WHERE gid=?',j['gid'])
        spec=json.loads(j['spec'])
        files={r['path']:r['current'] for r in c.execute('SELECT path,current FROM files3 WHERE gid=?',(g['gid'],))}
    kind=spec['job']
    seq=g['seq']
    key=spec.get('file')
    raw=files.get(key)
    receipt={'job':kind,'seq':seq,'file':key,'model':False}
    changes={}
    message=[]
    if 'batch' in spec:
        with m.connect() as c:changes=proof50.edits(m,c,g,spec)
        files.update({k:v[1] for k,v in changes.items()})
        check(sum(map(len,files.values()))<=MAX_TOTAL,'联合修改超出授权容量')
        receipt['group']={k:sha(v[1]) for k,v in changes.items()}
    if key:
        view=excerpt(m,raw,spec)
        receipt['input_sha256']=sha(raw)
        if 'after' not in spec:
            receipt['model']=True
            context=dict(title=inputs['title'],goal=inputs['goal'],criteria=inputs['criteria'],
                         file=key,first=view['start'],text=view['text'],materials=inputs['materials'],handoff=inputs.get('handoff'))
            if kind=='read':
                context['project']=inputs['project']['brief']
                result=w.runner(d,context,True)
                if result is not None:w.finish(d,result,receipt=receipt)
                return
            context['__project_edit']=True
            result=w.runner(d,context,True)
            if result is None:return
            if result['status']!='done':
                raise ValueError('目标端无法安全修改。'+result['summary'][:300])
            old,new=result['before'],result['after']
            message.append(result['summary'][:350])
        else:
            check(spec['sha256']==sha(raw),'原文指纹已变化')
            old,new=spec.get('before',''),spec['after']
        files[key]=update_file(m,raw,spec,old,new)
        check(sum(map(len,files.values()))<=MAX_TOTAL,'工作副本超过 4 MiB')
        receipt['candidate_sha256']=sha(files[key])
    def valid():
        with m.connect() as c:return bool(w.active(c,d))
    ok=True
    if 'run' in kind:
        if not w.milestone(d,'正在检查本机 Docker 环境。',50):return
        out=box.execute(g,files,spec['command'],valid,lambda msg,pct:w.milestone(d,msg,pct))
        receipt['run']={k:v for k,v in out.items() if k!='output'}
        ok=out['exit']==0
        proof=proof50.assess(out,spec.get('minimum',1))
        receipt.update(snapshot=proof50.manifest(files),proof=proof)
        if proof['passed']:receipt['verified_seq']=seq+int(bool(key))+len(changes)
        elif key or changes or 'minimum' in spec:ok=False
        if not proof['passed']:message.append('验收未通过 · '+proof['reason'])
        message.append(out['output'] or '命令未输出文本')
    if not w.milestone(d,'正在核对工作副本版本及执行结果。',85):return
    if key or changes:
        message.append('已更新共享工作副本，原工程未改动。' if ok else '命令未通过，候选修改未提交。')
    evidence='项目副本 v'+str(seq+(int(bool(key))+len(changes) if ok else 0))
    if 'run' in receipt:evidence+=f" | {spec['command']} exit={out['exit']} | {out['seconds']}s"
    if 'run' in receipt:
        runtime=out['docker']
        mode={'cold':'按需启动','reused':'本轮复用','shared':'共享实例','existing':'已运行'}[runtime['startup']]
        evidence+=f" | Docker {mode} {runtime['wait_s']}s"
    if key and ok:evidence+=' | '+key+' '+sha(files[key])[:16]
    result=dict(status='done' if ok else 'blocked',answer='\n'.join(message),evidence=evidence,next_step='' if ok else '核对命令输出后再修正。')
    w.finish(d,result,receipt=receipt,edit=([(g['gid'],k,*v) for k,v in changes.items()] if changes else (g['gid'],key,raw,files[key]) if key else None) if ok else None)
def commit(m,c,d,receipt,edit):
    for step,(gid,key,old,new) in enumerate(edit if isinstance(edit,list) else [edit] if edit else [],1):
        seq=receipt['seq']+step
        check(c.execute('UPDATE files3 SET current=? WHERE gid=? AND path=? AND current=?',(new,gid,key,old)).rowcount==1,'版本冲突')
        c.execute('UPDATE grants3 SET seq=? WHERE gid=?',(seq,gid))
        c.execute('INSERT INTO history3 VALUES (?,?,?,?,?,?,?,?)',(gid,seq,d['id'],d['owner'],key,old,new,m.now()))
        record(c,gid,d['owner'],'edit',d['id']+' '+key)
    c.execute('UPDATE jobs3 SET receipt=? WHERE n=?',(m.pack(receipt),d['n']))
