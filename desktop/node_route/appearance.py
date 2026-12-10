import sys
from functools import cache
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication


STANDARD_TEXT_SIZE = 16
LARGE_TEXT_SIZE = 18


STYLE = """
QWidget { color: #17243a; }
#workspace { background: qlineargradient(x1:0,y1:0,x2:1,y2:0.8,
    stop:0 #dfe8ff, stop:0.58 #e6f1f5, stop:1 #d9efec); }
QDialog, QMenu { background: #fff; }
#rail { background: rgba(249,251,255,210); border-right: 1px solid #d9e3f2; }
#railTitle { font-size: @brand@px; font-weight: 700; }
#railSubtitle, #subtle, #pageDescription { color: #34445e; }
#subtle, #pageDescription { font-weight: 500; }
#railSubtitle { font-size: @small@px; }
#rail QPushButton { background: transparent; color: #354661; border-color: transparent;
    text-align: left; padding: 9px 9px; }
#rail QPushButton:hover { background: #edf2fc; }
#rail QPushButton:checked { background: #e1e9ff; color: #284bc1; font-weight: 700; }
#rail QPushButton:focus { border-color: #3359df; }
#pages, #pageScroll, #pageScroll > QWidget, #page { background: transparent; }
#pageTitle { font-size: @title@px; font-weight: 700; }
#dialogTitle, #heroTitle { font-size: @heading@px; font-weight: 700; }
#sectionTitle { font-size: @section@px; font-weight: 650; }
#phaseLabel { color: #345bc8; font-weight: 600; }
#panel, #metricCard { background: #fff; border: 1px solid #d9e3f2; border-radius: 13px; }
#panel QLabel, #metricCard QLabel { background: transparent; }
#stagePanel { background: #f3f6fc; border: 1px solid #dce5f2; border-radius: 10px; }
#stagePanel QLabel { background: transparent; color: #374967; font-weight: 500; padding: 4px 6px; }
#stagePanel QLabel[stage="active"] { color: #284bc1; background: #e4ebff; border-radius: 6px; }
#stagePanel QLabel[stage="done"] { color: #14664c; }
#metricValue { font-size: @metric@px; font-weight: 700; }
#metricValueGood { font-size: @metric@px; font-weight: 700; color: #3054d2; }
#metricCaption { color: #283954; font-weight: 600; }
#metricCard QPushButton { text-align: left; border-color: transparent; background: transparent; padding: 0; }
#metricCard QPushButton:hover { color: #284bc1; }
#metricCard QPushButton:focus { border-color: #3359df; }
#metricCard QPushButton:disabled { color: #4e5e77; }
QPushButton, QComboBox, QLineEdit, QPlainTextEdit { background: #fff; border: 1px solid #d7e0ef;
    border-radius: 8px; padding: 7px 12px; }
QPushButton:hover { background: #edf2ff; border-color: #b8c9fa; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus { border-color: #3359df; }
QPushButton[role="primary"] { background: #3359df; border-color: #3359df; color: #fff; font-weight: 700; }
QPushButton[role="primary"]:hover { background: #2b49be; }
QPushButton[role="primary"]:focus { border: 1px solid #152d8a; }
QPushButton[role="secondary"] { color: #284bc1; }
QPushButton:disabled, QPushButton[role="primary"]:disabled { background: #eff3fa; color: #66758f; border-color: #e0e7f2; }
QComboBox QAbstractItemView { background: #fff; selection-background-color: #e3ebff; selection-color: #14284d; }
QCheckBox { spacing: 7px; }
QHeaderView::section { background: #edf2fa; color: #344764; border: 0; padding: 7px 9px; font-weight: 600; }
QTableWidget { background: #fff; alternate-background-color: #f7f9fe; border: 1px solid #d7e1f1;
    border-radius: 8px; selection-background-color: #dfe8ff; selection-color: #14284d; }
QTableWidget::item { padding: 2px 6px; }
#dock { background: #f9fbff; border-top: 1px solid #d8e2f1; }
#taskStatus { color: #344764; font-weight: 600; }
#diagnosis { background: #fff4e5; border: 1px solid #eed9bb; border-radius: 8px; }
#diagnosis QLabel { color: #794a15; }
QProgressBar { background: #e5ecf8; border: 0; border-radius: 4px; min-height: 8px; max-height: 8px; }
QProgressBar::chunk { border-radius: 4px; background: #3359df; }
"""


