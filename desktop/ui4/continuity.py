# SPDX-License-Identifier: GPL-3.0-only
"""Local review and project context. Shared records never confer local authority."""
import html
import json
import difflib
import re
import sqlite3
from contextlib import closing
import uuid
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QDialog,QVBoxLayout,QPlainTextEdit,QFileDialog,
                             QTextBrowser,QCheckBox,QLineEdit,QComboBox,QLabel)
from desk_ui import *
from panels import ask,combo,skin,agent_choice
from view import Form, ACTOR
import center as m
import journal


def text_area(value='',hint='',height=78):
    w=QPlainTextEdit()
    w.setPlainText(value)
    w.setFixedHeight(height)
    w.setPlaceholderText(hint)
    w.setTabChangesFocus(True)
    return w


def read(text,height=120):
    w=text_area(text,height=height)
    w.setReadOnly(True)
    return w


def card(title,body):
    return ('<p style="font-size:13px;color:#5548cf"><b>'+html.escape(title)+'</b></p>'+
            '<p style="margin-bottom:14px;color:#303752;line-height:140%">'+
            html.escape(str(body)).replace('\n','<br>')+'</p>')


def private_status(path,ident=''):
    """Optional desktop lookup. No title, input, result or profile enters shared state."""
    db=path.parent.parent/'queue.sqlite3'
    if path.name!='center.sqlite3' or path.parent.name!='workbench' or not db.is_file() or db.resolve()!=db:
        return None
    try:
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=.3)) as c:
            c.execute('PRAGMA trusted_schema=OFF')
            if ident:
                if not re.fullmatch(r'HC-[a-fA-F0-9]{12}',ident):return None
                row=c.execute("SELECT state FROM task WHERE id=?",('HC-'+ident[3:].lower(),)).fetchone()
                return row[0] if row else None
            return c.execute("SELECT count(*) FROM task WHERE state='returned'").fetchone()[0]
    except sqlite3.Error:
        return None


def saved_filters(board):
    with m.connect(board.path) as c:
        rows=m.many(c,'SELECT * FROM desktop_filters ORDER BY name')
    w=Form(board,'常用筛选',450)
    pick=combo(['当前条件']+[r['name'] for r in rows])
    name=QLineEdit()
    name.setMaxLength(32)
    name.setPlaceholderText('填写名称可保存当前筛选')
    w.field('切换到',pick)
    w.field('另存当前条件',name)
    remove=QCheckBox('移除选中的常用筛选')
    w.layout().addWidget(remove)
    def submit():
        idx=pick.currentIndex()
        if name.text().strip() and not remove.isChecked():
            args=[board.state,board.owner,board.proj,board.search.text()[:160]]
            with m.connect(board.path,True) as c:
                m.good(not c.execute('SELECT 1 FROM desktop_filters WHERE name=?',(name.text().strip(),)).fetchone(),'名称已使用')
                c.execute('INSERT INTO desktop_filters VALUES(?,?)',(name.text().strip(),m.pack(args)))
            board.notice('已保存常用筛选')
            return
        m.good(idx>0,'请选择一项常用筛选或填写名称。')
        row=rows[idx-1]
        if remove.isChecked():
            with m.connect(board.path,True) as c:
                c.execute('DELETE FROM desktop_filters WHERE name=? AND params=?',(row['name'],row['params']))
            return
        state,owner,proj,search=json.loads(row['params'])
        m.good(not proj or proj in board.projects,'原项目已不可用')
        m.good(not owner or owner in m.ENDS,'原执行端已不可用')
        board.state,board.owner,board.proj=state,owner,proj
        board.search.setText(search)
        board.queryTimer.stop()
        board.go_back()
        board.populate(background=True)
    w.finish('确认',submit)


def anonymous(data):
    # Keep controlled labels and counts only. Never copy user text into this export.
    lines=['项目交接摘要','项目修订 '+str(data['rev'])+' · 共 '+str(data['total'])+' 条任务']
    for j,g in enumerate(data['goals'],1):
        lines.append(f"目标 {j} · {STATUS[g['state']]} · 已覆盖 {len(g['approved'])} 项 · 尚缺 {len(g['missing'])} 项")
    for j,t in enumerate(data['tasks'],1):
        lines.append(f"任务 {j} · {t['label']} · {t['next_action']}")
    if len(data['tasks'])<data['total'] or data['more_goals']:lines.append('仅列当前页')
    return '\n'.join(lines)


