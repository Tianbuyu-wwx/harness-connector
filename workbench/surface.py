# SPDX-License-Identifier: MIT
"""Local user preferences, one active window, compact in-worker Windows status."""
from pathlib import Path
import os,sys,re,json,time,threading,queue,subprocess as sp
BASE=Path(__file__).resolve().parents[1]/'desktop'
TITLE='三端工作台'
ENDS={'codex':'Codex','hermes':'Hermes','dsh':'DSH'}
DEFAULT={'compact':True,'popup':False}
def brand_path(key):
    if key not in ENDS:raise ValueError('Unknown app')
    return (BASE/'ui4' if (BASE/'ui4').is_dir() else BASE)/(key+'.png')

RESULT_LABELS={'rows':'记录数','wanted':'预期','saved':'已保存','missing':'缺失','unchanged':'内容一致','passed':'通过','failed':'失败','total':'合计','count':'数量'}
def parse_rows(lines):
    rows=[];ids=[]
    for i,line in enumerate(lines):
        if not line.strip().startswith('{') or len(line)>512:continue
        try:j=json.loads(line)
        except (ValueError,RecursionError):continue
        if not isinstance(j,dict) or not 2<=len(j)<=5 or any(k not in RESULT_LABELS or type(v) not in (int,float,bool) or len(str(v))>10 for k,v in j.items()):continue
        if rows and (list(j)!=list(rows[0]) or ids[-1]+1!=i):return None
        rows.append(j);ids.append(i)
    if len(rows)<2:return None
    return rows,ids

def settings(db):
    try:
        obj=json.loads((db.parent/'display.json').read_text('utf8'))
        return {k:obj.get(k,DEFAULT[k]) is not False for k in DEFAULT}
    except (OSError,ValueError,AttributeError):
        return DEFAULT.copy()

def configure(db,**kw):
    opts=settings(db)
    opts.update(kw)
    dest=db.parent/'display.json'
    if dest.resolve()!=dest:raise ValueError('显示选项路径不正确')
    tmp=dest.with_name('view-'+str(os.getpid())+'-'+str(time.time_ns())+'.tmp')
    with tmp.open('x',encoding='utf8') as f:json.dump(opts,f)
    os.replace(tmp,dest)

def task_request(db,ident=''):
    return db.parent/'show-task.txt'

def focus(db,ident=None):
    import win32gui as g,win32con as w
    hwnd=g.FindWindow('TkTopLevel',TITLE)
    if not hwnd:
        import win32process
        windows=[]
        def match(win,_):
            if g.GetWindowText(win)==TITLE and g.GetClassName(win).startswith('Qt') and g.GetClassName(win).endswith('QWindowIcon'):
                try:
                    pid=win32process.GetWindowThreadProcessId(win)[1]
                    import psutil
                    if str(BASE/'workbench.py') in psutil.Process(pid).cmdline():windows.append(win)
                except Exception:pass
            return True
        g.EnumWindows(match,None)
        if not windows:return False
        hwnd=windows[0]
    if ident and re.fullmatch('T-[0-9A-F]{10}',ident):
        file=task_request(db)
        if file.resolve()==file:file.write_text(ident,encoding='ascii')
    g.ShowWindow(hwnd,w.SW_RESTORE if g.IsIconic(hwnd) else w.SW_SHOW)
    try:g.SetForegroundWindow(hwnd)
    except Exception:g.FlashWindow(hwnd,True)
    return True

def open_board(db,ident):
    if not focus(db,ident):
        sp.Popen([str(Path(sys.executable).with_name('pythonw.exe')),'-I','-B','-X','utf8',str(BASE/'workbench.py'),ident],
                 cwd=BASE,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL,creationflags=sp.CREATE_NO_WINDOW)

