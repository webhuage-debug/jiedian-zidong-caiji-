from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from .demo import FORMATS


def label(text, style="subtle"):
    result = QLabel(text)
    result.setObjectName(style)
    result.setWordWrap(True)
    return result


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
