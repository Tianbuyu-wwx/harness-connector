# SPDX-License-Identifier: MIT
"""Project goals, revisions, evidence-linked knowledge and local-only references."""
import json
from pathlib import Path
import secrets
import time
import storage


def install(m):
    gid=m.string(32)
    common=dict(project=m.KEY,goal_id=gid)
    m.TOOLS.update({
        'goal_get':m.spec('查看长期目标、各项依据和修订。',dict(**common,revision=m.number()),'project goal_id'),
        'goal_save':m.spec('登记目标 revision=0。修订、暂停、确认达成及放弃限本机用户。每行一项条件。',
            dict(**common,revision=m.number(0),title=m.string(140),criteria=m.string(1200),
                 rules=m.string(1200),state=m.choice(['active','paused','achieved','abandoned'])),
            'project revision title criteria',True),
        'project_resume':m.spec('只读接续。先核对限制、证据时效、任务及下一步，不启动执行。',
            dict(**common,**m.PAGE),'project'),
        'project_notes_list':m.spec('查项目记录及来源。',dict(**common,**m.PAGE),'project'),
        'project_note_propose':m.spec('提议记忆，待本机采纳，不会改变权限。',
            dict(**common,kind=m.choice(['fact','decision','constraint','failure','artifact','question']),
                 body=m.string(1500),source=m.string(300),id=m.ID,replaces=m.number()),
            'project kind body source',True),
    })


def lines(s):
    return list(dict.fromkeys(v.strip() for v in s.splitlines() if v.strip()))


def goal(m,c,key,gid):
    return m.one(c,'SELECT * FROM goals WHERE project=? AND gid=?',key,gid)


def requirements(m,c,t,s):
    if not s or not s['gid']:
        return t['criteria']
    old=json.loads(m.one(c,'SELECT snapshot FROM goal_history WHERE gid=? AND rev=?',
                         s['gid'],s['revision'])['snapshot'])
    return old['title']+'\n'+old['rules']+'\n'+t['criteria']


def summary(m,c,g):
    checks=lines(g['criteria'])
    approved={}
    blockers=[]
    rows=m.many(c,"""SELECT t.id,t.state,t.criteria,s.verdict,s.obsolete,s.latest,s.publication,
        s.resolved,t.context_rev,p.rev FROM scope s JOIN tasks t USING(id) JOIN projects p USING(project)
        WHERE s.gid=? AND s.revision=?""",g['gid'],g['rev'])
    for r in rows:
        linked=set(lines(r['criteria'])) & set(checks)
        if not linked or r['resolved'] or r['state']=='cancelled':
            continue
        if (r['verdict']=='approved' and not r['obsolete'] and r['context_rev']==r['rev']
                and r['publication'] not in ('pending','undone') and not expired(c,r['latest'])):
            for v in linked:
                approved[v]=r['id']
        else:
            blockers.append(r['id'])
    missing=[v for v in checks if v not in approved]
    return dict(**g,approved=approved,missing=missing,blockers=blockers,
                ready=not missing and not blockers,needs_review=g['state']=='achieved' and bool(missing or blockers))


def expired(c,n):
    row=c.execute("""SELECT g.invalid,g.until_ts,g.seq,j.seq,j.receipt FROM jobs3 j
                     JOIN grants3 g USING(gid) WHERE j.n=?""",(n,)).fetchone()
    if not row:
        return False
    rc=json.loads(row[4] or '{}')
    return bool(row[0] or row[1]<=time.time() or row[2]!=rc.get('verified_seq',
                  row[3]+int(bool(rc.get('candidate_sha256')))))


