# SPDX-License-Identifier: GPL-3.0-only
"""A bounded local comparison of the named project files, never a new MCP operation."""
from pathlib import Path
import time,json,os,difflib
import center as m
import relocate as r
import path_match as pm
import project_ops as ops
import root_find
from project_ops import check

def fingerprint(root,files):
    out=[]
    for f in files:
        k=f['path']
        raw,present=pm._existing(Path(root),k)
        check(present and ((raw is None)==(f['original'] is None)), '文件缺失或目标已占用，请先定位文件。')
        out.append((k,raw))
    return tuple(out)

def scan_rows(root,files):
    rows=[]
    for f,(key,raw) in zip(files,fingerprint(root,files)):
        if raw!=f['original']:
            rows.append(pm._evaluate(f,key,raw,False))
    return dict(rows=rows,scanned=0,truncated=False)

def digest(pairs):
    return tuple((k,ops.sha(raw) if raw is not None else None) for k,raw in pairs)

def _stats(folder,files):
    values=[]
    for f in files:
        try:
            t=(Path(folder)/f['path']).stat()
            values.append((t.st_mtime_ns,t.st_size,t.st_ino))
        except OSError:values.append(None)
    return tuple(values)

def _history(c,key):
    rows=m.many(c,"""SELECT g.gid,g.root,g.seq,j.receipt,d.id,d.ended
        FROM grants3 g JOIN jobs3 j USING(gid) JOIN deliveries d USING(n)
        WHERE g.project=? AND d.status='done' AND json_extract(j.receipt,'$.verified_seq')=g.seq
        AND json_extract(j.receipt,'$.run.exit')=0 ORDER BY j.n DESC LIMIT 60""",key)
    found={}
    for row in rows:
        path=Path(row['root'])
        if path not in found:found[path]=row
    return found

def _probe(c,g,files,path,history,other):
    folder=Path(path)
    info=dict(root=str(folder),identity=r.folder_id(folder),current=folder==Path(g['root']),changed=0,missing=0,
              conflicts=0,issue='',checked='',status='未复验',activity='',detail='',keys=[],stamp=(),fp=(),mtime=0)
    try:
        if not info['current']:r._check_target(c,g['project'],g['root'],path,info['identity'],r.folder_id(g['root']))
        if folder in other:raise ValueError('这个目录已登记为其他项目。')
        if not root_find._safe_start(folder,root_find._fixed(),None):raise ValueError('目录不可用或包含链接。')
        pairs=[];total=0
        for f in files:
            k=f['path']
            raw,parent=pm._existing(folder,k)
            pairs.append((k,raw));total+=len(raw or b'')
            check(total<=ops.MAX_TOTAL,'项目文件超出比较上限。')
            if not parent or ((raw is None)!=(f['original'] is None)):
                info['missing']+=1;info['keys'].append(k);continue
            if raw!=f['original']:
                info['changed']+=1;info['keys'].append(k)
                try:pm.merge(f['original'],f['current'],raw)
                except ValueError:info['conflicts']+=1
        info['stamp']=_stats(folder,files)
        info['mtime']=max([x[0] for x in info['stamp'] if x]+[0])/1e9
        info['fp']=digest(pairs)
        prev=history.get(folder)
        if prev:
            old=m.many(c,'SELECT path,current FROM files3 WHERE gid=? ORDER BY path',prev['gid'])
            checked=digest((row['path'],row['current']) for row in old)
            info['checked']=prev['id']
            info['status']='磁盘版已通过' if info['fp']==checked else '内容已变化'
            if info['current'] and info['fp']==digest((f['path'],f['original']) for f in files) and checked==digest((f['path'],f['current']) for f in files) and info['fp']!=checked:info['status']='待审版已通过'
        if info['missing']:info['issue']='缺少已授权文件或有新建目标被占用。'
        elif info['conflicts']:info['issue']='两边改到了相同位置。请先处理冲突，再刷新对比。'
    except (ValueError,OSError) as exc:
        info['issue']=str(exc) if isinstance(exc,ValueError) else '此位置暂不可读。'
    return info

