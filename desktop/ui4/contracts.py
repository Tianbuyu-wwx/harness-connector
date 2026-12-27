# SPDX-License-Identifier: GPL-3.0-only
"""Offline Python contract checks for approved bytes. Never imports or runs project code."""
import ast, re
from pathlib import PurePosixPath as P
from collections import defaultdict

fn_types=(ast.FunctionDef,ast.AsyncFunctionDef)

def _name(node):
    if isinstance(node,ast.Name):return node.id
    if isinstance(node,ast.Attribute) and isinstance(node.value,ast.Name):return node.value.id+'.'+node.attr
    return ''

def _mutations(tree):
    for n in ast.walk(tree):
        if isinstance(n,ast.Name) and isinstance(n.ctx,(ast.Store,ast.Del)):yield n.id
        elif isinstance(n,ast.arg):yield n.arg
        elif isinstance(n,(*fn_types,ast.ClassDef)):yield n.name
        elif isinstance(n,ast.ExceptHandler) and n.name:yield n.name

def _module(path):
    words=list(P(path).with_suffix('').parts)
    if words[-1]=='__init__':words.pop()
    return '.'.join(words)

def _defs(tree):
    found={}
    for f in tree.body:
        if isinstance(f,fn_types):
            found[f.name]=f if f.name not in found and not f.decorator_list else None
    return {k:v for k,v in found.items() if v is not None}

def _imports(tree,path,modules,blocked):
    entries={}
    def add(name,mod,symbol=''):
        options=[k for k,v in modules.items() if v==mod or v.endswith('.'+mod)]
        if len(options)!=1 or name in entries or name in blocked:entries[name]=None
        else:entries[name]=(options[0],symbol)
    for stmt in tree.body:
        if isinstance(stmt,ast.Import):
            for i in stmt.names:
                if i.asname or '.' not in i.name:add(i.asname or i.name,i.name)
        if isinstance(stmt,ast.ImportFrom):
            rel=stmt.module or ''
            if stmt.level:
                pre=list(P(path).parent.parts)
                if stmt.level>len(pre):continue
                rel='.'.join(pre[:len(pre)+1-stmt.level]+([rel] if rel else []))
            for i in stmt.names:
                if i.name=='*':continue
                symbol=(rel+'.' if rel else '')+i.name
                if any(x==symbol or x.endswith('.'+symbol) for x in modules.values()):
                    add(i.asname or i.name,symbol)
                elif rel:add(i.asname or i.name,rel,i.name)
    return {k:v for k,v in entries.items() if v and v[0]!=path}

def _resolve(call,links):
    name=_name(call.func);mod,_,member=name.partition('.')
    if mod not in links:return None
    origin,symbol=links[mod]
    if member and symbol or not member and not symbol:return None
    return origin,symbol or member

def _signature(fn):
    args=fn.args;pos=[a.arg for a in args.posonlyargs+args.args]
    kw=[a.arg for a in args.args+args.kwonlyargs]
    required=pos[:len(pos)-len(args.defaults)]+[a.arg for a,d in zip(args.kwonlyargs,args.kw_defaults) if d is None]
    return pos,kw,required

def _bind(fn,call):
    if any(isinstance(x,ast.Starred) for x in call.args) or any(x.arg is None for x in call.keywords):return 'dynamic',''
    pos,kw,required=_signature(fn)
    if len(call.args)>len(pos) and not fn.args.vararg:return 'arity',''
    occupied=set(pos[:len(call.args)])
    for k in call.keywords:
        if k.arg not in kw:
            if not fn.args.kwarg:return 'unexpected',k.arg
        elif k.arg in occupied:return 'double',k.arg
        else:occupied.add(k.arg)
    for k in required:
        if k not in occupied:return 'missing',k
    return '',''

def _schema(fn):
    if not fn:return {}
    terms=[n.value for n in ast.walk(fn) if isinstance(n,ast.Return)]
    if len(terms)!=1:return {}
    data=terms[0]
    if isinstance(data,ast.Name):
        vals=[n.value for n in fn.body if isinstance(n,ast.Assign) and len(n.targets)==1 and _name(n.targets[0])==data.id]
        if len(vals)!=1:return {}
        if any(isinstance(n,(ast.Subscript,ast.Attribute)) and _name(n.value)==data.id for n in ast.walk(fn)):return {}
        data=vals[0]
    if not isinstance(data,ast.Dict) or any(not isinstance(x,ast.Constant) or not isinstance(x.value,str) for x in data.keys):return {}
    return {k.value:ast.dump(v) for k,v in zip(data.keys,data.values)}

