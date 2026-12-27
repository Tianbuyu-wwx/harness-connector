# SPDX-License-Identifier: GPL-3.0-only
"""On-demand local diagnostics. No network, user identifiers, auth values or file listings."""
import os,sys,json,time,platform,winreg,shutil,subprocess as sp,re,locale,ctypes
from pathlib import Path
from datetime import datetime
HERE=Path(__file__).resolve().parent
H=Path.home(); ROOT=HERE.parents[1]/'workbench'
sys.path[:0]=[str(ROOT),str(ROOT.parent)]
import psutil
def reg(key,name,root=winreg.HKEY_LOCAL_MACHINE):
    try:
        with winreg.OpenKey(root,key) as k:return winreg.QueryValueEx(k,name)[0]
    except OSError:return None
def software():
    apps=set()
    for base in [winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER]:
        for bits in [winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY]:
            try:
                with winreg.OpenKey(base,r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',0,winreg.KEY_READ|bits) as r:
                    for i in range(winreg.QueryInfoKey(r)[0]):
                        try:
                            with winreg.OpenKey(r,winreg.EnumKey(r,i)) as item:
                                def value(k):
                                    try:return winreg.QueryValueEx(item,k)[0]
                                    except OSError:return ''
                                n=value('DisplayName');v=value('DisplayVersion')
                                if n and not value('SystemComponent'):apps.add((str(n)[:125],str(v)[:45]))
                        except OSError:pass
            except OSError:pass
    return sorted(apps,key=lambda x:x[0].casefold())
def gib(x):return f'{int(x or 0)/2**30:.1f} GiB'
def run(cmd,timeout=3):
    try:
        opt=dict(creationflags=sp.CREATE_NO_WINDOW,timeout=timeout,stdin=sp.DEVNULL,capture_output=True)
        out=sp.run([str(i) for i in cmd],**opt)
        return out.stdout.decode('utf8','replace').strip() if out.returncode==0 else ''
    except (OSError,sp.TimeoutExpired):return ''
def docker():
    import box,project_ops
    result={'available':box.DOCKER.is_file(),'engine':'','images':{},'default':project_ops.DEFAULT_IMAGE}
    if not result['available']:return result
    # Explicit local named pipe. Never use a configured network Docker context.
    result['engine']=run(box.LOCAL+['version','--format','{{.Server.Version}}'])
    if result['engine']:
        for row in run(box.LOCAL+['image','ls','--no-trunc','--format','{{.ID}} {{.Repository}}:{{.Tag}}']).splitlines():
            k,_,v=row.partition(' ')
            if re.fullmatch('sha256:[0-9a-f]{64}',k):result['images'][k]=v
    return result
def filever(path):
    import win32api
    try:
        data=win32api.GetFileVersionInfo(str(path),'\\')
        a,b=data['FileVersionMS'],data['FileVersionLS']
        return f'{a>>16}.{a&65535}.{b>>16}.{b&65535}' if a or b else ''
    except Exception:return ''
def clean(s):
    return str(s).replace(str(H),'%USERPROFILE%').replace('\r',' ').replace('\n',' ').strip()
def inv():
    import win32com.client
    try:svc=win32com.client.GetObject(r'winmgmts:root\cimv2')
    except Exception:svc=None
    issues=[];groups={}
    def q(table,cols):
        records=[]
        try:
            for x in svc.ExecQuery('SELECT '+cols+' FROM '+table, 'WQL',48):
                records.append([x.Properties_(k).Value for k in cols.split(',')])
        except Exception:issues.append(table)
        return records
    def add(group,k,*vals):
        display='  ·  '.join(clean(x) for x in vals if x is not None and clean(x))
        groups.setdefault(group,[]).append([k,display or '系统未提供'])
    vm=psutil.virtual_memory()
    meters=[['内存使用率',str(vm.percent)+' %',vm.percent],['独立显存','未读取',0],['分区占用','未读取',0]]
    oskey=r'SOFTWARE\Microsoft\Windows NT\CurrentVersion'
    osdesc=q('Win32_OperatingSystem','Caption,OSArchitecture')
    add('概览','操作系统',*(osdesc[0] if osdesc else [platform.system()]),reg(oskey,'DisplayVersion'),str(reg(oskey,'CurrentBuild'))+'.'+str(reg(oskey,'UBR')))
    for m,model,ram in q('Win32_ComputerSystem','Manufacturer,Model,TotalPhysicalMemory'):
        add('概览','整机',m,model)
    for n,cores,threads,mhz in q('Win32_Processor','Name,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed'):
        add('概览','处理器',n,f'{cores} 核 / {threads} 线程',str(mhz)+' MHz' if mhz else '')
    add('概览','内存',f'可用 {gib(vm.available)} / {gib(vm.total)}','使用率 '+str(vm.percent)+'%')
    add('概览','系统运行',f'{(time.time()-psutil.boot_time())/3600:.1f} 小时',str(len(psutil.pids()))+' 个进程',time.tzname[0])
    try:
        battery=psutil.sensors_battery()
        if battery:add('概览','电池',str(round(battery.percent))+'%','已接电源' if battery.power_plugged else '电池供电')
    except Exception:pass
    for m,prod,rev in q('Win32_BaseBoard','Manufacturer,Product,Version'):add('硬件','主板',m,prod,rev)
    for m,ver,day in q('Win32_BIOS','Manufacturer,SMBIOSBIOSVersion,ReleaseDate'):add('硬件','BIOS',m,ver,str(day or '')[:8])
    for i,(m,cap,speed,part) in enumerate(q('Win32_PhysicalMemory','Manufacturer,Capacity,ConfiguredClockSpeed,PartNumber'),1):
        add('硬件',f'内存条 {i}',m,gib(cap),str(speed)+' MT/s' if speed else '',part)
    for name,driver,width,height,hz in q('Win32_VideoController','Name,DriverVersion,CurrentHorizontalResolution,CurrentVerticalResolution,CurrentRefreshRate'):
        add('硬件','显示适配器',name,'驱动 '+str(driver or '未知'),f'{width} × {height}' if width and height else '',f'{hz} Hz' if hz and hz>1 else '')
    smi=Path(os.environ.get('SystemRoot','Windows'))/'System32/nvidia-smi.exe'
    if smi.is_file():
        data=run([smi,'--query-gpu=name,memory.total,memory.free,driver_version','--format=csv,noheader,nounits'])
        for row in data.splitlines():
            parts=row.split(', ')
            if len(parts)==4 and all(x.isdigit() for x in parts[1:3]) and int(parts[1]):
                ratio=round(100-100*int(parts[2])/int(parts[1]),1)
                meters[1]=['显存使用率',str(ratio)+' %',ratio]
            if len(parts)==4:add('概览','独立显卡',parts[0],f'空闲显存 {parts[2]} / {parts[1]} MiB','驱动 '+parts[3])
    for n,s in q('Win32_SoundDevice','Name,Status'):add('硬件','音频设备',n,s)
    try:
        import win32api
        for i,(h,flags,bounds) in enumerate(win32api.EnumDisplayMonitors(),1):
            v=win32api.GetMonitorInfo(h);b=v['Monitor']
            add('硬件',f'显示器 {i}',f'{b[2]-b[0]} × {b[3]-b[1]}','主显示器' if v['Flags']&1 else '扩展显示器')
    except Exception:issues.append('显示器分辨率')
    for n,size,kind,status in q('Win32_DiskDrive','Model,Size,InterfaceType,Status'):
        add('存储','物理磁盘',n,gib(size),kind,'系统状态 '+str(status))
    for part in psutil.disk_partitions(all=True):
        if not re.fullmatch(r'[A-Za-z]:\\',part.device) or ctypes.windll.kernel32.GetDriveTypeW(part.device)!=3:continue
        try:
            u=psutil.disk_usage(part.mountpoint)
            if u.percent>meters[2][2]:meters[2]=[part.device[:1]+' 盘使用率最高',str(u.percent)+' %',u.percent]
            add('存储',part.device,part.fstype,f'可用 {gib(u.free)} / {gib(u.total)}',f'已用 {u.percent}%')
        except OSError:pass
    swap=psutil.swap_memory();add('存储','分页空间',gib(swap.used)+' / '+gib(swap.total))
    for n,enabled,speed in q('Win32_NetworkAdapter','Name,NetEnabled,Speed'):
        if enabled is None:continue
        add('网络','已连接' if enabled else '未连接',n,(str(round(int(speed)/1000000))+' Mbps') if enabled and speed and int(speed)<10**13 else '')
    add('网络','检测范围','仅本机网卡和链路速率，未联机测速')
    dev=[('Python',Path(sys.executable)),('Git','git.exe'),('Node.js','node.exe'),('npm','npm.cmd'),('Java','java.exe'),('.NET','dotnet.exe'),('CUDA 编译器','nvcc.exe'),('CMake','cmake.exe'),('C++','g++.exe'),('R','Rscript.exe'),('TeX','pdflatex.exe'),('ffmpeg','ffmpeg.exe'),('Blender','blender.exe'),('WSL','wsl.exe'),('Conda','conda.exe'),('uv','uv.exe'),('VS Code','code.cmd')]
    for name,exe in dev:
        x=exe if isinstance(exe,Path) else shutil.which(exe)
        if x and Path(x).is_file():add('开发环境',name,filever(x),x)
        else:add('开发环境',name,'当前环境未定位')
    import importlib.metadata
    for k in ('PyQt5','torch','numpy','opencv-python','Pillow','transformers','pandas'):
        try:add('开发环境',k,importlib.metadata.version(k))
        except importlib.metadata.PackageNotFoundError:pass
    d=docker()
    add('三端与运行','Docker Desktop',('引擎 '+d['engine']) if d['engine'] else '已安装，引擎未响应或未启动' if d['available'] else '未定位')
    add('三端与运行','本地镜像',str(len(d['images']))+' 个，按项目选择' if d['engine'] else '引擎未运行，未核实')
    import center,adapter,app_icons
    flags={'Hermes 网关':False,'Hermes 桌面端':False,'DSH 桌面端':False,'任务执行器':False,'Codex 桌面端':False}
    for proc in psutil.process_iter(['name']):
        try:
            name=(proc.info['name'] or '').lower()
            if name=='hermes.exe':flags['Hermes 桌面端']=True
            if name=='codex.exe' and 'windowsapps' in proc.exe().lower():flags['Codex 桌面端']=True
            if name in ('python.exe','pythonw.exe','deepseek harness.exe'):
                args=' '.join(proc.cmdline()).lower()
                if 'hermes_cli' in args and 'gateway' in args:flags['Hermes 网关']=True
                if str(ROOT/'worker.py').lower() in args:flags['任务执行器']=True
                if name=='deepseek harness.exe' and '\\openmotion\\' not in args and '--profile acp' not in args:flags['DSH 桌面端']=True
        except (psutil.Error,OSError):pass
    for name,ok in flags.items():add('三端与运行',name,'运行中' if ok else '未检测到进程')
    for name,exe in [('Codex',adapter.CODEX),('Hermes',adapter.HR/'venv/Scripts/python.exe'),('DSH',adapter.DSH/'DeepSeek Harness.exe')]:
        add('三端与运行',name+' 执行入口', '已找到' if exe.is_file() else '未找到',filever(exe))
    for key,label in [('codex','Codex'),('hermes','Hermes'),('dsh','DSH')]:
        desktop=app_icons.desktop_exe(key)
        with app_icons.native_icon(key) as mark:
            add('三端与运行',label+' 应用图标','已读取' if mark else '无法读取，使用通用图标' if desktop else '未找到桌面应用，使用通用图标')
    with center.connect() as c:
        active=c.execute('SELECT count(*) FROM projects WHERE archived=0').fetchone()[0]
        rights=c.execute('SELECT count(*) FROM grants3 g JOIN projects p USING(project) WHERE p.archived=0 AND g.invalid=0 AND g.until_ts>? AND g.root=p.root',(time.time(),)).fetchone()[0]
        queued=c.execute("SELECT count(*) FROM deliveries WHERE status IN ('waiting','running')").fetchone()[0]
        add('三端与运行','项目权限',f'{active} 个项目，{rights} 个有效授权',f'{queued} 单处理中或等待中')
    add('概览','已登记桌面软件',str(len(software()))+' 项','名称和版本可在软件页检索')
    return {'meters':meters,'at':datetime.now().strftime('%Y-%m-%d %H:%M:%S'),'groups':groups,'issues':issues}
if __name__=='__main__':
    ans=software() if '--apps' in sys.argv else docker() if '--docker' in sys.argv else inv()
    print(json.dumps(ans,ensure_ascii=True))