def recommend(rows,prior,evidence):
    """Use observed edits, then an unambiguous open location. Never use mtimes alone."""
    last={Path(i['root']):i for i in prior}
    edits=[];opened=[]
    for i in rows:
        prev=last.get(Path(i['root']))
        changed=bool(prev and prev['identity']==i['identity'] and i['fp'] and prev['fp'] and prev['fp']!=i['fp'] and not i['missing'])
        signal=evidence.get(i['root'],'');i['live']=signal
        i['observed']=time.monotonic() if changed else (prev.get('observed',0) if prev and prev['identity']==i['identity'] else 0)
        changed=bool(i['observed'] and time.monotonic()-i['observed']<900)
        if changed:edits.append(i)
        if signal:opened.append(i)
        i['activity']=' · '.join(s for s in (signal,'本次观察到文件改动' if changed else '') if s)
    if edits:
        newest=max(i['observed'] for i in edits)
        edits=[i for i in edits if newest-i['observed']<1]
    if len(edits)==1 and (not opened or edits[0] in opened) and not edits[0]['issue']:return edits[0]['root']
    if len(opened)==1 and not edits and not opened[0]['issue']:return opened[0]['root']
    return ''

def survey(db,key,*,roots=None,manual=None,prior=None,discover=True,observe=True):
    prior=prior or []
    with m.connect(db) as c:g,rev,files=r.active(c,key)
    old=Path(g['root'])
    check(old.is_dir(),'原目录已移动，请用「定位项目」找回目录。')
    idx={old:dict(root=str(old),detail='当前授权位置')}
    previous=[Path(x['root']) for x in prior if not x['current']]
    with m.connect(db) as c:
        history=[Path(v[0]) for v in c.execute('SELECT DISTINCT root FROM grants3 WHERE project=? ORDER BY rowid DESC LIMIT 12',(key,))]
    result=dict(candidates=[],scanned=0,truncated=False)
    if discover:
        result=root_find.discover(old,files,roots=roots,copies=True)
        for x in result['candidates']:idx[Path(x['root'])]=x
    for folder in ([Path(manual)] if manual else [])+previous+history:
        if folder in idx or len(idx)>=25:continue
        try:
            hits=root_find.discover(old,files,roots=roots,manual=folder,copies=True)['candidates']
            if hits:idx[folder]=hits[0]
        except (ValueError,OSError):continue
    if manual:check(Path(manual) in idx,'未找到相符的授权文件，请选择正确的项目根目录。')
    with m.connect(db) as c:
        fresh,rv,current=r.active(c,key)
        check(r.signature(g,rev,files)==r.signature(fresh,rv,current),r.STALE)
        tested=_history(c,key)
        last_merge=c.execute("""SELECT json_extract(info,'$.merge.hashes') FROM audit3
            WHERE gid=? AND action='moved_from' AND json_valid(info)
            ORDER BY rowid DESC LIMIT 1""",(g['gid'],)).fetchone()
        participants=json.loads(last_merge[0]) if last_merge and last_merge[0] else {}
        ack=c.execute("SELECT 1 FROM audit3 WHERE gid=? AND (action='keep_copy' OR (action='moved_from' AND json_valid(info) AND json_extract(info,'$.action')='switch_copy')) LIMIT 1",(g['gid'],)).fetchone()
        other={Path(k[0]) for k in c.execute("SELECT root FROM projects WHERE project<>? AND archived=0 AND root<>''",(key,))}
        rows=[]
        for folder,entry in idx.items():
            if folder!=old and (folder.is_relative_to(old) or old.is_relative_to(folder)):continue
            info=_probe(c,g,files,folder,tested,other)
            info['detail']=entry['detail'];rows.append(info)
    if manual:check(any(Path(i['root'])==Path(manual) for i in rows),'请选择独立于原目录的项目副本。')
    live={}
    if not observe:live={i['root']:i.get('live','') for i in prior}
    if observe and len(rows)>1:
        try:
            import activity
            live=activity.live([i['root'] for i in rows])
        except (OSError,ImportError,RuntimeError):pass
    # An approved write-back also changes file IDs and timestamps. Only the
    # exact disk baseline in the active grant is considered already handled.
    if participants:
        known={g['root']:dict(digest((f['path'],f['original']) for f in files))}
        for item in rows[1:]:
            path=item['root']
            if path in participants:known[path]=participants[path]
            if item['changed'] and dict(item['fp'])!=known.get(path):ack=None
        prior=[item for item in prior if item['root'] not in known or
               not any(now['root']==item['root'] and dict(now['fp'])==known[item['root']] for now in rows)]
    suggestion=recommend(rows,prior,live)
    if not suggestion and ack and not any(x['activity'] for x in rows) and not rows[0]['issue']:
        suggestion=rows[0]['root'];rows[0]['activity']='上次确认接入的目录'
    return dict(key=key,rows=rows,signature=r.signature(g,rev,files),root=g['root'],rev=rev,gid=g['gid'],seq=g['seq'],suggested=suggestion,
                hints=common_changes({'root':g['root']}),paths=[f['path'] for f in files],pending=sum(f['original']!=f['current'] for f in files),
                truncated=result['truncated'],scanned=result['scanned'],rights=json.loads(g['rights']),
                expires=g['until_ts'],commands=json.loads(g['commands']),roots=roots)