def save(m,c,actor,a):
    gid=a.get('goal_id') or ('G-'+secrets.token_hex(6))
    key=a['project']
    state=a.get('state','active')
    m.good(actor=='user' or (a['revision']==0 and state=='active' and 'goal_id' not in a),
           '修订或改变目标状态需由本机用户确认')
    m.good(1<=len(lines(a['criteria']))<=32,'需要 1 至 32 项条件')
    m.good(bool(a['revision'])==bool(a.get('goal_id')),'新目标不应指定编号，修订需要原编号')
    old=goal(m,c,key,gid) if a['revision'] else None
    m.good((old or {}).get('rev',0)==a['revision'],'目标已变化，请刷新')
    rules=a.get('rules','')
    altered=not old or (a['title'],a['criteria'],rules)!=(old['title'],old['criteria'],old['rules'])
    if state=='achieved':
        m.good(not altered and old['state']=='active' and summary(m,c,old)['ready'],'仍有未通过条件或未交付任务')
    if old:
        m.good(not altered or state=='active','修改条件后先保存为进行中')
        m.good(altered or state!=old['state'],'没有变化')
        m.good(not c.execute("""SELECT 1 FROM scope s JOIN deliveries d ON d.n=s.latest
            WHERE s.gid=? AND d.status='running'""",(gid,)).fetchone() or state=='paused',
            '有自动任务运行中，请先核对结果')
    rev=a['revision']+1
    c.execute("""INSERT INTO goals VALUES(?,?,?,?,?,?,?,?,?)
      ON CONFLICT(gid) DO UPDATE SET rev=excluded.rev,title=excluded.title,criteria=excluded.criteria,
      rules=excluded.rules,state=excluded.state,updated=excluded.updated,editor=excluded.editor""",
      (gid,key,rev,a['title'],a['criteria'],rules,state,m.now(),actor))
    if old and altered:
        c.execute("UPDATE scope SET obsolete='目标条件已变化',priority=0 WHERE gid=? AND obsolete=''",(gid,))
        c.execute("UPDATE notes SET status='stale' WHERE gid=? AND status='accepted'",(gid,))
    elif old:
        c.execute("UPDATE scope SET revision=? WHERE gid=? AND revision=?",(rev,gid,old['rev']))
    obj=goal(m,c,key,gid)
    c.execute("INSERT INTO goal_history VALUES(?,?,?)",(gid,rev,m.pack(obj)))
    return obj


def decide(m,c,key,k,decision):
    m.good(decision in ('accepted','rejected','withdrawn'),'操作无效')
    row=m.one(c,"SELECT * FROM notes WHERE project=? AND k=?",key,k)
    m.good(row['status'] in (('accepted','stale') if decision=='withdrawn' else ('candidate',)),
           '记录状态已变化')
    if decision=='accepted':
        m.good(not stale(c,row),'依据已变化，请重新核对后提议')
        if row['replaces']:
            m.good(c.execute("""UPDATE notes SET status='superseded' WHERE k=? AND project=?
                AND status IN ('stale','accepted')""",(row['replaces'],key)).rowcount==1,'被替代记录已变化')
    c.execute("UPDATE notes SET status=?,checked=?,checked_by='user' WHERE k=?",(decision,m.now(),k))


def stale(c,row):
    if row['revision'] != c.execute('SELECT rev FROM projects WHERE project=?',(row['project'],)).fetchone()[0]:
        return True
    if row['task']:
        obj=c.execute("""SELECT latest,obsolete,publication FROM scope WHERE id=?""",(row['task'],)).fetchone()
        if not obj or obj[0]!=row['round_n'] or obj[1] or obj[2]=='undone' or expired(c,obj[0]):
            return True
    if row['binding']:
        key,sha=row['binding'].split(':')
        return not c.execute("SELECT 1 FROM references_local WHERE k=? AND digest=? AND status='ok'",(key,sha)).fetchone()
    return False


def local_reference(m,c,key,path,confirm=False):
    """Only called from desktop. Never load paths from shared notes."""
    m.project(c,key)
    path=Path(path).absolute()
    m.good(path.suffix.lower()=='.md' and not str(path).startswith('\\\\'),'只选本地 Markdown')
    old=c.execute('SELECT * FROM references_local WHERE project=? AND path=?',(key,str(path))).fetchone()
    digest=''
    title=''
    try:
        m.good(path.resolve()==path and path.is_file() and path.stat().st_size<=4*1024*1024,'入口已变化或文件超过 4 MiB')
        digest=storage.digest(path)
        with path.open(encoding='utf-8-sig') as f:
            title=next((x.strip()[:150] for x in f if x.startswith('# ')),path.name)
        status='changed' if old and old['digest']!=digest and not confirm else 'ok'
    except PermissionError:
        status='denied'
    except (OSError,ValueError):
        status='unavailable'
    m.good(old or status=='ok','入口不可读，请检查路径、格式或磁盘状态')
    base=digest if status=='ok' else old['digest']
    c.execute("""INSERT INTO references_local(project,path,digest,checked,status) VALUES(?,?,?,?,?)
        ON CONFLICT(project,path) DO UPDATE SET digest=excluded.digest,checked=excluded.checked,
        status=excluded.status""",(key,str(path),base,m.now(),status))
    ref=m.one(c,'SELECT * FROM references_local WHERE project=? AND path=?',key,str(path))
    return dict(**ref,title=title,current=digest)


