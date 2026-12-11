import random
import unittest
from dataclasses import replace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from desktop.node_route.cf_ip import (
    MB, PLANS, CfIpTest, IpResult, cloudflare_address, compare_verdict, optimized_uri,
    parse_board, parse_candidates, random_candidates, recommendation_order,
)
from desktop.node_route.entry_test import ProbeResult


LINK = "vless://7a1c3972-609c-4e05-9fe3-ab67e7aa0001@edge.example.invalid:443?type=ws&security=tls&path=%2Fws#original"


class CloudflareIpTests(unittest.TestCase):
    def test_download_slots_reach_other_latency_bands_before_target(self):
        delays = [30, 32, 33, 35, 42, 110, 210, 360]
        addresses = [f"104.16.0.{n}" for n in range(1, len(delays) + 1)]
        def probe(address, _):
            return IpResult(address, delays[addresses.index(address)], 0)

        task = CfIpTest(addresses, tcp=probe,
                        download=lambda r, _: replace(r, status="HTTPS 通过", speed=8 if r.latency == 110 else 2),
                        plan=replace(PLANS[1], target=3))
        task.run(lambda *_: None)
        ranked = recommendation_order(task.results.values())
        self.assertEqual([r.latency for r in ranked], [110, 30, 210])
        self.assertEqual(task.downloaded, 3)
        self.assertEqual(task.results[addresses[-1]].status, "延迟过高")

    def test_recommendation_balances_speed_response_time_and_reliability(self):
        fast = IpResult("104.16.0.1", 120, 0, speed=8, status="达标")
        slow = replace(fast, address="104.16.0.2", latency=40, speed=2)
        distant = replace(fast, address="104.16.0.3", latency=320, speed=9)
        unstable = replace(fast, address="104.16.0.4", latency=100, failed=1, attempts=4)
        excluded = replace(fast, address="104.16.0.5", speed=40, status="复测未完成")
        rows = [slow, distant, unstable, fast, excluded, replace(fast, speed=None)]
        self.assertEqual(recommendation_order(rows), [fast, distant, unstable, slow])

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
        self.assertEqual(sum(row.qualified for row in task.results.values()), 5)
        self.assertIsNone(task.results["104.16.1.6"].speed)

    def test_random_sampling_covers_subnets_without_duplicates(self):
        for plan, size in zip(PLANS, (1000, 5956, 11912)):
            addresses = random_candidates(plan, random.Random(100))
            self.assertEqual(len(addresses), size)
            self.assertEqual(len(set(addresses)), size)
            self.assertEqual(len({ip.rsplit(".", 1)[0] for ip in addresses}), min(size, 5956))
            self.assertTrue(all(cloudflare_address(ip) for ip in addresses))
        self.assertEqual(len(parse_candidates("104.16.0.0/16")[0]), 256)

    def test_slow_or_unstable_ips_do_not_exhaust_the_target(self):
        speeds = iter([0.5] * 5 + [10, 0.1, 6, 4])
        task = CfIpTest(
            [f"104.16.1.{i}" for i in range(1, 12)],
            tcp=lambda a, _: IpResult(a, int(a.split(".")[-1]), int(a.endswith(".1"))),
            download=lambda r, _: replace(r, status="HTTPS 通过", speed=next(speeds)),
            plan=replace(PLANS[1], target=1),
        )
        self.assertEqual(task.run(lambda *_: None), "已完成")
        self.assertEqual((task.passed, task.downloaded), (1, 7))
        self.assertEqual(task.results["104.16.1.1"].status, "连接不稳定")
        self.assertEqual(task.results["104.16.1.7"].status, "复测未达标")
        self.assertEqual(task.results["104.16.1.8"].speed, 4)
        self.assertIsNone(task.results["104.16.1.9"].speed)

    @patch("desktop.node_route.cf_ip.EdgeConnection")
    def test_budget_cannot_promote_an_unconfirmed_ip(self, connection):
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.getheader.side_effect = lambda name, default: default
        response.read1.side_effect = lambda length: bytes(length)
        task = CfIpTest(["104.16.1.2", "104.16.1.3"], tcp=lambda a, _: IpResult(a, 30, 0),
                        plan=replace(PLANS[1], budget_mb=2))
        task.run(lambda *_: None)
        self.assertEqual((task.passed, task.downloaded, task.used_bytes), (0, 1, 2 * MB))
        self.assertEqual(task.reason, "剩余流量不足")
        self.assertEqual(connection.call_count, 1)

    def test_cancel_stops_screening_and_skips_downloads(self):
        download = MagicMock()
        task = CfIpTest(random_candidates(PLANS[1]), tcp=lambda a, _: IpResult(a, 20, 0),
                        download=download, plan=PLANS[1])
        self.assertEqual(task.run(lambda *_: task.cancel()), "已停止")
        self.assertLessEqual(len(task.results), 32)
        download.assert_not_called()

    def test_failed_threshold_never_falls_back_to_low_speed(self):
        task = CfIpTest(["104.16.1.1"], tcp=lambda a, _: IpResult(a, 50, 0),
                        download=lambda r, _: replace(r, status="HTTPS 通过", speed=.78))
        task.run(lambda *_: None)
        self.assertEqual(task.passed, 0)
        self.assertFalse(task.results["104.16.1.1"].qualified)

    def test_non_cloudflare_addresses_rejected_before_testing(self):
        with self.assertRaises(ValueError):
            CfIpTest(["127.0.0.1"])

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
