# SPDX-License-Identifier: MIT
"""Versioned task receipts, explicit review and idempotent coordination."""
import hashlib
import json
import time
import journal
import inbox
import project_ops as ops


def install(m):
    text=m.string
    fields=dict(goal_id=text(32),goal_revision=m.number(),work_key=text(100),
                policy=m.choice(['required','receipt']),reviewer=m.choice((*m.ENDS,'user')),
                independent_reason=text(400))
    m.TOOLS['task_create']['inputSchema']['properties'].update(fields)
    m.TOOLS['task_list']['inputSchema']['properties'].update(
        goal_id=text(32),view=m.choice(['all','active','mine','blocked','done','review']),
        search=text(160),cursor=text(80),review_state=m.choice(['open','legacy','receipt','approved','adopted','pending','returned']))
    m.TOOLS['task_list']['description']+=' view=mine 待办，review 待审，all 按优先级。cursor 续页，变化后重读。'
    m.TOOLS['task_get']['inputSchema']['properties']['round']=m.number()
    m.TOOLS['task_update']['inputSchema']['properties'].update(preview=text(64),items=text(3200))
    common=dict(id=m.ID,version=m.number(),rev=m.number())
    m.TOOLS['task_review']=m.spec('指定 round=delivery.n 逐项验收。checks 每行一项核对依据，return 退回补充，不会自动调用模型。',
        dict(**common,round=m.number(),decision=m.choice(['approve','return','correct']),note=text(1200),
             checks=text(4800),request_id=text(100),to=m.choice(m.ENDS),preview=text(64)),'id version rev round decision note request_id',True)
    m.TOOLS['task_handoff_preview']=m.spec('只读预览交接材料与版本。转交时携带返回的 preview 和相同字段。',
        dict(**common,to=m.choice(m.ENDS),mode=m.choice(['manual','auto']),materials=text(18000),
             note=text(1800),next_step=text(1200),evidence=text(1600)),
        'id version rev to note next_step')
    m.TOOLS['task_link_goal']=m.spec('将已有临时任务关联至同项目目标。保留原始执行条件。',
        dict(**common,goal_id=text(32),goal_revision=m.number()),'id version rev goal_id goal_revision',True)
    journal.install(m)


def link(m,c,actor,a):
    t=m.task(c,a['id'])
    m.checkrev(m.project(c,t['project']),a)
    g=journal.goal(m,c,t['project'],a['goal_id'])
    s=scope(c,t['id'])
    m.good(actor in ('user',t['sender']) and t['version']==a['version'],'请由发起端重读任务')
    m.good(not s['gid'] and s['policy']=='required' and g['state']=='active' and
           g['rev']==a['goal_revision'],'无法关联，请确认目标和任务')
    m.good(not c.execute("SELECT 1 FROM deliveries WHERE n=? AND status IN ('waiting','running')",
                         (s['latest'],)).fetchone(),'请先核对在途执行')
    c.execute("UPDATE scope SET gid=?,revision=?,verdict=CASE WHEN verdict='approved' THEN 'pending' ELSE verdict END WHERE id=?",
              (g['gid'],g['rev'],t['id']))
    c.execute("UPDATE tasks SET version=version+1,updated=? WHERE id=?",(m.now(),t['id']))
    t=m.task(c,t['id'])
    m.log(c,dict(t,note='关联目标 '+g['title']),actor,'link','')
    rank(c,t['id'])
    return dict(task=t,goal_id=g['gid'])


def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def scope(c,i):
    row=c.execute("SELECT * FROM scope WHERE id=?",(i,)).fetchone()
    return dict(row) if row else None


def rank(c,i):
    c.execute("""UPDATE scope SET priority=(SELECT CASE
        WHEN t.state='cancelled' OR resolved!='' THEN 6
        WHEN obsolete!='' THEN 0 WHEN t.state='blocked' THEN 1
        WHEN t.state IN ('queued','handoff') THEN 2 WHEN t.state='running' THEN 5
        WHEN verdict='pending' THEN 3 WHEN publication='pending' THEN 4 ELSE 6 END
        FROM tasks t WHERE t.id=scope.id) WHERE id=?""",(i,))


