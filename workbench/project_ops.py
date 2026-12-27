# SPDX-License-Identifier: MIT
"""Project operations. Administrative grants are local, never MCP tools."""
from pathlib import Path,PurePosixPath
import sys,os,json,hashlib,time,sqlite3,re,secrets,tempfile,difflib,base64
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parent
DEFAULT_IMAGE=''
DDL="""
CREATE TABLE IF NOT EXISTS grants3(
 gid TEXT PRIMARY KEY, project TEXT REFERENCES projects(project), root TEXT NOT NULL,
 rights TEXT NOT NULL, commands TEXT NOT NULL, image TEXT NOT NULL, until_ts INTEGER NOT NULL,
 invalid INTEGER DEFAULT 0, seq INTEGER DEFAULT 1, created TEXT NOT NULL, options TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS active_grant ON grants3(project) WHERE invalid=0;
CREATE TABLE IF NOT EXISTS files3(
 gid TEXT REFERENCES grants3(gid), path TEXT, editable INTEGER NOT NULL, original BLOB, current BLOB NOT NULL,
 PRIMARY KEY(gid,path));
CREATE TABLE IF NOT EXISTS jobs3(
 n INTEGER PRIMARY KEY REFERENCES deliveries(n), gid TEXT REFERENCES grants3(gid), spec TEXT NOT NULL,
 seq INTEGER NOT NULL, receipt TEXT);
CREATE TABLE IF NOT EXISTS history3(
 gid TEXT, seq INTEGER, task TEXT, editor TEXT, path TEXT, previous BLOB, updated BLOB, stamp TEXT, PRIMARY KEY(gid,seq));
CREATE TABLE IF NOT EXISTS audit3(stamp TEXT, gid TEXT, who TEXT, action TEXT, info TEXT);
"""
LIMIT=256*1024
MAX_TOTAL=4*1024*1024
EXT={'.py','.md','.txt','.csv','.tsv','.json','.toml','.yaml','.yml','.js','.ts','.css','.html','.cpp','.c','.h','.rs','.go','.java','.r','.tex','.sql','.ini','.cfg','.xml'}
def sha(b):return hashlib.sha256(b).hexdigest()
def check(ok,msg):
    if not ok:raise ValueError(msg)
