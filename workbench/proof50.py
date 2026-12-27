# SPDX-License-Identifier: MIT
"""Deterministic edits and test evidence. No imports of project code."""
import re,json
import project_ops as ops
from project_ops import check,sha

def manifest(files):
    return sha(json.dumps({k:sha(v) for k,v in files.items()},sort_keys=True).encode())

def edits(m,c,g,spec):
    check(spec['job']=='edit_run' and set(spec)<=set(('job','batch','command','minimum')), '联合修改需使用 edit_run 和已授权命令')
    try: items=json.loads(spec['batch'])
    except Exception:raise ValueError('修改组须为 JSON 数组')
    check(isinstance(items,list) and 1<=len(items)<=32,'每组需要 1 至 32 个文件')
    changed={}
    for x in items:
        check(isinstance(x,dict) and set(x)=={'file','sha256','before','after','start','lines'},'每项须有文件、指纹、行范围和前后文本')
        for key in ('file','sha256','before','after'):
            check(type(x[key]) is str and len(x[key])<=14000 and not re.search('[\ud800-\udfff]',x[key]),'无效或过长的文本')
        check(type(x['start']) is int and type(x['lines']) is int and 1<=x['start']<=100000 and 1<=x['lines']<=200,'核对行号与片段范围')
        k=ops.pathkey(x['file'])
        check(k not in changed,'同一文件请合成一项')
        row=c.execute('SELECT editable,current FROM files3 WHERE gid=? AND path=?',(g['gid'],k)).fetchone()
        check(row and row['editable'],'未授权编辑 '+k)
        raw=row['current']
        check(sha(raw)==x['sha256'],'文件已变化 '+k)
        changed[k]=(raw,ops.update_file(m,raw,x,x['before'],x['after']))
    return changed

def assess(out,minimum=1):
    log=out.get('output','').strip()
    count=0
    u=re.findall(r'(?m)^Ran (\d+) tests? in [\d.]+s\r?$',log)
    p=re.search(r'(?m)^=*\s*(\d+) passed in [\d.]+s\s*=*\Z',log)
    if len(u)==1 and re.search(r'(?m)^Ran \d+ tests? in [\d.]+s\s+OK\Z',log):count=int(u[0])
    elif not u and p:count=int(p[1])
    bad=bool(re.search(r'(?im)^(?:FAILED\b|ERROR[: ]|FAIL:|OK \(|.*\b(?:skipped|xfailed|xpassed|deselected|expected failures)\b)',log))
    complete=not out.get('truncated') and '… 已截断 …' not in log
    code=out.get('exit')
    valid=code==0 and complete and count>=minimum and not bad
    reason=('命令失败' if code else '日志不完整，请缩短输出' if not complete else '存在失败或跳过的用例' if bad else
            '未执行任何测试，请核对发现路径' if u==['0'] else '未识别到完整通过的测试，请运行 unittest 或 pytest' if not count else
            f'仅通过 {count} 项，要求至少 {minimum} 项' if not valid else f'{count} 项测试通过')
    return dict(executed=type(code)==int,exit_ok=code==0,count=count,minimum=minimum,passed=valid,reason=reason)

def evidence_ok(rc,files,g):
    run=rc.get('run',{})
    return (rc.get('verified_seq')==g['seq'] and rc.get('snapshot')==manifest(files)
            and run.get('exit')==0 and run.get('image')==g['image']
            and run.get('command') in json.loads(g['commands']) and json.loads(g['commands'])[run['command']]==run.get('argv')
            and (rc.get('proof') or {}).get('passed') is True)

def approval(c,g,files):
    """A newer failed rerun of this snapshot supersedes an older pass."""
    signature=manifest(files)
    for row in c.execute("""SELECT j.receipt,d.id,d.status FROM jobs3 j JOIN deliveries d USING(n)
        WHERE j.gid=? AND j.receipt IS NOT NULL AND (j.seq=? OR json_extract(j.receipt,'$.verified_seq')=?)
        ORDER BY d.n DESC""",(g['gid'],g['seq'],g['seq'])):
        rc=json.loads(row[0])
        if rc.get('snapshot')!=signature:continue
        if row[2]=='done' and evidence_ok(rc,files,g):
            return dict(id=row[1],proof=rc['proof'],cmd=rc['run']['command'])
        return None
