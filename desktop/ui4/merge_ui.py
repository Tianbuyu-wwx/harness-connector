# SPDX-License-Identifier: GPL-3.0-only
"""Local multi-copy review. Conflict choices only affect the in-memory preview."""
from pathlib import Path
import shlex
from PyQt5 import sip
from PyQt5.QtCore import Qt,QTimer
from PyQt5.QtGui import QTextCursor,QTextCharFormat,QColor
from PyQt5.QtWidgets import QDialog,QPlainTextEdit,QVBoxLayout,QScrollArea,QGridLayout,QStackedWidget,QCheckBox
from desk_ui import *
from panels import ACTOR,skin,combo,Highlights,OFF,agent_choice,clip
from move_ui import Job
import multi_merge as mm
import copies

def editor(name,role='plain'):
    w=QPlainTextEdit();w.setReadOnly(True);w.setFont(font(14,400,True));w.setAccessibleName(name)
    w.setMinimumHeight(40);w.setMinimumWidth(0);w.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Ignored)
    w.setTabChangesFocus(True);w.setTabStopDistance(w.fontMetrics().horizontalAdvance(' ')*4)
    w.setStyleSheet('QPlainTextEdit{background:'+('#f7f8fc' if role=='plain' else 'transparent')+';border:0;color:#202b49;border-radius:7px;padding:6px 9px;}')
    return w

def code(w,value,original,before,after):
    main=value.removesuffix('\n').split('\n') if value.strip('\n') else ['（插入空行）' if value else '（此处删除）']
    if value and not value.endswith('\n') and original.endswith('\n'):main[-1]+='  ⟵ 无行尾换行'
    elif value.endswith('\n') and original and not original.endswith('\n'):main[-1]+='  ⟵ 新增行尾换行'
    w.setPlainText('\n'.join(before+main+after))
    cur=w.textCursor();muted=QTextCharFormat();muted.setForeground(QColor('#677592'))
    for i in (*range(len(before)),*range(len(before)+len(main),len(before)+len(main)+len(after))):
        cur.setPosition(w.document().findBlockByNumber(i).position())
        cur.movePosition(QTextCursor.EndOfBlock,QTextCursor.KeepAnchor);cur.setCharFormat(muted)
    # Highlight the actual character span even when both variants replace a long line.
    mark=QTextCharFormat()
    mark.setBackground(QColor('#ceefdf'));mark.setForeground(QColor('#005339'))
    if not value:mark.setBackground(QColor('#ffe3df'));mark.setForeground(QColor('#ab3834'))
    lines=original.split('\n')
    for i,part in enumerate(main):
        if not part:continue
        a=lines[i] if i<len(lines) else '';l=0;t=0
        while l<min(len(a),len(part)) and a[l]==part[l]:l+=1
        while t<min(len(a),len(part))-l and a[-t-1]==part[-t-1]:t+=1
        if len(part)==l+t:continue
        block=w.document().findBlockByNumber(len(before)+i)
        if not block.isValid():break
        for j,mode in ((l,QTextCursor.MoveAnchor),(len(part)-t,QTextCursor.KeepAnchor)):
            cur.setPosition(block.position()+len(part[:j].encode('utf-16-le'))//2,mode)
        cur.setCharFormat(mark)
    cur.setPosition(w.document().findBlockByNumber(len(before)).position())
    w.setTextCursor(cur)
    def focus_code():
        if not sip.isdeleted(w):w.centerCursor()
    QTimer.singleShot(0,focus_code)

def trim(w,value,space):
    w.setToolTip(value)
    w.setText(w.fontMetrics().elidedText(value,Qt.ElideMiddle,max(90,space)))

def locus(h):
    a,b=h['start'],h['end']
    if a==b:return '第 '+str(a+1)+' 行前插入'
    return '第 '+(str(b) if b==a+1 else f'{a+1}–{b}')+' 行'

def scroll(w):
    port=QScrollArea();port.setWidgetResizable(True);port.setFrameShape(QFrame.NoFrame)
    port.setStyleSheet('QScrollArea{background:transparent;border:0;}')
    port.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);port.setWidget(w)
    return port