def junction(path):
    import stat
    return path.exists() and bool(getattr(path.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
def pathkey(s):
    check(isinstance(s,str) and 0<len(s)<=180 and not re.search(r'[\\:*?"<>|\x00-\x1f]',s),'仅允许授权的项目相对路径')
    parts=s.split('/')
    check(len(parts)<16 and all(p and not p.startswith('.') and p==p.strip() and not p.endswith('.') and not re.fullmatch(r'(?:con|aux|prn|nul|lpt\d|com\d)(?:\..*)?',p,re.I) for p in parts),'无效的路径组件')
    check(PurePosixPath(s).suffix.lower() in EXT,'只接受受支持的文本或源代码')
    check(not re.search(r'(?i)(?:^|/)(?:credentials?|secrets?|auth|token|id_rsa|passwords?|api[_-]?keys?|\.env|service.account)(?:[./_-]|$)',s),'不能授权敏感文件')
    return s
def safe_bytes(b):
    check(len(b)<=LIMIT and b'\x00' not in b,'文件过大或不是 UTF-8 文本')
    try:txt=b.decode('utf8')
    except UnicodeError:raise ValueError('仅支持 UTF-8 文件')
    check(not re.search(r'(?i)[-]{5}BEGIN [\w ]*PRIVATE KEY|\b(?:sk|ghp)[-_][A-Za-z0-9_-]{18,}|(?:api[_-]?key|password|access_token|authorization)\s*[:=]\s*[\x22\x27][^\x22\x27\s]{7,}',txt),'疑似敏感文本，已拒绝')
    return txt
def on_disk(root,key,create=False):
    key=pathkey(key)
    root=Path(root)
    check(root.is_absolute() and str(root.drive).endswith(':') and root!=Path(root.anchor) and root.resolve(strict=True)==root,'必须绑定本机普通项目目录')
    target=root/key
    for p in [target,*target.parents]:
        if p==root:break
        check(not p.is_symlink() and not junction(p),'拒绝链接或目录联接')
    check(target.parent.is_dir() and target.resolve()==target and target.is_relative_to(root),'超出指定根目录')
    if create and not target.exists():return target,None
    st=target.stat()
    check(target.is_file() and st.st_size<=LIMIT and st.st_nlink==1,'只允许小型独立常规文件')
    raw=target.read_bytes()
    safe_bytes(raw)
    return target,raw
def record(c,gid,who,action,info):
    c.execute("INSERT INTO audit3 VALUES(datetime('now'),?,?,?,?)",(gid,who,action,info))
def grant(m,s,path=None):
    key=s['project']
    root=Path(s['root'])
    rights=s['rights']
    allowed={'read','edit','run','full'}
    check(rights and set(rights)<=set(m.ENDS) and set(rights.values())<=allowed,'端或权限不合法')
    image=s.get('image',DEFAULT_IMAGE)
    check((not image and not s.get('commands')) or re.fullmatch('sha256:[a-f0-9]{64}',image),'需指定本地 Python 镜像的完整 ID')
    paths=s['files']
    check(1<=len(paths)<=100 and len({x.casefold() for x in paths})==len(paths),'文件数量或重名错误')
    data=[]
    total=0
    for k,mode in paths.items():
        check(mode in ('r','w','new'),'文件权限应为 r、w 或 new')
        _,raw=on_disk(root,k,mode=='new')
        check(mode!='new' or raw is None,'new 文件已存在')
        total+=len(raw or b'')
        check(total<=MAX_TOTAL,'单项目授权材料总量不超过 4 MiB')
        data.append((k,int(mode!='r'),raw,raw or b''))
    cmds=s.get('commands',{})
    check(len(cmds)<=16,'命令过多')
    for name,args in cmds.items():
        check(re.fullmatch(r'[a-zA-Z0-9_-]{1,40}',name) and isinstance(args,list) and 1<=len(args)<=32 and
              all(type(x) is str and 0<len(x)<=256 and not re.search(r'[\x00-\x1f]',x) for x in args),'命令必须是有名称的固定参数列表')
        check((args[0] in paths and args[0].endswith('.py')) or
            (len(args)>=2 and args[0]=='-m' and args[1] in ['unittest','pytest','compileall','doctest','timeit']),'仅允许已批准的 Python 入口或测试模块')
    seconds=int(s.get('timeout',90))
    ram=int(s.get('memory',256))
    hours=int(s.get('hours',24))
    check(5<=seconds<=7200 and 96<=ram<=8192 and 1<=hours<=720,'时限、内存或有效期超出范围')
    opts=dict(timeout=seconds,memory=ram,start_docker=s.get('start_docker') is True)
    gid=secrets.token_hex(8)
    with m.connect(path or m.DB,True) as c:
        card=m.project(c,key)
        check(Path(card['root'])==root,'项目卡路径与人工确认目录不符')
        c.execute('UPDATE grants3 SET invalid=1 WHERE project=? AND invalid=0',(key,))
        c.execute('INSERT INTO grants3 VALUES (?,?,?,?,?,?,?,0,1,?,?)',(gid,key,str(root),m.pack(rights),m.pack(cmds),image,int(time.time())+3600*hours,m.now(),m.pack(opts)))
        c.executemany('INSERT INTO files3 VALUES (?,?,?,?,?)',[(gid,*x) for x in data])
        record(c,gid,'user','grant',key)
    return gid
def revoke(m,key,path=None):
    with m.connect(path or m.DB,True) as c:
        g=m.one(c,'SELECT gid FROM grants3 WHERE project=? AND invalid=0',key)
        c.execute('UPDATE grants3 SET invalid=1 WHERE gid=?',(g['gid'],))
        record(c,g['gid'],'user','revoke',key)
def get(m,c,key,actor,required='read'):
    g=m.one(c,'SELECT * FROM grants3 WHERE project=? AND invalid=0',key) if c.execute('SELECT 1 FROM grants3 WHERE project=? AND invalid=0',(key,)).fetchone() else None
    m.good(g is not None,'项目未授权或已撤销，请在本机项目权限窗口登记')
    m.good(g['until_ts']>time.time() and Path(g['root'])==Path(m.project(c,key)['root']),'授权已过期或项目根目录已变化')
    role='full' if actor=='user' else json.loads(g['rights']).get(actor)
    m.good(role is not None and (required=='read' or role in ('full',required)),'此端未获相应项目权限')
    return g,role
def excerpt(m,raw,a):
    start=a.get('start',1)
    lines=a.get('lines',80)
    text=safe_bytes(raw).lstrip('\ufeff').replace('\r\n','\n')
    rows=text.splitlines(keepends=True)
    m.good(start<=max(1,len(rows)),'起始行超出文件')
    view=''.join(rows[start-1:start-1+lines])
    m.good(len(view)<=14000,'所选内容较长，请缩小行数')
    return dict(start=start,total_lines=len(rows),text=view,sha256=sha(raw))
def info(m,c,actor,a):
    g,role=get(m,c,a['project'],actor)
    base=dict(project=g['project'],seq=g['seq'],role=role,expires=datetime.fromtimestamp(g['until_ts']).astimezone().isoformat(timespec='seconds'))
    if 'file' in a:
        r=m.one(c,'SELECT * FROM files3 WHERE gid=? AND path=?',g['gid'],a['file'])
        record(c,g['gid'],actor,'read',a['file'])
        return dict(**base,file=a['file'],**excerpt(m,r['current'],a))
    return dict(**base,files=m.many(c,'SELECT path,editable,length(current) AS bytes FROM files3 WHERE gid=?',g['gid']),
       commands=list(json.loads(g['commands'])) if role in ('full','run') else [])
KEYS=('batch','minimum','job','file','command','start','lines','before','after','sha256')
def install(m):
    m.DDL+=DDL
    fields=dict(file=m.string(180),start=m.number(1,100000),lines=m.number(1,200))
    m.TOOLS['project_access']=m.spec('列出本端已获授权的工作副本、命令名和版本。传 file 分段读取，默认 80 行，返回 sha256。',dict(project=m.KEY,**fields),'project')
    for k in ['task_create','task_update']:
        tool=m.TOOLS[k]
        tool['inputSchema']['properties'].update(fields,batch=m.string(72000,'联合修改。edit_run 时用 JSON 数组替代 file，每项 file,sha256,start,lines,before,after，每个文件一次。通过整组测试后保存。'),minimum=m.number(1,100000),job=m.choice(['read','edit','run','edit_run']),command=m.string(40),
           before=m.string(10000,'原样唯一文本，不裁剪空格'),after=m.string(14000,'完整替换文本'),sha256=m.string(64,'基于 project_access 的文件指纹'))
        tool['annotations']['openWorldHint']=True
    m.TOOLS['task_retry']['annotations']['openWorldHint']=True
    m.TOOLS['task_create']['description']+=' 项目 job 可选 read/edit/run/edit_run。run 只跑命令，编辑可由模型生成，或用 sha256、before、after 精确替换。只更新工作副本。'
def build(m,c,t,a,n,actor):
    spec={k:a[k] for k in KEYS if k in a}
    if not spec:return
    m.good('job' in spec and a.get('mode','auto')=='auto','项目操作需要 job 和自动执行模式')
    kind=spec['job']
    need=dict(read='read',run='run',edit='edit',edit_run='full')[kind]
    g,role=get(m,c,t['project'],t['owner'],need)
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='releases50'").fetchone():
        check(not c.execute("SELECT 1 FROM releases50 WHERE gid=? AND state IN ('writing','undoing')",(g['gid'],)).fetchone(),'请先从项目工作台恢复中断的写回')
    if 'batch' in spec:
        import proof50
        proof50.edits(m,c,g,spec)
    if 'minimum' in spec:m.good('run' in kind,'仅复验可设测试下限')
    m.good(('file' in spec or 'batch' in spec)==(kind!='run') and ('command' in spec)==('run' in kind),'请核对 job 的 file 和 command')
    for side in {actor,t['sender']}:get(m,c,t['project'],side,need)
    if 'command' in spec:m.good(spec['command'] in json.loads(g['commands']),'命令未在授权列表中')
    if 'file' in spec:
        row=m.one(c,'SELECT editable,current FROM files3 WHERE gid=? AND path=?',g['gid'],spec['file'])
        if 'edit' in kind:m.good(row['editable'],'文件只读')
        excerpt(m,row['current'],spec)
    if {'before','after','sha256'} & spec.keys():
        m.good('edit' in kind and 'sha256' in spec and 'after' in spec,'精确替换需提供 sha256 与 after')
        m.good(sha(row['current'])==spec['sha256'] and (not row['current'] or 'before' in spec),'文件指纹冲突或缺少唯一原文')
    c.execute('INSERT INTO jobs3(n,gid,spec,seq) VALUES(?,?,?,?)',(n,g['gid'],m.pack(spec),g['seq']))
    record(c,g['gid'],t['owner'],'queue',t['id']+' '+kind)
def current(m,c,d):
    j=c.execute('SELECT * FROM jobs3 WHERE n=?',(d['n'],)).fetchone()
    if not j:return True
    return bool(c.execute("""SELECT 1 FROM grants3 g JOIN projects p USING(project) WHERE g.gid=? AND g.seq=? AND g.invalid=0
        AND g.until_ts>? AND p.archived=0 AND g.project=? AND p.rev=?""",(j['gid'],j['seq'],time.time(),d['project'],d['rev'])).fetchone())
def update_file(m,original,spec,before,after):
    text=safe_bytes(original)
    bom='\ufeff' if text.startswith('\ufeff') else ''
    text=text[len(bom):]
    eol='\r\n' if '\r\n' in text else '\n'
    norm=text.replace('\r\n','\n')
    before=before.replace('\r\n','\n')
    after=after.replace('\r\n','\n')
    if norm:
        check(before and norm.count(before)==1 and before in excerpt(m,original,spec)['text'],'原文未唯一命中授权片段，未写入')
        new=norm.replace(before,after,1)
    else:
        check(not before,'新文件原文必须为空')
        new=after
    check(new!=norm and new.strip(),'无变更或会清空整个文件')
    result=(bom+new.replace('\n',eol)).encode('utf8')
    safe_bytes(result)
    return result
def preview(m,gid,key,path=None):
    with m.connect(path or m.DB) as c:
        g=m.one(c,'SELECT * FROM grants3 WHERE gid=?',gid)
        r=m.one(c,'SELECT * FROM files3 WHERE gid=? AND path=?',gid,key)
        before=r['original'] or b''
        diff=''.join(difflib.unified_diff(before.decode('utf8').splitlines(True),r['current'].decode('utf8').splitlines(True),fromfile='a/'+key,tofile='b/'+key))
        return g['seq'],sha(r['current']),diff
def publish(m,gid,key,seq,checked,path=None):
    """Local approval only. No MCP endpoint. Requires a successful run for the exact snapshot."""
    with m.connect(path or m.DB,True) as c:
        g=m.one(c,'SELECT * FROM grants3 WHERE gid=?',gid)
        active,_=get(m,c,g['project'],'user')
        check(active['gid']==gid and seq==g['seq'],'授权或版本已变化，请重新检查')
        import proof50
        rows=m.many(c,'SELECT path,original,current FROM files3 WHERE gid=?',gid)
        check(sum(v['current']!=(v['original'] or b'') for v in rows)==1,'有关联改动，请在项目工作台整组审核。')
        import review
        cert=proof50.approval(c,g,{f['path']:f['current'] for f in rows})
        check(cert,'缺少本版完整测试依据，请重新运行测试。')
        reviewed=review.require_approved(c,g,cert)
        r=m.one(c,'SELECT * FROM files3 WHERE gid=? AND path=?',gid,key)
        check(r['editable'] and r['original']!=r['current'] and sha(r['current'])==checked,'只允许已审核的变更')
        check(c.execute("""SELECT 1 FROM jobs3 j JOIN deliveries d USING(n) WHERE j.gid=? AND d.status='done'
            AND json_extract(j.receipt,'$.verified_seq')=?""",(gid,seq)).fetchone(),'请先对本版运行已批准的命令并通过')
        for f in m.many(c,'SELECT path,original FROM files3 WHERE gid=?',gid):
            dest,actual=on_disk(g['root'],f['path'],f['original'] is None)
            check(actual==f['original'],'项目原文已变化，停止覆盖 '+f['path'])
        dest,actual=on_disk(g['root'],key,r['original'] is None)
        backup=(path or m.DB).parent/'originals'/gid/str(seq)/key
        check(backup.resolve()==backup,'备份目录存在链接')
        backup.parent.mkdir(parents=True,exist_ok=True)
        if actual is not None:
            if not backup.exists():
                with backup.open('xb') as f:f.write(actual)
            check(backup.read_bytes()==actual,'备份核对失败')
        with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as tmp:
            tmp.write(r['current'])
            tmp.flush()
            os.fsync(tmp.fileno())
        check(on_disk(g['root'],key,r['original'] is None)[1]==actual,'原文并发变化')
        if actual is None:os.rename(tmp.name,dest)
        else:os.replace(tmp.name,dest)
        check(dest.read_bytes()==r['current'],'写回校验失败')
        c.execute('UPDATE files3 SET original=current WHERE gid=? AND path=?',(gid,key))
        review.publication(c,reviewed,'published')
        record(c,gid,'user','publish',key+' '+checked)
