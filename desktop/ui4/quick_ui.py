# SPDX-License-Identifier: GPL-3.0-only
"""The ordinary start page lives in the board window. No model runs on this page."""
import json
from pathlib import Path
import sqlite3
import uuid

from PyQt5.QtCore import Qt, QTimer, QSaveFile, QIODevice
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QLabel, QPlainTextEdit,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget, QInputDialog)
import center as m
import lists
import peers
from desk_ui import ACCENT, MUTED, GREEN, INK, PAPER, LINE, box, add, button, txt, glyph, font, line
from view import ACTOR, compact, clip
from panels import Choice


class Input(QPlainTextEdit):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setPlaceholderText("写下你要做的事，或粘贴两列编号在本机去重")
        self.setAccessibleName("任务要求或两列编号")
        self.setFont(font(16))
        self.setStyleSheet("background:white;border:0;color:#202740;padding:4px")
        self.setFixedHeight(105)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() == Qt.ControlModifier:
            if not event.isAutoRepeat():
                self.page.go.click()
        else:
            super().keyPressEvent(event)

    def insertFromMimeData(self, data):
        if data.hasUrls():
            self.page.drop(data)
        else:
            super().insertFromMimeData(data)


class Start(QWidget):
    def __init__(self, board):
        super().__init__()
        self.board = board
        self.setAcceptDrops(True)
        self.setObjectName("Start")
        self.setStyleSheet("""#Start{background:#f7f8fc}
          QComboBox{background:white;color:#384057;border:1px solid #dce0eb;border-radius:7px;padding:6px 8px}
          QComboBox::drop-down{width:25px;border:none} QComboBox::down-arrow{image:none}
          QComboBox:focus{border-color:#7769e6}""")
        self.draft = board.path.with_name(board.path.name + ".draft.json")
        self.nonce = uuid.uuid4().hex
        self.files = []
        self.output = ""
        self.last = ""
        self.busy = False
        self.flush = QTimer(self)
        self.flush.setSingleShot(True)
        self.flush.timeout.connect(self.persist)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        mark = QLabel()
        mark.setPixmap(QIcon(str(Path(__file__).with_name("mark.svg"))).pixmap(30, 30))
        self.more = button("更多", "chevron-down", self.menu, "ghost")
        head = add(box("h", (24, 0, 20, 0), 10, PAPER), mark, txt("协作工作台", 18, 700), None,
                   button("任务列表", "layers-3", board.task_board, "ghost"), self.more)
        head.setFixedHeight(62)
        outer.addWidget(head)
        outer.addWidget(line())
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea{background:transparent}")
        outer.addWidget(self.scroll)
        stage = box("v", (18, 30, 18, 30))
        stage.setObjectName("sheet")
        stage.setStyleSheet("#sheet{background:#f7f8fc}")
        self.scroll.setWidget(stage)
        body = box("v", 0, 15)
        body.setMaximumWidth(822)
        body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        stage.layout().addWidget(body)
        stage.layout().setAlignment(body, Qt.AlignHCenter)
        stage.layout().addStretch(1)
        self.heading = txt("今天想完成什么？", 27, 700)
        self.editor = Input(self)
        self.mode = Choice()
        self.mode.setAccessibleName("处理方式")
        self.mode.setMinimumWidth(109)
        self.mode.setMaximumWidth(150)
        self.mode.addItem("本机去重", "unique")
        self.mode.addItem("手动派单", "manual")
        self.mode.setCurrentIndex(1)
        self.peer = Choice()
        self.peer.setAccessibleName("接收端")
        self.peer.setMaximumWidth(138)
        self.peer.setMinimumWidth(95)
        self.project = Choice()
        self.project.setAccessibleName("项目")
        self.project.setMaximumWidth(174)
        self.project.setMinimumWidth(108)
        self.attach = button("添加文件", "plus", self.choose, "ghost", "选择一至两个本机编号表")
        self.clear = button("移除文件", "x", self.clear_files, "ghost")
        self.file_label = clip(txt("", 13, 400, MUTED))
        self.files_row = add(box("h", 0, 6), (self.file_label, 1), self.clear)
        self.go = button("派单", "arrow-right", self.submit, "primary", "Ctrl+Enter", 40)
        self.toolbar = add(box("h", 0, 8), self.attach, None, self.mode, self.peer, self.go)
        self.frame = add(box("v", (15, 10, 15, 14), 6, PAPER, 16, "#c9c8ee"),
                         self.editor, self.files_row, line(), self.toolbar)
        self.tip = txt("", 13, 400, MUTED, True)
        self.issue = txt("", 13, 500, "#b74130", True)
        self.issue.hide()
        self.summary = txt("", 16, 600, GREEN, True)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setStyleSheet("border:none;background:#f7f8fc;padding:6px")
        self.detail.setFixedHeight(165)
        self.results = add(box("v", 16, 9, PAPER, 12, LINE), self.summary, self.detail,
            add(box("h", 0, 8), button("复制清单", "copy", self.copy),
                button("另存为", "file-text", self.save), None, button("收起", None, self.hide_output, "ghost")))
        self.results.hide()
        self.items = box("v", 0, 9)
        add(body, add(box("h", 0, 8), self.heading, None, self.project), self.frame, self.tip,
            self.issue, self.results, self.items)
        self.body = body
        self.drafts = {}
        self.load()
        self.active = self.project.currentData()
        original = self.nonce
        self.editor.textChanged.connect(self.edited)
        self.mode.currentIndexChanged.connect(self.changed)
        self.project.currentIndexChanged.connect(self.switch)
        self.peer.currentIndexChanged.connect(self.changed)
        self.changed()
        self.nonce = original

    def resizeEvent(self, event):
        self.body.setFixedWidth(max(350, min(822, self.width()-60)))
        narrow = self.width() < 690
        self.attach.setText("" if narrow else "  添加文件")
        self.attach.setFixedWidth(38 if narrow else 108)
        self.toolbar.layout().setSpacing(4 if narrow else 8)
        self.editor.setFixedHeight(80 if self.height() < 635 else 105)
        super().resizeEvent(event)

    def load(self):
        self.project.clear()
        for k, row in self.board.projects.items():
            self.project.addItem(row["title"][:32], k)
        self.project.setCurrentIndex(self.project.findData("inbox"))
        with m.connect(self.board.path) as c:
            rows = peers.registry(c)
        for key in m.ENDS:
            if peers.available(key, rows):
                self.peer.addItem(ACTOR[key], key)
        if not self.draft.is_file():
            return
        try:
            d = json.loads(self.draft.read_text("utf8"))
            self.drafts = d.get("drafts", {})
            self.last = str(d.get("last", ""))
            self.project.setCurrentIndex(self.project.findData(d["project"]))
            self.peer.setCurrentIndex(self.peer.findData(d["peer"]))
            self.mode.setCurrentIndex(self.mode.findData(d["mode"]))
            self.editor.setPlainText(d["text"])
            self.nonce = d["nonce"]
            if d.get("had_files"):
                self.error("附件不随草稿重开，请重新选择文件。")
        except (OSError, TypeError, ValueError, KeyError, AttributeError):
            self.error("上次草稿暂时无法恢复，请检查本机草稿文件。")

    def persist(self):
        self.flush.stop()
        d = dict(project=self.project.currentData(), peer=self.peer.currentData(), mode=self.mode.currentData(),
                 last=self.last, drafts=self.drafts, text=self.editor.toPlainText(), nonce=self.nonce, had_files=bool(self.files))
        data = json.dumps(d, ensure_ascii=False).encode()
        f = QSaveFile(str(self.draft))
        if not f.open(QIODevice.WriteOnly) or f.write(data) != len(data) or not f.commit():
            self.error("本机草稿保存失败，请检查磁盘空间。可清空输入后退出。")
            return not d["text"]
        return True

    def activate(self):
        self.recent()
        self.editor.setFocus()
        self.scroll.verticalScrollBar().setValue(0)

    def menu(self):
        b = self.board
        entries = [("完整任务表单", self.advanced), ("连接管理", b.connections),
                   ("项目工作台", b.studio), ("多步工作流", b.workflow), ("成果与来源", b.evidence),
                   ("项目权限", b.permissions), ("运行设置", b.settings), ("更新与恢复", b.recovery),
                   ("帮助、模板与历史导入", b.guide)]
        b.main_menu(self.more, [(name, fn, None) for name, fn in entries])

    def advanced(self):
        self.board.create()
        d = self.board.dispatchDialog
        d.project.setCurrentText(self.project.currentData() or "")
        if self.peer.currentData() in m.ENDS:
            d.to.setCurrentIndex(m.ENDS.index(self.peer.currentData()))
        if not self.files and self.mode.currentData()=="manual":
            d.goal.setPlainText(self.editor.toPlainText())

    def switch(self):
        if self.active:
            self.drafts[self.active] = self.editor.toPlainText()
        self.active = self.project.currentData()
        self.clear_files()
        self.editor.setPlainText(self.drafts.pop(self.active, ""))
        self.changed()

    def error(self, text):
        self.issue.setText(text)
        self.issue.show()

    def hide_output(self):
        self.results.hide()
        self.output = ""

    def edited(self):
        s = self.editor.toPlainText()
        if not self.files and "\t" in s and "\n" in s:
            self.mode.setCurrentIndex(self.mode.findData("unique"))
        self.changed()

    def changed(self):
        self.issue.hide()
        self.hide_output()
        self.nonce = uuid.uuid4().hex
        self.flush.start(380)
        local = self.mode.currentData() == "unique"
        self.files_row.setVisible(bool(self.files))
        self.peer.setVisible(not local)
        self.mode.setEnabled(not self.files)
        target = self.peer.currentText()
        self.go.setText("  开始去重" if local else ("  发到 " + target[:10] + " 待接单" if target else "  请选择接收端"))
        self.go.setAccessibleName(self.go.text().strip())
        self.go.setEnabled(bool(self.files or self.editor.toPlainText().strip()) and
                           (local or bool(self.peer.currentData() and self.project.currentData())))
        self.tip.setText("只在本机核对编号，保留原顺序。两列用 Tab 或空行分开。" if local else
                         "等待接收端人工接手，不启动模型。按 Ctrl+Enter 提交。")

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.drop(event.mimeData())
        event.acceptProposedAction()

    def drop(self, data):
        self.attach_files([Path(u.toLocalFile()) for u in data.urls()])

    def choose(self):
        files, _ = QFileDialog.getOpenFileNames(self, "选择编号表", "", "文本和表格 (*.txt *.csv *.tsv)")
        if files:
            self.attach_files(list(map(Path, files)))

    def attach_files(self, files):
        try:
            if self.editor.toPlainText().strip():
                raise ValueError("已有输入，请先保留或清空内容，再添加编号表。")
            data = list(self.files)
            if not 1 <= len(data)+len(files) <= 2:
                raise ValueError("最多比较两个文件，请先移除旧文件")
            for p in files:
                if not p.is_absolute() or p.drive.startswith("\\") or p.resolve() in [r[0] for r in data]:
                    raise ValueError("请选择不同的本机文件")
                text, digest = lists.read_file(p)
                rows = lists.table(text, p.suffix.lower()==".csv")
                headers = [s for s in rows[0][1] if s.lower() in lists.HEADERS]
                preview = "标题列 " + headers[0] if len(headers)==1 and p.suffix.lower()!=".txt" else rows[0][1][0][:18]
                data.append((p.resolve(), digest, len(rows), preview))
            self.files = data
            names = [f"{'AB'[i]} · {r[0].name}  {r[2]} 行  {r[3]}" for i,r in enumerate(data)]
            self.file_label.setText("     ".join(names))
            self.file_label.setToolTip("\n".join(str(r[0]) for r in data))
            self.editor.setReadOnly(True)
            self.editor.setPlaceholderText("已选择本机列表，点击下方按钮查看结果")
            self.mode.setCurrentIndex(self.mode.findData("unique"))
            self.changed()
        except (OSError, ValueError) as exc:
            self.error(str(exc))

    def clear_files(self):
        self.files.clear()
        self.editor.setReadOnly(False)
        self.editor.setPlaceholderText("写下你要做的事，或粘贴两列编号在本机去重")
        self.changed()

    def batches(self):
        if not self.files:
            text = self.editor.toPlainText()
            if "\t" in text:
                rows = lists.table(text)
                if len(rows[0][1]) != 2:
                    raise ValueError("请粘贴两列编号，或用空行分隔两批")
                return [lists.column(rows, i) for i in (0, 1)]
            return [lists.column(lists.table(t)) for t in text.strip().split("\n\n") if t.strip()]
        batches = []
        for path, previous, _, _ in self.files:
            text, current = lists.read_file(path)
            if previous != current:
                raise ValueError("文件已经变化，请移除后重新添加")
            rows = lists.table(text, path.suffix.lower()==".csv")
            first = rows[0][1]
            ids = [i for i, label in enumerate(first) if label.lower() in lists.HEADERS]
            index, skip = 0, False
            if len(ids)==1 and path.suffix.lower() in (".tsv",".csv"):
                index, skip = ids[0], True
            elif len(first)>1:
                choices = [f"第 {i+1} 列 · {s[:35]} · " + ("首行为标题" if head else "保留首行")
                           for i,s in enumerate(first) for head in (False, True)]
                choice, ok = QInputDialog.getItem(self, path.name, "选择编号列和首行处理方式", choices,
                                                   2*ids[0]+1 if ids else 0, False)
                if not ok:
                    return
                index, skip = divmod(choices.index(choice), 2)
            batches.append(lists.column(rows, index, skip))
        return batches

    def copy(self):
        QApplication.clipboard().setText(self.output)
        self.board.notice("已复制清单")

    def save(self):
        name, _ = QFileDialog.getSaveFileName(self, "另存清单", "去重清单.txt", "纯文本 (*.txt)")
        if name:
            try:
                with open(name, "x", encoding="utf-8-sig") as f:
                    f.write(self.output)
                self.board.notice("清单已保存")
            except FileExistsError:
                self.error("文件已存在，请另取文件名。")
            except OSError as exc:
                self.error(str(exc))

    def submit(self):
        if self.busy or not self.go.isEnabled():
            return
        self.busy = True
        try:
            self.issue.hide()
            if self.mode.currentData()=="unique":
                batches = self.batches()
                if not batches:
                    return
                seen = lists.combine(batches)
                title, report = lists.report(seen)
                self.summary.setText(title)
                self.detail.setPlainText(report)
                self.output = "\n".join(seen)
                self.results.show()
                self.scroll.ensureWidgetVisible(self.results)
                return
            key = self.project.currentData()
            goal = self.editor.toPlainText().strip()
            project = self.board.api("project_get", project=key)
            if len(goal)>2400 or project.get("archived"):
                raise ValueError("请确认项目可用，并将要求控制在 2400 字以内")
            if not self.persist():
                return
            result = self.board.api("task_create", to=self.peer.currentData(), mode="manual", goal=goal,
                                    project=key, rev=project["rev"], title=goal.splitlines()[0][:40],
                                    criteria="返回具体结果、核验依据和未验证项。", request_id=self.nonce)
            self.editor.clear()
            self.open_task(result["task"]["id"])
            self.board.notice("等待手动接单，未启动模型")
        except (OSError, ValueError, sqlite3.Error, m.Fault) as exc:
            self.error(str(exc))
        finally:
            self.busy = False

    def open_task(self, key):
        self.last = key
        self.persist()
        self.board.reset(key)
        self.board.deep = True
        self.board.adapt()

    def recent(self):
        lay = self.items.layout()
        while lay.count():
            item = lay.takeAt(0).widget()
            if item:
                item.hide()
                item.deleteLater()
        latest = self.board.watch.execute("""SELECT t.id FROM tasks t JOIN projects p USING(project)
            WHERE p.archived=0 ORDER BY t.id=? DESC,t.updated DESC,t.rowid DESC LIMIT 1""", (self.last,)).fetchone()
        if not latest:
            add(self.items, txt("从这里开始", 14, 600),
                add(box("h", 0, 8), button("核对两批编号", "layers-3", self.example),
                    button("连接客户端", "cpu", self.board.connections), None))
            return
        groups = [("继续上次", [self.board.api("task_get", id=latest[0])["task"]]),
                  ("等你决定", self.board.api("task_list", view="review", limit=3)["tasks"]),
                  ("最近完成", self.board.api("task_list", view="done", limit=3)["tasks"])]
        shown = set()
        for title, rows in groups:
            rows = [r for r in rows if r["id"] not in shown]
            if not rows:
                continue
            add(self.items, txt(title, 14, 600))
            for row in rows:
                shown.add(row["id"])
                label = ACTOR.get(row["owner"],row["owner"])
                text = row["title"].replace("&","&&")
                status = row.get("label", {"running":"进行中","queued":"待接单","done":"已返回"}.get(row["state"],"查看"))
                b = button("", None, lambda key=row["id"]:self.open_task(key), "soft", text, 48)
                b.setMinimumWidth(0)
                b.setMaximumWidth(16777215)
                b.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
                b.setText(b.fontMetrics().elidedText(text, Qt.ElideRight, max(130,self.width()-328)))
                contents = add(box("h", (14,0,14,0), 9, PAPER, 10, LINE), glyph(row["owner"]), (b,1),
                               txt(label[:12], 13, 400, MUTED), txt(status,13,500,ACCENT), txt(compact(row["updated"]),12,400,MUTED))
                b.setStyleSheet("QPushButton{border:none;text-align:left;background:white;color:#222842} QPushButton:hover,QPushButton:focus{color:#5549d1}")
                add(self.items, contents)

    def example(self):
        if not self.editor.toPlainText() and not self.files:
            self.editor.setPlainText("P01\tP03\nP02\tP04\nP03\tP05")
        self.mode.setCurrentIndex(self.mode.findData("unique"))
        self.editor.setFocus()
