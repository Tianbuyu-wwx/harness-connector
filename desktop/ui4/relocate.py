# SPDX-License-Identifier: GPL-3.0-only
"""Local project relocation. Only called by the desktop UI. No new MCP operations."""
from pathlib import Path
import hashlib, json, os, secrets, re, time
import center as m
import dispatch
import project_ops as ops
from project_ops import check

STALE='文件、授权或副本已变化，请重新检测。'
BUSY='项目仍有任务在排队或运行。请等本轮结束再确认。'
def active(c,key):
    g,role=ops.get(m,c,key,'user')
    card=m.project(c,key)
    files=m.many(c,'SELECT path,original,current,editable FROM files3 WHERE gid=? ORDER BY path',g['gid'])
    return dict(g),card['rev'],files

def signature(g,rev,files):
    # A publish replaces original without touching the grant sequence.
    return (tuple(sorted(g.items())),rev,tuple((f['path'],f['editable'],ops.sha(f['current']),
              None if f['original'] is None else ops.sha(f['original'])) for f in files))

def folder_id(folder):
    try:
        s=Path(folder).stat()
        return [str(s.st_dev),str(s.st_ino)] if s.st_ino else None
    except OSError:return None

def _hint_file(db):
    return Path(db).with_suffix('.folder-ids.json')
def _hints(db):
    try:
        p=_hint_file(db)
        if not p.is_file() or p.stat().st_size>262144 or p.resolve()!=p:return {}
        data=json.loads(p.read_bytes())
        return data if type(data)==dict else {}
    except (OSError,ValueError):return {}
def _remember(db,pairs):
    # This local hint only ranks suggestions. It never substitutes for file verification.
    import tempfile
    dest=_hint_file(db)
    cache=_hints(db)
    if not pairs or all(cache.get(k)==v for k,v in pairs.items()):return
    try:
        if dest.resolve()!=dest:return
        with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f:
            f.write(json.dumps(dict(list({**cache,**pairs}.items())[-256:])).encode())
        os.replace(f.name,dest)
    except OSError:pass

def _check_target(c,key,old,dest,identity,source=None):
    import path_match
    old=Path(old);dest=Path(dest)
    if source is not None:
        check(folder_id(old)==source and old.is_dir() and old.resolve(strict=True)==old,STALE)
        check(not old.is_relative_to(dest) and not dest.is_relative_to(old),'项目和它的子目录不能互相接管。')
    else:check(not os.path.lexists(old),'原目录再次出现，请重新核对项目位置。')
    check(dest.is_absolute() and dest!=old and dest!=Path(dest.anchor) and dest.drive.endswith(':')
          and dest.resolve(strict=True)==dest and dest.is_dir() and len(str(dest))<=500,
          '请选择本机的普通项目目录。')
    for node in (dest,*dest.parents):
        if node.parent!=node:check(path_match._ordinary(node.lstat()),'目录包含链接或不可访问的层级。')
    check(identity and folder_id(dest)==identity,STALE)
    for row in c.execute("SELECT project,root FROM projects WHERE project<>? AND archived=0 AND root<>''",(key,)):
        check(Path(row[1])!=dest,'此目录已登记为项目 '+row[0]+'，请核对项目归属。')

def _relocate_card(c,card,dest):
    old=Path(card['root'])
    def replace_path(value):
        try:rel=Path(value).relative_to(old)
        except ValueError:return value
        if '..' in rel.parts:return value
        path=Path(dest)/rel
        return path.as_posix() if '/' in value and '\\' not in value else str(path)
    args=dict(project=card['project'],rev=card['rev'],root=dest,title=card['title'],brief=card['brief'])
    if card['wiki']:args['wiki']=replace_path(card['wiki'])
    if card['refs']:
        args['refs']=''.join(replace_path(x.rstrip('\r\n'))+x[len(x.rstrip('\r\n')):] for x in card['refs'].splitlines(keepends=True))
    check(len(args.get('wiki',''))<=500 and len(args.get('refs',''))<=1800,'项目引用路径过长，请先缩短目标目录。')
    return m.apply(c,'user','project_save',args)['rev']

def _choose(db,g,files,root,roots,copies=False):
    import root_find
    old=g['root']
    identity=_hints(db).get(g['gid'])
    results=root_find.discover(Path(old),files,roots=roots,identity=identity,manual=root,**({'copies':True} if copies else {}))
    entries=results['candidates']
    if root is not None:
        selected=next((v for v in entries if Path(v['root'])==Path(root)),None)
    else:selected=next((v for v in entries if v['auto']),None)
    return dict(candidates=entries,scanned=results['scanned'],truncated=results['truncated'],
            selected=selected,identity=folder_id(selected['root']) if selected else None)


