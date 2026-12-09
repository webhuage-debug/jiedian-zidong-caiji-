import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication

from node_route import __version__
from node_route.collection import DEFAULT_SOURCES
from node_route.storage import Store
from node_route.window import MainWindow, STYLE, app_icon


def main():
    app = QApplication(sys.argv)
    QCoreApplication.setApplicationName("NodeRoute")
    QCoreApplication.setApplicationVersion(__version__)
    app.setApplicationDisplayName("节点航线")
    app.setWindowIcon(app_icon())
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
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
    window = MainWindow(Store(data_dir / "node-route.sqlite3", DEFAULT_SOURCES))
    window.show()
    if "--smoke-test" in args:
        if window.pages.count() != 8:
            return 1
        QTimer.singleShot(100, app.quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
