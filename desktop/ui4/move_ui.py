# SPDX-License-Identifier: GPL-3.0-only
"""Native desktop preview for a guarded, one-step path migration."""
import difflib, shlex, sqlite3
from datetime import datetime
from pathlib import Path
from PyQt5 import sip
from PyQt5.QtCore import Qt, QThread
from PyQt5.QtWidgets import QDialog,QPlainTextEdit,QFileDialog,QAbstractItemView,QVBoxLayout,QHeaderView
from desk_ui import *
from panels import ACTOR, skin, combo, put, table, Highlights, OFF, agent_choice, clip
import relocate

_running=set()
_connected=False
class Job(QThread):
    def __init__(self,fn,slot):
        global _connected
        super().__init__()
        if not _connected:
            QApplication.instance().aboutToQuit.connect(drain);_connected=True
        self.fn=fn;self.result=None;self.failure=''
        self.finished.connect(slot)
        self.finished.connect(self.collect)
        _running.add(self)
        self.start()
    def run(self):
        try:self.result=self.fn()
        except ValueError as e:self.failure=str(e)[:180]
        except (OSError,sqlite3.Error):self.failure='无法读取文件或项目记录，请检查位置后重新检测。'
        except Exception as e:self.failure='无法完成路径检查，请重新检测。 '+type(e).__name__
    def collect(self):
        _running.discard(self);self.deleteLater()
def drain():
    for task in list(_running):task.wait()

def delta(a,b,path):
    a=(a or b'').decode('utf-8-sig').splitlines()
    b=(b or b'').decode('utf-8-sig').splitlines()
    if a==b:return '两份文本没有行差异。'
    if len(a)*len(b)>8_000_000:return '文件较长，请在项目权限里查看或另存完整副本。'
    return '\n'.join(difflib.unified_diff(a,b,fromfile='原文 / '+path,tofile='更新后 / '+path,lineterm=''))
def open_for(owner,db,key,callback,hint='',preferred=''):
    cur=getattr(owner,'movePanel',None)
    if cur and not sip.isdeleted(cur) and cur.isVisible():
        cur.raise_();return
    dlg=MovePanel(owner,db,key,hint,preferred)
    owner.movePanel=dlg
    dlg.accepted.connect(lambda:callback(dlg.result_data))
    dlg.open()

