from datetime import datetime

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .demo import DemoCollection, ENTRIES, FORMATS, NODES, OWN, benchmark
from .dialogs import ApplyDialog, ExportDialog, label


STYLE = """
QWidget { font-family: "Segoe UI", "Microsoft YaHei UI"; font-size: 13px; color: #192c33; }
QMainWindow, QStackedWidget, QDialog, QScrollArea { background: #fff; }
#rail { background: #193038; }
#railTitle { color: #e9f4f0; font-size: 18px; font-weight: 650; }
#railSubtitle { color: #adc5c8; font-size: 12px; }
#rail QPushButton { background: transparent; color: #d3e2e2; border: 0; text-align: left; padding: 8px 10px; }
#rail QPushButton:hover { background: #29464e; }
#rail QPushButton:checked { background: #2c4a50; color: #a7ece0; font-weight: 650; }
#page { background: #fff; }
#pageTitle { font-size: 29px; font-weight: 650; }
#dialogTitle { font-size: 19px; font-weight: 650; }
#sectionTitle { font-size: 15px; font-weight: 650; }
#subtle { color: #53676e; }
#metric { font-size: 27px; font-weight: 650; }
#metricGood { font-size: 27px; font-weight: 650; color: #17684e; }
#panel { background: #f5f8f8; border: 1px solid #dce5e6; border-radius: 9px; }
#panel QLabel { background: transparent; }
QPushButton, QComboBox { background: #fff; border: 1px solid #dce5e6; border-radius: 6px; padding: 6px 11px; }
QPushButton:hover { background: #f5f8f8; border-color: #b7caca; }
QPushButton:focus, QComboBox:focus { border: 1px solid #006e63; }
QPushButton[role="primary"] { background: #006e63; border-color: #006e63; color: #fff; font-weight: 650; }
QPushButton[role="primary"]:hover { background: #005d53; }
QPushButton[role="format"] { text-align: left; padding: 9px 12px; }
QPushButton[role="format"]:checked { background: #e2f2ed; color: #005d53; border-color: #006e63; }
QPushButton:disabled { background: #eff3f3; color: #728084; border-color: #e2eaea; }
QHeaderView::section { background: #f3f7f7; color: #52676d; border: 0; padding: 7px 8px; font-weight: 550; }
QTableWidget { background: #fff; border: 1px solid #dce5e6; gridline-color: #e3ebec; selection-background-color: #e2f2ed; selection-color: #193038; }
QTableWidget::item { padding: 3px 7px; }
#dock { background: #f2f5f6; border-top: 1px solid #dce5e6; }
#taskStatus { color: #285d54; font-weight: 550; }
#logPane { background: #fff; border: 1px solid #dce5e6; border-radius: 6px; padding: 4px; }
QProgressBar { background: #dce5e6; border: 0; border-radius: 4px; min-height: 8px; }
QProgressBar::chunk { border-radius: 4px; background: #006e63; }
"""


def app_icon():
    pixels = QPixmap(48, 48)
    pixels.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixels)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#006e63"))
    painter.drawRoundedRect(2, 2, 44, 44, 11, 11)
    painter.setPen(QPen(QColor("#eaf7f1"), 3))
    painter.drawLine(14, 30, 24, 16)
    painter.drawLine(24, 16, 34, 28)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#eaf7f1"))
    for x, y in ((14, 30), (24, 16), (34, 28)):
        painter.drawEllipse(x - 3, y - 3, 6, 6)
    painter.end()
    return QIcon(pixels)


def button(text, slot, primary=False, name=""):
    control = QPushButton(text)
    if name:
        control.setObjectName(name)
    if primary:
        control.setProperty("role", "primary")
    control.clicked.connect(slot)
    return control


def row(*widgets):
    layout = QHBoxLayout()
    layout.setSpacing(8)
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch()
    return layout


