# SPDX-License-Identifier: MIT
"""One bounded, snapshot-consistent list for MCP and Qt."""
import json

LABELS={'adopted':'已采纳','legacy':'历史已返回','pending':'待验收','approved':'已通过','returned':'待补充','receipt':'已收回执'}
ACTIONS={'queued':'等待接单','handoff':'核对交接并接手','running':'查看进度','blocked':'核对受阻原因',
         'cancelled':'已取消','done':'查看回执'}


def describe(t):
    st=t['state']
    v=t['review_state']
    pub=t['publication']
    if t.get('resolved'):
        label='已修复'
    elif st=='cancelled':
        label='已取消'
    elif t.get('obsolete'):
        label='需复核'
    elif pub=='undone':
        label='已撤回'
    elif st=='done' and v=='approved' and pub:
        label='待写回' if pub=='pending' else '已写回'
    elif st=='done' or v=='returned':
        label=LABELS.get(v,'已返回')
    else:
        label={'queued':'待接单','handoff':'待接手','running':'进行中','blocked':'需处理'}[st]
    t['label']=label
    t['next_action']={'待验收':'核对证据','待写回':'审核差异','需复核':'核对版本变化',
                      '待补充':'按退回意见补充','已修复':'查看修复单'}.get(label,ACTIONS[st])
    return t


def page(m,c,actor,a):
    limit=a.get('limit',30)
    offset=a.get('offset',0)
    seq=c.execute("SELECT coalesce(max(seq),0) FROM feed").fetchone()[0]
    view=a.get('view')
    params=[]
    filters=["p.archived=0"]
    for col in ('owner','sender','project'):
        if col in a:
            filters.append('t.'+col+'=?')
            params.append(actor if col!='project' and a[col]=='me' else a[col])
    if a.get('goal_id'):
        filters.append('s.gid=?')
        params.append(a['goal_id'])
    if a.get('review_state'):
        filters.append('s.verdict=?')
        params.append(a['review_state'])
    state=a.get('state','all' if view else 'active')
    if state=='active':
        filters.append("t.state NOT IN ('done','cancelled')")
    elif state!='all':
        filters.append('t.state=?')
        params.append(state)
    if a.get('search'):
        filters.append("""instr(lower(t.title||' '||t.id||' '||t.project||' '||p.title||' '||t.owner),lower(?))>0""")
        params.append(a['search'])
    join=" FROM tasks t JOIN projects p USING(project) LEFT JOIN scope s ON s.id=t.id WHERE "+' AND '.join(filters)
    # Using a single grouped read avoids issuing a count query per sidebar entry.
    priority="""coalesce(s.priority,CASE t.state WHEN 'blocked' THEN 1 WHEN 'handoff' THEN 2
        WHEN 'queued' THEN 2 WHEN 'running' THEN 5 ELSE 6 END)"""
    mine="" if actor=='user' else """ AND CASE WHEN s.verdict='pending' THEN (s.reviewer=? AND t.owner<>?)
            WHEN s.publication='pending' THEN 0 ELSE t.owner=? OR t.sender=? END"""
    if view=='mine' and mine:
        join+=mine
        params.extend([actor]*4)
    views={'all':'','mine':f' AND {priority}<5','active':f' AND {priority}<6',
           'blocked':f' AND {priority}<=1','done':f' AND {priority}=6',
           'review':f' AND {priority}=3'}
    counts=dict.fromkeys(views,0)
    by_owner={}
    fast=(view and not params and state=='all'
          and not c.execute('SELECT 1 FROM projects WHERE archived!=0').fetchone()
          and c.execute('SELECT count(*) FROM tasks').fetchone()[0]==c.execute('SELECT count(*) FROM listed').fetchone()[0])
    if view:
        aggregate=("SELECT priority,owner,count(*) FROM listed GROUP BY priority,owner" if fast else
                   f"SELECT {priority},t.owner,count(*)"+join+" GROUP BY 1,2")
        for rank,owner,n in c.execute(aggregate,params):
            flags=dict(all=True,mine=rank<5,active=rank<6,blocked=rank<=1,done=rank==6,review=rank==3)
            for key,on in flags.items():
                if on:counts[key]+=n
            if flags[view]:
                by_owner[owner]=by_owner.get(owner,0)+n
        total=counts[view]
        join+=views[view]
    else:
        total=c.execute("SELECT count(*)"+join,params).fetchone()[0]
    order="priority," if view else ""
    if a.get('cursor'):
        try:
            generation,offset=map(int,a['cursor'].split('/'))
        except ValueError:
            raise ValueError('分页编号无效') from None
        m.good(generation==seq and 0<=offset<=total,'列表已变化，请重新读取第一页')
    if fast:
        predicate=views[view].replace(priority,'priority')
        join+=f' AND t.id IN (SELECT id FROM listed WHERE 1=1 {predicate} ORDER BY priority,stamp DESC,ord DESC LIMIT ? OFFSET ?)'
        params.extend([limit,offset])
        offset_for_query=0
    else:
        offset_for_query=offset
    query=f"""WITH selected AS (SELECT t.id,t.project,t.title,t.sender,t.owner,t.state,t.pct,t.version,
        t.context_rev,p.rev,t.updated,substr(t.note,1,160) note,substr(t.next_step,1,160) next_step,
        s.gid goal_id,s.latest,s.reviewer,coalesce(s.verdict,'legacy') review_state,s.obsolete,
        s.publication,s.resolved,{priority} priority,t.rowid ord {join}
        ORDER BY {order}t.updated DESC,t.rowid DESC LIMIT ? OFFSET ?)
        SELECT selected.*,d.status delivery FROM selected LEFT JOIN deliveries d ON d.n=selected.latest
        ORDER BY {order}updated DESC,ord DESC"""
    rows=m.many(c,query,*params,limit,offset_for_query)
    for row in rows:
        row.pop('ord')
        describe(row)
    return dict(client=actor,total=total,tasks=rows,counts=counts,by_owner=by_owner,seq=seq,
                cursor=f'{seq}/{offset+limit}' if offset+limit<total else None)