def missing(db,project='',parents=None,connection=None):
    """Check named files only. No recursion or file reads during idle monitoring."""
    from contextlib import nullcontext
    with (nullcontext(connection) if connection is not None else m.connect(db)) as c:
        rows=c.execute("""SELECT g.project,g.root,f.path,f.original IS NULL,g.gid FROM grants3 g
            JOIN files3 f USING(gid) JOIN projects p ON g.project=p.project
            WHERE p.archived=0 AND g.invalid=0 AND g.until_ts>? AND p.root=g.root AND (?='' OR g.project=?)
            ORDER BY g.project,f.path""",(time.time(),project,project)).fetchall()
    out={}
    seen=set();remember={}
    for key,folder,name,adding,gid in rows:
        if isinstance(parents,dict) and gid not in parents and gid not in seen:
            seen.add(gid)
            identity=folder_id(folder)
            if identity:
                remember[gid]=identity;parents[gid]=identity
        f=Path(folder)/name
        try:
            moved=(not f.parent.is_dir() or f.exists()) if adding else not f.is_file()
        except OSError:moved=True
        if moved:out.setdefault(key,[]).append(name)
    if remember:_remember(db,remember)
    return out

def commands_for(commands,moves):
    """Replace full argument paths and Python test selectors. Never reparse a shell string."""
    index={k.casefold():v for k,v in moves.items() if k!=v}
    as_mod={k[:-3].replace('/','.'):v[:-3].replace('/','.') for k,v in moves.items()
            if k.endswith('.py') and v.endswith('.py') and k!=v}
    directories={}
    for old,new in moves.items():
        for parent in Path(old).parents:
            if not parent.parts:continue
            suffix=Path(old).relative_to(parent)
            target=Path(new).parent
            for part in reversed(suffix.parts[:-1]):
                if target.name.casefold()!=part.casefold():
                    target=None;break
                target=target.parent
            directories.setdefault(parent.as_posix().casefold(),set()).add(target.as_posix() if target else None)
    def rewrite(arg,module,folder=False):
        option,eq,value=arg.partition('=') if arg.startswith('-') else ('','','')
        if not eq:option='';value=arg
        name,sep,selector=value.partition('::')
        normal=name.replace('\\','/')
        if normal.startswith('./'):normal=normal[2:]
        new=index.get(normal.casefold())
        if new is None and folder:
            current=normal.rstrip('/').casefold()
            choices=directories.get(current,set())
            if choices:
                check(len(choices)==1 and None not in choices,'测试目录 '+name+' 已拆分，无法自动更新命令。请核对测试范围。')
                dest=next(iter(choices))
                if current!=dest.casefold():new=dest+('/' if normal.endswith('/') else '')
        if new is None and module:
            for mod,to in sorted(as_mod.items(),key=lambda z:-len(z[0])):
                if name==mod or name.startswith(mod+'.'):
                    new=to+name[len(mod):];break
        if not new:return arg
        result=option+eq+new+sep+selector
        check(len(result)<=256 and not new.startswith('-'),'命令参数过长或目标名称不安全，请在项目权限中核对。')
        return result
    result={}
    for label,args in commands.items():
        if args[0]=='-m':
            module=args[1];out=args[:2]
            for i,arg in enumerate(args[2:],2):
                folder=module in ('pytest','compileall') or (module=='unittest' and 'discover' in args and
                    (args[i-1] in ('-s','--start-directory','-t','--top-level-directory','discover') or
                     arg.startswith(('--start-directory=','--top-level-directory='))))
                out.append(rewrite(arg,module=='unittest',folder) if module!='timeit' else arg)
        else:
            out=[moves.get(args[0],args[0])]+[rewrite(arg,False) for arg in args[1:]]
            check(out[0] in moves.values() and out[0].endswith('.py') and not out[0].startswith('-'),'测试入口与授权文件不一致。')
        result[label]=out
    return result

def _busy(c,key):
    return bool(c.execute("""SELECT 1 FROM deliveries d JOIN tasks t USING(id)
        WHERE t.project=? AND d.status IN ('running','waiting') LIMIT 1""",(key,)).fetchone())

def read_disk(root,src,dst,added):
    check(Path(src).suffix.lower()==Path(dst).suffix.lower(),'文件类型已改变，需重新核对授权。')
    if src!=dst:
        check(not os.path.lexists(Path(root)/src),STALE)
    _,raw=ops.on_disk(root,dst,added)
    if added:check(raw is None,'新建目标已有文件，已停止迁移。')
    return raw