def inspect_result(board):
    obj=board.cur
    t=obj['task']
    d=obj['delivery']
    form=Form(board,'核对结果  ·  '+t['id'],570)
    form.setStyleSheet(skin)
    form.layout().setContentsMargins(20,12,20,15)
    form.layout().setSpacing(8)
    form.field('本轮回执与依据',read((d['result'] or t['note'])+'\n\n'+t['evidence'],94))
    past=QComboBox()
    sequence={r['n']:r['epoch'] for r in obj['rounds']}
    nums=list(sequence)
    past.addItems(['第 '+str(sequence[n])+' 轮   ·   #'+str(n) for i,n in enumerate(nums)])
    if len(nums)>1:
        prior=read('',80)
        def show_round(i):
            r=board.api('task_get',id=t['id'],round=nums[i])['past']
            fields=('result','evidence','items','requirements')
            current=board.api('task_get',id=t['id'],round=nums[0])['past']
            def lines(v):return '\n'.join(str(v[k] or '') for k in fields).splitlines()
            diff=list(difflib.unified_diff(lines(r),lines(current),'所选轮次','本次回执',lineterm=''))
            prior.setPlainText('\n'.join([r['owner'],*lines(r),*diff]))
        past.currentIndexChanged.connect(show_round)
        form.field('回查历史（仅审核最新一轮）',past)
        form.layout().addWidget(prior)
        show_round(0)
    options=['通过验收','退回补充'] if obj['review_state']!='approved' else ['撤销验收，重新核对']
    mode=combo(options)
    form.field('审核决定',mode)
    entries=[]
    for i,condition in enumerate(obj['conditions']):
        w=QLineEdit()
        w.setMaxLength(600)
        w.setPlaceholderText('填写实际核对依据，退回时可留空')
        facts=obj.get("local_checks",[])
        if i<len(facts) and facts[i]:w.setText(facts[i])
        form.field(condition,w)
        entries.append(w)
    note=text_area(hint='记录结论或需要补充的具体事项',height=60)
    form.field('审核意见',note)
    req=uuid.uuid4().hex
    def submit():
        action='correct' if len(options)==1 else ('approve' if mode.currentIndex()==0 else 'return')
        arg={}
        if action=='approve':
            if any(not w.text().strip() for w in entries):
                raise ValueError('请逐项填写实际核对依据。')
            arg['checks']='\n'.join(w.text() for w in entries)
        board.api('task_review',id=t['id'],rev=obj['project']['rev'],version=t['version'],
                  round=d['n'],decision=action,request_id=req,note=note.toPlainText(),**arg)
        board.refresh()
        board.notice('已退回，等待手动接手' if action=='return' else '已记录审核决定')
    form.finish('确认决定',submit)
    board.reviewDialog=form


