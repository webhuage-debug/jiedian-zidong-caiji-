import ssl
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QStandardPaths, QTimer, QTranslator
from PySide6.QtWidgets import QApplication

from node_route import __version__
from node_route.appearance import app_icon, apply_appearance, bundled_font_families, saved_text_size
from node_route.collection import DEFAULT_SOURCES
from node_route.storage import Store
from node_route.verify import ProtocolTest, bundled_core
from node_route.window import MainWindow


def main():
    app = QApplication(sys.argv)
    QCoreApplication.setApplicationName("NodeRoute")
    QCoreApplication.setApplicationVersion(__version__)
    app.setApplicationDisplayName("节点航线")
    app.setWindowIcon(app_icon())
    app.setStyle("Fusion")
    translator = QTranslator(app)
    if translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    args = app.arguments()[1:]
    if "--data-dir" in args:
        index = args.index("--data-dir")
        if index + 1 == len(args):
            raise SystemExit("--data-dir requires a directory path")
        data_dir = Path(args[index + 1]).expanduser().resolve()
    else:
        data_dir = Path(
            QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
        )
    store = Store(data_dir / "node-route.sqlite3", DEFAULT_SOURCES)
    apply_appearance(saved_text_size(store.setting("font_size", "")))
    if "--verify-smoke-test" in args:
        if "--data-dir" not in args:
            raise SystemExit("--verify-smoke-test requires an isolated --data-dir")
        fingerprints = [row[0] for row in store.entry_overview()]
        candidates = store.verification_candidates(fingerprints)
        state, done, total, passed = ProtocolTest(store, candidates, bundled_core()).run(lambda *_: None)
        return 0 if state == "已完成" and done == total and passed else 1
    window = MainWindow(store)
    window.show()
    if "--smoke-test" in args:
        if window.pages.count() != len(window.PAGE_NAMES):
            return 1
        if getattr(sys, "frozen", False) and not bundled_font_families():
            return 1
        ssl.create_default_context()
        QTimer.singleShot(100, app.quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
