import base64
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from urllib.error import URLError
from unittest.mock import MagicMock, patch

from desktop.node_route.collection import Collection, normalize_repository, normalize_source, parse_nodes
from desktop.node_route.entry_test import ProbeResult
from desktop.node_route.storage import Store
from desktop.node_route.subscriptions import fetch_subscription


URI = "vless://7a1c3972-609c-4e05-9fe3-ab67e7aa0001@example.invalid:443?security=tls"


class FixtureSource:
    def files(self, repo):
        if repo == "owner/unavailable":
            raise URLError("fixture")
        return "a" * 40, ("nodes.txt",)

    def text(self, repo, commit, path):
        return URI + "#nameA\n" + URI + "#nameB\nhttps://unused.example.invalid/sub"


class CollectionTests(unittest.TestCase):
    def test_source_validation(self):
        self.assertEqual(normalize_repository("https://github.com/Owner/repo/"), "Owner/repo")
        for value in ("http://github.com/o/r", "https://github.com/o/r?token=secret", "o/..", "o/r/a",
                      "https://github.com.example.invalid/o/r", "https://u@github.com/o/r"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_repository(value)

    def test_parse_and_dedupe(self):
        rows = parse_nodes(FixtureSource().text("", "", ""), "nodes.txt")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][0], rows[1][0])
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "nodes.db")
            self.assertEqual(store.add_nodes("owner/repo", rows), 1)
            self.assertEqual(store.add_nodes("other/repo", rows), 0)
            self.assertEqual(store.nodes(), [("vless", "example.invalid", 443, "owner/repo")])

    def test_default_sources_are_only_seeded_once(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nodes.db"
            store = Store(path, ("Owner/repo",))
            self.assertFalse(store.add_source("owner/Repo"))
            store.remove_source("Owner/repo")
            self.assertEqual(Store(path, ("Owner/repo",)).sources(), [])

    def test_structured_and_base64_sources(self):
        data = base64.b64encode(URI.encode()).decode()
        self.assertEqual(parse_nodes(data, "sub.txt")[0][2:], ("vless", "example.invalid", 443))
        yaml_text = """
proxies:
  - name: demo
    type: trojan
    server: example.invalid
    port: 443
    password: example
"""
        self.assertEqual(parse_nodes(yaml_text, "clash.yaml")[0][2:], ("trojan", "example.invalid", 443))

    def test_task_preserves_success_when_another_source_fails(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "nodes.db")
            task = Collection(store, ("owner/unavailable", "owner/repo"), client=FixtureSource())
            outcome = task.run(lambda *_: None, lambda _: None)
            self.assertEqual(outcome, ("已完成", 1, 1, 1))
            self.assertEqual(store.node_count(), 1)

    def test_task_can_stop_before_fetching(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "nodes.db")
            task = Collection(store, ("owner/repo",), client=FixtureSource())
            task.cancel()
            outcome = task.run(lambda *_: None, lambda _: None)
            self.assertEqual(outcome, ("已停止", 0, 0, 0))
            self.assertEqual(store.node_count(), 0)

    def test_subscription_dedupes_across_sources_and_hides_secret(self):
        key, url = normalize_source("https://subscribe.example.invalid/path?token=secret")
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "nodes.db")
            self.assertTrue(store.add_source("owner/repo"))
            self.assertTrue(store.add_subscription(url))
            logs = []
            task = Collection(store, ("owner/repo", key), client=FixtureSource(),
                              subscription_fetch=lambda *_: URI)
            self.assertEqual(task.run(lambda *_: None, logs.append), ("已完成", 1, 2, 0))
            fingerprint, = task.seen
            store.record_entry_checks([fingerprint], ProbeResult("reachable", 12))
            store.record_verification(fingerprint, ProbeResult("passed", 35, "8.8.8.8", "US"))
            self.assertEqual(store.source_counts(), {"owner/repo": (1, 1, 1), key: (1, 1, 1)})
            self.assertEqual(store.source_results()[key][1:], ("已读取", 1))
            self.assertEqual(len(store.node_source_labels([fingerprint])[fingerprint]), 2)
            self.assertNotIn("secret", str(logs) + str(store.source_labels()))
            self.assertEqual(store.node_exit(fingerprint)[:2], ("8.8.8.8", "US"))
            store.set_favorites([fingerprint], True)
            self.assertIn(fingerprint, store.favorites())
            store.remove_source(key)
            self.assertIsNone(store.subscription_url(key))
            self.assertNotIn(key, store.source_results())
            self.assertEqual(store.verified_links([fingerprint]), [URI + "#nameA"])
            store.remove_nodes([fingerprint])
            self.assertEqual(store.node_count(), 0)
            self.assertFalse(store.favorites())

    def test_subscription_redirect_to_private_address_is_blocked(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 302
        response.getheader.return_value = "https://target.example.invalid/text"
        with (patch("desktop.node_route.subscriptions.socket.getaddrinfo", side_effect=[
                  [(0, 0, 0, "", ("8.8.8.8", 443))], [(0, 0, 0, "", ("127.0.0.1", 443))],
              ]),
              patch("desktop.node_route.subscriptions.subscription_proxy", return_value=None),
              patch("desktop.node_route.subscriptions.PinnedConnection") as connection):
            connection.return_value.getresponse.return_value = response
            with self.assertRaises(ValueError):
                fetch_subscription("https://source.example.invalid/", Event())
            connection.assert_called_once()

    def test_dashboard_queries_limit_counts_and_filters_to_current_round(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "nodes.db")
            store.add_nodes("owner/repo", [(key, URI, "vless", "example.invalid", 443)
                                           for key in ("old", "passed", "timeout", "pending")])
            store.record_entry_checks(["old", "passed"], ProbeResult("reachable", 15))
            store.record_verification("old", ProbeResult("passed", 22))
            store.record_verification("passed", ProbeResult("passed", 31))
            store.record_entry_checks(["timeout"], ProbeResult("timeout"))
            scope = ["passed", "timeout", "pending"]
            self.assertEqual(store.dashboard_counts(scope), (3, 2, 1, 1, 1))
            self.assertEqual(store.dashboard_counts([]), (0, 0, 0, 0, 0))
            self.assertEqual([row[0] for row in store.entry_overview(fingerprints=scope, result_filter="entry")], ["passed"])
            self.assertEqual([row[0] for row in store.entry_overview(fingerprints=scope, result_filter="failed")], ["timeout"])
            self.assertEqual([row[0] for row in store.entry_candidates(scope, pending_only=True)], ["pending"])
