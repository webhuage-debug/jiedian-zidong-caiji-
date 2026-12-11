from dataclasses import replace

from PySide6.QtCore import QIODevice, QSaveFile
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QSpinBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QRadioButton,
    QVBoxLayout,
)

from .cf_ip import HTTPS_PORTS
from .collection import normalize_source
from .demo import FORMATS
from .verified_export import VERIFIED_FORMATS, render_verified


def label(text, style="subtle"):
    result = QLabel(text)
    result.setObjectName(style)
    result.setWordWrap(True)
    return result


class SpeedOptionsDialog(QDialog):
    def __init__(self, plan, parent):
        super().__init__(parent)
        self.setWindowTitle(f"{plan.name} · 测速设置")
        self.setMinimumWidth(370)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.inputs = {}
        for key, title, low, high, unit in (
            ("min_speed", "最低下载速度", 0.1, 1000, " MB/s"),
            ("max_latency", "最高 TCP 延迟", 1, 3000, " ms"),
            ("max_failure", "最高 TCP 失败率", 0, 99, "%"),
            ("target", "目标数量", 1, 100, " 个"),
            ("budget_mb", "下载样本上限", 2, 4096, " MB"),
            ("minutes", "最长测试时间", 1, 60, " 分钟"),
        ):
            if key == "min_speed":
                control = QDoubleSpinBox()
                control.setDecimals(1)
                control.setSingleStep(0.5)
            else:
                control = QSpinBox()
            control.setRange(low, high)
            control.setValue(getattr(plan, key))
            control.setSuffix(unit)
            form.addRow(title, control)
            self.inputs[key] = control
        port = QComboBox()
        port.addItems([str(p) for p in sorted(HTTPS_PORTS)])
        port.setCurrentText(str(plan.port))
        form.addRow("HTTPS 端口", port)
        layout.addLayout(form)
        layout.addWidget(label("下载样本上限不含连接和协议开销。非标准端口可能不支持测速。"))
        buttons = QDialogButtonBox()
        buttons.addButton("保存", QDialogButtonBox.ButtonRole.AcceptRole).setProperty("role", "primary")
        buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.port = port

    def updated(self, plan):
        return replace(plan, port=int(self.port.currentText()),
                       **{key: widget.value() for key, widget in self.inputs.items()})


class SourceDialog(QDialog):
    def __init__(self, parent, *, initial=None):
        super().__init__(parent)
        title = "编辑采集源" if initial is not None else "添加采集源"
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        self.value = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(label(title, "dialogTitle"))
        self.kind = QComboBox()
        self.kind.setAccessibleName("来源类型")
        self.kind.addItems(("HTTPS 订阅", "GitHub 仓库"))
        if initial is None:
            self.kind.addItem("粘贴节点")
        layout.addWidget(self.kind)
        self.help = label("")
        layout.addWidget(self.help)
        self.address = QLineEdit(initial or "")
        self.address.setAccessibleName("来源地址")
        layout.addWidget(self.address)
        self.paste = QPlainTextEdit()
        self.paste.setAccessibleName("节点内容")
        self.paste.setPlaceholderText("粘贴节点链接、分享文字或配置内容")
        self.paste.setMaximumHeight(130)
        layout.addWidget(self.paste)
        self.error = label("")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox()
        self.save = buttons.addButton("保存" if initial is not None else "添加", QDialogButtonBox.ButtonRole.AcceptRole)
        self.save.setProperty("role", "primary")
        buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._accept_input)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.kind.currentIndexChanged.connect(self._change_kind)
        if initial and not initial.startswith("https://"):
            self.kind.setCurrentIndex(1)
        self._change_kind()
        self.address.setFocus()

    def _change_kind(self):
        kind = self.kind.currentIndex()
        self.address.setVisible(kind < 2)
        self.paste.setVisible(kind == 2)
        self.help.setText(("粘贴提供方给你的 HTTPS 订阅地址。", "粘贴公开仓库首页地址，也可填 owner/repo。",
                           "支持分享文字、节点链接、Base64 列表和 YAML / JSON 配置。")[kind])
        self.address.setPlaceholderText(("https://example.org/sub.txt", "https://github.com/owner/repo", "")[kind])
        self.error.hide()

    def _accept_input(self):
        kind = self.kind.currentIndex()
        try:
            if kind == 2:
                content = self.paste.toPlainText().strip()
                if not content:
                    raise ValueError("请先粘贴分享内容。")
                self.value = (None, None, content)
            else:
                repository, url = normalize_source(self.address.text())
                if bool(url) != (kind == 0):
                    raise ValueError("请检查所选来源类型和输入的地址。")
                self.value = (repository, url, None)
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
            return
        self.accept()


