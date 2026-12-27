# SPDX-License-Identifier: GPL-3.0-only
import center as m
import budget
from PyQt5.QtWidgets import (QDialog,QFormLayout,QLabel,QCheckBox,QSpinBox,QPushButton,
                             QComboBox,QPlainTextEdit)


def options(form):
    w = QDialog(form)
    w.setWindowTitle("分配建议与预算 · 不会自动改派")
    w.resize(505,455)
    layout = QFormLayout(w)
    project = form.project.currentText()
    kind = form.types[form.kind.currentText()]
    preferred = m.ENDS[form.to.currentIndex()]
    controls = []
    for scope,key,title in [("project",project,"项目"),("executor",preferred,"当前执行器")]:
        with m.connect(form.db) as c:
            used,limit,strict = budget.meter(c,scope,key)
        num = QSpinBox()
        num.setRange(-1,100000)
        num.setSpecialValueText("沿用全局上限")
        num.setValue(limit)
        box = QCheckBox("仅允许确认免费的本机执行器")
        box.setChecked(bool(strict))
        controls.append((scope,key,num,box))
        layout.addRow(f"{title} {key} · 今日已启动 {used} 次",num)
        layout.addRow(box)
    status = QLabel("按本机启动次数计，含中断。服务商用量与账单未知。0 次将关闭自动模型调用。")
    status.setWordWrap(True)
    layout.addRow(status)
    save = QPushButton("保存这两项每日限制")
    layout.addRow(save)
    private = QCheckBox("仅推荐在本机完成的步骤")
    layout.addRow(private)
    dest = QComboBox()
    details = QPlainTextEdit()
    details.setReadOnly(True)
    layout.addRow(dest)
    layout.addRow(details)
    use = QPushButton("使用选中建议，返回核对")
    layout.addRow(use)
    def refresh():
        with m.connect(form.db) as c:
            choices,excluded = budget.recommend(m,c,project,kind,form.auto.isChecked(),private.isChecked(),
                                                preferred,form.file.currentText(),form.command.currentText())
        dest.clear()
        for k, reason in choices:
            dest.addItem(k+" · "+reason,k)
        use.setEnabled(bool(choices))
        details.setPlainText("可选\n"+"\n".join(k+" · "+why for k,why in choices)+
                             "\n暂不推荐\n"+"\n".join(excluded))
    def commit():
        try:
            with m.connect(form.db,True) as c:
                for scope,key,num,box in controls:
                    budget.set_limit(c,scope,key,num.value(),box.isChecked())
            status.setText("已保存。改派后请重新核对所选执行器限制。")
            refresh()
        except (ValueError,m.sqlite3.Error):
            status.setText("保存失败，请刷新项目后重试。")
    save.clicked.connect(commit)
    private.toggled.connect(refresh)
    use.clicked.connect(w.accept)
    refresh()
    if w.exec_() and dest.currentData():
        form.to.setCurrentIndex(m.ENDS.index(dest.currentData()))
