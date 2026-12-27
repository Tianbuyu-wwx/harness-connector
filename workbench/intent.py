# SPDX-License-Identifier: MIT
"""Conservative local interpretation. Only a previously granted check may run."""
import json
from pathlib import Path
import re
import budget
import peers
import project_ops

ACTIONS = {
    "unique": ("去重", "编号去重", "本机去重"),
    "compare": ("对比", "比较", "对比两份列表", "列表对比"),
    "artifact": ("打开最近成果", "查看最近成果", "最近成果", "打开上次的结果"),
    "resume": ("继续", "继续上次", "继续上次任务", "继续昨天的任务", "继续刚才那件事"),
    "run": ("运行检查", "运行已批准的检查", "运行测试", "跑测试"),
}


def parse(text, mode):
    if mode not in ("smart","saving"):
        return mode, text
    head, _, body = text.strip().partition("\n")
    head = re.sub(r"^(?:请帮我|帮我|请)\s*", "", head).strip(" ，。！？：:")
    for key, phrases in ACTIONS.items():
        if head in phrases:
            if body and key not in ("unique","compare"):
                return "ask", text
            return key, body
    if "\t" in text and "\n" in text:
        return "unique", text
    if re.match(r"^(继续|打开|运行|对比|去重|比较|执行命令)",head):
        return "ask", text
    return "manual", text


def named(text, rows):
    labels = {"codex":"Codex","hermes":"Hermes","dsh":"DSH","opencode":"OpenCode"}
    labels.update({k:r["label"] for k,r in rows.items()})
    keys = set()
    for key in set(peers.ENDS).union(labels):
        for name in {key,labels.get(key,key)}:
            if re.search(r"(?i)(?:^|让|交给|发给|转给|请|@)\s*"+re.escape(name)+r"(?![a-z0-9_-])",text):
                keys.add(key)
    if len(keys)>1:
        raise ValueError("提到了多个端，请选择「手动派单」指定本次接手人")
    if keys:
        key = keys.pop()
        if key not in peers.ENDS or not peers.available(key,rows):
            raise ValueError("指定的接收端尚未接入或已停用，请检查连接管理")
        return key


def route(m,c,project,text,mode,selected="",preferred=""):
    action, data = parse(text,mode)
    if action=="ask":
        raise ValueError("请选择要做的事，或选择手动派单")
    if action in ("unique","compare","artifact","resume"):
        return action, None, "", data
    rows = peers.registry(c)
    if mode=="manual":
        owner=selected
    else:
        owner=named(text,rows)
    if owner and (owner not in m.ENDS or not peers.available(owner,rows)):
        raise ValueError("接收端不可用，请重新选择")
    if action=="run":
        grant,_=project_ops.get(m,c,project,"user","run")
        commands=json.loads(grant["commands"])
        if not commands:
            raise ValueError("此项目没有已批准的命令，请先核对项目权限")
        command=next(iter(commands)) if len(commands)==1 else None
        if not command:
            raise ValueError("有多个命令，请在完整任务表单中指定检查")
        choices,_=budget.recommend(m,c,project,kind="run",preferred=preferred,command=command)
        if not choices:
            raise ValueError("没有获准执行此检查的可用端，或已暂停接单")
        who=next((k for k,_ in choices if k==preferred),choices[0][0])
        return action, who, (grant["gid"],grant["seq"],command,grant["root"]), data
    if owner:
        return "manual",owner,"指定接收端",data
    choices,_=budget.recommend(m,c,project,preferred=preferred)
    if not choices:
        raise ValueError("没有近期发现记录。请在「手动派单」选择接收端，或检查连接。")
    key,why=next((row for row in choices if row[0]==preferred), choices[0])
    return "manual",key,why,data


def run(m,path,project,rev,who,plan,nonce):
    import dispatch
    gid,seq,command,root=plan
    if not Path(root).is_dir():
        raise ValueError("文件位置已变化，请先核对项目权限")
    args=dict(project=project,rev=rev,to=who,mode="auto",job="run",command=command,
              title="本机检查 "+command,goal="运行已批准的命令 "+command,
              criteria="报告退出码、耗时和命令输出。",request_id=nonce)
    m.validate("task_create",args)
    def guard(c):
        grant,_=project_ops.get(m,c,project,who,"run")
        m.good((grant["gid"],grant["seq"])==(gid,seq),"项目授权或副本已变化，请重新核对")
        m.good(not dispatch.status(m,c)["paused"],"接单已暂停")
    return dispatch.invoke(m,"user","task_create",args,path,guard=guard)


def latest(m,c,project):
    import artifacts
    row=next((x for x in artifacts.list_for(c,project) if x["status"]=="已采纳"),None)
    if not row:
        raise ValueError("尚无已采纳的成果，请在「更多 → 成果与来源」查看")
    state=artifacts.verify(c,row)
    if state!="已采纳":
        raise ValueError("最近成果"+state+"，请重新核对")
    return row
