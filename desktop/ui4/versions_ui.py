# SPDX-License-Identifier: GPL-3.0-only
"""Desktop-only project version comparison. Switching and publishing are separate decisions."""
from pathlib import Path
from datetime import datetime
import shlex
from PyQt5 import sip
from PyQt5.QtCore import Qt,QTimer
from PyQt5.QtWidgets import QDialog,QPlainTextEdit,QVBoxLayout,QFileDialog,QAbstractItemView
from desk_ui import *
from panels import ACTOR,skin,combo,put,table,Highlights,OFF,agent_choice,clip
from move_ui import Job
import copies,relocate

def launch(owner,db,key,done,snapshot=None,cmd='',end=''):
    win=getattr(owner,'versions',None)
    if win and not sip.isdeleted(win) and win.isVisible():win.raise_();return
    win=Versions(owner,db,key,snapshot,cmd,end)
    owner.versions=win
    win.accepted.connect(lambda:done(win.result_data))
    win.open()

class Versions(QDialog):
    def __init__(self,parent,db,key,snapshot=None,cmd='',end=''):
        super().__init__(parent)
        self.setWindowTitle('项目版本对比 · 三端任务中心')
        self.setWindowIcon(QIcon(str(Path(__file__).parent/'mark.svg')))
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setStyleSheet('QDialog{background:white;}'+skin+'QTableWidget::item:selected{background:#eeecff;color:#39339b;}QTableWidget:focus{outline:none;border:1px solid #bab7ea;}')
        self.busy='';self.job=None;self.key=key;self.db=db;self.snapshot=snapshot;self.view=None;self.result_data=None
        self.idx=-1;self.chosen=False;self.manual=None;self.cmd=cmd;self.end=end;self.previous=None
        geo=self.screen().availableGeometry()
        self.setMinimumSize(min(685,geo.width()-24),min(580,geo.height()-50))
        self.resize(min(1040,geo.width()-42),min(807,geo.height()-65))
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        name=clip(txt(key,14,550,MUTED));name.setToolTip(key)
        self.folder=button('添加目录','folder-open',self.add_root,'soft','核对其它位置的项目副本',34)
        self.reload=button('重新查找','refresh-cw',lambda:self.load(full=True),'ghost',h=34)
        layout.addWidget(add(box('h',(22,12,21,11),10),glyph('layers-3',ACCENT,23),txt('对比项目版本',20,700),8,(name,1),self.reload,self.folder))
        layout.addWidget(line())
        body=box('v',(22,12,22,10),9);self.body=body.layout()
        self.title=clip(txt('正在比较已授权文件…',14,650,ACCENT))
        self.why=clip(txt('只读检查，不写入任何目录。',12,450,MUTED))
        self.grid=table(['版本','项目文件夹','与原文不同','最近修改','测试记录'],[101,None,128,126,131],42)
        self.grid.setAccessibleName('项目副本与测试状态');self.grid.setTextElideMode(Qt.ElideMiddle)
        self.grid.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.grid.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Ignored);self.grid.setMinimumHeight(94)
        self.grid.currentCellChanged.connect(self.select);self.grid.cellClicked.connect(self.clicked)
        self.tabs=tabs(['磁盘差异','待审合入','确认后内容','测试与权限'])
        self.tabs.currentChanged.connect(self.render)
        self.file=combo([]);self.file.setAccessibleName('比较文件');self.file.currentIndexChanged.connect(self.render)
        self.base=combo([]);self.base.setAccessibleName('比较基准');self.base.currentIndexChanged.connect(self.compare)
        self.vs=txt('对比',13,550,MUTED)
        self.details=add(box('h',0,9),(self.file,10),self.vs,(self.base,10))
        self.preview=QPlainTextEdit();self.preview.setReadOnly(True);self.preview.setFont(font(14,400,True))
        self.preview.setAccessibleName('文件差异与合入结果');self.preview.setMinimumHeight(72);self.preview.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Ignored)
        self.preview.setStyleSheet('QPlainTextEdit{background:#f8f9fd;border:1px solid #e1e4ef;color:#29324a;border-radius:9px;padding:8px 10px;}')
        self.highlighter=Highlights(self.preview.document())
        self.command=combo([]);self.command.setAccessibleName('确认后的本地测试');self.command.currentIndexChanged.connect(self.action)
        self.endpoint=agent_choice([]);self.endpoint.setMinimumWidth(153);self.endpoint.setAccessibleName('执行测试的端')
        self.steps=add(box('h',0,10),txt('确认后',13,600),(self.command,1),self.endpoint)
        self.target=clip(txt('',13,550,INK))
        self.summary=add(box('h',(13,8,13,8),10,'#f4f3ff',9),glyph('layers',ACCENT,19),(add(box('v',0,3),self.title,self.why),1))
        add(body,self.summary,(self.grid,4),self.tabs,self.details,(self.preview,5),self.steps,self.target)
        layout.addWidget(body,1);layout.addWidget(line())
        self.note=clip(txt('',12,450,MUTED));self.back=button('取消',None,self.reject)
        self.mergeBtn=button('合并改动','workflow',self.merge,'primary','合并多份代码，逐处选择冲突，再预览并测试',37)
        self.mergeBtn.hide()
        self.ok=button('确认并运行测试','arrow-right',self.commit,'soft',h=37)
        layout.addWidget(add(box('h',(22,11,22,11),10),(self.note,1),self.back,self.ok,self.mergeBtn))
        self.steps.hide();self.ok.setEnabled(False)
        self.load(full=not snapshot)
    def reject(self):
        if self.busy!='commit':super().reject()
    def closeEvent(self,e):
        if self.busy=='commit':e.ignore()
        else:super().closeEvent(e)
    def label(self,w,value):
        w.setToolTip(value)
        w.setText(w.fontMetrics().elidedText(value,Qt.ElideMiddle,max(100,self.width()-(495 if w==self.note else 112))))
    def say(self,value,error=False):
        self.label(self.note,value)
        self.note.setStyleSheet('color:'+(OFF if error else MUTED)+';background:transparent;')
    def resizeEvent(self,e):
        super().resizeEvent(e)
        if not hasattr(self,'note'):return
        compact=self.height()<680
        self.body.setSpacing(5 if compact else 9)
        self.body.setContentsMargins(20,6 if compact else 12,20,5 if compact else 10)
        self.grid.verticalHeader().setMinimumSectionSize(31)
        self.grid.horizontalHeader().setFixedHeight(33 if compact else 39)
        self.grid.setColumnHidden(3,self.width()<845)
        self.grid.setColumnWidth(2,111 if self.width()<845 else 128)
        self.grid.setColumnWidth(4,124)
        self.grid.verticalHeader().setDefaultSectionSize(33 if compact else 42)
        self.grid.setMinimumHeight(137 if compact and self.grid.rowCount()>=3 else 94)
        if self.idx>=0 and self.grid.currentItem():self.grid.scrollToItem(self.grid.currentItem())
        for w in (self.title,self.why,self.target,self.note):
            if w.toolTip():self.label(w,w.toolTip())
        if self.view and not self.busy:
            self.action();QTimer.singleShot(0,self.render)
    def block(self,stage):
        self.busy=stage
        for x in (self.folder,self.reload,self.grid,self.details,self.tabs,self.steps):x.setEnabled(not stage)
        self.back.setEnabled(stage!='commit');self.ok.setEnabled(False);self.mergeBtn.setEnabled(False)
    def add_root(self):
        if self.busy:return
        key=Path(self.snapshot['root']).parent if self.snapshot else Path.home()
        val=QFileDialog.getExistingDirectory(self,'选择要比较的项目根目录',str(key),QFileDialog.ShowDirsOnly|QFileDialog.DontResolveSymlinks)
        if val:self.load(manual=val)
    def load(self,full=False,manual=None):
        if self.busy:return
        self.manual=str(Path(manual)) if manual else None
        self.block('scan');self.say('正在检查目录与版本…')
        db,key=self.db,self.key;prev=(self.snapshot or {}).get('rows',[])
        roots=(self.snapshot or {}).get('roots')
        self.job=Job(lambda:copies.survey(db,key,prior=prev,roots=roots,manual=manual,discover=full,observe=True),self.ready)
    def ready(self):
        job=self.job;self.job=None;stage=self.busy;self.block('')
        if job.failure:
            self.view=None;self.steps.hide();self.preview.setPlainText(job.failure)
            self.say('请重新查找，或选择其他目录。',True)
            self.label(self.title,'需要重新核对，未切换目录')
            self.label(self.why,job.failure);self.target.clear();self.target.setToolTip('')
            return
        if stage=='commit':
            self.result_data=job.result;self.accept();return
        if stage=='detail':
            self.loaded(job.result);return
        self.snapshot=d=job.result;rows=d['rows']
        self.grid.blockSignals(True);self.grid.setRowCount(0);self.grid.setRowCount(len(rows))
        self.idx=0
        for i,it in enumerate(rows):
            recommended=it['root']==d['suggested']
            tag=('当前 · 推荐' if recommended else '当前接入') if not i else ('推荐 · '+str(i) if recommended else '副本 '+str(i))
            if recommended:self.idx=i
            put(self.grid,i,0,tag,ACCENT if recommended else INK if not i else MUTED)
            put(self.grid,i,1,it['root'],INK)
            self.grid.item(i,1).setToolTip(it['root']+'\n'+it['detail']+('\n'+it['activity'] if it['activity'] else ''))
            status=('冲突 '+str(it['conflicts'])+' 项' if it['conflicts'] else '缺失或占用' if it['missing'] else '需核对') if it['issue'] else str(it['changed'])+' 个文件' if it['changed'] else '一致'
            put(self.grid,i,2,status,OFF if it['issue'] else ACCENT if it['changed'] else GREEN)
            stamp=datetime.fromtimestamp(it['mtime']).strftime('%m/%d %H:%M') if it['mtime'] else '—'
            put(self.grid,i,3,stamp,MUTED);put(self.grid,i,4,it['status'].replace('内容已变化','与测试版不同'),GREEN if '已通过' in it['status'] else MUTED)
            if it['checked']:self.grid.item(i,4).setToolTip('最近通过的任务  '+it['checked'])
        if self.manual:self.idx=next((i for i,x in enumerate(rows) if Path(x['root'])==Path(self.manual)),self.idx)
        self.chosen=bool(self.manual or d['suggested'] or len(rows)==1)
        self.grid.setMaximumHeight(min(245,42+len(rows)*42))
        self.grid.setMinimumHeight(137 if self.height()<680 and len(rows)>=3 else 94)
        self.grid.setCurrentCell(self.idx,1);self.grid.blockSignals(False)
        self.grid.scrollToItem(self.grid.currentItem())
        self.populate()
    def select(self,row,*_):
        if self.busy or row<0 or self.idx==row:return
        self.idx=row;self.chosen=True;self.populate()
    def clicked(self,row,*_):
        if not self.busy and row==self.idx:
            if self.chosen:return
            self.chosen=True
            if self.view:self.loaded(self.view)
    def short(self,i):
        p=Path(self.snapshot['rows'][i]['root'])
        name=('当前' if not i else '副本 '+str(i))
        return name+' · '+p.drive+' '+(p.parent.name+' / ' if p.parent.name else '')+p.name
    def populate(self):
        self.base.blockSignals(True);self.base.clear();self.base.addItem('原始授权快照',-1)
        for i,it in enumerate(self.snapshot['rows']):
            if i!=self.idx and it['fp']:
                label=self.short(i)
                self.base.addItem(label,i);self.base.setItemData(self.base.count()-1,it['root'],Qt.ToolTipRole)
                self.base.setItemData(self.base.count()-1,label,Qt.UserRole+1)
        if self.idx:self.base.setCurrentIndex(max(0,self.base.findData(0)))
        self.base.blockSignals(False);self.compare()
    def compare(self,*_):
        if self.busy or self.idx<0:return
        self.block('detail');self.say('核对工作副本和磁盘内容…')
        db,snapshot,i,ref=self.db,self.snapshot,self.idx,self.base.currentData()
        self.job=Job(lambda:copies.detail(db,snapshot,i,ref),self.ready)

    def loaded(self,view):
        self.view=v=view;d=self.snapshot;row=d['rows'][self.idx];p=v['plan']
        path=row['root'];issue=v['issue']
        if row['conflicts']:heading='待审代码与磁盘内容有冲突   ·   点击「合并改动」逐处选择'
        elif issue:heading='暂不能接入   ·   '+issue
        elif not self.chosen:heading='有多个版本，尚不能确定你在使用哪一份。请选择下方目录。'
        elif d['suggested']==path:heading='推荐此版本   ·   '+row['activity']
        elif not self.idx:heading='当前接入的版本'
        else:heading='已选择副本 '+str(self.idx)+'   ·   '+row['detail']
        self.label(self.title,heading)
        self.title.setStyleSheet('color:'+(OFF if issue else ACCENT)+';background:transparent;')
        trail='已比较 '+str(len(d['rows']))+' 个目录的 '+str(len(d['paths']))+' 个授权文件   ·   '+str(d['pending'])+' 个文件有待审改动'
        trail+=('   ·   限量查找，可添加其它目录' if d['truncated'] else '   ·   不按时间自动切换')
        self.label(self.why,trail)
        self.file.blockSignals(True)
        old=self.file.currentData()
        self.file.clear();keys=d['paths'];top=-1
        for k in keys:
            changed=v['disk'][k]!=v['other'][k];pending=v['original'][k]!=v['staged'][k]
            if changed and top<0:top=self.file.count()
            mark='冲突' if k in v['conflicts'] else '差异' if changed else '待审' if pending else '一致'
            self.file.addItem(mark+'   ·   '+k,k)
            self.file.setItemData(self.file.count()-1,k,Qt.ToolTipRole)
            self.file.setItemData(self.file.count()-1,mark+'   ·   '+k,Qt.UserRole+1)
        prefer=next(iter(v['conflicts']),None) or (old if old in keys and self.previous==self.idx else None)
        self.file.setCurrentIndex(self.file.findData(prefer) if prefer else max(top,0))
        self.previous=self.idx;self.file.blockSignals(False)
        cmd=self.command.currentData() if self.command.count() else self.cmd or None
        end=self.endpoint.currentData() or self.end
        self.command.blockSignals(True);self.command.clear();self.endpoint.clear()
        if p and not p['issue']:
            if p['ends'] and not p['paused']:
                for n in p['updated']:self.command.addItem('运行测试  ·  '+n,n)
            self.command.addItem('只确认位置，暂不运行','')
            wanted=self.command.findData(cmd if cmd is not None else p['default'])
            self.command.setCurrentIndex(wanted if wanted>=0 else self.command.count()-1)
            for actor in p['ends']:self.endpoint.addItem(icon(actor,s=21),ACTOR[actor],actor)
            if end in p['ends']:self.endpoint.setCurrentIndex(self.endpoint.findData(end))
        self.command.blockSignals(False)
        self.steps.setVisible(not issue);self.render();self.action()
    def fit_labels(self):
        if sip.isdeleted(self):return
        for w in (self.file,self.base):
            if w.isHidden():continue
            for i in range(w.count()):
                text=w.itemData(i,Qt.UserRole+1)
                if text:
                    display=w.fontMetrics().elidedText(text,Qt.ElideMiddle,max(100,w.width()-63))
                    if w.itemText(i)!=display:w.setItemText(i,display)
            tip=w.currentData(Qt.ToolTipRole)
            if tip:w.setToolTip(tip)
    def render(self,*_):
        if sip.isdeleted(self) or not self.view or self.busy:return
        d=self.snapshot;v=self.view;tab=self.tabs.currentIndex()
        self.base.setVisible(tab==0);self.vs.setVisible(tab==0);self.details.setVisible(tab!=3)
        k=self.file.currentData();item=d['rows'][self.idx]
        if not k:return
        left=self.base.currentData()
        if tab==0:
            a=self.short(left) if left>=0 else '原始授权快照'
            text=copies.diff(v['other'][k],v['disk'][k],a,self.short(self.idx))
        elif tab==1:
            if k in v['conflicts']:
                text=v['conflicts'][k]+'\n\n'+copies.diff(v['original'][k],v['staged'][k],'授权原文','待审工作副本')+'\n\n'+copies.diff(v['original'][k],v['disk'][k],'授权原文','所选目录')
            else:text=copies.diff(v['disk'][k],v['merged'][k],'所选目录','合并后的工作副本')
        elif tab==2:
            text=v['conflicts'].get(k) or copies.diff(v['original'][k],v['merged'][k],'授权原文','确认后用于测试的内容')
        else:
            names=dict(full='修改并运行',edit='可改副本',read='只读',run='读取并运行')
            stamp=datetime.fromtimestamp(d['expires']).strftime('%Y-%m-%d %H:%M')
            lines=[item['root'],'', '上次检查   '+item['checked']+'  '+item['status'].replace('内容已变化','与测试版不同') if item['checked'] else '此目录没有已通过的检查记录。','授权有效至 '+stamp,'   ·   '.join(ACTOR[j]+' '+names.get(d['rights'].get(j),'关闭') for j in relocate.m.ENDS),'']
            lines+=['  '+n+'    python '+shlex.join(argv) for n,argv in d['commands'].items()]
            text='\n'.join(lines)
        self.preview.setPlainText(text);self.preview.verticalScrollBar().setValue(0)
        QTimer.singleShot(0,self.fit_labels)
        if self.height()<680:
            for n,line in enumerate(text.splitlines()):
                if line.startswith(('+','-')) and not line.startswith(('+++','---')):
                    self.preview.verticalScrollBar().setValue(max(0,n-1));break
    def action(self,*_):
        if not self.view or self.busy:return
        row=self.snapshot['rows'][self.idx];p=self.view['plan'];issue=self.view['issue']
        cmd=self.command.currentData()
        self.endpoint.setVisible(bool(cmd))
        name=('切换并运行测试' if self.idx else '确认并运行测试') if cmd else ('确认切换' if self.idx else '保留当前版本')
        can_merge=bool(row['fp'] and not row['missing'] and (not row['issue'] or row['conflicts']) and
                       (len(self.snapshot['rows'])>1 or row['conflicts']))
        self.mergeBtn.setVisible(can_merge)
        self.mergeBtn.setEnabled(can_merge and self.chosen)
        self.ok.setVisible(not issue and self.chosen)
        if can_merge and self.chosen:name=('单独切换' if self.idx else '只用当前')+('并测试' if cmd else '')
        if issue:name='暂不可用'
        elif not self.chosen:name='请先选择版本'
        self.ok.setIcon(icon('arrow-right',MUTED,17) if self.chosen and p and not issue else QIcon())
        self.ok.setText('  '+name);self.ok.setAccessibleName(name)
        self.ok.setEnabled(bool(p and not issue and self.chosen))
        self.label(self.target,('查看   ' if not self.chosen else '目标   ')+row['root'])
        self.command.setToolTip(('python '+shlex.join(p['updated'][cmd])) if p and cmd else '保留原授权和历史任务')
        if not self.chosen:self.say('先选一行作为合并目标。')
        elif can_merge and issue:self.say('选择冲突代码后可继续。',True)
        elif issue:self.say('没有切换目录或派发任务。请核对差异。',True)
        elif can_merge:self.say('合并会带入其他副本的修改。写回前仍可审核。')
        else:self.say('只更新工作副本。写回磁盘需另行审核。')
    def merge(self):
        if self.busy or not self.chosen or not self.mergeBtn.isEnabled():return
        from merge_ui import Merge
        self.merger=Merge(self)
        self.merger.accepted.connect(self.merged)
        self.merger.open()
    def merged(self):
        self.result_data=self.merger.result_data
        self.accept()
    def commit(self):
        if self.busy or not self.ok.isEnabled():return
        p=self.view['plan'];db=self.db;cmd=self.command.currentData();end=self.endpoint.currentData()
        self.block('commit');self.say('再次核对两个目录及工作副本…')
        self.job=Job(lambda:relocate.apply(db,p,cmd,end),self.ready)