def _rename(old,new,arg):
    if not old:return None
    a,b=_signature(old)[1],_signature(new)[1]
    if len(a)!=len(b) or arg not in a or arg in b:return None
    if type(old)!=type(new) or len(old.args.args)!=len(new.args.args):return None
    replaced=[(x,y) for x,y in zip(a,b) if x!=y]
    if len(replaced)==1 and replaced[0][0]==arg:return replaced[0][1]

def _default(old,fn,arg):
    if not old or _signature(old)[:2]!=_signature(fn)[:2]:return None
    o=old.args
    defs=dict(zip([x.arg for x in (o.posonlyargs+o.args)][-len(o.defaults):],o.defaults))
    defs.update({x.arg:d for x,d in zip(o.kwonlyargs,o.kw_defaults)})
    val=defs.get(arg)
    if not isinstance(val,ast.Constant) or type(val.value) not in (int,float,bool,type(None),str):return None
    if len(repr(val.value))>80:return None
    n=next((a for a in fn.args.args+fn.args.kwonlyargs if a.arg==arg),None)
    return (n.end_lineno,n.end_col_offset,'','='+repr(val.value)) if n is not None else None

def _return_count(fn):
    vals=[x.value for x in ast.walk(fn) if isinstance(x,ast.Return)]
    if len(vals)==1 and isinstance(vals[0],(ast.Tuple,ast.List)) and not any(isinstance(x,ast.Starred) for x in vals[0].elts):
        return len(vals[0].elts)
    return None