def work(m,c,a):
    if not a.get('work_key') and a.get('job') not in ('run','edit_run','edit'):
        return ''
    g=c.execute("SELECT gid,seq FROM grants3 WHERE project=? AND invalid=0",(a['project'],)).fetchone()
    obj=[a['project'],a.get('goal_id'),a.get('goal_revision'),a.get('work_key'),a['rev'],
         {k:a[k] for k in ops.KEYS if k in a},a.get('materials',''),list(g) if g and a.get('job') else None]
    return digest(obj)


def existing(m,c,actor,a):
    if a.get('request_id'):
        alias=c.execute("SELECT signature,id FROM reused_requests WHERE sender=? AND request=?",
                        (actor,a['request_id'])).fetchone()
        if alias:
            m.good(alias[0]==digest(a),'请求编号已用于不同任务')
            return dict(task=m.task(c,alias[1]),reused=True,reason='已关联原任务')
        old=c.execute("SELECT id FROM tasks WHERE sender=? AND request_id=?",(actor,a['request_id'])).fetchone()
        if old:
            i=old[0]
            s=scope(c,i)
            if s and s['signature']:
                m.good(s['signature']==digest(a),'请求编号已用于不同任务')
            return None
    if a.get('independent_reason') and not a.get('job'):
        return None
    key=work(m,c,a)
    if key:
        found=c.execute("SELECT id FROM scope WHERE work=? AND priority<6",(key,)).fetchone()
        if found:
            t=m.task(c,found[0])
            if a.get('request_id'):
                c.execute('INSERT INTO reused_requests VALUES(?,?,?,?)',(actor,a['request_id'],digest(a),found[0]))
            return dict(task=t,reused=True,reason='同版工作已存在，请接续原任务。未重新派发。')
    return None


def create(m,c,t,a):
    m.good(not a.get('independent_reason') or not a.get('job'),'工程操作不可绕过防重')
    if a.get('independent_reason'):
        key=work(m,c,a)
        prior=c.execute("SELECT id FROM scope WHERE work=? AND work!='' ORDER BY rowid DESC LIMIT 1",(key,)).fetchone()
        if prior:
            c.execute('INSERT INTO independent_tasks VALUES(?,?,?)',(t['id'],prior[0],a['independent_reason']))
    m.good(a.get('policy')!='receipt' or not (a.get('goal_id') or a.get('job')),'目标或工程任务需要审核')
    m.good(('goal_id' in a)==('goal_revision' in a),'需同时提供目标和修订')
    if a.get('goal_id'):
        g=journal.goal(m,c,t['project'],a['goal_id'])
        m.good(g['state']=='active' and g['rev']==a['goal_revision'],'目标已暂停或修订已变化')
    m.good(len(journal.lines(t['criteria']))<=32,'最多 32 项条件')
    c.execute("""INSERT INTO scope(id,gid,revision,policy,reviewer,work,signature,verdict)
        VALUES(?,?,?,?,?,?,?,'open')""",(t['id'],a.get('goal_id'),a.get('goal_revision'),
        a.get('policy','required'),a.get('reviewer',t['sender']),
        '' if a.get('independent_reason') else work(m,c,a),digest(a)))


def snapshot(m,c,t,n,a):
    s=scope(c,t['id'])
    if not s:
        return
    summary=dict(note=t['note'],next_step=t['next_step'],prior_evidence=t['evidence'],
                 independent_reason=a.get('independent_reason',''))
    c.execute("""INSERT INTO rounds(n,gid,revision,summary,requirements,digest,source)
                 VALUES(?,?,?,?,?,?,?)""",(n,s['gid'],s['revision'],m.pack(summary),
                 journal.requirements(m,c,t,s),digest(a.get('materials','')),
                 'local' if a.get('job') and (a.get('job')=='run' or 'after' in a or 'batch' in a)
                 else 'model' if a.get('mode')=='auto' or a.get('job') else 'peer'))
    c.execute("UPDATE scope SET latest=? WHERE id=?",(n,t['id']))
    rank(c,t['id'])


