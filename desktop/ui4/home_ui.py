# SPDX-License-Identifier: GPL-3.0-only
"""First-run actions and a separate, read-only history browser."""
import sqlite3
import json
from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton, QListWidget,
                             QPlainTextEdit, QLineEdit, QMessageBox, QGridLayout)
import local_history as history
import connections
import peers


def button(text, action):
    btn = QPushButton(text)
    btn.clicked.connect(lambda _: action())
    btn.setMinimumHeight(35)
    btn.setAutoDefault(False)
    return btn


class Archive(QDialog):
    def __init__(self, board):
        super().__init__(board)
        self.board = board
        self.home = board.path.parent.parent
        self.setWindowTitle("本机历史 · 只读浏览")
        self.resize(690, 545)
        self.sources = connections.sources(self.home)
        self.sources["本机归档"] = self.home/"history.sqlite3", "imports"
        box = QVBoxLayout(self)
        self.source = QComboBox()
        self.source.addItems(self.sources.keys())
        self.search = QLineEdit()
        self.search.setPlaceholderText("按编号或标题搜索，按回车确认")
        self.list = QListWidget()
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        for widget in (self.source,self.search,self.status,self.list,self.detail):
            box.addWidget(widget)
        row = QHBoxLayout()
        box.addLayout(row)
        self.copy = button("预览后归档所选记录", self.archive)
        self.jump = button("打开共享任务", self.open_task)
        for btn in (button("上一页",lambda:self.load(-50)),button("下一页",lambda:self.load(50)),
                    self.copy,self.jump,button("导出选中",self.export),button("关闭",self.accept)):
            row.addWidget(btn)
        self.list.currentRowChanged.connect(self.show_row)
        self.search.returnPressed.connect(self.load)
        self.source.currentIndexChanged.connect(lambda _: self.load())
        self.load()

    def load(self, delta=0):
        self.offset = max(0,self.offset+delta) if delta else 0
        self.list.clear()
        self.detail.clear()
        file, table = self.sources[self.source.currentText()]
        self.copy.setVisible(self.source.currentIndex() in (1,2))
        self.jump.setVisible(self.source.currentIndex()==0)
        try:
            self.rows = history.rows(file, table, self.offset, self.search.text())
            self.status.setText(f"{file} · 第 {1+self.offset//50} 页 · 本页 {len(self.rows)} 条")
            self.list.addItems([r["id"]+"   "+r["title"] for r in self.rows])
            self.list.setCurrentRow(0)
        except (ValueError, OSError, sqlite3.Error):
            self.status.setText("无法只读打开，请检查来源和版本。")

    def show_row(self, i):
        if i>=0:
            self.detail.setPlainText(json.dumps(self.rows[i], ensure_ascii=False, indent=2))

    def open_task(self):
        if self.list.currentRow()>=0:
            self.board.reset(self.rows[self.list.currentRow()]["id"])
            self.accept()

    def export(self):
        from PyQt5.QtWidgets import QFileDialog
        from panels import ask
        import recovery
        i=self.list.currentRow()
        if i<0 or self.source.currentIndex()==3:
            self.status.setText("请选择原始来源的记录。")
            return
        try:
            data=recovery.portable(self.source.currentText(),self.rows[i])
            text=json.dumps(data,ensure_ascii=False,indent=2)
            if ask(self,"请核对是否含私人信息",text,"仅导出以上字段"):
                name=QFileDialog.getSaveFileName(self,"导出历史","record.json","JSON (*.json)")[0]
                if name:
                    recovery.replace(recovery.safe(recovery.Path(name)),text.encode())
        except (ValueError,OSError):
            self.status.setText("无法导出，请核对内容长度、敏感信息和路径。")

    def archive(self):
        i = self.list.currentRow()
        if i < 0:
            return
        if QMessageBox.question(self,"保存本机只读副本","仅保存上方预览字段。不会派单、共享或迁移权限。") == QMessageBox.Yes:
            try:
                ident = history.local_copy(self.home, self.source.currentText(), self.rows[i])
                self.status.setText("已归档 · "+ident)
            except (OSError, ValueError, sqlite3.Error):
                self.status.setText("归档失败，请检查磁盘和文件权限。")