def read_pair(folder,files):
    out={}
    for f in files:
        key=f['path']
        try:out[key]=pm._existing(Path(folder),key)[0]
        except (OSError,ValueError):out[key]=None
    return out

def detail(db,snapshot,index,base_index):
    row=snapshot['rows'][index];key=snapshot['key']
    with m.connect(db) as c:
        g,rev,files=r.active(c,key)
        check((g['gid'],g['seq'],rev)==(snapshot['gid'],snapshot['seq'],snapshot['rev']),r.STALE)
    def get(v):
        check(v['fp'] and r.folder_id(v['root'])==v['identity'],'目录不可用，需要重新检测。')
        values=read_pair(v['root'],files)
        check(digest(values.items())==v['fp'],r.STALE)
        return values
    disk=get(row)
    old=get(snapshot['rows'][0])
    original={f['path']:f['original'] for f in files}
    staged={f['path']:f['current'] for f in files}
    other=get(snapshot['rows'][base_index]) if base_index>=0 else None
    plan=None;issue=row['issue']
    if not issue:
        try:
            plan=r.plan(db,key,root=row['root'],roots=snapshot['roots'],copy_mode=True)
            check(dict(plan['source_snapshot'])==old and {i[0]:i[2] for i in plan['items']}==disk,r.STALE)
            check(plan['source_id']==snapshot['rows'][0]['identity'],r.STALE)
            if plan['relocated']:check(plan['lookup']['identity']==row['identity'],r.STALE)
            issue=plan['issue']
        except (ValueError,OSError) as exc:
            plan=None;issue=str(exc) if isinstance(exc,ValueError) else r.STALE
    merged={};conflicts={}
    for f in files:
        k=f['path']
        try:merged[k]=pm.merge(f['original'],f['current'],disk[k])
        except ValueError as e:conflicts[k]=str(e)
    if other is None:other=original
    return dict(plan=plan,disk=disk,old=old,original=original,staged=staged,merged=merged,issue=issue,conflicts=conflicts,other=other)

def diff(a,b,left,right):
    if a==b:return '这两份内容一致。'
    src=(a or b'').decode('utf-8-sig').splitlines()
    dst=(b or b'').decode('utf-8-sig').splitlines()
    if src==dst:return '仅编码标记、换行格式或空文件状态不同。'
    if len(src)*len(dst)>8000000:return '文件较长，已保留全部内容。请在项目权限中核对。'
    patch=list(difflib.unified_diff(src,dst,fromfile=left,tofile=right,lineterm='',n=3))
    plus=sum(x.startswith('+') for x in patch[2:])
    minus=sum(x.startswith('-') for x in patch[2:])
    return f'新增 {plus} 行    删除 {minus} 行\n'+'\n'.join(patch)


def dirty(data):
    files=[{'path':p} for p in data['paths']]
    for i in data['rows']:
        if i['stamp'] and (r.folder_id(i['root'])!=i['identity'] or _stats(i['root'],files)!=i['stamp']):return True
    return False


def common_changes(data):
    """Check a few likely locations, with no file handles or recursive watches."""
    old=Path(data['root'])
    hints={old.parent}
    for root in root_find._fixed():
        hints.add(root/old.name)
        hints.add(root.joinpath(*old.parts[1:]))
    out={}
    for p in hints:
        try:
            item=p.lstat()
            if pm._ordinary(item):out[str(p)]=(item.st_ino,item.st_mtime_ns)
        except OSError:pass
    return out
