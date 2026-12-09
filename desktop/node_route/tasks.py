from PySide6.QtCore import QThread, Signal

from .collection import Collection
from .entry_test import EntryTest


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


class EntryTestWorker(QThread):
    progress = Signal(int, int, int)
    outcome = Signal(str, int, int, int)

    def __init__(self, store, candidates, parent=None):
        super().__init__(parent)
        self.task = EntryTest(store, candidates)

    def cancel(self):
        self.task.cancel()

    def run(self):
        self.outcome.emit(*self.task.run(self.progress.emit))