def plan(db,key,picks=None,*,root=None,roots=None,copy_mode=False,merge_mode=False):
    import path_match
    picks=picks or {}
    with m.connect(db) as c:
        g,rev,files=active(c,key)
        count=c.execute('SELECT count(*) FROM tasks WHERE project=?',(key,)).fetchone()[0]
        busy=_busy(c,key)
        paused=c.execute('SELECT paused FROM control WHERE single=1').fetchone()[0]
        prior=g['gid'];seen=set();last=None
        while prior and prior not in seen:
            seen.add(prior)
            last=c.execute("""SELECT json_extract(j.spec,'$.command'),d.owner FROM jobs3 j JOIN deliveries d USING(n)
                WHERE j.gid=? AND d.status='done' AND json_extract(j.receipt,'$.run.exit')=0 ORDER BY j.n DESC LIMIT 1""",(prior,)).fetchone()
            if last:break
            link=c.execute("SELECT json_extract(info,'$.old') FROM audit3 WHERE action='moved_from' AND gid=? ORDER BY rowid DESC LIMIT 1",(prior,)).fetchone()
            prior=link[0] if link else ''
    old_root=g['root'];folder=old_root;relocated=not Path(old_root).is_dir()
    search=dict(candidates=[],selected=None,truncated=False,identity=None,scanned=0)
    source_id=None;source_snapshot=None;keep=False
    if copy_mode:
        import copies
        check(root and not relocated,STALE)
        source_id=folder_id(old_root)
        check(source_id is not None,STALE)
        source_snapshot=copies.fingerprint(old_root,files)
        keep=Path(root)==Path(old_root)
        relocated=not keep
    elif root is not None:check(relocated,STALE)
    if relocated:
        if not copy_mode:check(not os.path.lexists(old_root),'原目录已被占用，不能直接迁移。')
        search=_choose(db,g,files,root,roots,copy_mode)
        if search['selected']:folder=search['selected']['root']
    unresolved=relocated and not search['selected']
    issue=''
    if unresolved:
        if root is not None:issue='所选目录与授权文件不符，请核对后重新选择。'
        elif search['candidates']:issue='请从候选目录中选择一个，再核对文件。'
        else:issue='没有找到可靠匹配，请选择项目文件夹。'
    if relocated and not unresolved:
        with m.connect(db) as c:_check_target(c,key,old_root,folder,search['identity'],source_id)
    if copy_mode and not unresolved:
        # Compare granted paths only. No guessing or reading other filenames in copies.
        import copies
        scan=dict(rows=[],scanned=0,truncated=False) if merge_mode else copies.scan_rows(folder,files)
    else:scan=path_match.scan(Path(folder),files) if not unresolved else dict(rows=[],scanned=0,truncated=False)
    if (relocated or copy_mode) and not unresolved:
        rows={r['path']:r for r in scan['rows']}
        scan['rows']=[rows.get(f['path'],dict(path=f['path'],target=f['path'],state='match',choices=[],
                       detail='项目内的相对位置未变。')) for f in files]
    by={r['path']:r for r in scan['rows']}
    commands=json.loads(g['commands']);rights=json.loads(g['rights'])
    ends=[end for end in m.ENDS if rights.get(end) in ('full','run')]
    if last and last[1] in ends:ends=[last[1]]+[k for k in ends if k!=last[1]]
    default=last[0] if last and last[0] in commands else 'verify' if 'verify' in commands else next(iter(commands)) if len(commands)==1 else ''
    if not ends or paused:default=''
    info=dict(copy_mode=copy_mode,source_id=source_id,source_snapshot=source_snapshot,keep=keep,
              key=key,root=folder,old_root=old_root,relocated=relocated,roots=roots,requested=root,
              lookup=search,rights=rights,task_count=count,file_count=len(files),gid=g['gid'],seq=g['seq'],rev=rev,rows=scan['rows'],scanned=scan['scanned'],
              truncated=scan['truncated'],sig=signature(g,rev,files),moves={},items=[],commands=commands,updated=commands,
              default=default,ends=ends,paused=paused,busy=busy,expires=g['until_ts'],options=json.loads(g['options']),
              pending=0,issue=issue,picks=dict(picks))
    if unresolved or merge_mode:return info
    if not by:
        info['issue']='未发现路径或原文变化。';return info
    used=set()
    for f in files:
        src=f['path'];old=f['original'];cur=f['current'];row=by.get(src)
        dst=src
        if row:
            row['editable']=f['editable'];row['kept']=old!=cur;row['adding']=old is None;row['before']=old;row['staged']=cur
            if row['state']=='missing' and picks.get(src):
                from pathlib import PurePosixPath
                path=ops.pathkey(picks[src])
                dest=PurePosixPath(path)
                check(not any(x.casefold() in path_match._SKIP for x in dest.parts[:-1]),'请从项目的源文件目录选择。')
                data,parent_ok=path_match._existing(Path(folder),path)
                if old is None:
                    check(data is None and parent_ok and dest.name==PurePosixPath(src).name,'请选择尚未占用的同名文件位置。')
                else:
                    check(data is not None and (data in (cur,old) or path_match._similarity(path_match._text(old),path_match._text(data))>=.68),'所选文件与原文差异过大。请先另存改动再核对文件。')
                row.update(state='chosen',target=path,detail='已手动定位')
            if (row['state']=='ambiguous' or len(row.get('choices',[]))>1) and picks.get(src) in row.get('choices',[]):
                row.update(state='chosen',target=picks[src],detail='已手动选择')
            if row['state'] not in ('match','changed','chosen') or not row['target']:
                if row['state']=='conflict' and row['target']:
                    row['base']=read_disk(folder,src,row['target'],old is None)
                info['issue']=row['detail'] if row['state']=='conflict' else (info['issue'] or '请先核对标记的文件。未确认前保留原副本。')
                continue
            dst=ops.pathkey(row['target'])
        try:
            check(dst.casefold() not in used,'两个文件指向同一位置。请核对目标文件。')
            used.add(dst.casefold())
            raw=read_disk(folder,src,dst,old is None)
            if not row:check(raw==old,STALE)
            if row:row['base']=raw
            if old is None or raw==old:merged=cur
            else:merged=path_match.merge(old,cur,raw)
            ops.safe_bytes(merged)
            if not f['editable']:check(merged==raw,'只读文件不能包含副本改动。')
            changed=(raw!=merged and (raw is not None or bool(merged)))
            info['pending']+=int(changed)
            if row:row.update(old=old,base=raw,merged=merged,pending=changed,different=old!=raw)
            info['items'].append((dst,f['editable'],raw,merged))
            info['moves'][src]=dst
        except (OSError,ValueError) as exc:
            if not row:raise ValueError(STALE) from exc
            row.update(state='conflict',detail=str(exc) if isinstance(exc,ValueError) else '文件暂时无法读取。')
            info['issue']='请处理冲突后重新检测。原副本未变。'
    if scan['truncated'] and any(row['state'] not in ('chosen','changed') for row in by.values()):info['issue']='扫描未完整覆盖，请手动确认候选位置。'
    if busy:info['issue']=BUSY
    if info['issue']:return info
    check(len(info['items'])==len(files)>0,STALE)
    for i in (2,3):check(sum(len(item[i] or b'') for item in info['items'])<=ops.MAX_TOTAL,'文件总量超过 4 MiB。')
    info['updated']=commands_for(commands,info['moves'])
    return info

