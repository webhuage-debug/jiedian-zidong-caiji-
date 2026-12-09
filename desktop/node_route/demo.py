from dataclasses import dataclass
from threading import Event

from PySide6.QtCore import QThread, Signal


@dataclass(frozen=True)
class Node:
    name: str
    protocol: str
    latency: int
    cloudflare: bool = True


@dataclass(frozen=True)
class Entry:
    address: str
    site: str
    latency: int
    loss: int
    speed: str
    measurements: tuple[int, int, int]


NODES = (
    Node("日本 · 节点 A", "VLESS", 128),
    Node("新加坡 · 节点 B", "Trojan", 164),
    Node("香港 · 节点 C", "Shadowsocks", 172, False),
)
OWN = Node("自有 VPS · 示例节点", "VLESS", 196)
ENTRIES = (
    Entry("192.0.2.18", "HKG", 36, 0, "8.4", (96, 154, 158)),
    Entry("198.51.100.26", "NRT", 51, 0, "7.1", (110, 179, 205)),
    Entry("203.0.113.42", "SIN", 64, 5, "5.6", (143, 127, 171)),
)
COMPATIBLE_DIALECTS = ("Trojan", "Shadowsocks")
FORMATS = (
    ("Mihomo / Clash Meta", "mihomo.yaml", None),
    ("Clash", "clash.yaml", COMPATIBLE_DIALECTS),
    ("sing-box", "sing-box.json", None),
    ("Xray", "xray.json", None),
    ("Surge", "surge.conf", COMPATIBLE_DIALECTS),
    ("Quantumult X", "quantumult-x.conf", COMPATIBLE_DIALECTS),
    ("原始节点链接", "nodes.txt", None),
    ("Base64 节点列表", "nodes-base64.txt", None),
)


def benchmark(entry, node):
    position = (NODES[0], NODES[1], OWN).index(node)
    return entry.measurements[position]


class DemoCollection(QThread):
    progress = Signal(int, str, str)
    outcome = Signal(bool)

    STAGES = (
        ("正在读取推荐来源", "3 个示例来源中，2 个已读取，1 个模拟超时。"),
        ("正在快速筛选", "发现 12 条候选，去重后剩 8 条。"),
        ("正在本机真连接复测", "3 条示例节点通过复测。"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancelled = Event()

    def cancel(self):
        self.cancelled.set()

    def run(self):
        for index, (title, detail) in enumerate(self.STAGES, 1):
            if self.cancelled.is_set():
                break
            self.progress.emit(index, title, detail)
            if self.cancelled.wait(0.55):
                break
        self.outcome.emit(not self.cancelled.is_set())