def handle(m,c,actor,name,a):
    key=a['project']
    p=m.project(c,key)
    gid=a.get('goal_id')
    if name=='goal_save':
        return save(m,c,actor,a)
    g=goal(m,c,key,gid) if gid else None
    if name=='goal_get':
        if 'revision' in a:
            return json.loads(m.one(c,'SELECT snapshot FROM goal_history WHERE gid=? AND rev=?',
                                     gid,a['revision'])['snapshot'])
        return summary(m,c,g)
    if name=='project_note_propose':
        t=m.task(c,a['id']) if a.get('id') else None
        m.good(not t or t['project']==key,'任务不属于此项目')
        n=m.one(c,'SELECT latest FROM scope WHERE id=?',t['id'])['latest'] if t else None
        if a.get('replaces'):
            m.one(c,'SELECT k FROM notes WHERE project=? AND k=?',key,a['replaces'])
        result=c.execute("""INSERT INTO notes(project,gid,kind,body,source,status,replaces,editor,stamp,
              revision,task,round_n,binding) VALUES(?,?,?,?,?,'candidate',?,?,?,?,?,?,?)""",
              (key,gid,a['kind'],a['body'],a['source'],a.get('replaces'),actor,m.now(),p['rev'],
               a.get('id'),n,a.get('binding') if actor=='user' else None))
        return dict(k=result.lastrowid,status='candidate')
    limit=a.get('limit',12)
    offset=a.get('offset',0)
    resume=name=='project_resume'
    notes=m.many(c,"""SELECT * FROM notes WHERE project=? AND (? IS NULL OR gid=? OR gid IS NULL)
        AND (?=0 OR status IN ('accepted','stale')) ORDER BY kind='constraint' DESC,k DESC LIMIT ? OFFSET ?""",
        key,gid,gid,int(resume),limit+1,offset)
    for row in notes:
        if row['status']=='accepted' and stale(c,row):
            row['status']='stale'
        row.pop('binding')
    output=dict(notes=notes[:limit],more_notes=len(notes)>limit)
    if resume:
        import inbox
        goals=m.many(c,"""SELECT * FROM goals WHERE project=? AND (? IS NULL OR gid=?)
            ORDER BY updated DESC,gid LIMIT ? OFFSET ?""",key,gid,gid,limit+1,offset)
        tasks=inbox.page(m,c,actor,dict(project=key,view='all',state='all',limit=limit,offset=offset,
                                       **({'goal_id':gid} if gid else {})))
        recent=tasks['tasks']
        current=[summary(m,c,x) for x in goals[:limit]]
        issues=[x for x in current if x['needs_review'] or x['missing']]
        next_step=(recent[0]['next_action'] if recent and recent[0]['priority']<6 else
                   '核对未满足条件及证据版本' if issues else '检查目标与交付记录')
        key_points=[p['title'],next_step]
        for item in current:
            key_points.append(item['title']+' · '+item['state']+' '+item['rules'])
        for item in notes[:limit]:
            if item['status']=='accepted':key_points.append(item['kind']+' · '+item['body'])
        for item in recent[:3]:
            key_points.append(item['id']+' '+item['label']+' '+item['title']+' '+item['next_step'])
        compact='\n'.join(key_points)
        output.update(summary=compact[:1200],truncated=len(compact)>1200,
                      instruction='执行前请展开完整约束，核对当前授权和在途任务。')
        output.update(project=key,rev=p['rev'],brief=p['brief'],goals=current,more_goals=len(goals)>limit,
                      tasks=recent,total=tasks['total'],next_step=next_step,observed_at=m.now())
    return output