def panel():
    frame = QFrame()
    frame.setObjectName("panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(15, 12, 15, 12)
    layout.setSpacing(8)
    return frame, layout


def table(headers, name):
    widget = QTableWidget(0, len(headers))
    widget.setObjectName(name)
    widget.setHorizontalHeaderLabels(headers)
    widget.verticalHeader().hide()
    widget.verticalHeader().setDefaultSectionSize(38)
    widget.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    widget.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setMinimumHeight(162)
    return widget


def fill_table(widget, rows):
    widget.setRowCount(len(rows))
    for index, values in enumerate(rows):
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            widget.setItem(index, column, item)


class MainWindow(QMainWindow):
    PAGE_NAMES = (
        "工作台", "节点采集", "采集源", "节点管理",
        "Cloudflare 优选 IP", "任务记录", "设置", "关于软件",
    )

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.collection = None
        self.collected = self.store.has_collection()
        self.sources_enabled = self.store.setting("demo_sources", "1") == "1"
        self.preferred_format = int(self.store.setting("preferred_format", "0"))
        self.node_to_optimize = None
        self.optimized_node = None
        self.logs = []
        self.history_log_text = None

        self.setWindowTitle("节点航线 · R01 原型")
        self.setMinimumSize(QSize(760, 540))
        self.resize(1024, 689)

        shell = QWidget()
        self.setCentralWidget(shell)
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        workspace = QHBoxLayout()
        workspace.setSpacing(0)
        shell_layout.addLayout(workspace, 1)
        workspace.addWidget(self._rail())
        self.pages = QStackedWidget()
        self.pages.setObjectName("pages")
        workspace.addWidget(self.pages, 1)
        self._home()
        self._collection()
        self._sources()
        self._nodes()
        self._ip()
        self._history()
        self._settings()
        self._about()
        shell_layout.addWidget(self._dock())
        self._refresh_nodes()
        self._refresh_history()
        self._update_start_buttons()
        self.navigate(0)

    def _rail(self):
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(172)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(11, 17, 11, 10)
        layout.setSpacing(4)
        layout.addWidget(label("节点航线", "railTitle"))
        layout.addWidget(label("本地桌面原型  R01", "railSubtitle"))
        layout.addSpacing(15)
        self.navigation = QButtonGroup(self)
        for number, name in enumerate(self.PAGE_NAMES):
            if number == 6:
                layout.addStretch()
            item = QPushButton(name)
            item.setCheckable(True)
            self.navigation.addButton(item, number)
            layout.addWidget(item)
        self.navigation.idClicked.connect(self.navigate)
        return rail

    def _page(self, number, subtitle):
        contents = QWidget()
        contents.setObjectName("page")
        layout = QVBoxLayout(contents)
        layout.setContentsMargins(23, 19, 23, 19)
        layout.setSpacing(13)
        layout.addWidget(label(self.PAGE_NAMES[number], "pageTitle"))
        layout.addWidget(label(subtitle))
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(contents)
        self.pages.addWidget(scroll)
        return layout

    def navigate(self, index):
        self.pages.setCurrentIndex(index)
        self.navigation.button(index).setChecked(True)

    def _home(self):
        layout = self._page(0, "本地采集、真连接复测、优选 IP 与多格式导出。")
        hero, body = panel()
        self.overview = label("", "sectionTitle")
        body.addWidget(self.overview)
        self.overview_detail = label("")
        body.addWidget(self.overview_detail)
        self.home_start = button("开始采集", self.start_collection, True, "homeStart")
        body.addLayout(row(self.home_start, button("管理采集源", lambda: self.navigate(2))))
        layout.addWidget(hero)
        self.metrics, metrics_layout = panel()
        figures = QHBoxLayout()
        for number, caption in (("12", "发现节点"), ("8", "去重后"), ("3", "通过复测")):
            item = QVBoxLayout()
            item.addWidget(label(caption))
            item.addWidget(label(number, "metricGood" if number == "3" else "metric"))
            figures.addLayout(item, 1)
        metrics_layout.addLayout(figures)
        layout.addWidget(self.metrics)
        self.home_nodes = table(("节点", "状态", "本机延迟"), "homeNodes")
        layout.addWidget(self.home_nodes, 1)
        self.home_result_actions = QWidget()
        self.home_result_actions.setLayout(row(
            button("查看全部", lambda: self.navigate(3)),
            button("导出节点", lambda: self.export_nodes(NODES)),
        ))
        layout.addWidget(self.home_result_actions)
        layout.addStretch()

    def _collection(self):
        layout = self._page(1, "演示流程 · 获取来源 → 快速筛选 → 本机真连接复测。")
        frame, body = panel()
        self.phase = label("等待开始", "sectionTitle")
        self.counts = label("开始采集后会显示进度。")
        self.progress = QProgressBar()
        self.progress.setRange(0, 3)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("采集进度")
        body.addWidget(self.phase)
        body.addWidget(self.counts)
        body.addWidget(self.progress)
        layout.addWidget(frame)
        self.collect_start = button("开始采集", self.start_collection, True, "collectStart")
        self.stop = button("停止任务", self.stop_collection, name="stopTask")
        self.stop.setEnabled(False)
        layout.addLayout(row(self.collect_start, self.stop, button("查看结果", lambda: self.navigate(3))))
        layout.addStretch()

    def _sources(self):
        layout = self._page(2, "首次运行可直接使用内置推荐来源。")
        card, content = panel()
        content.addWidget(label("内置推荐来源", "sectionTitle"))
        content.addWidget(label("R01 使用本地示例流程，可在这里体验启用或停用入口。"))
        enabled = QCheckBox("启用推荐来源")
        enabled.setChecked(self.sources_enabled)
        enabled.toggled.connect(self._set_sources)
        content.addWidget(enabled)
        layout.addWidget(card)
        layout.addStretch()

    def _nodes(self):
        layout = self._page(3, "最近一次通过本机复测的节点。")
        self.node_table = table(("节点", "协议", "状态", "本机延迟"), "nodesTable")
        self.node_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.node_table.itemSelectionChanged.connect(self._update_node_actions)
        self.export_button = button("导出节点", self._export_selected, True, "exportNodes")
        self.optimize_button = button("选择优选 IP", self._choose_node_ip, name="chooseIp")
        layout.addLayout(row(self.export_button, self.optimize_button))
        self.node_empty = label("还没有检测结果。请先开始采集。")
        layout.addWidget(self.node_empty)
        layout.addWidget(self.node_table, 1)

    def _ip(self):
        layout = self._page(4, "先选入口 IP，再选择节点做本机复测。")
        self.ip_table = table(
            ("优选 IP", "端口", "机房", "入口延迟", "丢包率", "下载速度"), "ipTable"
        )
        self.ip_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.ip_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ip_table.itemSelectionChanged.connect(self._update_ip_actions)
        self.apply_ip = button("套用到节点", self._apply_ip, name="applyIp")
        self.apply_ip.setEnabled(False)
        self.test_ips_button = button("测试候选 IP", self.test_ips, True, "testIps")
        self.own_ip = button("我的 VPS 节点", self._own_ip)
        layout.addLayout(row(self.test_ips_button, self.apply_ip, self.own_ip))
        self.ip_help = label("测试候选 IP 后查看端口、机房、入口延迟、丢包率和下载速度。")
        layout.addWidget(self.ip_help)
        layout.addWidget(self.ip_table, 1)
        self.comparison, content = panel()
        self.comparison_title = label("", "sectionTitle")
        self.comparison_result = label("")
        content.addWidget(self.comparison_title)
        content.addWidget(self.comparison_result)
        self.export_fast = button("导出优化版", lambda: self.export_nodes((self.optimized_node,), "优化版"), True)
        content.addLayout(row(
            self.export_fast,
            button("导出原节点", lambda: self.export_nodes((self.optimized_node,))),
        ))
        layout.addWidget(self.comparison)
        self.comparison.hide()

    def _history(self):
        layout = self._page(5, "任务结果保存在本机。选中一条记录即可查看该次日志。")
        self.history_table = table(("完成时间", "任务", "状态", "结果"), "historyTable")
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.history_table.itemSelectionChanged.connect(self._update_history_actions)
        self.history_log = button("查看这次的日志", self._open_history, name="historyLog")
        layout.addLayout(row(self.history_log))
        layout.addWidget(self.history_table, 1)

    def _settings(self):
        layout = self._page(6, "程序和用户数据分开存放。")
        card, content = panel()
        content.addWidget(label("本地数据库", "sectionTitle"))
        path = label(str(self.store.path))
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        content.addWidget(path)
        content.addWidget(label("默认导出格式", "sectionTitle"))
        options = QComboBox()
        options.setObjectName("preferredFormat")
        options.addItems([name for name, _, _ in FORMATS])
        options.setCurrentIndex(self.preferred_format)
        options.currentIndexChanged.connect(self._save_format)
        content.addWidget(options)
        layout.addWidget(card)
        layout.addStretch()

    def _about(self):
        layout = self._page(7, "节点航线 · R01")
        card, content = panel()
        content.addWidget(label("免费开源的本地节点采集与优选工具", "sectionTitle"))
        content.addWidget(label(
            "这是可运行的桌面原型。采集、检测、优选和各格式导出使用示例数据，"
            "用来体验页面、后台任务和操作顺序。"
        ))
        content.addWidget(label("Python · PySide6 / Qt Widgets · SQLite"))
        layout.addWidget(card)
        layout.addStretch()

    def _dock(self):
        dock = QFrame()
        dock.setObjectName("dock")
        layout = QVBoxLayout(dock)
        layout.setContentsMargins(11, 5, 11, 5)
        layout.setSpacing(5)
        toolbar = QHBoxLayout()
        self.status = label("就绪 · 本地演示", "taskStatus")
        self.status.setWordWrap(False)
        toolbar.addWidget(self.status)
        toolbar.addStretch()
        self.log_toggle = QPushButton("展开运行日志")
        self.log_toggle.setObjectName("logToggle")
        self.log_toggle.setCheckable(True)
        self.log_toggle.toggled.connect(self._toggle_log)
        toolbar.addWidget(self.log_toggle)
        layout.addLayout(toolbar)
        self.log_details = QWidget()
        details = QVBoxLayout(self.log_details)
        details.setContentsMargins(0, 0, 0, 0)
        self.log_text = QPlainTextEdit("等待任务开始。")
        self.log_text.setObjectName("logPane")
        self.log_text.setReadOnly(True)
        self.log_text.document().setMaximumBlockCount(100)
        self.log_text.setFixedHeight(104)
        details.addWidget(self.log_text)
        self.warnings_only = QCheckBox("仅看警告和错误")
        self.warnings_only.setObjectName("warningsOnly")
        self.warnings_only.toggled.connect(self._render_logs)
        self.current_log = button("返回当前日志", self._return_to_live)
        self.current_log.hide()
        details.addLayout(row(
            self.warnings_only, button("复制日志", self._copy_logs, name="copyLog"),
            self.current_log,
        ))
        layout.addWidget(self.log_details)
        self.log_details.hide()
        return dock

    def _toggle_log(self, visible):
        self.log_details.setVisible(visible)
        self.log_toggle.setText("收起运行日志" if visible else "展开运行日志")

    def _copy_logs(self):
        QApplication.clipboard().setText(self.log_text.toPlainText())

    def _render_logs(self):
        lines = self.history_log_text.splitlines() if self.history_log_text is not None else self.logs
        if self.warnings_only.isChecked():
            lines = [line for line in lines if "  警告 · " in line or "  错误 · " in line]
        self.log_text.setPlainText("\n".join(lines))
        self.current_log.setVisible(self.history_log_text is not None)

    def _return_to_live(self):
        self.history_log_text = None
        self._render_logs()

    def _append_log(self, message):
        line = f"{datetime.now():%H:%M:%S}  {message}"
        self.logs.append(line)
        if self.history_log_text is None:
            if not self.warnings_only.isChecked() or message.startswith(("警告 · ", "错误 · ")):
                self.log_text.appendPlainText(line)

    def _start_log(self):
        self.history_log_text = None
        self.logs.clear()
        self._render_logs()

    def _set_sources(self, enabled):
        self.sources_enabled = enabled
        self.store.set_setting("demo_sources", "1" if enabled else "0")
        self._update_start_buttons()
        if self.collection is None:
            self.status.setText("推荐来源已启用" if enabled else "推荐来源已停用")

    def _save_format(self, index):
        self.preferred_format = index
        self.store.set_setting("preferred_format", str(index))

    def _update_start_buttons(self):
        can_start = self.sources_enabled and self.collection is None
        self.home_start.setEnabled(can_start)
        self.collect_start.setEnabled(can_start)
        self.home_start.setToolTip("" if self.sources_enabled else "请先在采集源中启用推荐来源。")
        self.collect_start.setToolTip(self.home_start.toolTip())
        self.test_ips_button.setEnabled(self.collection is None)
        self.own_ip.setEnabled(self.collection is None)
        self._update_ip_actions()

    def start_collection(self):
        if self.collection is not None or not self.sources_enabled:
            return
        self.navigate(1)
        self._start_log()
        self._append_log("开始采集演示。")
        self.progress.reset()
        worker = DemoCollection(self)
        self.collection = worker
        worker.progress.connect(self._collection_progress)
        worker.outcome.connect(self._collection_outcome)
        worker.finished.connect(self._release_collection)
        self._update_start_buttons()
        self.stop.setEnabled(True)
        worker.start()

    def stop_collection(self):
        if self.collection is not None:
            self.stop.setEnabled(False)
            self.collection.cancel()

    def _collection_progress(self, step, title, detail):
        self.phase.setText(title)
        self.status.setText(title)
        self.counts.setText(detail)
        self.progress.setValue(step)
        self._append_log(f"{title}。{detail}")
        if step == 1:
            self._append_log("警告 · 示例来源超时，继续处理其余来源。")

    def _collection_outcome(self, completed):
        state = "已完成" if completed else "已停止"
        detail = "3 条示例节点通过本机复测" if completed else "用户停止了本轮任务"
        self.phase.setText(f"任务{state}")
        self.status.setText(detail)
        self.counts.setText(detail)
        self._append_log(detail + "。")
        self.store.record_task("节点采集", state, detail, "\n".join(self.logs))
        self.stop.setEnabled(False)
        if completed:
            self.collected = True
            self._refresh_nodes()
            if self.pages.currentIndex() == 1:
                self.navigate(3)
        self._refresh_history()

    def _release_collection(self):
        self.collection.deleteLater()
        self.collection = None
        self._update_start_buttons()

    def _refresh_nodes(self):
        self.overview.setText("最近一次采集" if self.collected else "推荐来源已准备好")
        self.overview_detail.setText(
            "示例任务已完成本机真连接复测。" if self.collected else "首次采集会自动去重并进行真连接复测。"
        )
        self.metrics.setVisible(self.collected)
        self.home_nodes.setVisible(self.collected)
        self.home_result_actions.setVisible(self.collected)
        self.node_empty.setVisible(not self.collected)
        if self.collected:
            fill_table(self.home_nodes, [(node.name, "检测通过", f"{node.latency} ms") for node in NODES])
            fill_table(self.node_table, [
                (node.name, node.protocol, "检测通过", f"{node.latency} ms") for node in NODES
            ])
        self._update_node_actions()

    def _selected_nodes(self):
        return tuple(NODES[index.row()] for index in self.node_table.selectionModel().selectedRows())

    def _update_node_actions(self):
        self.export_button.setEnabled(self.collected)
        self.optimize_button.setEnabled(len(self._selected_nodes()) == 1)

    def _export_selected(self):
        self.export_nodes(self._selected_nodes() or NODES)

    def export_nodes(self, nodes, version="原节点"):
        dialog = ExportDialog(nodes, version, self.preferred_format, self)
        dialog.exec()
        dialog.deleteLater()

    def _choose_node_ip(self):
        selected = self._selected_nodes()
        if selected:
            self.node_to_optimize = selected[0]
            self.navigate(4)
            self.ip_help.setText(f"为 {selected[0].name} 选择一个优选 IP。")

    def _own_ip(self):
        self.node_to_optimize = OWN
        self.ip_help.setText("为自有 VPS 示例节点选择入口 IP。先测试候选 IP，或选择已有结果。")

    def test_ips(self):
        fill_table(self.ip_table, [
            (entry.address, 443, entry.site, f"{entry.latency} ms", f"{entry.loss}%", f"{entry.speed} MB/s")
            for entry in ENTRIES
        ])
        self.ip_help.setText("表中是入口测试结果。选中一条后，可套用节点并单独复测。")
        self.status.setText("入口测试演示完成 · 3 条结果")
        self._append_log("得到 3 条优选 IP 示例。")

    def _update_ip_actions(self):
        self.apply_ip.setEnabled(self.collection is None and self.ip_table.currentRow() >= 0)

    def _apply_ip(self):
        index = self.ip_table.currentRow()
        if index < 0:
            return
        entry = ENTRIES[index]
        nodes = (*NODES, OWN) if self.collected else (OWN,)
        dialog = ApplyDialog(entry, nodes, self.node_to_optimize, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        node = dialog.node
        dialog.deleteLater()
        if not accepted:
            return
        self.optimized_node = node
        latency = benchmark(entry, node)
        improvement = latency < node.latency
        self.comparison_title.setText(
            f"{node.name} · " + ("优化版延迟更低" if improvement else "建议保留原节点")
        )
        detail = f"{entry.address}:443 · 原入口 {node.latency} ms → 优选入口 {latency} ms"
        self.comparison_result.setText(detail)
        self.comparison.show()
        self.export_fast.setVisible(improvement)
        self.status.setText("本机复测演示完成")
        self._append_log(f"{node.name} · {detail}（示例）")
        self.store.record_task("入口优选复测", "已完成", detail, self.logs[-1])
        self._refresh_history()

    def _refresh_history(self):
        self.history = self.store.recent_tasks()
        fill_table(self.history_table, [
            (task["ended_at"], task["name"], task["status"], task["detail"])
            for task in self.history
        ])
        self._update_history_actions()

    def _update_history_actions(self):
        self.history_log.setEnabled(self.history_table.currentRow() >= 0)

    def _open_history(self):
        index = self.history_table.currentRow()
        if index >= 0:
            self.history_log_text = self.history[index]["log"]
            self._render_logs()
            self.log_toggle.setChecked(True)

    def closeEvent(self, event):
        if self.collection is not None and self.collection.isRunning():
            self.collection.cancel()
            self.collection.wait()
        super().closeEvent(event)
