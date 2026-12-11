import csv
import io
import json
from collections import Counter
from dataclasses import asdict
from datetime import datetime

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .appearance import LARGE_TEXT_SIZE, STANDARD_TEXT_SIZE, app_icon, apply_appearance, navigation_icon, saved_text_size
from .collection import MAX_FILE_BYTES, parse_nodes
from .cf_ip import (
    BoardResult, CfComparison, CfIpTest, PLANS, IpResult, TestPlan, random_candidates,
    MAX_CANDIDATES, SAMPLES, SPEED_HOST, compare_verdict, parse_board, parse_candidates,
    recommendation_order, sort_candidates,
)
from .dialogs import SourceDialog, SpeedOptionsDialog, VerifiedExportDialog, label
from .entry_test import STATUS_LABELS, proxy_sources, verification_ready
from .tasks import CloudflareWorker, CollectionWorker, EntryTestWorker, ProtocolTestWorker, UpdateWorker
from .updates import RELEASES_PAGE, version_tuple
from .verified_export import VERIFIED_FORMATS
from .verify import PROBE_HOST, TRACE_HOST, VERIFY_LABELS, bundled_core


def button(text, slot, primary=False, name=""):
    control = QPushButton(text)
    if name:
        control.setObjectName(name)
    if primary:
        control.setProperty("role", "primary")
    control.clicked.connect(slot)
    return control


def row(*widgets, spacing=8):
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch()
    return layout