class Home(QDialog):
    def __init__(self, board):
        super().__init__(board)
        self.board = board
        self.setWindowTitle("工作台首页")
        self.resize(523, 434)
        self.setStyleSheet("""QDialog{background:#f6f7fb;color:#202941}
            QPushButton{background:white;border:1px solid #dce1eb;border-radius:7px;padding:7px;color:#232c45}
            QPushButton:hover,QPushButton:focus{background:#eeedff;border-color:#8175da}
            QPushButton#start{background:#594bd6;color:white}""")
        box = QVBoxLayout(self)
        box.setContentsMargins(22,20,22,20)
        box.setSpacing(11)
        page = board.api("task_list", view="all", limit=1)
        heading = QLabel("继续工作" if page["total"] else "开始第一项工作")
        heading.setStyleSheet("font-size:22px;font-weight:600;color:#202941")
        box.addWidget(heading)
        hint = QLabel("本机核对两批编号，生成一条待你验收的示例任务。无需登录或调用模型。")
        hint.setWordWrap(True)
        box.addWidget(hint)
        self.demo = button("离线体验 · 核对两批资料", self.run_demo)
        self.demo.setObjectName("start")
        box.addWidget(self.demo)
        grid = QGridLayout()
        box.addLayout(grid)
        counts = page.get("counts", {})
        actions = [("继续上次项目",self.resume),("连接已安装工具",self.connect),
                   ("待我验收 · "+str(counts.get("review",0)),lambda:self.show_list("review")),
                   ("需要处理 · "+str(counts.get("mine",0)),lambda:self.show_list("mine")),
                   ("本机历史与导入", self.archive),("进入任务列表",self.accept)]
        for i,(text,fn) in enumerate(actions):
            grid.addWidget(button(text,fn),i//2,i%2)
        self.template = QComboBox()
        self.template.addItems(["空白任务",*history.TEMPLATES])
        self.template.setMinimumHeight(32)
        box.addWidget(self.template)
        box.addWidget(button("新建工作 · 可直接使用收件箱",self.create))
        try:
            found = json.loads((board.path.parent.parent/"registration/status.json").read_text("utf8"))
        except (OSError, ValueError):
            found = {}
        active = [k for k in peers.ENDS if peers.available(k,peers.CLIENTS)]
        ready = [k for k in active if k in peers.BUILTINS and
                 any(found.get(p)=="ready" for p in (("desktop","acp") if k=="dsh" else (k,)))]
        other = [peers.CLIENTS.get(k,{}).get("label",k) for k in active if k not in peers.BUILTINS]
        self.tip = QLabel("上次安装已配置 · "+("、".join(ready) or "暂无记录")+
                          ("    其他已登记 · "+"、".join(other) if other else "")+"    会话请在连接管理中核对")
        self.tip.setWordWrap(True)
        box.addWidget(self.tip)

    def resume(self):
        self.accept()
        self.board.overview()

    def show_list(self, view):
        self.accept()
        self.board.reset()
        self.board.change("state",view)

    def archive(self):
        self.accept()
        Archive(self.board).exec_()

    def connect(self):
        self.accept()
        self.board.connections()

    def create(self):
        self.accept()
        self.board.create()
        name = self.template.currentText()
        if name in history.TEMPLATES:
            goal,criteria = history.TEMPLATES[name]
            form = self.board.dispatchDialog
            form.subject.setText(name)
            form.goal.setPlainText(goal)
            form.criteria.setText(criteria)

    def run_demo(self):
        try:
            key = history.offline(self.board.path)
            self.accept()
            self.board.reset(key)
            self.board.notice("已返回 · 点击验收，核对五条唯一记录和重复的 P03")
        except (ValueError, OSError, sqlite3.Error):
            self.tip.setText("无法创建示例，请检查收件箱、可用身份及存储状态。")
