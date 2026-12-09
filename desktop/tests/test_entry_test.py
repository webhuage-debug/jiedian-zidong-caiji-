import socket
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import MagicMock, patch

from desktop.node_route.entry_test import EntryTest, ProbeResult, probe_tcp, proxy_sources
from desktop.node_route.storage import Store


def address(ip):
    return socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 443)


class TcpTest(unittest.TestCase):
    @patch("desktop.node_route.entry_test.socket.socket")
    @patch("desktop.node_route.entry_test.socket.getaddrinfo")
    def test_only_connects_to_resolved_public_endpoint(self, resolve, dial):
        resolve.return_value = [address("127.0.0.1"), address("192.0.2.1"), address("1.1.1.1")]
        connection = dial.return_value.__enter__.return_value
        result = probe_tcp("public.example.invalid", 443, Event())
        self.assertEqual(result.status, "reachable")
        self.assertGreater(result.latency_ms, 0)
        connection.connect.assert_called_once_with(("1.1.1.1", 443))

    @patch("desktop.node_route.entry_test.socket.socket")
    @patch("desktop.node_route.entry_test.socket.getaddrinfo")
    def test_skips_documentation_and_private_addresses(self, resolve, dial):
        resolve.return_value = [address("192.0.2.1"), address("10.0.0.1")]
        self.assertEqual(probe_tcp("private.example.invalid", 443, Event()), ProbeResult("non_public"))
        dial.assert_not_called()

    @patch("desktop.node_route.entry_test.socket.socket")
    @patch("desktop.node_route.entry_test.socket.getaddrinfo")
    def test_reports_tcp_timeout(self, resolve, dial):
        resolve.return_value = [address("1.1.1.1")]
        dial.return_value.__enter__.return_value.connect.side_effect = TimeoutError
        self.assertEqual(probe_tcp("public.example.invalid", 443, Event()), ProbeResult("timeout"))

    @patch("desktop.node_route.entry_test.windows_proxy_configured", return_value=True)
    @patch("desktop.node_route.entry_test.request.getproxies_environment", return_value={"https": "sensitive value"})
    @patch("desktop.node_route.entry_test.sys.platform", "win32")
    def test_reports_proxy_sources_without_exposing_settings(self, _environment, _registry):
        self.assertEqual(proxy_sources(), ("代理环境变量", "Windows 系统代理"))


class EntryStorageTests(unittest.TestCase):
    def test_existing_nodes_become_pending_and_are_saved_after_testing(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nodes.db"
            old = Store(path)
            old.add_nodes("owner/repo", [
                ("first", "vless://sample@example.invalid:443", "vless", "example.invalid", 443),
                ("second", "trojan://sample@example.invalid:443", "trojan", "example.invalid", 443),
                ("udp", "tuic://sample@example.invalid:443", "tuic", "example.invalid", 443),
            ])
            with closing(sqlite3.connect(path)) as database, database:
                database.execute("DROP TABLE entry_checks")
            store = Store(path)
            self.assertEqual(store.pending_entry_count(), 3)
            probe = MagicMock(return_value=ProbeResult("reachable", 31))
            progress = []
            outcome = EntryTest(store, store.entry_candidates(), probe).run(lambda *info: progress.append(info))
            self.assertEqual(outcome, ("已完成", 3, 3, 2))
            self.assertEqual(progress[-1], (3, 3, 2))
            probe.assert_called_once()
            restarted = Store(path)
            self.assertEqual(restarted.entry_candidates(), [])
            self.assertEqual(restarted.pending_entry_count(), 0)
            result = {record[0]: record[-2:] for record in restarted.entry_overview()}
            self.assertEqual(result["first"], ("reachable", 31))
            self.assertEqual(result["second"], ("reachable", 31))
            self.assertEqual(result["udp"], ("protocol_only", None))
            failed_probe = MagicMock(return_value=ProbeResult("timeout"))
            retry = EntryTest(restarted, restarted.entry_candidates(["first"]), failed_probe)
            self.assertEqual(retry.run(lambda *_: None), ("已完成", 1, 1, 0))
            self.assertEqual(failed_probe.call_count, 2)
            self.assertEqual(retry.excluded, {"first": "timeout"})
            self.assertEqual(restarted.node_count(), 3)
            self.assertEqual([r[-2:] for r in restarted.entry_overview() if r[0] == "first"], [("timeout", None)])
            self.assertEqual({r[0] for r in restarted.entry_overview(include_excluded=False)}, {"second", "udp"})

            recovered_probe = MagicMock(side_effect=[ProbeResult("timeout"), ProbeResult("reachable", 25)])
            recovered = EntryTest(restarted, restarted.entry_candidates(["first"]), recovered_probe)
            self.assertEqual(recovered.run(lambda *_: None), ("已完成", 1, 1, 1))
            self.assertEqual(recovered.excluded, {})
            self.assertEqual({r[0] for r in restarted.entry_overview(include_excluded=False)}, {"first", "second", "udp"})

    def test_cancel_before_testing_keeps_nodes_pending(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "nodes.db")
            store.add_nodes("owner/repo", [
                ("first", "vless://sample@example.invalid:443", "vless", "example.invalid", 443),
            ])
            probe = MagicMock()
            task = EntryTest(store, store.entry_candidates(), probe)
            task.cancel()
            self.assertEqual(task.run(lambda *_: None), ("已停止", 0, 1, 0))
            self.assertEqual(store.pending_entry_count(), 1)
            probe.assert_not_called()