class Merge(QDialog):
    def __init__(self,owner):
        super().__init__(owner)
        self.setWindowTitle('合并改动 · 三端任务中心');self.setWindowIcon(owner.windowIcon())
        self.setAttribute(Qt.WA_DeleteOnClose);self.setStyleSheet('QDialog{background:white;}'+skin)
        self.db=owner.db;self.snap=owner.snapshot;self.idx=owner.idx;self.job=None;self.busy=''
        self.cmd=owner.command.currentData();self.end=owner.endpoint.currentData()
        self.plan=None;self.output=None;self.choices={};self.buttons={};self.result_data=None;self.pos=0
        self.rows=self.snap['rows'];self.dest=self.rows[self.idx]['root']
        self.sources=[j for j,x in enumerate(self.rows) if j!=self.idx and mm.available(x)]
        self.sources=self.sources[:11]
        geo=self.screen().availableGeometry()
        self.setMinimumSize(min(685,geo.width()-24),min(580,geo.height()-50))
        self.resize(min(1060,geo.width()-42),min(745,geo.height()-65))
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        self.folder=clip(txt('',13,500,MUTED));self.count=txt('',13,600,ACCENT)
        self.choose=button('选择来源','sliders-horizontal',self.show_sources,'soft',h=34)
        layout.addWidget(add(box('h',(21,12,21,12),10),glyph('workflow',ACCENT,22),txt('合并改动',20,700),8,(self.folder,1),self.choose))
        layout.addWidget(line())
        body=box('v',(21,13,21,10),11);self.body=body.layout()
        self.status=clip(txt('',14,600,INK));self.detail=clip(txt('',12,400,MUTED))
        self.ribbon=add(box('h',(14,10,14,10),11,'#f3f2ff',10),glyph('layers-3',ACCENT,19),(add(box('v',0,4),self.status,self.detail),1),self.count)
        self.stack=QStackedWidget()
        self.sourcesPage=box('v',0,9)
        self.boxes={};srcs=box('v',(0,0,8,0),6);srcs.setStyleSheet('background:white;')
        for j,row in enumerate(self.rows):
            if j==self.idx:continue
            item=QCheckBox(self.short('c'+str(j)));item.setFont(font(13,600));item.setChecked(j in self.sources)
            item.setEnabled(mm.available(row));item.setToolTip(row['root']);self.boxes[j]=item
            label=clip(txt(row['root'],13,400,MUTED));label.setToolTip(row['root'])
            hint=str(row['changed'])+' 个文件不同' if item.isEnabled() else '无法读取'
            add(srcs,add(box('h',(10,8,10,8),12,PAPER,8,LINE),item,(label,1),txt(hint,12,450,MUTED)))
        srcs.layout().addStretch(1)
        self.acceptSources=button('更新合并预览','check',self.use_sources,'primary')
        add(self.sourcesPage,txt('勾选要带入改动的目录',16,650),txt('目标目录和待审工作副本始终参与。更换来源后会重新计算冲突。',13,400,MUTED),
            (scroll(srcs),1),add(box('h',0,8),None,self.acceptSources))
        self.conflictPage=box('v',0,9)
        self.jump=combo([]);self.jump.setAccessibleName('冲突位置');self.jump.currentIndexChanged.connect(self.goto)
        self.prev=button('','chevron-left',lambda:self.goto(self.pos-1),'soft','上一处冲突',34)
        self.next=button('','chevron-right',lambda:self.goto(self.pos+1),'soft','下一处冲突',34)
        self.base=editor('共同基准');self.base.setMaximumHeight(100)
        self.cards=QWidget();self.cards.setObjectName('cards');self.cards.setStyleSheet('QWidget#cards{background:white;}')
        self.locations=[]
        self.grid=QGridLayout(self.cards);self.grid.setContentsMargins(0,0,0,0);self.grid.setSpacing(11)
        self.port=scroll(self.cards)
        self.baseLabel=txt('共同基准',13,600,MUTED)
        self.baseRow=add(box('h',0,12),self.baseLabel,(self.base,1))
        add(self.conflictPage,add(box('h',0,8),txt('选择要保留的代码',16,650),6,(self.jump,1),self.prev,self.next),self.baseRow,(self.port,1))
        self.previewPage=box('v',0,9)
        self.file=combo([]);self.file.setAccessibleName('合并文件');self.file.currentIndexChanged.connect(self.diff)
        self.mode=combo(['与目标目录对比','与合并基准对比','查看完整代码'])
        self.mode.setAccessibleName('预览方式');self.mode.setFixedWidth(163);self.mode.currentIndexChanged.connect(self.diff)
        self.change=button('改选冲突','history',self.revisit,'soft',h=34)
        self.diffBox=editor('确认后参与测试的改动');self.highlighter=Highlights(self.diffBox.document())
        self.report=None
        self.summaryLink=button('检查跨文件调用','workflow',self.show_check,'tint',h=32)
        add(self.previewPage,add(box('h',0,10),txt('合并结果',16,650),(self.file,1),self.mode,self.change),self.summaryLink,(self.diffBox,1))
        self.info=editor('操作提示')
        for w in (self.conflictPage,self.previewPage,self.sourcesPage,self.info):self.stack.addWidget(w)
        self.command=combo([]);self.command.setAccessibleName('合并后运行的命令');self.command.currentIndexChanged.connect(self.action)
        self.endpoint=agent_choice([]);self.endpoint.setMinimumWidth(144);self.endpoint.setAccessibleName('运行测试的端')
        self.steps=add(box('h',0,10),txt('合并后',13,600),(self.command,1),self.endpoint)
        add(body,self.ribbon,(self.stack,1),self.steps)
        layout.addWidget(body,1);layout.addWidget(line())
        self.note=clip(txt('',12,450,MUTED))
        self.back=button('返回对比',None,self.reject,'soft',h=37)
        self.ok=button('合并并运行测试','arrow-right',self.commit,'primary',h=37)
        layout.addWidget(add(box('h',(21,11,21,11),10),(self.note,1),self.back,self.ok))
        self.load()
    def short(self,name):
        if name=='pending':return '待审工作副本'
        if name=='confirmed':return '上次合并结果'
        j=self.idx if name=='target' else int(name[1:])
        path=Path(self.rows[j]['root'])
        tag='目标' if name=='target' else ('当前' if not j else f'副本 {j}')
        return tag+' · '+path.drive.rstrip(':')+' 盘'
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if not hasattr(self,'note'):return
        self.body.setSpacing(7 if self.height()<660 else 11)
        self.body.setContentsMargins(20,7 if self.height()<660 else 13,20,7 if self.height()<660 else 10)
        self.fit()
        QTimer.singleShot(0,self.fit)
    def fit(self):
        if sip.isdeleted(self):return
        trim(self.folder,'目标   '+self.dest,self.width()-308)
        for w in self.locations:
            if not sip.isdeleted(w):trim(w,w.toolTip(),max(80,w.width()-4))
        for w in (self.status,self.detail,self.note):
            if w.toolTip():trim(w,w.toolTip(),max(100,w.width()-5))
        for w in (self.file,self.jump):
            w.blockSignals(True)
            for j in range(w.count()):
                s=w.itemData(j,Qt.ToolTipRole)
                if s:w.setItemText(j,w.fontMetrics().elidedText(s,Qt.ElideMiddle,max(70,w.width()-57)))
            w.setToolTip(w.currentData(Qt.ToolTipRole) or '')
            w.blockSignals(False)
    def reject(self):
        if self.busy!='commit':super().reject()
    def closeEvent(self,e):
        if self.busy=='commit':e.ignore()
        else:super().closeEvent(e)
    def say(self,s,bad=False):
        self.note.setStyleSheet('color:'+(OFF if bad else MUTED)+';background:transparent;')
        trim(self.note,s,self.width()-378)
    def block(self,stage):
        self.busy=stage;self.ok.setEnabled(False);self.stack.setEnabled(not stage)
        self.back.setEnabled(stage!='commit');self.choose.setEnabled(not stage)
        self.steps.setEnabled(not stage)
    def load(self):
        self.block('plan');self.steps.hide();self.stack.setCurrentWidget(self.info)
        self.info.setPlainText('正在核对文件、授权和各份代码的改动…')
        self.choices={};self.output=None;self.plan=None;self.count.clear()
        self.say('正在计算差异，磁盘文件保持原样。')
        db,snap,idx,sources=self.db,self.snap,self.idx,list(self.sources)
        self.job=Job(lambda:mm.prepare(db,snap,idx,sources),self.ready)
    def ready(self):
        job=self.job;stage=self.busy;self.job=None;self.block('')
        if job.failure:
            self.info.setPlainText(job.failure+'\n\n请返回对比并重新查找，或调整参与合并的来源。')
            self.stack.setCurrentWidget(self.info);self.steps.hide();self.plan=None;self.output=None
            self.say('未提交合并。请核对后再试。',True);self.count.clear()
            self.status.setText('合并已暂停');self.status.setToolTip('合并已暂停')
            self.detail.setText('文件或权限需要重新核对。');self.detail.setToolTip(self.detail.text());return
        if stage=='check':
            self.show_report(job.result)
            return
        if stage=='commit':
            self.result_data=job.result;self.accept();return
        self.plan=p=job.result;self.pos=0
        self.configure()
        if p['conflicts']:self.goto(0)
        else:self.preview()
    def configure(self):
        p=self.plan;cmd=self.command.currentData() if self.command.count() else self.cmd
        self.mode.blockSignals(True);self.mode.setCurrentIndex(0)
        while self.mode.count()>3:self.mode.removeItem(3)
        for name in p['versions']:
            if name=='pending' and not self.snap['pending']:continue
            self.mode.addItem('仅看'+self.short(name),name)
            self.mode.setItemData(self.mode.count()-1,p['names'][name],Qt.ToolTipRole)
        self.mode.blockSignals(False)
        end=self.endpoint.currentData() or self.end
        self.command.blockSignals(True);self.command.clear();self.endpoint.clear()
        if p['ends'] and not p['paused']:
            for label,argv in p['updated'].items():
                self.command.addItem('运行测试   ·   '+label,label)
                self.command.setItemData(self.command.count()-1,'python '+shlex.join(argv),Qt.ToolTipRole)
        self.command.addItem('仅保存到工作副本','')
        wanted=self.command.findData(cmd if cmd is not None else p['default'])
        self.command.setCurrentIndex(wanted if wanted>=0 else self.command.count()-1)
        for actor in p['ends']:self.endpoint.addItem(icon(actor,s=21),ACTOR[actor],actor)
        if end in p['ends']:self.endpoint.setCurrentIndex(self.endpoint.findData(end))
        self.command.blockSignals(False);self.steps.show()
    def banner(self):
        p=self.plan;total=len(p['conflicts']);remaining=total-len(self.choices)
        self.count.setText(str(remaining)+' 处待选' if remaining else ('已解决 '+str(total)+' 处冲突' if total else '无文本冲突'))
        self.count.setStyleSheet('background:transparent;color:'+(OFF if remaining else GREEN)+';')
        caption=f"{len(p['inputs'])} 个目录   ·   {p['automatic']} 处独立改动自动合并"
        if self.snap['pending']:caption+='   ·   含待审代码'
        trim(self.status,caption,self.width()-245)
        items=[self.short(name) for name,_,_,_ in p['inputs']]
        note='   /   '.join(items)
        if p['readonly']:note+='   ·   只读文件沿用目标版本'
        if p['skipped']:note+='   ·   已识别上次合并的内容'
        trim(self.detail,note,self.width()-245)
        self.action();QTimer.singleShot(0,self.fit)
    def show_sources(self):
        if self.stack.currentWidget()==self.sourcesPage and self.plan:
            if self.output:self.preview()
            else:self.goto(self.pos)
            return
        for i,box in self.boxes.items():box.setChecked(i in self.sources)
        self.stack.setCurrentWidget(self.sourcesPage);self.ok.setEnabled(False);self.steps.hide()
        self.say('不需要的备份可以取消勾选。')
    def use_sources(self):
        selected=[j for j,c in self.boxes.items() if c.isChecked()]
        if len(selected)>11:self.say('请将目标以外的来源减少到 11 个以内。',True);return
        if selected==self.sources and self.plan:self.show_sources()
        else:self.sources=selected;self.load()

    def goto(self,pos):
        if self.busy or not self.plan or not 0<=pos<len(self.plan['conflicts']):return
        self.output=None;self.pos=pos;self.steps.show();self.stack.setCurrentWidget(self.conflictPage)
        self.jump.blockSignals(True);self.jump.clear()
        for j,(path,h) in enumerate(self.plan['conflicts']):
            s=('已选' if (path,h['id']) in self.choices else '待选')+f'   {j+1} / {len(self.plan["conflicts"])}    '+path+'   ·   '+locus(h)
            self.jump.addItem(s);self.jump.setItemData(j,s,Qt.ToolTipRole)
        self.jump.setCurrentIndex(pos);self.jump.blockSignals(False)
        self.prev.setEnabled(pos>0);self.next.setEnabled(pos+1<self.jump.count())
        k,h=self.plan['conflicts'][pos];self.buttons={}
        self.base.setPlainText(h['base'].removesuffix('\n') or ('（在这里插入新行）' if h['start']==h['end'] else '（空行）'))
        self.base.setFixedHeight(min(86,27+max(1,len(h['base'].splitlines()))*19))
        self.locations=[]
        lines=self.plan['bases'][k].decode('utf-8-sig').replace('\r\n','\n').split('\n')
        before=lines[max(0,h['start']-5):h['start']]
        after=lines[h['end']:h['end']+5]
        while self.grid.count():
            w=self.grid.takeAt(0).widget();w.hide();w.deleteLater()
        picked=self.choices.get((k,h['id']))
        for j,o in enumerate(h['options']):
            names=o['sources'];tag='、'.join(self.short(v) for v in names)
            location='\n'.join('来自三端任务中心的待审改动' if v=='pending' else self.plan['names'][v] for v in names)
            selected=picked in names
            card=box('v',(12,10,12,11),7,'#f0fbf6' if selected else '#f8f9fd',9,'#50ba96' if selected else '#dce1ee')
            card.setMinimumHeight(152);card.setMinimumWidth(0)
            heading=clip(txt(tag,14,650,GREEN if selected else INK));heading.setToolTip(location)
            title=txt('已保留' if selected else f'方案 {j+1}',12,550,GREEN if selected else MUTED)
            label=clip(txt(location.replace('\n','  /  '),12,400,MUTED));label.setToolTip(location)
            self.locations.append(label);label.setToolTip(location.replace('\n','  /  '))
            edit=editor(tag,'option');code(edit,o['text'],h['base'],before,after)
            caption='已选择此版本' if selected else ('保留 '+self.short(names[0]) if len(names)==1 else '保留这份代码')
            if not o['text']:caption='已选择删除' if selected else '采用此处删除'
            b=button(caption,'check' if selected else None,lambda who=names[0],pos=pos:self.pick(pos,who),'tint' if selected else 'soft',location,h=34)
            if not selected:b.setStyleSheet(b.styleSheet()+' QPushButton{color:#4238bd;border:1px solid #b9b6ea;} QPushButton:hover{background:#ebe9ff;}')
            for name in names:self.buttons[name]=b
            add(card,add(box('h',0,8),(heading,1),title),label,(edit,1),b)
            if len(h['options'])==3:self.grid.addWidget(card,0,j,1,1)
            else:self.grid.addWidget(card,j//2,j%2,1,2 if j%2==0 and j+1==len(h['options']) else 1)
        self.port.verticalScrollBar().setValue(0);self.banner()
    def pick(self,pos,name):
        if self.busy or pos!=self.pos or self.stack.currentWidget()!=self.conflictPage:return
        k,h=self.plan['conflicts'][pos];self.choices[k,h['id']]=name
        for offset in range(1,len(self.plan['conflicts'])+1):
            j=(pos+offset)%len(self.plan['conflicts'])
            k,h=self.plan['conflicts'][j]
            if (k,h['id']) not in self.choices:self.goto(j);return
        self.preview()
    def revisit(self):
        self.goto(self.pos)
    def preview(self):
        self.steps.show()
        try:self.output=mm.resolve(self.plan,self.choices)
        except ValueError as e:
            self.say(str(e),True);self.ok.setEnabled(False);return
        self.mode.blockSignals(True);self.mode.setCurrentIndex(0);self.mode.blockSignals(False)
        self.stack.setCurrentWidget(self.previewPage)
        self.change.setVisible(bool(self.plan['conflicts']))
        self.file.blockSignals(True);old=self.file.currentData();self.file.clear()
        items=sorted(self.output['items'],key=lambda i:(i[2]==i[3],not i[1]))
        for i,(k,edit,raw,val) in enumerate(items):
            s=('待写回' if raw!=val else '已一致' if edit else '只读')+'   ·   '+k
            self.file.addItem(s,k);self.file.setItemData(i,s,Qt.ToolTipRole)
        self.file.setCurrentIndex(max(0,self.file.findData(old)));self.file.blockSignals(False)
        self.diff();self.banner()
        self.report=None
        self.summaryLink.setText('  正在核对跨文件调用…')
        self.block('check')
        data={k:v for k,_,_,v in self.output['items']}
        base=self.plan['bases']
        import contracts
        self.job=Job(lambda:contracts.check(data,base),self.ready)
    def show_report(self,report):
        self.report=report
        count=len(report['issues'])
        if count:
            caption=f'发现 {count} 处风险   ·   查看定位'
            self.summaryLink.setStyleSheet('QPushButton{color:#9d410c;background:#fff1de;text-align:left;border:1px solid #f6d8b0;border-radius:7px;padding:0 12px;} QPushButton:hover{background:#ffe6c3;}')
        else:
            caption=f"静态检查了 {report['checked']} 个 Python 文件   ·   未发现已知接口冲突" if report['checked'] else '没有可检查的 Python 文件'
            if report['skipped']:caption+=f"  ·  跳过 {len(report['skipped'])} 个文件"
            self.summaryLink.setStyleSheet('QPushButton{color:#455581;background:#f2f4fa;text-align:left;border:0;border-radius:7px;padding:0 12px;} QPushButton:hover{background:#e7eafa;}')
        self.summaryLink.setText('  '+caption);self.summaryLink.setAccessibleName(caption)
        self.summaryLink.setToolTip('按批准的 Python 文件核对函数调用、返回字段和解包数量。静态分析不能替代真实测试。')
        self.action()
        if count:self.show_check()
    def show_check(self):
        if not self.report or self.busy:return
        ix=self.mode.findData('__analysis__')
        if ix<0:
            self.mode.addItem('跨文件检查','__analysis__');ix=self.mode.count()-1
        self.mode.setCurrentIndex(0 if ix==self.mode.currentIndex() else ix)
    def diff(self,*_):
        if not self.output:return
        key=self.file.currentData();item=next(x for x in self.output['items'] if x[0]==key)
        _,_,raw,val=item;mode=self.mode.currentIndex()
        self.file.setToolTip(self.file.currentData(Qt.ToolTipRole) or '')
        if self.report and self.report['issues']:
            count=len(self.report['issues'])
            link='查看合并差异' if self.mode.currentData()=='__analysis__' else '查看定位'
            caption=f'跨文件检查发现 {count} 处风险   ·   '+link
            self.summaryLink.setText('  '+caption);self.summaryLink.setAccessibleName(caption)
        if self.mode.currentData()=='__analysis__':
            if not self.report:return
            lines=[]
            for n,x in enumerate(self.report['issues'],1):
                content={j[0]:j[3] for j in self.output['items']}
                def snippet(path,n):
                    raw=content.get(path,b'').decode('utf-8-sig').splitlines()
                    return '    '+raw[n-1].strip()[:320] if 0<n<=len(raw) else ''
                lines+=[f"{n}   {x['summary']}",'',f"调用   {x['file']}   第 {x['line']} 行",snippet(x['file'],x['line'])]
                if x['kind']!='syntax':lines+=['',f"定义   {x['origin']}   第 {x['defined']} 行",snippet(x['origin'],x['defined'])]
                lines+=['','建议   '+x['hint'],'']
            if not lines:lines=['暂未发现已知的 Python 跨文件调用问题。','检查范围包括静态导入、命名参数、部分返回字段和解包数量。','动态调用和业务规则仍需实际运行测试。']
            if self.report['skipped']:lines+=['未完整检查']+self.report['skipped']
            s='\n'.join(lines)
        elif mode>2:
            src=self.mode.currentData()
            s=copies.diff(self.plan['bases'].get(key,raw),self.plan['versions'][src][key],'合并基准',self.short(src)+' · 此来源单独的改动')
        elif mode==2:s=val.decode('utf-8-sig')
        elif mode==1:s=copies.diff(self.plan['bases'].get(key,raw),val,'合并基准','合并后用于测试')
        else:s=copies.diff(raw,val,self.short('target'),'合并后用于测试')
        self.diffBox.setPlainText(s)
    def action(self,*_):
        if not self.plan or self.busy:return
        cmd=self.command.currentData();self.endpoint.setVisible(bool(cmd))
        self.command.setToolTip(self.command.currentData(Qt.ToolTipRole) or '仅保存到工作副本')
        ready=self.output is not None and self.stack.currentWidget()==self.previewPage
        revisit=not ready and self.stack.currentWidget()==self.conflictPage and len(self.choices)==len(self.plan['conflicts'])
        name=('合并并运行测试' if cmd else '保存合并结果') if ready else ('返回预览' if revisit else '请先选择代码')
        self.ok.setText('  '+name);self.ok.setAccessibleName(name);self.ok.setEnabled(ready or revisit)
        if ready and self.report and self.report['issues']:
            self.say('建议先复验。测试通过前不会写回磁盘。',True)
        elif ready:self.say(f"{self.output['pending']} 个文件待写回。审核前不会修改磁盘。")
        else:self.say('每处选一份。选完可预览结果，也可以改选。')
    def commit(self):
        if not self.busy and self.stack.currentWidget()==self.conflictPage and self.ok.isEnabled():
            self.preview();return
        if not self.ok.isEnabled() or not self.output or self.busy:return
        db,p,answers=self.db,self.plan,dict(self.choices)
        cmd,end=self.command.currentData(),self.endpoint.currentData()
        self.block('commit');self.say('正在重新核对全部来源、目标和授权…')
        self.job=Job(lambda:mm.apply(db,p,answers,cmd,end),self.ready)
