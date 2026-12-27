# SPDX-License-Identifier: MIT
"""Operator-selected evidence. No shelling out to a document, executable or repository."""
import ast
import csv
import hashlib
import io
import json
from pathlib import Path
from xml.etree import ElementTree
import zipfile
from connector.shared import PRIVATE
import center as m
import review

MAX = 96 * 1024 * 1024


def safe(p):
    if (not p.is_absolute() or str(p).startswith(("//", "\\\\")) or p.is_symlink()
            or p.resolve() != p or not p.exists()):
        raise ValueError("请选择存在的本机原始路径，不跟随链接")


def content(p, size=MAX):
    safe(p)
    if not p.is_file() or p.stat().st_size>size:
        raise ValueError("文件过大或不可用")
    with p.open("rb") as f:
        raw = f.read(size+1)
    if len(raw)>size:
        raise ValueError("文件过大")
    return raw


def xml(z,name):
    if z.getinfo(name).file_size>8*1024*1024:
        raise ValueError("文档结构过大")
    data=z.read(name)
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise ValueError("不解析自定义实体")
    return ElementTree.fromstring(data)


def summary(p,data):
    ext=p.suffix.lower()
    if ext in (".xlsx",".docx"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if ext==".docx":
                doc=xml(z,"word/document.xml")
                pages="未知"
                if "docProps/app.xml" in z.namelist():
                    pages=xml(z,"docProps/app.xml").findtext(".//{*}Pages","未知")
                return f"DOCX 结构可读 · 段落 {len(doc.findall('.//{*}p'))} · 元数据页数 {pages}，未排版复验"
            book=xml(z,"xl/workbook.xml")
            sheets=book.findall(".//{*}sheet")
            first=xml(z,"xl/worksheets/sheet1.xml")
            return f"XLSX 工作表 {len(sheets)} · sheet1 行 {len(first.findall('.//{*}row'))}，未重算公式"
    if ext in (".csv",".tsv",".txt",".md",".py",".json"):
        if len(data)>8*1024*1024:
            raise ValueError("文本结构检查限 8 MiB")
        text=data.decode("utf-8-sig")
        if ext in (".csv",".tsv"):
            rows=csv.reader(io.StringIO(text), delimiter="\t" if ext==".tsv" else ",",strict=True)
            header=next(rows,[])
            if not header:
                raise ValueError("空表")
            count=0
            for row in rows:
                if len(row)!=len(header):
                    raise ValueError("列数不一致")
                count+=1
            return f"表头 {len(header)} 列 · 数据 {count} 行，未核对指标含义"
        if ext==".py":
            ast.parse(text)
            return "Python 语法可解析，未运行。测试以授权命令回执为准"
        if ext==".json":
            json.loads(text)
        return f"UTF-8 结构可读 · {len(text.splitlines())} 行"
    if ext==".exe":
        offset=int.from_bytes(data[60:64],"little")
        if not data.startswith(b"MZ") or data[offset:offset+4]!=b"PE\0\0":
            raise ValueError("可执行文件头无效")
        return "PE 文件头 · 未启动，签名与运行状态请另行确认"
    if ext==".pdf":
        if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
            raise ValueError("PDF 标记不完整")
        return "PDF 起止标记存在，未验证页数与渲染"
    return "仅核对文件摘要"


def examine(path):
    p=Path(path)
    safe(p)
    if p.is_dir():
        manifest=[]
        for child in p.iterdir():
            if len(manifest)>=500:
                raise ValueError("目录过大，请选择更小的范围")
            if child.is_file() and not child.is_symlink():
                s=child.stat()
                manifest.append((child.name,s.st_size,s.st_mtime_ns))
        ref=""
        if (p/".git/HEAD").is_file():
            ref=content(p/".git/HEAD",1024).decode().strip()
            if ref.startswith("ref: "):
                dest=(p/".git"/ref[5:]).resolve()
                if not dest.is_relative_to(p/".git/refs"):
                    raise ValueError("无效的 Git 引用")
                ref=content(dest,1024).decode().strip()
            if len(ref) not in (40,64) or not all(k in "0123456789abcdef" for k in ref):
                raise ValueError("无法核实 Git HEAD")
        data=m.pack([sorted(manifest),ref]).encode()
        note=f"目录第一层文件 {len(manifest)} · 仅名称、大小和修改时间"+(" · HEAD "+ref if ref else "")
    else:
        data=content(p)
        note=summary(p,data)
    return hashlib.sha256(data).hexdigest(),note


def list_for(c,key):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='artifacts'").fetchone():
        return []
    return m.many(c,"SELECT * FROM artifacts WHERE project=? ORDER BY n DESC",key)


def propose(c,project,path,task=""):
    rev=m.project(c,project)["rev"]
    latest=None
    if task:
        t=m.task(c,task)
        m.good(t["project"]==project and t["state"]=="done" and t["context_rev"]==rev,"请选择本项目当前版本已返回的任务")
        latest=review.scope(c,task)["latest"]
    digest,note=examine(path)
    c.execute("""CREATE TABLE IF NOT EXISTS artifacts(n INTEGER PRIMARY KEY,project TEXT,rev INTEGER,
       path TEXT,digest TEXT,note TEXT,task TEXT,round INTEGER,status TEXT,stamp TEXT,accepted TEXT)""")
    return c.execute("INSERT INTO artifacts VALUES(NULL,?,?,?,?,?,?,?,'待采纳',?,'')",
             (project,rev,str(path),digest,note,task,latest,m.now())).lastrowid


def verify(c,row):
    if row["status"]=="已撤销":
        return "已撤销"
    if m.project(c,row["project"])["rev"]!=row["rev"]:
        return "项目版本已变化"
    if row["task"]:
        import journal
        s=review.scope(c,row["task"])
        if not s or s["latest"]!=row["round"] or s["verdict"]!="approved" or s["obsolete"] or journal.expired(c,s["latest"]):
            return "待复核原回执"
    try:
        current, _ = examine(row["path"])
    except Exception:
        return "不可读或离线"
    return row["status"] if current==row["digest"] else "内容已变化"


def decide(c,n,accept):
    r=m.one(c,"SELECT * FROM artifacts WHERE n=?",n)
    if accept:
        m.good(verify(c,r)=="待采纳","来源失效、已处理或原回执未验收")
    c.execute("UPDATE artifacts SET status=?,accepted=? WHERE n=?",
              ("已采纳" if accept else "已撤销",m.now() if accept else r["accepted"],n))


def public(c,task):
    # Only non-path metadata from the reviewed round. Do not read local files on remote calls.
    rows=list_for(c,task["project"])
    sc=review.scope(c,task["id"])
    return [dict(id=r["n"],sha256=r["digest"],round=r["round"],accepted=r["accepted"],
                 status="采纳时快照，当前文件需在本机复查")
            for r in rows if r["task"]==task["id"] and r["status"]=="已采纳" and sc
            and sc["latest"]==r["round"] and sc["verdict"]=="approved" and not sc["obsolete"]
            and r["rev"]==m.project(c,task["project"])["rev"]][:50]
