# SPDX-License-Identifier: GPL-3.0-only
import json
import os
from pathlib import Path
import subprocess
import sys
from PyQt5.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QPlainTextEdit,QFileDialog,
                             QLineEdit,QLabel)
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtCore import QUrl
from home_ui import button
from panels import ask
import recovery as api
import center as m


class Recovery(QDialog):
    def __init__(self,board):
        super().__init__(board)
        self.home=board.path.parent.parent
        self.setWindowTitle("更新与恢复 · v"+m.VERSION)
        self.resize(690,510)
        box=QVBoxLayout(self)
        intro=QLabel("先备份，试迁移成功后再安装。退出工作台和所有客户端后双击已核验的安装包。还原时先保留新数据，恢复副本默认暂停自动接单，工程权限需重新授权。")
        intro.setWordWrap(True)
        box.addWidget(intro)
        self.log=QPlainTextEdit()
        self.log.setReadOnly(True)
        box.addWidget(self.log)
        self.digest=QLineEdit()
        self.digest.setPlaceholderText("离线时粘贴独立取得的 SHA-256，或点击检查版本")
        box.addWidget(self.digest)
        for row in [[("健康与空间",self.info),("备份与试迁移",self.backup),("恢复到副本",self.restore)],
                    [("检查稳定版",self.latest),("前往发布页",self.open_release),("验包并备份",self.verify)],
                    [("导出脱敏诊断",self.diagnose),("导入换机历史",self.import_one),("关闭",self.accept)]]:
            line=QHBoxLayout()
            for text,fn in row:
                line.addWidget(button(text,lambda fn=fn:self.safe(fn)))
            box.addLayout(line)
        self.safe(self.info)

    def safe(self,fn):
        try:
            fn()
        except Exception as exc:
            self.log.setPlainText(str(exc) if type(exc) is ValueError else
                "操作未完成 · "+type(exc).__name__+"。检查锁定、空间、文件版本和连接，未切换工作目录。")

    def info(self):
        stats=api.diagnostics(self.home)
        with m.connect(self.home/api.DATABASES[0]) as c:
            pending=c.execute("SELECT count(*) FROM deliveries WHERE status IN ('running','waiting')").fetchone()[0]
        lines=[f"当前 v{m.VERSION} · Windows x64 · 数据库 v{stats['schema']} · 可用 {stats['free_mib']} MiB",
               f"在途自动任务 {pending} · 同安装目录其他进程 {api.processes()}",
               "快照目录 "+str(self.home/"backups"),"原程序回退时使用对应旧版及其升级前快照。"]
        for key,path in api.local_profiles(self.home).items():
            lines.append(key+" · "+("找到" if path.is_file() else "未发现")+" · "+str(path))
        self.log.setPlainText("\n".join([*lines,"",*api.connections.history(self.home)]))

    def backup(self):
        if not ask(self,"保存仅供本机恢复的快照","快照含任务、配置文件和可能的凭据。仅保存在个人备份目录，不要发送给他人。","保存快照"):
            return
        dest=api.snapshot(self.home,api.local_profiles(self.home))
        self.log.setPlainText("已校验数据与清单，试迁移通过\n"+str(dest))
        return dest

    def restore(self):
        name=QFileDialog.getExistingDirectory(self,"选择本机快照",str(self.home/"backups"))
        if not name:
            return
        folder=Path(name)
        data=api.validate(folder)
        changed=[key for key,path in data.get("profiles",{}).items()
                 if not Path(path).is_file() or api.storage.digest(Path(path))!=data["files"][key]]
        if not ask(self,"恢复至新目录",f"快照 v{data['version']} · {len(data['files'])} 个文件\n配置有差异 {changed}。先备份当前库和配置。不会替换客户端配置。","保留现状并恢复"):
            return
        target,saved=api.restore(self.home,folder,api.local_profiles(self.home))
        self.log.setPlainText(f"现状已保留在 {saved}\n恢复副本 {target}\n原程序和配置未改动。")
        if ask(self,"打开恢复副本","仅对新窗口使用恢复状态。原窗口继续使用原数据库。","打开副本"):
            subprocess.Popen([sys.executable,"-I","-B","-X","utf8",str(Path(__file__).resolve().parents[1]/"workbench.py")],
                             env=dict(os.environ,HC_HOME=str(target)))

    def latest(self):
        tag,changes,name,digest=api.latest()
        self.digest.setText(digest)
        self.log.setPlainText(f"当前 v{m.VERSION} · 最新稳定版 {tag}\n{name}\n{changes}")

    def open_release(self):
        QDesktopServices.openUrl(QUrl("https://github.com/"+api.REPO+"/releases/latest"))

    def verify(self):
        name=QFileDialog.getOpenFileName(self,"选择 Windows 安装包","","安装包 (*.exe)")[0]
        if name:
            api.verify_package(Path(name),self.digest.text().strip())
            if api.processes():
                raise ValueError("仍有旧进程，请退出客户端、工作进程后重试")
            if self.backup():
                self.log.appendPlainText("摘要匹配。未验证代码签名。请关闭程序，从已核验的原路径手动安装，之后逐端重新连接。\n"+name)

    def diagnose(self):
        name=QFileDialog.getSaveFileName(self,"导出本机计数","diagnostics.json","JSON (*.json)")[0]
        if name:
            api.replace(Path(name),json.dumps(api.diagnostics(self.home),indent=2).encode())
            self.log.setPlainText("已导出版本、库结构、状态计数及剩余空间。")

    def import_one(self):
        name=QFileDialog.getOpenFileName(self,"选择导出的单条历史","","JSON (*.json)")[0]
        if name:
            path=Path(name)
            if path.stat().st_size>150000:
                raise ValueError("文件过大")
            item=api.portable(**json.loads(path.read_text("utf8")))
            if ask(self,"导入本机归档",json.dumps(item,ensure_ascii=False,indent=2),"确认归档"):
                self.log.setPlainText("归档编号 "+api.migration_copy(self.home,**item))