def handoff(board):
    item=board.cur
    t=item['task']
    import peers
    with m.connect(board.path) as c:rows=peers.registry(c)
    dest=[x for x in m.ENDS if x!=t['owner'] and peers.available(x,rows)]
    if not dest:
        board.notice("没有其他已启用身份，请先打开连接管理")
        return
    w=Form(board,'转交任务',566)
    target=agent_choice(dest)
    w.field('接收端',target)
    note=text_area(t['note'],height=56)
    nxt=text_area(t['next_step'],height=56)
    w.field('已完成的内容',note)
    w.field('下一步',nxt)
    mat=text_area(hint='默认不附带原文，仅填写本次可共享的摘录',height=65)
    w.field('本次材料',mat)
    if item.get('materials'):
        w.layout().addWidget(button('载入上一轮材料，可删减','file-text',
             lambda:mat.setPlainText(item['materials']),'soft'))
    auto=QCheckBox('自动执行，可能沿用工程操作或消耗额度')
    auto.setEnabled(dest[0] in ('codex','dsh','hermes'))
    def limit():
        auto.setChecked(False)
        auto.setEnabled(dest[target.currentIndex()] in ('codex','dsh','hermes'))
    target.currentIndexChanged.connect(limit)
    w.layout().addWidget(auto)
    def submit():
        args=dict(id=t['id'],rev=item['project']['rev'],version=t['version'],to=dest[target.currentIndex()],
                  note=note.toPlainText(),next_step=nxt.toPlainText(),mode='auto' if auto.isChecked() else 'manual')
        if mat.toPlainText().strip():args['materials']=mat.toPlainText()
        preview=board.api('task_handoff_preview',**args)
        fields=preview['receiver']
        box=Form(w,'交接预览',540)
        labels={'note':'进度','next_step':'下一步','to':'接收端','materials':'材料','evidence':'原有依据',
                'mode':'接单方式','title':'标题','goal':'任务目标','requirements':'验收与约束',
                'project_brief':'项目说明','refs':'入口'}
        box.field('接收端可见内容',read('\n\n'.join(labels.get(k,k)+'  ·  '+str(v) for k,v in fields.items() if v),258))
        box.field('模型发送范围',read(preview['model_preview'],104))
        def send():
            board.api('task_update',**args,action='transfer',preview=preview['preview'])
            board.refresh()
            w.accept()
        box.finish('确认转交',send)
        return False
    w.finish('预览交接',submit)


KINDS={'fact':'事实','decision':'决策','constraint':'约束','failure':'失败记录','artifact':'成果','question':'未决问题'}
STATUS={'accepted':'已采纳','stale':'需复核','candidate':'候选','withdrawn':'已撤销','superseded':'已更正',
        'rejected':'已驳回','active':'进行中','paused':'已暂停','achieved':'已达成','abandoned':'已放弃'}


