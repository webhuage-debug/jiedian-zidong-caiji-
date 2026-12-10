from functools import partial

from PySide6.QtCore import QThread, Signal

from .collection import Collection
from .entry_test import EntryTest
from .verify import ProtocolTest, verify_node
from .updates import latest_release


class CollectionWorker(QThread):
    progress = Signal(int, str, str)
    log = Signal(str)
    outcome = Signal(str, int, int, int)

    def __init__(self, store, repositories, parent=None):
        super().__init__(parent)
        self.task = Collection(store, repositories)

    def cancel(self):
        self.task.cancel()

    def run(self):
        self.outcome.emit(*self.task.run(self.progress.emit, self.log.emit))


class NodeTestWorker(QThread):
    progress = Signal(int, int, int)
    outcome = Signal(str, int, int, int)

    def __init__(self, task, parent):
        super().__init__(parent)
        self.task = task

    def cancel(self):
        self.task.cancel()

    def run(self):
        self.outcome.emit(*self.task.run(self.progress.emit))


class EntryTestWorker(NodeTestWorker):
    def __init__(self, store, candidates, parent=None):
        super().__init__(EntryTest(store, candidates), parent)


class ProtocolTestWorker(NodeTestWorker):
    def __init__(self, store, candidates, core, parent=None, *, check_exit=False):
        probe = partial(verify_node, check_exit=True) if check_exit else verify_node
        super().__init__(ProtocolTest(store, candidates, core, probe), parent)


class CloudflareWorker(QThread):
    progress = Signal(str, int, int)
    outcome = Signal(str)

    def __init__(self, task, parent):
        super().__init__(parent)
        self.task = task

    def cancel(self):
        self.task.cancel()

    def run(self):
        try:
            state = self.task.run(self.progress.emit)
        except (OSError, ValueError):
            state = "失败"
        self.outcome.emit(state)


class UpdateWorker(QThread):
    outcome = Signal(str)

    def run(self):
        try:
            version = latest_release()
        except (OSError, ValueError, TypeError, AttributeError):
            version = ""
        self.outcome.emit(version)