class MovePanel(QDialog):
    def __init__(self,parent,db,key,hint='',preferred=''):
        super().__init__(parent)
        self.setWindowTitle('项目路径更新 · 三端任务中心')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowIcon(QIcon(str(Path(__file__).parent/'mark.svg')))
        self.db=db;self.key=key;self.data=None;self.picks={};self.hint=hint;self.preferred=preferred
        self.job=None;self.applying=False;self.result_data=None;self.focused=''
        self.setStyleSheet('QDialog{background:white;}'+skin+
            'QTableWidget::item:selected{background:#efedff;color:#373099;}QPushButton:disabled{border-color:#e3e6ef;} QTableWidget:focus{outline:none;border-color:#8076ee;}')
        size=self.screen().availableGeometry()
        self.setMinimumSize(min(660,size.width()-25),min(564,size.height()-50))
        self.resize(min(size.width()-44,910),min(size.height()-70,716))
        outer=QVBoxLayout(self);outer.setContentsMargins(0,0,0,0);outer.setSpacing(0)
        self.rootChoice=None;self.matches=[]
        self.retry=button('重新检测','refresh-cw',self.recheck,'ghost',h=33)
        name=clip(txt(key,14,550,MUTED));name.setToolTip(key)
        self.panelName=txt('更新项目路径',20,700)
        outer.addWidget(add(box('h',(23,14,19,12),11),glyph('route',ACCENT,22),self.panelName,9,(name,1),self.retry))
        outer.addWidget(line())
        body=box('v',(24,12,24,11),8)
        self.setup_folders();self.bodyLayout=body.layout()
        self.title=txt('正在定位文件…',14,650,ACCENT,True)
        self.summary=txt('只在本项目里查找，不修改磁盘文件。',12,400,MUTED,True)
        top=add(box('h',(14,10,14,10),12,'#f4f3ff',10),glyph('folder-open',ACCENT,21),(add(box('v',0,3),self.title,self.summary),1))
        self.summaryBox=top.layout()
        self.grid=table(['原路径','新位置','核对结果'],[None,None,170],45)
        self.grid.setAccessibleName('文件位置变更');self.grid.setMinimumHeight(98)
        self.grid.setTextElideMode(Qt.ElideMiddle)
        self.grid.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.grid.currentCellChanged.connect(self.select)
        self.tab=tabs(['测试命令','保留的改动','磁盘变化'])
        self.tab.currentChanged.connect(self.show_detail)
        self.locate=button('选择位置','folder-open',self.browse,'ghost',h=30);self.locate.hide()
        self.preview=QPlainTextEdit();self.preview.setReadOnly(True);self.preview.setAccessibleName('核对内容')
        self.preview.setFont(font(14,400,True));self.preview.setMinimumHeight(72)
        self.preview.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Ignored)
        self.grid.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Ignored)
        self.preview.setStyleSheet('QPlainTextEdit{background:#f8f9fd;color:#252f45;border:1px solid #e1e4ef;border-radius:9px;padding:8px 10px;}')
        self.highlight=Highlights(self.preview.document())
        self.command=combo([]);self.command.setAccessibleName('确认后运行的命令')
        self.command.currentIndexChanged.connect(self.select_command)
        self.endpoint=agent_choice([]);self.endpoint.setMinimumWidth(155)
        self.endpoint.setAccessibleName('本地测试执行端')
        self.effect=clip(txt('',12,400,MUTED))
        self.choices=add(box('h',0,10),txt('确认后',13,600),(self.command,1),self.endpoint)
        self.choices.hide()
        add(body,top,self.where,self.who,(self.grid,4),add(box('h',0,0),(self.tab,1),self.locate),(self.preview,3),self.choices,self.effect)
        outer.addWidget(body,1);outer.addWidget(line())
        self.note=txt('',13,450,MUTED,True)
        self.note.setMinimumWidth(90)
        self.back=button('暂不更新',None,self.reject)
        self.ok=button('确认并继续','arrow-right',self.commit,'primary',h=37)
        outer.addWidget(add(box('h',(24,13,24,14),10),(self.note,1),self.back,self.ok))
        self.rescan()
    def compact_mode(self):
        tight=bool(self.data and self.data['relocated'] and self.height()<646)
        if tight==getattr(self,'tight',None):return
        self.tight=tight
        self.bodyLayout.setSpacing(5 if tight else 8)
        self.bodyLayout.setContentsMargins(24,6 if tight else 12,24,6 if tight else 11)
        self.where.layout().setContentsMargins(14,4 if tight else 9,12,4 if tight else 10)
        self.where.layout().setSpacing(2 if tight else 5)
        self.summaryBox.setContentsMargins(14,6 if tight else 10,14,6 if tight else 10)
        self.grid.verticalHeader().setDefaultSectionSize(38 if tight else 45)
        self.grid.horizontalHeader().setFixedHeight(32 if tight else 39)
        self.preview.setMinimumHeight(56 if tight else 72)
        self.grid.setMaximumHeight(min(245,max(97,(35 if tight else 42)+self.grid.rowCount()*(38 if tight else 45))))

    def setup_folders(self):
        self.origin=clip(txt('',13,400,MUTED))
        self.destination=clip(txt('',14,600,INK))
        for widget in (self.origin,self.destination):widget.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.roots=combo([]);self.roots.setAccessibleName('匹配的项目文件夹')
        self.roots.activated.connect(self.pick_folder)
        self.other=button('选择文件夹','folder-open',self.browse_folder,'soft','手动指定移动后的项目根目录',32)
        self.where=add(box('v',(14,9,12,10),5,'#f7f8fc',10),
              add(box('h',0,12),txt('原位置',13,450,MUTED),(self.origin,1)),
              add(box('h',0,12),txt('新位置',13,600,ACCENT),(self.destination,1),(self.roots,1),self.other))
        self.who=box('h',(5,0,5,0),10);self.roles={}
        for k in relocate.m.ENDS:
            self.roles[k]=txt('',12,500,INK)
            add(self.who,glyph(k,INK,18),self.roles[k],None)
        self.history=txt('',12,500,MUTED);add(self.who,self.history)
        self.where.hide();self.who.hide();self.roots.hide()
    def browse_folder(self):
        if self.job:return
        old=Path(self.origin.toolTip())
        selected=QFileDialog.getExistingDirectory(self,'选择移动后的项目目录',str(old.parent if old.parent.is_dir() else Path.home()),QFileDialog.ShowDirsOnly|QFileDialog.DontResolveSymlinks)
        if selected:
            self.destination.setToolTip(str(Path(selected)));self.fit_paths()
            self.rootChoice=str(Path(selected));self.picks.clear();self.rescan()
    def pick_folder(self,i):
        if self.job or not self.roots.itemData(i):return
        self.rootChoice=self.roots.itemData(i);self.picks.clear();self.rescan()
    def fit_paths(self):
        for w in (self.origin,self.destination):
            w.setText(w.fontMetrics().elidedText(w.toolTip(),Qt.ElideMiddle,max(205,self.width()-275)))
        for i in range(1,self.roots.count()):
            text=self.roots.itemData(i)
            if text:self.roots.setItemText(i,self.roots.fontMetrics().elidedText(text,Qt.ElideMiddle,max(145,self.width()-338)))
    def folder_state(self,d):
        relocating=d['relocated']
        self.compact_mode()
        self.where.setVisible(relocating);self.who.setVisible(relocating)
        self.panelName.setText('确认项目新位置' if relocating else '更新项目路径')
        if not relocating:return
        lookup=d['lookup'];hit=lookup['selected'];many=lookup['candidates']
        self.origin.setToolTip(d['old_root'])
        self.destination.setToolTip(d['root'] if hit else '未定位，请选择项目文件夹')
        if not self.rootChoice or len(many)>1 or not self.matches:self.matches=many
        self.roots.clear();self.roots.addItem('请选择匹配的目录…','')
        for item in self.matches:
            self.roots.addItem(item['root'],item['root'])
            self.roots.setItemData(self.roots.count()-1,item['root']+'\n'+item['detail'],Qt.ToolTipRole)
        dropdown=bool(self.matches) and (len(self.matches)>1 or not hit)
        if hit:
            index=self.roots.findData(d['root'])
            if index>=1:self.roots.setCurrentIndex(index)
            else:dropdown=False
        self.roots.setVisible(dropdown);self.destination.setVisible(not dropdown)
        self.roots.setToolTip(d['root'] if hit else '打开列表查看候选目录')
        self.fit_paths()
        names={'full':'修改并运行','read':'只读','edit':'可改副本','run':'读取并运行'}
        for end,role in self.roles.items():
            role.setText(ACTOR[end]+'  '+names.get(d['rights'].get(end),'关闭'))
        self.history.setText(str(d['task_count'])+' 条历史任务')
        stamp=datetime.fromtimestamp(d['expires']).strftime('%m/%d %H:%M')
        if hit:
            a,b=Path(d['old_root']),Path(d['root'])
            how='跨盘移动' if a.drive!=b.drive else '目录改名' if a.parent==b.parent else '目录移动'
            self.title.setText(how+'   ·   '+hit['detail'])
            self.summary.setText(f'副本 v{d["seq"]}   ·   {d["pending"]} 个文件有待审改动   ·   授权仍至 {stamp}')
        else:
            self.title.setText(('找到 '+str(len(many))+' 个候选目录，需核对') if many else '需要指定项目位置')
            self.summary.setText('保留原来的任务、权限和待审改动。请选择包含原项目文件的目录。')
        if lookup.get('truncated'):
            self.summary.setToolTip('已完成限量查找。未扫描所有目录，也可以手动选择。')
    def recheck(self):
        self.rootChoice=None;self.picks.clear();self.matches=[];self.rescan()

    def reject(self):
        if not self.applying:super().reject()
    def closeEvent(self,e):
        if self.applying:e.ignore()
        else:super().closeEvent(e)
    def busy(self,enabled):
        for w in (self.retry,self.grid,self.choices,self.locate,self.other,self.roots):w.setEnabled(not enabled)
        self.back.setEnabled(not self.applying)
        self.ok.setEnabled(not enabled and bool(self.data) and not self.data['issue'])
    def explain(self,text,bad=False):
        self.note.setText(text);self.note.setToolTip(text)
        self.note.setStyleSheet('background:transparent;color:'+(OFF if bad else MUTED)+';')
        self.back.setAccessibleName(self.back.text())
    def rescan(self):
        if self.job:return
        self.busy(True);self.explain('正在核对授权文件和命令…')
        db,key,picks,choice=self.db,self.key,dict(self.picks),self.rootChoice
        automatic=choice is None
        if not self.data and getattr(self.parent(),'moveKey','')==key and automatic:
            choice=getattr(self.parent(),'suggestedFolder',None)
            if choice:self.parent().suggestedFolder=None
        def detect():
            if choice and automatic:
                d=relocate.plan(db,key,picks,root=choice)
                d['requested']=None
                return d
            return relocate.plan(db,key,picks,root=choice)
        self.job=Job(detect,self.ready)
    def ready(self):
        job=self.job;self.job=None
        if self.applying and job.result:
            self.result_data=job.result;self.applying=False;self.accept();return
        self.applying=False
        if job.failure:
            self.data=None;self.busy(False);self.grid.hide();self.back.setText('关闭');self.choices.hide();self.ok.hide();self.locate.hide();self.effect.clear()
            self.effect.setToolTip('');self.preview.setPlainText(job.failure)
            self.title.setText('需要重新核对项目');self.summary.setText('未更新副本，也未派发任务。')
            self.explain(job.failure,True);self.picks.clear();self.rootChoice=None
            self.where.setVisible(True);self.who.hide();self.roots.hide();self.destination.show()
            self.destination.setToolTip('请重新选择文件夹或重新检测');self.fit_paths();return
        d=self.data=job.result
        rows=d['rows'];moved=sum(1 for r in rows if r['target'] and r['target']!=r['path'])
        issue=d['issue']
        self.title.setText(('需要确认文件位置' if rows else '项目路径正常') if issue else (f'已定位 {moved} 个移动的文件' if moved else '原文件有更新')+f'   ·   保留 {d["pending"]} 个文件的待审改动')
        stamp=datetime.fromtimestamp(d['expires']).strftime('%m/%d %H:%M')
        self.summary.setText(f'副本 v{d["seq"]}   ·   授权至 {stamp}   ·   权限不变，原项目需另行审核写回。')
        self.folder_state(d)
        aligned=d['relocated'] and all(r['path']==r['target'] for r in rows)
        self.grid.setHorizontalHeaderLabels(['项目文件','原有权限','更新结果'] if aligned else ['原路径','新位置','核对结果'])
        header=self.grid.horizontalHeader()
        header.setSectionResizeMode(1,QHeaderView.Fixed if aligned else QHeaderView.Stretch)
        if aligned:self.grid.setColumnWidth(1,120)
        self.grid.setColumnWidth(2,151 if aligned else 170)
        self.tab.setTabText(0,'沿用测试命令' if d['relocated'] and d['commands']==d['updated'] and not issue else '测试命令')
        self.grid.blockSignals(True);self.grid.setRowCount(0);self.grid.setRowCount(len(rows))
        for i,r in enumerate(rows):
            src=r['path'];valid='merged' in r
            put(self.grid,i,0,src,MUTED)
            if aligned:put(self.grid,i,1,'允许新建' if r['adding'] else '可改副本' if r['editable'] else '只读',MUTED)
            elif len(r['choices'])>1 or r['state']=='ambiguous':
                cb=combo(['选择匹配文件…',*r['choices']]);cb.setAccessibleName('选择 '+src+' 的新位置')
                if r['target'] in r['choices']:cb.setCurrentText(r['target'])
                cb.activated.connect(lambda j,k=src,c=cb:self.choose(k,c.currentText() if j else ''))
                self.grid.setCellWidget(i,1,add(box('h',(4,4,4,4)),cb))
            else:put(self.grid,i,1,r['target'] or '尚未定位',ACCENT if valid else OFF)
            status=('合并两边改动' if r['different'] and r['pending'] else '保留副本改动' if r['pending'] else '同步磁盘版本' if r['different'] else '原文一致') if valid else {'missing':'请选择位置','ambiguous':'多个候选','conflict':'修改冲突','unsafe':'无法核对','new_conflict':'目标已存在'}.get(r['state'],'需核对')
            put(self.grid,i,2,status,GREEN if valid else OFF);self.grid.item(i,2).setToolTip(r['detail'])
        self.grid.blockSignals(False)
        self.tight=None;self.compact_mode()
        self.grid.setMinimumHeight(82 if d['relocated'] else 97 if len(rows)<2 else 132)
        self.current=next((i for i,r in enumerate(rows) if r['path']==self.focused),next((i for i,r in enumerate(rows) if 'merged' not in r),0))
        self.grid.setVisible(bool(rows))
        prior=self.command.currentData() if self.command.count() else None
        endpoint=self.endpoint.currentData()
        self.command.blockSignals(True);self.command.clear()
        default=self.hint if self.hint in d['commands'] else d['default']
        if prior is not None and (not prior or prior in d['commands']):default=prior
        if d['ends'] and not d['paused']:
            for n in d['commands']:self.command.addItem('运行测试  ·  '+n,n)
        self.command.addItem('只更新路径，暂不运行','')
        self.command.setCurrentIndex(max(0,self.command.findData(default)) if self.command.findData(default)>=0 else self.command.count()-1)
        self.command.blockSignals(False)
        self.endpoint.clear()
        for end in d['ends']:self.endpoint.addItem(icon(end,s=20),ACTOR[end],end)
        if endpoint in d['ends']:self.endpoint.setCurrentText(ACTOR[endpoint])
        elif self.preferred in d['ends']:self.endpoint.setCurrentText(ACTOR[self.preferred])
        self.choices.setVisible(not bool(issue));self.busy(False)
        self.ok.setVisible(bool(rows))
        self.back.setText('暂不更新' if rows else '关闭')
        if rows:self.grid.setCurrentCell(self.current,0)
        else:self.locate.hide()
        self.select_command()
        self.explain(issue or ('接单已暂停，当前只更新路径。' if d['paused'] else '更新后仍可查看原任务和历史记录。'),bool(issue and rows))
    def select(self,i,*a):
        if not self.data or not 0<=i<len(self.data['rows']):return
        self.current=i;r=self.data['rows'][i];self.focused=r['path']
        self.locate.setVisible(r['state']=='missing' or (r['state']=='chosen' and not r['choices']))
        if self.data['issue'] and r['state']=='conflict':self.tab.setCurrentIndex(1)
        self.show_detail()
    def choose(self,key,value):
        self.focused=key
        if value:self.picks[key]=value
        else:self.picks.pop(key,None)
        self.rescan()
    def browse(self):
        if not self.data:return
        root=Path(self.data['root']);r=self.data['rows'][self.current]
        fn=(QFileDialog.getExistingDirectory(self,'选择新建文件所在目录',str(root)) if r['adding']
            else QFileDialog.getOpenFileName(self,'选择移动后的文件',str(root))[0])
        if not fn:return
        file=Path(fn)/Path(r['path']).name if r['adding'] else Path(fn)
        try:value=file.relative_to(root).as_posix()
        except ValueError:self.explain('只能选择当前项目目录内的文件。',True);return
        self.choose(r['path'],value)
    def show_detail(self,*_):
        d=self.data
        if not d:return
        index=self.tab.currentIndex()
        if not d['rows'] and d['relocated']:
            text=d['issue']+'\n\n'+('\n\n'.join(c['root']+'\n'+c['detail'] for c in self.matches) or '查找范围为本机常用目录和固定磁盘，跳过系统目录、隐藏项和链接。不会自动更改授权。')
        elif not d['rows']:text=d['issue']
        elif index==0:
            lines=[]
            for n,new in d['updated'].items():
                old=d['commands'][n]
                if old!=new:lines.extend(['- '+n+'    python '+shlex.join(old),'+ '+n+'    python '+shlex.join(new)])
                else:lines.append('  '+n+'    python '+shlex.join(new)+('' if d['relocated'] else '   （不变）'))
            text='\n'.join(lines) if lines else '当前项目没有已批准的命令。'
            if d['issue']:text='暂未更新命令。'+d['rows'][self.current]['detail']+'\n\n'+text
        else:
            row=d['rows'][self.current]
            if 'merged' not in row:
                if index==2:text=delta(row['before'],row['base'],row['target']) if 'base' in row else '请先定位文件，再对比磁盘内容。'
                else:text=row['detail']+'\n\n'+delta(row['before'],row['staged'],row['path'])
            elif index==1:text=delta(row['base'],row['merged'],row['target'])
            else:text=delta(row['before'],row['base'],row['target'])
        self.preview.setPlainText(text);self.preview.verticalScrollBar().setValue(0)
    def select_command(self,*_):
        if not self.data:return
        command=self.command.currentData()
        self.endpoint.setVisible(bool(command));self.endpoint.setEnabled(bool(command))
        self.ok.setIcon(icon('arrow-right',PAPER,17) if not self.data['issue'] else QIcon())
        self.ok.setText(('  确认并运行测试' if command else '  确认更新路径') if not self.data['issue'] else '  等待核对');self.ok.setAccessibleName(self.ok.text().strip())
        d=self.data
        desc='本次不调用模型。'+('允许按需启动 Docker。' if d['options'].get('start_docker') else '需自行启动 Docker。')
        self.effect.setToolTip('' if d['issue'] else ('python '+shlex.join(d['updated'][command])+'   ·   '+desc if command else '只更新工作副本。写回前需对新版重新运行检查。'))
        self.fit_command();self.show_detail()
    def fit_command(self):
        self.effect.setText(self.effect.fontMetrics().elidedText(self.effect.toolTip(),Qt.ElideMiddle,max(180,self.width()-55)))
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'effect'):self.fit_command()
        if hasattr(self,'origin'):self.fit_paths();self.compact_mode()
    def commit(self):
        if self.job or not self.data or self.data['issue']:return
        db,preview,cmd,end=self.db,self.data,self.command.currentData(),self.endpoint.currentData()
        self.applying=True;self.busy(True);self.explain('正在复核文件和版本…')
        self.job=Job(lambda:relocate.apply(db,preview,cmd,end),self.ready)
