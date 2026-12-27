# SPDX-License-Identifier: GPL-3.0-only
"""Task details and repair action. Only the selected failed delivery is diagnosed."""
from html import escape
from pathlib import PurePosixPath
from PyQt5.QtCore import QTimer
from desk_ui import icon,PAPER
from move_ui import Job
import repair

NAMES={'hermes':'Hermes','codex':'Codex','dsh':'DSH'}
def esc(s):return escape(str(s)).replace('\n','<br>')
def loc(file,line):
    path=PurePosixPath(file)
    return esc('/'.join(path.parts[-2:]))+'  ·  第 '+str(line)+' 行'
def box(title,text,fg='#5541c0',bg='#f2f0ff'):
    return (f'<table width="100%" cellspacing="0" cellpadding="10"><tr><td bgcolor="{bg}">'
            f'<span style="font-size:14px;color:{fg}"><b>{esc(title)}</b></span>'
            f'<br><span style="font-size:13px;color:#313853">{text}</span></td></tr></table>')
def short_diff(p):
    a=p['spec']['before'].splitlines();b=p['spec']['after'].splitlines()
    pairs=[(s,t) for s,t in zip(a,b) if s!=t]
    if len(pairs)!=1:return ''
    return ''.join('<table cellpadding="5" cellspacing="0" width="100%"><tr><td bgcolor="'+bg+'"><span style="font-family:Consolas;font-size:14px;color:'+fg+'">'+tag+' '+esc(code.strip())+'</span></td></tr></table>'
        for code,fg,bg,tag in [(pairs[0][0],'#a53139','#ffedef','−'),(pairs[0][1],'#006b4b','#e0f7eb','+')])
def details(obj,actors=NAMES):
    if not obj:return box('正在定位失败原因','核对授权源码、测试回执和调用栈。')
    if obj.get('follow'):
        return box('已有修复任务','原始失败记录已保留。点击“查看复测”打开 '+esc(obj['follow'])+'。')
    x=obj.get('issue');p=obj.get('plan')
    title=x['summary'] if x else obj.get('error','未取得诊断依据')[:112]
    lines=[]
    if x:
        lines=['调用位置　'+loc(x['file'],x['line']),'函数定义　'+loc(x['origin'],x['defined'])]
    elif obj.get('location'):lines=[esc(obj['location'])]
    a=box(title,'<br>'.join(lines) or '请核对下方的原始测试输出。','#a04416','#fff4e6')
    if p:
        a+='<p style="margin:11px 0 5px"><b>建议修复</b>　'+esc(x['hint'])+'</p>'
        a+=short_diff(p)
        a+='<p style="margin:8px 0 12px;color:#525d77;font-size:13px">'+esc(actors[p['end']])+' 执行精确修改并复跑 <b>'+esc(p['command'])+'</b>。通过后才更新工作副本，写回仍需审核。</p>'
    else:
        a+='<p><b>排查建议</b>　'+esc(x['hint'] if x else obj.get('suggestion','请刷新后重试。'))+'</p>'
        a+='<p style="color:#96501c">'+esc(obj.get('why',''))+'</p>'
        if obj.get('report',{}).get('issues') and not x:
            for item in obj['report']['issues'][:3]:
                a+='<p>'+esc(item['summary'])+'　'+loc(item['file'],item['line'])+'<br>'+esc(item['hint'])+'</p>'
    return a+'<p style="margin:14px 0 6px;font-size:13px;color:#58627d"><b>本次测试输出</b></p>'

class Diagnosis:
    def __init__(self,board):
        self.w=board;self.job=None;self.token=None;self.active=False;self.info=None;self.running=False
    def update(self):
        w=self.w;obj=w.cur;d=obj.get('delivery') or {};rc=obj.get('project_receipt') or {}
        run=rc.get('run') or {}
        enabled=d.get('status')=='blocked' and run.get('exit') not in (0,None)
        self.active=enabled
        token=(obj['task']['id'],obj['task']['version'],d.get('n'),w.dv) if enabled else None
        if token!=self.token:
            self.token=token;self.info=None
        if not enabled:return
        self.buttons()
        if self.job or self.info is not None:return
        self.start(token)
    def start(self,token):
        db=self.w.path
        self.started=token
        self.job=Job(lambda:repair.diagnose(db,token[0]),self.finish)
    def buttons(self):
        w=self.w;info=self.info or {}
        if self.running:text='正在提交';sym='clock-3'
        elif info.get('follow'):text='查看复测';sym='arrow-right'
        elif info.get('plan'):text='确认修复并复测';sym='workflow'
        elif not self.info:text='正在定位';sym='clock-3'
        else:text='重新执行';sym='rotate-cw'
        w.primary.setText('  '+text);w.primary.setAccessibleName(text);w.primary.setIcon(icon(sym,PAPER,17))
        w.primary.setEnabled(self.info is not None and not self.running)
        w.tab.setTabText(0,'失败诊断')
        w.primary.setToolTip('仅修改授权工作副本，测试通过后保存' if info.get('plan') else text)
    def finish(self):
        job=self.job;self.job=None;w=self.w
        if not w.watch:return
        if self.running:
            self.running=False
            if job.failure:
                self.info=None;self.token=None
                w.notice(job.failure);w.refresh();self.update()
            else:
                w.reset(job.result);w.notice('已提交修复并复测  ·  '+job.result)
            return
        if not self.active:return
        if self.started!=self.token:self.start(self.token);return
        self.info=job.result if not job.failure else {'why':job.failure}
        self.buttons();w.render()
    def act(self):
        if not self.active:return False
        if self.job or not self.info:return True
        if self.info.get('follow'):
            self.w.reset(self.info['follow']);return True
        p=self.info.get('plan')
        if not p:return False
        self.running=True;self.buttons()
        db=self.w.path
        self.job=Job(lambda:repair.apply(db,p),self.finish)
        return True