def analyze(files,baseline=None):
    base=baseline or {};trees={};funcs={};old={};issues=[];skipped=[];total=0
    for path,raw in files.items():
        if not path.endswith('.py') or not raw:continue
        total+=len(raw)
        if total>2_000_000 or len(trees)>=72 or len(raw)>262144:
            skipped.append(path);continue
        try:
            tree=ast.parse(raw.decode('utf-8-sig'),filename=path)
            if sum(1 for _ in ast.walk(tree))>44000:skipped.append(path);continue
        except (SyntaxError,ValueError,UnicodeError,RecursionError) as ex:
            skipped.append(path)
            if isinstance(ex,SyntaxError):issues.append(dict(kind='syntax',file=path,line=ex.lineno or 1,stop=ex.lineno or 1,
                origin=path,defined=ex.lineno or 1,name='',arg='',summary='文件存在语法错误',hint='先修复语法，再运行检查。',edit=None))
            continue
        trees[path]=tree;funcs[path]=_defs(tree)
        try:old[path]=_defs(ast.parse((base.get(path) or b'').decode('utf-8-sig')))
        except (SyntaxError,ValueError,UnicodeError,RecursionError):old[path]={}
    modules={f:_module(f) for f in trees}
    for path,tree in trees.items():
        blocked=set(_mutations(tree))
        links=_imports(tree,path,modules,blocked)
        local={n:_imports(n,path,modules,blocked) for n in ast.walk(tree) if isinstance(n,fn_types)
               and any(isinstance(t,(ast.Import,ast.ImportFrom)) for t in n.body)}
        if not links and not local:continue
        parents={x:n for n in ast.walk(tree) for x in ast.iter_child_nodes(n)}
        uses=defaultdict(list);stores=defaultdict(int)
        for n in ast.walk(tree):
            if isinstance(n,ast.Subscript) and isinstance(n.value,ast.Name):uses[n.value.id].append(n)
            if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store):stores[n.id]+=1
        def scope(node):
            while node in parents and not isinstance(node,fn_types+(ast.ClassDef,ast.Lambda)):node=parents[node]
            return node
        for call in ast.walk(tree):
            if not isinstance(call,ast.Call):continue
            inner=local.get(scope(call),{})
            target=_resolve(call,{**links,**inner} if inner else links)
            if not target:continue
            origin,name=target;fn=funcs[origin].get(name);prior=old[origin].get(name)
            def issue(kind,arg,summary,hint,edit=None,at=None):
                x=at or call
                if len(issues)>=100:
                    if not skipped or skipped[-1]!=path:skipped.append(path)
                    return
                issues.append(dict(kind=kind,file=path,line=x.lineno,stop=x.end_lineno,origin=origin,
                    defined=fn.lineno if fn else prior.lineno if prior else 0,name=name,arg=arg,summary=summary,hint=hint,edit=edit))
            if not fn:
                if prior and not any(isinstance(x,fn_types) and x.name==name for x in trees[origin].body):
                    issue('removed',name,f'找不到原来的 {name}()','检查函数是否改名或移到另一个模块，更新导入位置与调用名。')
                continue
            kind,arg=_bind(fn,call)
            if kind=='dynamic':continue
            if kind=='unexpected':
                renamed=_rename(prior,fn,arg)
                proposal=None
                hint='按定义核对参数名称或给旧调用补兼容入口。'
                if renamed and not any(x.arg==renamed for x in call.keywords):
                    word=next(x for x in call.keywords if x.arg==arg)
                    hint=f'调用时将参数 {arg} 改为 {renamed}，保留传入值和新接口。'
                    proposal=(path,word.lineno,word.col_offset,arg,renamed)
                issue(kind,arg,f'{name}() 不再接受参数 {arg}',hint,proposal)
            elif kind=='missing':
                default=_default(prior,fn,arg)
                hint=f'恢复 {arg} 原有的默认值，保持旧调用兼容。' if default else f'核对 {arg} 的含义，在调用处显式传入所需值。'
                issue(kind,arg,f'{name}() 缺少必填参数 {arg}',hint,(origin,*default) if default else None)
            elif kind=='double':issue(kind,arg,f'{name}() 重复传入 {arg}','位置参数和命名参数重复，请只保留其中一个。')
            elif kind=='arity':issue(kind,arg,f'{name}() 的位置参数过多','核对参数顺序和数量，按新签名调整调用。')
            if kind:continue
            parent=parents.get(call);subs=[]
            if isinstance(parent,ast.Subscript) and parent.value is call:subs=[parent]
            if isinstance(parent,ast.Assign) and len(parent.targets)==1:
                dest=parent.targets[0]
                if isinstance(dest,ast.Name) and stores[dest.id]==1:
                    subs=[s for s in uses[dest.id] if s.lineno>call.lineno and scope(s)==scope(call)]
                if isinstance(dest,(ast.Tuple,ast.List)) and not any(isinstance(x,ast.Starred) for x in dest.elts):
                    size=_return_count(fn)
                    if size is not None and size!=len(dest.elts):
                        issue('unpack','',f'{name}() 返回 {size} 项，调用方接收 {len(dest.elts)} 项','确认返回值含义，统一两边的数量和顺序。')
            if not subs:continue
            prev,now=_schema(prior),_schema(fn)
            for sub in subs:
                lit=sub.slice
                if not isinstance(sub.ctx,ast.Load) or not isinstance(lit,ast.Constant) or not isinstance(lit.value,str):continue
                field=lit.value
                if not now or field in now:continue
                matches=[k for k in now if k not in prev and now[k]==prev.get(field)]
                edit=None;hint='对照返回字典，确认字段的名称与含义。'
                if len(matches)==1 and len(set(prev)-set(now))==1:
                    token=ast.get_source_segment(files[path].decode('utf-8-sig'),lit)
                    if token and token[0] in ('"',"'") and token==token[0]+field+token[0] and matches[0].isidentifier():
                        edit=(path,lit.lineno,lit.col_offset,token,token[0]+matches[0]+token[0])
                        hint=f'改为读取 {matches[0]}。原字段和新字段在函数里使用同一个返回表达式。'
                issue('field',field,f'{name}() 返回值中缺少字段 {field}',hint,edit,sub)
    issues.sort(key=lambda x:(x['file'],x['line']))
    return dict(issues=issues,skipped=skipped,checked=len(trees))

def check(files,baseline=None):
    try:return analyze(files,baseline)
    except (ValueError,TypeError,RecursionError,OverflowError,IndexError,KeyError,UnicodeError,MemoryError):
        return dict(issues=[],checked=0,skipped=[p for p in files if p.endswith('.py')])