def valid(c,i):
    s=scope(c,i)
    if not s or not s['gid']:
        return True
    return bool(c.execute("SELECT 1 FROM goals WHERE gid=? AND rev=? AND state='active'",
                          (s['gid'],s['revision'])).fetchone())


def finish(c,i,receipt=None,items=''):
    rc=receipt or {}
    pub='pending' if rc.get('candidate_sha256') or rc.get('group') else ''
    c.execute("""UPDATE scope SET verdict=CASE policy WHEN 'receipt' THEN 'receipt' ELSE 'pending' END,
        publication=CASE WHEN ?!='' THEN ? ELSE publication END WHERE id=?""",(pub,pub,i))
    c.execute("UPDATE rounds SET items=? WHERE n=(SELECT latest FROM scope WHERE id=?)",(items,i))
    rank(c,i)


def preview(m,c,actor,a):
    t=m.task(c,a['id'])
    p=m.project(c,t['project'])
    m.checkrev(p,a)
    m.good(t['version']==a['version'] and actor in (t['owner'],'user') and t['state'] in m.OPEN,'请由当前负责端刷新后操作')
    s=scope(c,t['id'])
    g=c.execute("SELECT gid,seq,until_ts FROM grants3 WHERE project=? AND invalid=0",(t['project'],)).fetchone()
    goal=journal.goal(m,c,t['project'],s['gid']) if s and s['gid'] else None
    d=c.execute('SELECT mode,status FROM deliveries WHERE n=?',(s['latest'],)).fetchone()
    mode=a.get('mode',d['mode'] if d else 'manual')
    fields={k:a.get(k,'') for k in ('to','note','next_step','materials','evidence')}
    fields.update(mode=mode,title=t['title'],goal=t['goal'],requirements=journal.requirements(m,c,t,s),
                  evidence=a.get('evidence',t['evidence']),project_brief=p['brief'],refs=p['refs'])
    job=c.execute('SELECT spec FROM jobs3 WHERE n=?',(s['latest'],)).fetchone()
    spec=json.loads(job[0]) if job else {}
    model='手动交接，不调用模型。'
    if mode=='auto':
        model='以上本轮任务、项目说明、引用、交接信息及选中材料。'
        if spec:
            fields['job']=spec['job']+' '+spec.get('file','')+' '+spec.get('command','')
            if spec['job']=='run' or 'batch' in spec or 'after' in spec:
                model='只执行已批准的本地操作，不调用模型。'
            else:
                grant,_=ops.get(m,c,t['project'],a['to'])
                raw=m.one(c,'SELECT current FROM files3 WHERE gid=? AND path=?',grant['gid'],spec['file'])
                text=ops.excerpt(m,raw['current'],spec)['text']
                model='任务、条件、交接与选中材料，以及以下片段（审阅还含项目说明）\n'+text
    return dict(model_preview=model,preview=digest([fields,model,actor,t['id'],t['version'],p['rev'],goal,list(g) if g else None]),
                receiver=fields,automatic=mode=='auto',changed=p['rev']!=t['context_rev'],
                valid_goal=valid(c,t['id']),materials_attached=bool(a.get('materials')),
                warning='仅附本次选择的材料。自动模式可能调用模型，工程操作仍须授权。')


