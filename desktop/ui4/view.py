# SPDX-License-Identifier: GPL-3.0-only
"""On-demand desktop queue for HarnessCenter. No server or remote UI."""
from pathlib import Path
import sys,os,sqlite3,re,time,subprocess,uuid,html
from datetime import datetime
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from PyQt5.QtCore import (Qt,QSize,QPoint,QRect,QRectF,QTimer,QEvent,QUrl,QSignalBlocker,
                          QAbstractListModel,QModelIndex,QItemSelectionModel)
from PyQt5.QtWidgets import (QWidget,QFrame,QDialog,QMenu,QAction,QListView,QStyledItemDelegate,
    QAbstractItemView,QStyle,QTextBrowser,QMessageBox,QShortcut,QButtonGroup,QHBoxLayout,
    QVBoxLayout,QStackedWidget,QSplitter,QScrollArea)
from PyQt5.QtGui import QPen,QBrush,QKeySequence,QColor,QLinearGradient,QPainterPath,QTextOption
from desk_ui import *
import center,dispatch,surface,peers,outcome_ui
from center import DB,ENDS,OPEN
ROOT=Path(center.__file__).resolve().parent
ACTOR={'user':'我','codex':'Codex','hermes':'Hermes','dsh':'DSH'}
STATES={'queued':'待接单','running':'进行中','handoff':'待接手','blocked':'需处理','done':'已返回','cancelled':'已取消'}
ACTIONS={'adopt':'收下结果','unadopt':'撤销采纳','approve':'已验收','return':'退回补充','correct':'更正审核','retry':'重试','create':'派发','accept':'接单','block':'受阻','cancel':'取消','transfer':'转交','finish':'完成','progress':'进度更新'}
ACTOR.update({k:k for k in ENDS if k not in ACTOR})
ACTOR.update({k:v['label'] for k,v in peers.CLIENTS.items()})
AGENTS={**{n:(n,'#48536b',PAPER) for n in ENDS},'user':('send',ACCENT,TINT)}
STATUS={'running':('activity','#3465cc','#eaf2ff'),'done':('circle-check',GREEN,'#e4f7ee'),'blocked':('circle-alert','#c14e2e','#ffede8'),
        'handoff':('arrow-right','#996018','#fff3de'),'cancelled':('circle-x',MUTED,'#f2f3f6'),'queued':('clock-3',ACCENT,TINT)}
RAIL='#f6f7fb'
MENU='QMenu{background:white;border:1px solid #dbdfea;padding:5px;color:#272e43}QMenu::item{padding:8px 25px 8px 15px;border-radius:5px}QMenu::item:selected{background:#eeecff;color:#5246c6}QMenu::separator{height:1px;background:#e7e8ef;margin:5px}'
def title(t):
    return t['title']
def dt(tm):return datetime.fromisoformat(tm).astimezone()
def clock(tm):return dt(tm).strftime('%H:%M:%S') if tm else '等待中'
def compact(tm):
    d=dt(tm);return d.strftime('%H:%M' if d.date()==datetime.now().date() else '%m/%d')
def elapsed(start,end=None):
    if not start:return '尚未接单'
    n=max(0,int(((dt(end) if end else datetime.now().astimezone())-dt(start)).total_seconds()))
    if n<1:return '不足 1 秒'
    if n<60:return f'{n} 秒'
    if n<3600:return f'{n//60} 分 {n%60} 秒'
    return f'{n//3600} 小时 {n%3600//60} 分'
def clip(w):
    w.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);w.setMinimumWidth(0)
    return w
def badge(symbol,fg,bg,name):
    t=add(box('h',(9,4,10,4),5,bg,12),glyph(symbol,fg,14),txt(name,12,600,fg))
    t.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Fixed)
    return t
def mono(val):return txt(val,13,400,MUTED,False,True)
def safe(text):return html.escape(str(text),quote=True)
def readable(raw):
    def marks(t):
        return re.sub(r'\*\*(.+?)\*\*',r'<b>\1</b>',re.sub(r'\x60([^\x60\n]+)\x60',r'<span style="color:#4c42b2;background:#f1f0ff;font-family:Consolas">\1</span>',safe(t)))
    blocks=[];code=[];fenced=False
    def flush():
        if code:
            text='<br>'.join(safe(x).replace(' ','&nbsp;') for x in code)
            blocks.append('<table width="100%" cellspacing="0" cellpadding="12" bgcolor="#f4f5f9"><tr><td><span style="font-family:Consolas;font-size:13px;color:#363b61">'+text+'</span></td></tr></table>')
            code.clear()
    for row in raw.splitlines():
        if row.lstrip().startswith(chr(96)*3):
            if fenced:flush()
            fenced=not fenced;continue
        if fenced:code.append(row);continue
        for s in re.split(r'(?<=。)(?=[^\s”」）])|(?<=[：；])(?=\s*assert )',row) if len(row)>75 else [row]:
            s=s.strip()
            if not s:continue
            if s.startswith('assert '):code.append(s.rstrip('；。'));continue
            flush()
            if s.startswith('#'):s='**'+s.lstrip('# ')+'**'
            z=marks(s)
            if '：' in s and 1<len(s.split('：')[0])<=8 and '<' not in z.split('：')[0]:
                a,b=z.split('：',1);z='<b>'+a+'</b>　'+b
            blocks.append('<p style="margin:0 0 10px 0;line-height:135%">'+z+'</p>')
    flush()
    return ''.join(blocks)
def block(name,body):
    return '<p style="color:#5850c6;font-size:13px;margin:12px 0 8px"><b>'+safe(name)+'</b></p>'+readable(body)
def version_text(rc):
    a,b=rc.get('seq'),rc.get('verified_seq')
    if a is None:return ''
    if b==a:return f'已验证 v{a}'
    if b is not None:return f'输入 v{a}　→　通过检查 v{b}'
    return f'输入 v{a}'
def run_summary(x):
    if not x:return ''
    rt=x.get('docker') or {}
    how={'cold':'按需启动','reused':'复用','existing':'已运行','shared':'共享'}.get(rt.get('startup'),'')
    code=x['exit']
    state='检查通过' if code==0 else '检查失败'
    stamp='<span style="color:'+ (GREEN if code==0 else '#af3a26')+'"><b>'+state+'</b></span>'
    info=safe(x['command'])+f'　·　退出码 {code}　·　{x["seconds"]} 秒'
    env='Docker '+how+(' '+str(rt['wait_s'])+' 秒' if how=='按需启动' and 'wait_s' in rt else '')
    return '<p style="margin:2px 0 14px;font-size:13px">'+stamp+'&nbsp;&nbsp;'+info+('　·　'+safe(env) if how else '')+'</p>'
def result_html(text):
    # Format consecutive JSON object lines only when the complete schema fits.
    names=surface.RESULT_LABELS
    # Only fold unittest's progress dots when the complete successful footer and count match.
    end=re.search(r'(?m)^-{10,}\r?\nRan (\d+) tests? in ([0-9.]+)s\s+OK\s*\Z',text)
    if end:
        before=text[:end.start()]
        dots=re.findall(r'(?m)^\.+(?=\{|[\w-]+=|\r?$)',before)
        if sum(map(len,dots))==int(end[1]):
            before=re.sub(r'(?m)^\.+(?=\{|[\w-]+=|\r?$)','',before).rstrip()
            text=before+'\n'+end[1]+' 项测试通过   ·   测试耗时 '+end[2]+' 秒'
    lines=text.splitlines()
    data=surface.parse_rows(lines)
    if not data:return readable(text)
    rows,ids=data
    keys=list(rows[0])
    table='<table width="100%" cellpadding="7" cellspacing="0"><tr bgcolor="#f0f2f8">'+''.join('<td align="center"><span style="font-size:13px;color:#526079"><b>'+names[k]+'</b></span></td>' for k in keys)+'</tr>'
    for i,row in enumerate(rows):
        table+='<tr bgcolor="'+('#f8f9fc' if i%2 else '#ffffff')+'">'
        for k in keys:
            v=row[k];color=(GREEN if v else '#b04429') if k=='unchanged' else '#303950'
            val=('是' if v else '否') if type(v)==bool else str(v)
            table+='<td align="center"><span style="font-size:14px;color:'+color+'">'+safe(val)+'</span></td>'
        table+='</tr>'
    return readable('\n'.join(lines[:ids[0]]))+table+'</table><br>'+readable('\n'.join(lines[ids[-1]+1:]))

class Tasks(QAbstractListModel):
    def __init__(self,parent):super().__init__(parent);self.items=[]
    def rowCount(self,parent=QModelIndex()):return 0 if parent.isValid() else len(self.items)
    def data(self,x,role):
        if not x.isValid() or x.row()>=len(self.items):return
        t=self.items[x.row()]
        if role==Qt.UserRole:return t
        if role in (Qt.DisplayRole,Qt.ToolTipRole,Qt.AccessibleTextRole):return title(t)+' · '+ACTOR[t['owner']]+' · '+('已修复' if t.get('resolved') else t.get('label',STATES[t['state']]))
    def replace(self,rows):
        self.beginResetModel();self.items=rows;self.endResetModel()

