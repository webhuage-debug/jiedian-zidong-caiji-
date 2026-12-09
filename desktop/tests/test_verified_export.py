import base64
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

import yaml

from desktop.node_route.entry_test import ProbeResult
from desktop.node_route.storage import Store
from desktop.node_route.verify import ProtocolTest, PROBE_HOST, pin_public_server, probe_config, verify_node
from desktop.node_route.verified_export import render_verified
from desktop.node_route.xray_config import UnsupportedNode, outbound_for


LINK = "vless://7a1c3972-609c-4e05-9fe3-ab67e7aa0001@example.invalid:443?type=ws&security=tls&path=%2Fws"


class VerifiedExportTests(unittest.TestCase):
    @patch("desktop.node_route.verify.subprocess.Popen")
    @patch("desktop.node_route.verify.ssl.create_default_context", side_effect=FileNotFoundError)
    @patch("desktop.node_route.verify.pin_public_server", return_value=True)
    def test_tls_initialization_failure_does_not_report_xray_failure(self, _pin, _tls, launch):
        self.assertEqual(verify_node(Path("fake-core"), LINK, Event()), ProbeResult("tls_init"))
        launch.assert_not_called()

    def test_export_waits_for_protocol_pass_and_current_reachable_entry(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "nodes.db")
            store.add_nodes("owner/repo", [("key", LINK, "vless", "example.invalid", 443)])
            self.assertEqual(store.verification_candidates(), [])
            store.record_entry_checks(["key"], ProbeResult("reachable", 8))
            self.assertEqual(store.verified_links(["key"]), [])
            task = ProtocolTest(store, store.verification_candidates(), Path("fake-core"),
                                lambda *_: ProbeResult("passed", 31))
            self.assertEqual(task.run(lambda *_: None), ("已完成", 1, 1, 1))
            self.assertEqual(store.verified_links(["key"]), [LINK])
            self.assertEqual(store.verification_candidates(), [])
            self.assertEqual(len(store.verification_candidates(["key"])), 1)
            store.record_entry_checks(["key"], ProbeResult("timeout"))
            self.assertEqual(store.verified_links(["key"]), [])

    def test_original_base64_and_mihomo_roundtrip(self):
        raw, count = render_verified([LINK], 0)
        self.assertEqual((raw, count), (LINK + "\n", 1))
        encoded, count = render_verified([LINK], 1)
        self.assertEqual((base64.b64decode(encoded).decode(), count), (raw, 1))
        rendered, count = render_verified([LINK, "unsupported://example.invalid"], 2)
        self.assertEqual(count, 1)
        configuration = yaml.safe_load(rendered)
        self.assertFalse(configuration["allow-lan"])
        proxy = configuration["proxies"][0]
        self.assertEqual((proxy["network"], proxy["ws-opts"]["path"], proxy["tls"]), ("ws", "/ws", True))
        self.assertEqual(configuration["proxy-groups"][0]["proxies"], [proxy["name"]])

    def test_runtime_pins_public_address_while_retaining_tls_and_ws_hosts(self):
        outbound = outbound_for(LINK)
        with patch("desktop.node_route.verify.socket.getaddrinfo", return_value=[
            (2, 1, 6, "", ("127.0.0.1", 443)),
            (2, 1, 6, "", ("1.1.1.1", 443)),
        ]):
            self.assertTrue(pin_public_server(outbound))
        self.assertEqual(outbound["settings"]["vnext"][0]["address"], "1.1.1.1")
        self.assertEqual(outbound["streamSettings"]["tlsSettings"]["serverName"], "example.invalid")
        self.assertEqual(outbound["streamSettings"]["wsSettings"]["headers"]["Host"], "example.invalid")
        config = probe_config(outbound, 12345, "test-password")
        self.assertEqual(config["inbounds"][0]["listen"], "127.0.0.1")
        self.assertEqual(config["outbounds"][0]["protocol"], "blackhole")
        self.assertEqual(config["routing"]["rules"][0]["domain"], ["full:" + PROBE_HOST])

    def test_shadowsocks_plugin_is_not_silently_dropped(self):
        with self.assertRaises(UnsupportedNode):
            outbound_for("ss://YWVzLTEyOC1nY206cGFzcw@example.invalid:443?plugin=example")
