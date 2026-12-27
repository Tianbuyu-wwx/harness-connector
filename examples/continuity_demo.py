# SPDX-License-Identifier: MIT
"""One disposable cross-client workflow. No existing state is opened."""
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import check_batch


def demonstrate(m,db):
    def call(actor,name,**kw):
        return m.call(actor,name,kw,db)
    call('user','project_save',project='paper',rev=0,title='文献索引',brief='核对两批文献')
    criteria='记录数\n唯一篇数\n重复编号\n复现方法'
    goal=call('user','goal_save',project='paper',revision=0,title='复核清单',criteria=criteria,
              rules='保留清单原文')
    job=call('codex','task_create',project='paper',rev=1,to='dsh',title='两批文献',
             criteria=criteria,goal='核对重复编号',goal_id=goal['gid'],goal_revision=1)
    i=job['task']['id']
    def read():
        return call('codex','task_get',id=i)
    def update(action,note,**kw):
        t=read()['task']
        return call(t['owner'],'task_update',id=i,rev=1,version=t['version'],action=action,note=note,**kw)
    def review(action,note,**kw):
        o=read()
        return call('codex','task_review',decision=action,id=i,version=o['task']['version'],rev=1,
                    round=o['delivery']['n'],note=note,request_id=action+i,**kw)
    update('accept','开始统计')
    update('transfer','已核对第一批',to='hermes',next_step='合并并检查第二批')
    update('accept','接手复核')
    update('finish','OK',evidence='OK')
    assert read()['review_state']=='pending'
    review('return','请逐项提供依据')
    update('accept','补充复现方法')
    total,count,duplicates=check_batch.check()
    assert (total,count,list(duplicates))==(6,5,['P03'])
    result=f'Total = {total} · Unique = {count} · Duplicate = {duplicates[0]}'
    update('finish',result,evidence='python examples/check_batch.py')
    review('approve','已在本机复算',checks='两批各 3 条\n去重后 5 篇\nP03 跨批出现\ncheck_batch.py')
    k=call('hermes','project_note_propose',project='paper',kind='fact',source='check_batch.py',body=result,id=i)['k']
    with m.connect(db,True) as c:
        m.journal.decide(m,c,'paper',k,'accepted')
    call('user','goal_save',project='paper',goal_id=goal['gid'],revision=1,state='achieved',
         title=goal['title'],criteria=criteria,rules=goal['rules'])
    resumed=call('dsh','project_resume',project='paper')
    assert resumed['goals'][0]['state']=='achieved' and resumed['notes'][0]['body']==result
    assert call('user','worker_status')['started_today']==0
    return i,result


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as temp:
        os.environ['HC_HOME']=temp
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'workbench'))
        import center
        center.init()
        print(*demonstrate(center,center.DB))
        print('Codex -> DSH -> Hermes | returned for changes | reviewed | resumed | 0 calls')
