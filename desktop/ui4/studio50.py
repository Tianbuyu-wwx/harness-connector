# SPDX-License-Identifier: GPL-3.0-only
"""Single project view for local verification, staging, approval and undo."""
from pathlib import Path
import json,difflib,html,os
from PyQt5.QtWidgets import QDialog,QVBoxLayout,QPlainTextEdit,QTextBrowser,QStackedWidget,QSpinBox,QFileDialog,QMessageBox
from desk_ui import *
from panels import combo,skin,Highlights,ask,ACTOR
from move_ui import Job,delta
import context50 as ctx,release50 as rel,center as m,project_ops as ops
from project_ops import check
def esc(v):return html.escape(str(v)).replace('\n','<br>')
def section(name,body):
    return '<p style="margin:12px 0 5px;color:#4f45c5;font-size:13px"><b>'+esc(name)+'</b></p><p style="margin:0 0 16px;line-height:145%;color:#31405b">'+esc(body)+'</p>'
def read_group(plan,path):
    folder=Path(path);items=[]
    for x in plan['rows']:
        k=x['path']
        if not x['editable'] or not (folder/k).exists():continue
        b=ops.on_disk(folder,k)[1]
        if b==x['current']:continue
        a=x['current'];before=a.decode('utf-8-sig').replace('\r\n','\n');after=b.decode('utf-8-sig').replace('\r\n','\n')
        if before==after:continue
        left=before.splitlines(True);right=after.splitlines(True);lo=tail=0
        while lo<min(len(left),len(right)) and left[lo]==right[lo]:lo+=1
        while tail<min(len(left),len(right))-lo and left[-1-tail]==right[-1-tail]:tail+=1
        lo=max(0,lo-2);tail=max(0,tail-2)
        old=''.join(left[lo:len(left)-tail]);new=''.join(right[lo:len(right)-tail])
        item=dict(file=k,start=lo+1,lines=max(1,len(left)-tail-lo),before=old,after=new,sha256=ops.sha(a))
        check(item['lines']<=200 and max(len(old),len(new))<=14000,'改动跨度较大，请拆分 '+k)
        value=ops.update_file(m,a,item,old,new)
        check(value.decode('utf-8-sig').replace('\r\n','\n')==after,'修改内容不完整')
        items.append((item,value))
    check(items,'所选目录中没有可合入的已授权文本变化。请选择含相同相对路径的项目根目录。')
    return items