def detail(m,c,out,a):
    t=out['task']
    s=scope(c,t['id'])
    if not s:
        return out
    n=s['latest']
    rc=out.get('project_receipt') or {}
    old=bool(s['obsolete'] or out.get('context_changed') or journal.expired(c,n))
    proof=rc.get('proof')
    verification=('stale' if old else ('passed' if proof['passed'] else 'failed') if proof else
                  'reviewed' if s['verdict']=='approved' else 'reported' if t['state']=='done' else 'unverified')
    status=inbox.describe(dict(state=t['state'],review_state=s['verdict'],publication=s['publication'],
                               resolved=s['resolved'],obsolete=s['obsolete'] or ('版本已变化' if old else '')))
    out.update(review_state=s['verdict'],verification_state=verification,
               delivery_state=s['publication'] or 'none',reviewer=s['reviewer'],
               label=status['label'],next_action=status['next_action'],goal_id=s['gid'],
               goal_revision=s['revision'],conditions=journal.lines(t['criteria']),obsolete=status['obsolete'])
    history=m.many(c,"""SELECT d.n,d.epoch,d.owner,d.status,d.ended,r.source,r.revision,r.items,
          v.reviewer,v.decision,v.note,v.checks,v.stamp FROM deliveries d LEFT JOIN rounds r USING(n)
          LEFT JOIN reviews v USING(n) WHERE d.id=? ORDER BY d.n DESC,v.rowid DESC LIMIT ? OFFSET ?""",
          t['id'],a.get('limit',12),a.get('offset',0))
    import outcomes
    out['can_adopt']=not old and outcomes.eligible(c,t,s)
    out['local_checks']=outcomes.facts(t['criteria'],rc,old)
    out['rounds']=history
    out['independent_reviews']=m.many(c,'SELECT id,related,reason FROM independent_tasks WHERE id=? OR related=?',t['id'],t['id'])
    if 'round' in a:
        out['past']=m.one(c,"""SELECT d.n,d.result,d.evidence,d.owner,d.rev,d.status,r.requirements,
            r.summary,r.source,r.items,r.revision FROM deliveries d JOIN rounds r USING(n)
            WHERE d.n=? AND d.id=?""",a['round'],t['id'])
    if s['gid']:
        out['goal']=journal.goal(m,c,t['project'],s['gid'])
    return out


def decide(m,c,actor,a):
    import dispatch
    i=a['id']
    t=m.task(c,i)
    s=scope(c,i)
    decision=a['decision']
    prev=c.execute("SELECT fingerprint FROM reviews WHERE reviewer=? AND request=?",(actor,a['request_id'])).fetchone()
    if prev:
        m.good(prev[0]==digest(a),'审核请求编号冲突')
        return dict(task=t,reused=True,review_state=s['verdict'])
    m.good(t['version']==a['version'] and s['latest']==a['round'],'任务或轮次已变化，请重新读取')
    m.checkrev(m.project(c,t['project']),a)
    m.good(actor=='user' or (actor==s['reviewer'] and actor!=t['owner']),'仅指定的非执行端审核者或本机用户可审核')
    m.good(t['state']=='done' and (s['verdict'] in ('pending','legacy') or
           (s['verdict']=='approved' and decision=='correct')),'此轮无需审核')
    n=s['latest']
    checks=a.get('checks','')
    if 'to' in a or 'preview' in a:
        m.good(decision=='return' and 'to' in a and 'preview' in a,'指定接收端前请先用 task_context 预览')
        fields=m.work_context.return_scope(m,c,t,actor,a['to'],a['note'])
        common={k:a[k] for k in ('id','version','rev')}
        m.good(a['preview']==digest([actor,fields,common,n]),'交接范围已变化，请重新预览')
    if decision=='approve':
        current=not s['obsolete'] and not journal.expired(c,n)
        m.good(t['context_rev']==a['rev'] and (current or
               (s['obsolete'] in ('','较新复验未通过') and covered_edit(c,s))),'依据已变化，请复核')
        m.good(valid(c,i),'目标暂停或已更新')
        values=[v.strip() for v in checks.splitlines() if v.strip()]
        m.good(len(values)==len(journal.lines(t['criteria'])) and all(len(x)>=3 and x.lower() not in
               ('ok','yes','done','通过','完成') for x in values),'请逐项提供具体核对依据，每项一行')
        job=c.execute("SELECT spec,receipt FROM jobs3 WHERE n=?",(n,)).fetchone()
        if job:
            spec=json.loads(job[0])
            rc=json.loads(job[1] or '{}')
            if spec['job']=='edit_run' or 'minimum' in spec:
                m.good(rc.get('proof',{}).get('passed'),'必需的机器检查尚未通过')
    c.execute("INSERT INTO reviews VALUES(?,?,?,?,?,?,?,?)",
              (n,actor,decision,a['note'],checks,m.now(),a['request_id'],digest(a)))
    verdict={'approve':'approved','return':'returned','correct':'pending'}[decision]
    c.execute("UPDATE scope SET verdict=? WHERE id=?",(verdict,i))
    if decision=='return':
        m.good(valid(c,i),'目标修订已变化，请按新目标派发')
        c.execute("""UPDATE tasks SET state='handoff',pct=0,version=version+1,note='退回补充',
             next_step=?,evidence='',context_rev=?,updated=? WHERE id=?""",(a['note'],a['rev'],m.now(),i))
        c.execute("UPDATE scope SET obsolete='' WHERE id=?",(i,))
        if 'to' in a:
            c.execute("UPDATE tasks SET owner=?,evidence=? WHERE id=?",(a['to'],t['evidence'],i))
        dispatch.queue(m,c,m.task(c,i),dict(mode='manual'),actor)
    else:
        c.execute("UPDATE tasks SET version=version+1,updated=? WHERE id=?",(m.now(),i))
    if decision!='approve':
        c.execute("UPDATE notes SET status='stale' WHERE task=? AND status='accepted'",(i,))
    t=m.task(c,i)
    m.log(c,dict(t,note=a['note']),actor,decision,checks)
    rank(c,i)
    return dict(task=t,review_state=verdict,delivery=dispatch.visible(dispatch.last(c,i)))


