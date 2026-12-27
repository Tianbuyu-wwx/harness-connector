# SPDX-License-Identifier: GPL-3.0-only
"""Local operator views. No privileged action is exported as an MCP tool."""
from pathlib import Path
from datetime import datetime
import os,json,time,sys,shlex,re,uuid,hashlib,sqlite3
from PyQt5 import sip
from PyQt5.QtCore import QProcess,QTimer,QEvent,QSignalBlocker
from PyQt5.QtWidgets import (QStyleOptionSpinBox,QStyle,QDialog,QComboBox,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,
  QPlainTextEdit,QFileDialog,QCheckBox,QSpinBox,QStackedWidget,QMessageBox,QScrollArea,QTextEdit,QInputDialog)
from desk_ui import *
import center as m,project_ops as ops,surface,peers
from PyQt5.QtGui import QSyntaxHighlighter,QTextCharFormat
from html import escape
from view import logo_html,ACTOR,ROOT,RAIL,Nav,clip,Form
OFF='#b14c21'
roles={'关闭':None,'只读文件':'read','可改副本':'edit','读取并运行':'run','修改并运行':'full'}
modes={'只读':'r','可改副本':'w','新建副本':'new'}
skin="""QComboBox,QLineEdit,QPlainTextEdit,QSpinBox{background:white;border:1px solid #dfe3ee;border-radius:7px;padding:5px 8px;color:#2a3042;}
QComboBox:focus,QPlainTextEdit:focus,QSpinBox:focus,QLineEdit:focus{border:1px solid #8d81ef;}
QSpinBox{padding-right:22px}
QSpinBox::up-button,QSpinBox::down-button{width:21px;border:0;background:#f6f7fb}
QComboBox{padding-right:24px}QComboBox::drop-down{border:0;width:26px;}QComboBox::down-arrow{width:0;height:0;}
QComboBox QAbstractItemView{background:white;selection-background-color:#eae8fe;selection-color:#3828ad;border:1px solid #e0e1e9;}
QHeaderView::section{background:#f7f8fc;color:#586178;border:none;padding:8px;font-size:13px;}
QTableWidget{background:white;border:1px solid #e4e7f0;border-radius:9px;selection-background-color:#efedff;selection-color:#272344;}
QTableWidget::item{padding:6px;border-bottom:1px solid #eff0f6}
QCheckBox{color:#393e55;spacing:8px;}QCheckBox::indicator{width:17px;height:17px;}"""
class Highlights(QSyntaxHighlighter):
    def highlightBlock(self,text):
        style=QTextCharFormat()
        if text.startswith(('+++','---','@@')):
            style.setForeground(QColor(ACCENT));style.setFontWeight(600)
        elif text.startswith('+'):
            style.setBackground(QColor('#e1f7ed'));style.setForeground(QColor('#086744'))
        elif text.startswith('-'):
            style.setBackground(QColor('#ffe9e9'));style.setForeground(QColor('#b23535'))
        else:return
        self.setFormat(0,len(text),style)
class Choice(QComboBox):
    def __init__(self):
        super().__init__()
        self.chevron=glyph('chevron-down',MUTED,14);self.chevron.setParent(self)
        self.chevron.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.currentTextChanged.connect(self.setToolTip)
        self.setMaxVisibleItems(10)
    def showPopup(self):
        screen=self.screen().availableGeometry()
        width=max([self.width()]+[self.fontMetrics().horizontalAdvance(self.itemText(i))+66 for i in range(self.count())])
        self.view().setMinimumWidth(min(width,screen.width()-44,720))
        super().showPopup()
    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.chevron.move(self.width()-23,(self.height()-14)//2);self.chevron.raise_()
    def wheelEvent(self,e):
        if self.view().isVisible():super().wheelEvent(e)
        else:e.ignore()
def agent_choice(keys):
    w=combo([ACTOR[k] for k in keys]);w.setStyleSheet(skin);w.setIconSize(QSize(21,21))
    for i,k in enumerate(keys):w.setItemIcon(i,icon(k,s=21))
    return w
def combo(values,initial=0):
    w=Choice();w.setFont(font(13));w.setFixedHeight(34)
    w.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
    w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    w.addItems(list(values));w.setCurrentIndex(initial);w.setFocusPolicy(Qt.StrongFocus)
    return w
class Number(QSpinBox):
    def paintEvent(self,event):
        super().paintEvent(event)
        opt=QStyleOptionSpinBox();self.initStyleOption(opt)
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        for area,delta in [(QStyle.SC_SpinBoxUp,-1),(QStyle.SC_SpinBoxDown,1)]:
            q=self.style().subControlRect(QStyle.CC_SpinBox,opt,area,self)
            if q.isEmpty():continue
            p.fillRect(q,QColor('#eeedff' if q.contains(self.mapFromGlobal(self.cursor().pos())) else '#f6f7fb'))
            from PyQt5.QtGui import QPen
            p.setPen(QPen(QColor('#626c82'),1.35,Qt.SolidLine,Qt.RoundCap))
            x,y=q.center().x(),q.center().y()
            p.drawLine(x-3,y-delta,x,y+delta*2);p.drawLine(x,y+delta*2,x+3,y-delta)
        p.end()
    def wheelEvent(self,e):e.ignore()
def num(lo,hi,n,suffix):
    b=Number();b.setRange(lo,hi);b.setValue(n);b.setSuffix(suffix);b.setFixedHeight(35);b.setToolTip(f'范围　{lo}–{hi}{suffix}')
    return b
def inp(hint):
    e=QLineEdit();e.setMinimumHeight(35);e.setPlaceholderText(hint);e.setAccessibleName(hint);return e
def table(headers,widths,height=45):
    t=QTableWidget(0,len(headers));t.setHorizontalHeaderLabels(headers);t.setShowGrid(False)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers);t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.horizontalHeader().setFixedHeight(39);t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft|Qt.AlignVCenter)
    t.setWordWrap(False);t.verticalHeader().hide();t.verticalHeader().setDefaultSectionSize(height)
    for i,v in enumerate(widths):
        if v:t.setColumnWidth(i,v)
        else:t.horizontalHeader().setSectionResizeMode(i,QHeaderView.Stretch)
    t.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel);return t
def put(t,row,col,s,color=INK):
    a=QTableWidgetItem(str(s));a.setToolTip(str(s));a.setFont(font(13));a.setForeground(QColor(color));t.setItem(row,col,a)
def group(name,w):
    w.setAccessibleName(name);return add(box('v',0,6),txt(name,13,600,'#484e68'),w)
def card(sym,title,desc):
    return add(box('h',(14,11,14,11),10,'#f4f4fd',9),glyph(sym,ACCENT,18),(add(box('v',0,3),txt(title,14,600,'#433ba6',True),txt(desc,12,400,MUTED,True)),1))
