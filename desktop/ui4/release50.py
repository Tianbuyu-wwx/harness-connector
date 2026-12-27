# SPDX-License-Identifier: GPL-3.0-only
"""UI-only grouped publication. Intent survives interruption; the destination never trusts history paths."""
import review
import json,os,time,tempfile,sqlite3,uuid
from pathlib import Path
import center as m,project_ops as ops,relocate as r,proof50,dispatch
from project_ops import check,sha

def identity(g):
    root=Path(g['root'])
    check(root.is_dir() and root.resolve()==root and not ops.junction(root),'项目位置已变化')
    return r.folder_id(root)
def modified(rows):
    return [x for x in rows if x['current']!=(x['original'] or b'')]
def last(c,gid):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='releases50'").fetchone():return
    z=c.execute("SELECT * FROM releases50 WHERE gid=? AND state IN ('writing','undoing','done') ORDER BY rowid DESC LIMIT 1",(gid,)).fetchone()
    return dict(z) if z else None
def view(c,key):
    g,rev,rows=r.active(c,key)
    ident=identity(g)
    snap={x['path']:x['current'] for x in rows}
    cert=proof50.approval(c,g,snap)
    rec=last(c,g['gid'])
    recovery=rec and rec['state']!='done'
    undo=rec and not recovery and g['seq']==rec['seq'] and not modified(rows)
    return dict(key=key,g=g,rows=rows,rev=rev,ident=ident,cert=cert,
        seal=(r.signature(g,rev,rows),ident,cert,rec),rec=rec,mode='recover' if recovery else 'undo' if undo else 'publish')
def load(db,key):
    with m.connect(db) as c:return view(c,key)
def stage(db,plan,group,command,minimum,end):
    g=plan['g']
    args=dict(project=plan['key'],rev=plan['rev'],to=end,mode='auto',request_id='check50-'+uuid.uuid4().hex,
        title=('联合修改并验收' if group else '整组复验')+' · '+command,goal='核验完整工作副本 · '+command,
        criteria=f'同一版至少通过 {minimum} 项，无失败或跳过。交付另行核对。',job='edit_run' if group else 'run',
        command=command,minimum=minimum)
    if group:args['batch']=m.pack(group)
    m.validate('task_create',args)
    with m.connect(db,True) as c:
        assert_fresh(c,plan)
        check(plan['mode']!='recover','请先恢复中断的写回')
        check(not c.execute('SELECT paused FROM control WHERE single=1').fetchone()[0],'请先恢复接单')
        result=dispatch.call_locked(m,c,'user','task_create',args)
    dispatch.wake(m,db)
    return result['task']['id']

def assert_fresh(c,plan):
    key=plan['key']
    check(not r._busy(c,key),r.BUSY)
    check(plan['ident'] and plan['seal']==view(c,key)['seal'],r.STALE)
def disk(g,k):
    return ops.on_disk(g['root'],k,True)[1]
def exchange(g,k,a,b,store):
    p,raw=ops.on_disk(g['root'],k,True)
    check(raw==a,r.STALE+' '+k)
    if a==b:return
    if b is None:
        # Only newly-created files may be removed. Retain even these in the undo vault.
        vault=store/(uuid.uuid4().hex+'.saved')
        check(store.is_dir() and store.resolve()==store and not vault.exists(),r.STALE)
        os.rename(p,vault)
        check(vault.read_bytes()==a,'返回备份校验失败')
    else:
        ops.safe_bytes(b)
        with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as fp:
            fp.write(b);fp.flush();os.fsync(fp.fileno())
        tmp=Path(fp.name)
        try:
            check(disk(g,k)==a,r.STALE)
            if a is None:os.rename(tmp,p)
            else:os.replace(tmp,p)
        finally:
            if tmp.exists() and tmp.resolve()==tmp and tmp.read_bytes()==b:tmp.unlink()
    check(disk(g,k)==b,'落盘核验失败 '+k)

def _table(c):
    c.execute('CREATE TABLE IF NOT EXISTS releases50(id TEXT PRIMARY KEY,gid TEXT,seq INTEGER,folder TEXT,state TEXT,stamp TEXT,task TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS parts50(id TEXT,path TEXT,old BLOB,new BLOB,PRIMARY KEY(id,path))')
def entries(c,rec):
    return {x['path']:(x['old'],x['new']) for x in c.execute('SELECT * FROM parts50 WHERE id=? ORDER BY path',(rec['id'],))}
def _vault(db,idx):
    check(len(idx)==32 and all(v in '0123456789abcdef' for v in idx),'无效备份编号')
    home=db.parent/'originals'/'groups'/idx
    check(home.resolve()==home,'备份目录不可用')
    home.mkdir(parents=True,exist_ok=True)
    return home
