import unittest
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

from desktop.node_route.cf_ip import CfIpTest, IpResult, compare_verdict, optimized_uri, parse_board, parse_candidates
from desktop.node_route.entry_test import ProbeResult


LINK = "vless://7a1c3972-609c-4e05-9fe3-ab67e7aa0001@edge.example.invalid:443?type=ws&security=tls&path=%2Fws#original"


class CloudflareIpTests(unittest.TestCase):
    def test_imports_cidrs_in_bounded_samples_and_rejects_other_ranges(self):
        addresses, rejected, capped = parse_candidates("104.16.1.9 2606:4700::/32 127.0.0.1 0.0.0.0/0")
        self.assertEqual(addresses[0], "104.16.1.9")
        self.assertEqual(len(addresses), 5)
        self.assertEqual(rejected, 2)
        self.assertFalse(capped)

    def test_reference_metrics_stay_labelled_with_reference_line(self):
        rows, skipped = parse_board("104.16.1.9,31,5%,2.6,hkg,20:21\n127.0.0.1,10", "联通")
        self.assertEqual(skipped, 1)
        self.assertEqual((rows[0].line, rows[0].failed, rows[0].colo, rows[0].speed), ("联通", 0.05, "HKG", 2.6))

    def test_only_shortlisted_addresses_download(self):
        def fake_tcp(address, _):
            return IpResult(address, int(address.rsplit(".", 1)[1]), 0)

        task = CfIpTest(
            [f"104.16.1.{i}" for i in range(1, 8)], tcp=fake_tcp,
            download=lambda row, _: replace(row, status="HTTPS 通过", speed=2.0),
        )
        self.assertEqual(task.run(lambda *_: None), "已完成")
        self.assertEqual(sum(row.status == "HTTPS 通过" for row in task.results.values()), 5)
        self.assertIsNone(task.results["104.16.1.6"].speed)

    def test_replace_ip_preserves_host_sni_port_path_and_credential(self):
        def resolve(*_, **__):
            return [(2, 1, 6, "", ("104.16.1.9", 443))]

        result = urlsplit(optimized_uri(LINK, "2606:4700::123", resolve))
        self.assertEqual((result.hostname, result.port, result.username), ("2606:4700::123", 443, urlsplit(LINK).username))
        query = parse_qs(result.query)
        self.assertEqual(query["sni"], ["edge.example.invalid"])
        self.assertEqual(query["host"], ["edge.example.invalid"])
        self.assertEqual(query["path"], ["/ws"])
        with self.assertRaises(ValueError):
            optimized_uri(LINK, "127.0.0.1", resolve)
        with self.assertRaises(ValueError):
            optimized_uri(LINK, "104.16.1.9", lambda *_, **__: [(2, 1, 6, "", ("127.0.0.1", 443))])

    def test_recommends_reproducible_improvement(self):
        failures = [ProbeResult("timeout")] * 3
        original = [ProbeResult("passed", 120)] * 3
        self.assertFalse(compare_verdict(original, [ProbeResult("passed", 116)] * 3)[-1])
        self.assertTrue(compare_verdict(original, [ProbeResult("passed", 90)] * 3)[-1])
        self.assertTrue(compare_verdict(failures, [ProbeResult("passed", 90)] * 2 + failures[:1])[-1])
        self.assertFalse(compare_verdict(original, [ProbeResult("passed", 90)] * 2 + failures[:1])[-1])
