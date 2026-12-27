# SPDX-License-Identifier: GPL-3.0-only
"""Evidence-bound, desktop-only repair proposals. Commands and patch text never come from output."""
import re,json,time
from pathlib import Path,PurePosixPath
import center as m,project_ops as ops,relocate as r,dispatch,contracts
from project_ops import check

STALE='任务、代码、项目位置或权限已变化。请重新运行测试再诊断。'
def errors(text):
    frames=[];out=[]
    for line in text[-9600:].splitlines():
        if line.startswith('Traceback (most recent call last)'):frames=[]
        hit=re.match(r'^\s*File "([^"]+)", line (\d{1,8})',line)
        if hit:frames.append((hit[1].removeprefix('/tmp/job/').removeprefix('./'),int(hit[2])))
        hit=re.match(r'^([a-zA-Z][a-zA-Z0-9_.]*(?:Error|Exception))(?::\s*(.*))?$',line)
        if hit:out.append((hit[1],(hit[2] or '')[:500],frames[-12:]));frames=[]
    return out

def matches(x,err):
    kind,msg,frames=err
    if not frames or not any(f==x['file'] and x['line']<=n<=x['stop'] for f,n in frames):return False
    func=re.escape(x['name']);arg=re.escape(x['arg'])
    if x['kind']=='field':return kind=='KeyError' and msg==repr(x['arg'])
    if kind!='TypeError':return False
    if x['kind']=='unexpected':return bool(re.fullmatch(func+r"\(\) got an unexpected keyword argument '"+arg+r"'(?:\. Did you mean '[^']+'[?])?",msg))
    if x['kind']=='missing':return bool(re.fullmatch(func+r"\(\) missing 1 required (?:positional|keyword-only) argument: '"+arg+"'",msg))
    return False

def trace_info(text):
    events=errors(text)
    kind,msg,frames=events[-1] if events else ('','',[])
    location=(frames[-1][0]+'  ·  第 '+str(frames[-1][1])+' 行') if frames else ''
    notes={'AssertionError':'比较断言的实际值和预期值，再检查由哪个函数生成该结果。保留测试标准。',
           'TypeError':'按调用栈核对调用参数、类型和函数定义，检查参数名或默认值是否变更。',
           'KeyError':'检查上游返回字段与读取的键是否一致，确认缺失字段的含义。',
           'AttributeError':'核对对象的实际类型、方法名与导入来源。',
           'ImportError':'对照模块导出的名称和使用方的导入名称。',
           'ModuleNotFoundError':'确认测试所需模块已获授权，并核对测试入口与依赖。',
           'ValueError':'核对输入格式、解包数量和上游返回值。'}
    return dict(location=location,error=(kind+(': '+msg if msg else '')) or '日志中没有可核实的 Python 异常。',
                suggestion=notes.get(kind,'核对第一条失败信息和调用栈，检查输入、依赖与最近修改。'))

def protected(path,cmds):
    p=PurePosixPath(path.lower())
    return (any(x in ('tests','test','spec','specs') for x in p.parts) or p.name.startswith(('test_','conftest.'))
            or p.name.endswith(('_test.py','_spec.py')) or any(path==args[0] for args in cmds.values()))

def patch(files,edit):
    path,n,col,old,new=edit
    raw=files[path];lines=raw.decode('utf-8-sig').replace('\r\n','\n').splitlines(keepends=True)
    check(1<=n<=len(lines),STALE)
    line=lines[n-1].encode('utf8')
    check(col<=len(line) and line[col:].startswith(old.encode()),STALE)
    fixed=(line[:col]+new.encode()+line[col+len(old.encode()):]).decode('utf8')
    text=''.join(lines)
    for depth in range(6):
        lo=max(0,n-1-depth);hi=min(len(lines),n+depth)
        before=''.join(lines[lo:hi]);after=''.join(lines[lo:n-1]+[fixed]+lines[n:hi])
        if text.count(before)==1 and len(before)<=9500 and len(after)<=13000:break
    else:raise ValueError('同一段代码有多处匹配，请人工确认具体位置。')
    spec=dict(file=path,sha256=ops.sha(raw),before=before,after=after,start=lo+1,lines=hi-lo)
    result=ops.update_file(m,raw,spec,before,after)
    check(result.decode('utf-8-sig').replace('\r\n','\n')==''.join(lines[:n-1]+[fixed]+lines[n:]),STALE)
    check(sum(len(v) for v in files.values())-len(raw)+len(result)<=ops.MAX_TOTAL,'修复后超出项目授权容量。')
    return spec,result