def ask(win,title,summary,yes):
    from PyQt5.QtWidgets import QVBoxLayout,QHBoxLayout,QPushButton
    dlg=QDialog(win)
    dlg.setWindowTitle(title)
    dlg.resize(min(540,win.screen().availableGeometry().width()-36), min(420,max(170,160+len(summary)//2)))
    layout=QVBoxLayout(dlg)
    text=QPlainTextEdit()
    text.setReadOnly(True)
    text.setPlainText(summary)
    text.setFont(font(14))
    layout.addWidget(text)
    bar=QHBoxLayout()
    bar.addStretch()
    no=QPushButton('返回检查')
    ok=QPushButton(yes)
    ok.setAutoDefault(False)
    no.setDefault(True)
    no.clicked.connect(dlg.reject)
    ok.clicked.connect(dlg.accept)
    for b in (no,ok):
        b.setMinimumSize(96,34)
        bar.addWidget(b)
    layout.addLayout(bar)
    no.setFocus()
    return dlg.exec_()==QDialog.Accepted

def guard(w,fn):
    try:return fn()
    except (ValueError,OSError,sqlite3.Error,KeyError,IndexError) as e:
        w.message(str(e)[:200],True)
def active(g,root):
    return bool(g and not g['invalid'] and g['until_ts']>time.time() and Path(g['root'])==Path(root))
def grantinfo(db,key):
    if not key:return {},[]
    with m.connect(db) as c:
        row=c.execute('SELECT * FROM grants3 WHERE project=? ORDER BY invalid, rowid DESC LIMIT 1',(key,)).fetchone()
        if not row:return {},[]
        files=m.many(c,'SELECT path,editable,original IS NULL AS added,original IS NOT current AS changed,length(current) AS size FROM files3 WHERE gid=? ORDER BY path',row['gid'])
        return dict(row),files
class Window(QDialog):
    def __init__(self,parent,db,name,wh):
        super().__init__(parent);self.db=db;self.setWindowTitle(name)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowIcon(QIcon(str(Path(__file__).parent/'mark.svg')))
        self.setStyleSheet('QDialog{background:#fff;}'+skin)
        bound=QApplication.primaryScreen().availableGeometry()
        self.resize(min(wh[0],bound.width()-36),min(wh[1],bound.height()-66))
        self.setMinimumSize(min(775,self.width()),min(570,self.height()))
        self.flow=QVBoxLayout(self);self.flow.setSpacing(0);self.flow.setContentsMargins(0,0,0,0)
        self.note=txt('',13,400,MUTED,True);self.note.setMinimumWidth(100)
        self.child=None
    def message(self,msg,bad=False):
        self.note.setText(msg)
        self.note.setStyleSheet('color:'+('#b14526' if bad else GREEN)+';border:none;background:transparent')
    def scan(self,mode,ready):
        if self.child:return
        p=QProcess(self);self.child=p
        t=QTimer(p);t.setSingleShot(True)
        t.timeout.connect(p.kill)
        def sync(*a):
            if sip.isdeleted(self) or sip.isdeleted(p) or self.child is not p:return
            self.child=None;t.stop()
            raw=bytes(p.readAllStandardOutput());p.deleteLater()
            try:r=json.loads(raw)
            except Exception:r=None
            ready(r)
        p.finished.connect(sync)
        p.errorOccurred.connect(lambda err:sync() if err==QProcess.FailedToStart else None)
        p.start(str(Path(sys.executable).with_name('python.exe')),['-I','-B','-X','utf8',str(Path(__file__).with_name('inventory.py'))]+([mode] if mode else []));t.start(23000)
    def done(self,n):
        if hasattr(self,"kick"):self.kick.stop()
        if self.child:
            p=self.child;self.child=None;p.kill();p.waitForFinished(600)
        super().done(n)
class Device(Window):
    def __init__(self,parent=None,db=m.DB,auto=True):
        super().__init__(parent,db,'我的电脑 · 本机体检',(995,715))
        self.data={};self.apps=None;self.section='概览';self.buttons={}
        self.check=button('重新检测','refresh-cw',self.refresh,'primary')
        self.out=button('导出报告','download',self.export)
        self.flow.addWidget(add(box('h',(24,19,24,18),12),glyph('cpu',ACCENT,25),txt('我的电脑',22,700),None,self.out,self.check));self.flow.addWidget(line())
        side=box('v',(12,18,12,16),6,RAIL);side.setFixedWidth(180)
        for k,sy in [('概览','layout-list'),('硬件','cpu'),('存储','hard-drive'),('网络','activity'),('开发环境','terminal'),('三端与运行','workflow'),('桌面软件','boxes')]:
            self.buttons[k]=Nav(k,sy,lambda k=k:self.select_section(k))
            add(side,self.buttons[k])
        add(side,None,add(box('h',8,6),glyph('shield-check',GREEN,15),txt('仅在本机检测',12,600,GREEN)))
        self.heading=txt('概览',18,700);self.search=field('搜索当前分类',self.draw);self.search.setMaximumWidth(265)
        self.banner=txt('',13,400,INK,True);self.banner.setStyleSheet('color:#4437a0;background:#f1efff;padding:12px;border-radius:8px;')
        self.grid=table(['项目','检测结果'],[149,0],46);self.grid.setIconSize(QSize(22,22));self.grid.setWordWrap(True)
        self.grid.verticalHeader().setMinimumSectionSize(40)
        self.meters=box('h',0,12);self.gauges=[]
        for name,sym in [('内存','cpu'),('显存','layers'),('磁盘','hard-drive')]:
            n=txt(name,12,600,MUTED);v=txt('',18,700)
            track=QFrame();track.setFixedHeight(5)
            add(self.meters,(add(box('v',(14,10,14,13),6,'#f8f9fd',9,'#ebedf6'),add(box('h',0,7),glyph(sym,ACCENT,16),n,None),v,track),1))
            self.gauges.append((n,v,track))
        body=add(box('v',(21,18,21,14),11),add(box('h',0,9),self.heading,None,self.search),self.meters,self.banner,(self.grid,1),self.note)
        self.flow.addWidget(add(box(),side,line(True),(body,1)),1)
        self.out.setEnabled(False);self.draw()
        if auto:
            self.kick=QTimer(self);self.kick.setSingleShot(True);self.kick.timeout.connect(self.refresh);self.kick.start(1)
    def refresh(self):
        if self.child:return
        self.check.setEnabled(False);self.apps=None;self.out.setEnabled(False)
        self.message('正在读取本机配置，不会启动模型或 Docker。')
        self.scan('',self.receive)
    def receive(self,data):
        self.check.setEnabled(True)
        if not data:
            self.out.setEnabled(bool(self.data));self.draw()
            return self.message('读取未完成，请重新检测。若有数据，显示的是上次快照。',True)
        self.data=data;self.out.setEnabled(True)
        self.message('检测时间　'+data['at']+'   ·   点击「重新检测」可更新快照。'+(' 有 '+str(len(data['issues']))+' 类数据无法读取。' if data['issues'] else ''))
        self.select_section(self.section)
    def select_section(self,sec):
        switch=self.section!=sec;self.section=sec
        if switch:
            self.search.blockSignals(True);self.search.clear();self.search.blockSignals(False);self.search.clearAction.setVisible(False);self.grid.scrollToTop()
        self.draw()
        if sec=='桌面软件' and self.apps is None and not self.child:
            def apps(rows):
                self.apps=rows if rows is not None else [];self.draw()
                if rows is None:self.message('无法读取已登记软件。',True)
            self.scan('--apps',apps)
    def draw(self,*args):
        for k,b in self.buttons.items():b.update_state(k==self.section)
        self.heading.setText(self.section);groups=self.data.get('groups',{})
        soft=self.section=='桌面软件'
        vals=(self.apps or []) if soft else groups.get(self.section,[])
        busy=[k+' '+v.split('可用 ')[-1].split(' /')[0] for k,v in groups.get('存储',[]) if '已用 ' in v and float(v.split('已用 ')[-1].strip('%'))>=90]
        info={'概览':'硬盘空间偏低。剩余 '+ '   ·   '.join(busy) if busy else '查看硬件、存储和三端运行条件。','硬件':'含物理设备与虚拟显示驱动，显存取自 NVIDIA 驱动。','三端与运行':'桌面端关闭后仍可按需派单。这里只核对入口与进程，未调用模型。','网络':'仅列出本机适配器及链路速度，不获取网络地址或连接记录。','开发环境':'列出当前账户能定位的工具和默认 Python 包，未定位的程序可能在其他环境中。','存储':'仅检查本地分区容量和设备状态，不扫描你的文件。','桌面软件':'可检索卸载列表中的名称和版本。未覆盖所有便携软件和商店应用。'}
        self.meters.setVisible(self.section=='概览' and bool(groups))
        self.banner.setStyleSheet('color:'+('#934616;background:#fff4df;' if busy and self.section=='概览' else '#42399b;background:#f0efff;')+'padding:10px;border-radius:8px;')
        if groups and self.section=='概览':
            for (n,v,track),(label,value,pct) in zip(self.gauges,self.data.get('meters',[])):
                n.setText(label);v.setText(value)
                xx=max(.001,min(.998,pct/100))
                col='#d58023' if pct>=90 else ACCENT
                track.setStyleSheet('border-radius:2px;background:'+('qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 '+col+f',stop:{xx} '+col+f',stop:{xx+.001} #e5e8f2,stop:1 #e5e8f2)' if pct else '#e5e8f2'))
        self.banner.setText(info[self.section]);self.grid.setHorizontalHeaderLabels(['软件名称','版本'] if soft else ['项目','检测结果'])
        self.grid.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch if soft else QHeaderView.Interactive)
        if not soft:self.grid.setColumnWidth(0,188 if self.section=='三端与运行' else 149)
        q=self.search.text().strip().casefold();vals=[(k,v) for k,v in vals if q in (k+' '+v).casefold()]
        self.grid.setUpdatesEnabled(False)
        try:
            self.grid.clearSpans();self.grid.setRowCount(len(vals))
            for i,(name,val) in enumerate(vals):
                put(self.grid,i,0,name,MUTED)
                if self.section=='三端与运行':
                    key=next((k for k in m.ENDS if name.startswith(ACTOR[k])),None)
                    if key:self.grid.item(i,0).setIcon(icon(key,s=19))
                put(self.grid,i,1,val or '未提供',OFF if '未响应' in val or '未核实' in val else INK)
            if not vals:
                self.grid.setRowCount(1);self.grid.setSpan(0,0,1,2)
                put(self.grid,0,0,'没有匹配项，清空搜索可查看全部。' if q else '正在读取本机信息…' if self.child or not self.data else '本分类没有可显示的信息。',MUTED)
            self.grid.resizeRowsToContents()
        finally:self.grid.setUpdatesEnabled(True)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'grid'):self.grid.resizeRowsToContents()
    def export(self):
        name=QFileDialog.getSaveFileName(self,'导出本机摘要','本机体检.txt','文本文件 (*.txt)')[0]
        if not name:return
        try:
            with open(name,'x',encoding='utf-8-sig') as f:
                f.write(self.data['at']+'\n')
                for group,pairs in self.data['groups'].items():
                    f.write('\n【'+group+'】\n')
                    for k,v in pairs:f.write(k+'    '+v+'\n')
            self.message('已导出检测摘要，未包含软件明细。')
        except FileExistsError:self.message('同名文件已存在，请另选文件名。',True)
        except OSError as e:self.message(str(e),True)

class Permit(Window):
    def __init__(self,parent=None,db=m.DB,key=''):
        super().__init__(parent,db,'项目权限 · 任务中心',(1020,796))
        self.card={};self.g={};self.entries={};self.commands={};self.changed=[];self.checked=None;self.dirty=False;self.filling=False
        self.select=combo([]);self.select.setMaximumWidth(255);self.select.setMinimumWidth(130);self.select.setAccessibleName('当前项目')
        self.status=txt('',13,600,GREEN)
        head=add(box('h',(24,18,24,14),12),glyph('shield-check',ACCENT,24),txt('项目权限',21,700),13,(self.select,1),button('添加项目','plus',self.newproject,'soft'),None,self.status,button('','refresh-cw',self.reload,'ghost','重新读取授权'))
        self.flow.addWidget(head)
        self.rootname=clip(txt('',13,400,MUTED));self.rootname.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.locate=button('定位文件','route',self.open_move,'ghost','查找移动的文件并保留改动',30)
        self.compareBtn=button('版本对比','layers-3',self.compare_versions,'tint','比较不同目录的已授权文件',31)
        self.flow.addWidget(add(box('h',(25,0,25,8),7),glyph('folder',MUTED,15),(self.rootname,1),self.compareBtn,self.locate))
        self.tab=tabs(['1   执行端与文件','2   运行设置','3   确认授权','审核与写回'])
        self.renewbtn=button('仅续期',None,lambda:guard(self,self.renew),'tint','延长有效期，保留现有副本、命令和未写回的改动',h=31)
        self.revoke=button('撤销授权',None,lambda:guard(self,self.withdraw),'alert',h=31)
        self.flow.addWidget(add(box('h',(24,0,24,0),8),self.tab,None,self.renewbtn,self.revoke));self.flow.addWidget(line())
        self.pages=QStackedWidget();self.flow.addWidget(self.pages,1)
        self.edit_page();self.command_page();self.review_page();self.diff_page()
        self.next=button('下一步','arrow-right',lambda:guard(self,self.advance),'primary')
        self.previous=button('上一步','arrow-left',lambda:self.tab.setCurrentIndex(max(0,self.tab.currentIndex()-1)),'ghost')
        self.flow.addWidget(line());self.flow.addWidget(add(box('h',(23,13,23,14),10),(self.note,1),self.previous,self.next))
        self.tab.currentChanged.connect(self.goto)
        self.select.activated.connect(self.switched)
        self.cards(key)
        self.setAcceptDrops(True)
    def edit_page(self):
        page=box('v',(25,16,25,14),10)
        self.preset=combo(['快捷设置…','三端只读','三端可改副本','三端可修改并运行','清空选择'])
        self.preset.setFixedWidth(184);self.preset.activated.connect(self.apply_preset)
        self.roles={}
        h=box('v',0,6)
        for i,k in enumerate(m.ENDS):
            if i%3==0:
                role_row=box('h',0,11)
                add(h,role_row)
            self.roles[k]=cb=combo(roles);cb.setAccessibleName(ACTOR[k]+' 权限');cb.currentIndexChanged.connect(self.touch)
            cb.setMinimumWidth(109)
            add(role_row,(add(box('h',(10,10,9,10),7,RAIL,9),glyph(k,INK,22),txt(ACTOR[k],13,600,INK),(cb,1)),1))
        self.files=table(['授权文件','允许的操作','移除'],[0,174,83],46);self.files.setMinimumHeight(105)
        self.files.setFocusPolicy(Qt.StrongFocus)
        self.empty=add(box('v',15,8,RAIL,10),None,add(box(),None,glyph('folder-open',ACCENT,28),None),add(box(),None,txt('从项目目录选择文件，或拖到这里',15,600),None),add(box(),None,txt('默认只读，单个文件最大 256 KiB，合计不超过 4 MiB。',12,400,MUTED),None),None)
        self.filecount=txt('',13,400,MUTED);self.hours=num(1,720,24,' 小时');self.hours.valueChanged.connect(self.touch);self.hours.setFixedWidth(130)
        self.more=button('选文件','folder-open',self.pick,'tint')
        add(page,add(box(),txt('执行端权限',16,650),None,self.preset),h,
            txt('执行端只修改副本。写回原项目时，需在「审核与写回」中逐个确认文件。',13,400,MUTED,True),
            3,add(box('h',0,10),txt('允许访问的文件',16,650),self.filecount,None,button('允许新建','plus',self.newfile,'soft'),self.more),
            (self.files,1),(self.empty,1),add(box('h',0,12),txt('授权时长',13,600),self.hours,None,txt('只共享清单中的文件',12,400,MUTED)))
        self.pages.addWidget(page)
    def command_page(self):
        page=box('v',(24,14,24,12),10)
        self.cmds=table(['操作名称','固定 Python 入口和参数','移除'],[146,0,76],39);self.cmds.setMinimumHeight(65)
        self.image=combo(['请选择本地 Python 镜像']);self.image.setEditable(True);self.image.setMinimumWidth(185)
        self.image.currentTextChanged.connect(self.touch)
        self.ram=num(96,8192,256,' MiB');self.seconds=num(5,7200,90,' 秒')
        self.ram.valueChanged.connect(self.touch);self.seconds.valueChanged.connect(self.touch)
        self.start=QCheckBox('需要运行命令时，允许自动启动 Docker Desktop');self.start.toggled.connect(self.touch)
        self.detect=button('检测镜像','refresh-cw',self.images)
        self.hint=card('terminal','在断网容器中执行','只运行批准的命令。若由任务中心启动 Docker，队列空闲且没有其他容器运行时会自动关闭它。')
        self.quick=button('添加语法检查','file-check-2',lambda:self.register('check',['-m','compileall','-q','.']),'tint')
        add(page,self.hint,add(box('h',0,8),txt('允许的命令',16,600),None,self.quick,button('添加命令','plus',self.command)),
            (self.cmds,1),add(box('h',0,12),(group('运行环境',self.image),2),add(box('v',0,0),23,self.detect),(group('内存上限',self.ram),1),(group('超时时间',self.seconds),1)),
            self.start,txt('运行环境可从本地镜像中选择。自定义镜像需要 Python 和 timeout，不会自动下载。',12,400,MUTED,True))
        self.pages.addWidget(page)
    def review_page(self):
        pg=box('v',(24,16,24,15),12)
        self.summary=QTextEdit();self.summary.setReadOnly(True);self.summary.setFont(font(14));self.summary.setStyleSheet('QTextEdit{background:#fff;border:1px solid #dfe3ee;border-radius:8px;padding:6px 13px}')
        add(pg,card('clipboard-check','确认前不会改变权限','选中片段可能发送给接收端模型。运行命令时，容器可访问本次所选全部副本。任务结果对三端可见。'),(self.summary,1))
        self.pages.addWidget(pg)
    def diff_page(self):
        pg=box('v',(24,15,24,14),10)
        self.choose=combo([]);self.choose.setAccessibleName('待审核文件');self.choose.currentIndexChanged.connect(lambda *_:guard(self,self.diff))
        self.exportbtn=button('另存副本','download',lambda:guard(self,self.export))
        self.verdict=txt('',13,600,INK,True)
        self.reviewhint=txt('',12,400,MUTED,True)
        self.doneTitle=txt('',17,650,INK,True);self.doneTitle.setAlignment(Qt.AlignCenter)
        self.doneHint=txt('',13,400,MUTED,True);self.doneHint.setAlignment(Qt.AlignCenter)
        self.waitAction=button('查看下一份差异','arrow-right',self.review_next,'tint')
        self.waitbox=add(box('v',20,12,RAIL,10),None,add(box(),None,glyph('file-check-2',GREEN,30),None),self.doneTitle,self.doneHint,5,add(box(),None,self.waitAction,None),None)
        self.selectionHint=txt('选择待审核文件…',13,400,MUTED);self.selectionHint.setParent(self.choose)
        self.selectionHint.setAttribute(Qt.WA_TransparentForMouseEvents);self.selectionHint.adjustSize();self.selectionHint.move(10,7)
        self.selectionHint.hide()
        self.waitbox.hide()
        self.diffview=QPlainTextEdit();self.diffview.setAccessibleName('与原项目的完整差异');self.diffview.setReadOnly(True);self.diffview.setFont(font(14,400,True));self.highlights=Highlights(self.diffview.document())
        self.receipt=QPlainTextEdit();self.receipt.setReadOnly(True);self.receipt.setFont(font(13,400,True));self.receipt.setMaximumHeight(126);self.receipt.hide()
        self.receiptbtn=button('查看检查记录','file-text',self.toggle_record,'ghost',h=30);self.receiptbtn.hide()
        self.fileRow=add(box('h',0,9),txt('文件',13,600),(self.choose,1),self.exportbtn)
        self.reviewRow=add(box('h',0,8),(self.verdict,1),self.receiptbtn)
        add(pg,self.fileRow,self.reviewRow,self.receipt,(self.diffview,1),(self.waitbox,1),
            self.reviewhint)
        self.pages.addWidget(pg)
    def review_next(self):
        if self.choose.currentIndex()>=0:return
        if self.changed:
            self.choose.setCurrentIndex(0);self.diffview.setFocus()
        else:self.reject()
    def toggle_record(self):
        self.receipt.setVisible(self.receipt.isHidden())
        self.receiptbtn.setText('  收起检查记录' if not self.receipt.isHidden() else '  查看检查记录')
        self.receiptbtn.setAccessibleName(self.receiptbtn.text().strip())
    def compare_versions(self):
        if self.dirty:self.message('请先完成或放弃未保存的权限草稿。',True);return
        if not self.card or not self.valid:return
        from versions_ui import launch
        launch(self,self.db,self.card['project'],self.moved)
    def cards(self,key=''):
        with m.connect(self.db) as c:
            self.projects={x['project']:x for x in m.many(c,"SELECT project,title,root,brief,rev FROM projects WHERE archived=0 AND root<>'' ORDER BY project")}
        self.select.clear();self.select.addItems(list(self.projects))
        self.select.setPlaceholderText('请选择项目');self.select.setCurrentIndex(list(self.projects).index(key) if key in self.projects else -1 if key else 0)
        self.load()
    def open_move(self):
        if self.dirty:self.message('请先保存或放弃范围设置草稿，再定位文件。',True);return
        if not self.card or not self.valid:return
        from move_ui import open_for
        open_for(self,self.db,self.card['project'],self.moved)
    def moved(self,result):
        self.applied=result['project'];owner=self.parent()
        if result['task'] and hasattr(owner,'moved'):
            self.accept();owner.moved(result);return
        if result.get('relocated'):
            self.select.blockSignals(True)
            try:self.cards(result['project'])
            finally:self.select.blockSignals(False)
        else:self.load()
        self.message('项目位置已更新，任务和工作副本已保留。')
        if hasattr(owner,'moved'):owner.moved(result)
    def load(self):
        self.locate.setEnabled(False);self.compareBtn.setEnabled(False)
        key=self.select.currentText();self.card=self.projects.get(key,{})
        self.pages.setEnabled(bool(key));self.tab.setEnabled(bool(key));self.next.setEnabled(bool(key))
        if not key:
            self.rootname.clear();self.status.clear();self.g={};self.changed=[];self.checked=None
            self.renewbtn.hide();self.revoke.setEnabled(False);self.message('当前项目没有关联目录，请选择已登记项目或添加项目。');return
        self.filling=True;self.g,files=grantinfo(self.db,key)
        g=self.g;self.valid=active(g,self.card['root']);self.dirty=False
        self.rootname.setToolTip(self.card['root']);self.fit_root();self.locate.setEnabled(self.valid)
        QTimer.singleShot(0,self.fit_root)
        moved=self.valid and not Path(self.card['root']).is_dir()
        self.compareBtn.setEnabled(self.valid and not moved)
        self.locate.setText('  定位项目' if moved else '  定位文件')
        self.locate.setAccessibleName(self.locate.text().strip())
        self.locate.setToolTip('找回移动或改名后的目录，保留任务和授权' if moved else '查找移动的文件并保留改动')
        self.status.setText(('有效至 '+datetime.fromtimestamp(g['until_ts']).strftime('%m/%d %H:%M')) if self.valid else ('已撤销' if g.get('invalid') else '已失效' if g else '未授权'))
        self.status.setStyleSheet('color:'+(GREEN if self.valid else MUTED)+';background:transparent;')
        self.revoke.setEnabled(bool(g and not g['invalid']));self.renewbtn.setVisible(self.valid)
        rights=json.loads(g['rights']) if self.valid else {}
        for end,w in self.roles.items():w.setCurrentIndex(list(roles.values()).index(rights.get(end)))
        self.entries={f['path']:'new' if f['added'] else 'w' if f['editable'] else 'r' for f in files}
        self.changed=[f['path'] for f in files if f['changed']];self.commands=json.loads(g.get('commands','{}'))
        opts=json.loads(g.get('options','{}'))
        self.hours.setValue(24);self.seconds.setValue(opts.get('timeout',90));self.ram.setValue(opts.get('memory',256));self.start.setChecked(bool(opts.get('start_docker',False)))
        self.image.clear();self.image.addItem('请选择本地 Python 镜像',ops.DEFAULT_IMAGE)
        if g and g['image']!=ops.DEFAULT_IMAGE:self.image.addItem('当前已登记镜像',g['image']);self.image.setCurrentIndex(1)
        self.populate_files();self.populate_cmds()
        self.tab.setTabText(3,'审核与写回'+('  '+str(len(self.changed)) if self.changed else ''))
        self.choose.blockSignals(True);self.choose.clear();self.choose.addItems(self.changed)
        self.choose.setEnabled(bool(self.changed));self.fileRow.setVisible(bool(self.changed))
        if self.changed:self.choose.setCurrentIndex(0)
        self.choose.blockSignals(False)
        self.filling=False;self.goto(self.tab.currentIndex())
    def fit_root(self):
        if not sip.isdeleted(self) and self.card:
            self.rootname.setText(self.rootname.fontMetrics().elidedText(self.card['root'],Qt.ElideMiddle,max(90,self.rootname.width()-7)))
    def resizeEvent(self,e):
        super().resizeEvent(e)
        if hasattr(self,'rootname'):self.fit_root()
    def touch(self,*a):
        if not self.filling:self.dirty=True
    def discard(self):return not self.dirty or ask(self,'尚未保存','放弃这次未确认的范围设置？现有授权不会改变。','放弃草稿')
    def reject(self):
        if self.discard():super().reject()
    def reload(self):
        if self.discard():self.cards(self.card.get('project',''))
    def switched(self,i):
        if self.discard():self.load()
        else:self.select.setCurrentText(self.card.get('project',''))
    def apply_preset(self,i):
        if not i:return
        for key,cb in self.roles.items():
            if i==4 or key in peers.BUILTINS:cb.setCurrentIndex([0,1,2,4,0][i])
        self.preset.setCurrentIndex(0)
    def goto(self,i):
        self.pages.setCurrentIndex(i)
        self.previous.setVisible(i in (1,2));self.next.setVisible(True);self.next.setEnabled(bool(self.card))
        self.next.setText('  '+['下一步','核对范围','重新授权' if self.g else '确认并授权','写回此文件'][i]);self.next.setAccessibleName(self.next.text().strip())
        self.next.setIcon(icon(['arrow-right','arrow-right','shield-check','file-check-2'][i],PAPER,16))
        self.message(['确认授权前，所有修改都只保存在本窗口。','只需读写文件时，可在上一步选择不含运行权限的选项。','请核对执行端、文件、命令和有效期。','这里显示已授权副本与原文件的差异。'][i])
        if self.changed and i in (0,2):self.message(f'有 {len(self.changed)} 个文件待审核。点「仅续期」可延长授权并保留改动。' if self.valid else f'有 {len(self.changed)} 个待审核文件。重新授权前请先另存。',True)
        if i==2:
            try:self.summary.setHtml(self.description(self.proposal()))
            except (ValueError,OSError) as e:self.summary.setPlainText(str(e));self.next.setEnabled(False);self.message('请返回上一步修正。',True)
        if i==3:guard(self,self.diff)
    def advance(self):
        i=self.tab.currentIndex()
        if i==0:
            self.validate_files()
            self.tab.setCurrentIndex(1 if self.needs_run() else 2)
        elif i==1:self.proposal();self.tab.setCurrentIndex(2)
        elif i==2:self.save()
        else:self.publish()
    def newproject(self):
        if not self.discard():return
        name=QFileDialog.getExistingDirectory(self,'选择现有项目文件夹')
        if not name:return
        def register():
            root=Path(name)
            ops.check(root!=Path(root.anchor) and root.drive.endswith(':') and root.resolve()==root,'请选择本机实际项目目录，不支持盘符根目录或链接。')
            for k,c in self.projects.items():
                if Path(c['root'])==root:self.cards(k);return
            key=re.sub('[^a-z0-9_-]+','-',root.name.lower()).strip('-_')[:34] or 'project'
            if key in self.projects or key=='project':key+='-'+hashlib.sha256(str(root).encode()).hexdigest()[:7]
            if ask(self,'添加项目',f'登记 {root} 为 {key}？三端能看到项目名称和位置。不会扫描目录或授权文件。','添加项目'):
                m.call('user','project_save',dict(project=key,title=root.name,rev=0,root=str(root),brief='本地项目，仅使用人工选择的文件。'),self.db)
                self.cards(key)
        guard(self,register)
    def populate_files(self):
        self.files.setRowCount(0);self.files.setRowCount(len(self.entries))
        self.files.setVisible(bool(self.entries));self.empty.setVisible(not self.entries)
        self.filecount.setText(str(len(self.entries))+' 个')
        for i,(name,kind) in enumerate(self.entries.items()):
            put(self.files,i,0,name)
            cb=combo(['只读','可改副本'] if kind!='new' else ['新建副本'],int(kind=='w'))
            cb.setEnabled(kind!='new')
            cb.currentTextChanged.connect(lambda v,k=name:self.editability(k,v))
            self.files.setCellWidget(i,1,add(box('h',(4,4,10,4)),cb))
            self.files.setCellWidget(i,2,add(box('h',0,0),None,button('','x',lambda k=name:self.remove(k),'ghost','移除 '+name,29),None))
    def editability(self,k,text):
        self.entries[k]=modes[text];self.touch()
    def remove(self,k):
        self.entries.pop(k,None);self.touch();self.populate_files()
    def pick(self):
        vals=QFileDialog.getOpenFileNames(self,'选择可共享的文件',self.card['root'],'代码与文本 ('+' '.join('*'+k for k in sorted(ops.EXT))+')')[0]
        if vals:guard(self,lambda:self.add_files(vals))
    def dragEnterEvent(self,e):
        if self.card and self.tab.currentIndex()==0 and e.mimeData().hasUrls() and all(u.isLocalFile() for u in e.mimeData().urls()):e.acceptProposedAction()
    def dropEvent(self,e):
        if self.tab.currentIndex()!=0:return
        guard(self,lambda:self.add_files([u.toLocalFile() for u in e.mimeData().urls()]));e.acceptProposedAction()
    def add_files(self,paths):
        root=Path(self.card['root']);pending=dict(self.entries);seen={k.casefold() for k in pending}
        for p in paths:
            ops.check(Path(p).is_relative_to(root),'请只选当前项目文件夹内的文件。')
            key=Path(p).relative_to(root).as_posix()
            if key.casefold() in seen:continue
            ops.check(len(pending)<100,'每次最多授权 100 个文件。')
            ops.on_disk(root,key);pending[key]='r';seen.add(key.casefold())
        self.entries=pending;self.touch();self.populate_files();self.message('新增文件默认只读。需要修改时，在文件右侧改为「可改副本」。')
    def newfile(self):
        val,ok=QInputDialog.getText(self,'允许新建副本','输入项目内的新文件名，例如 tests/check.py')
        if not ok:return
        def act():
            k=val.strip().replace('\\','/')
            _,raw=ops.on_disk(self.card['root'],k,True)
            ops.check(raw is None and k.casefold() not in {x.casefold() for x in self.entries},'文件已存在或重复。')
            self.entries[k]='new';self.touch();self.populate_files()
        guard(self,act)
    def populate_cmds(self):
        self.cmds.setRowCount(0);self.cmds.setRowCount(len(self.commands))
        for i,(k,argv) in enumerate(self.commands.items()):
            put(self.cmds,i,0,k);put(self.cmds,i,1,'python '+shlex.join(argv),MUTED)
            self.cmds.setCellWidget(i,2,add(box('h'),None,button('','x',lambda name=k:self.remove_cmd(name),'ghost','移除命令',28),None))
    def remove_cmd(self,name):
        self.commands.pop(name,None);self.touch();self.populate_cmds()
    def register(self,name,args):
        if not re.fullmatch('[A-Za-z0-9_-]{1,40}',name):self.message('命令名用字母、数字、下划线或短横线。',True);return False
        if name in self.commands:self.message('该名称已登记。替换前先移除旧命令。',True);return False
        if len(self.commands)>=16:self.message('一个项目最多登记 16 条命令。',True);return False
        self.commands[name]=args;self.touch();self.populate_cmds();self.message('已加入草稿。命令只在获授权后由派单触发。');return True
    def command(self):
        w=Form(self,'添加固定操作',475)
        choices={k:[k] for k in self.entries if k.endswith('.py')}
        for n in ('unittest','pytest','compileall','doctest','timeit'):choices['模块 · '+n]=['-m',n]
        exe=w.fw.ComboBox();exe.addItems(list(choices))
        name=w.fw.LineEdit();name.setText('test' if 'test' not in self.commands else 'test'+str(len(self.commands)+1))
        args=w.fw.LineEdit();args.setPlaceholderText('例如 --epochs 2，不需要输入 python')
        w.field('操作名称',name);w.field('选择已授权的脚本或模块',exe);w.field('固定参数（可选）',args)
        def save():
            cmd=choices[exe.currentText()]+shlex.split(args.text())
            ops.check(self.register(name.text().strip(),cmd),'操作名称无效或重复，请改名。')
        w.finish('加入草稿',save)
    def images(self):
        if self.child:return
        self.detect.setEnabled(False);self.message('正在查询本地 Docker，不会启动引擎或下载镜像。')
        def done(result):
            self.detect.setEnabled(True)
            if not result or not result['engine']:return self.message('Docker 引擎未响应。请手动启动 Docker 后重试。',True)
            for k,v in result['images'].items():
                if self.image.findData(k)<0:self.image.addItem(v+'  ·  '+k[7:17],k)
            self.message(f"发现 {len(result['images'])} 个本地镜像。请选择已确认包含 Python 和 timeout 的环境。")
        self.scan('--docker',done)
    def needs_run(self):return any(roles[x.currentText()] in ('run','full') for x in self.roles.values())
    def validate_files(self):
        perm={k:roles[x.currentText()] for k,x in self.roles.items() if roles[x.currentText()]}
        ops.check(perm,'先为至少一个端选择权限。')
        ops.check(1<=len(self.entries)<=100,'请选择 1 至 100 个允许访问的文件。')
        ops.check(len({k.casefold() for k in self.entries})==len(self.entries),'文件名重复。')
        if any(r in ('edit','full') for r in perm.values()):ops.check(any(v!='r' for v in self.entries.values()),'要编辑副本，请先把至少一个文件设置为「可改副本」。')
        total=0
        for k,v in self.entries.items():
            _,raw=ops.on_disk(self.card['root'],k,v=='new')
            ops.check(v!='new' or raw is None,'新文件已存在，需重新选择。')
            total+=len(raw or b'')
        ops.check(total<=ops.MAX_TOTAL,'文件总量超过 4 MiB，请减少文件。')
        return perm
    def proposal(self):
        perm=self.validate_files();run=self.needs_run()
        if run:
            ops.check(self.commands,'请先添加一项操作，例如「添加语法检查」。')
            for k,args in self.commands.items():
                ops.check(args[0]=='-m' or args[0] in self.entries,'命令 '+k+' 使用了未选中的文件，请添加或移除此命令。')
        ix=self.image.findText(self.image.currentText())
        img=self.image.itemData(ix) if ix>=0 else self.image.currentText().strip()
        if run:ops.check(re.fullmatch(r'sha256:[0-9a-f]{64}',img or ''),'请从列表选择环境，或填写完整的本地镜像 ID。')
        return dict(project=self.card['project'],root=self.card['root'],files=dict(self.entries),rights=perm,
           commands=dict(self.commands) if run else {},hours=self.hours.value(),timeout=self.seconds.value(),memory=self.ram.value(),
           image=img if run else ops.DEFAULT_IMAGE,start_docker=run and self.start.isChecked())
    def description(self,a):
        def section(label,body):
            return '<p style="margin:12px 0 8px;color:#5746cb;"><b>'+escape(label)+'</b></p><p style="line-height:145%;margin:0 0 7px;color:#343b50">'+escape(body).replace('\\n','<br>')+'</p>'
        out=section('目录与有效期',a['root']+'    ·    '+str(a['hours'])+' 小时')
        out+='<p style="margin:12px 0 8px;color:#5746cb;"><b>允许的操作</b></p>'
        for k,w in self.roles.items():out+='<p style="margin:5px 0;color:#323951;">'+logo_html(k)+ACTOR[k]+'　'+escape(w.currentText())+'</p>'
        out+=section('文件范围','\\n'.join({v:k for k,v in modes.items()}[mode]+'　　'+name for name,mode in a['files'].items()))
        if a['commands']:
            out+=section('隔离运行',f"{a['memory']} MiB    {a['timeout']} 秒    "+('允许按需启动 Docker' if a['start_docker'] else '不自动启动 Docker')+'\\n'+('请选择本地 Python 镜像' if a['image']==ops.DEFAULT_IMAGE else a['image']))
            out+=section('批准的操作','\\n'.join(k+'　　python '+shlex.join(args) for k,args in a['commands'].items()))
        else:out+=section('命令权限','本次不能执行检查。若计划写回原项目，请先给一个执行端运行权限并登记检查命令。')
        if self.changed:out+='<p style="color:#ae4917"><b>原副本有未写回内容。仅延长时间请用「仅续期」。重新授权会从磁盘建立新副本。</b></p>'
        return out
    def current(self):
        g,_=grantinfo(self.db,self.card['project'])
        ops.check(all(g.get(k)==self.g.get(k) for k in ('gid','seq','invalid','until_ts')),'已有项目更新，请刷新后核对。')
    def save(self):
        a=self.proposal()
        msg=f"确认给 {', '.join(ACTOR[x] for x in a['rights'])} 授权 {len(a['files'])} 个文件，有效 {a['hours']} 小时？"
        if self.g:msg+='\n将从磁盘重新建立副本，替换此前的授权。'
        if self.changed:msg+=f'\n现有 {len(self.changed)} 个未写回文件不会带入新副本，请先另存。'
        if not ask(self,'确认项目范围',msg,'重新建立副本' if self.g else '确认建立副本'):return
        self.current();ops.grant(m,a,self.db);self.applied=self.card.get('project','');self.tab.setCurrentIndex(0);self.load();self.message('授权已保存。现在可以在「新建任务」里选择项目操作。')
    def renew(self):
        self.current()
        g=self.g
        ops.check(active(g,self.card['root']),'此授权已失效，请重新核对范围。')
        ops.check(not self.dirty,'请先刷新或完成范围修改。续期只延长当前已生效的授权。')
        hours,ok=QInputDialog.getInt(self,'仅续期','在原到期时间上增加多少小时？',24,1,720)
        if not ok:return
        until=g['until_ts']+hours*3600
        ops.check(until<=time.time()+720*3600,'续期后剩余有效期不能超过 30 天。')
        stamp=datetime.fromtimestamp(until).strftime('%Y-%m-%d %H:%M')
        who='、'.join(ACTOR[k] for k in json.loads(g['rights']))
        if not ask(self,'确认续期',self.card['project']+' 将授权 '+who+' 至 '+stamp+'。将保留当前文件、命令和所有未写回的改动。','确认续期'):return
        with m.connect(self.db,True) as c:
            a,_=ops.get(m,c,self.card['project'],'user')
            ops.check(a['gid']==g['gid'] and a['seq']==g['seq'] and a['until_ts']==g['until_ts'],'授权或文件已变动，请刷新。')
            c.execute('UPDATE grants3 SET until_ts=? WHERE gid=?',(until,g['gid']))
            ops.record(c,g['gid'],'user','extend',str(until))
        self.load();self.message('有效期已延长，工作副本保持不变。')
    def withdraw(self):
        if not ask(self,'撤销授权','停止本项目的自动文件操作？历史与已保存的副本会保留。','撤销授权'):return
        self.current();ops.revoke(m,self.card['project'],self.db);self.load();self.message('授权已撤销。')
    def diff(self):
        self.checked=None;self.next.setEnabled(False);self.exportbtn.setEnabled(False);self.diffview.clear()
        self.note.setToolTip('')
        if self.choose.currentText():self.message('请核对当前文件与原项目的差异。')
        elif not self.changed:self.message('当前没有待审核文件。')
        self.receiptbtn.hide();self.receipt.hide();self.receipt.clear();self.receiptbtn.setText('  查看检查记录')
        k=self.choose.currentText()
        self.receiptbtn.setAccessibleName('查看检查记录')
        self.reviewhint.clear();self.reviewhint.setToolTip('')
        self.next.setText('  写回此文件');self.next.setAccessibleName('写回此文件')
        self.diffview.setVisible(bool(k));self.waitbox.setVisible(not k)
        self.selectionHint.setVisible(not k and bool(self.changed))
        self.reviewRow.setVisible(bool(k));self.next.setVisible(bool(k))
        self.waitAction.setText('  查看下一份差异' if self.changed else '  完成审核')
        self.waitAction.setIcon(icon('arrow-right' if self.changed else 'circle-check',ACCENT,17))
        self.waitAction.setAccessibleName(self.waitAction.text().strip())
        self.waitAction.setToolTip(('只查看差异，不会写回  ·  '+self.changed[0]) if self.changed else '关闭审核窗口')
        if not k:self.waitAction.setFocus()
        self.doneTitle.setText('还有 '+str(len(self.changed))+' 个文件待审核' if self.changed else '没有待写回的文件')
        self.doneHint.setText('选择一个文件以查看完整差异。' if self.changed else '新任务的改动会显示在这里。')
        if not k:
            text='请先从上方选择文件，再核对差异。' if self.changed else '当前项目没有待写回的改动。'
            self.verdict.setText(text);self.verdict.setStyleSheet('color:'+MUTED+';background:transparent;')
            self.choose.setToolTip(text)
            return
        gid=self.g['gid'];seq,checksum,delta=ops.preview(m,gid,k,self.db)
        with m.connect(self.db) as c:
            ok=c.execute("""SELECT d.id,d.result FROM deliveries d JOIN jobs3 j USING(n)
            WHERE j.gid=? AND d.status='done' AND json_extract(j.receipt,'$.verified_seq')=? ORDER BY d.n DESC LIMIT 1""",(gid,seq)).fetchone()
        if ok:
            import proof50
            with m.connect(self.db) as c:
                grant=m.one(c,'SELECT * FROM grants3 WHERE gid=?',gid)
                data=dict(c.execute('SELECT path,current FROM files3 WHERE gid=?',(gid,)))
                valid=proof50.approval(c,grant,data)
                if not valid:ok=None
        self.diffview.setPlainText(delta);self.diffview.verticalScrollBar().setValue(0);self.receiptbtn.setVisible(bool(ok))
        adding=self.entries.get(k)=='new'
        self.next.setText('  新建此文件' if adding else '  写回此文件')
        self.next.setAccessibleName(self.next.text().strip())
        count=sum(x.startswith('+') for x in delta.splitlines()[2:]);minus=sum(x.startswith('-') for x in delta.splitlines()[2:])
        effect='新文件，不覆盖已有文件。' if adding else '写回前会先备份原文件。'
        self.reviewhint.setText(f'新增 {count} 行，删除 {minus} 行。{effect}只处理当前文件，包含该文件尚未写回的全部改动。')
        if ok:self.receipt.setPlainText(ok['id']+'\n'+str(ok['result'] or ''))
        self.checked=(gid,k,seq,checksum);self.exportbtn.setEnabled(True)
        live=active(self.g,self.card['root'])
        self.verdict.setText(f'副本 v{seq}　·　'+('授权已失效，仅可另存。' if not live else '检查通过，请逐行核对后再写回。' if ok else '尚未通过检查，请先派发「运行检查」任务。'))
        if live and ok:
            with m.connect(self.db) as c:
                for entry in c.execute('SELECT path,original FROM files3 WHERE gid=?',(gid,)):
                    name=entry['path'];original=entry['original']
                    try:
                        actual=ops.on_disk(self.card['root'],name,original is None)[1]
                        if original==actual:continue
                        reason='已在原项目中改变'
                    except FileNotFoundError:reason='已移走或删除'
                    except (OSError,ValueError):reason='当前无法核对'
                    self.verdict.setText(name+' '+reason+'，已暂停写回。')
                    self.message('点「'+self.locate.text().strip()+'」核对新路径，保留改动和测试命令。',True)
                    ok=None
                    break
        if len(self.changed)>1:
            self.next.setText('  整组审核');self.next.setAccessibleName('整组审核')
            self.verdict.setText('共 '+str(len(self.changed))+' 个文件待处理。为保持与测试版本一致，请整组审核。')
        self.next.setEnabled(bool(live and (ok or len(self.changed)>1)))
        self.verdict.setStyleSheet('color:'+(GREEN if ok and live else OFF)+';background:transparent;')
    def export(self):
        if not self.checked:return
        gid,key,seq,checksum=self.checked
        name=QFileDialog.getSaveFileName(self,'另存副本',Path(key).name)[0]
        if not name:return
        ops.check(not Path(name).resolve().is_relative_to(Path(self.card['root']).resolve()),'另存到项目目录以外，修改原项目请使用审核写回。')
        with m.connect(self.db) as c:data=m.one(c,'SELECT current FROM files3 WHERE gid=? AND path=?',gid,key)['current']
        ops.check(ops.sha(data)==checksum,'副本内容有变化，请刷新。')
        with Path(name).open('xb') as f:f.write(data)
        self.message('已导出副本。')
    def publish(self):
        if not self.checked or not self.next.isEnabled():return
        if len(self.changed)>1:
            from studio50 import Studio
            owner=self.parentWidget()
            while owner and not hasattr(owner,'projects'):owner=owner.parentWidget()
            if owner and hasattr(owner,'studio'):
                self.accept();owner.studio(self.card['project'],1)
            else:self.message('请从主窗口打开项目工作台进行整组验收。',True)
            return
        target=self.checked
        gid,key,seq,checksum=target
        adding=self.entries.get(key)=='new'
        destination=str(Path(self.card['root'])/key)
        summary=f'副本 v{seq} 已通过检查。请确认已核对全部差异。\n\n{destination}\n\n'
        summary+=('只新建这个文件。若目标已存在，将停止写入。' if adding else '只替换这个文件。写回前会备份原文件，原文有变化时会停止。')
        if not ask(self,'写回原项目',summary,'确认新建' if adding else '备份并写回'):return
        ops.check(self.checked==target,'文件已切换，请重新核对。')
        ops.publish(m,*target,path=self.db);self.load()
        if self.changed:
            self.choose.setCurrentIndex(-1);self.waitAction.setFocus()
        self.doneTitle.setText(('已新建 ' if adding else '已写回 ')+key)
        self.doneHint.setText(('新文件内容已核对。' if adding else '原文件已备份，写回内容已核对。')+(('下一份待审文件为 '+self.changed[0]+'。') if self.changed else '所有文件均已写回。'))
        self.reviewhint.setText(self.reviewhint.fontMetrics().elidedText(destination,Qt.ElideMiddle,max(250,self.width()-66)));self.reviewhint.setToolTip(destination)
        self.message(('已新建 ' if adding else '已写回 ')+key+f'  ·  v{seq}  ·  '+(f'剩余 {len(self.changed)} 个文件待审核。' if self.changed else '全部写回完成。'))
        self.note.setToolTip(destination)


class Dispatch(Window):
    types={'文字任务':'text','审阅代码':'read','改工作副本':'edit','运行检查':'run','修改并检查':'edit_run'}
    def __init__(self,parent,gid=None):
        super().__init__(parent,parent.path,'新建任务',(675,730))
        self.setMinimumSize(542,510);self.resize(686,min(718,QApplication.primaryScreen().availableGeometry().height()-60))
        self.pending=None
        self.owner=parent;self.projects=dict(parent.projects);self.uid=uuid.uuid4().hex
        self.locate=button('定位文件','route',self.open_move,'tint',h=32);self.locate.hide()
        self.compareBtn=button('版本对比','layers-3',self.compare_versions,'ghost',h=32)
        import budget_ui
        self.budgetBtn=button('建议与预算','sliders-horizontal',lambda:budget_ui.options(self),'ghost')
        self.flow.addWidget(add(box('h',(24,18,24,15),10),glyph('send',ACCENT,20),txt('新建任务',20,700),None,self.budgetBtn,self.locate,self.compareBtn,button('管理权限','shield-check',self.permit,'ghost')))
        self.flow.addWidget(line())
        body=box('v',(24,14,24,14),9,PAPER)
        scroll=QScrollArea();scroll.setFrameShape(QFrame.NoFrame);scroll.setWidgetResizable(True);scroll.setWidget(body);scroll.setStyleSheet('QScrollArea{background:white;}')
        self.flow.addWidget(scroll,1)
        self.project=combo(self.projects);self.to=agent_choice(m.ENDS);self.to.setParent(self);self.to.hide()
        self.dest=box('h',0,9);self.agentButtons=[]
        from PyQt5.QtWidgets import QButtonGroup
        self.exclusive=QButtonGroup(self)
        for i,key in enumerate(m.ENDS):
            b=button(ACTOR[key],key,lambda i=i:self.to.setCurrentIndex(i),'soft',h=43)
            b.setIconSize(QSize(23,23));b.setCheckable(True);self.exclusive.addButton(b,i)
            b.setStyleSheet("QPushButton{color:#28334c;background:#fff;border:1px solid #dce0ec;border-radius:9px;padding:0 5px} QPushButton:hover{background:#f4f4fb} QPushButton:checked{background:#eeedff;color:#4034be;border:1px solid #887ef2;font-weight:600} QPushButton:focus{border:2px solid #7366e1}")
            self.agentButtons.append(b);add(self.dest,(b,1))
        with m.connect(self.db) as c:self.clients=peers.registry(c)
        choices=[]
        for i,key in enumerate(m.ENDS):
            self.agentButtons[i].setToolTip(key)
            if peers.available(key,self.clients):
                choices.append(i)
            else:
                self.agentButtons[i].setDisabled(True)
                self.to.model().item(i).setEnabled(False)
        if len(m.ENDS)>4:
            for btn in self.agentButtons:btn.hide()
            add(self.dest,self.to)
            self.to.show()
        self.lastproject='';self.lastkind='';self.pref={};self.formScroll=scroll
        self.project.setAccessibleName('项目')
        self.project.setCurrentText(parent.proj or (parent.cur or {}).get('task',{}).get('project',''))
        if parent.owner in m.ENDS:self.to.setCurrentIndex(m.ENDS.index(parent.owner))
        elif choices:self.to.setCurrentIndex(choices[0])
        self.kind=combo(self.types)
        self.scope=txt('',13,400,MUTED,True)
        self.scope.setStyleSheet('color:#443f91;background:#f2f2fd;padding:10px;border-radius:7px;')
        self.file=combo([]);self.command=combo([])
        self.filebox=group('授权文件',self.file);self.cmdbox=group('已批准的操作',self.command)
        self.line=num(1,100000,1,'');self.lines=num(1,200,80,'')
        self.line.setAccessibleName('起始行');self.lines.setAccessibleName('读取行数')
        self.range=add(box('h',0,10),group('起始行',self.line),group('行数上限',self.lines))
        self.line.setFixedWidth(93);self.lines.setFixedWidth(91)
        self.subject=inp('留空时根据任务内容生成');self.subject.setMaxLength(140)
        self.goal=QPlainTextEdit();self.goal.setPlaceholderText('例如，检查备份逻辑，给出最容易漏掉的边界情况。');self.goal.setFixedHeight(95)
        self.goalbox=group('任务要求',self.goal)
        self.criteria=inp('留空时要求返回结果、依据和未验证项')
        self.criteriaBox=group('验收标准（选填）',self.criteria)
        self.more=button('添加材料','plus',self.toggle_extra,'ghost')
        self.extra=QPlainTextEdit();self.extra.setPlaceholderText('只填写必要信息，避免口令、令牌和个人资料。');self.extra.setFixedHeight(77);self.extra.hide()
        self.auto=QCheckBox('派单后自动执行，使用接收端模型额度');self.auto.setChecked(False)
        self.confirmation=txt('',13,400,'#4b5680',True)
        self.goal.setTabChangesFocus(True);self.extra.setTabChangesFocus(True)
        self.extra.setAccessibleName('补充材料')
        self.target=combo([])
        self.conditions=QPlainTextEdit()
        self.conditions.setFixedHeight(90)
        self.conditions.setPlaceholderText('本单承担的目标条件，每行一项。可删除本次不承担的项目。')
        self.conditions.setTabChangesFocus(True)
        self.receipt=QCheckBox('仅收回执（不计入验收）')
        self.identifier=inp('同一工作优先接续，填 HC- 编号可查个人队列')
        self.optionsPane=add(box('v',0,10),group('标题（选填）',self.subject),self.criteriaBox,
                             group('工作标识',self.identifier),self.receipt)
        def select_goal():
            self.target.clear()
            self.target.addItem('临时任务 · 不关联目标',None)
            with m.connect(self.db) as c:
                for g in c.execute("SELECT * FROM goals WHERE project=? AND state='active' ORDER BY updated DESC",(self.project.currentText(),)):
                    self.target.addItem(g['title']+' · v'+str(g['rev']),dict(g))
        def chosen():
            g=self.target.currentData()
            self.conditions.setVisible(bool(g))
            self.criteriaBox.setEnabled(not g)
            self.conditions.setPlainText(g['criteria'] if g else '')
            self.target.setToolTip((g['rules'] or g['title']) if g else '')
            if g:self.receipt.setChecked(False)
            self.receipt.setEnabled(not g and self.kind.currentIndex()==0)
        self.target.currentIndexChanged.connect(chosen)
        self.project.currentIndexChanged.connect(select_goal)
        select_goal()
        if gid:
            for i in range(1,self.target.count()):
                if self.target.itemData(i)['gid']==gid:self.target.setCurrentIndex(i)
        chosen()
        self.optionsPane.hide()
        self.optionsButton=button('标题和验收标准（选填）','chevron-down',self.details,'ghost',h=30)
        self.optionsButton.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Fixed)
        add(body,add(box('h',0,13),(group('项目',self.project),3),(group('操作类型',self.kind),2)),
            self.target,self.conditions,group('执行端',self.dest),
            self.scope,add(box('h',0,12),(self.filebox,1),self.range),self.cmdbox,self.confirmation,self.goalbox,self.optionsButton,self.optionsPane,add(box('h',0,7),self.more,None,self.auto),self.extra,None)
        self.send=button('确认派发','send-horizontal',lambda:guard(self,self.submit),'primary',h=38)
        self.send.setAutoDefault(False)
        self.flow.addWidget(line());self.flow.addWidget(add(box('h',(23,14,23,14),9),(self.note,1),button('返回',None,self.reject),self.send))
        for cb in (self.project,self.to,self.kind):cb.currentIndexChanged.connect(self.update_fields)
        self.auto.toggled.connect(self.update_fields)
        self.command.currentIndexChanged.connect(self.describe_command)
        self.file.currentIndexChanged.connect(self.file_hint)
        self.update_fields()
        self.goal.setFocus()
        self.reserve=QTimer(self);self.reserve.setSingleShot(True);self.reserve.timeout.connect(self.fit_initial);self.reserve.start(0)
    def fit_initial(self):
        if self.kind.currentText()=='文字任务' and self.optionsPane.isHidden() and self.extra.isHidden():self.resize(self.width(),min(580,self.height()))
    def reject(self):
        if self.pending:return
        if any(x.strip() for x in (self.subject.text(),self.goal.toPlainText(),self.criteria.text(),self.extra.toPlainText())):
            if not ask(self,'放弃这份草稿？','已填内容尚未派发。关闭后将丢失这些内容。','放弃草稿'):return
        super().reject()
    def details(self):
        opened=self.optionsPane.isHidden()
        self.optionsPane.setVisible(opened)
        self.optionsButton.setIcon(icon('chevron-left' if opened else 'chevron-down',MUTED,16))
        self.optionsLabel()
        if opened:self.subject.setFocus();self.formScroll.ensureWidgetVisible(self.subject)
    def optionsLabel(self):
        word='标题' if self.kind.currentText()=='运行检查' else '标题和验收标准'
        label=('收起'+word) if not self.optionsPane.isHidden() else word+('（已填写）' if self.subject.text().strip() or (self.kind.currentText()!='运行检查' and self.criteria.text().strip()) else '（选填）')
        self.optionsButton.setText('  '+label);self.optionsButton.setAccessibleName(label)
    def file_hint(self,*a):
        if self.file.currentText():self.file.setToolTip(self.file.currentText())
    def describe_command(self,*a):
        name=self.command.currentText()
        args=json.loads(getattr(self,'g',{}).get('commands','{}')).get(name)
        if not args or self.kind.currentText() not in ('修改并检查','运行检查'):
            self.confirmation.hide();return
        self.confirmation.setText('python '+shlex.join(args)+'　·　'+('按需启动 Docker' if json.loads(self.g['options']).get('start_docker') else '需手动启动 Docker'))
        self.confirmation.show()
    def compare_versions(self):
        from versions_ui import launch
        snap=getattr(self.owner,'copyData',None)
        key=self.project.currentText()
        launch(self,self.db,key,self.moved,snap if snap and snap['key']==key else None,
               self.command.currentText() if self.lastkind in ('run','edit_run') else '',m.ENDS[self.to.currentIndex()])
    def permit(self):
        win=Permit(self,self.db,self.project.currentText());win.finished.connect(lambda *_:self.updated(getattr(win,'applied','')));win.open()
    def updated(self,*args):
        self.owner.refresh();self.projects=dict(self.owner.projects)
        last=args[0] if args and args[0] in self.projects else self.project.currentText()
        self.project.blockSignals(True);self.project.clear();self.project.addItems(list(self.projects));self.project.setCurrentText(last);self.project.blockSignals(False);self.update_fields()
    def toggle_extra(self):
        self.extra.setVisible(self.extra.isHidden())
        if not self.extra.isHidden():self.extra.setFocus();self.formScroll.ensureWidgetVisible(self.extra)
        self.more.setText('  收起材料' if not self.extra.isHidden() else ('  已附材料' if self.extra.toPlainText().strip() else '  添加材料'))
    def open_move(self):
        from move_ui import open_for
        open_for(self,self.db,self.project.currentText(),self.moved,self.command.currentText() if self.lastkind in ('run','edit_run') else '',m.ENDS[self.to.currentIndex()])
    def moved(self,result):
        old=self.file.currentText()
        if result['task'] and self.lastkind=='run':
            self.accept();self.owner.moved(result);return
        self.owner.moved(result);self.updated()
        target=result['moves'].get(old)
        if target and self.file.findText(target)>=0:self.file.setCurrentText(target)
        self.message('已运行复验，保留当前草稿。请核对后再派发。' if result['task'] else '路径已更新，请核对后再派发。')
    def update_fields(self,*_):
        self.locate.hide();self.compareBtn.hide()
        k=self.types[self.kind.currentText()];proj=self.project.currentText();end=m.ENDS[self.to.currentIndex()]
        file=k in ('read','edit','edit_run');run=k in ('run','edit_run')
        self.agentButtons[self.to.currentIndex()].setChecked(True)
        if self.lastproject:
            old=self.pref.setdefault(self.lastproject,{})
            if self.file.currentText() and self.lastkind in ('read','edit','edit_run'):old['file']=self.file.currentText()
            if self.command.currentText() and self.lastkind in ('run','edit_run'):old['cmd']=self.command.currentText()
        oldfile=self.pref.get(proj,{}).get('file','')
        oldcmd=self.pref.get(proj,{}).get('cmd','verify')
        self.optionsLabel()
        if self.lastkind in ('text','run') and k in ('read','edit_run','edit') and self.height()<710:self.resize(self.width(),min(718,self.screen().availableGeometry().height()-62))
        self.receipt.setEnabled(k=='text' and not self.target.currentData())
        self.lastproject=proj;self.lastkind=k;self.confirmation.hide()
        import executors
        with m.connect(self.db) as c:self.service=executors.profile(c,end)
        external=end not in peers.BUILTINS and not (k=='text' and (self.service or {}).get('enabled'))
        if external and self.auto.isChecked():self.auto.setChecked(False)
        self.auto.setVisible(k=='text' and not external);self.filebox.setVisible(file);self.range.setVisible(file);self.cmdbox.setVisible(run)
        self.goalbox.setVisible(k!='run');self.criteriaBox.setVisible(k!='run');self.more.setVisible(k!='run')
        if k=='run':self.extra.hide()
        elif self.extra.toPlainText().strip():self.extra.show()
        self.more.setText('  收起材料' if not self.extra.isHidden() else ('  已附材料' if self.extra.toPlainText().strip() else '  添加材料'))
        self.send.setEnabled(bool(proj));self.note.setText('')
        self.send.setText('  派发给接收端' if k=='text' and not self.auto.isChecked() else '  确认派发')
        self.send.setAccessibleName(self.send.text().strip())
        if not peers.available(end,self.clients):
            self.scope.setText('该身份已停用，请在连接管理中启用，或选择其他身份。')
            self.send.setEnabled(False);return
        if not proj:
            self.scope.setText('请先选择项目。');return
        if k=='text':
            self.scope.setText('发送文字和项目背景。如需读写文件或运行测试，请切换操作类型。')
            self.message('派发后自动执行。' if self.auto.isChecked() else '等待接收端人工接手。');return
        if external and k!='run':
            self.send.setEnabled(False);self.scope.setText('外部客户端可手动接手文字任务，或运行已批准的本地检查。');return
        self.g,files=grantinfo(self.db,proj)
        self.file.clear();self.command.clear()
        if not active(self.g,self.owner.api('project_get',project=proj)['root']):
            self.scope.setText('项目尚未授权，请点「管理权限」选择文件。' if self.owner.api('project_get',project=proj)['root'] else '该项目没有关联目录，请先选择已登记的代码项目。');self.filebox.hide();self.cmdbox.hide();self.range.hide();self.send.setEnabled(False);return
        role=json.loads(self.g['rights']).get(end)
        self.file.addItems([x['path'] for x in files if 'edit' not in k or x['editable']])
        self.command.addItems(list(json.loads(self.g['commands'])))
        if oldfile and self.file.findText(oldfile)>=0:self.file.setCurrentText(oldfile)
        if oldcmd and self.command.findText(oldcmd)>=0:self.command.setCurrentText(oldcmd)
        import relocate
        if relocate.missing(self.db,proj):
            moved=not Path(self.g['root']).is_dir()
            self.locate.setText('  定位项目' if moved else '  定位文件')
            self.locate.setAccessibleName(self.locate.text().strip())
            self.scope.setText('原项目目录已找不到。点「定位项目」核对新位置，保留记录和权限。' if moved else '项目文件位置已变化。点「定位文件」确认新路径，保留改动和测试命令。')
            self.locate.show();self.send.setEnabled(False);self.confirmation.hide();return
        self.compareBtn.show();self.describe_command()
        ok=role in dict(read=['read','edit','run','full'],edit=['edit','full'],run=['run','full'],edit_run=['full'])[k]
        if not ok or (run and not self.command.count()) or (file and not self.file.count()):
            reason='缺少此操作的权限' if not ok else '没有可选的已批准命令' if run and not self.command.count() else '没有可修改的文件' if 'edit' in k else '没有可读取的文件'
            self.scope.setText(ACTOR[end]+' '+reason+'。请更换执行端，或点「管理权限」。')
            self.filebox.setVisible(file and ok and self.file.count()>0);self.range.setVisible(not self.filebox.isHidden())
            self.cmdbox.hide();self.confirmation.hide();self.send.setEnabled(False);return
        self.scope.setText({'read':'仅读取所选片段，不修改文件。','edit':'只修改工作副本，原文件保持不变。写回前需另行通过已批准的检查。','run':'在断网容器中运行已批准的命令，不调用模型。结果中会显示退出码。','edit_run':'先修改副本，再运行检查。通过后保留改动，写回原项目还需你确认。'}[k])
        self.message('仅运行本机已批准的命令。' if k=='run' else '自动执行，所选片段将发给接收端模型。')
    def submit(self):
        if not self.send.isEnabled():return
        k=self.types[self.kind.currentText()];proj=self.project.currentText();end=m.ENDS[self.to.currentIndex()]
        goal=self.goal.toPlainText().strip();criteria=self.criteria.text().strip()
        job={}
        if k!='text':
            import relocate
            if relocate.missing(self.db,proj):self.update_fields();return
            current,_=grantinfo(self.db,proj)
            ops.check(active(current,self.owner.api('project_get',project=proj)['root']),'当前授权已失效，请重新申请。')
            ops.check(current.get('gid')==self.g['gid'] and current.get('seq')==self.g['seq'],'副本版本改变，请重新选择。')
            job['job']=k
            if k!='run':job.update(file=self.file.currentText(),start=self.line.value(),lines=self.lines.value())
            if k in ('edit_run','run'):job['command']=self.command.currentText()
        if k=='run':
            goal='运行已批准的命令 '+job['command'];criteria='报告退出码、耗时和命令输出。'
        if not goal:self.goal.setFocus()
        ops.check(goal,'请填写任务要求。')
        ops.check(len(goal)<=2400,'任务要求不能超过 2400 个字符。')
        ops.check(len(criteria)<=1200,'验收标准不能超过 1200 个字符。')
        title=self.subject.text().strip() or (goal.splitlines()[0][:40] if k=='text' else self.kind.currentText()+' · '+(job.get('file') or job['command']))[:135]
        args=dict(project=proj,rev=self.projects[proj]['rev'],to=end,title=title,goal=goal,criteria=criteria or '返回具体结果、核验依据和未验证项。',request_id=self.uid,mode='auto' if k!='text' or self.auto.isChecked() else 'manual',**job)
        target=self.target.currentData()
        if target:
            args.update(goal_id=target['gid'],goal_revision=target['rev'],criteria=self.conditions.toPlainText().strip())
            ops.check(args['criteria'] and all(x.strip() in target['criteria'].splitlines() for x in args['criteria'].splitlines() if x.strip()),'请保留本单承担的目标条件原文')
        elif k=='text' and self.receipt.isChecked():args['policy']='receipt'
        key=self.identifier.text().strip()
        if key.upper().startswith('HC-'):
            from continuity import private_status
            status=private_status(self.db,'HC-'+key[3:])
            self.message(('个人队列已有此任务，状态为 '+status if status else '请到个人队列核对编号')+'。未新建共享任务。')
            return
        if key:args['work_key']=key
        extra=self.extra.toPlainText().strip()
        if extra and k!='run':
            ops.check(len(extra)<=18000,'补充材料不能超过 18000 个字符。')
            args['materials']=extra
        if k in ('edit_run','run'):
            cmd=shlex.join(json.loads(current['commands'])[job['command']])
            action='运行检查' if k=='run' else '修改并检查'
            info=f"{ACTOR[end]}  ·  {proj}  ·  副本 v{current['seq']}\n"
            if k=='edit_run':
                info+=f"{job['file']}  ·  第 {job['start']} 行起，最多 {job['lines']} 行\n将向 {ACTOR[end]} 模型发送所选片段，可能消耗额度。\n"
            info+='\npython '+cmd+'\n'+('允许按需启动 Docker。' if json.loads(current['options']).get('start_docker') else '请先启动 Docker。')
            info+=('通过后只更新副本。' if k=='edit_run' else '此次检查不调用模型。')
            if not ask(self,action,info,'确认派发'):return
        if k=='text' and args['mode']=='auto':
            project=self.owner.api('project_get',project=proj)
            details='\n\n'.join(x for x in [title,goal,args['criteria'],(target or {}).get('rules',''),project['brief'],project['refs'],extra] if x)
            if self.service:
                details='本机 API · '+self.service['model']+' · '+self.service['url']+' · '+(self.service['account'] or '无凭据')+'\n\n'+details
            if not ask(self,'将交给 '+ACTOR[end]+' 自动处理',details,'确认派发'):return
        if not args.get('work_key'):
            matches=self.owner.api('task_list',project=proj,view='active',search=title[:140],limit=3)['tasks']
            if matches:
                label='\n'.join(x['id']+' · '+x['title'] for x in matches)
                if not ask(self,'发现相似工作',label+'\n仍要独立新建吗？','独立新建'):return
        def sent(result):
            ident=result['task']['id']
            self.send.setEnabled(False);self.accept()
            self.owner.reset(ident);self.owner.notice(('已找到原任务' if result.get('reused') else '已派给 '+ACTOR[end])+'  ·  '+ident)
        if args['mode']=='auto' and k!='run':
            from move_ui import Job
            db=self.db
            def complete():
                if sip.isdeleted(self):return
                check=self.pending;self.pending=None
                self.setEnabled(True)
                if check.failure:self.message(check.failure,True)
                else:sent(check.result)
            self.message('正在检查接收端和可用额度…' if end!='codex' else '正在检查本机 Codex CLI…')
            self.setEnabled(False)
            self.pending=Job(lambda:m.call('user','task_create',args,db),complete)
        else:sent(self.owner.api('task_create',**args))

def standalone(mode,key='',extra=''):
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling);QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app=QApplication(['任务中心']);setup(app)
    if mode=='--device':win=Device()
    elif mode=='--permissions':win=Permit(key=key)
    else:
        from view import Board
        parent=Board(m.DB,key if key.startswith('T-') else None)
        if mode=='--new':
            parent.proj=key if key in parent.projects else ''
            parent.owner=extra if extra in m.ENDS else ''
            win=Dispatch(parent)
        elif mode in ('--transfer','--cancel') and parent.cur and parent.cur['task']['id']==key:
            parent.transfer(mode=='--cancel');win=parent.findChild(Form)
        else:return
    win.finished.connect(app.quit);win.show()
    app.exec_()
