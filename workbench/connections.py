# SPDX-License-Identifier: MIT
"""Inspect profiles without running any command supplied by a config file."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import uuid
from contextlib import closing
import peers
from connector import VERSION
from connector.shared import HIDDEN, HOME

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import windows_clients as wc
from install import replace


def candidates():
    seen = set()
    for folder in os.get_exec_path():
        if not Path(folder).is_absolute():
            continue
        for name in ("opencode.exe", "opencode.cmd", "node_modules/@opencode/cli/bin/opencode.exe", "opencode"):
            path = Path(folder) / name
            if path.is_file() and path not in seen:
                seen.add(path)
                yield path


def default_profile():
    base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home()/".config")/"opencode"
    return Path(os.getenv("OPENCODE_CONFIG") or next((p for p in (base/"opencode.jsonc", base/"opencode.json")
                                                    if p.is_file()), base/"opencode.jsonc"))


def command(key):
    return [str(peers.console()), "-I", "-B", "-X", "utf8", str(ROOT/"workbench/center.py"),
            "--client", peers.identity(key), "serve"]


def entry(key):
    return dict(type="local", command=command(key), enabled=True)


def unique(items):
    if len(dict(items)) != len(items):
        raise ValueError("重复字段")
    return dict(items)


def decode(text):
    # Mask comments and trailing commas, preserving offsets and quoted strings.
    def mask(match):
        token = match[0]
        return token if token.startswith('"') else " " * len(token)
    clean = re.sub(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*.*?\*/', mask, text, flags=re.S)
    clean = re.sub(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])', mask, clean)
    doc = json.loads(clean, object_pairs_hook=unique)
    if not isinstance(doc, dict):
        raise ValueError("配置需要 JSON 对象")
    return clean, doc


def location(clean, pos, key):
    decoder = json.JSONDecoder()
    def skip(i):
        return i + len(clean[i:]) - len(clean[i:].lstrip())
    i = skip(pos+1)
    while clean[i] != "}":
        name, end = decoder.raw_decode(clean, i)
        value = skip(skip(end)+1)
        if name == key:
            return value
        _, end = decoder.raw_decode(clean, value)
        i = skip(end)
        if clean[i] == ",":
            i = skip(i+1)
    raise ValueError("字段不存在")


def servers(doc):
    target = doc.get("mcp", {})
    if isinstance(target, dict):
        target = target.get("servers", target)
    if not isinstance(target, dict):
        raise ValueError("无法无损修改，请手动配置")
    return target


def splice(raw, key):
    text = raw.decode("utf-8-sig")
    clean, doc = decode(text if text.strip() else "{}")
    pos = clean.index("{")
    target = servers(doc)
    if wc.SERVER in target:
        raise ValueError("同名服务已存在，保留原配置")
    item = {wc.SERVER: entry(key)}
    if "mcp" in doc:
        pos = location(clean, pos, "mcp")
        if "servers" in doc["mcp"]:
            pos = location(clean, pos, "servers")
        target.update(item)
    else:
        item = {"mcp": item}
        doc.update(item)
    body = json.dumps(item, ensure_ascii=False)[1:-1]
    ins = body + ("," if clean[pos+1:].lstrip()[0] != "}" else "")
    if not text.strip():
        ins = "{" + ins + "}"
        result = text + ins
    else:
        result = text[:pos+1] + ins + text[pos+1:]
    if decode(result)[1] != doc:
        raise ValueError("配置校验未通过")
    return result, ins


def detach(text, token, doc):
    # A user may have added another service inside the object we originally created.
    # Remove only our exact member, and prove that every remaining value is unchanged.
    part = json.dumps({wc.SERVER:servers(doc)[wc.SERVER]}, ensure_ascii=False)[1:-1]
    if part not in token or text.count(part)!=1:
        raise ValueError("托管区有编辑，请先手动确认")
    if text.count(token)==1:
        candidate=text.replace(token,"",1)
        try:
            remaining=decode(candidate)[1] if candidate.strip() else {}
            wanted=json.loads(json.dumps(doc))
            del servers(wanted)[wc.SERVER]
            if not wanted["mcp"] and "mcp" not in remaining:
                del wanted["mcp"]
            if remaining==wanted:
                return candidate
        except ValueError:
            pass
    start=text.index(part)
    end=start+len(part)
    before,after=text[:start],text[end:]
    if after.lstrip().startswith(","):
        after=after.replace(",","",1)
    elif before.rstrip().endswith(","):
        i=before.rindex(",")
        before=before[:i]+before[i+1:]
    del servers(doc)[wc.SERVER]
    if decode(before+after)[1]!=doc:
        raise ValueError("原配置冲突，请手动核对")
    return before+after


def change(key, file, remove=False, state=HOME/"registration"):
    key = peers.identity(key)
    if not file.is_absolute() or file.suffix.lower() not in (".json", ".jsonc"):
        raise ValueError("请选择绝对路径的 JSON/JSONC 配置文件")
    old = wc.read(file)
    ledger = state / ("oc-" + key + ".json")
    rec = wc.read(ledger)
    raw = old or b""
    text = raw.decode("utf-8-sig")
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    if rec:
        row = json.loads(rec)
        token = row["token"]
        doc = decode(text)[1]
        if Path(row["path"]) != file or servers(doc).get(wc.SERVER) != row["entry"]:
            raise ValueError("托管区或路径已改变，保留原文件，请手动核对")
        if not remove and row["entry"] == entry(key):
            return "配置已匹配"
        base = detach(text, token, doc)
        check = decode(base)[1] if base.strip() else {}
        if wc.SERVER in servers(check):
            raise ValueError("原配置冲突")
        raw = bom + base.encode()
    elif remove:
        raise ValueError("找不到托管记录，未改动")
    if remove:
        data = raw
    else:
        updated, token = splice(raw, key)
        data = bom + updated.encode()
    if old is not None:
        replace(state/"backups"/("oc-"+uuid.uuid4().hex+".bak"), old)
    if wc.read(file) != old or wc.read(ledger) != rec:
        raise ValueError("配置已变化，请重试")
    if not remove:
        replace(ledger, json.dumps(dict(path=str(file), token=token, entry=entry(key),
                                       existed=old is not None if not rec else row["existed"])).encode())
    try:
        if wc.read(file) != old:
            raise ValueError("并发修改")
        if remove and not row["existed"] and not data:
            file.unlink()
        else:
            replace(file, data)
    except BaseException:
        if not remove:
            replace(ledger, rec) if rec else ledger.unlink()
        raise
    if remove:
        ledger.unlink()
    return "已撤销接入" if remove else "已配置，请重新打开 OpenCode，再运行 opencode mcp list"


def probe(key, home=HOME):
    seq = [("initialize", dict(protocolVersion="2025-06-18", clientInfo=dict(name="hc-probe", version=VERSION))),
           ("tools/list", {}), ("tools/call", dict(name="project_list", arguments={}))]
    data = "".join(json.dumps(dict(jsonrpc="2.0", id=i, method=name, params=args))+"\n"
                   for i, (name, args) in enumerate(seq, 1))
    res = subprocess.run(command(key), input=data, capture_output=True, encoding="utf8", timeout=15,
                         env=dict(os.environ, HC_HOME=str(home)), creationflags=HIDDEN, check=True)
    hello, tools, out = [json.loads(line)["result"] for line in res.stdout.splitlines()]
    if (hello["serverInfo"]["version"] != VERSION or out.get("isError")
            or json.loads(out["content"][0]["text"])["client"] != key
            or "task_review" not in {t["name"] for t in tools["tools"]}):
        raise ValueError("身份或版本不匹配")
    return f"服务可用 · {key} · v{VERSION} · {len(tools['tools'])} 个工具"


def sources(home=HOME):
    return {"共享工作台": (home/"workbench/center.sqlite3", "tasks"),
            "个人队列": (home/"queue.sqlite3", "task"),
            "旧版 HarnessCenter": (home.parent/"HarnessCenter/data/center.sqlite3", "tasks")}


def history(home=HOME):
    for label, (file, table) in sources(home).items():
        count = "未找到"
        if file.is_file():
            try:
                with closing(sqlite3.connect(file.as_uri()+"?mode=ro", uri=True, timeout=.5)) as c:
                    c.execute("PRAGMA trusted_schema=OFF")
                    count = str(c.execute(f"SELECT count(*) FROM {table}").fetchone()[0])+" 条"
            except sqlite3.Error:
                count = "不可读"
        yield f"{label} · {count}\n{file}"
