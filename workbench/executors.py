# SPDX-License-Identifier: MIT
"""Explicitly bound text executors. No tools, file inputs, redirects or automatic retries."""
import http.client
import hashlib
import json
import os
import re
from urllib.parse import urlsplit
from connector.shared import PRIVATE


def validate(model, url, account, timeout):
    parts = urlsplit(url)
    if not (parts.scheme == "http" and parts.hostname == "127.0.0.1" and parts.port
            and parts.path == "/v1/chat/completions" and not parts.username and not parts.password
            and not parts.query and not parts.fragment and "@" not in url):
        raise ValueError("只允许已核实免费的回环服务，格式为 http://127.0.0.1:端口/v1/chat/completions")
    if not re.fullmatch(r"[\w./:-]{1,120}", model) or PRIVATE.search(model) or not 1 <= timeout <= 240:
        raise ValueError("模型名称或等待时间无效")
    if account and not re.fullmatch(r"HC_MODEL_[A-Z0-9_]{1,40}", account):
        raise ValueError("只填写 HC_MODEL_ 开头的环境变量名称，不可填写密钥")


def save(c, peer, model, url, account="", timeout=60, enabled=False):
    from peers import registry, BUILTINS
    row = registry(c).get(peer)
    if peer in BUILTINS or not row or row["kind"] != "manual" or row["state"] != "active" or peer == "opencode":
        raise ValueError("请先创建并启用独立的标准 MCP 身份，不可覆盖原客户端")
    validate(model, url, account, timeout)
    c.execute("""CREATE TABLE IF NOT EXISTS profiles(peer TEXT PRIMARY KEY, model TEXT, url TEXT,
                 account TEXT, timeout INTEGER, enabled INTEGER)""")
    c.execute("INSERT OR REPLACE INTO profiles VALUES(?,?,?,?,?,?)",
              (peer, model, url, account, timeout, int(enabled)))


def profile(c, peer):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='profiles'").fetchone():
        return
    r = c.execute("SELECT model,url,account,timeout,enabled FROM profiles WHERE peer=?", (peer,)).fetchone()
    if r:
        return dict(zip(("model","url","account","timeout","enabled"), r))


def check(p):
    if not p or not p["enabled"]:
        raise ValueError("该客户端没有已启用的执行器，请手动接手")
    validate(p["model"], p["url"], p["account"], p["timeout"])
    if p["account"] and not os.environ.get(p["account"]):
        raise ValueError("账户环境变量不可用，请重启工作台或手动接手")
    return hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest()


def bind(c, n, peer, actor, job):
    from peers import BUILTINS
    if peer in BUILTINS:
        return
    if actor != "user" or job:
        raise ValueError("自定义服务只接受桌面用户明确提交的文字任务")
    fingerprint = check(profile(c, peer))
    c.execute("CREATE TABLE IF NOT EXISTS bindings(n INTEGER PRIMARY KEY, fingerprint TEXT)")
    c.execute("INSERT INTO bindings VALUES(?,?)", (n, fingerprint))


def resolve(c, n, peer):
    p = profile(c, peer)
    fingerprint = check(p)
    row = c.execute("SELECT fingerprint FROM bindings WHERE n=?", (n,)).fetchone()
    if not row or row[0] != fingerprint:
        raise ValueError("执行器、账户引用或模型已变更，请重新确认")
    return p


def request(p, prompt, request_id):
    check(p)
    if PRIVATE.search(prompt) or len(prompt.encode()) > 160000:
        raise ValueError("输入含敏感字段或超长")
    headers = {"Content-Type": "application/json", "Idempotency-Key": str(request_id)}
    secret = os.environ.get(p["account"], "")
    if secret:
        headers["Authorization"] = "Bearer " + secret
    data = json.dumps(dict(model=p["model"], messages=[dict(role="user", content=prompt)],
                           max_tokens=4096, stream=False), ensure_ascii=False).encode()
    client = http.client.HTTPConnection("127.0.0.1", urlsplit(p["url"]).port, timeout=p["timeout"])
    try:
        client.request("POST", "/v1/chat/completions", data, headers)
        response = client.getresponse()
        if response.status in (401,403,429):
            raise ValueError("执行器拒绝或额度不足，未重试")
        if response.status != 200:
            raise ValueError("服务异常，结果未知，未重试")
        raw = response.read(262145)
        if len(raw) > 262144 or (secret and secret.encode() in raw):
            raise ValueError("回执超限或含敏感字段")
        try:
            reply = json.loads(raw)
            choice, = reply["choices"]
            msg = choice["message"]
            if (choice.get("finish_reason", "stop") != "stop" or msg.get("tool_calls")
                    or msg.get("function_call") or not isinstance(msg["content"], str)
                    or (secret and secret in msg["content"])):
                raise ValueError()
            return msg["content"]
        except (KeyError, TypeError, ValueError):
            raise ValueError("回执不完整或请求越权，未重试") from None
    except (http.client.HTTPException, OSError):
        raise ValueError("本地服务超时或中断，结果未知，按原任务号查询") from None
    finally:
        client.close()