class VerifiedExportDialog(QDialog):
    def __init__(self, uris, parent, *, selected_count, preferred=0):
        super().__init__(parent)
        self.setWindowTitle("导出节点")
        self.setMinimumWidth(440)
        self.uris = uris
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(label("导出节点", "dialogTitle"))
        layout.addWidget(label(f"已勾选 {selected_count} 条，真连通过 {len(uris)} 条。"))
        layout.addWidget(label("你使用哪个客户端？"))
        self.formats = QComboBox()
        self.formats.setAccessibleName("客户端格式")
        self.formats.addItems([
            "v2rayN / v2rayNG · 通用节点链接", "通用 Base64 列表", *[name for name, _ in VERIFIED_FORMATS[2:]],
        ])
        self.formats.setCurrentIndex(preferred if 0 <= preferred < len(VERIFIED_FORMATS) else 0)
        layout.addWidget(self.formats)
        self.summary = label("")
        layout.addWidget(self.summary)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        buttons.rejected.connect(self.reject)
        self.copy = buttons.addButton("复制内容", QDialogButtonBox.ButtonRole.ActionRole)
        self.copy.clicked.connect(self._copy)
        self.save = buttons.addButton("保存文件", QDialogButtonBox.ButtonRole.ActionRole)
        self.save.setProperty("role", "primary")
        self.save.clicked.connect(self._save)
        layout.addWidget(buttons)
        self.formats.currentIndexChanged.connect(self._update)
        self._update()

    def _update(self):
        self.content, count = render_verified(self.uris, self.formats.currentIndex())
        self.summary.setText(f"此格式可导出 {count} / {len(self.uris)} 条。导出内容包含节点凭据。")
        self.copy.setEnabled(bool(count))
        self.save.setEnabled(bool(count))

    def _copy(self):
        QApplication.clipboard().setText(self.content)
        self.summary.setText("已复制到剪贴板。")

    def _save(self):
        _, filename = VERIFIED_FORMATS[self.formats.currentIndex()]
        path, _ = QFileDialog.getSaveFileName(self, "保存节点配置", filename)
        if not path:
            return
        target = QSaveFile(path)
        data = self.content.encode("utf-8")
        if not target.open(QIODevice.OpenModeFlag.WriteOnly) or target.write(data) != len(data) or not target.commit():
            QMessageBox.warning(self, "保存失败", target.errorString())
            return
        self.summary.setText("已保存配置文件。")


class ExportDialog(QDialog):
    def __init__(self, nodes, version, preferred, parent):
        super().__init__(parent)
        self.setWindowTitle("选择导出格式")
        self.setMinimumWidth(510)
        self.nodes = nodes
        self.selected = -1
        layout = QVBoxLayout(self)
        layout.addWidget(label("选择导出格式", "dialogTitle"))
        layout.addWidget(label(f"{version} · 已选 {len(nodes)} 条 · 示例预览"))
        choices = QGridLayout()
        self.group = QButtonGroup(self)
        for index, (name, filename, _) in enumerate(FORMATS):
            button = QPushButton(f"{name}\n{filename}")
            button.setCheckable(True)
            button.setProperty("role", "format")
            self.group.addButton(button, index)
            choices.addWidget(button, index // 2, index % 2)
        layout.addLayout(choices)
        self.summary = label("")
        self.preview = label("")
        layout.addWidget(self.summary)
        layout.addWidget(self.preview)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        self.preview_button = buttons.addButton("预览导出", QDialogButtonBox.ButtonRole.ActionRole)
        self.preview_button.setProperty("role", "primary")
        self.preview_button.clicked.connect(self._preview)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.group.idClicked.connect(self._select)
        self.group.button(preferred).setChecked(True)
        self._select(preferred)

    def _select(self, index):
        self.selected = index
        _, _, protocols = FORMATS[index]
        self.included = tuple(
            node for node in self.nodes if protocols is None or node.protocol in protocols
        )
        skipped = sorted({node.protocol for node in self.nodes if node not in self.included})
        note = f"示例兼容性 · 可导出 {len(self.included)} / {len(self.nodes)} 条。"
        if skipped:
            note += "  此格式跳过 " + "、".join(skipped) + "。"
        self.summary.setText(note)
        self.preview.clear()
        self.preview_button.setEnabled(bool(self.included))

    def _preview(self):
        filename = FORMATS[self.selected][1]
        names = "、".join(node.name for node in self.included)
        self.preview.setText(f"文件预览  {filename} · {names}。本轮预览使用示例数据。")


class ApplyDialog(QDialog):
    def __init__(self, entry, nodes, preferred, parent):
        super().__init__(parent)
        self.setWindowTitle("套用优选 IP")
        self.setMinimumWidth(420)
        self.nodes = nodes
        self.node = None
        layout = QVBoxLayout(self)
        layout.addWidget(label("选择要套用 IP 的节点", "dialogTitle"))
        layout.addWidget(label(
            f"{entry.address}:443 · {entry.site} · 入口 {entry.latency} ms · 丢包 {entry.loss}%"
        ))
        self.group = QButtonGroup(self)
        for index, node in enumerate(nodes):
            button = QRadioButton(f"{node.name} · {node.protocol}")
            self.group.addButton(button, index)
            layout.addWidget(button)
        self.details = label("")
        layout.addWidget(self.details)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.apply_button = buttons.addButton("套用并复测", QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_button.setProperty("role", "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.group.idToggled.connect(self._select)
        self.group.button(nodes.index(preferred) if preferred in nodes else 0).setChecked(True)

    def _select(self, index, checked):
        if checked:
            self.node = self.nodes[index]
            self.apply_button.setEnabled(self.node.cloudflare)
            self.details.setText(
                "使用同一台电脑对比原入口与优选入口。"
                if self.node.cloudflare
                else "此示例节点的传输配置与 Cloudflare 入口不兼容。"
            )
