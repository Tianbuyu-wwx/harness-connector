# SPDX-License-Identifier: GPL-3.0-only
"""Build and commit a local merge from the exact approved paths. No model or filesystem writes."""
import json
from pathlib import Path
import copies, relocate as r, root_find, line_merge
from project_ops import check
m,ops=r.m,r.ops

def available(row):
    return bool(row['identity'] and row['fp'] and not row['missing'] and (not row['issue'] or row['conflicts']))

def validate(c,p,files,get=False):
    """Check every contributor again under the write transaction, including the non-target copies."""
    versions={};seen=[];total=0
    for name,folder,identity,fp in p['inputs']:
        path=Path(folder)
        check(path.is_absolute() and path.resolve(strict=True)==path and identity and r.folder_id(path)==identity,r.STALE)
        check(not any(path.is_relative_to(x) or x.is_relative_to(path) for x in seen),'参与合并的目录不能相同或相互包含。')
        seen.append(path)
        if path!=Path(p['old_root']):
            r._check_target(c,p['key'],p['old_root'],folder,identity,p['source_id'])
        check(root_find._safe_start(path,root_find._fixed(),None),r.STALE)
        pairs=copies.fingerprint(folder,files)
        size=sum(len(x or b'') for _,x in pairs);total+=size
        check(size<=ops.MAX_TOTAL and total<=16*1024*1024,'比较的文件过多。请分批勾选来源。')
        check(copies.digest(pairs)==fp and r.folder_id(path)==identity,r.STALE)
        if get:versions[name]=dict(pairs)
    return versions

def previous(c,g):
    # Only store hashes and the pointer to a retained authorized base, never extra project text.
    row=c.execute("""SELECT info FROM audit3 WHERE gid=? AND action IN ('moved_from','keep_copy')
        AND json_valid(info) AND json_type(info,'$.merge')='object' ORDER BY rowid DESC LIMIT 1""",(g['gid'],)).fetchone()
    if not row:return {},{}
    record=json.loads(row[0])['merge']
    # Honor a later tested repair as the accepted result. Failed attempts have no history row.
    for path,updated in c.execute('''SELECT h.path,h.updated FROM history3 h
        JOIN audit3 a ON h.gid=a.gid AND a.action='contract_fix' AND json_valid(a.info)
        AND json_extract(a.info,'$.task')=h.task WHERE h.gid=? ORDER BY h.seq''',(g['gid'],)):
        record['output'][path]=ops.sha(updated)
    if record['base']==g['gid']:return record,{}
    prior=c.execute("""SELECT f.path,f.original FROM files3 f JOIN grants3 g USING(gid)
         WHERE g.gid=? AND g.project=? AND g.invalid=1 AND f.editable=1""",(record['base'],g['project']))
    return record,dict(prior)