@cache
def bundled_font_families():
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    path = base / "node-route-font" / "NotoSansSC.ttf"
    if path.is_file():
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id >= 0:
            return QFontDatabase.applicationFontFamilies(font_id)
    return []


def apply_appearance(size):
    font = QFont()
    families = bundled_font_families() or ["Noto Sans SC", "Noto Sans CJK SC", "sans-serif"]
    if sys.platform == "win32":
        installed = QFontDatabase.families()
        native = [name for name in ("Microsoft YaHei UI", "Microsoft YaHei") if name in installed]
        families = native + families
        font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.NoSubpixelAntialias)
    font.setFamilies(families)
    font.setPixelSize(size)
    app = QApplication.instance()
    app.setFont(font)
    stylesheet = STYLE
    for name, offset in (("small", -2), ("brand", 4), ("section", 3), ("heading", 8), ("title", 14), ("metric", 13)):
        stylesheet = stylesheet.replace(f"@{name}@", str(size + offset))
    app.setStyleSheet(stylesheet)


def saved_text_size(value):
    return LARGE_TEXT_SIZE if value in {"17", str(LARGE_TEXT_SIZE)} else STANDARD_TEXT_SIZE


NAVIGATION_PATHS = (
    (((2, 2), (8, 2), (8, 8), (2, 8), (2, 2)), ((11, 2), (17, 2), (17, 8), (11, 8), (11, 2)),
     ((2, 11), (8, 11), (8, 17), (2, 17), (2, 11)), ((11, 11), (17, 11), (17, 17), (11, 17), (11, 11))),
    (((2, 5), (4, 7), (7, 3)), ((10, 5), (17, 5)), ((2, 12), (4, 14), (7, 10)), ((10, 12), (17, 12))),
    (((2, 6), (9.5, 2), (17, 6), (9.5, 10), (2, 6)), ((2, 10), (9.5, 14), (17, 10)),
     ((2, 14), (9.5, 18), (17, 14))),
    (((3, 15), (2, 12), (4, 7), (8, 5), (12, 5), (16, 8), (17, 12), (16, 15)), ((9, 13), (13, 8))),
    (((3, 8), (3, 3), (7, 3)), ((3, 8), (7, 8)), ((9, 6), (9, 11), (13, 11))),
    (((2, 5), (17, 5)), ((2, 10), (17, 10)), ((2, 15), (17, 15)),
     ((6, 3), (6, 7)), ((13, 8), (13, 12)), ((8, 13), (8, 17))),
    (((9.5, 7), (9.5, 7.2)), ((9.5, 10), (9.5, 14))),
)


def navigation_icon(index):
    icon = QIcon()
    for state, color in ((QIcon.State.Off, "#4d6486"), (QIcon.State.On, "#3054d2")):
        pixels = QPixmap(40, 40)
        pixels.setDevicePixelRatio(2)
        pixels.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixels)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(color), 1.35, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        for path in NAVIGATION_PATHS[index]:
            for start, end in zip(path, path[1:]):
                painter.drawLine(QPointF(*start), QPointF(*end))
        if index in (4, 6):
            painter.drawEllipse(QPointF(9.5, 9.5), 7.4, 7.4)
        painter.end()
        icon.addPixmap(pixels, QIcon.Mode.Normal, state)
    return icon


def app_icon():
    pixels = QPixmap(48, 48)
    pixels.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixels)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    gradient = QLinearGradient(4, 4, 44, 44)
    gradient.setColorAt(0, QColor("#5278f4"))
    gradient.setColorAt(1, QColor("#2e50cb"))
    painter.setBrush(gradient)
    painter.drawRoundedRect(2, 2, 44, 44, 11, 11)
    painter.setPen(QPen(QColor("#fff"), 3))
    painter.drawLine(14, 30, 24, 16)
    painter.drawLine(24, 16, 34, 28)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#fff"))
    for x, y in ((14, 30), (24, 16), (34, 28)):
        painter.drawEllipse(x - 3, y - 3, 6, 6)
    painter.end()
    return QIcon(pixels)