def apply(db,preview,command='',end='',*,_merge=None):
    """Commit one displayed decision and its optional run together. Never retry model tasks."""
    key=preview['key']
    check(not preview['issue'] and preview['rows'],'当前不能确认迁移，请重新检测。')
    if _merge is not None:
        import multi_merge,copies
        fresh=multi_merge.recheck(db,*_merge)
    elif preview.get('copy_mode'):
        import copies
        fresh=plan(db,key,preview['picks'],root=preview['root'],roots=preview['roots'],copy_mode=True)
        check(all(fresh[x]==preview[x] for x in ('old_root','root','source_id','source_snapshot','keep'))
              and fresh['lookup']['identity']==preview['lookup']['identity'],STALE)
    elif preview['relocated']:
        check(not os.path.lexists(preview['old_root']),STALE)
        fresh=plan(db,key,preview['picks'],root=preview['requested'],roots=preview['roots'])
        check(fresh['relocated'] and fresh['root']==preview['root'] and
              fresh['lookup']['identity']==preview['lookup']['identity'],STALE)
    else:
        check(Path(preview['root']).is_dir(),STALE)
        fresh=plan(db,key,preview['picks'])
    check(not fresh['issue'] and all(fresh[k]==preview[k] for k in ('sig','moves','items','updated')),STALE)
    gid=secrets.token_hex(8);tid=None
    with m.connect(db,True) as c:
        g,rev,files=active(c,key)
        check(signature(g,rev,files)==fresh['sig'],STALE)
        check(not _busy(c,key),BUSY)
        target=fresh['root']
        if _merge is not None:multi_merge.validate(c,fresh,files)
        if fresh['copy_mode']:
            check(folder_id(g['root'])==fresh['source_id'] and copies.fingerprint(g['root'],files)==fresh['source_snapshot'],STALE)
        if fresh['relocated']:_check_target(c,key,g['root'],target,fresh['lookup']['identity'],fresh['source_id'])
        for f,(dst,edit,raw,merged) in zip(files,fresh['items']):
            check(raw==read_disk(target,f['path'],dst,f['original'] is None),STALE)
        if fresh['relocated']:
            rev=_relocate_card(c,m.project(c,key),target)
        check(g['until_ts']>time.time(),'授权已到期，请重新核对。')
        unchanged=_merge is None and fresh['keep'] and all(f['original']==item[2] and f['current']==item[3] for f,item in zip(files,fresh['items']))
        if unchanged:gid=g['gid']
        else:
            check(c.execute('UPDATE grants3 SET invalid=1 WHERE gid=? AND invalid=0',(g['gid'],)).rowcount==1,STALE)
            c.execute("""INSERT INTO grants3(gid,project,root,rights,commands,image,until_ts,invalid,seq,created,options)
                         VALUES(?,?,?,?,?,?,?,0,?,?,?)""",(gid,key,target,g['rights'],m.pack(fresh['updated']),
                         g['image'],g['until_ts'],g['seq']+1,m.now(),g['options']))
            c.executemany('INSERT INTO files3 VALUES(?,?,?,?,?)',[(gid,*item) for item in fresh['items']])
        if command:
            check(command in fresh['updated'] and end in fresh['ends'],'未授权的检查命令或执行端。')
            check(not c.execute('SELECT paused FROM control WHERE single=1').fetchone()[0],'接单已暂停，可选择只更新路径。')
            args=dict(project=key,rev=rev,to=end,request_id='relocate-'+(secrets.token_hex(8) if unchanged else gid),mode='auto',job='run',command=command,
                title='路径更新后复验 · '+command,goal='使用更新路径后的工作副本运行 '+command+'，核对保留的改动。',
                criteria='记录隔离检查的退出码、日志和副本版本。')
            if fresh['copy_mode']:
                args['title']=('当前版本复验' if fresh['keep'] else '切换副本后复验')+' · '+command
                args['goal']='核对已确认版本的工作副本并执行 '+command+'。'
            if _merge is not None:
                args['title']='多版本合并复验 · '+command
                args['goal']='运行 '+command+'，验证已选择的合并结果。'
            m.validate('task_create',args)
            result=dispatch.call_locked(m,c,'user','task_create',args)
            check(not result.get('reused') and result['delivery']['status']=='waiting',STALE)
            tid=result['task']['id']
        mapping={a:b for a,b in fresh['moves'].items() if a!=b}
        audit=dict(old=g['gid'],new=gid,paths=mapping,task=tid)
        if fresh['relocated']:
            _check_target(c,key,g['root'],target,fresh['lookup']['identity'],fresh['source_id'])
            if fresh['copy_mode']:audit['action']='switch_copy'
            audit.update(old_root=g['root'],new_root=target,rev=rev)
        if fresh['copy_mode'] and fresh['keep']:audit['action']='switch_copy'
        if _merge is not None:audit['merge']=fresh['record']
        link=m.pack(audit)
        if not unchanged:
            ops.record(c,g['gid'],'user','moved_to',link)
            ops.record(c,gid,'user','moved_from',link)
        else:ops.record(c,gid,'user','keep_copy',link)
        if fresh['copy_mode']:
            check(folder_id(g['root'])==fresh['source_id'] and copies.fingerprint(g['root'],files)==fresh['source_snapshot'],STALE)
            check(copies.fingerprint(target,files)==tuple((item[0],item[2]) for item in fresh['items']),STALE)
            if fresh['relocated']:check(folder_id(target)==fresh['lookup']['identity'],STALE)
            if _merge is not None:multi_merge.validate(c,fresh,files)
            check(g['until_ts']>time.time(),STALE)
    if fresh['relocated']:_remember(db,{gid:fresh['lookup']['identity']})
    if tid:dispatch.wake(m,db)
    return dict(task=tid,project=key,gid=gid,root=target,rev=rev,relocated=fresh['relocated'],copy_mode=fresh['copy_mode'],seq=g['seq']+int(not unchanged),moves=fresh['moves'],pending=fresh['pending'])

def successor(c,gid,path):
    """Follow local audit records without rewriting old receipts."""
    seen=set()
    while gid not in seen:
        seen.add(gid)
        r=c.execute("SELECT info FROM audit3 WHERE gid=? AND action='moved_to' ORDER BY rowid DESC LIMIT 1",(gid,)).fetchone()
        if not r:break
        data=json.loads(r[0]);gid=data['new'];path=data['paths'].get(path,path)
    return gid,path