class Projects(QDialog):
    def __init__(self,owner):
        super().__init__(owner)
        self.owner=owner
        self.setWindowTitle('项目概览与接续')
        self.setStyleSheet(skin+'QDialog{background:white}')
        self.resize(min(owner.width(),885),min(owner.height(),708))
        self.setMinimumSize(510,452)
        self.keys=list(owner.projects)
        key=owner.proj or (owner.cur or {}).get('task',{}).get('project')
        self.project=combo([owner.projects[k]['title'] for k in self.keys],
                           self.keys.index(key) if key in self.keys else 0)
        self.target=combo([])
        self.target.setMinimumWidth(120)
        self.page=tabs(['概览','目标','记忆','本机入口'])
        self.detail=QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.setStyleSheet('background:white;border:1px solid #e3e5ef;border-radius:10px;padding:12px;font-size:14px')
        self.pick=combo([])
        self.pick.setMinimumContentsLength(12)
        self.pick.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.footer=txt('',12,400,MUTED,True)
        self.tools=box('h',0,6)
        outer=QVBoxLayout(self)
        outer.setContentsMargins(20,18,20,18)
        outer.setSpacing(12)
        outer.addWidget(add(box('h',0,10),txt('项目概览',19,700),(self.project,1),
                       button('工程','layers-3',self.studio,'ghost'),button('刷新','refresh-cw',self.refresh,'soft')))
        outer.addWidget(add(box('h',0,8),txt('当前目标',13,500,MUTED),(self.target,1),
                               button('新建目标','plus',lambda:self.edit_goal(True),'tint')))
        outer.addWidget(self.page)
        outer.addWidget(self.detail,1)
        outer.addWidget(self.pick)
        outer.addWidget(self.footer)
        outer.addWidget(self.tools)
        self.project.currentIndexChanged.connect(lambda:self.refresh(True))
        self.target.currentIndexChanged.connect(self.render)
        self.page.currentChanged.connect(self.render)
        self.refresh(True)

    def api(self,name,**kw):
        return self.owner.api(name,project=self.key,**kw)

    def studio(self):
        self.accept()
        self.owner.studio(self.key)

    def refresh(self,reset=False):
        self.owner.refresh()
        self.key=self.keys[self.project.currentIndex()]
        old=None if reset else self.gid()
        self.goals=[]
        with m.connect(self.owner.path) as c:
            self.goals=m.many(c,'SELECT * FROM goals WHERE project=? ORDER BY updated DESC,gid',self.key)
        self.target.blockSignals(True)
        self.target.clear()
        self.target.addItem('项目全部目标',None)
        for g in self.goals:
            self.target.addItem(g['title']+'  ·  '+STATUS[g['state']],g['gid'])
        self.target.setCurrentIndex(max(0,self.target.findData(old)))
        self.target.blockSignals(False)
        self.render()

    def gid(self):
        return self.target.currentData()

    def render(self,*_):
        self.footer.setText('')
        self.pick.clear()
        lay=self.tools.layout()
        while lay.count():
            x=lay.takeAt(0).widget()
            if x:x.hide();x.deleteLater()
        def action(name,fn,primary=False):
            def run():
                try:fn()
                except (OSError,ValueError) as exc:self.footer.setText(str(exc)[:150])
            lay.addWidget(button(name,None,run,'primary' if primary else 'soft',h=34))
        kw={'goal_id':self.gid()} if self.gid() else {}
        data=self.api('project_resume',**kw,limit=50)
        self.g=data['goals'][0] if kw else None
        idx=self.page.currentIndex()
        body=''
        if idx==0:
            body=card('下一步',data['next_step'])+card('项目卡  ·  v'+str(data['rev']),data['brief'])
            for g in data['goals']:
                body+=card(g['title']+'  ·  '+('需复核' if g['needs_review'] else STATUS[g['state']]),
                    (g['rules']+'\n' if g['rules'] else '')+('待核对  ·  '+' / '.join(g['missing']) if g['missing'] else '条件已覆盖'))
            for note in data['notes']:
                body+=card(STATUS[note['status']]+'  ·  '+KINDS[note['kind']],note['body']+'\n'+note['source'])
            for t in data['tasks']:
                self.pick.addItem(t['label']+'   '+t['title'],t['id'])
                body+=card(t['id']+' · '+t['label']+' · '+t['owner'],t['title']+'\n'+(t['next_step'] or t['note']))
            self.footer.setText(f"共 {data['total']} 条任务，概览最多显示前 50 条。完整记录可在任务列表查找。")
            action('导出摘要',lambda:self.export(data))
            action('查看任务',self.open_task)
            action('筛选项目',self.filter)
            action('新建任务',self.dispatch,True)
        elif idx==1:
            if self.g:
                g=self.g
                body=card(g['title']+' · 修订 '+str(g['rev']),g['rules'] or '无额外限制')
                body+=card('条件与对应任务','\n'.join((g['approved'].get(v,'待核对')+'    '+v) for v in journal.lines(g['criteria'])))
                if g['blockers']:body+=card('需要处理',' / '.join(g['blockers']))
                with m.connect(self.owner.path) as c:
                    import json
                    for row in c.execute('SELECT snapshot FROM goal_history WHERE gid=? ORDER BY rev DESC',(g['gid'],)):
                        h=json.loads(row[0])
                        body+=card('v'+str(h['rev'])+' · '+h['updated']+' · '+STATUS[h['state']],h['title']+'\n'+h['criteria']+'\n'+h['rules'])
                action('修订',lambda:self.edit_goal(False))
                action('关联任务',self.link)
                action('暂停' if g['state']=='active' else '恢复',lambda:self.transition('paused' if g['state']=='active' else 'active'))
                if g['state']=='active':
                    action('放弃',lambda:self.transition('abandoned'))
                    if g['ready']:action('确认达成',lambda:self.transition('achieved'),True)
            else:
                body=card('选择一个目标','从上方查看各项条件、对应任务和历史修订，或新建目标。')
        elif idx==2:
            self.notes=[]
            while True:
                part=self.api('project_notes_list',limit=60,offset=len(self.notes),**kw)
                self.notes.extend(part['notes'])
                if not part['more_notes']:break
            for n in self.notes:
                label='#'+str(n['k'])+' · '+STATUS[n['status']]+' · '+KINDS[n['kind']]
                self.pick.addItem(label+'  '+n['body'][:40])
                body+=card(label,n['body']+'\n依据  ·  '+n['source']+' '+(n['task'] or '')+
                    '\n'+n['stamp']+' · '+n['editor']+(' · 替代 #'+str(n['replaces']) if n['replaces'] else ''))
            if not body:body=card('保存项目记忆','可添加约束、决策、成果或未决问题。只有经采纳的内容才进入接续摘要。')
            if self.notes:
                action('采纳',lambda:self.decide('accepted'))
                action('驳回',lambda:self.decide('rejected'))
                action('撤销',lambda:self.decide('withdrawn'))
                action('更正',lambda:self.note(True))
                action('批量',self.organize)
            action('提议',self.note,True)
        else:
            body=card('只读核对 Markdown 文件','手动选择本机项目导航或 Wiki 入口。路径与文件内容不进入共享摘要。变更后先核对，再确认基线。')
            with m.connect(self.owner.path) as c:
                for r in c.execute('SELECT * FROM references_local WHERE project=?',(self.key,)):
                    self.pick.addItem(r['path'])
                    body+=card(dict(ok='已核对',changed='内容已变',denied='权限不足',unavailable='不可达').get(r['status'],'未知'),
                        r['path']+'\n'+r['digest'][:16]+' · '+r['checked'])
            if self.pick.count():
                action('核对变化',lambda:self.reference(False))
                action('确认基线',lambda:self.reference(False,True))
                action('摘录提议',lambda:self.note(binding=True))
            action('选择入口',lambda:self.reference(True),True)
        self.pick.setVisible(bool(self.pick.count()))
        self.detail.setHtml(body)

    def export(self,data):
        w=Form(self,'脱敏交接摘要',490)
        text=anonymous(data)
        w.field('仅包含进度、编号顺序及建议操作，已去除所有自由文本',read(text,250))
        def save():
            dest=QFileDialog.getSaveFileName(w,'另存为新文件','handoff.txt','Text (*.txt)')[0]
            if not dest:return False
            with open(dest,'x',encoding='utf-8') as f:f.write(text)
        w.finish('另存为',save)

    def organize(self):
        w=Form(self,'整理项目记忆',485)
        mode=combo(['采纳候选','驳回候选','撤销已采纳记录'])
        w.field('批量操作',mode)
        choices=[]
        for row in self.notes:
            if row['status'] not in ('candidate','stale','accepted'):continue
            tick=QCheckBox('#'+str(row['k'])+' · '+STATUS[row['status']]+' · '+row['body'].splitlines()[0][:30])
            tick.setToolTip(row['body']+'\n'+row['source'])
            w.layout().addWidget(tick)
            choices.append((tick,row['k']))
        def apply():
            selected=[k for tick,k in choices if tick.isChecked()]
            m.good(selected,'请先选择记录')
            if not ask(w,'确认'+mode.currentText(),'、'.join('#'+str(k) for k in selected),'确认'):return False
            with m.connect(self.owner.path,True) as c:
                for k in selected:journal.decide(m,c,self.key,k,['accepted','rejected','withdrawn'][mode.currentIndex()])
            self.render()
        w.finish('核对所选记录',apply)

    def reference(self,select,confirm=False):
        path=QFileDialog.getOpenFileName(self,'选择本机入口','','Markdown (*.md)')[0] if select else self.pick.currentText()
        if not path:return
        if confirm and not ask(self,'更新核对基线',path,'确认'):return
        with m.connect(self.owner.path,True) as c:
            out=journal.local_reference(m,c,self.key,path,confirm)
        self.render()
        self.footer.setText(out['title']+'  ·  '+out['current'][:16])

    def decide(self,value):
        n=self.notes[self.pick.currentIndex()]
        with m.connect(self.owner.path,True) as c:
            journal.decide(m,c,self.key,n['k'],value)
        self.render()

    def link(self):
        current=self.owner.cur
        w=Form(self,'关联已有任务',470)
        ident=QLineEdit(current['task']['id'] if current else '')
        w.field('任务编号（保留原要求，已验收的结果需重新确认）',ident)
        g=self.g
        def submit():
            t=self.owner.api('task_get',id=ident.text())['task']
            self.owner.api('task_link_goal',id=t['id'],version=t['version'],rev=self.owner.projects[self.key]['rev'],
                           goal_id=g['gid'],goal_revision=g['rev'])
            self.render()
        w.finish('确认关联',submit)

    def edit_goal(self,new):
        g={} if new else self.g
        w=Form(self,'新建目标' if new else '修订目标',540)
        title=QLineEdit(g.get('title',''))
        checks=text_area(g.get('criteria',''),'每行一项可核对的要求',125)
        rules=text_area(g.get('rules',''),'本目标的适用边界与停止条件')
        if new:
            templates={'空白目标':('','',''),
                       '资料核对':('核对两批文献','记录总数\n唯一篇数\n重复编号\n复现方法','保留原始清单'),
                       '工程修复':('修复并复验','复现问题\n核对修改范围\n完整回归\n确认写回','只改授权副本，保留原件'),
                       '实验复核':('审查已有结果','输入版本\n指标和样本量\n对照结果\n未验证项','优先使用现有结果，不启动训练')}
            menu=combo(list(templates))
            def load_template():
                if any((title.text(),checks.toPlainText(),rules.toPlainText())) and not ask(w,'替换草稿','用模板替换当前未保存的内容？','替换'):return
                a,b,c=templates[menu.currentText()]
                title.setText(a);checks.setPlainText(b);rules.setPlainText(c)
            w.layout().addWidget(add(box('h',0,8),(menu,1),button('应用模板',None,load_template,'soft')))
        for label,field in [('目标名称',title),('达成条件',checks),('限制（可选）',rules)]:w.field(label,field)
        def save():
            args={'goal_id':g['gid']} if g else {}
            if rules.toPlainText().strip():args['rules']=rules.toPlainText()
            obj=self.api('goal_save',revision=g.get('rev',0),title=title.text(),criteria=checks.toPlainText(),**args)
            self.refresh()
            self.target.setCurrentIndex(self.target.findData(obj['gid']))
            self.page.setCurrentIndex(1)
        w.finish('保存目标',save)

    def transition(self,state):
        g=self.g
        if not ask(self,'确认目标状态',g['title']+' → '+STATUS[state],'确认'):return
        self.api('goal_save',goal_id=g['gid'],revision=g['rev'],title=g['title'],criteria=g['criteria'],
                 state=state,**({'rules':g['rules']} if g['rules'] else {}))
        self.refresh()

    def note(self,replace=False,binding=False):
        old=self.notes[self.pick.currentIndex()] if replace else {}
        w=Form(self,'提议一条共享记录',522)
        kind=combo(list(KINDS.values()),list(KINDS).index(old.get('kind','fact')))
        body=text_area(old.get('body',''),'仅填写本次可共享的信息',106)
        source=QLineEdit(old.get('source',''))
        task=QLineEdit(old.get('task') or '')
        if not old and not binding and self.owner.cur and self.owner.cur['task']['project']==self.key:
            task.setText(self.owner.cur['task']['id'])
        for title,field in [('类别',kind),('内容',body),('来源与适用范围',source),('关联任务编号（可选）',task)]:w.field(title,field)
        def save():
            args=dict(project=self.key,kind=list(KINDS)[kind.currentIndex()],body=body.toPlainText(),source=source.text())
            if task.text().strip():args['id']=task.text()
            if self.gid():args['goal_id']=self.gid()
            if old:args['replaces']=old['k']
            m.validate('project_note_propose',args)
            with m.connect(self.owner.path,True) as c:
                if binding:
                    r=m.one(c,'SELECT * FROM references_local WHERE project=? AND path=? AND status=?',self.key,self.pick.currentText(),'ok')
                    args['binding']=str(r['k'])+':'+r['digest']
                journal.handle(m,c,'user','project_note_propose',args)
            self.page.setCurrentIndex(2)
            self.render()
        w.finish('保存候选',save)

    def filter(self):
        self.accept()
        self.owner.reset()
        self.owner.change('proj',self.key)

    def open_task(self):
        if self.pick.count():
            self.accept()
            self.owner.reset(self.pick.currentData())

    def dispatch(self):
        self.filter()
        self.owner.create(self.gid())