class Item(QStyledItemDelegate):
    def sizeHint(self,opt,i):return QSize(220,84)
    def paint(self,p,o,idx):
        t=idx.data(Qt.UserRole)
        if not t:return
        p.save();p.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing|QPainter.SmoothPixmapTransform)
        p.translate(o.rect.topLeft());w=o.rect.width()
        on=o.state&QStyle.State_Selected
        hover=o.state&QStyle.State_MouseOver
        p.setBrush(QColor('#efeeff' if on else '#f6f7fb' if hover else PAPER))
        p.setPen(QPen(QColor('#c8c5fb'),1) if on else Qt.NoPen)
        p.drawRoundedRect(QRectF(9.5,2.5,w-19,78),10,10)
        def text(x,y,lim,word,sz=13,weight=400,fg=MUTED,align=Qt.AlignLeft):
            p.setFont(font(sz,weight));p.setPen(QColor(fg))
            p.drawText(QRect(x,y,lim,24),int(Qt.AlignVCenter|align),p.fontMetrics().elidedText(word,Qt.ElideRight,lim))
        # The visual order also follows the accessible row name.
        sym,color,bg=STATUS['done' if t.get('resolved') else t['state']]
        if t.get('review_state')=='pending':sym,color='file-check-2',ACCENT
        icon(sym,color,17).paint(p,QRect(23,17,17,17))
        text(49,13,w-123,title(t).replace('\n',' '),14,650,INK)
        text(w-75,14,50,compact(t['updated']),12,400,MUTED,Qt.AlignRight)
        sym,co,bg=AGENTS[t['owner']]
        icon(sym,co,19).paint(p,QRect(48,45,19,19))
        p.setFont(font(13,600))
        label=ACTOR[t['owner']]
        split=74+max(64,min(103,p.fontMetrics().horizontalAdvance(label)+10))
        text(74,43,split-80,label,13,600,co)
        if t['state']=='running':
            text(split,43,w-split-29,'正在执行   '+str(t['pct'])+'%',12,600,ACCENT)
            p.setPen(Qt.NoPen);p.setBrush(QColor('#dedcf6'));p.drawRoundedRect(QRectF(50,70,w-78,3),1.5,1.5)
            p.setBrush(QColor(ACCENT));p.drawRoundedRect(QRectF(50,70,(w-78)*t['pct']/100,3),1.5,1.5)
        elif t.get('resolved'):
            text(split,43,w-split-27,'已修复  ·  '+t['project'],12,600,GREEN)
        elif t['state'] in ('queued','handoff','blocked'):
            text(split,43,w-split-27,t.get('label',STATES[t['state']])+'  ·  '+t['project'],12,600,color)
        else:
            text(split+13,43,w-split-36,t.get('label','已返回')+'  ·  '+t['project'],12,600,ACCENT if t.get('priority',6)<6 else MUTED)
            p.setBrush(QColor('#b1b7c5'));p.setPen(Qt.NoPen);p.drawEllipse(QRect(split-1,54,3,3))
        if not on:
            p.setPen(QColor('#f0f1f6'));p.drawLine(25,83,w-22,83)
        p.restore()