def prepare(db,snapshot,index,sources=None):
    rows=snapshot['rows']
    check(type(index)==int and 0<=index<len(rows),r.STALE)
    if sources is None:sources=[j for j,x in enumerate(rows) if j!=index and available(x)]
    sources=tuple(sources)
    check(all(type(j)==int and 0<=j<len(rows) and j!=index for j in sources) and len(set(sources))==len(sources),r.STALE)
    check(len(sources)<12,'一次最多合并 12 个目录，请减少勾选。')
    target=rows[index]
    check(all(available(rows[j]) for j in (index,*sources)),'请先处理文件缺失或目录异常，再合并。')
    key=snapshot['key']
    p=r.plan(db,key,root=target['root'],roots=snapshot['roots'],copy_mode=True,merge_mode=True)
    check(not p['issue'],p['issue'])
    check(not p['busy'],r.BUSY)
    check(p['sig']==snapshot['signature'] and p['source_id']==rows[0]['identity'] and
          copies.digest(p['source_snapshot'])==rows[0]['fp'] and p['root']==target['root'],r.STALE)
    p['inputs']=[('target' if j==index else 'c'+str(j),rows[j]['root'],rows[j]['identity'],rows[j]['fp']) for j in (index,*sources)]
    with m.connect(db) as c:
        g,rev,files=r.active(c,key)
        check(r.signature(g,rev,files)==p['sig'],r.STALE)
        data=validate(c,p,files,True)
        prior,ancestor=previous(c,g)
    names={name:folder for name,folder,_,_ in p['inputs']}
    names['pending']='待审工作副本'
    p['versions']=dict(data,pending={f['path']:f['current'] for f in files})
    paths=[f['path'] for f in files]
    moves={k:k for k in paths}
    p.update(snapshot=snapshot,index=index,sources=sources,blocks={},conflicts=[],automatic=0,names=names,
             moves=moves,updated=r.commands_for(p['commands'],moves),readonly=[],skipped=[],bases={})
    hashes={folder:dict(fp) for _,folder,_,fp in p['inputs']}
    last=prior.get('hashes',{})
    history=bool(ancestor and any(folder in last for name,folder,_,_ in p['inputs']))
    # A previously accepted but untouched source must not undo a resolved choice on the next merge.
    p['record']=dict(base=prior['base'] if history else p['gid'],hashes=hashes)
    for f in files:
        k=f['path'];old=f['original'];cur=f['current'];dst=data['target'][k];model=None
        if not f['editable']:
            check(old==cur and dst is not None,'只读文件有待审内容，不能合并。')
            if any(d[k]!=dst for d in data.values()):p['readonly'].append(k)
            val=dst
        elif old is None:
            check(all(v[k] is None for v in data.values()),r.STALE)
            val=cur
        else:
            base=ancestor.get(k) if history else None
            if base is None:base=old
            p['bases'][k]=base
            candidates={'target':dst}
            accepted=prior.get('output',{}).get(k)
            def seen(name):
                path=names[name]
                return history and (last.get(path,{}).get(k)==hashes[path][k] or accepted==hashes[path][k])
            # A reviewed result includes previous conflict decisions. An old replica can
            # be a new destination without becoming an instruction to reverse them.
            if history and accepted==ops.sha(cur) and all(seen(name) for name in data):
                if dst!=cur:p['skipped'].append(('target',k))
                p['blocks'][k]=(f['editable'],dst,cur,None)
                continue
            if history and accepted==ops.sha(cur) and seen('target') and dst!=cur:
                p['skipped'].append(('target',k))
                candidates['target']=cur
            if cur!=old:candidates['pending']=cur
            elif history and old!=dst and accepted==ops.sha(cur) and not p['keep'] and 0 in sources:
                candidates['confirmed']=cur
                names['confirmed']='上次合并结果'
            for name,d in data.items():
                if name=='target':continue
                if seen(name) and d[k]!=dst:
                    p['skipped'].append((name,k));continue
                candidates[name]=d[k]
            if history and len(candidates)==1+(cur!=old) and p['keep']:
                base=old;p['bases'][k]=base
            if all(v==base for v in candidates.values()):
                val=candidates['target']
            else:
                try:
                    model=line_merge.plan(base,candidates)
                    if candidates['target']!=dst:
                        model['_bom']=dst.startswith(b'\xef\xbb\xbf')
                        if b'\n' in dst:model['_crlf']=b'\r\n' in dst
                except ValueError as e:raise ValueError(Path(k).name+' · '+str(e)) from e
                p['automatic']+=model['automatic'];val=None
                for h in model['conflicts']:p['conflicts'].append((k,h))
        p['blocks'][k]=(f['editable'],dst,val,model)
    check(any(f['editable'] for f in files),'没有授权修改的文件。')
    return p

def resolve(p,choices):
    required={(k,h['id']) for k,h in p['conflicts']}
    check(type(choices)==dict and all(type(x)==tuple and len(x)==2 and type(x[0])==str
        and type(x[1])==int and type(v)==str for x,v in choices.items()) and set(choices)==required,'请逐处选择要保留的代码。')
    items=[];count=0;record=dict(p['record']);record['choices']=[]
    for k,h in p['conflicts']:
        who=choices[k,h['id']]
        check(any(who in o['sources'] for o in h['options']),'所选来源与冲突不匹配。')
        record['choices'].append([k,h['start'],h['end'],p['names'][who]])
    for k,(edit,raw,val,model) in p['blocks'].items():
        if model is not None:val=line_merge.render(model,{h['id']:choices[k,h['id']] for h in model['conflicts']})
        ops.safe_bytes(val)
        check(edit or val==raw,'不能把副本改动带入只读文件。')
        count+=int(raw!=val)
        items.append((k,edit,raw,val))
    check(sum(len(i[3]) for i in items)<=ops.MAX_TOTAL,'文件总量超过 4 MiB。')
    record['output']={i[0]:ops.sha(i[3]) for i in items}
    record['automatic']=p['automatic']
    return dict(p,items=items,pending=count,record=record)

def recheck(db,p,choices):
    fresh=prepare(db,p['snapshot'],p['index'],p['sources'])
    check(all(fresh[k]==p[k] for k in ('inputs','sig','source_snapshot','conflicts','record','bases','root','old_root','updated')),r.STALE)
    return resolve(fresh,choices)

def apply(db,p,choices,command='',end=''):
    check(type(choices) is dict,'请确认冲突选择。')
    chosen=dict(choices)
    q=resolve(p,chosen)
    return r.apply(db,q,command,end,_merge=(p,chosen))
