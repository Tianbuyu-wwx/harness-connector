# SPDX-License-Identifier: GPL-3.0-only
"""Independent, on-demand Qt client. The CLI owns storage and task transitions."""
from datetime import datetime
from html import escape
import json
import os
from pathlib import Path
import sys
import uuid

from PyQt5.QtCore import Qt, QTimer, QProcess, QSize
from PyQt5.QtGui import QColor, QFont, QIcon, QPixmap, QKeySequence
from PyQt5.QtWidgets import (QApplication, QWidget, QHBoxLayout, QVBoxLayout, QFrame,
    QLabel, QListWidget, QListWidgetItem, QPushButton, QComboBox, QPlainTextEdit,
    QDialog, QShortcut, QMessageBox, QTextBrowser, QMenu, QLineEdit, QStackedWidget)

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "workbench"), str(ROOT / "desktop/ui4")]
from desk_ui import icon as workbench_icon

CORE = Path(os.environ.get("HC_ENTRY", ROOT / "hc.py")).absolute()
PY = Path(os.environ.get("HC_PYTHON", sys.executable))
if PY.name.lower() == "pythonw.exe":
    PY = PY.with_name("python.exe")
LOCAL = Path.home() / "AppData/Local"
HOME = Path(os.environ.get("HC_HOME", LOCAL / "HarnessConnector"))
STATES = {"queued": "排队中", "running": "运行中", "blocked": "需处理", "returned": "待验收",
          "approved": "已通过", "rejected": "已退回", "cancelled": "已取消"}
ROLES = {"code": "DSH", "research": "Hermes", "watch": "进程监测", "download": "本地下载",
         "run": "本地脚本", "demo": "本机示例"}
COLORS = {"blocked": "#ad440f", "running": "#1758ba", "approved": "#08715e",
          "returned": "#5a41bf", "rejected": "#a23a3d"}
BASE = "#53647b"
STYLE = """
QWidget{color:#182b44;font-family:'Microsoft YaHei UI','Segoe UI';font-size:14px}
QDialog, QWidget#main, QFrame#header, QFrame#paper {background:#fff}
QFrame#header{border-bottom:1px solid #e2e7ef}
QFrame#rail{background:#f5f7fb;border-right:1px solid #e2e7ef}
QPushButton,QComboBox,QLineEdit {padding:6px 12px;min-height:21px;background:white;border:1px solid #dbe2ed;border-radius:7px}
QPushButton:hover,QComboBox:hover{background:#eff1ff;color:#5033bf}
QPushButton:focus,QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus{border:1px solid #6a56dd}
QPushButton#primary{background:#5142c7;color:white;border:1px solid #5142c7;font-weight:600}
QPushButton#primary:hover{background:#4233b0}
QPushButton:disabled {color:#929bb1;background:#f1f3f8;border-color:#e4e8ef}
QComboBox::drop-down{border:none;width:22px}
QListWidget{background:transparent;border:none;outline:0}
QListWidget::item{border-radius:9px;border:1px solid transparent;padding:0 8px;margin:2px 0}
QListWidget::item:hover{background:#edf0f8}
QListWidget::item:selected{background:#eae8ff;border-color:#c8c3f4}
QPlainTextEdit{border-radius:8px;padding:8px;background:white;border:1px solid #dbe2ed}
QTextBrowser{background:white;border:0;padding:0}
QMenu,QComboBox QAbstractItemView{background:white;border:1px solid #dbe2ed;selection-background-color:#ebeaff;selection-color:#3a2c97}
QMenu::item{padding:8px 15px} QMenu::item:selected{background:#ebeaff}
"""


def frame(direction, name, pad=0, gap=10):
    w = QFrame()
    w.setObjectName(name)
    layout = (QHBoxLayout if direction == "h" else QVBoxLayout)(w)
    layout.setContentsMargins(*((pad,) * 4 if isinstance(pad, int) else pad))
    layout.setSpacing(gap)
    return w


