import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QStandardPaths
from PySide6.QtWidgets import QApplication

from node_route.storage import Store
from node_route.window import MainWindow, STYLE, app_icon


def main():
    app = QApplication(sys.argv)
    QCoreApplication.setApplicationName("NodeRoute")
    app.setApplicationDisplayName("节点航线")
    app.setWindowIcon(app_icon())
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    custom_data = app.arguments()[1:]
    if len(custom_data) == 2 and custom_data[0] == "--data-dir":
        data_dir = Path(custom_data[1]).expanduser().resolve()
    else:
        data_dir = Path(
            QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
        )
    window = MainWindow(Store(data_dir / "node-route.sqlite3"))
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