def panel():
    frame = QFrame()
    frame.setObjectName("panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(8)
    return frame, layout


def table(headers, name):
    widget = QTableWidget(0, len(headers))
    widget.setObjectName(name)
    widget.setHorizontalHeaderLabels(headers)
    widget.verticalHeader().hide()
    widget.verticalHeader().setDefaultSectionSize(widget.fontMetrics().height() + 16)
    widget.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    widget.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setMinimumHeight(162)
    widget.setShowGrid(False)
    widget.setAlternatingRowColors(True)
    return widget


def fill_table(widget, rows):
    widget.setRowCount(len(rows))
    for index, values in enumerate(rows):
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            widget.setItem(index, column, item)


def entry_address(host, port):
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def node_columns(node):
    _, protocol, host, port, repository, status, latency, *_ = node
    delay = f"{latency} ms" if latency is not None else "—"
    return entry_address(host, port), protocol, repository, delay, STATUS_LABELS.get(status, "待检测")


class NodeCheckboxDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        checkbox = QStyleOptionViewItem(option)
        checkbox.state &= ~QStyle.StateFlag.State_HasFocus
        super().paint(painter, checkbox, index)


class MainWindow(QMainWindow):
    HOME, NODES, SOURCES, CLOUDFLARE, HISTORY, SETTINGS, ABOUT = range(7)
    PAGE_NAMES = (
        "仪表盘", "节点管理", "采集源", "优选 IP", "任务记录", "设置", "关于软件",
    )
    ENTRY_LATENCY_COLUMN = 4
    VERIFICATION_COLUMN = 6

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.collection = None
        self.entry_worker = None
        self.auto_test_entries = False
        self.chain_protocol = False
        self.chain_candidates = []
        self.chain_proxy_confirmed = False
        self.pending_protocol = False
        self.entry_log_start = 0
        self.closing_after_task = False
        self.preferred_format = int(self.store.setting("verified_export_format", "0"))
        self.cf_worker = None
        self.update_worker = None
        self.release_tag = ""
        self.collection_timer = QTimer(self)
        self.collection_timer.timeout.connect(self._scheduled_collection)
        self.logs = []
        self.history_log_text = None
        self.dashboard_round = json.loads(self.store.setting("dashboard_round", "{}"))
        self.dashboard_active = None
        self.tracking_round = False
        self.node_scope = None

        self.setWindowTitle(f"节点航线 · {__version__}")
        self.setMinimumSize(QSize(790, 550))
        self.resize(1100, 740)

        shell = QWidget()
        self.setCentralWidget(shell)
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        work_area = QWidget()
        work_area.setObjectName("workspace")
        workspace = QHBoxLayout(work_area)
        workspace.setContentsMargins(0, 0, 0, 0)
        workspace.setSpacing(0)
        shell_layout.addWidget(work_area, 1)
        workspace.addWidget(self._rail())
        self.pages = QStackedWidget()
        self.pages.setObjectName("pages")
        workspace.addWidget(self.pages, 1)
        self._home()
        self._nodes()
        self._sources()
        self._ip()
        self._history()
        self._settings()
        self._about()
        shell_layout.addWidget(self._dock())
        self._refresh_sources()
        self._refresh_nodes()
        self._refresh_history()
        self._update_start_buttons()
        self.navigate(self.HOME)

    def _rail(self):
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(162)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(11, 17, 11, 10)
        layout.setSpacing(4)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(28, 28))
        layout.addLayout(row(logo, label("节点航线", "railTitle")))
        layout.addWidget(label(f"本地工具 · {__version__}", "railSubtitle"))
        layout.addSpacing(15)
        self.navigation = QButtonGroup(self)
        for number, name in enumerate(self.PAGE_NAMES):
            if number == self.SETTINGS:
                layout.addStretch()
            item = QPushButton(navigation_icon(number), name)
            item.setIconSize(QSize(19, 19))
            item.setCheckable(True)
            self.navigation.addButton(item, number)
            layout.addWidget(item)
        self.navigation.idClicked.connect(self.navigate)
        return rail

    def _page(self, number, subtitle):
        contents = QWidget()
        contents.setObjectName("page")
        layout = QVBoxLayout(contents)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(13)
        layout.addWidget(label(self.PAGE_NAMES[number], "pageTitle"))
        description = label(subtitle)
        description.setObjectName("pageDescription")
        layout.addWidget(description)
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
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
        layout = self._page(self.HOME, "采集与检测概况")
        self.dashboard_caption = layout.itemAt(1).widget()
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.dashboard_metrics = []
        for index, (name, scope) in enumerate((("已采集", "all"), ("初筛通过", "entry"), ("可用节点", "passed"))):
            card, content = panel()
            card.setObjectName("metricCard")
            content.addWidget(label(name, "metricCaption"))
            metric = button("—", lambda checked=False, mode=scope: self._show_dashboard_nodes(mode),
                            name="metricValueGood" if index == 2 else "metricValue")
            metric.setAccessibleName(name)
            content.addWidget(metric)
            cards.addWidget(card, 1)
            self.dashboard_metrics.append(metric)
        layout.addLayout(cards)

        hero = QFrame()
        hero.setObjectName("panel")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(19, 17, 19, 17)
        hero_layout.setSpacing(17)
        body = QVBoxLayout()
        body.setSpacing(7)
        self.phase = label("", "phaseLabel")
        body.addWidget(self.phase)
        self.overview = label("采集并检测节点", "heroTitle")
        body.addWidget(self.overview)
        self.counts = label("")
        body.addWidget(self.counts)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("当前阶段进度")
        self.progress.hide()
        body.addWidget(self.progress)
        self.home_start = button("开始采集", self.start_collection, True, "homeStart")
        self.home_result = button("查看并导出", self._open_dashboard_result, True, "homeResult")
        self.stop = button("停止本轮", self._stop_dashboard)
        self.stop.hide()
        body.addLayout(row(self.home_result, self.home_start, self.stop))
        self.home_auto_verify = QCheckBox("采集后自动真连精选")
        self.home_auto_verify.setToolTip(f"经候选节点访问 {PROBE_HOST}，确认是否可以实际使用。")
        body.addWidget(self.home_auto_verify)
        hero_layout.addLayout(body, 1)
        stage_box, stages = panel()
        stage_box.setObjectName("stagePanel")
        self.dashboard_stages = [label(text) for text in ("读取来源", "入口初筛", "真连验证")]
        for stage in self.dashboard_stages:
            stages.addWidget(stage)
        hero_layout.addWidget(stage_box)
        layout.addWidget(hero)
        self.diagnosis, guidance = panel()
        self.diagnosis.setObjectName("diagnosis")
        self.diagnosis_message = label("")
        guidance.addWidget(self.diagnosis_message)
        guidance.addLayout(row(button("查看任务记录", lambda: self.navigate(self.HISTORY))))
        layout.addWidget(self.diagnosis)
        details = QHBoxLayout()
        details.setSpacing(12)
        source_card, source_body = panel()
        source_body.addWidget(label("采集源", "sectionTitle"))
        self.overview_sources = label("")
        source_body.addWidget(self.overview_sources)
        source_body.addLayout(row(button("管理采集源", lambda: self.navigate(self.SOURCES))))
        details.addWidget(source_card, 1)
        history_card, history_body = panel()
        history_body.addWidget(label("最近一次任务", "sectionTitle"))
        self.overview_recent = label("")
        history_body.addWidget(self.overview_recent)
        self.overview_history = button("查看记录", lambda: self.navigate(self.HISTORY))
        history_body.addLayout(row(self.overview_history))
        details.addWidget(history_card, 1)
        layout.addLayout(details)
        layout.addStretch()

    def _sources(self):
        layout = self._page(self.SOURCES, "从公开仓库或 HTTPS 订阅读取。也可以直接粘贴分享链接。")
        self.source_table = table(("采集源", "状态", "独立节点", "入口可达", "真连通过", "最近读取"), "sourceTable")
        self.source_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.source_table.itemSelectionChanged.connect(self._update_source_actions)
        self.source_add = button("添加采集源", self._add_source, True, "sourceAdd")
        self.source_edit = button("编辑", lambda: self._add_source(edit=True))
        self.source_import = button("粘贴导入", lambda: self._import_nodes())
        self.source_toggle = button("启用 / 停用", self._toggle_source, name="sourceToggle")
        self.source_remove = button("删除来源", self._remove_source, name="sourceRemove")
        layout.addLayout(row(self.source_add, self.source_edit, self.source_import, self.source_toggle, self.source_remove))
        layout.addWidget(self.source_table, 1)

    def _nodes(self):
        layout = self._page(self.NODES, "勾选真连通过的节点，按你使用的客户端导出。")
        self.node_table = table(("全选", "节点入口", "协议", "来源", "入口延迟", "入口状态", "真连结果"), "nodesTable")
        self.node_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.node_table.setItemDelegateForColumn(0, NodeCheckboxDelegate(self.node_table))
        self.checked_nodes = set()
        self.latency_descending = None
        self.protocol_descending = None
        header = self.node_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self._resize_node_checkbox_column()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(False)
        header.sectionClicked.connect(self._sort_entry_latency)
        self.node_table.horizontalHeaderItem(self.ENTRY_LATENCY_COLUMN).setToolTip("点击切换延迟从低到高或从高到低")
        self.test_pending = button("检测待测", lambda: self._start_entry_test())
        self.test_selected = button("复测已勾选", self._test_selected)
        self.stop_entry = button("停止检测", self._stop_entry_test)
        self.stop_entry.setEnabled(False)
        self.node_table.itemChanged.connect(self._node_check_changed)
        self.verify_nodes = button("真连精选", lambda: self._start_protocol_test(), True)
        self.export_verified = button("导出所选", self._export_verified, True)
        self.export_verified.setToolTip("勾选真连通过的节点即可导出。")
        layout.addLayout(row(self.export_verified, self.verify_nodes, self.test_pending, self.test_selected, self.stop_entry))
        self.show_excluded = QCheckBox("显示已排除节点")
        self.show_excluded.toggled.connect(self._refresh_node_table)
        self.favorites_only = QCheckBox("只看收藏")
        self.favorites_only.toggled.connect(self._refresh_node_table)
        self.node_filter = QComboBox()
        self.node_filter.setAccessibleName("节点筛选")
        for mode, name in (("all", "全部节点"), ("passed", "真连通过"), ("entry", "初筛通过"), ("failed", "未通过")):
            self.node_filter.addItem(name, mode)
        self.node_filter.currentIndexChanged.connect(self._refresh_node_table)
        self.node_scope_clear = button("查看整个节点库", self._clear_node_scope)
        self.node_scope_clear.hide()
        self.node_selection = label("勾选真连通过的节点后可导出。")
        self.favorite_selected = button("收藏选中", self._favorite_nodes)
        self.remove_selected_nodes = button("删除勾选", self._delete_nodes)
        self.node_details = button("查看节点详情", self._node_details)
        self.node_table.itemSelectionChanged.connect(self._update_entry_actions)
        layout.addLayout(row(self.node_filter, self.show_excluded, self.favorites_only, self.node_scope_clear))
        layout.addLayout(row(self.favorite_selected, self.remove_selected_nodes, self.node_details))
        layout.addWidget(self.node_selection)
        self.entry_status = label("入口延迟取决于当前网络。TUN 或 VPN 也可能影响结果。")
        layout.addWidget(self.entry_status)
        self.node_empty = label("还没有采集结果。请先开始采集。")
        layout.addWidget(self.node_empty)
        layout.addWidget(self.node_table, 1)

    def _ip(self):
        layout = self._page(self.CLOUDFLARE, "智能推荐综合下载速度、延迟和连接成功率。勾选一个达标 IP 可与原节点对照复测。")
        self.cf_results = {
            row["address"]: IpResult(**row)
            for row in json.loads(self.store.setting("cf_ip_results", "[]"))
        }
        self.cf_candidates = json.loads(self.store.setting("cf_ip_candidates", json.dumps(list(self.cf_results))))
        self.cf_auto = {r["address"]: IpResult(**r)
                        for r in json.loads(self.store.setting("cf_auto_results", "[]"))}
        self.cf_summary = self.store.setting("cf_auto_summary", "")
        self.cf_board = {
            row["address"]: BoardResult(**row)
            for row in json.loads(self.store.setting("cf_ip_board", "[]"))
        }
        self.cf_selected = {"自动优选": set(), "线路榜单": set(), "手动导入": set()}
        self.cf_sort = "recommend"
        self.cf_descending = False
        self.cf_page = 0
        self.cf_view = QComboBox()
        self.cf_view.addItems(list(self.cf_selected))
        self.cf_view.setAccessibleName("结果来源")
        self.cf_view.currentTextChanged.connect(self._cf_view_changed)
        self.cf_filter = QComboBox()
        self.cf_filter.setAccessibleName("线路或地址类型")
        self.cf_filter.currentTextChanged.connect(self._first_cf_page)
        self.cf_mode = QComboBox()
        self.cf_mode.setAccessibleName("优选模式")
        self.cf_mode.addItems([p.name for p in PLANS])
        self.cf_mode.setCurrentIndex(1)
        self.cf_mode.currentIndexChanged.connect(self._refresh_cf_table)
        self.cf_options = button("测速设置", self._edit_cf_plan)
        layout.addLayout(row(self.cf_view, self.cf_filter, self.cf_mode, self.cf_options))

        self.ip_table = table(
            ("勾选", "排名", "优选 IP", "线路", "机房", "TCP 延迟", "TCP 失败率", "下载速度", "状态", "测试时间"),
            "ipTable"
        )
        header = self.ip_table.horizontalHeader()
        header.setMinimumSectionSize(36)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        header.setSectionsClickable(True)
        header.sectionClicked.connect(self._sort_cf_table)
        self.ip_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ip_table.itemChanged.connect(self._cf_check_changed)
        self.ip_table.setItemDelegateForColumn(0, NodeCheckboxDelegate(self.ip_table))
        self.test_ips_button = button("开始优选", self.test_ips, True, "testIps")
        self.cf_stop = button("停止", self._cancel_cf)
        self.cf_import = button("导入 IP 或网段", self._import_cf)
        self.cf_enqueue = button("加入本机待测", self._queue_cf)
        self.cf_copy = button("复制勾选 IP", self._copy_cf)
        self.cf_save = button("导出 CSV", self._save_cf)
        self.apply_ip = button("套用并复测", self._apply_ip, name="applyIp")
        layout.addLayout(row(self.test_ips_button, self.cf_stop, self.cf_import, self.cf_enqueue))
        layout.addLayout(row(self.apply_ip, self.cf_copy, self.cf_save))
        self.ip_help = label("")
        layout.addWidget(self.ip_help)
        self.cf_progress = QProgressBar()
        self.cf_progress.hide()
        layout.addWidget(self.cf_progress)
        layout.addWidget(self.ip_table, 1)
        self.cf_prev = button("上一页", lambda: self._move_cf_page(-1))
        self.cf_next = button("下一页", lambda: self._move_cf_page(1))
        self.cf_page_label = label("")
        layout.addLayout(row(self.cf_prev, self.cf_page_label, self.cf_next))
        self.comparison, content = panel()
        self.comparison_title = label("", "sectionTitle")
        self.comparison_result = label("")
        content.addWidget(self.comparison_title)
        content.addWidget(self.comparison_result)
        self.export_fast = button("另存或导出优化版", self._export_cf_variant, True)
        content.addLayout(row(self.export_fast))
        layout.addWidget(self.comparison)
        self.comparison.hide()
        self.cf_variant = ""
        self._cf_view_changed()

    def _history(self):
        layout = self._page(self.HISTORY, "选择一条记录，查看本轮结果、排除原因和运行日志。")
        self.history_table = table(("完成时间", "任务", "状态", "结果"), "historyTable")
        header = self.history_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.history_table.itemSelectionChanged.connect(self._update_history_actions)
        self.history_log = button("查看这次的日志", self._open_history, name="historyLog")
        self.clear_history_button = button("清除任务历史", self._clear_history)
        layout.addLayout(row(self.history_log, self.clear_history_button))
        self.history_empty = label("还没有任务记录。首次采集完成后，结果会出现在这里。")
        layout.addWidget(self.history_empty)
        layout.addWidget(self.history_table, 1)

    def _settings(self):
        layout = self._page(self.SETTINGS, "调整显示、采集和导出偏好。")
        view, view_content = panel()
        view_content.addWidget(label("外观", "sectionTitle"))
        sizes = QComboBox()
        sizes.setObjectName("displayFontSize")
        sizes.setAccessibleName("界面字号")
        sizes.addItems((f"标准字号 · {STANDARD_TEXT_SIZE}", f"大字 · {LARGE_TEXT_SIZE}"))
        sizes.setCurrentIndex(saved_text_size(self.store.setting("font_size", "")) == LARGE_TEXT_SIZE)
        sizes.currentIndexChanged.connect(self._set_font_size)
        view_content.addLayout(row(label("界面字号"), sizes))
        layout.addWidget(view)
        card, content = panel()
        content.addWidget(label("采集与检测", "sectionTitle"))
        self.auto_verify = QCheckBox("采集完成后继续真连精选")
        self.auto_verify.setChecked(self.store.setting("auto_verify_after_collection", "0") == "1")
        self.auto_verify.toggled.connect(lambda value: self.store.set_setting("auto_verify_after_collection", "1" if value else "0"))
        self.home_auto_verify.setChecked(self.auto_verify.isChecked())
        self.home_auto_verify.toggled.connect(self.auto_verify.setChecked)
        self.auto_verify.toggled.connect(self.home_auto_verify.setChecked)
        content.addWidget(self.auto_verify)
        content.addWidget(label(f"开启后，本轮入口通过的节点会尝试访问 {PROBE_HOST}。检测到代理时仍会先询问。"))
        self.check_exit = QCheckBox("真连通过后识别出口 IP 和国家或地区")
        self.check_exit.setChecked(self.store.setting("check_node_exit", "0") == "1")
        self.check_exit.toggled.connect(lambda value: self.store.set_setting("check_node_exit", "1" if value else "0"))
        content.addWidget(self.check_exit)
        content.addWidget(label(f"开启后，经通过的节点请求 {TRACE_HOST} 识别出口。结果保存在本机。"))
        content.addWidget(label("定时采集", "sectionTitle"))
        intervals = QComboBox()
        intervals.setObjectName("collectionInterval")
        for minutes, text in ((0, "关闭"), (30, "每 30 分钟"), (60, "每小时"), (180, "每 3 小时")):
            intervals.addItem(text, minutes)
        current = self.store.setting("collection_interval", "0")
        for index in range(intervals.count()):
            if str(intervals.itemData(index)) == current:
                intervals.setCurrentIndex(index)
                break
        intervals.currentIndexChanged.connect(lambda index: self._set_collection_interval(intervals.itemData(index)))
        if minutes := intervals.currentData():
            self.collection_timer.start(minutes * 60_000)
        content.addWidget(intervals)
        content.addWidget(label("软件打开时定时读取已启用的来源。已有任务运行时跳过本轮。"))
        layout.addWidget(card)
        export, export_content = panel()
        export_content.addWidget(label("导出", "sectionTitle"))
        options = QComboBox()
        options.setObjectName("preferredFormat")
        options.setAccessibleName("默认导出格式")
        options.addItems([name for name, _ in VERIFIED_FORMATS])
        options.setCurrentIndex(self.preferred_format)
        options.currentIndexChanged.connect(self._save_format)
        export_content.addLayout(row(label("默认格式"), options))
        layout.addWidget(export)
        data, data_content = panel()
        data_content.addWidget(label("本地数据", "sectionTitle"))
        directory = button("打开数据目录", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.path.parent))))
        directory.setToolTip(str(self.store.path.parent))
        data_content.addLayout(row(directory))
        layout.addWidget(data)
        layout.addStretch()

    def _set_font_size(self, index):
        size = LARGE_TEXT_SIZE if index else STANDARD_TEXT_SIZE
        self.store.set_setting("font_size", str(size))
        apply_appearance(size)
        self._resize_node_checkbox_column()
        for widget in (self.node_table, self.source_table, self.ip_table, self.history_table):
            widget.verticalHeader().setDefaultSectionSize(widget.fontMetrics().height() + 16)

    def _about(self):
        layout = self._page(self.ABOUT, f"节点航线 · {__version__}")
        card, content = panel()
        content.addWidget(label("免费开源的本地节点采集与优选工具", "sectionTitle"))
        content.addWidget(label(
            "支持 GitHub 仓库、订阅及粘贴导入，本地解析和去重。"
            "支持节点真连、导出以及 Cloudflare 本机优选和对照复测。"
        ))
        self.update_status = label("手动从 GitHub 查询正式发布版本。")
        content.addWidget(self.update_status)
        self.check_updates_button = button("检查更新", self._check_updates, True)
        self.release_button = button("打开 GitHub Releases", self._open_releases)
        content.addLayout(row(self.check_updates_button, self.release_button))
        layout.addWidget(card)
        layout.addStretch()

    def _dock(self):
        dock = QFrame()
        dock.setObjectName("dock")
        layout = QVBoxLayout(dock)
        layout.setContentsMargins(11, 5, 11, 5)
        layout.setSpacing(5)
        toolbar = QHBoxLayout()
        self.status = label("就绪 · 本地采集", "taskStatus")
        self.status.setWordWrap(False)
        toolbar.addWidget(self.status, 1)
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
        viewing_history = self.history_log_text is not None
        lines = self.history_log_text.splitlines() if viewing_history else self.logs[-100:]
        if self.warnings_only.isChecked():
            lines = [
                line for line in lines
                if line.startswith("警告 · ") or "  警告 · " in line or "  错误 · " in line
            ]
        self.log_text.setPlainText("\n".join(lines))
        self.current_log.setVisible(viewing_history)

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

    def _refresh_sources(self):
        self.source_rows = self.store.sources()
        self.source_names = self.store.source_labels()
        counts = self.store.source_counts()
        results = self.store.source_results()
        fill_table(self.source_table, [
            (self.source_names.get(repo, repo), "已启用" if enabled else "已停用",
             *counts.get(repo, (0, 0, 0)), results.get(repo, ("", "未读取", 0))[1])
            for repo, enabled in self.source_rows
        ])
        for index, (repo, _) in enumerate(self.source_rows):
            if repo in results:
                read_at, state, count = results[repo]
                self.source_table.item(index, 5).setToolTip(f"{read_at} · {state} · {count} 条候选")
        enabled_count = sum(enabled for _, enabled in self.source_rows)
        self.overview_sources.setText(f"已启用 {enabled_count} 个来源" if enabled_count else "请先启用或添加采集源。")
        self._update_start_buttons()

    def _update_source_actions(self):
        is_idle = not self._task_running()
        selected = bool(self.source_table.selectionModel().selectedRows())
        self.source_add.setEnabled(is_idle)
        self.source_edit.setEnabled(selected and is_idle)
        self.source_import.setEnabled(is_idle)
        self.source_toggle.setEnabled(selected and is_idle)
        self.source_remove.setEnabled(selected and is_idle)

    def _add_source(self, edit=False):
        index = self.source_table.currentRow()
        if self._task_running() or (edit and index < 0):
            return
        current = self.source_rows[index][0] if edit else None
        initial = (self.store.subscription_url(current) or current) if current else ""
        dialog = SourceDialog(self, initial=initial if edit else None)
        try:
            if not dialog.exec():
                return
            repo, url, content = dialog.value
        finally:
            dialog.deleteLater()
        if content is not None:
            self._import_nodes(content)
            return
        if edit:
            changed = self.store.edit_source(current, repo, url)
        elif url:
            changed = self.store.add_subscription(url)
        else:
            changed = self.store.add_source(repo)
        if not changed:
            QMessageBox.information(self, "检查来源", "这个来源已在采集源列表中。")
            return
        self._refresh_sources()

    def _import_nodes(self, text=None):
        if self._task_running():
            return
        if text is None:
            text, accepted = QInputDialog.getMultiLineText(
                self, "粘贴导入节点", "粘贴分享文字、节点链接、Base64 列表或 YAML / JSON 配置。"
            )
            if not accepted:
                return
        if not text.strip():
            return
        if len(text.encode("utf-8")) > MAX_FILE_BYTES:
            QMessageBox.warning(self, "内容过大", "粘贴内容请控制在 2 MiB 以内。")
            return
        try:
            rows = parse_nodes(text, "pasted.txt")
        except (ValueError, RecursionError):
            rows = []
        if not rows:
            QMessageBox.information(self, "没有检测到节点", "请检查复制内容。订阅地址可通过「添加采集源」保存。")
            return
        unique = {row[0]: row for row in rows}
        notice = f"识别到 {len(unique)} 条不同配置。导入后保存在本机。"
        if QMessageBox.question(self, "确认导入", notice) != QMessageBox.StandardButton.Yes:
            return
        inserted = self.store.add_nodes("粘贴导入", list(unique.values()))
        self._start_log()
        detail = f"识别 {len(unique)} 条，新增 {inserted} 条。"
        self._append_log(detail)
        self.store.record_task("粘贴导入", "已完成", detail, "\n".join(self.logs))
        self._refresh_sources()
        self._refresh_history()
        self._refresh_nodes()
        self._clear_node_scope()
        self.navigate(self.NODES)
        self.status.setText(detail)

    def _toggle_source(self):
        if (index := self.source_table.currentRow()) >= 0:
            repo, enabled = self.source_rows[index]
            self.store.set_source_enabled(repo, not enabled)
            self._refresh_sources()

    def _remove_source(self):
        if (index := self.source_table.currentRow()) < 0:
            return
        repo, _ = self.source_rows[index]
        name = self.source_names.get(repo, repo)
        answer = QMessageBox.question(self, "删除采集源", f"确认删除来源「{name}」？节点保存在节点管理。")
        if answer == QMessageBox.StandardButton.Yes:
            self.store.remove_source(repo)
            self._refresh_sources()

    def _save_format(self, index):
        self.preferred_format = index
        self.store.set_setting("verified_export_format", str(index))

    def _check_updates(self):
        if self._task_running():
            return
        self.update_status.setText("正在查询 GitHub 正式发布版本。")
        self.update_worker = UpdateWorker(self)
        self.update_worker.outcome.connect(self._update_outcome)
        self.update_worker.finished.connect(self._update_finished)
        self._update_start_buttons()
        self.update_worker.start()

    def _update_outcome(self, tag):
        self.release_tag = tag
        if not tag:
            self.update_status.setText("暂时无法查询更新。可稍后重试或打开 GitHub Releases。")
        elif version_tuple(tag) > version_tuple(__version__):
            self.update_status.setText(f"有新的正式版 {tag}，当前版本 {__version__}。")
        else:
            self.update_status.setText(f"当前版本 {__version__} · GitHub 最新正式版 {tag}。")

    def _update_finished(self):
        self.update_worker.deleteLater()
        self.update_worker = None
        self._update_start_buttons()
        if self.closing_after_task:
            self.close()

    def _open_releases(self):
        url = f"{RELEASES_PAGE}/tag/{self.release_tag}" if self.release_tag else RELEASES_PAGE
        QDesktopServices.openUrl(QUrl(url))

    def _task_running(self):
        return any(worker is not None for worker in (self.collection, self.entry_worker, self.cf_worker, self.update_worker))

    def _update_start_buttons(self):
        has_sources = any(enabled for _, enabled in self.source_rows)
        is_idle = not self._task_running()
        can_start = has_sources and is_idle
        self.home_start.setEnabled(can_start)
        self.home_start.setToolTip("" if has_sources else "请先在采集源中启用一个来源。")
        self.clear_history_button.setEnabled(is_idle)
        self.check_updates_button.setEnabled(is_idle)
        self._update_ip_actions()
        self._update_source_actions()
        self._update_entry_actions()
        self._refresh_dashboard()

    def _paint_stages(self, completed, current=None):
        for index, stage in enumerate(self.dashboard_stages):
            prefix = "✓  " if index < completed else "●  " if index == current else "○  "
            stage.setText(prefix + ("读取来源", "入口初筛", "真连验证")[index])
            stage.setProperty("stage", "done" if index < completed else "active" if index == current else "")
            stage.style().unpolish(stage)
            stage.style().polish(stage)

    def _dashboard_progress(self, step, title, detail, done, total):
        if not self.tracking_round:
            return
        if self.dashboard_active != step:
            self.dashboard_active = step
            self._paint_stages(step, step)
        self.phase.setText(("正在采集", "正在初筛", "正在真连")[step])
        self.overview.setText(title)
        self.counts.setText(detail)
        self.counts.show()
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(min(done, max(total, 1)))
        self.progress.show()
        self.home_start.hide()
        self.home_result.hide()
        self.home_auto_verify.hide()
        self.diagnosis.hide()
        self.stop.show()

    def _finish_dashboard(self, kind, note="", *, stages, issue=""):
        if not self.tracking_round:
            return
        self.dashboard_active = None
        self.dashboard_round.update(kind=kind, note=note, stages=stages, issue=issue)
        self.store.set_setting("dashboard_round", json.dumps(self.dashboard_round, ensure_ascii=False))
        self._refresh_dashboard()

    def _refresh_dashboard(self):
        fingerprints = self.dashboard_round.get("nodes")
        total, tested, reachable, verified, passed = self.store.dashboard_counts(fingerprints)
        round_kind = self.dashboard_round.get("kind")
        self.dashboard_caption.setText(
            "本轮采集与检测" if self.dashboard_active is not None else "最近一轮采集与检测" if fingerprints is not None else
            "本机节点概况" if total else "首次采集"
        )
        for widget, value in zip(self.dashboard_metrics, (
            total if total or (fingerprints is not None and round_kind) else None,
            reachable if tested else None,
            passed if verified else None,
        )):
            widget.setText("—" if value is None else str(value))
            widget.setEnabled(bool(value) and self.dashboard_active is None)
        if self.dashboard_active is not None:
            return
        self.progress.hide()
        self.stop.hide()
        self.home_start.show()
        self.home_auto_verify.setVisible(not round_kind)
        self.home_result.setEnabled(not self._task_running())
        self._paint_stages(self.dashboard_round.get("stages", 0))
        note = self.dashboard_round.get("note", "")
        issue = self.dashboard_round.get("issue", "")
        source_warning = self.dashboard_round.get("source_warning", "")
        problem = "\n".join(part for part in (source_warning, issue) if part)
        self.diagnosis_message.setText(problem)
        self.diagnosis.setVisible(bool(problem))
        self.phase.setText(round_kind or "本机运行")
        self.home_start.setText("重新采集" if round_kind else "开始采集")
        self.home_result.show()
        if not total and round_kind == "采集失败":
            title, action = "本轮没有采到节点", "检查采集源"
        elif round_kind == "等待检测" and total:
            title, action = f"{total} 条候选已保存", "继续检测"
        elif passed:
            title, action = f"找到 {passed} 个可用节点", "查看并导出"
        elif verified:
            title, action = "本轮暂无可用节点" if fingerprints is not None else "暂无可用节点", "查看未通过节点"
        elif reachable or (total and round_kind == "初筛完成" and self.store.verification_candidates(fingerprints)):
            title, action = "初筛完成，可以继续验证", "开始真连验证"
        elif total and tested and round_kind == "初筛完成":
            title, action = "本轮暂无可用节点", "查看未通过节点" if problem else "查看节点"
        elif total:
            title, action = f"{total} 条候选已保存", "查看节点"
        else:
            title, action = "采集并检测节点", ""
            note = note or "从已启用的来源采集，软件会自动检查节点入口。"
        self.overview.setText(title)
        if passed:
            note = (note + " " if note else "") + "勾选节点后，选择客户端并导出。"
        self.counts.setText(note)
        self.counts.setVisible(bool(self.counts.text()))
        self.home_result.setText(action)
        self.home_result.setVisible(bool(action))
        self.home_start.setProperty("role", "secondary" if action else "primary")
        self.home_start.style().unpolish(self.home_start)
        self.home_start.style().polish(self.home_start)

    def _open_dashboard_result(self):
        action = self.home_result.text()
        nodes = self.dashboard_round.get("nodes")
        if action == "检查采集源":
            self.navigate(self.SOURCES)
        elif action == "继续检测":
            self.tracking_round = True
            self.chain_protocol = self.auto_verify.isChecked()
            self.chain_candidates = nodes or []
            self.chain_proxy_confirmed = False
            self._start_entry_test(nodes, automatic=True)
        elif action == "开始真连验证":
            self._start_protocol_test(selected=nodes, dashboard=True)
        else:
            self._show_dashboard_nodes({"查看并导出": "passed", "查看未通过节点": "failed"}.get(action, "all"))

    def _stop_dashboard(self):
        self.stop.setEnabled(False)
        if self.collection is not None:
            self.stop_collection()
        else:
            self._stop_entry_test()

    def _set_collection_interval(self, minutes):
        self.store.set_setting("collection_interval", str(minutes))
        self.collection_timer.stop()
        if minutes:
            self.collection_timer.start(minutes * 60_000)

    def _scheduled_collection(self):
        if QApplication.activeModalWidget() is None:
            self.start_collection(scheduled=True)

    def start_collection(self, *, scheduled=False):
        repositories = [repo for repo, enabled in self.source_rows if enabled]
        if self._task_running() or not repositories:
            return
        if not scheduled:
            self.navigate(self.HOME)
        self.tracking_round = True
        self.dashboard_round = {"nodes": []}
        self.node_scope = None
        self.node_scope_clear.hide()
        self.chain_protocol = self.auto_verify.isChecked()
        self.chain_candidates = []
        self.chain_proxy_confirmed = False
        self._start_log()
        title = "开始定时采集" if scheduled else "开始采集"
        self._append_log(f"{title} · {len(repositories)} 个已启用来源。")
        self.counts.show()
        self._dashboard_progress(0, "正在读取采集源", f"已读取 0 / {len(repositories)} 个来源", 0, len(repositories))
        worker = CollectionWorker(self.store, repositories, self)
        self.collection = worker
        worker.progress.connect(self._collection_progress)
        worker.log.connect(self._append_log)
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
        self.status.setText(title)
        self._dashboard_progress(0, title, detail, step, self.progress.maximum())

    def _collection_outcome(self, state, inserted, duplicates, failures):
        detail = f"新增 {inserted} 条待检测，跳过 {duplicates} 条重复"
        if failures:
            detail += f"，{failures} 个来源失败"
        self.status.setText(detail)
        self._append_log(detail + "。")
        self.store.record_task("节点采集", state, detail, "\n".join(self.logs))
        self.stop.setEnabled(False)
        fingerprints = sorted(self.collection.task.seen)
        self.dashboard_round["nodes"] = fingerprints
        if failures:
            self.dashboard_round["source_warning"] = f"{failures} 个采集源读取失败，可在采集源页面查看最近读取结果。"
        heading = {"已完成": "采集完成", "失败": "采集失败", "已停止": "本轮已停止"}[state]
        self._finish_dashboard(heading, detail, stages=int(state == "已完成"))
        self._refresh_nodes()
        self.auto_test_entries = state == "已完成"
        if self.chain_protocol and self.auto_test_entries:
            self.chain_candidates = fingerprints
        elif not self.auto_test_entries:
            self.chain_protocol = False
        self._refresh_sources()
        self._refresh_history()

    def _release_collection(self):
        self.collection.deleteLater()
        self.collection = None
        self._update_start_buttons()
        if self.closing_after_task:
            self.close()
        elif self.auto_test_entries:
            self.auto_test_entries = False
            self._start_entry_test(automatic=True)
        else:
            self.tracking_round = False

    def _node_check_changed(self, item):
        if item.column() != 0:
            return
        fingerprint = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            self.checked_nodes.add(fingerprint)
        else:
            self.checked_nodes.discard(fingerprint)
        self._update_entry_actions()

    def _checked_fingerprints(self):
        checkboxes = (self.node_table.item(index, 0) for index in range(self.node_table.rowCount()))
        return [item.data(Qt.ItemDataRole.UserRole) for item in checkboxes if item.checkState() == Qt.CheckState.Checked]

    def _resize_node_checkbox_column(self):
        header = self.node_table.horizontalHeader()
        header.resizeSection(0, header.fontMetrics().horizontalAdvance("取消全选") + 24)

    def _toggle_visible_node_checks(self):
        count = self.node_table.rowCount()
        if not count:
            return
        checked = len(self._checked_fingerprints()) != count
        check_state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        with QSignalBlocker(self.node_table):
            for row_index in range(count):
                self.node_table.item(row_index, 0).setCheckState(check_state)
        fingerprints = {self.node_table.item(row_index, 0).data(Qt.ItemDataRole.UserRole) for row_index in range(count)}
        if checked:
            self.checked_nodes.update(fingerprints)
        else:
            self.checked_nodes.difference_update(fingerprints)
        self._update_entry_actions()

    def _update_entry_actions(self):
        idle = not self._task_running()
        selected = self._checked_fingerprints()
        all_checked = bool(selected) and len(selected) == self.node_table.rowCount()
        checkbox_header = self.node_table.horizontalHeaderItem(0)
        checkbox_header.setText("取消全选" if all_checked else "全选")
        checkbox_header.setToolTip(
            "取消勾选当前列表中的所有节点" if all_checked else "勾选当前列表中的所有节点"
        )
        self.test_pending.setEnabled(idle and self.store.pending_entry_count() > 0)
        self.test_selected.setEnabled(idle and bool(selected))
        self.verify_nodes.setEnabled(idle and self.node_table.rowCount() > 0)
        has_verified_selection = any(
            self.node_table.item(index, 0).checkState() == Qt.CheckState.Checked
            and self.node_table.item(index, self.VERIFICATION_COLUMN).data(Qt.ItemDataRole.UserRole)
            for index in range(self.node_table.rowCount())
        )
        self.export_verified.setEnabled(idle and has_verified_selection)
        self.node_selection.setText(
            f"已选 {len(selected)} 条 · 可导出其中真连通过的节点" if selected
            else "勾选真连通过的节点后可导出。"
        )
        self.favorite_selected.setEnabled(idle and bool(selected))
        self.remove_selected_nodes.setEnabled(idle and bool(selected))
        self.node_details.setEnabled(self.node_table.currentRow() >= 0)

    def _show_dashboard_nodes(self, mode):
        self.node_scope = self.dashboard_round.get("nodes")
        self.node_scope_clear.setVisible(self.node_scope is not None)
        self.favorites_only.setChecked(False)
        self.show_excluded.setChecked(mode in ("all", "failed"))
        self.node_filter.setCurrentIndex(self.node_filter.findData(mode))
        self._refresh_node_table()
        self.navigate(self.NODES)

    def _clear_node_scope(self):
        self.node_scope = None
        self.node_scope_clear.hide()
        self.node_filter.setCurrentIndex(0)
        self._refresh_node_table()

    def _favorite_nodes(self):
        selected = self._checked_fingerprints()
        if not selected or self._task_running():
            return
        add = not set(selected).issubset(self.store.favorites())
        self.store.set_favorites(selected, add)
        self._refresh_node_table()
        self.status.setText(f"已{'收藏' if add else '取消收藏'} {len(selected)} 条节点。")

    def _delete_nodes(self):
        selected = self._checked_fingerprints()
        if not selected or self._task_running():
            return
        notice = f"删除勾选的 {len(selected)} 条节点及其检测记录和收藏？"
        if QMessageBox.question(self, "删除本地节点", notice) != QMessageBox.StandardButton.Yes:
            return
        self.store.remove_nodes(selected)
        self.checked_nodes.difference_update(selected)
        self._refresh_nodes()
        self._refresh_sources()
        self.status.setText(f"已删除 {len(selected)} 条本地节点。")

    def _node_details(self):
        row = self.node_table.currentRow()
        if row < 0:
            return
        fingerprint = self.node_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        sources = self.store.node_source_labels([fingerprint])[fingerprint]
        tested, passed, last_passed = self.store.verification_stats(fingerprint)
        lines = [self.node_table.item(row, 1).text()]
        lines.append("来源 " + ("、".join(sources) if sources else "未记录"))
        lines.append(f"近期 {tested} 次真连，通过 {passed or 0} 次")
        lines.append("最近通过 " + (last_passed.replace("T", " ") if last_passed else "暂无"))
        observed = self.store.node_exit(fingerprint)
        if observed:
            address, country, timestamp = observed
            lines.append(f"最近出口 {address} · {country or '地区未知'} · {timestamp.replace('T', ' ')}")
        dialog = QMessageBox(self)
        dialog.setWindowTitle("节点详情")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText("\n".join(lines))
        dialog.exec()

    def _export_verified(self):
        links = self.store.verified_links(self._checked_fingerprints())
        if not links:
            QMessageBox.information(self, "暂无可导出节点", "请勾选真连通过的节点。")
            return
        dialog = VerifiedExportDialog(links, self, selected_count=len(self._checked_fingerprints()),
                                      preferred=self.preferred_format)
        dialog.exec()
        dialog.deleteLater()

    def _test_selected(self):
        selected = self._checked_fingerprints()
        if selected:
            self._start_entry_test(selected)

    def _start_entry_test(self, selected=None, automatic=False):
        if self._task_running():
            return
        if automatic and selected is None:
            selected = self.dashboard_round.get("nodes")
        candidates = self.store.entry_candidates(selected, pending_only=automatic)
        if not candidates:
            if automatic:
                self._append_log("本轮没有待检测的节点。")
                self._finish_protocol_chain()
            return

        sources = proxy_sources()
        if sources:
            self.entry_status.setText("等待确认代理设置后开始检测。")
            self.status.setText("等待确认是否继续入口检测")
            if not self._confirm_entry_test(sources):
                self.chain_protocol = False
                self.entry_status.setText("已暂缓检测。可以稍后从节点管理页重新开始。")
                self.status.setText("已暂缓入口检测")
                self._append_log("警告 · 检测到代理配置，用户暂缓入口检测。")
                self._finish_dashboard("等待检测", "候选已保存。可以调整网络后继续本轮检测。", stages=1)
                self.tracking_round = False
                return
            if automatic:
                self.chain_proxy_confirmed = True

        if not automatic:
            self._start_log()
        self.entry_log_start = len(self.logs)
        if sources:
            self._append_log("警告 · 检测到代理配置，本轮继续检测。")
        self._append_log(f"开始本机入口检测 · {len(candidates)} 条候选节点。")
        self.entry_status.setText(f"正在检测入口 · 已处理 0 / {len(candidates)} 条")
        self.status.setText("正在进行本机入口检测")
        self._dashboard_progress(1, "正在检查节点入口", f"已检测 0 / {len(candidates)} 条", 0, len(candidates))
        worker = EntryTestWorker(self.store, candidates, self)
        self._start_node_worker(worker, self._entry_progress, self._entry_outcome)

    def _start_node_worker(self, worker, progress, outcome):
        self.entry_worker = worker
        worker.progress.connect(progress)
        worker.outcome.connect(outcome)
        worker.finished.connect(self._release_entry_test)
        self._update_start_buttons()
        self.stop_entry.setEnabled(True)
        self.stop.setEnabled(True)
        worker.start()

    def _finish_protocol_chain(self):
        candidates = self.chain_candidates
        enabled = self.chain_protocol
        self.chain_protocol = False
        self.pending_protocol = False
        self.chain_candidates = []
        if enabled and candidates:
            self._start_protocol_test(selected=candidates, automatic=True)
        else:
            self.tracking_round = False

    def _start_protocol_test(self, *, selected=None, automatic=False, dashboard=False):
        if self._task_running():
            return
        scope = selected if automatic or dashboard else self._checked_fingerprints() or self.node_scope
        candidates = self.store.verification_candidates(scope)
        if not candidates:
            if automatic:
                self._append_log("本轮没有符合条件的候选可做真连。")
                self._finish_dashboard("检测完成", "本轮没有符合条件的候选可继续真连。", stages=2)
                self.tracking_round = False
            else:
                QMessageBox.information(self, "没有待精选节点", "请先检测入口，或勾选入口可达的节点重新验证。")
            return
        core = bundled_core()
        if not core.is_file():
            if automatic:
                self._finish_dashboard("真连暂未开始", stages=2, issue="缺少检测核心，请完整解压节点航线发行包。")
                self.tracking_round = False
            else:
                QMessageBox.warning(self, "缺少检测核心", "请完整解压节点航线发行包后运行。")
            return
        notice = f"将通过 {len(candidates)} 条候选节点访问 {PROBE_HOST}，使用临时本机进程进行验证。"
        check_exit = self.check_exit.isChecked()
        if check_exit:
            notice += f"\n通过后将访问 {TRACE_HOST} 识别出口。"
        sources = proxy_sources()
        if sources:
            notice += "\n检测到系统代理配置，TUN 或 VPN 可能影响结果。"
        if not automatic or (sources and not self.chain_proxy_confirmed):
            proceed = QMessageBox.question(
                self, "开始真连精选", notice,
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
            )
            if proceed != QMessageBox.StandardButton.Ok:
                if automatic:
                    self._finish_dashboard("初筛完成", "可稍后启动真连验证。", stages=2)
                    self.tracking_round = False
                return
        if dashboard:
            self.tracking_round = True
            if scope is None:
                self.dashboard_round["nodes"] = [row[0] for row in candidates]
        if not automatic:
            self._start_log()
        log_start = len(self.logs)
        self._append_log(f"开始真连精选 · {len(candidates)} 条 · {PROBE_HOST}")
        self._protocol_progress(0, len(candidates), 0)
        worker = ProtocolTestWorker(self.store, candidates, core, self, check_exit=True) if check_exit else ProtocolTestWorker(
            self.store, candidates, core, self
        )
        self.protocol_log_start = log_start
        self._start_node_worker(worker, self._protocol_progress, self._protocol_outcome)

    def _confirm_entry_test(self, sources):
        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setWindowTitle("检测到代理配置")
        dialog.setText("已配置" + "、".join(sources) + "。")
        dialog.setInformativeText(
            "入口检测从本机发起 TCP 连接。如果正在使用 TUN 或 VPN，结果可能受当前线路影响。"
            "可以继续检测，也可以调整网络后再测。"
        )
        proceed = dialog.addButton("继续检测", QMessageBox.ButtonRole.AcceptRole)
        later = dialog.addButton("稍后检测", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(later)
        dialog.setEscapeButton(later)
        dialog.exec()
        return dialog.clickedButton() is proceed

    def _stop_entry_test(self):
        if self.entry_worker is not None:
            self.stop_entry.setEnabled(False)
            self.entry_worker.cancel()
            self.entry_status.setText("正在结束检测，已完成的结果会保留。")

    def _protocol_progress(self, done, total, passed):
        if self.stop_entry.isEnabled() or done == 0:
            detail = f"真连精选 · 已处理 {done} / {total} 条，通过 {passed} 条"
            self.entry_status.setText(detail)
            self.status.setText(detail)
            self._dashboard_progress(2, "正在验证节点能否使用", f"已验证 {done} / {total} 条，通过 {passed} 条",
                                     done, total)

    def _protocol_outcome(self, state, done, total, passed):
        detail = f"真连精选{state} · 已处理 {done} / {total} 条，通过 {passed} 条"
        self.entry_status.setText(detail)
        self.status.setText(detail)
        self._append_log(detail)
        task = self.entry_worker.task
        tls_errors = sum(result.status == "tls_init" for result in task.results.values())
        if tls_errors:
            self._append_log(f"错误 · {tls_errors} 条因本机 HTTPS 环境初始化失败而未完成真连。")
        details = []
        for fingerprint, _, protocol, host, port in task.candidates:
            result = task.results.get(fingerprint)
            if result:
                latency = f" · {result.latency_ms} ms" if result.latency_ms is not None else ""
                details.append(f"{entry_address(host, port)} · {protocol} · {VERIFY_LABELS[result.status]}{latency}")
        self.store.record_task("真连精选", state, detail, "\n".join(self.logs[self.protocol_log_start:] + details))
        self.stop_entry.setEnabled(False)
        failed = Counter(result.status for result in task.results.values() if result.status != "passed")
        issue = ""
        if failed and not passed:
            issue = "本轮真连结果 · " + "，".join(f"{VERIFY_LABELS[key]} {count} 条" for key, count in failed.items())
        heading = {"已完成": "检测完成", "失败": "真连未完成", "已停止": "本轮已停止"}[state]
        self._finish_dashboard(heading, f"已验证 {done} / {total} 条。", stages=3 if state == "已完成" else 2, issue=issue)
        self.tracking_round = False
        self._refresh_nodes()
        self._refresh_sources()
        self._refresh_history()

    def _entry_progress(self, done, total, reachable):
        if self.stop_entry.isEnabled():
            detail = f"入口检测 · 已处理 {done} / {total} 条，可达 {reachable} 条"
            self.entry_status.setText(detail)
            self.status.setText(detail)
            self._dashboard_progress(1, "正在检查节点入口", f"已检测 {done} / {total} 条，通过 {reachable} 条",
                                     done, total)

    def _entry_outcome(self, state, done, total, reachable):
        task = self.entry_worker.task
        excluded_count = len(task.excluded)
        detail = f"入口检测{state} · 已处理 {done} / {total} 条，可达 {reachable} 条，排除 {excluded_count} 条"
        self.entry_status.setText(detail)
        self.status.setText(detail)
        self._append_log(("错误 · " if state == "失败" else "") + detail + "。")
        history = self.logs[self.entry_log_start:]
        if task.excluded:
            history.append(f"警告 · 本轮已排除 {excluded_count} 条节点")
            history.extend(
                f"警告 · {entry_address(host, port)} · {protocol} · {STATUS_LABELS[task.excluded[fingerprint]]}"
                for fingerprint, _, protocol, host, port in task.candidates
                if fingerprint in task.excluded
            )
        self.store.record_task("本机入口检测", state, detail, "\n".join(history))
        self.stop_entry.setEnabled(False)
        heading = {"已完成": "初筛完成", "失败": "初筛未完成", "已停止": "本轮已停止"}[state]
        issue = f"入口初筛排除 {excluded_count} 条，可在任务记录查看原因。" if excluded_count and not reachable else ""
        self._finish_dashboard(heading, f"已检测 {done} / {total} 条。", stages=2 if state == "已完成" else 1, issue=issue)
        self._refresh_nodes()
        self._refresh_sources()
        self._refresh_history()
        self.pending_protocol = self.chain_protocol and state == "已完成"

    def _release_entry_test(self):
        self.entry_worker.deleteLater()
        self.entry_worker = None
        self._update_start_buttons()
        if self.closing_after_task:
            self.close()
        elif self.pending_protocol:
            self._finish_protocol_chain()
        elif self.chain_protocol:
            self.chain_protocol = False
            self.tracking_round = False
        else:
            self.tracking_round = False

    def _refresh_nodes(self):
        self._refresh_dashboard()
        self._refresh_node_table()

    def _sort_entry_latency(self, column):
        if column == 0:
            self._toggle_visible_node_checks()
        elif column == self.ENTRY_LATENCY_COLUMN:
            self.latency_descending = self.latency_descending is False
            self.protocol_descending = None
            self._refresh_node_table()
        elif column == self.VERIFICATION_COLUMN:
            self.protocol_descending = self.protocol_descending is False
            self.latency_descending = None
            self._refresh_node_table()
        header = self.node_table.horizontalHeader()
        protocol = self.protocol_descending is not None
        descending = self.protocol_descending if protocol else self.latency_descending
        order = Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder
        header.setSortIndicator(self.VERIFICATION_COLUMN if protocol else self.ENTRY_LATENCY_COLUMN, order)
        header.setSortIndicatorShown(descending is not None)

    def _refresh_node_table(self):
        mode = self.node_filter.currentData()
        nodes = self.store.entry_overview(
            latency_descending=self.latency_descending, protocol_sort=self.protocol_descending,
            include_excluded=self.show_excluded.isChecked() or mode == "failed",
            include_verification=True, verified_only=mode == "passed",
            favorites_only=self.favorites_only.isChecked(), fingerprints=self.node_scope, result_filter=mode,
        )
        if mode == "passed":
            self.node_empty.setText("当前没有真连通过的节点。可切到「初筛通过」继续检测。")
        elif mode == "failed":
            self.node_empty.setText("当前没有未通过的记录。")
        elif not self.show_excluded.isChecked():
            self.node_empty.setText("当前列表没有节点。可开始采集，或勾选「显示已排除节点」。")
        else:
            self.node_empty.setText("还没有采集结果。请先开始采集。")
        self.node_empty.setVisible(not nodes)
        self.node_table.blockSignals(True)
        try:
            self.node_table.clearSelection()
            rows = []
            favorite = self.store.favorites()
            sources = self.store.node_source_labels([node[0] for node in nodes])
            for node in nodes:
                status, latency = node[-2:]
                if not verification_ready(node[5], node[1]):
                    status, latency = None, None
                result = VERIFY_LABELS.get(status, "待真连")
                if latency is not None:
                    result += f" · {latency} ms"
                address, proto, repo, delay, entry = node_columns(node)
                available = sources[node[0]]
                source = available[0] if available else repo
                if len(available) > 1:
                    source += f" +{len(available)-1}"
                rows.append(("", "★ " + address if node[0] in favorite else address, proto, source, delay, entry, result))
            fill_table(self.node_table, rows)
            for index, node in enumerate(nodes):
                fingerprint = node[0]
                item = self.node_table.item(index, 0)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                item.setData(Qt.ItemDataRole.UserRole, fingerprint)
                state = Qt.CheckState.Checked if fingerprint in self.checked_nodes else Qt.CheckState.Unchecked
                item.setCheckState(state)
                verified = verification_ready(node[5], node[1]) and node[-2] == "passed"
                self.node_table.item(index, self.VERIFICATION_COLUMN).setData(Qt.ItemDataRole.UserRole, verified)
                if verified:
                    self.node_table.item(index, self.VERIFICATION_COLUMN).setForeground(QColor("#14664c"))
                self.node_table.item(index, 1).setToolTip(self.node_table.item(index, 1).text())
        finally:
            self.node_table.blockSignals(False)
        self._update_entry_actions()

    def _cf_plan(self):
        preset = PLANS[self.cf_mode.currentIndex()]
        try:
            return TestPlan(**json.loads(self.store.setting("cf_plan_" + preset.name, "{}")))
        except (TypeError, ValueError):
            return preset

    def _edit_cf_plan(self):
        plan = self._cf_plan()
        dialog = SpeedOptionsDialog(plan, self)
        if dialog.exec():
            self.store.set_setting("cf_plan_" + plan.name, json.dumps(asdict(dialog.updated(plan))))
            self._refresh_cf_table()
        dialog.deleteLater()

    def _first_cf_page(self):
        self.cf_page = 0
        self._refresh_cf_table()

    def _move_cf_page(self, delta):
        self.cf_page += delta
        self._refresh_cf_table()

    def _cf_view_changed(self):
        board = self.cf_view.currentIndex() == 1
        self.cf_sort, self.cf_descending = ("speed", True) if board else ("recommend", False)
        self.cf_filter.blockSignals(True)
        self.cf_filter.clear()
        self.cf_filter.addItems(
            ("全部", "电信", "联通", "移动", "多线", "IPv6") if board else ("全部", "IPv4", "IPv6")
        )
        self.cf_filter.blockSignals(False)
        self.cf_filter.setVisible(self.cf_view.currentIndex() != 0)
        self._first_cf_page()

    def _visible_cf(self):
        current = self.cf_filter.currentText()
        if self.cf_view.currentIndex() == 0:
            return list(self.cf_auto)
        if self.cf_view.currentIndex() == 1:
            return [address for address, row in self.cf_board.items() if current == "全部" or row.line == current]
        return [
            address for address in self.cf_candidates
            if current == "全部" or (":" in address) == (current == "IPv6")
        ]

    def _cf_check_changed(self, item):
        if item.column() != 0:
            return
        selection = self.cf_selected[self.cf_view.currentText()]
        address = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            selection.add(address)
        else:
            selection.discard(address)
        self._update_ip_actions()

    def _selected_cf(self):
        selection = self.cf_selected[self.cf_view.currentText()]
        return [address for address in self._visible_cf() if address in selection]

    @staticmethod
    def _cf_fields(result):
        return (
            result.colo or "—", f"{result.latency} ms" if result.latency is not None else "—",
            f"{result.failure_rate:.0%}" if result.failed is not None else "—",
            f"{result.speed:.2f} MB/s" if result.speed is not None else "—",
            result.status, result.checked_at.replace("T", " ")[:19] or "—",
        )

    @staticmethod
    def _board_fields(result):
        return (
            result.colo or "—", f"{result.latency} ms" if result.latency is not None else "—",
            f"{result.failed:.1%}" if result.failed is not None else "—",
            f"{result.speed:.2f} MB/s" if result.speed is not None else "—", "来源参考",
            result.checked_at or "—",
        )

    def _sort_cf_table(self, column):
        keys = {5: "latency", 6: "failed", 7: "speed"}
        if self.cf_view.currentIndex() != 1:
            keys[1] = "recommend"
        if column not in keys:
            return
        key = keys[column]
        self.cf_descending = not self.cf_descending if self.cf_sort == key else key == "speed"
        self.cf_sort = key
        self._first_cf_page()

    def _refresh_cf_table(self):
        board = self.cf_view.currentIndex() == 1
        auto = self.cf_view.currentIndex() == 0
        source = self.cf_board if board else self.cf_auto if auto else self.cf_results
        results = [source.get(address, IpResult(address)) for address in self._visible_cf()]
        key = "failure_rate" if not board and self.cf_sort == "failed" else self.cf_sort
        recommended = [] if board else recommendation_order(results)
        ranks = {r.address: i for i, r in enumerate(recommended, 1)}
        if key == "recommend":
            ranked = recommended[::-1] if self.cf_descending else recommended.copy()
            ranked.extend(sort_candidates([r for r in results if r.address not in ranks], "speed", True))
        else:
            ranked = sort_candidates(results, key, self.cf_descending)
        pages = max(1, (len(ranked) + 99) // 100)
        self.cf_page = min(max(0, self.cf_page), pages - 1)
        offset = self.cf_page * 100
        ranked = ranked[offset:offset + 100]
        for control in (self.cf_prev, self.cf_next, self.cf_page_label):
            control.setVisible(pages > 1)
        self.cf_prev.setEnabled(self.cf_page > 0)
        self.cf_next.setEnabled(self.cf_page + 1 < pages)
        self.cf_page_label.setText(f"{self.cf_page + 1} / {pages}")
        selected = self.cf_selected[self.cf_view.currentText()]
        header = self.ip_table.horizontalHeader()
        column = {"recommend": 1, "latency": 5, "failed": 6, "speed": 7}[self.cf_sort]
        order = Qt.SortOrder.DescendingOrder if self.cf_descending else Qt.SortOrder.AscendingOrder
        header.setSortIndicator(column, order)
        header.setSortIndicatorShown(True)
        rank_header = self.ip_table.horizontalHeaderItem(1)
        rank_header.setText("排名" if board else "智能推荐")
        rank_header.setToolTip("来源数据，未在本机复测" if board else
                               "点击按综合名次排序。下载越快、延迟越低、连接越稳定，排名越靠前。")
        self.ip_table.horizontalHeaderItem(5).setText("来源延迟" if board else "TCP 延迟")
        self.ip_table.horizontalHeaderItem(6).setText("来源丢包率" if board else "TCP 失败率")
        self.ip_table.horizontalHeaderItem(9).setText("来源更新时间" if board else "本机测试时间")
        self.ip_table.setColumnHidden(3, not board)
        self.ip_table.setColumnHidden(9, not board)
        self.ip_table.blockSignals(True)
        try:
            fill_table(self.ip_table, [
                ("", offset + rank if board else ranks.get(result.address, "—"), result.address,
                 result.line if board else "—", *(self._board_fields(result) if board else self._cf_fields(result)))
                for rank, result in enumerate(ranked, 1)
            ])
            for index, result in enumerate(ranked):
                item = self.ip_table.item(index, 0)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                item.setData(Qt.ItemDataRole.UserRole, result.address)
                if not board:
                    tip = f"端口 {result.port}"
                    if result.checked_at:
                        tip += f" · TCP 测试 {result.attempts} 次 · {self._cf_fields(result)[-1]}"
                    self.ip_table.item(index, 8).setToolTip(tip)
                    self.ip_table.item(index, 2).setToolTip(tip)
                    if result.qualified:
                        self.ip_table.item(index, 8).setForeground(QColor("#14664c"))
                item.setCheckState(Qt.CheckState.Checked if result.address in selected else Qt.CheckState.Unchecked)
        finally:
            self.ip_table.blockSignals(False)
        if board:
            self.ip_help.setText("显示导入的参考指标。勾选 IP 后加入本机待测。")
        elif auto:
            plan = self._cf_plan()
            summary = ("上轮 · " + self.cf_summary) if self.cf_summary else "点击开始优选，自动筛选当前网络下的高速 IP。"
            self.ip_help.setText(f"随机抽取 {plan.pool_size:,} 个 IPv4 · 最低 {plan.min_speed:g} MB/s · 目标 {plan.target} 个\n{summary}")
        else:
            self.ip_help.setText(f"共 {len(results)} 个候选 · {len(ranks)} 个达标。勾选后只测所选 IP。")
        self._update_ip_actions()

    def _update_ip_actions(self):
        idle = not self._task_running()
        board = self.cf_view.currentIndex() == 1
        auto = self.cf_view.currentIndex() == 0
        selected = self._selected_cf()
        for control in (self.cf_options, self.cf_mode, self.apply_ip, self.cf_save):
            control.setVisible(not board)
        self.cf_options.setEnabled(idle)
        self.cf_mode.setEnabled(idle)
        self.test_ips_button.setText("开始优选" if auto else "测试所选" if selected else "测试全部")
        self.test_ips_button.setVisible(not board)
        self.test_ips_button.setEnabled(idle and (auto or bool(self._visible_cf())))
        self.cf_stop.setEnabled(self.cf_worker is not None)
        self.cf_import.setEnabled(idle)
        self.cf_view.setEnabled(idle)
        self.cf_enqueue.setVisible(board)
        self.cf_enqueue.setEnabled(idle and bool(selected))
        self.cf_copy.setEnabled(bool(selected))
        self.cf_save.setEnabled(not board and bool(selected))
        source = self.cf_auto if auto else self.cf_results
        self.apply_ip.setEnabled(idle and not board and len(selected) == 1 and selected[0] in source
                                 and source[selected[0]].qualified)

    def _import_cf(self):
        if self._task_running():
            return
        board = self.cf_view.currentIndex() == 1
        if board:
            line, accepted = QInputDialog.getItem(
                self, "候选线路", "选择来源标注的线路", ("电信", "联通", "移动", "多线", "IPv6"), editable=False
            )
            if not accepted:
                return
        instructions = (
            "每行粘贴一条 IP，或填写 CSV：IP,延迟毫秒,丢包百分比,下载 MB/s,机房,更新时间。"
            if board else "粘贴 IP 或 CIDR 网段。可按行、空格或逗号分隔。"
        )
        text, accepted = QInputDialog.getMultiLineText(self, "导入 Cloudflare 候选", instructions)
        if not accepted:
            return
        if board:
            records, skipped = parse_board(text, line)
            addresses, capped = [row.address for row in records], False
        else:
            addresses, skipped, capped = parse_candidates(text)
        if not addresses:
            QMessageBox.information(self, "没有可导入的地址", "请填写 Cloudflare 官方代理网段内的 IP 或 CIDR。")
            return
        if board:
            self.cf_board.update((row.address, row) for row in records)
            self.store.set_setting("cf_ip_board", json.dumps([asdict(row) for row in self.cf_board.values()], ensure_ascii=False))
        else:
            self._add_cf_candidates(addresses)
            self.cf_view.setCurrentIndex(2)
            self.cf_filter.setCurrentIndex(0)
            self.cf_selected["手动导入"] = set(addresses)
        self._first_cf_page()
        note = f"读取 {len(addresses)} 条候选，跳过 {skipped} 个错误或非 Cloudflare 项目。"
        if capped or (not board and len(self.cf_candidates) == MAX_CANDIDATES):
            note += f"本机单轮最多测试 {MAX_CANDIDATES} 条。"
        self.status.setText(note)

    def _add_cf_candidates(self, addresses):
        self.cf_candidates = list(dict.fromkeys([*addresses, *self.cf_candidates]))[:MAX_CANDIDATES]
        self.cf_results = {address: result for address, result in self.cf_results.items() if address in self.cf_candidates}
        self.store.set_setting("cf_ip_candidates", json.dumps(self.cf_candidates))
        self._save_cf_results()

    def _save_cf_results(self):
        self.store.set_setting("cf_ip_results", json.dumps([asdict(row) for row in self.cf_results.values()], ensure_ascii=False))

    def _queue_cf(self):
        selected = self._selected_cf()
        self._add_cf_candidates(selected)
        self.cf_selected["手动导入"] = set(selected)
        self.cf_view.setCurrentIndex(2)
        self.status.setText("已加入本机候选，可开始测速。")

    def _copy_cf(self):
        QApplication.clipboard().setText("\n".join(self._selected_cf()))
        self.status.setText("已复制勾选的 IP。")

    def _save_cf(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出本机测速结果", "Cloudflare-IP.csv", "CSV (*.csv)")
        if not path:
            return
        buffer = io.StringIO()
        output = csv.writer(buffer)
        source = self.cf_auto if self.cf_view.currentIndex() == 0 else self.cf_results
        output.writerow(("IP", "端口", "机房", "TCP 延迟", "TCP 失败率", "下载速度", "状态", "测试时间"))
        for address in self._selected_cf():
            result = source.get(address, IpResult(address))
            output.writerow((address, result.port, *self._cf_fields(result)))
        data = buffer.getvalue().encode("utf-8-sig")
        target = QSaveFile(path)
        if not target.open(QIODevice.OpenModeFlag.WriteOnly) or target.write(data) != len(data) or not target.commit():
            QMessageBox.warning(self, "保存失败", target.errorString())
            return
        self.status.setText("已导出本机测速结果。")

    def test_ips(self):
        if self._task_running() or self.cf_view.currentIndex() == 1:
            return
        auto = self.cf_view.currentIndex() == 0
        plan = self._cf_plan()
        addresses = random_candidates(plan) if auto else self._selected_cf() or self._visible_cf()
        if not addresses:
            return
        sources = proxy_sources()
        notice = (f"{plan.name} · {len(addresses):,} 个候选 · 端口 {plan.port}\n"
                  f"每个地址最多连接 {plan.attempts} 次。下载速度至少 {plan.min_speed:g} MB/s，"
                  f"目标 {plan.target} 个。{'达标后再测一次，取较低速度。' if plan.repeat else ''}\n"
                  f"从 {SPEED_HOST} 下载样本，最多 {plan.budget_mb} MB（另有网络开销）。"
                  f"最多运行约 {plan.minutes} 分钟，可随时停止。")
        if sources:
            notice += "\n检测到代理配置，TUN 或 VPN 可能影响结果。"
        if not self._confirm_cf("开始本机测速", notice):
            return
        self.cf_progress.setRange(0, len(addresses))
        self.cf_progress.setValue(0)
        self.cf_progress.show()
        self._start_cf_worker(CfIpTest(addresses, plan=plan), "Cloudflare 本机测速",
                              f"{plan.name} · {len(addresses)} 条候选 · 最低 {plan.min_speed:g} MB/s")

    def _confirm_cf(self, title, text):
        return QMessageBox.question(
            self, title, text, QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) == QMessageBox.StandardButton.Ok

    def _start_cf_worker(self, task, name, detail):
        self._start_log()
        self._append_log(f"开始{name} · {detail}")
        self.status.setText(f"正在进行{name}")
        self.cf_worker = CloudflareWorker(task, self)
        self.cf_worker.progress.connect(self._cf_progress)
        self.cf_worker.outcome.connect(self._cf_outcome)
        self.cf_worker.finished.connect(self._cf_finished)
        self._update_start_buttons()
        self.cf_worker.start()

    def _cancel_cf(self):
        if self.cf_worker is not None:
            self.cf_worker.cancel()
            self.cf_stop.setEnabled(False)
            self.status.setText("正在停止优选，请稍候。")

    def _cf_progress(self, phase, done, total):
        if not self.cf_stop.isEnabled():
            return
        self.status.setText(f"{phase} · {done} / {total}")
        self.cf_progress.setRange(0, total)
        self.cf_progress.setValue(done)

    def _cf_outcome(self, state):
        task = self.cf_worker.task
        if isinstance(task, CfIpTest):
            name = "Cloudflare 本机测速"
            self.cf_progress.hide()
            summary = (f"初筛 {len(task.results):,} 个，下载测试 {task.downloaded} 个，"
                       f"达标 {task.passed} 个 · {task.reason or state}")
            if self.cf_view.currentIndex() == 0 and state != "已完成" and not task.passed:
                summary += "，保留上轮结果"
            elif self.cf_view.currentIndex() == 0:
                self.cf_auto = {a: r for a, r in task.results.items()
                                if r.status not in ("入口不可达", "延迟过高", "连接不稳定", "初筛通过")}
                self.cf_selected["自动优选"].clear()
                self.cf_summary = summary
                self.store.set_setting("cf_auto_summary", summary)
                self.store.set_setting("cf_auto_results", json.dumps([asdict(r) for r in self.cf_auto.values()]))
            else:
                self.cf_results.update(task.results)
                self._save_cf_results()
            self.cf_sort, self.cf_descending = "recommend", False
            self._first_cf_page()
            detail = f"{name}{state} · {summary}"
            lines = [f"下载样本 {task.used_bytes / 1_000_000:.2f} MB"]
            lines.extend(f"{key} · {count} 个" for key, count in Counter(
                row.status for row in task.results.values()).items())
        else:
            name = "入口优选复测"
            detail, lines = self._render_cf_comparison(task, state)
        self.status.setText(detail)
        self._append_log(detail)
        self.store.record_task(name, state, detail, "\n".join(self.logs + lines))
        self._refresh_history()

    def _cf_finished(self):
        self.cf_worker.deleteLater()
        self.cf_worker = None
        self._update_start_buttons()
        if self.closing_after_task:
            self.close()

    def _apply_ip(self):
        selected = self._selected_cf()
        if len(selected) != 1 or self._task_running():
            return
        core = bundled_core()
        if not core.is_file():
            QMessageBox.warning(self, "缺少检测核心", "请完整解压节点航线发行包后运行。")
            return
        rows = [node for node in self.store.entry_overview(limit=250) if node[1] in {"vless", "trojan", "vmess"}]
        pasted = "粘贴自有 Worker 或 VPS 节点链接"
        choices = [pasted, *(f"{i}. {entry_address(node[2], node[3])} · {node[1]}" for i, node in enumerate(rows, 1))]
        choice, accepted = QInputDialog.getItem(self, "选择要复测的节点", "节点", choices, editable=False)
        if not accepted:
            return
        if choice == pasted:
            uri, accepted = QInputDialog.getText(self, "粘贴节点", "支持使用 Cloudflare 的 VLESS、VMess 或 Trojan 链接")
            if not accepted or not uri.strip():
                return
            uri = uri.strip()
        else:
            fingerprint = rows[choices.index(choice) - 1][0]
            uri = self.store.entry_candidates([fingerprint])[0][1]
        notice = f"对照原节点和 {selected[0]}，各做 {SAMPLES} 次真连。兼容检查通过后开始。"
        if proxy_sources():
            notice += "\n检测到代理配置，TUN 或 VPN 可能影响结果。"
        if not self._confirm_cf("开始对照复测", notice):
            return
        self.cf_variant = ""
        self.comparison.hide()
        self._start_cf_worker(CfComparison(uri, selected[0], core), "入口优选复测", selected[0])

    def _render_cf_comparison(self, task, state):
        self.comparison.show()
        self.export_fast.hide()
        if state != "已完成":
            detail = f"入口优选复测{state}"
            self.comparison_title.setText(detail)
            self.comparison_result.setText(task.error or "本次复测未完成。")
            return detail, [task.error] if task.error else []
        before, previous, after, optimized, improved = compare_verdict(task.original_results, task.optimized_results)
        previous_ms = f"{previous} ms" if previous is not None else "—"
        optimized_ms = f"{optimized} ms" if optimized is not None else "—"
        detail = (f"原节点 {before}/{SAMPLES} · {previous_ms}；"
                  f"优选入口 {after}/{SAMPLES} · {optimized_ms}")
        title = "复测有改善，可以保留优化副本" if improved else "建议保留原节点"
        self.comparison_title.setText(title)
        self.comparison_result.setText(f"{task.address} · {detail}（真连耗时中位数）")
        if improved:
            self.cf_variant = task.optimized
            self.export_fast.show()
        lines = ["原节点 · " + "、".join(VERIFY_LABELS.get(row.status, row.status) for row in task.original_results),
                 "优选入口 · " + "、".join(VERIFY_LABELS.get(row.status, row.status) for row in task.optimized_results)]
        return f"入口优选复测 · {detail}", lines

    def _export_cf_variant(self):
        if self.cf_variant:
            dialog = VerifiedExportDialog([self.cf_variant], self, selected_count=1, preferred=self.preferred_format)
            dialog.exec()
            dialog.deleteLater()

    def _refresh_history(self):
        self.history = self.store.recent_tasks()
        fill_table(self.history_table, [
            (task["ended_at"], task["name"], task["status"], task["detail"])
            for task in self.history
        ])
        self.history_empty.setVisible(not self.history)
        self.history_table.setVisible(bool(self.history))
        self.overview_recent.setText(
            f"{self.history[0]['name']} · {self.history[0]['status']}" if self.history else "还没有任务记录"
        )
        self.overview_history.setVisible(bool(self.history))
        self._update_history_actions()

    def _update_history_actions(self):
        self.history_log.setEnabled(self.history_table.currentRow() >= 0)

    def _open_history(self):
        index = self.history_table.currentRow()
        if index >= 0:
            self.history_log_text = self.history[index]["log"]
            self._render_logs()
            self.log_toggle.setChecked(True)

    def _clear_history(self):
        if self._task_running():
            return
        notice = "清除本机任务日志和用于统计的逐次真连历史？节点和最新检测结果会保留。"
        if QMessageBox.question(self, "清除任务历史", notice) != QMessageBox.StandardButton.Yes:
            return
        self.store.clear_history()
        self._start_log()
        self._refresh_history()
        self.status.setText("任务历史已清除。")

    def closeEvent(self, event):
        if self._task_running():
            self.closing_after_task = True
            self.stop_collection()
            self._stop_entry_test()
            self._cancel_cf()
            self.status.setText("正在结束当前任务，请稍候。")
            event.ignore()
            return
        super().closeEvent(event)
