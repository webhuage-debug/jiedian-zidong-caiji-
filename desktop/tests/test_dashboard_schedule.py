import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from desktop.node_route.window import MainWindow


class DashboardScheduleTests(unittest.TestCase):
    def test_scheduled_collection_skips_open_confirmation(self):
        ui = SimpleNamespace(start_collection=Mock())
        with patch("desktop.node_route.window.QApplication.activeModalWidget", side_effect=[object(), None]):
            MainWindow._scheduled_collection(ui)
            ui.start_collection.assert_not_called()
            MainWindow._scheduled_collection(ui)
            ui.start_collection.assert_called_once_with(scheduled=True)