class Journey(QWidget):
    def __init__(self):
        super().__init__();self.setFixedHeight(94);self.seq=[]
    def assign(self,t,d,events):
        st=t['state'];end=d.get('ended') or (t['updated'] if st in ('done','cancelled','blocked') else None)
        started=d.get('started')
        latest=next((ev for ev in events if ev['action'] in ('retry','transfer','create')),None)
        self.retry=bool(latest and latest['action']=='retry')
        if not started and d.get('mode')=='manual':
            started=next((ev['stamp'] for ev in events if ev['action']=='accept' and ev['owner']==t['owner'] and (not latest or ev['version']>=latest['version'])),None)
        first=latest.get('actor',t['sender']) if latest else t['sender']
        verb={'transfer':' 转交','retry':' 重试'}.get(latest['action'] if latest else '', ' 派发')
        self.seq=[(*AGENTS.get(first,('bot',MUTED,PAPER)),ACTOR.get(first,first)+verb,latest['stamp'] if latest else t.get('created')),
                  (*AGENTS[t['owner']],ACTOR[t['owner']]+(' 接单' if started else ' 待接' if not end else ' 未接单'),started),
                  (*STATUS[st],{'done':'结果已返回','cancelled':'已取消','blocked':'需要处理','running':'执行中'}.get(st,'等待结果'),end)]
        self.setAccessibleName('，'.join(label+' '+(clock(tm) if tm else '—') for _,_,_,label,tm in self.seq));self.update()
    def paintEvent(self,e):
        if not self.seq:return
        p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing|QPainter.SmoothPixmapTransform)
        w=self.width();xs=[max(54,w//7),w//2,w-max(54,w//7)]
        for i,(symbol,col,bg,name,tm) in enumerate(self.seq):
            x=xs[i]
            if i:
                c=QColor('#bbb9e7' if tm else '#ced1dc')
                p.setPen(QPen(c,1.45,Qt.DashLine,Qt.RoundCap))
                p.drawLine(xs[i-1]+28,22,x-29,22)
                p.setPen(QPen(c,1.5,Qt.SolidLine,Qt.RoundCap))
                p.drawLine(x-34,18,x-29,22);p.drawLine(x-34,26,x-29,22)
            p.setPen(Qt.NoPen)
            if symbol in ENDS:
                icon(symbol,col,34).paint(p,QRect(x-17,5,34,34))
            else:
                p.setBrush(QColor(bg));p.drawEllipse(QRectF(x-17,5,34,34))
                icon(symbol,col,22).paint(p,QRect(x-11,11,22,22))
            p.setFont(font(13,600));p.setPen(QColor('#383f56'))
            p.drawText(QRect(x-60,46,120,21),Qt.AlignCenter,name)
            p.setFont(font(12,400,True));p.setPen(QColor(MUTED))
            p.drawText(QRect(x-59,67,118,20),Qt.AlignCenter,clock(tm) if tm else '—')
        p.end()

class Nav(QPushButton):
    def __init__(self,name,sym,fn,color=None):
        super().__init__();self.setCursor(Qt.PointingHandCursor);self.setFixedHeight(39)
        self.name=name;self.sym=sym;self.color=color
        self.setAccessibleName(name);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.row=QHBoxLayout(self);self.row.setContentsMargins(12,0,12,0);self.row.setSpacing(11)
        self.mark=glyph(sym,color or MUTED,23 if sym in ENDS else 18)
        self.nameLabel=txt(name,14);self.total=txt('',12,400,MUTED)
        self.row.addWidget(self.mark);self.row.addWidget(self.nameLabel);self.row.addStretch();self.row.addWidget(self.total)
        self.clicked.connect(lambda checked=False:fn());self.update_state(False)
    def update_state(self,on,count=''):
        self.total.setText(str(count));color=ACCENT if on else '#444d63'
        self.setToolTip(self.name+'  '+str(count))
        self.nameLabel.setFont(font(14,600 if on else 400));self.nameLabel.setStyleSheet('color:'+color+';background:transparent;border:0;')
        self.total.setStyleSheet('color:'+(ACCENT if on else MUTED)+';background:transparent;border:0;')
        size=23 if self.sym in ENDS else 18
        self.mark.setPixmap(icon(self.sym,self.color or color,size).pixmap(size*2,size*2))
        self.setStyleSheet('QPushButton{background:'+(TINT if on else 'transparent')+';border-radius:8px;border:1px solid transparent} QPushButton:hover{background:#e9e9f6} QPushButton:focus{border-color:#aaa4ee}')

class Board(QWidget):
    def __init__(self,path=DB,pick=None):
        super().__init__()
        self.path=path;self.live=path==DB;self.setWindowTitle(surface.TITLE)
        self.setObjectName('Board');self.setStyleSheet('#Board{background:white}')
        self.setWindowIcon(QIcon(str(HERE/'mark.svg')))
        self.watch=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.35,isolation_level=None)
        self.dv=-1;self.pickfile=surface.task_request(path);self.lastpick=self.stamp()
        self.prefs=surface.settings(path)
        self.offset=0;self.request=0;self.seq=-1;self.state='all';self.owner='';self.proj='';self.cur=None;self.tasks=[];self.projects={}
        self.small=False;self.deep=False;self.ctl={};self.checked=None;self.frozen=False
        rect=QApplication.primaryScreen().availableGeometry()
        self.setMinimumSize(min(550,rect.width()-30),min(545,rect.height()-60))
        self.resize(min(1280,rect.width()-44),min(868,rect.height()-66))
        self.move(rect.center()-self.rect().center())
        from PyQt5.QtWidgets import QStackedLayout
        self.pages=QStackedLayout(self)
        self.workspace=QWidget()
        self.pages.addWidget(self.workspace)
        self.quick=None
        root=QVBoxLayout(self.workspace);root.setSpacing(0);root.setContentsMargins(0,0,0,0)
        logo=QLabel();logo.setPixmap(QIcon(str(HERE/'mark.svg')).pixmap(68,68));logo.setScaledContents(True);logo.setFixedSize(34,34)
        self.brand=add(box('h',0,11),logo,txt('协作工作台',19,700))
        self.navbutton=button('','panel-left',self.menu_nav,'ghost','选择视图或执行端')
        self.navbutton.hide()
        self.power=txt('',13,400,MUTED)
        self.pulse=glyph('activity',GREEN,16)
        self.autobar=add(box('h',0,7),self.pulse,self.power)
        self.pausebtn=button('暂停接单','circle-pause',self.pause,'ghost')
        self.configbtn=button('设置','settings-2',self.settings,'ghost','运行设置')
        self.devicebtn=button('连接管理','cpu',self.connections,'ghost','客户端、配置与连接检测')
        self.createbtn=button('新建任务','plus',self.create,'primary',h=38)
        self.versionsBtn=button('首页','layers-3',self.home,'ghost','开始与接续工作',34)
        self.header=add(box('h',(21,0,23,0),12),self.navbutton,self.brand,8,self.autobar,None,self.versionsBtn,self.pausebtn,self.devicebtn,self.configbtn,2,self.createbtn)
        self.header.setFixedHeight(68);root.addWidget(self.header);root.addWidget(line())
        if sys.argv[1:]==['--setup']:
            import json
            try:
                status=json.loads((center.HOME/'registration/status.json').read_text('utf8'))
            except (OSError,ValueError):
                status={}
            names={'codex':'Codex','hermes':'Hermes','desktop':'DSH','acp':'DSH ACP'}
            labels={'absent':'未检测到','ready':'已配置','conflict':'同名配置已保留',
                    'invalid':'格式异常，已跳过','locked':'无法写入'}
            items='    ·    '.join(n+'  '+labels.get(status.get(k),'待检查') for k,n in names.items())
            note='重新打开已配置的客户端即可加载。以后安装新客户端，可从开始菜单运行「重新连接」。'
            if any(status.get(k) not in ('ready','absent') for k in names):
                note='已保留冲突或无法读取的配置。检查文件后，从开始菜单运行「重新连接」。'
            elif not any(status.get(k)=='ready' for k in names):
                note='可以先试用工作台。安装客户端后，从开始菜单运行「重新连接」。'
            banner=box('h',(22,11,20,11),12,'#f4f3ff')
            detail=add(box('v',0,5),txt(items,13,600,INK,True),txt(note,12,400,MUTED,True))
            add(banner,glyph('route',ACCENT,18),(detail,1),button('知道了',None,banner.hide,'tint',h=32))
            root.addWidget(banner)
        self.suggestedFolder=None;self.moveKey='';self.lastProbe=-99;self.probeId=None;self.probeJob=None
        # A watcher on a child directory can prevent Windows renaming its parent.
        # Reuse the list timer. No directory handles remain open between ticks.
        self.knownFolders={};self.probeInterval=1
        self.moveLabel=clip(txt('',13,600,ACCENT))
        self.moveBtn=button('核对新路径','arrow-right',self.open_move,'tint',h=32)
        self.moveBar=add(box('h',(21,6,22,6),10,'#f4f3ff'),glyph('route',ACCENT,18),(self.moveLabel,1),self.moveBtn)
        self.moveBar.hide();root.addWidget(self.moveBar)
        self.copyData=None;self.copyJob=None;self.needsSearch=True
        self.lastCopy=self.lastSearch=self.lastLight=-999
        self.copyLabel=clip(txt('',13,600,ACCENT))
        self.copyBtn=button('对比并选择','arrow-right',self.show_versions,'tint',h=32)
        self.copyBar=add(box('h',(21,6,22,6),10,'#f4f3ff'),glyph('layers-3',ACCENT,18),(self.copyLabel,1),self.copyBtn)
        self.copyBar.hide();root.addWidget(self.copyBar)
        QTimer.singleShot(260,self.probe_files)
        frame=box();root.addWidget(frame,1)
        self.side=box('v',(13,17,13,16),4,RAIL);self.side.setFixedWidth(200)
        self.views={};self.agents={}
        def section(name):return add(box('h',(12,3,0,7)),txt(name,12,600,MUTED))
        add(self.side,section('任务视图'))
        for k,n,sy in [('mine','待我处理','circle-alert'),('review','待验收','file-check-2'),('active','未完成','clock-3'),('all','全部任务','inbox'),('done','历史记录','circle-check')]:
            self.views[k]=Nav(n,sy,lambda k=k:self.change('state',k))
            add(self.side,self.views[k])
        add(self.side,12,line(),12,section('执行端'))
        visible=[k for k in ENDS if peers.available(k,peers.CLIENTS)]
        if len(visible)>4:
            add(self.side,button('全部执行端…','panel-left',self.menu_nav,'ghost'))
        for k in visible[:3 if len(visible)>4 else 4]:
            sy,col,_=AGENTS[k]
            self.agents[k]=Nav(ACTOR[k],sy,lambda k=k:self.change('owner',k),col)
            add(self.side,self.agents[k])
        self.quota=txt('',12,600,'#414a66')
        self.marks=QFrame();self.marks.setFixedHeight(5)
        self.mode=txt('',12,400,MUTED);self.quota.setToolTip('今天发起的模型任务数，含重试。实际扣费以服务商为准。')
        self.limit=add(box('v',12,11,PAPER,10,LINE),add(box(),txt('今日模型任务',12,400,MUTED),None,self.quota),self.marks,
                       add(box('h',0,6),glyph('cpu',MUTED,14),self.mode))
        self.studioBtn=Nav('项目概览','layers-3',self.overview)
        self.auth=Nav('项目权限','shield-check',self.permissions)
        add(self.side,None,self.limit,6,self.studioBtn,self.auth)
        self.sideLine=line(True)
        self.middle=box('v');self.middle.setMinimumWidth(292)
        self.listtitle=txt('全部任务',17,700)
        self.count=txt('',13,600,MUTED)
        self.filterbtn=button('','sliders-horizontal',self.filters,'ghost','筛选项目和状态',32)
        self.refreshbtn=button('','refresh-cw',self.reload,'ghost','刷新 · F5',32)
        self.search=field('搜索任务、项目、执行端或编号')
        self.search.setToolTip('Ctrl + K')
        self.queryTimer=QTimer(self);self.queryTimer.setSingleShot(True);self.queryTimer.timeout.connect(lambda:self.populate(background=True))
        self.search.textChanged.connect(lambda *_:self.queryTimer.start(95))
        self.search.returnPressed.connect(self.enter_result)
        self.resetbtn=button('清除筛选','x',self.reset,'tint',h=28);self.resetbtn.hide()
        self.topList=add(box('v',(18,18,18,9),12),add(box('h',0,6),self.listtitle,self.count,None,self.refreshbtn,self.filterbtn),self.search,self.resetbtn)
        self.list=QListView();self.model=Tasks(self.list);self.list.setModel(self.model)
        self.list.setItemDelegate(Item(self.list));self.list.setFrameShape(QFrame.NoFrame)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setUniformItemSizes(True);self.list.setMouseTracking(True);self.list.setCursor(Qt.PointingHandCursor)
        self.list.setAccessibleName('任务列表')
        self.list.setStyleSheet('QListView{background:white;border:1px solid transparent;outline:none;}QListView:focus{border-color:#c4bff6;}')
        self.list.selectionModel().currentChanged.connect(self.selected)
        self.list.clicked.connect(self.selected)
        self.list.activated.connect(self.selected)
        self.emptyList=txt('',14,600,MUTED)
        self.allbtn=button('查看全部任务','list-filter',self.reset)
        self.blank=add(box('v',20,12),None,add(box(),None,glyph('inbox','#a6abc5',32),None),add(box(),None,self.emptyList,None),self.allbtn,None)
        self.prevbtn=button('上一页',None,lambda:self.turn(-50),'ghost')
        self.nextbtn=button('下一页',None,lambda:self.turn(50),'ghost')
        self.pagetxt=txt('',12,400,MUTED)
        self.pager=add(box('h',6,3),self.prevbtn,None,self.pagetxt,None,self.nextbtn)
        add(self.middle,self.topList,(self.list,1),(self.blank,1),self.pager)
        self.main=box('v');self.main.setMinimumWidth(360)
        self.sep=line(True)
        add(frame,self.side,self.sideLine,self.middle,self.sep,(self.main,1))
        self.back=button('','arrow-left',self.go_back,'ghost','返回任务列表',30)
        self.meta=clip(txt('',13,400,MUTED))
        self.idbtn=button('','copy',lambda:self.copy(True),'ghost','复制任务编号',30);self.idbtn.setFixedWidth(160)
        self.idbtn.setFont(font(13,400,True));self.idbtn.setLayoutDirection(Qt.RightToLeft)
        self.headline=clip(txt('',21,700));self.headline.setMaximumHeight(65)
        self.route=Journey()
        self.stateLabel=txt('',12,600,GREEN)
        self.duration=txt('',13,400,MUTED)
        self.file=clip(txt('',13,400,MUTED,False,True))
        self.stateLabel.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        self.duration.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Fixed)
        self.bar=add(box('h',0,8),self.stateLabel,4,glyph('clock-3',MUTED,15),self.duration,7,glyph('file-code-2',MUTED,15),(self.file,1))
        self.smallLogo=glyph('send',MUTED,19);self.smallActor=txt('',13,600,INK);self.smallActor.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Preferred)
        self.compactActor=add(box('h',0,6),self.smallLogo,self.smallActor,7);self.compactActor.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Preferred)
        self.subhead=add(box('h',0,6),self.back,self.compactActor,glyph('folder',MUTED,15),self.meta,self.idbtn)
        self.routebox=add(box('v',(8,6,8,6),0,'#f8f9fd',12,'#eaeaf4'),self.route)
        self.tab=tabs(['执行结果','进度记录','任务与项目','核验依据']);self.tab.currentChanged.connect(self.render)
        self.plain=button('原文','file-text',self.toggle_raw,'ghost','查看未经排版的原始结果',30)
        self.plain.setCheckable(True)
        self.tabline=add(box('h',0,2),(self.tab,1),self.plain)
        self.detailhead=add(box('v',(28,17,28,0),0),self.subhead,9,self.headline,12,self.bar,16,self.routebox,9,self.tabline)
        self.viewer=QTextBrowser();self.viewer.setFrameShape(QFrame.NoFrame);self.viewer.setOpenLinks(False);self.viewer.setOpenExternalLinks(False)
        self.viewer.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.viewer.setFont(font(15));self.viewer.setStyleSheet('QTextBrowser{background:white;color:#30374a;border:0;selection-background-color:#d8d6fc;selection-color:#24213b;}')
        self.viewer.document().setDocumentMargin(0)
        self.viewer.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.body=add(box('v',(28,17,14,8)),self.viewer)
        self.saveinfo=clip(txt('',12,400,MUTED))
        self.diagnosis=None
        self.primary=button('复制结果','copy',self.primary_action,'primary')
        self.openbtn=button('打开回执','file-text',self.open_file,'soft','打开本机保存的文本回执')
        self.reviewbtn=button('审核改动','file-check-2',self.review,'tint','查看当前项目工作副本与原文件的差异')
        self.routebtn=button('转交','arrow-right',self.relay)
        self.hostbtn=button('打开接收端',None,self.open_host,'soft','复制接手指令。没有桌面入口时只复制。')
        self.hostbtn.hide()
        self.stopbtn=button('取消任务',None,lambda:self.transfer(True),'alert')
        self.revisebtn=button('让它补充',None,lambda:outcome_ui.request(self),'tint')
        self.inspectbtn=button('逐项核对',None,self.inspect_result,'ghost')
        self.buttons=add(box('h',(20,14,20,15),6),(self.saveinfo,1),self.stopbtn,self.routebtn,self.hostbtn,self.reviewbtn,self.openbtn,self.inspectbtn,self.revisebtn,self.primary)
        self.cards=add(box('v'),self.detailhead,line(),(self.body,1),line(),self.buttons)
        self.emptyTitle=txt('选一条任务查看详情',17,600,INK,True)
        self.summary=txt('',14,400,MUTED,True)
        self.emptyTitle.setAlignment(Qt.AlignCenter)
        self.summary.setAlignment(Qt.AlignCenter);self.summary.setMaximumHeight(220)
        self.example=button('试一条离线任务','file-check-2',self.try_demo,'soft')
        self.emptyAction=button('新建任务','plus',self.create,'tint')
        self.noitem=add(box('v',36,20),None,add(box(),None,glyph('layers',ACCENT,34),None),self.emptyTitle,self.summary,add(box(),None,self.emptyAction,self.example,None),None)
        add(self.main,(self.cards,1),(self.noitem,1))
        self.hint=txt('',13,600,'#fff');self.hint.setParent(self);self.hint.setStyleSheet('background:#252a40;color:white;border-radius:9px;padding:10px 17px')
        self.hint.hide();self.hidetimer=QTimer(self);self.hidetimer.setSingleShot(True);self.hidetimer.timeout.connect(self.hint.hide)
        for key,fn in [('Ctrl+K',self.focus_search),('Ctrl+F',self.focus_search),('Ctrl+N',self.create),('F5',self.reload),('Escape',self.escape)]:
            QShortcut(QKeySequence(key),self,activated=fn)
        if self.live and not pick:
            try:
                import json
                stored=json.loads((path.parent/'view08.json').read_text('utf8'))
                if stored.get('view') in self.views:self.state=stored['view']
                self.proj=stored.get('project','')
            except (OSError,ValueError,AttributeError):pass
        self.refresh(pick)
        self.timer=QTimer(self);self.timer.timeout.connect(self.poll);self.timer.start(1100);self.setFocusPolicy(Qt.StrongFocus);self.setFocus()
    def notice(self,msg):
        self.hint.setText(msg);self.hint.adjustSize();self.hint.move((self.width()-self.hint.width())//2,self.height()-80)
        self.hint.raise_();self.hint.show();self.hidetimer.start(2100)
    def resizeEvent(self,e):
        w=self.width();h=self.height()
        if not self.moveBar.isHidden():self.show_move(self.moveLabel.toolTip())
        if not self.copyBar.isHidden():self.fit_copy()
        self.versionsBtn.setVisible(w>=710)
        self.hostbtn.setVisible(bool(getattr(self,"can_open_host",False) and w>=1120))
        self.small=w<815
        self.side.setVisible(w>=1070);self.sideLine.setVisible(w>=1070)
        self.layout_title()
        self.side.setFixedWidth(204 if w>=1210 else 180)
        self.navbutton.setVisible(True);self.autobar.setVisible(w>=1000);self.pausebtn.setVisible(w>=945);self.devicebtn.setVisible(w>=840);self.configbtn.setVisible(w>=625)
        self.limit.setVisible(h>=742+max(0,len(ENDS)-3)*44);self.routebox.setVisible(h>=654);self.compactActor.setVisible(h<654)
        self.back.setVisible(self.small);self.saveinfo.setVisible(w>=1180)
        self.middle.setMinimumWidth(280)
        self.middle.setMaximumWidth(16777215 if self.small else min(405,max(307,int((w-(204 if w>=1070 else 0))*.386))))
        if not self.small:self.middle.setMinimumWidth(self.middle.maximumWidth())
        self.adapt()
    def adapt(self):
        self.main.setVisible(not self.small or self.deep)
        self.middle.setVisible(not self.small or not self.deep);self.sep.setVisible(not self.small)
        if self.main.isVisible():QTimer.singleShot(0,self.layout_title)
    def go_back(self):
        self.deep=False;self.adapt();self.list.setFocus()
    def focus_search(self):
        self.task_board()
        self.go_back();self.search.setFocus();self.search.selectAll()
    def enter_result(self):
        self.queryTimer.stop();self.populate()
        if not self.model.items:return
        self.list.setCurrentIndex(self.model.index(0))
        self.deep=True;self.adapt();self.display(self.model.items[0]['id'])
        (self.viewer if self.small else self.list).setFocus()
    def layout_title(self):
        if not self.cur or not self.main.isVisible():return
        from PyQt5.QtGui import QFontMetrics
        w=max(300,self.main.width()-61)
        fm=QFontMetrics(self.headline.font());s=' '.join(title(self.cur['task']).split())
        if fm.horizontalAdvance(s)>w and self.height()>650:
            first=fm.elidedText(s,Qt.ElideRight,w)
            n=max(1,len(first)-1);s=s[:n]+'\n'+fm.elidedText(s[n:],Qt.ElideRight,w-10)
        else:s=fm.elidedText(s,Qt.ElideRight,w)
        self.headline.setText(s)
        self.file.setText(self.file.fontMetrics().elidedText(self.file.toolTip(),Qt.ElideMiddle,max(self.file.width()-3,36)))
        self.meta.setText(self.meta.fontMetrics().elidedText(self.meta.toolTip(),Qt.ElideMiddle,max(self.meta.width()-3,36)))
    def version_key(self):
        key=self.proj or (self.cur or {}).get('task',{}).get('project')
        if not self.watch:return ''
        data=self.watch.execute("""SELECT g.project FROM grants3 g JOIN projects p ON g.project=p.project WHERE
             p.archived=0 AND g.invalid=0 AND g.until_ts>? AND p.root=g.root ORDER BY g.project LIMIT 2""",(time.time(),)).fetchall()
        if key:
            if any(x[0]==key for x in data):return key
            if self.watch.execute("SELECT 1 FROM grants3 WHERE project=? AND NOT invalid AND until_ts>?",(key,time.time())).fetchone():return key
        return data[0][0] if len(data)==1 and not self.proj else ''
    def show_versions(self):
        key=self.version_key()
        if not key:self.permissions();return
        if self.moveKey==key:self.open_move();return
        from versions_ui import launch
        snap=self.copyData if self.copyData and self.copyData['key']==key else None
        launch(self,self.path,key,self.moved,snap)
    def check_versions(self,force=False):
        if self.copyJob or not self.live or not self.watch or self.moveKey or not self.isVisible() or self.isMinimized():return
        if QApplication.activeModalWidget():return
        now=time.monotonic()
        if not force and now-self.lastCopy<3:return
        self.lastCopy=now
        key=self.version_key()
        if not key:self.copyBar.hide();self.copyData=None;return
        prev=self.copyData
        if prev and key!=prev['key']:self.copyData=prev=None;self.copyBar.hide()
        if self.ctl.get('queue'):return
        if prev:
            current=self.watch.execute("SELECT gid,seq FROM grants3 WHERE project=? AND NOT invalid",(key,)).fetchone()
            if not current or tuple(current)!=(prev['gid'],prev['seq']):
                prev=None;self.copyData=None;self.copyBar.hide()
        if not prev and not force and now-self.lastSearch<6:return
        if not force and prev and not self.needsSearch and len(prev['rows'])==1 and now-self.lastLight<9:return
        self.lastLight=now
        full=force or not prev or (self.needsSearch and now-self.lastSearch>=18)
        if full:self.needsSearch=False;self.lastSearch=now
        from move_ui import Job
        import copies
        db=self.path
        def check():
            refresh=full or (prev and now-self.lastSearch>=12 and copies.common_changes(prev)!=prev['hints'])
            if not refresh and not copies.dirty(prev):return None
            return copies.survey(db,key,prior=(prev or {}).get('rows'),discover=refresh,observe=refresh)
        self.copyJob=Job(check,self.copy_done)
    def copy_done(self):
        job=self.copyJob;self.copyJob=None
        if not self.watch or self.moveKey or self.isMinimized():return
        if job.failure:self.copyBar.hide();return
        new=job.result
        if not new or new['key']!=self.version_key():return
        self.copyData=new
        if len(new['rows'])<2 or (new['suggested']==new['root'] and new['rows'][0]['activity']=='上次确认接入的目录'):
            self.copyBar.hide();return
        target=new['suggested']
        count=len(new['rows'])
        detail=f"{new['key']}   ·   发现 {count} 个版本   ·   "
        if sum(1 for r in new['rows'] if r['changed'])+bool(new['pending'])>1:
            detail+='多份代码有改动，可合并后复验'
        elif target:
            detail+=('建议继续使用当前目录' if target==new['root'] else '建议核对 '+target)
        else:detail+='请选择要继续使用的目录'
        self.copyLabel.setToolTip(detail);self.copyBar.show();self.fit_copy()
    def fit_copy(self):
        self.copyLabel.setText(self.copyLabel.fontMetrics().elidedText(self.copyLabel.toolTip(),Qt.ElideMiddle,max(160,self.width()-222)))

    def show_move(self,text):
        self.moveLabel.setToolTip(text)
        self.moveLabel.setText(self.moveLabel.fontMetrics().elidedText(text,Qt.ElideMiddle,max(180,self.width()-205)))
        self.copyBar.hide();self.moveBar.show()
    def probe_files(self):
        if not self.watch or not self.isVisible() or self.isMinimized():return
        self.lastProbe=time.monotonic()
        import relocate
        try:issues=relocate.missing(self.path,parents=self.knownFolders,connection=self.watch)
        except (OSError,sqlite3.Error):
            self.notice('文件状态暂时无法刷新，请稍后按 F5。');return
        self.probeInterval=1 if len(self.knownFolders)<8 else 4
        if not issues:
            self.moveKey='';self.probeId=None;self.moveBar.hide();return
        key=self.proj or (self.cur or {}).get('task',{}).get('project')
        self.moveKey=key=key if key in issues else next(iter(issues))
        mark=(key,tuple(issues[key]))
        if mark==self.probeId or self.probeJob:return
        self.probeId=mark;self.suggestedFolder=None
        projectRoot=self.watch.execute('SELECT root FROM projects WHERE project=?',(key,)).fetchone()
        projectMissing=projectRoot and not Path(projectRoot[0]).is_dir()
        self.moveBtn.setText('  核对项目位置' if projectMissing else '  核对新路径')
        self.moveBtn.setAccessibleName(self.moveBtn.text().strip())
        self.show_move(key+'   ·   正在查找移动后的项目目录…' if projectMissing else f'{key}   ·   {len(issues[key])} 个文件的位置需要核对，正在查找…')
        from move_ui import Job
        db=self.path
        def locate():
            p=relocate.plan(db,key)
            if p['relocated']:
                if p['issue']:return (mark,p['issue'])
                return (mark,'找到项目新位置   ·   '+p['root'],p['root'])
            moves=[(a,b) for a,b in p['moves'].items() if a!=b]
            if p['issue']:return (mark,'请核对文件位置   ·   '+p['issue'])
            if len(moves)==1:return (mark,moves[0][0]+'   →   '+moves[0][1]+'   ·   待确认')
            return (mark,f'已定位 {len(moves)} 个移动的文件   ·   待审改动涉及 {p["pending"]} 个文件')
        self.probeJob=Job(locate,self.probe_done)
    def probe_done(self):
        job=self.probeJob;self.probeJob=None
        if not self.watch or not self.moveKey:return
        if job.failure:self.show_move(self.moveKey+'   ·   '+job.failure)
        elif job.result[0]==self.probeId:
            self.suggestedFolder=job.result[2] if len(job.result)>2 else None
            self.show_move(self.moveKey+'   ·   '+job.result[1])
    def open_move(self):
        if not self.moveKey:return
        from move_ui import open_for
        open_for(self,self.path,self.moveKey,self.moved)
    def moved(self,result):
        self.copyData=None;self.copyBar.hide();self.lastSearch=-999;self.needsSearch=True
        self.suggestedFolder=None;self.probeId=None;self.moveBar.hide()
        if result['task']:
            self.reset(result['task']);self.notice(('已确认版本，正在复验  ·  ' if result.get('copy_mode') else '路径已更新，正在复验  ·  ')+result['task'])
        else:self.refresh();self.notice('已保留任务和工作副本，路径已更新')
        self.probe_files()
    def overview(self):
        from continuity import Projects
        self.overviewDialog=Projects(self)
        self.overviewDialog.open()
    def studio(self,key=None,index=0):
        if not any(k!='inbox' for k in self.projects):
            self.permissions()
            return
        from studio50 import Studio
        key=key or self.proj or (self.cur or {}).get('task',{}).get('project')
        self.studioDialog=Studio(self,key,index)
        self.studioDialog.finished.connect(lambda *_:self.refresh())
        self.studioDialog.open()
    def review(self):
        if not self.cur:return
        from panels import Permit
        t=self.cur['task'];rc=self.cur.get('project_receipt') or {}
        if rc.get('group') or self.watch.execute('SELECT COUNT(*) FROM files3 JOIN grants3 USING(gid) WHERE project=? AND invalid=0 AND original IS NOT current AND (original IS NOT NULL OR length(current)>0)',(t['project'],)).fetchone()[0]>1:
            self.studio(t['project'],1);return
        dlg=Permit(self,self.path,t['project'])
        if not dlg.card or dlg.card['project']!=t['project']:
            dlg.deleteLater();self.notice('项目未登记，请先在项目权限中核对。');return
        key=self.operation[0] or rc.get('file')
        if key in dlg.changed:dlg.choose.setCurrentText(key)
        dlg.tab.setCurrentIndex(3)
        if dlg.next.isEnabled() and dlg.g and dlg.g.get('seq')!=rc.get('verified_seq',(rc.get('seq') or 0)+1):
            if dlg.checked and dlg.checked[3]==rc.get('candidate_sha256'):dlg.message('副本有更新，当前文件与本次任务结果一致。')
            else:dlg.message('此文件已有后续修改。请核对最新副本的完整差异。',True)
        if key not in dlg.changed and dlg.changed:
            dlg.next.setEnabled(False);dlg.choose.setCurrentIndex(-1);dlg.message('本次文件没有待审核改动。请手动选择其他文件。')
        dlg.finished.connect(lambda *_:self.refresh());dlg.open()
    def escape(self):
        if self.small and self.deep:self.go_back()
        elif self.search.text():self.search.clear()
        else:self.list.setFocus()
    def api(self,op,**kw):return center.call('user',op,kw,self.path)
    def stamp(self):return self.pickfile.stat().st_mtime_ns if self.pickfile.exists() else 0
    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type()==QEvent.ActivationChange and hasattr(self,'timer') and self.isActiveWindow() and time.monotonic()-self.lastSearch>=18:self.needsSearch=True
        if event.type()==QEvent.WindowStateChange and hasattr(self,'timer') and not self.isMinimized():
            self.lastProbe=-99;QTimer.singleShot(0,self.poll)
    def poll(self):
        try:
            if not self.watch or not self.timer.isActive():return
            idle=self.isMinimized()
            interval=3500 if idle else 1100
            if self.timer.interval()!=interval:self.timer.setInterval(interval)
            if self.live and self.stamp()!=self.lastpick:
                self.lastpick=self.stamp()
                key=self.pickfile.read_text('ascii').strip()
                if re.fullmatch('T-[A-F0-9]{10}',key):self.reset(key);return
            if self.watch.execute('PRAGMA data_version').fetchone()[0]!=self.dv:
                if self.watch.execute('SELECT coalesce(max(seq),0) FROM feed').fetchone()[0]!=self.seq:
                    self.refresh(background=True)
                else:
                    self.dv=self.watch.execute('PRAGMA data_version').fetchone()[0]
                    self.update_control()
            if not idle and self.cur and self.cur['task']['state']=='running':self.set_time()
            if not idle and time.monotonic()-self.lastProbe>=self.probeInterval:self.probe_files()
            if not idle:self.check_versions()
        except (OSError,ValueError,sqlite3.Error) as e:self.notice('刷新失败  '+str(e)[:60])
    def reload(self):
        self.refresh();self.probeId=None;self.probe_files();self.check_versions(True);self.notice('已刷新')
    def update_control(self):
        ctl=self.api('worker_status')
        self.ctl=ctl
        running=sum(s['count'] for s in ctl['queue'] if s['status']=='running')
        waiting=sum(s['count'] for s in ctl['queue'] if s['status']=='waiting')
        ready=('正在执行'+(f'  ·  排队 {waiting}' if waiting else '') if running else
               ('等待接单' if ctl['online'] else '等待唤醒') if waiting else '正在收尾' if ctl['online'] else '按需唤醒')
        self.pulse.setPixmap(icon('circle-pause' if ctl['paused'] else 'activity','#b9691d' if ctl['paused'] else GREEN,16).pixmap(32,32))
        self.power.setText('已暂停接单' if ctl['paused'] else ready)
        self.pausebtn.setText('  恢复接单' if ctl['paused'] else '  暂停接单')
        self.pausebtn.setAccessibleName(self.pausebtn.text().strip())
        self.pausebtn.setIcon(icon('circle-play' if ctl['paused'] else 'circle-pause',MUTED,17))
        n=ctl['started_today'];limit=ctl['daily_limit']
        self.quota.setText(f'{n} / {limit}')
        x=min(.998,max(.001,n/max(1,limit)))
        self.marks.setStyleSheet('border-radius:2px;background:'+(f'qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #8473ed,stop:{x} #8372ed,stop:{x+.001} #e8e8f1,stop:1 #e8e8f1)' if n else '#e8e8f1'))
        self.mode.setText('省内存 · 每次一单' if self.prefs['compact'] else '并行 · 每端一单')
    def refresh(self,pick=None,background=False):
        if self.watch is None:return
        self.dv=self.watch.execute('PRAGMA data_version').fetchone()[0]
        self.update_control()
        self.projects={x[0]:dict(project=x[0],title=x[1],rev=x[2]) for x in self.watch.execute(
            'SELECT project,title,rev FROM projects WHERE archived=0 ORDER BY project')}
        if self.proj not in self.projects:self.proj=''
        self.populate(pick,True,background)

    def turn(self,delta):
        self.offset=max(0,self.offset+delta)
        self.populate(auto=True,background=True)

    def change(self,prop,val):
        setattr(self,prop,'' if prop in ('owner','proj') and getattr(self,prop)==val else val)
        self.go_back();self.populate(background=True)
    def reset(self,pick=None):
        self.task_board()
        self.search.clear();self.queryTimer.stop();self.proj=self.owner='';self.state='all';self.offset=0
        if not pick:self.go_back()
        self.refresh(pick) if pick else self.populate()
    def populate(self,pick=None,auto=False,background=False):
        if not self.watch:return
        if not auto or pick:self.offset=0
        self.request+=1
        request=self.request
        args=dict(view=self.state if self.state in self.views else 'all',limit=50,offset=self.offset)
        if self.state not in self.views:args['state']=self.state
        if self.owner:args['owner']=self.owner
        if self.proj:args['project']=self.proj
        query=self.search.text().strip()[:160]
        if query:args['search']=query
        path=self.path
        def fetch():
            with center.connect(path) as c:
                return center.inbox.page(center,c,'user',args)
        if background:
            from move_ui import Job
            from PyQt5 import sip
            def received():
                if sip.isdeleted(self) or not self.watch or request!=self.request:return
                if job.failure:self.notice(job.failure);return
                self.fill(job.result,pick,auto)
            job=Job(fetch,received)
        else:self.fill(fetch(),pick,auto)
    def fill(self,page,pick,auto):
        self.seq=page['seq']
        if self.quick and self.quick.isVisible():self.quick.recent()
        self.tasks=rows=page['tasks']
        total=page['total']
        if not rows and self.offset:
            self.offset=0;self.populate(auto=True);return
        if pick and not any(t['id']==pick for t in rows):
            self.search.setText(pick);self.queryTimer.stop();self.populate();return
        self.links={t['id']:t['resolved'] for t in rows if t['resolved']}
        for t in rows:
            for name in (t['owner'],t['sender']):
                ACTOR.setdefault(name,name)
                AGENTS.setdefault(name,('bot',MUTED,PAPER))
        for k,b in self.views.items():b.update_state(self.state==k,page['counts'][k])
        for k,b in self.agents.items():b.update_state(self.owner==k,page['by_owner'].get(k,0))
        self.listtitle.setText('搜索结果' if self.search.text().strip() else self.views[self.state].name if self.state in self.views else STATES[self.state])
        self.count.setText(str(total))
        self.prevbtn.setEnabled(self.offset>0);self.nextbtn.setEnabled(self.offset+len(rows)<total)
        self.pager.setVisible(total>50)
        self.pagetxt.setText(f'{self.offset+1}–{self.offset+len(rows)} / {total}')
        self.resetbtn.setVisible(bool(self.owner or self.proj or self.state!='all'))
        chosen='  ·  '.join(v for v in (ACTOR.get(self.owner),self.proj) if v)
        chosenLabel=self.resetbtn.fontMetrics().elidedText(chosen,Qt.ElideMiddle,max(75,self.middle.width()-170))
        self.resetbtn.setText(('  '+chosenLabel+'  ·  ' if chosen else '  ')+'清除筛选')
        self.resetbtn.setToolTip('清除筛选  '+chosen)
        current=self.cur['task']['id'] if self.cur else ''
        scroll=self.list.verticalScrollBar().value()
        oldkey=self.model.items[self.list.indexAt(QPoint(8,8)).row()]['id'] if self.model.items and self.list.indexAt(QPoint(8,8)).isValid() else None
        prior=[x['id'] for x in self.model.items]
        idx=next((j for j,t in enumerate(rows) if t['id']==(pick or current)),0)
        blockSignals=QSignalBlocker(self.list.selectionModel())
        if self.model.items!=rows:self.model.replace(rows)
        self.list.setVisible(bool(rows));self.blank.setVisible(not rows)
        if rows:
            i=self.model.index(idx);self.list.setCurrentIndex(i)
            if auto and not pick and current==rows[idx]['id'] and oldkey:
                now=[x['id'] for x in rows]
                shift=now.index(oldkey)-prior.index(oldkey) if oldkey in now else 0
                self.list.verticalScrollBar().setValue(scroll+shift*84)
            else:self.list.scrollTo(i)
        del blockSignals
        self.cards.setVisible(bool(rows));self.noitem.setVisible(not rows)
        if not rows:
            card=self.projects.get(self.proj,{})
            self.emptyList.setText('没有匹配的任务' if self.tasks else '暂无任务')
            self.allbtn.setVisible(bool(self.tasks))
            self.emptyTitle.setText(card.get('title') or ('换个条件再试试' if self.tasks else '创建第一条任务'))
            self.summary.setText('可以按任务名称、项目、执行端或任务编号搜索。' if self.tasks else '新建任务后，可以在这里查看进度、结果和检查记录。')
            self.cur=None;self.deep=False;self.adapt();return
        if pick:self.deep=True;self.adapt()
        self.display(rows[idx]['id']);QTimer.singleShot(0,self.layout_title)
    def selected(self,i,*args):
        if not i.isValid():return
        if self.sender() is self.list or self.sender() is None:self.deep=True;self.adapt()
        self.display(i.data(Qt.UserRole)['id'])
    def operation_info(self,obj):
        """Join the task to its own grant, even after another file changes in the project."""
        t=obj['task'];n=(obj.get('delivery') or {}).get('n')
        if not n:return ('','','')
        row=self.watch.execute("""SELECT json_extract(j.spec,'$.file'),json_extract(j.spec,'$.command'),j.gid,
            g.seq,g.invalid,f.original IS NOT f.current,f.current IS h.updated,h.seq
            FROM jobs3 j JOIN grants3 g ON g.gid=j.gid
            LEFT JOIN files3 f ON f.gid=j.gid AND f.path=json_extract(j.spec,'$.file')
            LEFT JOIN history3 h ON h.gid=j.gid AND h.seq=j.seq+1 AND h.task=? AND h.path=f.path
            WHERE j.n=?""",(t['id'],n)).fetchone()
        if not row:return ('','','')
        key,cmd,gid,seq,invalid,changed,same,record=row
        rc=obj.get('project_receipt') or {};digest=rc.get('candidate_sha256')
        label=key or cmd or ''
        if rc.get('group') and self.watch.execute("SELECT 1 FROM sqlite_master WHERE name='releases50'").fetchone():
            grouped=self.watch.execute("SELECT state FROM releases50 WHERE task=? ORDER BY rowid DESC LIMIT 1",(t['id'],)).fetchone()
            if grouped and grouped[0]=='undone':return (label,'','此组已撤回')
            if grouped and grouped[0]=='done' and rc.get('verified_seq')==seq and not invalid:return (label,'published','整组已写回，文件与测试版本一致')
        if not key and cmd and t['state']=='done' and not invalid and rc.get('verified_seq')==seq:
            first=self.watch.execute("SELECT path FROM files3 WHERE gid=? AND original IS NOT current AND (original IS NOT NULL OR length(current)>0) ORDER BY path LIMIT 1",(gid,)).fetchone()
            if first:return (first[0],'pending',f'复验通过  ·  副本 v{seq} 有待审核改动')
            if self.watch.execute("SELECT 1 FROM audit3 WHERE gid=? AND action='publish' AND julianday(stamp)>=julianday(?) - 1.0/86400",(gid,t['updated'])).fetchone():
                return (label,'published','已写回原项目  ·  当前副本没有待审改动')
        if t['state']!='done' or not digest or not key:return (label,'','')
        published=self.watch.execute("SELECT strftime('%Y-%m-%dT%H:%M:%S+00:00',stamp) FROM audit3 WHERE gid=? AND action='publish' AND info=? AND julianday(stamp)>=julianday(?) ORDER BY stamp DESC LIMIT 1",(gid,key+' '+digest,t['updated'])).fetchone()
        if published:return (label,'published','已写回原项目  ·  '+dt(published[0]).strftime('%m/%d %H:%M'))
        if invalid:
            from relocate import successor
            next_gid,dst=successor(self.watch,gid,key)
            if next_gid!=gid:
                f=self.watch.execute("SELECT g.seq,f.original IS NOT f.current FROM grants3 g JOIN files3 f USING(gid) WHERE g.gid=? AND f.path=? AND NOT g.invalid AND g.until_ts>?",(next_gid,dst,time.time())).fetchone()
                if f:return (dst,'later' if f[1] else 'closed',f'路径已更新  ·  副本 v{f[0]}'+(' 有待审改动' if f[1] else ' 已无待审改动'))
            return (label,'inactive','旧授权已失效  ·  这里保留当时的检查结果')
        if changed and same and record is not None:return (label,'pending',f'待审核  ·  当前副本 v{seq}')
        if changed:return (label,'later',f'此文件已有后续改动  ·  当前副本 v{seq}')
        return (label,'closed','当前文件没有待审核改动')
    def display(self,key):
        obj=self.api('task_get',id=key,limit=60)
        operation=self.operation_info(obj)
        failed=obj['task']['state']=='blocked' and ((obj.get('project_receipt') or {}).get('run') or {}).get('exit') not in (None,0)
        fresh=not failed or (self.diagnosis and self.diagnosis.token and self.diagnosis.token[-1]==self.dv)
        if fresh and obj==self.cur and self.operation==operation and self.openbtn.isHidden()==(not self.file_for()):return
        self.operation=operation
        changed=not self.cur or self.cur['task']['id']!=key
        self.cur=obj;t=obj['task'];st=t['state'];d=obj.get('delivery') or {}
        rc=obj.get('project_receipt') or {}
        self.meta.setText(t['project']);self.meta.setToolTip(t['project']);self.idbtn.setText(t['id']+'  ')
        self.headline.setToolTip(title(t));self.headline.setAccessibleName(title(t));self.layout_title()
        self.smallLogo.setPixmap(icon(t['owner'],s=19).pixmap(38,38));self.smallActor.setText(ACTOR[t['owner']])
        self.file.setToolTip(operation[0] or rc.get('file') or ('手动接手' if d.get('mode')=='manual' else '自动接单'))
        self.file.setText(self.file.toolTip());QTimer.singleShot(0,self.layout_title)
        sy,fg,bg=STATUS[st]
        if obj.get('review_state')=='pending':fg,bg=ACCENT,TINT
        self.stateLabel.setText(obj.get('label',STATES[st])+(' '+str(t['pct'])+'%' if st=='running' else ''))
        self.stateLabel.setStyleSheet(f'color:{fg};background:{bg};border-radius:6px;padding:4px 9px;')
        self.route.assign(t,d,obj['events']);self.set_time()
        resolved=st=='blocked' and key in self.links
        if resolved:
            self.stateLabel.setText('已修复');self.stateLabel.setStyleSheet('color:#166448;background:#e5f8ed;border-radius:6px;padding:4px 9px;')
            self.route.seq[-1]=(*STATUS['blocked'],'原测试失败',d.get('ended'));self.route.update()
            self.route.setAccessibleName('原测试失败，后续修复已通过')
        if st in ('done','blocked') and not changed:self.hint.hide()
        live=st in OPEN and not resolved
        self.can_open_host=live and d.get("mode")=="manual" and st in ("queued","handoff")
        self.hostbtn.setVisible(self.can_open_host and self.width()>=1120)
        self.stopbtn.setVisible(live);self.routebtn.setVisible(live or (st=='done' and obj.get('review_state')=='pending' and not obj.get('goal_id') and not obj.get('project_receipt') and not obj.get('obsolete')));self.openbtn.setVisible(bool(self.file_for()))
        self.primary.setText('  '+('重新执行' if d.get('status')=='blocked' else '复制结果' if d.get('result') else '复制接手指令' if d.get('mode')=='manual' and live else '复制编号'))
        self.primary.setIcon(icon('rotate-cw' if d.get('status')=='blocked' else 'copy',PAPER,16))
        if st=='done' and obj.get('review_state') in ('pending','legacy','approved'):
            self.primary.setText('  '+('复核决定' if obj['review_state']=='approved' else '验收结果'))
            self.primary.setIcon(icon('file-check-2',PAPER,16))
        easy=obj.get('can_adopt',False)
        self.revisebtn.setVisible(easy and obj['review_state']=='pending')
        self.inspectbtn.setVisible(easy and obj['review_state']=='pending')
        self.primary.setEnabled(True);self.primary.setToolTip('')
        if easy:
            self.primary.setText('撤销采纳' if obj['review_state']=='adopted' else '收下')
            self.primary.setIcon(icon('rotate-cw' if obj['review_state']=='adopted' else 'check',PAPER,16))
            self.primary.setToolTip('只记录个人选择，未核验事实')
        self.primary.setAccessibleName(self.primary.text().strip())
        self.reviewbtn.setVisible(operation[1] in ('pending','later'))
        self.reviewbtn.setText('  审核整组' if rc.get('group') else '  查看新版差异' if operation[1]=='later' else '  审核改动')
        self.reviewbtn.setAccessibleName(self.reviewbtn.text().strip())
        self.saveinfo.setText('回执已保存' if self.file_for() else '')
        self.saveinfo.setToolTip(self.saveinfo.text())
        self.tab.setTabEnabled(3,True)
        self.tab.setTabText(0,'执行结果' if st=='done' else '当前进展')
        if changed:self.plain.setChecked(False);self.tab.setCurrentIndex(0)
        if failed and not self.diagnosis:
            from diagnosis_ui import Diagnosis
            self.diagnosis=Diagnosis(self)
        if self.diagnosis:self.diagnosis.update()
        self.render()
    def set_time(self):
        d=self.cur.get('delivery') or {};t=self.cur['task']
        self.duration.setText(('已用 ' if t['state']=='running' else '本轮用时 ' if self.route.retry else '用时 ')+elapsed(d['started'],d.get('ended')) if d.get('started') else compact(t['updated']))
    def toggle_raw(self):
        self.reader_key=None
        self.render()
    def render(self,*_):
        if not self.cur:return
        o=self.cur;t=o['task'];tab=self.tab.currentIndex();d=o.get('delivery') or {};p=o['project'];rc=o.get('project_receipt') or {}
        raw=tab==0 and bool(d.get('result')) and self.plain.isChecked()
        self.plain.setVisible(tab==0 and bool(d.get('result')))
        self.plain.setText('  排版' if raw else '  原文')
        self.plain.setToolTip('切换回排版视图' if raw else '查看未经排版的原始结果')
        self.plain.setAccessibleName(self.plain.toolTip())
        if self.diagnosis and self.diagnosis.active and (self.diagnosis.info or {}).get('plan') and not self.diagnosis.running:
            if raw or tab!=0:
                self.primary.setText('  查看修复建议');self.primary.setAccessibleName('查看修复建议')
            else:self.diagnosis.buttons()
        if raw:
            stamp=(t['id'],'raw')
            if stamp!=getattr(self,'reader_key',None) or d['result']!=self.reader_html:
                self.viewer.setPlainText(d['result']);self.reader_key=stamp;self.reader_html=d['result']
            return
        if tab==0:
            content=d.get('result') or t['note'] or t['goal']
            state=self.operation[1]
            if state:content=content.removesuffix('已更新共享工作副本，原工程未改动。').rstrip()
            if state and not content:content=t['goal']
            if t['state'] in ('queued','running') and not d.get('result'):
                stage=('执行中' if d.get('mode')=='manual' else '正在执行' if t['pct']<50 else '准备测试' if t['pct']<60 else '运行检查' if t['pct']<85 else '核对结果') if t['state']=='running' else ('等待手动接手' if d.get('mode')=='manual' else '等待接单')
                value=max(0,min(100,t['pct']))
                bar='<table width="100%" cellspacing="0" cellpadding="0"><tr>'
                if value:bar+=f'<td width="{value}%" bgcolor="#5b51df" style="font-size:4px">&nbsp;</td>'
                if value<100:bar+=f'<td bgcolor="#edecf8" style="font-size:4px">&nbsp;</td>'
                bar+='</tr></table>'
                body='<p style="margin:0 0 8px;font-size:14px;color:#5047cf"><b>'+logo_html(t['owner'])+safe(ACTOR[t['owner']]+'   ·   '+stage)+'</b></p>'+bar+'<br>'+readable(content)
            else:body=(run_summary(rc.get('run'))+result_html(content)) if rc.get('run') else readable(content)
            if t['state']=='done' and 'review_state' in o:
                source={'model':'模型陈述','peer':'执行端报告','local':'本机执行','legacy':'历史记录'}.get(
                    (o.get('rounds') or [{}])[0].get('source'),'执行端报告')
                proof_state={'reported':'尚未独立核验','stale':'依据已变','reviewed':'已人工核对','passed':'测试通过','failed':'测试未通过'}.get(o['verification_state'],'等待核对')
                evidence=t['evidence'] or '本轮没有可用依据'
                changes=outcome_ui.snippet(self.watch,o)
                if changes:body+=block("本轮副本差异预览",changes)
                body+=block(source+'  ·  '+proof_state+'  ·  '+o['label'],evidence)
                if not o.get("can_adopt"):
                    facts=o.get("local_checks",[])
                    details=[name+"　"+(fact or "需人工核对") for name,fact in zip(o["conditions"],facts)]
                    body+=block("核对依据","\n".join(details) or t["criteria"])
                elif o['review_state']=='pending':
                    body+=block("待你决定","收下只记录采纳。要求核验请点逐项核对。")
            proof=rc.get('proof')
            if proof and d.get('status') in ('done','blocked'):
                gate='命令'+('成功' if proof['exit_ok'] else '失败')+'   ·   '+proof['reason']+'   ·   '+('落盘已核对' if state=='published' and rc.get('group') else '待审核写回' if state=='pending' else '未核验最终交付')
                body+=block('本轮检查' if not o.get('obsolete') else '历史检查，依据已变化',gate)
            if state:
                color=GREEN if state=='published' else ACCENT if state=='pending' else MUTED
                body='<p style="margin:0 0 10px;font-size:14px;color:'+color+'"><b>'+safe(self.operation[2])+'</b></p>'+body
            if self.diagnosis and self.diagnosis.active and t['state']=='blocked':
                from diagnosis_ui import details
                body=details(self.diagnosis.info)+body
            if o['context_changed']:
                summary='当前目录  '+o['project']['root'] if o['project'].get('root') else '接手前请核对版本。'
                body=block('项目卡已更新',summary)+body
            if not (self.diagnosis and self.diagnosis.active) and t['next_step'] and t['next_step']!='等待结果与验收依据':body+=block('下一步',t['next_step'])
            if t['state'] in OPEN and t['id'] not in self.links and t['goal']!=content:body+=block('任务目标',t['goal'])
        elif tab==1:
            body=''
            for e in o['events']:
                stamp=dt(e['stamp']).strftime('%m/%d　%H:%M:%S')
                who=e['actor'];phase='接单' if e['action']=='accept' else ACTIONS.get(e['action'],e['action'])
                body+='<p style="margin:8px 0 5px;font-size:13px;color:#56627b">'+logo_html(who)+'<b>'+safe(ACTOR.get(who,who))+'</b>　'+safe(phase)+'　'+str(e['pct'])+'%　　 '+stamp+'</p>'
                body+=readable('结果已返回，详见「执行结果」。' if e['action']=='finish' and d.get('result')==e['note'] else e['note'])
                if e['next_step'] and e['action'] not in ('accept','progress'):body+=readable(e['next_step'])
                if e['evidence'] and e['evidence']!=t['evidence']:body+=readable(e['evidence'])
        elif tab==3:
            body=run_summary(rc.get('run'))+readable(t['evidence'] or '暂无核验依据。')
            if rc.get('seq') is not None:body+=block('工作副本',version_text(rc))
            if self.operation[2]:body+=block('写回状态',self.operation[2])
            for k,name in [('input_sha256','输入文件'),('candidate_sha256','候选文件')]:
                if rc.get(k):body+=block(name+' SHA-256',rc[k])
            if rc.get('run',{}).get('log_sha256'):body+=block('运行日志 SHA-256',rc['run']['log_sha256'])
        else:
            body=block('任务范围',t['title']+'\n'+t['goal'])+block('验收标准',t['criteria'])
            if o.get('goal'):body+=block('长期目标',o['goal']['title']+'\n'+o['goal']['rules'])
            if o.get('materials'):body+=block('派单材料',o['materials'])
            body+=block('项目卡   '+p['title']+'   v'+str(p['rev']),'\n'.join(filter(None,[p['brief'],p['root'],p['wiki'],p['refs']])))
        stamp=(t['id'],tab)
        keep=stamp==getattr(self,'reader_key',None)
        if keep and body==getattr(self,'reader_html',''):return
        self.reader_key=stamp;self.reader_html=body
        old=self.viewer.verticalScrollBar().value() if keep else 0
        self.viewer.setHtml(body);self.viewer.verticalScrollBar().setValue(old)
    def file_for(self):
        if not self.cur:return
        d=self.cur.get('delivery') or {};k=self.cur['task']['id']
        if d.get('written') and re.fullmatch('T-[A-F0-9]{10}',k) and type(d.get('epoch')) is int:
            file=self.path.parent/'results'/(k+'-'+str(d['epoch'])+'.txt')
            if file.resolve()==file and file.is_file():return file
    def open_host(self):
        from relay_ui import open_receiver
        open_receiver(self)
    def relay(self):
        from relay_ui import relay
        if self.cur:relay(self)
    def copy(self,ident=False):
        if not self.cur:return
        d=self.cur.get('delivery') or {};t=self.cur['task']
        word='编号' if ident else '结果' if d.get('result') else '接手指令' if t['state'] in OPEN and d.get('mode')=='manual' else '编号'
        s=d.get('result') if word=='结果' else t['id']
        if word=='接手指令':
            from relay_ui import phrase
            s=phrase(t)
        QApplication.clipboard().setText(s);self.notice('已复制'+word)
    def open_file(self):
        f=self.file_for()
        if f:subprocess.Popen([str(Path(os.environ['SystemRoot'])/'System32/notepad.exe'),str(f)])
        else:self.notice('结果文件已移动')
    def main_menu(self,button,rows):
        pop=QMenu(self);pop.setStyleSheet(MENU)
        for entry in rows:
            if not entry:pop.addSeparator();continue
            name,fn,on=entry
            a=pop.addAction(name);a.setCheckable(on is not None);a.setChecked(bool(on))
            for key in ENDS:
                if ACTOR[key]==name:a.setIcon(icon(key,s=19))
            a.triggered.connect(lambda _,f=fn:f())
        pop.exec_(button.mapToGlobal(QPoint(0,button.height())))
        pop.deleteLater()
    def home(self):
        if self.quick is None:
            from quick_ui import Start
            self.quick=Start(self)
            self.pages.addWidget(self.quick)
        self.pages.setCurrentWidget(self.quick)
        self.quick.activate()

    def task_board(self):
        self.pages.setCurrentWidget(self.workspace)
        self.adapt()

    def guide(self):
        self.task_board()
        from home_ui import Home
        if getattr(self,'welcome',None) and self.welcome.isVisible():
            self.welcome.raise_()
            return
        self.welcome=Home(self)
        self.welcome.show()
    def evidence(self):
        from artifacts_ui import Evidence
        Evidence(self).exec_()
    def recovery(self):
        from recovery_ui import Recovery
        Recovery(self).exec_()
    def workflow(self):
        from flows_ui import Workflow
        Workflow(self).exec_()
    def connections(self):
        from setup_ui import Setup
        Setup(self).exec_()
        if getattr(self,'reload_peers',False) and self.live:
            if self.quick and self.quick.files:
                self.notice('请先处理附件，重新打开工作台后显示新端')
            else:
                self.close()
    def menu_nav(self):
        rows=[(b.name,lambda k=k:self.change('state',k),self.state==k) for k,b in self.views.items()]
        rows+=[None]+[(ACTOR[k],lambda k=k:self.change('owner',k),self.owner==k) for k in ENDS]
        rows+=[None,('首页',self.home,None),('多步工作流',self.workflow,None),('成果与来源',self.evidence,None),('更新与恢复',self.recovery,None),('版本对比',self.show_versions,None),('项目概览',self.overview,None),('项目工作台',self.studio,None),('连接管理',self.connections,None),('我的电脑',self.device,None),('运行设置',self.settings,None),('项目权限',self.permissions,None),('恢复接单' if self.ctl['paused'] else '暂停接单',self.pause,None)]
        self.main_menu(self.navbutton,rows)
    def filters(self):
        from continuity import saved_filters
        rows=[('常用筛选…',lambda:saved_filters(self),None),None,('所有项目',lambda:self.change('proj',''),not self.proj)]
        rows+=[(k,lambda k=k:self.change('proj',k),k==self.proj) for k in self.projects]
        rows+=[None,('全部状态',lambda:self.change('state','all'),self.state=='all')]
        rows+=[(n,lambda k=k:self.change('state',k),self.state==k) for k,n in STATES.items()]
        self.main_menu(self.filterbtn,rows)
    def permissions(self):
        from panels import Permit
        w=Permit(self,self.path,self.proj or (self.cur or {}).get('task',{}).get('project',''))
        w.finished.connect(lambda *_:self.refresh());w.open()
    def device(self):
        from panels import Device
        w=Device(self,self.path);w.open()
    def pause(self):
        with center.connect(self.path,True) as c:c.execute('UPDATE control SET paused=1-paused WHERE single=1')
        if self.live:dispatch.wake(center,self.path)
        self.refresh()
    def inspect_result(self):
        from continuity import inspect_result
        inspect_result(self)
    def primary_action(self):
        if not self.cur:return
        current=self.cur
        if current.get('can_adopt'):
            outcome_ui.adopt(self);return
        if current['task']['state']=='done' and current.get('review_state') in ('pending','legacy','approved'):
            from continuity import inspect_result
            inspect_result(self);return
        if self.diagnosis and self.diagnosis.active and (self.diagnosis.info or {}).get('plan') and (self.tab.currentIndex()!=0 or self.plain.isChecked()):
            self.plain.setChecked(False);self.tab.setCurrentIndex(0);self.render();self.viewer.verticalScrollBar().setValue(0);return
        if self.diagnosis and self.diagnosis.act():return
        if (current.get('delivery') or {}).get('status')!='blocked':self.copy();return
        t=current['task']
        from panels import ask
        if ask(self,'确认重新执行',title(t)+'\n任务 '+t['id']+' 将再次执行，可能再次消耗模型额度。','重新执行'):
            self.api('task_retry',id=t['id'],version=t['version'],rev=current['project']['rev']);self.refresh(t['id'])
    def settings(self):
        fw=fluent()
        win=Form(self,'运行设置',500)
        one=preference('省内存模式',self.prefs['compact']);two=preference('右下角提醒',self.prefs['popup'])
        from panels import card
        win.layout().addWidget(card('cpu','后台按需运行','关闭窗口后继续执行。队列空闲约 8 秒后开始释放后台资源。'))
        def option(name,hint,widget):
            widget.setOnText('开');widget.setOffText('关')
            win.layout().addWidget(add(box('h',(0,4,0,4),15),(add(box('v',0,4),txt(name,14,600),txt(hint,13,400,MUTED,True)),1),widget))
        option('省内存模式','开启后，三端排队执行。关闭后每端可同时执行一单。',one)
        win.layout().addWidget(line())
        option('右下角进度提醒','自动任务仅在完成、待决定或受阻时提醒。',two)
        win.layout().addWidget(txt("今日模型任务启动次数　%s / %s"%(self.ctl['started_today'],self.ctl['daily_limit']),13,400,MUTED))
        def personal():
            subprocess.Popen([str(Path(sys.executable).with_name('pythonw.exe')),'-I','-B','-X','utf8',str(HERE.parent/'board.py')],close_fds=True)
        from continuity import private_status
        pending=private_status(self.path)
        extra='' if pending is None else f' · {pending} 条待验收'
        win.layout().addWidget(button('打开 Codex 个人队列（HC）'+extra,'terminal',personal,'ghost'))
        def save():
            surface.configure(self.path,compact=one.isChecked(),popup=two.isChecked())
            self.prefs=surface.settings(self.path);self.refresh();self.notice('已保存运行设置')
        win.finish('保存设置',save)
    def try_demo(self):
        import tempfile
        folder=HERE.parents[1]/'examples'
        sys.path.insert(0,str(folder))
        try:
            from continuity_demo import demonstrate
            with tempfile.TemporaryDirectory() as tmp:
                db=Path(tmp).resolve()/'demo.sqlite3'
                center.init(db)
                ident,result=demonstrate(center,db)
            QMessageBox.information(self,'离线接力演示','Codex 派发 → DSH 转交 → Hermes 补充 → 发起端验收\n'+result+'\n使用临时演示库，未调用模型。')
        finally:
            sys.path.remove(str(folder))
    def create(self,gid=None):
        from panels import Dispatch
        if not self.projects:self.permissions();return
        w=Dispatch(self,gid);self.dispatchDialog=w;w.open()
    def transfer(self,cancel=False):
        if not self.cur:return
        if not cancel:
            from continuity import handoff
            handoff(self);return
        item=self.cur;t=item['task'];kw=dict(id=t['id'],version=t['version'],rev=item['project']['rev'])
        w=Form(self,'取消任务',470)
        from panels import card
        w.layout().addWidget(card(t['owner'],title(t)[:50],ACTOR[t['owner']]+' 负责   ·   '+t['id']))
        note=w.fw.TextEdit();note.setAcceptRichText(False);note.setFixedHeight(100)
        w.field('取消原因',note)
        w.layout().addWidget(txt('确认后停止当前轮次。独立启动的实验不受影响。',13,400,MUTED,True))
        def save():
            s=note.toPlainText().strip()
            if not s:raise ValueError('请填写说明')
            self.api('task_update',**kw,action='cancel',note=s);self.reset(t['id'])
        w.finish('确认取消',save)
    def closeEvent(self,e):
        if self.quick and not self.quick.persist():
            e.ignore()
            return
        if getattr(self,'welcome',None):self.welcome.close()
        self.timer.stop();self.queryTimer.stop()
        if self.live:
            import json
            try:
                dst=self.path.parent/'view08.json'
                tmp=dst.with_name(uuid.uuid4().hex+'.tmp')
                with tmp.open('x',encoding='utf8') as f:json.dump(dict(view=self.state,project=self.proj),f)
                os.replace(tmp,dst)
            except OSError:pass
        self.knownFolders.clear()
        if self.watch is not None:
            self.watch.close();self.watch=None
        super().closeEvent(e)

class Form(QDialog):
    def __init__(self,parent,title,w):
        super().__init__(parent);self.fw=fluent()
        self.setWindowTitle(title);self.setFixedWidth(min(w,QApplication.primaryScreen().availableGeometry().width()-35))
        self.setStyleSheet('QDialog{background:white;}')
        lay=QVBoxLayout(self);lay.setContentsMargins(24,20,24,21);lay.setSpacing(13)
        lay.addWidget(txt(title,21,700))
        self.setAttribute(Qt.WA_DeleteOnClose)
    def group(self,title,field):
        field.setAccessibleName(title);field.setMinimumWidth(0)
        return add(box('v',0,6),txt(title,13,600,'#4a5168',True),field)
    def field(self,n,f):self.layout().addWidget(self.group(n,f))
    def finish(self,label,fn):
        status=txt('',12,400,'#b74130',True);status.hide();self.layout().addWidget(status)
        submit=self.fw.PrimaryPushButton(label)
        close=self.fw.PushButton('返回');close.clicked.connect(self.reject)
        def execute():
            submit.setEnabled(False)
            try:
                if fn() is False:
                    submit.setEnabled(True);return
            except (OSError,sqlite3.Error,ValueError) as e:
                status.setText(str(e)[:135]);status.show();submit.setEnabled(True);return
            self.accept()
        submit.clicked.connect(execute);submit.setAutoDefault(False);close.setAutoDefault(False)
        self.layout().addWidget(add(box('h',0,10),None,close,submit))
        self.setModal(True)
        limit=QApplication.primaryScreen().availableGeometry().height()-58
        if self.sizeHint().height()>limit:
            host=QWidget();host.setLayout(self.layout())
            scroll=QScrollArea();scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidgetResizable(True);scroll.setWidget(host)
            outer=QVBoxLayout(self);outer.setContentsMargins(0,0,0,0);outer.addWidget(scroll)
            self.setFixedHeight(limit)
        self.show()

def main():
    ident=sys.argv[1] if len(sys.argv)>1 and re.fullmatch('T-[A-F0-9]{10}',sys.argv[1]) else None
    if surface.focus(DB,ident):return
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app=QApplication(['任务中心']);setup(app)
    win=Board(DB,ident)
    def error(cls,e,tb):
        if isinstance(e,(sqlite3.Error,ValueError,OSError)):win.notice(str(e)[:70])
        else:win.notice('界面操作失败，请刷新后再试')
    sys.excepthook=error
    if not ident:win.home()
    win.show()
    if (center.HOME/'update-pending.json').is_file():
        from recovery_ui import Recovery
        check=Recovery(win)
        check.setModal(True)
        check.show()
        QTimer.singleShot(50,check.verify_update)
    elif '--connect' in sys.argv:
        QTimer.singleShot(50,win.connections)
    elif '--setup' in sys.argv:
        def offer():
            from setup_peers import scan
            if any(row["state"] in ('missing','register','conflict','locked') for row in scan(center.HOME).values()):
                win.connections()
        QTimer.singleShot(50,offer)
    app.exec_()
    if getattr(win,'reload_peers',False) and not (win.quick and win.quick.files):
        win.setWindowTitle('')
        subprocess.Popen([sys.executable,'-I','-B','-X','utf8',str(HERE.parent/'workbench.py')])