def covered_edit(c,s,cert=None):
    # A newer full test can cover an older edit only while its exact bytes survive.
    import proof50
    job=c.execute("SELECT gid,receipt FROM jobs3 WHERE n=?",(s['latest'],)).fetchone()
    if not job or not job[1]:
        return False
    rc=json.loads(job[1])
    expected=rc.get('group') or ({rc['file']:rc['candidate_sha256']} if rc.get('candidate_sha256') else {})
    if not expected:
        return False
    grant=c.execute("SELECT * FROM grants3 WHERE gid=? AND invalid=0 AND until_ts>?",(job[0],time.time())).fetchone()
    if not grant:
        return False
    files=dict(c.execute("SELECT path,current FROM files3 WHERE gid=?",(job[0],)))
    if any(k not in files or ops.sha(files[k])!=v for k,v in expected.items()):
        return False
    cert=cert or proof50.approval(c,dict(grant),files)
    if not cert or cert['id']==s['id']:
        return False
    check=scope(c,cert['id'])
    return check and check['verdict']=='approved' and not check['obsolete'] and not journal.expired(c,check['latest'])


def require_approved(c,g,cert):
    ids={cert['id']}
    for row in c.execute("""SELECT DISTINCT h.task FROM history3 h JOIN files3 f ON h.gid=f.gid
        AND h.path=f.path WHERE h.gid=? AND f.original IS NOT f.current AND h.seq=(
        SELECT max(h2.seq) FROM history3 h2 WHERE h2.gid=h.gid AND h2.path=h.path)""",(g['gid'],)):
        ids.add(row[0])
    for ident in ids:
        s=scope(c,ident)
        same_round=s and c.execute('SELECT 1 FROM jobs3 WHERE n=? AND gid=?',(s['latest'],g['gid'])).fetchone()
        if (not same_round or s['verdict']!='approved' or not valid(c,ident)
                or s['obsolete'] not in ('','较新复验未通过')
                or ((s['obsolete'] or journal.expired(c,s['latest'])) and not covered_edit(c,s,cert))):
            raise ValueError('请先验收相关任务 '+ident)
    return ids


def publication(c,ids,state):
    for i in ids:
        if state=='published':
            c.execute("UPDATE scope SET obsolete='' WHERE id=? AND obsolete='较新复验未通过'",(i,))
        c.execute("UPDATE scope SET publication=? WHERE id=?",(state,i))
        rank(c,i)



def invalidate_proof(c,n,receipt):
    rows=c.execute("""SELECT s.id FROM jobs3 j JOIN scope s ON s.latest=j.n
        WHERE j.gid=(SELECT gid FROM jobs3 WHERE n=?) AND j.n<?
        AND json_extract(j.receipt,'$.snapshot')=?""",(n,n,receipt['snapshot'])).fetchall()
    for row in rows:
        c.execute("UPDATE scope SET obsolete='较新复验未通过' WHERE id=?",(row[0],))
        rank(c,row[0])