def _path_guard(g,rec,rows,parts):
    check(g['seq']==rec['seq'] and json.loads(rec['folder'])==identity(g),'目录身份或工作副本已变化')
    writable={x['path']:x for x in rows if x['editable']}
    check(parts and all(k in writable and writable[k]['current']==v[1] for k,v in parts.items()),'文件清单或权限已变化')
    for x in rows:
        if x['path'] not in parts:check(disk(g,x['path'])==x['original'],r.STALE)
def _restore(db,key,idx):
    with m.connect(db,True) as c:
        g,rev,rows=r.active(c,key)
        rec=last(c,g['gid'])
        check(rec and rec['id']==idx and rec['state'] in ('writing','undoing') and not r._busy(c,key),r.STALE)
        parts=entries(c,rec);_path_guard(g,rec,rows,parts)
        undo=rec['state']=='undoing';home=_vault(db,idx)
        blocked=[]
        for k,(old,new) in reversed(list(parts.items())):
            desired=new if undo else old
            actual=disk(g,k)
            if actual not in (old,new):blocked.append(k);continue
            exchange(g,k,actual,desired,home)
        check(not blocked,'外部编辑已保护，请先核对 '+', '.join(blocked))
        c.execute('UPDATE releases50 SET state=? WHERE id=?',('done' if undo else 'reverted',idx))
        ops.record(c,g['gid'],'user','recover_group',idx)
def apply(db,plan):
    key=plan['key'];g=plan['g'];mode=plan['mode']
    if mode=='recover':
        _restore(db,key,plan['rec']['id']);return '已恢复中断前的文件'
    undo=mode=='undo'
    with m.connect(db,True) as c:
        assert_fresh(c,plan);_table(c)
        for x in plan['rows']:check(disk(g,x['path'])==x['original'],'目标文件已变化，请重新合并 '+x['path'])
        if undo:
            reviewed={x[0] for x in c.execute('SELECT id FROM published_tasks WHERE release=?',(plan['rec']['id'],))}
            reviewed.add(plan['rec']['task'])
            idx=plan['rec']['id']
            c.execute("UPDATE releases50 SET state='undoing' WHERE id=?",(idx,))
        else:
            changed=modified(plan['rows'])
            check(changed and plan['cert'] and all(x['editable'] for x in changed),'请先在当前版本通过完整测试')
            reviewed=review.require_approved(c,g,plan['cert'])
            idx=uuid.uuid4().hex
            c.executemany('INSERT INTO published_tasks VALUES(?,?)',[(idx,t) for t in reviewed])
            c.execute('INSERT INTO releases50 VALUES(?,?,?,?,?,?,?)',(idx,g['gid'],g['seq'],m.pack(plan['ident']),'writing',m.now(),plan['cert']['id']))
            c.executemany('INSERT INTO parts50 VALUES(?,?,?,?)',[(idx,x['path'],x['original'],x['current']) for x in changed])
    try:
        with m.connect(db,True) as c:
            check(not r._busy(c,key) and r.signature(*r.active(c,key))==plan['seal'][0],r.STALE)
            if not undo:
                cert=proof50.approval(c,g,{x['path']:x['current'] for x in plan['rows']})
                check(cert==plan['cert'] and review.require_approved(c,g,cert)==reviewed,r.STALE)
            rec=last(c,g['gid'])
            check(rec and rec['id']==idx and rec['state']==('undoing' if undo else 'writing'),r.STALE)
            parts=entries(c,rec)
            home=_vault(db,idx)
            _path_guard(g,rec,plan['rows'],parts)
            for pos,(k,(old,new)) in enumerate(parts.items()):
                if old is not None:
                    dest=home/(str(pos)+'.orig')
                    if not dest.exists():
                        with dest.open('xb') as f:f.write(old);f.flush();os.fsync(f.fileno())
                    check(dest.resolve()==dest and dest.read_bytes()==old,'原始备份损坏')
            for k,(old,new) in parts.items():
                check(g['until_ts']>time.time() and identity(g)==plan['ident'],r.STALE)
                source,target=(new,old) if undo else (old,new)
                exchange(g,k,source,target,home)
                c.execute('UPDATE files3 SET original=?,current=? WHERE gid=? AND path=?',(target,target or b'',g['gid'],k))
            saved={x['path']:x['original'] for x in plan['rows']}
            saved.update({k:v[int(not undo)] for k,v in parts.items()})
            check(all(disk(g,k)==v for k,v in saved.items()),'写回后内容与整组清单不一致')
            if undo:c.execute('UPDATE grants3 SET seq=seq+1 WHERE gid=?',(g['gid'],))
            c.execute('UPDATE releases50 SET state=? WHERE id=?',('undone' if undo else 'done',idx))
            review.publication(c,reviewed,'undone' if undo else 'published')
            ops.record(c,g['gid'],'user','undo_group' if undo else 'publish_group',idx)
    except BaseException:
        _restore(db,key,idx)
        raise
    return ('已撤回' if undo else '已写回')+str(len(parts))+' 个文件，全部逐字节复核一致'
