# SPDX-License-Identifier: GPL-3.0-only
import json
import subprocess
from pathlib import Path
from PyQt5.QtWidgets import (QDialog, QFormLayout, QVBoxLayout, QHBoxLayout, QLineEdit,
                             QPushButton, QComboBox, QMessageBox, QPlainTextEdit, QFileDialog)
from PyQt5.QtCore import QProcess
import center as m
import connections as api
import peers


class Manager(QDialog):
    def __init__(self, board):
        super().__init__(board)
        self.db = board.path
        self.setWindowTitle("连接管理 · 手动接入")
        self.resize(690, 575)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        self.pick, self.program = QComboBox(), QComboBox()
        self.program.setEditable(True)
        self.program.addItems(list(map(str, api.candidates())))
        self.key, self.label, self.file = QLineEdit(), QLineEdit(), QLineEdit()
        self.kind = QComboBox()
        self.kind.addItems(["OpenCode", "标准 MCP"])
        layout.addWidget(self.pick)
        form = QFormLayout()
        layout.addLayout(form)
        for title, obj in [("身份（永久）", self.key), ("显示名称", self.label), ("客户端类型", self.kind),
                           ("发现的程序 / 自选路径", self.program), ("配置文件", self.file)]:
            form.addRow(title, obj)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(135)
        for row in [[("选程序", self.choose), ("选配置", self.select), ("查看程序版本", self.version),
                     ("预览 / 刷新", self.preview)], [("保存并启用", self.save), ("停用", lambda: self.save("disabled")),
                     ("移除身份", lambda: self.save("removed")), ("测试服务", self.probe)],
                    [("备份并接入", self.attach), ("撤销接入", lambda: self.attach(True)), ("模型与执行器", self.executor), ("关闭", self.accept)]]:
            line = QHBoxLayout()
            for text, fn in row:
                btn = QPushButton(text)
                btn.setAutoDefault(False)
                btn.clicked.connect(lambda _, fn=fn: self.guard(fn))
                line.addWidget(btn)
            layout.addLayout(line)
            if len(row) == 4 and row[0][0] == "保存并启用":
                layout.addWidget(self.log, 1)
        self.pick.currentIndexChanged.connect(self.load)
        self.reload()

    def guard(self, fn):
        try:
            fn()
        except (OSError, ValueError, KeyError, TypeError, IndexError, m.sqlite3.Error, subprocess.SubprocessError) as err:
            detail = str(err) if type(err) is ValueError and str(err) else "检查路径、权限、身份或重复配置"
            self.log.setPlainText("操作未完成 · "+detail+"\n请保留备份，重新打开客户端后复测。")

    def reload(self, key=""):
        with m.connect(self.db) as c:
            self.rows = peers.registry(c)
        self.pick.blockSignals(True)
        self.pick.clear()
        self.pick.addItem("＋ 添加客户端", "")
        for k in dict.fromkeys((*m.ENDS, *self.rows)):
            row = self.rows.get(k, {})
            self.pick.addItem(f"{row.get('label', k)}  ·  {k}  ·  {row.get('state','active')}", k)
        self.pick.setCurrentIndex(max(0, self.pick.findData(key)))
        self.pick.blockSignals(False)
        self.load()

    def load(self):
        key = self.pick.currentData()
        row = self.rows.get(key, {})
        self.key.setText(key or "opencode")
        self.key.setReadOnly(bool(key))
        self.label.setText(row.get("label", key or "OpenCode"))
        self.kind.setCurrentIndex(int(bool(key) and row.get("kind") != "opencode"))
        self.kind.setEnabled(not key)
        self.file.setText(row.get("profile") or ("" if self.kind.currentIndex() else str(api.default_profile())))
        self.program.setCurrentText(row.get("program") or ("" if key in peers.BUILTINS else self.program.itemText(0)))
        self.guard(self.preview)

    def choose(self):
        path = QFileDialog.getOpenFileName(self, "选择可信程序", "", "程序 (*.exe *.cmd)")[0]
        if path:
            self.program.setCurrentText(path)

    def select(self):
        path = QFileDialog.getOpenFileName(self, "配置文件", "", "JSON (*.json *.jsonc)")[0]
        if path:
            self.file.setText(path)

    def version(self):
        exe = Path(self.program.currentText())
        if not exe.is_absolute() or not exe.is_file() or exe.suffix.lower() != ".exe":
            raise ValueError("请选可信的实际 EXE，包装脚本请在自己的终端核对")
        if QMessageBox.question(self, "运行版本查询", str(exe)+" --version") == QMessageBox.Yes:
            p = QProcess(self)
            p.finished.connect(lambda *_: self.log.setPlainText(bytes(p.readAllStandardOutput())[:180].decode(errors="replace")))
            p.start(str(exe), ["--version"])
            from PyQt5.QtCore import QTimer
            QTimer.singleShot(7000, p.kill)

    def save(self, state="active"):
        key = self.key.text()
        if not self.pick.currentData() and key in (*m.ENDS, *self.rows):
            raise ValueError("身份已存在，请在上方列表选中原身份")
        ledger=api.HOME/"registration"/("oc-"+peers.identity(key)+".json")
        if ledger.exists() and (state == "removed" or
                                Path(json.loads(api.wc.read(ledger))["path"]) != Path(self.file.text())):
            raise ValueError("变更路径或移除身份前，请先从原路径撤销接入，保留其他服务")
        with m.connect(self.db, True) as c:
            peers.register(c, key, self.label.text(), state, "manual" if self.kind.currentIndex() else "opencode",
                           self.file.text(), self.program.currentText())
        self.reload(key)
        self.log.appendPlainText("已保存。重新打开工作台和客户端以刷新列表。历史编号保持不变。")

    def preview(self):
        key = peers.identity(self.key.text())
        lines = ["手动交接 · 当前聊天会话待确认。重新打开客户端，在原项目中检查工具列表。"]
        if key in peers.BUILTINS:
            for k, path in api.wc.profiles().items():
                if (k if k in ("codex","hermes") else "dsh") == key:
                    status = "未发现"
                    if path.is_file():
                        try:
                            doc = api.wc.parse(k, api.wc.read(path).decode("utf-8-sig"))
                            want = api.wc.entry(k)
                            match = (doc["mcp_servers"][api.wc.SERVER] == want[api.wc.SERVER]
                                     if k in ("codex","hermes") else want in doc)
                            status = "已配置" if match else "入口不匹配"
                        except Exception:
                            status = "无法核实，请检查配置"
                    lines.append(f"{k} · {status} · {path}")
            lines.append("原有端请从开始菜单运行「重新连接」。")
        elif not self.kind.currentIndex():
            lines.append(json.dumps({"mcp": {api.wc.SERVER: api.entry(key)}}, ensure_ascii=False))
            self.log.setPlainText("\n".join(lines))
            path = Path(self.file.text())
            if path.is_file():
                item = api.servers(api.decode(api.wc.read(path).decode("utf-8-sig") or "{}")[1]).get(api.wc.SERVER)
                lines.append("已配置" if item == api.entry(key) else "未接入或同名冲突，请检查项目覆盖")
        else:
            lines.append(json.dumps(api.command(key), ensure_ascii=False))
        with m.connect(self.db) as c:
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='discoveries'").fetchone():
                for src, version, stamp in c.execute("SELECT source,version,stamp FROM discoveries WHERE peer=?", (key,)):
                    lines.append(f"上次工具发现 · {src} · v{version} · {stamp}（来源由客户端声明）")
        self.log.setPlainText("\n".join([*lines, "", *api.history(self.db.parent.parent)]))

    def attach(self, remove=False):
        key = self.pick.currentData()
        if not key or self.kind.currentIndex() or key in peers.BUILTINS:
            raise ValueError("请先保存并选择 OpenCode 身份")
        path = Path(self.file.text())
        if path != Path(self.rows[key]["profile"]):
            raise ValueError("配置路径变化，请先保存")
        info = ("撤销托管片段" if remove else "仅添加或更新托管服务")+"\n"+str(path)+"\n"+json.dumps(api.entry(key), ensure_ascii=False)
        if QMessageBox.question(self, "确认改动", info) == QMessageBox.Yes:
            self.log.setPlainText(api.change(key, path, remove))

    def executor(self):
        import executors
        from PyQt5.QtWidgets import QCheckBox, QSpinBox, QDialogButtonBox
        key = self.pick.currentData()
        if not key or key in peers.BUILTINS or not self.kind.currentIndex() or key == "opencode":
            raise ValueError("请先添加独立的标准 MCP 身份。原三端执行器不变，OpenCode 仅手动接入。")
        with m.connect(self.db) as c:
            cfg = executors.profile(c, key) or {}
        w = QDialog(self)
        w.setWindowTitle("本机文本执行器 · "+key)
        w.setMinimumWidth(470)
        form = QFormLayout(w)
        url = QLineEdit(cfg.get("url", "http://127.0.0.1:8000/v1/chat/completions"))
        model = QLineEdit(cfg.get("model", ""))
        account = QLineEdit(cfg.get("account", ""))
        account.setPlaceholderText("HC_MODEL_ 开头的环境变量名，可留空")
        timeout = QSpinBox()
        timeout.setRange(1, 240)
        timeout.setValue(cfg.get("timeout", 60))
        enable = QCheckBox("已确认服务可信、免费且不转发，允许本人逐单确认后调用")
        enable.setChecked(bool(cfg.get("enabled")))
        for title, field in [("服务地址", url), ("模型", model), ("凭据引用", account), ("超时（秒）", timeout)]:
            form.addRow(title, field)
        form.addRow(enable)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(w.accept)
        buttons.rejected.connect(w.reject)
        form.addRow(buttons)
        if w.exec_():
            with m.connect(self.db, True) as c:
                executors.save(c, key, model.text(), url.text(), account.text(), timeout.value(), enable.isChecked())
            self.log.setPlainText("执行器已保存。仅用于本人确认的文字任务，队列中的原请求不会改派。")

    def probe(self):
        self.log.setPlainText(api.probe(self.key.text(), self.db.parent.parent)+"\n独立探针通过，原聊天会话仍需确认。")