def label(text="", size=14, color=BASE, bold=False):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setStyleSheet(f"color:{color};font-size:{size}px;font-weight:{'600' if bold else '400'};background:transparent")
    return w


def button(caption, handler, primary=False):
    w = QPushButton(caption)
    w.setObjectName("primary" if primary else "secondary")
    w.clicked.connect(lambda _: handler())
    return w


def add(w, *args):
    for obj in args:
        if isinstance(obj, tuple):
            w.layout().addWidget(*obj)
        elif obj is None:
            w.layout().addStretch(1)
        else:
            w.layout().addWidget(obj)
    return w


def icon(name):
    return workbench_icon(name, s=32) if name in ("codex", "hermes", "dsh") else QIcon()


def stamp(ts):
    return datetime.fromtimestamp(ts).strftime("%m-%d  %H:%M")


def safe(text):
    return escape(str(text)).replace("\n", "<br>")


def task_body(data):
    receipt = data.get("receipt") or {}
    html = []
    def field(title, text, color="#233950"):
        html.append(f'<p style="color:#63728a;font-size:13px;margin-top:18px">{safe(title)}</p>'
                    f'<p style="color:{color};line-height:145%;margin-top:5px">{safe(text)}</p>')
    if data.get("note"):
        field("Codex 总审", data["note"], "#006553")
    if receipt:
        field("执行结果", receipt.get("answer", "暂无正文"))
        if receipt.get("evidence") is not None:
            field("核验依据", receipt["evidence"])
        if receipt.get("format") == "unverified_text":
            field("需要核对", "只收到文字，缺少独立依据。", "#a34b1c")
        if receipt.get("log_tail"):
            field("日志末尾" if receipt.get("truncated") else "运行输出", receipt["log_tail"])
        for item in receipt.get("items", []):
            field(item["state"] + "   " + item["source"], item.get("sha256") or item.get("reason"))
    field("执行记录", "\n".join(stamp(e["stamp"]) + "     " + e["message"] for e in data["events"]))
    if receipt.get("model_requested"):
        field("模型请求", receipt["model_requested"] + "    ·    实际模型与用量未回报")
    if data.get("meter"):
        x = data["meter"]["windows"]
        field("接单时已用额度", "    ".join(f"{key} {x[n]['used_pct']}%" for key, n in
                                         (("5 小时", "rolling"), ("本周", "weekly"), ("本月", "monthly"))))
    return "".join(html)


