import base64
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError

from desktop.node_route.collection import Collection, normalize_repository, parse_nodes
from desktop.node_route.storage import Store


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
