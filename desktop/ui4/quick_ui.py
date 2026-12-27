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
import intent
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
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers()==(Qt.ControlModifier|Qt.ShiftModifier):
            if not event.isAutoRepeat() and self.page.plan and self.page.plan[0]=="manual":
                self.page.submit(copy_phrase=True)
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() == Qt.ControlModifier:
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
        self.nonce = "quick-"+uuid.uuid4().hex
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
                   button("连接", "cpu", board.connections, "ghost"), button("任务列表", "layers-3", board.task_board, "ghost"), self.more)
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
        self.mode.addItem("自动选择", "smart")
        self.mode.addItem("省钱优先", "saving")
        self.mode.addItem("本机去重", "unique")
        self.mode.addItem("本机对比", "compare")
        self.mode.addItem("手动派单", "manual")
        self.mode.setCurrentIndex(0)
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
        self.copy_btn = button("复制清单", "copy", self.copy)
        self.save_btn = button("另存为", "file-text", self.save)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setStyleSheet("border:none;background:#f7f8fc;padding:6px")
        self.detail.setFixedHeight(205)
        self.results = add(box("v", 16, 9, PAPER, 12, LINE), self.summary, self.detail,
            add(box("h", 0, 8), self.copy_btn, self.save_btn, None, button("收起", None, self.hide_output, "ghost")))
        self.results.hide()
        self.items = box("v", 0, 9)
        add(body, add(box("h", 0, 8), self.heading, None, self.project), self.frame, self.tip,
            self.issue, self.results, self.items)
        self.body = body
        self.drafts = {}
        self.preferences = {}
        self.load()
        self.active = self.project.currentData()
        original = self.nonce
        self.editor.textChanged.connect(self.edited)
        self.mode.currentIndexChanged.connect(self.changed)
        self.mode.activated.connect(self.remember)
        self.peer.activated.connect(self.remember)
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
            self.preferences = d.get("preferences", {})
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
                 last=self.last, preferences=self.preferences, drafts=self.drafts, text=self.editor.toPlainText(), nonce=self.nonce, had_files=bool(self.files))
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
        if not self.files and self.mode.currentData() in ("smart","manual","saving"):
            d.goal.setPlainText(self.editor.toPlainText())

    def remember(self):
        if self.active and self.mode.currentData() in ("smart","manual","saving"):
            self.preferences[self.active] = [self.mode.currentData(), self.peer.currentData() if self.mode.currentData()=="manual" else ""]
            self.changed()

    def switch(self):
        if self.active:
            self.remember()
            self.drafts[self.active] = self.editor.toPlainText()
        self.active = self.project.currentData()
        self.clear_files()
        mode, peer = self.preferences.get(self.active, ["smart",""])
        self.mode.setCurrentIndex(self.mode.findData(mode))
        self.peer.setCurrentIndex(self.peer.findData(peer) if peer else 0)
        self.editor.setPlainText(self.drafts.pop(self.active, ""))
        self.changed()

    def error(self, text):
        self.issue.setText(text)
        self.issue.show()

    def hide_output(self):
        self.results.hide()
        self.copy_btn.setText("  复制清单")
        self.save_btn.show()
        self.output = ""

    def edited(self):
        s = self.editor.toPlainText()
        if not self.files and self.mode.currentData()=="manual" and "\t" in s and "\n" in s:
            self.mode.setCurrentIndex(self.mode.findData("unique"))
        self.changed()

    def changed(self):
        self.issue.hide()
        self.hide_output()
        self.nonce = "quick-"+uuid.uuid4().hex
        self.flush.start(380)
        self.files_row.setVisible(bool(self.files))
        self.peer.setVisible(self.mode.currentData()=="manual" and not self.files)
        self.plan = None
        active = bool(self.files or self.editor.toPlainText().strip())
        label = "开始处理"
        tip = "本机识别去重、对比、继续上次、打开最近成果和运行检查。Ctrl+Enter 提交。"
        if active:
            try:
                self.plan = self.resolve()
                action, key, why, _ = self.plan
                if action=="manual":
                    label = "发到 " + ACTOR[key][:10] + " 待接单"
                    tip = "手动接手，不启动模型。"+why
                    if self.mode.currentData()=="saving":
                        tip = "省钱优先 · 已禁止自动模型调用，手动接手后请另核对费用。"
                    tip+="  Ctrl+Shift+Enter 同时复制接手指令。"
                elif action=="run":
                    label = "运行本机检查"
                    tip = "断网副本 · "+ACTOR[key]+" · "+why[2]+"，仅执行已批准命令。"
                elif action in ("unique","compare"):
                    label = "开始去重" if action=="unique" else "对比两批"
                    tip = "本机处理，不发送内容。两批编号用 Tab 或空行分开。"
                elif action=="artifact":
                    label,tip="查看成果","在本机重新核对文件摘要，不执行文件。"
                else:
                    label,tip="继续上次","只打开原任务，不重新执行。"
            except (ValueError, OSError, m.Fault, sqlite3.Error) as exc:
                tip = str(exc)
                label = "请核对"
        self.go.setText("  "+label)
        self.go.setAccessibleName(label)
        self.go.setEnabled(bool(self.plan))
        if self.plan and self.plan[0]=="manual" and self.mode.currentData()!="manual":
            self.go.setToolTip("仅手动派单，可改选「手动派单」指定其他端。")
        self.tip.setText(tip)

    def resolve(self):
        mode=self.mode.currentData()
        if not mode:
            raise ValueError("请选择处理方式")
        if self.files and mode not in ("unique","compare"):
            raise ValueError("请选本机去重或对比，文件不会上传")
        project=self.project.currentData()
        with m.connect(self.board.path) as c:
            if project:
                m.good(not m.project(c,project)["archived"], "项目已归档")
            elif mode not in ("unique","compare"):
                raise ValueError("请选择有效项目")
            return intent.route(m,c,project,self.editor.toPlainText(),mode,self.peer.currentData(),
                                self.preferences.get(project,["",""])[1])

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
            if self.mode.currentData()!="compare":
                self.mode.setCurrentIndex(self.mode.findData("unique"))
            self.changed()
        except (OSError, ValueError) as exc:
            self.error(str(exc))

    def clear_files(self):
        self.files.clear()
        self.editor.setReadOnly(False)
        self.editor.setPlaceholderText("写下你要做的事，或粘贴两列编号在本机去重")
        self.changed()

    def batches(self, text):
        if not self.files:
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
        self.board.notice("已复制")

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

    def submit(self,checked=False,*,copy_phrase=False):
        if self.busy or not self.go.isEnabled():
            return
        self.busy = True
        try:
            self.issue.hide()
            self.hide_output()
            current = self.resolve()
            if current != self.plan:
                self.changed()
                raise ValueError("可用端或任务条件已变化，请核对后再提交")
            action, owner, why, data = current
            if action in ("unique","compare"):
                batches = self.batches(data)
                if not batches:
                    return
                seen = lists.combine(batches)
                title, report = lists.compare(batches) if action=="compare" else lists.report(seen)
                self.summary.setText(title)
                self.detail.setPlainText(report)
                self.output = report if action=="compare" else "\n".join(seen)
                self.results.show()
                self.scroll.ensureWidgetVisible(self.results)
                return
            key = self.project.currentData()
            if action == "resume":
                rows = self.board.watch.execute("""SELECT id,title FROM tasks WHERE project=? AND state!='cancelled'
                    ORDER BY id=? DESC, updated DESC, rowid DESC LIMIT 21""",(key,self.last)).fetchall()
                if not rows:
                    raise ValueError("本项目暂无任务，请先创建任务")
                target = rows[0][0]
                if len(rows)>1 and target!=self.last:
                    options = [f"{r[1]}  ·  {r[0]}" for r in rows]
                    name,ok = QInputDialog.getItem(self,"继续工作","选择最近任务",options,0,False)
                    if not ok:return
                    target = rows[options.index(name)][0]
                self.editor.clear()
                self.open_task(target)
                return
            if action == "artifact":
                with m.connect(self.board.path) as c:
                    row = intent.latest(m,c,key)
                self.summary.setText("已核对 · "+Path(row["path"]).name)
                self.output = row["path"]
                self.copy_btn.setText("  复制路径")
                self.save_btn.hide()
                path = Path(row["path"])
                content = ""
                if path.is_file() and path.suffix.lower() in (".txt",".md",".csv",".py",".json"):
                    from artifacts import examine
                    with path.open("rb") as f:
                        content = f.read(16384).decode("utf-8-sig","replace")
                    if examine(path)[0]!=row["digest"]:
                        raise ValueError("文件已改变，请重新核对")
                self.detail.setPlainText(row["path"]+"\n"+row["note"]+"\nSHA-256  "+row["digest"]+"\n"+content)
                self.results.show()
                return
            goal = self.editor.toPlainText().strip()
            project = self.board.api("project_get", project=key)
            if len(goal)>2400 or project.get("archived"):
                raise ValueError("请确认项目可用，并将要求控制在 2400 字以内")
            if not self.persist():
                return
            if action=="run":
                import relocate
                if relocate.missing(self.board.path,key):
                    raise ValueError("文件已变化，请先核对项目权限")
                result = intent.run(m,self.board.path,key,project["rev"],owner,why,self.nonce)
            else:
                result = self.board.api("task_create", to=owner, mode="manual", goal=goal,
                                    project=key, rev=project["rev"], title=goal.splitlines()[0][:40],
                                    criteria="返回具体结果、核验依据和未验证项。", request_id=self.nonce)
            self.editor.clear()
            self.open_task(result["task"]["id"])
            if copy_phrase and action=="manual" and self.board.cur and self.board.cur["task"]["id"]==result["task"]["id"]:
                self.board.copy()
                self.board.notice("已复制接手指令，等待人工接手")
            else:
                self.board.notice("请查看本机检查状态" if action=="run" else "等待手动接单，未启动模型")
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
                    button("更新与恢复", "rotate-cw", self.board.recovery), None))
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
                if row["state"] in ("queued","handoff","running","done"):
                    details=self.board.api("task_get",id=row["id"])
                    mode=(details.get("delivery") or {}).get("mode")
                    easy=details.get("can_adopt") and details.get("review_state")=="pending"
                    if easy or (mode=="manual" and row["state"] in m.OPEN):
                        action="让它补充" if easy else "转交"
                        contents.layout().addWidget(button(action,None,
                            lambda key=row["id"],ver=details["task"]["version"],revise=easy:self.resume_action(key,ver,revise),"tint",h=30))
                add(self.items, contents)

    def resume_action(self,key,version,revise):
        self.open_task(key)
        if not self.board.cur or self.board.cur["task"]["id"]!=key or self.board.cur["task"]["version"]!=version:
            self.board.notice("任务已变化，请核对最新内容")
            return
        if revise:
            if self.board.cur.get("can_adopt") and self.board.cur.get("review_state")=="pending":
                self.board.revisebtn.click()
        else:self.board.relay()

    def example(self):
        if not self.editor.toPlainText() and not self.files:
            self.editor.setPlainText("P01\tP03\nP02\tP04\nP03\tP05")
        self.mode.setCurrentIndex(self.mode.findData("unique"))
        self.editor.setFocus()