class Board(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("main")
        self.setStyleSheet(STYLE)
        self.setWindowTitle("Codex 任务台")
        self.setWindowIcon(icon("codex"))
        self.resize(1080, 724)
        self.setMinimumSize(532, 474)
        self.rows, self.current, self.jobs = [], None, {}
        self.actions = []
        self.selected = None
        self.detail = False
        self.cursor = None
        self.pages = []
        self.db_stamp = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.brand = label("Codex 任务台", 19, "#192d46", True)
        logo = label("◈", 25, "#5545c7")
        if not icon("codex").isNull():
            logo.setPixmap(icon("codex").pixmap(29, 29))
        self.avail = label("", 13)
        self.mode = "auto"
        self.probe = button("接单与额度", self.meters)
        self.reload = button("刷新", self.refresh)
        self.compose = button("＋  新任务", self.new, True)
        root.addWidget(add(frame("h", "header", (20, 14, 20, 14)), logo, self.brand, None,
                           self.avail, self.probe, self.reload, self.compose))
        self.message = label("", 13, "#4a389f")
        self.message.setContentsMargins(18, 8, 18, 8)
        self.message.setWordWrap(True)
        self.message.hide()
        root.addWidget(self.message)
        self.container = frame("h", "body", gap=0)
        root.addWidget(self.container, 1)
        self.filters = QComboBox()
        self.filters.addItems(["全部任务  ▾", "进行中  ▾", "待验收  ▾", "需处理  ▾", "已结束  ▾"])
        self.filters.setAccessibleName("按状态筛选本页任务")
        self.filters.currentIndexChanged.connect(self.populate)
        self.count = label("", 12)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("搜索本页任务、执行端或编号")
        self.search.textChanged.connect(self.populate)
        self.listing = QListWidget()
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.listing.currentRowChanged.connect(self.select)
        self.listing.itemClicked.connect(lambda _: self.open_item())
        self.listing.itemActivated.connect(lambda _: self.open_item())
        self.prev = button("上一页", self.previous)
        self.next = button("下一页", self.more)
        self.pager = add(frame("h", "pages"), self.prev, None, self.next)
        self.rail = add(frame("v", "rail", (15, 18, 15, 14), 12),
                        add(frame("h", "filters"), self.filters, None, self.count),
                        self.search, (self.listing, 1), self.pager)
        self.back = button("‹  返回列表", self.close_item)
        self.owner = label("", 13, BASE, True)
        self.state = label("", 13)
        self.idtag = label("", 12)
        self.title = label("", 21, "#182942", True)
        self.title.setWordWrap(True)
        self.title.setMaximumHeight(85)
        self.title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body = QTextBrowser()
        self.body.setOpenLinks(False)
        self.body.setAccessibleName("回执与任务进度")
        self.copy_id = button("复制编号", self.copy)
        self.cancel = button("取消任务", self.request_cancel)
        self.output = button("打开下载目录", self.artifacts)
        self.action = button("复制验收指令", self.copy_review, True)
        self.task = add(frame("v", "task", (26, 22, 26, 20), 14),
                        add(frame("h", "meta"), self.back, self.owner, self.state, None, self.idtag),
                        self.title, (self.body, 1), add(frame("h", "buttons"), self.copy_id, None, self.output, self.cancel, self.action))
        self.empty_title = label("从 Codex 发出第一单", 22, "#192d46", True)
        self.empty_hint = label("在对话里描述目标，执行进度与总审结果会显示在这里。")
        self.empty_hint.setWordWrap(True)
        self.demo = button("运行离线示例", self.example, True)
        empty = add(frame("v", "empty", 26, 12), None, self.empty_title, self.empty_hint,
                    add(frame("h", "demo"), self.demo, None), None)
        self.paper = QStackedWidget()
        self.paper.addWidget(empty)
        self.paper.addWidget(self.task)
        add(self.container, self.rail, (self.paper, 1))
        self.timer = QTimer(self)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.new)
        QShortcut(QKeySequence("Esc"), self, activated=self.close_item)
        QTimer.singleShot(0, self.refresh)

    def notice(self, msg):
        self.message.setText(msg)
        self.message.setVisible(bool(msg))

    def request(self, op, args, fn, key=None):
        key = key or op
        if key in self.jobs:
            return
        p = QProcess(self)
        self.jobs[key] = p
        def done(*_):
            if self.jobs.pop(key, None) is None:
                return
            try:
                reply = json.loads(bytes(p.readAllStandardOutput()).decode("utf-8"))
                if reply.get("error"):
                    self.notice(reply["error"])
                else:
                    fn(reply)
            except (ValueError, OSError):
                self.notice("连接失败，请检查本机核心与 Python 路径。")
            p.deleteLater()
        p.finished.connect(done)
        p.errorOccurred.connect(lambda e: done() if e == QProcess.FailedToStart else None)
        p.start(str(PY), ["-I", "-B", "-X", "utf8", str(CORE), op, "-"])
        p.write(json.dumps(args).encode("utf-8"))
        p.closeWriteChannel()

    def tick(self):
        self.timer.setInterval(6000 if self.isMinimized() else 1500)
        marks = []
        for name in ("queue.sqlite3", "queue.sqlite3-wal"):
            try:
                marks.append((HOME / name).stat().st_mtime_ns)
            except OSError:
                marks.append(0)
        if marks != self.db_stamp and not self.jobs:
            self.db_stamp = marks
            self.refresh()

    def refresh(self):
        args = {"limit": 50}
        if self.cursor:
            args["before"] = self.cursor
        self.request("connector_status", args, self.render)

    def render(self, data):
        self.rows = data["tasks"]
        self.actions = data.get("actions", [])
        self.ends = data["installed"]
        self.mode = data.get("endpoint", "auto")
        self.avail.setText("    ".join(tag + ("  已发现" if self.ends[k] else "  未检测到")
                                       for k, tag in (("hermes", "Hermes"), ("dsh", "DSH"))
                                       if self.mode in ("auto", k)) or "仅本机任务")
        self.pager.setVisible(bool(self.pages) or data.get("has_older", False))
        self.prev.setEnabled(bool(self.pages))
        self.next.setEnabled(data.get("has_older", False))
        self.populate()

    def more(self):
        if self.rows:
            self.pages.append(self.cursor)
            self.cursor = self.rows[-1]["cursor"]
            self.refresh()

    def previous(self):
        if self.pages:
            self.cursor = self.pages.pop()
            self.refresh()

    def populate(self, *_):
        self.listing.blockSignals(True)
        self.listing.clear()
        groups = (set(STATES), {"running", "queued"}, {"returned"}, {"blocked", "rejected"}, {"approved", "cancelled"})
        needle = self.search.text().strip().lower()
        pick = 0
        for row in self.rows:
            role = ROLES[row["kind"]]
            if row["state"] not in groups[self.filters.currentIndex()] or needle not in (
                    row["title"] + role + row["id"]).lower():
                continue
            item = QListWidgetItem()
            item.setData(Qt.UserRole, row["id"])
            item.setToolTip(row["title"])
            item.setSizeHint(QSize(1, 83))
            if row["id"] == self.selected:
                pick = self.listing.count()
            self.listing.addItem(item)
            title = label("", 14, "#172942", True)
            title.ensurePolished()
            title.setMinimumWidth(0)
            title.setText(title.fontMetrics().elidedText(row["title"].replace("\n", " "), Qt.ElideRight, 216))
            status = label(STATES[row["state"]], 12, COLORS.get(row["state"], BASE), True)
            mark = label()
            role_icon = icon(role.lower())
            if not role_icon.isNull():
                mark.setPixmap(role_icon.pixmap(17, 17))
            else:
                mark.hide()
            meta = add(frame("h", "row", gap=6), mark, label(role, 12), None, label(stamp(row["created"]), 12))
            card = add(frame("v", "entry", (6, 9, 6, 8), 4),
                       add(frame("h", "row"), (title, 1), status), meta)
            card.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.listing.setItemWidget(item, card)
            item.setData(Qt.AccessibleTextRole, row["title"] + " " + STATES[row["state"]])
        self.count.setText(f"{self.listing.count()} 项")
        self.listing.blockSignals(False)
        if self.listing.count():
            self.listing.setCurrentRow(pick)
        else:
            self.selected = None
            self.paper.setCurrentIndex(0)
            self.empty_title.setText("没有匹配的任务" if self.rows else "从 Codex 发出第一单")
            self.empty_hint.setText("调整搜索词或状态筛选。" if self.rows else "在对话里描述目标，执行进度与总审结果会显示在这里。")
            self.demo.setVisible(not self.rows)
            self.detail = not self.rows and not self.pages
            self.adapt()

    def select(self, i):
        if i < 0:
            return
        self.selected = self.listing.item(i).data(Qt.UserRole)
        if not self.current or self.selected != self.current["id"]:
            self.cancel.hide()
            self.output.hide()
            self.action.setEnabled(False)
            self.copy_id.setEnabled(False)
            self.body.clear()
            self.title.setText("读取中…")
            self.state.clear()
            self.owner.clear()
            self.idtag.clear()
        self.request("task_get", {"id": self.selected}, self.show_task, key=self.selected)

    def show_task(self, t):
        if t["id"] != self.selected:
            return
        self.current = t
        self.paper.setCurrentIndex(1)
        self.owner.setText(ROLES[t["kind"]])
        text = t["title"]
        width = max(360, self.paper.width() - 70)
        self.title.setText(self.title.fontMetrics().elidedText(text, Qt.ElideRight, width * 2))
        self.title.setToolTip(t["title"])
        self.idtag.setText(t["id"])
        self.state.setText(STATES[t["state"]])
        self.state.setStyleSheet("font-weight:bold;color:" + COLORS.get(t["state"], BASE))
        self.action.setEnabled(True)
        self.copy_id.setEnabled(True)
        self.body.setHtml(task_body(t))
        self.output.setVisible(t["kind"] == "download" and bool((t.get("receipt") or {}).get("items")))
        self.cancel.setVisible(t["state"] in ("running", "queued"))
        self.action.setVisible(t["state"] in ("returned", "blocked"))
        self.action.setText("复制排查指令" if t["state"] == "blocked" else "复制验收指令")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.adapt()

    def adapt(self):
        compact = self.width() < 865
        self.avail.setVisible(self.width() >= 845)
        self.back.setVisible(compact)
        self.rail.setMinimumWidth(0)
        self.rail.setVisible(not compact or not self.detail)
        self.rail.setFixedWidth(self.width() if compact else 350)
        self.paper.setVisible(not compact or self.detail)

    def open_item(self):
        self.detail = True
        self.adapt()

    def close_item(self):
        self.detail = False
        self.adapt()

    def example(self):
        self.request("dispatch", {"kind": "demo", "title": "验证派单与结果回传",
                     "request_id": "demo-" + uuid.uuid4().hex}, self.submitted)

    def submitted(self, data):
        self.cursor = None
        self.pages.clear()
        self.selected = data["id"]
        self.filters.setCurrentIndex(0)
        self.search.clear()
        self.refresh()
        self.open_item()

    def artifacts(self):
        path = HOME / "artifacts"
        if path.is_dir():
            os.startfile(path)
        else:
            self.notice("找不到本机下载目录，请核对状态目录或重新下载。")

    def copy(self):
        QApplication.clipboard().setText(self.current["id"])
        self.notice("已复制任务编号")

    def copy_review(self):
        action = "排查阻塞原因，先不要重跑" if self.current["state"] == "blocked" else "核验回执并登记总审结论"
        QApplication.clipboard().setText("请用 harness_connector 查任务 " + self.current["id"] + "，" + action + "。")
        self.notice("已复制指令，粘贴到 Codex 对话即可继续。")

    def request_cancel(self):
        if QMessageBox.question(self, "取消任务", "确认停止本地处理？已产生的用量无法撤回，外部监测对象将继续运行。",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.request("cancel", {"id": self.current["id"]}, lambda t: self.refresh())

    def meters(self):
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        menu.setObjectName("endpoints")
        for mode, text in (("auto", "自动检测两端"), ("hermes", "只用 Hermes"),
                           ("dsh", "只用 DSH"), ("local", "仅本机任务")):
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(mode == self.mode)
            action.setData(mode)
            action.triggered.connect(lambda _, m=mode: self.switch_endpoint(m))
        if any(getattr(self, "ends", {}).values()):
            menu.addSeparator()
        for end, name in (("hermes", "Hermes"), ("dsh", "DSH")):
            if getattr(self, "ends", {}).get(end):
                act = menu.addAction(icon(end), "查看 " + name + " 额度")
                act.triggered.connect(lambda _, k=end: self.read_meter(k))
        menu.popup(self.probe.mapToGlobal(self.probe.rect().bottomLeft()))

    def switch_endpoint(self, mode):
        def done(data):
            self.notice({"local": "仅运行本机任务，已关闭模型外派。",
                         "hermes": "只使用 Hermes，代码任务由 Codex 接回。",
                         "dsh": "只使用 DSH，资料任务由 Codex 接回。",
                         "auto": "已恢复自动检测，缺少一端时仍可工作。"}[data["endpoint"]])
            self.refresh()
        self.request("endpoint", {"mode": mode}, done)

    def read_meter(self, end):
        def render(data):
            m = data["quota"]
            if "windows" not in m:
                self.notice("额度不可用，暂停自动派单 · " + m["reason"])
                return
            stamp = datetime.fromisoformat(m["checked_at"]).astimezone().strftime("%H:%M")
            meters = "    ".join(f"{name}剩余 {100-m['windows'][k]['used_pct']}%" for k, name in
                                 (("rolling", "5 小时"), ("weekly", "本周"), ("monthly", "本月")))
            self.notice(end.upper() + "    " + stamp + "    " + meters +
                        ("    已暂停外派" if m["decision"] != "meter_ok" else ""))
        self.notice("正在核对接单端额度…")
        self.request("connector_status", {"meter": end, "limit": 1}, render, "quota")

    def new(self):
        self.request("connector_status", {"limit": 1}, self.compose_dialog, "new_task")

    def compose_dialog(self, data):
        self.actions = data.get("actions", [])
        win = QDialog(self)
        win.setAttribute(Qt.WA_DeleteOnClose)
        win.setWindowTitle("新建任务")
        win.resize(520, 320)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(20, 20, 20, 20)
        goal = QPlainTextEdit()
        goal.setPlaceholderText("具体目标、可用材料与验收要求")
        select = QComboBox()
        select.setAccessibleName("选择任务方式或已登记的本地配方")
        select.addItem("交给 Codex 安排")
        for row in self.actions:
            select.addItem(ROLES[row["kind"]] + "  ·  " + row["name"] + "  ·  到期 " + stamp(row["expires"]), row)
        select.addItem("运行离线示例", {"kind": "demo"})
        hint = label("", 13)
        hint.setWordWrap(True)
        lay.addWidget(label("你想完成什么？", 19, "#182942", True))
        lay.addWidget(select)
        lay.addWidget(goal)
        lay.addWidget(hint)
        def update():
            row = select.currentData()
            goal.setVisible(not row)
            win.resize(520, 225 if row else 320)
            if not row:
                hint.setText("直接在 Codex 对话里说出目标即可派单，也可以在这里起草后复制发送。")
                submit.setText("复制给 Codex")
            elif row["kind"] == "demo":
                hint.setText("用示例数据检查本机队列，不调用模型，不改动项目。")
                submit.setText("运行示例")
            else:
                hint.setText({"run": "立即在本机执行已登记的 Python 脚本，使用你的系统权限。请确认信任该脚本。",
                              "watch": "只监测登记的进程，不重复启动作业。取消监测不会停止原进程。",
                              "download": "将已批准清单中的文件下载到本机，复用校验通过的缓存。"}[row["kind"]]
                             + " 不调用模型，结果仍待 Codex 总审。")
                submit.setText("确认执行")
        def copy():
            row = select.currentData()
            if row:
                if row["kind"] == "demo":
                    self.example()
                else:
                    args = {"kind": row["kind"], "recipe": row["name"],
                            "title": ROLES[row["kind"]] + " · " + row["name"],
                            "request_id": "local-" + uuid.uuid4().hex}
                    self.request("dispatch", args, self.submitted)
                win.accept()
                return
            if not goal.toPlainText().strip():
                goal.setFocus()
                return
            QApplication.clipboard().setText("请用 harness_connector 按授权和额度安排，完成后总审。\n" +
                                              goal.toPlainText().strip())
            self.notice("已复制任务，发送到 Codex 后才会执行。")
            win.accept()
        submit = button("复制给 Codex", copy, True)
        lay.addWidget(add(frame("h", "actions"), None, button("取消", win.reject), submit))
        select.currentIndexChanged.connect(update)
        update()
        win.open()
        goal.setFocus()

    def closeEvent(self, e):
        self.timer.stop()
        for p in list(self.jobs.values()):
            p.kill()
            p.waitForFinished(1500)
        e.accept()


if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication([])
    window = Board()
    window.show()
    sys.exit(app.exec_())