class Notice:
    """All HWNDs and GDI handles live on this one short-lived thread."""
    def __init__(self,db):
        self.db=db
        self.thread=None
        self.ids=[]
        self.events=queue.SimpleQueue()
        self.failed=False
        self.hwnd=None
        self.closed=False
        self.display=None
    def add(self,i):
        self.ids=(self.ids+[i])[-5:]
    def update(self,c,enabled):
        if not self.ids or self.failed:return
        if not enabled:
            if self.thread and self.display is not None:self.events.put(False)
            self.display=None
            return
        rows=c.execute("""SELECT t.id,t.owner,t.state,t.pct,d.status,d.started,d.ended FROM tasks t JOIN deliveries d USING(id)
                         WHERE t.id IN ("""+','.join('?' for _ in self.ids)+""") AND d.n=(SELECT MAX(n) FROM deliveries WHERE id=t.id)
                         ORDER BY CASE WHEN d.status='running' THEN 0 ELSE 1 END,d.n DESC""",self.ids).fetchall()
        if not rows:return
        active=[r for r in rows if r[4]=='running']
        remaining=c.execute("SELECT count(*) FROM deliveries WHERE status='waiting'").fetchone()[0]
        row=active[0] if active else rows[0]
        from datetime import datetime
        elapsed=0
        if row[5]:
            delta=(datetime.fromisoformat(row[6]) if row[6] else datetime.now().astimezone())-datetime.fromisoformat(row[5])
            elapsed=max(0,int(delta.total_seconds()))
        key=tuple(row[:5])+(elapsed,)
        view=(key,len(active),remaining)
        if self.display==view:return
        self.display=view
        if not self.thread:
            self.thread=threading.Thread(target=self._loop,name='LocalProgress',daemon=True)
            self.thread.start()
        self.events.put(view)
    def stop(self):
        if self.thread:
            self.events.put(None)
            self.thread.join(1)
    def _loop(self):
        try:self._win()
        except Exception:self.failed=True
    def _win(self):
        import win32gui as gui,win32api as api,win32con as co,ctypes
        from ctypes import wintypes
        inst=api.GetModuleHandle(None)
        klass='HarnessCenterProgress'+str(os.getpid())+str(time.monotonic_ns())
        active=None
        until=0
        windows=[]
        def rgb(x):return api.RGB(*bytes.fromhex(x))
        scale=max(1,ctypes.windll.user32.GetDpiForSystem()/96)
        def s(i):return round(i*scale)
        width,height=s(360),s(117)
        fonts=[]
        for px,bold in [(16,650),(13,400),(14,600)]:
            f=gui.LOGFONT()
            f.lfHeight=-s(px)
            f.lfWeight=bold
            f.lfFaceName='Microsoft YaHei UI'
            f.lfQuality=5
            fonts.append(gui.CreateFontIndirect(f))
        # Decode the three local PNG icon resources once with Windows. No Qt dependency.
        user=ctypes.WinDLL('user32',use_last_error=True)
        create=user.CreateIconFromResourceEx
        create.argtypes=[ctypes.c_char_p,wintypes.DWORD,wintypes.BOOL,wintypes.DWORD,ctypes.c_int,ctypes.c_int,wintypes.UINT]
        create.restype=wintypes.HICON
        user.DestroyIcon.argtypes=[wintypes.HICON]
        user.DrawIconEx.argtypes=[wintypes.HDC,ctypes.c_int,ctypes.c_int,wintypes.HICON,ctypes.c_int,ctypes.c_int,wintypes.UINT,wintypes.HBRUSH,wintypes.UINT]
        marks={}
        for name in ENDS:
            try:
                data=brand_path(name).read_bytes()
                ico=create(data,len(data),True,0x30000,s(23),s(23),0)
                if ico:marks[name]=ico
            except OSError:continue
        def draw(h):
            hdc,ps=gui.BeginPaint(h)
            def fill(l,t,r,b,color):
                brush=gui.CreateSolidBrush(rgb(color))
                try:gui.FillRect(hdc,(s(l),s(t),s(r),s(b)),brush)
                finally:gui.DeleteObject(brush)
            def text(x,y,maxX,message,col,font):
                old=gui.SelectObject(hdc,fonts[font])
                gui.SetTextColor(hdc,rgb(col))
                gui.DrawText(hdc,message,-1,(s(x),s(y),s(maxX),s(y+24)),co.DT_SINGLELINE|co.DT_VCENTER|co.DT_END_ELLIPSIS|co.DT_NOPREFIX)
                gui.SelectObject(hdc,old)
            try:
                gui.SetBkMode(hdc,co.TRANSPARENT)
                fill(0,0,360,117,'1C2038')
                if active:
                    (ident,end,state,pct,phase,elapsed),count,waiting=active
                    label={'running':'正在执行','blocked':'需要处理','cancelled':'已取消','done':'已完成','queued':'待接单','handoff':'待接手'}.get(state,'更新')
                    accent='FFBA7A' if state=='blocked' else '65E3B0' if state=='done' else 'B6AFFF'
                    fill(0,0,4,117,accent)
                    if end in marks:user.DrawIconEx(hdc,s(17),s(10),marks[end],s(23),s(23),0,None,3)
                    text(48 if end in marks else 18,10,266,ENDS.get(end,end)+'   '+label,'FFFFFF',0)
                    text(275,10,322,str(pct)+'%',accent,2)
                    text(333,9,358,'×','CADDDF',0)
                    suffix=('  ·  等待 '+str(waiting)) if waiting else ('  ·  执行中 '+str(count)) if count>1 else ''
                    stage={5:'正在接单',25:'正在处理',45:'核对返回内容',50:'检查 Docker 环境',53:'正在启动 Docker',60:'运行隔离检查',85:'核对执行结果'}.get(pct,'处理中') if state=='running' else ('查看任务结果' if state=='done' else '请打开详情查看原因' if state=='blocked' else label)
                    text(18,36,338,stage+'   ·   '+('已用 ' if state=='running' else '用时 ')+str(elapsed)+' 秒'+suffix,'D2D6EE',1)
                    fill(18,69,342,73,'414761')
                    fill(18,69,18+max(2,round(3.24*pct)),73,accent)
                    text(18,81,247,ident,'ACB6D4',1)
                    text(271,81,351,'查看详情  ›',accent,1)
            finally:gui.EndPaint(h,ps)
        def proc(h,msg,wp,lp):
            if msg==co.WM_PAINT:draw(h);return 0
            if msg==co.WM_MOUSEACTIVATE:return co.MA_NOACTIVATE
            if msg in [co.WM_LBUTTONUP,co.WM_CLOSE]:
                gui.ShowWindow(h,co.SW_HIDE)
                if msg==co.WM_LBUTTONUP and not ((lp&0xffff)>=s(320) and (lp>>16&0xffff)<s(38)) and active:
                    try:open_board(self.db,active[0][0])
                    except OSError:pass
                return 0
            return gui.DefWindowProc(h,msg,wp,lp)
        wc=gui.WNDCLASS()
        wc.hInstance=inst
        wc.lpszClassName=klass
        wc.lpfnWndProc=proc
        wc.hCursor=gui.LoadCursor(0,co.IDC_HAND)
        gui.RegisterClass(wc)
        try:
            rect=wintypes.RECT()
            ctypes.windll.user32.SystemParametersInfoW(48,0,ctypes.byref(rect),0)
            h=gui.CreateWindowEx(co.WS_EX_TOOLWINDOW|co.WS_EX_NOACTIVATE|co.WS_EX_TOPMOST,klass,'任务中心进度',co.WS_POPUP,rect.right-width-s(16),rect.bottom-height-s(16),width,height,0,0,inst,None)
            self.hwnd=h
            while True:
                gui.PumpWaitingMessages()
                try:v=self.events.get(timeout=.09)
                except queue.Empty:
                    if until and time.monotonic()>=until:
                        gui.ShowWindow(h,co.SW_HIDE)
                        until=0
                    continue
                if v is None:break
                if v is False:
                    gui.ShowWindow(h,co.SW_HIDE)
                    active=None
                    continue
                previous=active
                active=v
                last=not previous or active[0][0]!=previous[0][0] or active[0][2]!=previous[0][2]
                until=0 if v[1] else time.monotonic()+6
                gui.InvalidateRect(h,None,False)
                if last:gui.ShowWindow(h,co.SW_SHOWNOACTIVATE)
                gui.UpdateWindow(h)
        finally:
            if self.hwnd:gui.DestroyWindow(self.hwnd)
            for ico in marks.values():user.DestroyIcon(ico)
            for f in fonts:gui.DeleteObject(f)
            gui.UnregisterClass(klass,inst)
            self.closed=True