class Studio(QDialog):
    def __init__(self,owner,key=None,index=0):
        super().__init__(owner);self.owner=owner;self.db=owner.path;self.job=None;self.obj=self.plan=None
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle('项目工作台 · 三端工作台');self.setStyleSheet(skin);self.setAutoFillBackground(True)
        self.setMinimumSize(580,485);self.resize(min(930,owner.width()),min(726,owner.height()))
        self.keys=[k for k in owner.projects if k!='inbox']
        self.select=combo([owner.projects[k]['title'] for k in self.keys],self.keys.index(key) if key in self.keys else 0)
        self.select.setAccessibleName('选择项目')
        self.refresh=button('刷新','refresh-cw',self.reload,'ghost')
        bar=add(box('h',0,12),glyph('layers-3',ACCENT,22),txt('项目工作台',19,700),12,(self.select,1),self.refresh)
        self.tab=tabs(['项目校准','联合验收']);self.tab.setCurrentIndex(index)
        self.scope=txt('',12,400,MUTED);self.scope.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.scope.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        self.head=txt('',18,700);self.badge=txt('',13,600,ACCENT)
        self.sub=txt('',13,400,MUTED,True)
        self.hero=add(box('v',16,6,'#f4f4ff',10),add(box('h',0,6),(self.head,1),self.badge),self.sub)
        self.head.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.pages=QStackedWidget();self.read=QTextBrowser();self.read.setOpenLinks(False)
        self.read.setStyleSheet('QTextBrowser{border:0;background:white;padding:0 8px;font-size:14px}')
        self.pages.addWidget(self.read)
        self.cmd=combo([]);self.end=combo([]);self.end.setFixedWidth(148);self.end.setIconSize(QSize(20,20));self.minimum=QSpinBox();self.minimum.setRange(1,100000);self.minimum.setFixedSize(84,34)
        self.minimum.setAccessibleName('最低通过用例数');self.cmd.setAccessibleName('测试命令');self.end.setAccessibleName('执行端')
        self.diff=QPlainTextEdit();self.diff.setReadOnly(True);self.diff.setFont(font(13,400,True))
        self.diff.setStyleSheet('QPlainTextEdit{padding:9px;border:1px solid #e3e6ef;background:#fafbfe;border-radius:8px;}')
        self.colors=Highlights(self.diff.document())
        self.importer=button('从副本导入','folder-open',self.select_dir,'ghost','仅预览授权文件，不会删除缺失文件',31)
        self.fileCount=txt('',13,600)
        self.controls=add(box('h',0,8),txt('命令',13,500,MUTED),(self.cmd,2),txt('至少通过',13,500,MUTED),self.minimum,txt('项',13,500,MUTED),(self.end,1))
        self.pages.addWidget(add(box('v',0,8),self.controls,add(box('h',0,4),self.fileCount,None,self.importer),(self.diff,1)))
        self.status=txt('',12,500,MUTED,True)
        self.act=button('确认','circle-check',self.primary,'primary')
        self.aux=button('复核','refresh-cw',self.other,'soft')
        self.back=button('关闭',None,self.reject,'ghost')
        self.bar=add(box('h',0,8),self.back,None,self.aux,self.act)
        container=add(box('v',(23,19,23,15),10,PAPER),bar,add(box('h',0,6),self.tab,(self.scope,1)),self.hero,(self.pages,1),self.status,line(),self.bar)
        lay=QVBoxLayout(self);lay.setContentsMargins(0,0,0,0);lay.addWidget(container)
        self.select.currentIndexChanged.connect(self.reload);self.tab.currentChanged.connect(self.reload)
        self.cmd.currentTextChanged.connect(self.check_gate);self.minimum.valueChanged.connect(self.check_gate)
        for btn in self.findChildren(QPushButton):btn.setAutoDefault(False)
        self.reload()
    def reject(self):
        if self.job:return
        super().reject()
    def message(self,t,alert=False):
        self.status.setText(t);self.status.setStyleSheet('color:'+('#ae401d' if alert else MUTED)+';border:none;')
    def action(self,b,label,enabled=True):
        b.setVisible(bool(label));b.setEnabled(bool(label) and enabled);b.setText('  '+label);b.setAccessibleName(label)
    def run(self,fn,done,msg):
        if self.job:return
        self.message(msg)
        for w in (self.select,self.refresh,self.tab,self.bar,self.controls,self.importer):w.setEnabled(False)
        def finish():
            j=self.job;self.job=None
            for w in (self.select,self.refresh,self.tab,self.bar,self.controls,self.importer):w.setEnabled(True)
            if j.failure:
                if not self.obj and not self.plan:self.head.setText('暂时无法读取 · 请刷新')
                if self.obj:
                    self.obj=dict(self.obj,evidence={},level='本次未通过')
                    self.badge.setText('本次未通过');self.badge.setStyleSheet('color:#af3a26;background:transparent')
                    self.read.setHtml(section('本轮未通过',j.failure).replace('#4f45c5','#af3a26')+
                        section('当前项目目录',self.obj['card']['root'])+
                        section('下一步','请核对当前版本和所选文件。点击刷新重新读取资料，或重新核验。'))
                    self.action(self.act,'')
                    self.message('已保留项目卡、原文件和上一次有效交付。',True);return
                self.message(j.failure,True);return
            done(j.result)
        self.job=Job(fn,finish)
    def reload(self,*a):
        if self.job:return
        self.obj=self.plan=None;self.imports=[]
        self.key=self.select_key();idx=self.tab.currentIndex();self.pages.setCurrentIndex(idx)
        self.head.setText('正在读取项目');self.badge.clear();self.sub.clear();self.read.clear();self.diff.clear()
        self.scope.clear();self.fileCount.clear();self.importer.hide();self.controls.hide()
        self.action(self.act,'');self.action(self.aux,'')
        if not self.key:self.message('请先登记项目');return
        def read():
            if not idx:return ctx.assess(self.db,self.key)
            try:return rel.load(self.db,self.key)
            except ValueError as ex:return str(ex)
        self.run(read,self.render_group if idx else self.render_card,'核对当前项目，未启动模型或容器')
    def select_key(self):
        return self.keys[self.select.currentIndex()] if self.keys else None
    def render_card(self,o):
        self.obj=o;self.scope.setText(self.key+'   /   项目卡 v'+str(o['card']['rev']))
        self.head.setText(o['title']);self.badge.setText(o['level']);self.sub.setText(o['line'])
        self.badge.setStyleSheet('color:'+('#a04c14' if '未达到' in o['level'] else GREEN if o['evidence'] else MUTED)+';background:transparent')
        info=''
        if o['alerts']:info=section('需要留意','\n'.join(o['alerts'])).replace('#4f45c5','#a04c14')
        if o['changed']:
            info+=section('建议更新项目卡','按授权文件更新引用路径，保留项目说明和历史版本。')
        info+=''.join(section(*x) for x in o['facts'])+section('当前项目卡',o['card']['brief'])+section('项目目录',o['card']['root'])
        if o['changed']:info+=section('确认后保留的入口',o['args']['refs'])
        self.read.setHtml(info)
        self.action(self.act,'确认更新项目卡' if o['changed'] else '查看联合验收')
        self.action(self.aux,'核验文件摘要' if o['deep'] else '')
        self.message('已核验文件。项目卡在确认后更新，旧修订可回查。' if o['evidence'] and o['changed'] else '本次核验未修改项目资料。' if o['evidence'] else '按需核对本地入口。更新项目卡不会改写 Wiki 或项目文件。')
    def render_group(self,p):
        if isinstance(p,str):
            self.head.setText('尚未配置工程权限');self.sub.setText(p);self.badge.setText('只读')
            self.action(self.act,'打开项目权限');self.message('仅核对文档时无需新增授权。');return
        self.plan=p;g=p['g'];self.scope.setText(self.key+'   /   工作副本 v'+str(g['seq']))
        self.scope.setToolTip(g['root'])
        data=json.loads(g['commands']);rights=json.loads(g['rights'])
        self.cmd.clear();self.cmd.addItems(list(data))
        cert=p['cert']
        self.cmd.setCurrentText(cert['cmd'] if cert else 'verify')
        self.minimum.setValue(cert['proof']['minimum'] if cert else 1)
        self.ends=[k for k in m.ENDS if rights.get(k)=='full' or (not self.imports and rights.get(k)=='run')]
        self.end.clear()
        for k in self.ends:self.end.addItem(icon(k,s=18),ACTOR[k],k)
        self.controls.setVisible(p['mode']!='recover')
        self.importer.setVisible(p['mode']!='recover' and any(x['editable'] for x in p['rows']))
        self.importer.setText('  取消导入' if self.imports else '  从副本导入')
        proposed={x['file']:v for x,v in self.imports}
        files=[(x['path'],x['original'],proposed.get(x['path'],x['current'])) for x in p['rows']]
        files=[v for v in files if (v[1] or b'')!=v[2]]
        self.n=len(files)
        undo=p['mode']=='undo' and not self.imports
        if undo or p['mode']=='recover':
            with m.connect(self.db) as c:files=[(k,*v) for k,v in rel.entries(c,p['rec']).items()]
        self.fileCount.setText(('上次写回' if undo else '整组差异')+f'  ·  {len(files)} 个文件')
        details='\n\n'.join(k+'\n'+delta(a,b,k) for k,a,b in files)
        self.diff.setPlainText(details or '暂无待写回的改动。\n\n可以从另一个项目副本导入对应文件，或直接复验当前版本。\n\n授权范围\n'+'\n'.join(('可修改   ' if x['editable'] else '只读       ')+x['path'] for x in p['rows']))
        self.check_gate()
    def check_gate(self,*args):
        p=self.plan
        if not p or not hasattr(self,'n'):return
        undo=p['mode']=='undo' and not self.imports;recover=p['mode']=='recover'
        cert=p['cert'];ok=cert and self.cmd.currentText()==cert['cmd'] and self.minimum.value()<=cert['proof']['count'] and not self.imports
        run=bool(self.cmd.currentText() and self.end.currentData())
        self.head.setText('有未完成的写回' if recover else '已写回并核对文件' if undo else '待验证的修改' if self.imports else '审核本次改动' if self.n else '当前工作副本')
        self.badge.setText('需要恢复' if recover else cert['proof']['reason'] if ok else '待验收')
        self.badge.setStyleSheet('color:'+(GREEN if ok else '#a04c14')+';background:transparent')
        self.can_publish=bool(self.n and ok)
        self.sub.setText(('目标  '+p['g']['root'])+('   ·   '+cert['id'] if ok else ''))
        self.action(self.aux,'重新验收' if (undo or (self.n and ok)) and not recover else '',run)
        self.action(self.act,'恢复上次写回' if recover else '撤回整组' if undo else '审核整组写回' if self.n and ok else '修改并联合验收' if self.imports else '运行联合验收',bool(recover or undo or (self.n and ok) or run))
        self.message('按记录检查中断位置，外部改动会被保留。' if recover else '只撤回最近一组。目标已被修改时停止。' if undo else '命令与当前副本已核对。写回前备份全部文件，写回后逐项复核。' if ok else '不调用模型。无失败、无跳过且满足用例数才算通过。' if run else '请先授权命令和可执行此操作的端。',not run and not undo and not recover)
    def select_dir(self):
        if self.imports:self.imports=[];self.render_group(self.plan);return
        path=QFileDialog.getExistingDirectory(self,'选择待合入的副本根目录')
        if path:self.preview(path)
    def preview(self,path):
        def after(items):
            self.imports=items;self.render_group(self.plan)
        self.run(lambda:read_group(self.plan,path),after,'只读取同名的可编辑文件')
    def dispatch(self):
        args=self.plan,[v[0] for v in self.imports],self.cmd.currentText(),self.minimum.value(),self.end.currentData()
        def done(tid):
            self.accept();self.owner.reset(tid);self.owner.notice('已提交联合验收 · '+tid)
        self.run(lambda:rel.stage(self.db,*args),done,'正在复核权限和文件指纹')
    def other(self):
        if self.tab.currentIndex():self.dispatch()
        else:self.run(lambda:ctx.assess(self.db,self.key,True),self.render_card,'正在逐项核对文件摘要，保持本地只读')
    def primary(self):
        if not self.tab.currentIndex():
            if not self.obj['changed']:self.tab.setCurrentIndex(1);return
            self.run(lambda:ctx.confirm(self.db,self.obj),lambda x:self.reload(),'保存经确认的项目卡')
        elif not self.plan:
            from panels import Permit
            d=Permit(self.owner,self.db,self.key);d.exec_();self.reload()
        else:
            mode=self.plan['mode']
            if self.imports or (mode=='publish' and not self.can_publish):self.dispatch();return
            name={'undo':'撤回整组','publish':'备份并写回','recover':'恢复中断前状态'}[mode]
            if not ask(self,name,self.plan['g']['root']+'\n\n'+self.fileCount.text()+'\n请确认已核对全部差异。外部修改会中止操作。',name):return
            def done(s):
                self.reload();self.owner.notice(s)
            self.run(lambda:rel.apply(self.db,self.plan),done,'正在逐项校验，请勿关闭窗口')