def _source(c,tid):
    task=m.task(c,tid);d=dispatch.last(c,tid)
    check(d and d['status']=='blocked' and task['state']=='blocked',STALE)
    j=m.one(c,'SELECT * FROM jobs3 WHERE n=?',d['n'])
    rc=json.loads(j['receipt'] or '{}');run=rc.get('run') or {}
    spec=json.loads(j['spec'])
    check(spec.get('job')=='run' and rc.get('job')=='run' and type(run.get('exit')) is int and run['exit']!=0, '仅对已执行且未通过的合并复验提供精确修复。')
    g,rev,rows=r.active(c,task['project'])
    check(g['gid']==j['gid'] and g['seq']==rc.get('seq')==j['seq'] and rev==d['rev']==task['context_rev'],STALE)
    cmds=json.loads(g['commands']);cmd=spec['command']
    check(cmd in cmds and cmd==run.get('command') and cmds[cmd]==run.get('argv') and run.get('image')==g['image'],STALE)
    row=c.execute("SELECT info FROM audit3 WHERE gid=? AND action='moved_from' ORDER BY rowid DESC LIMIT 1",(g['gid'],)).fetchone()
    record=json.loads(row[0]).get('merge') if row else None
    check(record,'当前任务缺少可校验的合并基准，可检查原始日志。')
    data={x['path']:x['current'] for x in rows}
    check(record['output']=={k:ops.sha(v) for k,v in data.items()},STALE)
    base={k:v for k,v in c.execute("""SELECT f.path,f.original FROM files3 f JOIN grants3 g USING(gid)
        WHERE f.gid=? AND g.invalid=1 AND g.project=?""",(record['base'],task['project']))}
    check(set(base)==set(data),'合并基准不完整，需人工核对。')
    fp=(tid,task['version'],d['n'],j['receipt'],ops.sha((d['result'] or '').encode()),r.signature(g,rev,rows),r.folder_id(g['root']))
    return task,d,g,rows,data,base,cmds,cmd,fp

def _sealed(c,g,rows,fp):
    check(g['until_ts']>time.time() and fp[-1] and fp[-1]==r.folder_id(g['root']),STALE)
    check(not r._busy(c,g['project']),r.BUSY)
    check(not c.execute('SELECT paused FROM control WHERE single=1').fetchone()[0],'自动接单已暂停，请先恢复接单。')
    for f in rows:
        check(ops.on_disk(g['root'],f['path'],f['original'] is None)[1]==f['original'],'目标目录的文件已变化，请重新合并，避免覆盖外部修改。')

def follow(c,n):
    a=c.execute("SELECT id FROM tasks WHERE sender='user' AND request_id=?",('fix-delivery-'+str(n),)).fetchone()
    return a[0] if a else ''

def _build(c,tid,info):
    task,d,g,rows,data,base,cmds,cmd,fp=_source(c,tid)
    info.update(command=cmd,version=g['seq'],root=g['root'],original=tid)
    already=follow(c,d['n'])
    if already:info['follow']=already;return
    report=contracts.check(data,base)
    info['report']=report
    errs=errors(d['result'] or '')
    hits=[x for x in report['issues'] if x['edit'] and any(matches(x,e) for e in errs)]
    check(hits,'未找到同时符合实测异常和源码变化的唯一修复。')
    by_edit={x['edit']:x for x in hits}
    check(len(by_edit)==1 and all(any(matches(x,e) for x in hits) for e in errs),'本次存在多个独立失败，请逐项核对后再复验。')
    x=hits[0];info['issue']=x;edit=x['edit'];path=edit[0]
    check(not protected(path,cmds) and any(f['editable'] and f['path']==path for f in rows),'涉及只读文件或测试入口，仅给出建议，不修改测试。')
    allowed=[k for k,v in json.loads(g['rights']).items() if k in m.ENDS and v=='full']
    check(allowed,'没有同时获准编辑和运行的执行端。请核对当前项目权限。')
    end=next((v for v in (d['owner'],*m.ENDS) if v in allowed),None)
    spec,fixed=patch(data,edit)
    verify=contracts.check({**data,path:fixed},base)
    check(not verify['skipped'] and not verify['issues'],'候选改动仍有未解决的问题，请人工核对。')
    _sealed(c,g,rows,fp)
    info.update(plan=dict(fp=fp,command=cmd,argv=cmds[cmd],end=end,tid=tid,seq=g['seq'],gid=g['gid'],project=g['project'],
         rev=d['rev'],spec=spec,old=data[path],new=fixed,identity=fp[-1],issue=x))

def diagnose(db,tid):
    with m.connect(db) as c:
        d=dispatch.last(c,tid)
        info=dict(trace_info(d['result'] if d and d.get('result') else ''),plan=None,why='',follow='')
        try:
            if d and follow(c,d['n']):info['follow']=follow(c,d['n'])
            else:_build(c,tid,info)
        except (ValueError,OSError,KeyError,IndexError,TypeError) as e:
            info['why']=str(e)[:180] if isinstance(e,ValueError) else STALE
        return info

def apply(db,plan):
    # Recompute the candidate from authoritative files and immutable test evidence.
    with m.connect(db,True) as c:
        info={};_build(c,plan['tid'],info)
        check(info.get('plan')==plan,STALE)
        p=info['plan']
        task,d,g,rows,data,base,cmds,cmd,fp=_source(c,p['tid'])
        args=dict(project=p['project'],rev=p['rev'],to=p['end'],mode='auto',request_id='fix-delivery-'+str(d['n']),
                  title='修复并复验 · '+cmd,goal='按本机确认的精确差异修复 '+p['tid']+'，运行同一测试命令。',
                  criteria='测试通过后保留修复，原项目仍需审核写回。',job='edit_run',command=cmd,**p['spec'])
        m.validate('task_create',args)
        result=dispatch.call_locked(m,c,'user','task_create',args)
        check(not result.get('reused') and result['delivery']['status']=='waiting',STALE)
        tid=result['task']['id']
        ops.record(c,p['gid'],'user','contract_fix',m.pack(dict(source=p['tid'],task=tid,path=p['spec']['file'],before=p['spec']['sha256'],after=ops.sha(p['new']))))
        check(r.folder_id(g['root'])==fp[-1] and g['until_ts']>time.time(),STALE)
        for f in rows:check(ops.on_disk(g['root'],f['path'],f['original'] is None)[1]==f['original'],STALE)
    dispatch.wake(m,db)
    return tid
