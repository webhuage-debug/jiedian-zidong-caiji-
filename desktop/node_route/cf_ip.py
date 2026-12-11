import base64
import csv
import http.client
import ipaddress
import json
import random
import re
import socket
import ssl
from collections import defaultdict, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from datetime import datetime
from statistics import median
from threading import Event
from time import monotonic
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .identity import decode_uri_b64
from .verify import verify_node
from .xray_config import outbound_for, server_for


# Cloudflare's published proxy ranges: https://www.cloudflare.com/ips/
NETWORKS = tuple(map(ipaddress.ip_network, (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22",
    "141.101.64.0/18", "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20",
    "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32",
    "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32",
)))
MAX_CANDIDATES = 12000
SPEED_HOST = "speed.cloudflare.com"
MB = 1_000_000
SAMPLES = 3
HTTPS_PORTS = {443, 2053, 2083, 2087, 2096, 8443}


@dataclass(frozen=True)
class TestPlan:
    name: str
    pool_size: int
    attempts: int
    seconds: int
    target: int
    budget_mb: int
    minutes: int
    repeat: bool
    min_speed: float = 2.0
    max_latency: int = 350
    max_failure: int = 0
    port: int = 443

    def __post_init__(self):
        if not (self.port in HTTPS_PORTS and 0 <= self.max_failure < 100
                and 0 < self.min_speed <= 1000 and 0 < self.max_latency <= 3000
                and 1 <= self.target <= 100 and 1 <= self.budget_mb <= 4096
                and 1 <= self.minutes <= 60 and 1 <= self.attempts <= 10
                and 1 <= self.seconds <= 15 and 0 < self.pool_size <= MAX_CANDIDATES):
            raise ValueError("优选参数超出范围")


PLANS = (
    TestPlan("快速优选", 1000, 2, 3, 5, 64, 3, False),
    TestPlan("标准优选", 5956, 4, 5, 10, 512, 10, True),
    TestPlan("深度优选", 11912, 6, 10, 20, 1024, 20, True),
)


def random_candidates(plan, rng=None):
    """One address per IPv4 /24 per pass, without repeating the first pass."""
    rng = rng or random.SystemRandom()
    prefixes = [int(net.network_address) + offset for net in NETWORKS if net.version == 4
                for offset in range(0, net.num_addresses, 256)]
    rng.shuffle(prefixes)
    first = [prefix + rng.randint(1, 254) for prefix in prefixes[:plan.pool_size]]
    extra = []
    for ip in first[:max(0, plan.pool_size - len(first))]:
        prefix, host = divmod(ip, 256)
        other = rng.randint(1, 253)
        extra.append(prefix * 256 + (other if other < host else other + 1))
    return [str(ipaddress.IPv4Address(ip)) for ip in first + extra]


def cloudflare_address(value):
    address = ipaddress.ip_address(value)
    return any(address in network for network in NETWORKS)


def sample(network, count):
    return [
        str(network.network_address + (network.num_addresses * index // (count + 1)))
        for index in range(1, count + 1)
    ]


def parse_candidates(text):
    addresses = {}
    skipped = 0
    for value in filter(None, re.split(r"[\s,，;；]+", text.strip())):
        if "%" in value:
            skipped += 1
            continue
        try:
            network = ipaddress.ip_network(value, strict=False)
        except ValueError:
            skipped += 1
            continue
        if not any(network.subnet_of(parent) for parent in NETWORKS if network.version == parent.version):
            skipped += 1
            continue
        if network.version == 4 and network.prefixlen <= 24:
            addresses.update(dict.fromkeys(
                str(net.network_address + random.randint(1, 254)) for net in network.subnets(new_prefix=24)
            ))
        else:
            addresses.update(dict.fromkeys(sample(network, min(network.num_addresses, 4))))
        if len(addresses) > MAX_CANDIDATES:
            break
    return list(addresses)[:MAX_CANDIDATES], skipped, len(addresses) > MAX_CANDIDATES


def sort_candidates(results, key, descending=False):
    present = [item for item in results if getattr(item, key) is not None]
    missing = [item for item in results if getattr(item, key) is None]
    return sorted(present, key=lambda item: getattr(item, key), reverse=descending) + missing


@dataclass(frozen=True)
class IpResult:
    address: str
    latency: int | None = None
    failed: int | None = None
    colo: str = ""
    speed: float | None = None
    status: str = "待测"
    checked_at: str = ""
    attempts: int = SAMPLES
    port: int = 443

    @property
    def failure_rate(self):
        return self.failed / self.attempts if self.failed is not None else None

    @property
    def qualified(self):
        return self.status == "达标" and self.speed is not None and self.speed > 0


def download_queue(results):
    """Interleave latency bands so a fast handshake cannot take every download slot."""
    bands = defaultdict(list)
    for row in results:
        if row.status == "初筛通过":
            bands[row.latency // 50].append(row)
    queues = deque(
        deque(sorted(bands[key], key=lambda r: (r.failure_rate, r.latency, r.address)))
        for key in sorted(bands)
    )
    while queues:
        group = queues.popleft()
        yield group.popleft()
        if group:
            queues.append(group)


def recommendation_order(results):
    """Relative cost of one connection and a 4 MB transfer, adjusted for TCP failures."""
    def cost(row):
        transfer_ms = 4 * 1000 / row.speed
        return ((row.latency + transfer_ms) / (1 - row.failure_rate),
                row.failure_rate, -row.speed, row.latency, row.address)

    return sorted((row for row in results if row.qualified and row.latency is not None
                   and row.failure_rate is not None and 0 <= row.failure_rate < 1), key=cost)


@dataclass(frozen=True)
class BoardResult:
    address: str
    line: str
    latency: int | None = None
    failed: float | None = None
    speed: float | None = None
    colo: str = ""
    checked_at: str = ""


def parse_board(text, line):
    records = {}
    skipped = 0
    for fields in csv.reader(text.splitlines()):
        fields = [value.strip() for value in fields]
        if not fields or not fields[0]:
            continue
        try:
            if len(fields) == 1:
                addresses, invalid, _ = parse_candidates(fields[0])
                if invalid or not addresses:
                    raise ValueError()
                records.update((address, BoardResult(address, line)) for address in addresses)
                continue
            address, latency, loss, speed, colo, checked_at = (fields + [""] * 6)[:6]
            address = ipaddress.ip_address(address).compressed
            if "%" in address or not cloudflare_address(address):
                raise ValueError()
            delay = int(round(float(latency))) if latency else None
            failures = float(loss.removesuffix("%")) / 100 if loss else None
            bandwidth = float(speed) if speed else None
            if (delay is not None and not 0 <= delay <= 120_000) or (
                failures is not None and not 0 <= failures <= 1
            ) or (bandwidth is not None and not 0 <= bandwidth <= 100_000):
                raise ValueError()
            colo = colo.upper()
            if colo and not re.fullmatch(r"[A-Z]{3}", colo):
                raise ValueError()
            records[address] = BoardResult(address, line, delay, failures, bandwidth, colo, checked_at[:32])
        except (ValueError, OverflowError):
            skipped += 1
    return list(records.values())[:MAX_CANDIDATES], skipped


def probe_entry(address, cancelled, plan, deadline):
    timings = []
    for attempt in range(1, plan.attempts + 1):
        if cancelled.is_set() or monotonic() >= deadline:
            return None
        start = monotonic()
        try:
            with socket.create_connection((address, plan.port), timeout=1.5):
                timings.append(max(1, round((monotonic() - start) * 1000)))
        except OSError:
            if (attempt - len(timings)) * 100 > plan.max_failure * plan.attempts:
                break
    return IpResult(
        address, int(median(timings)) if timings else None, attempt - len(timings),
        status="入口可达" if timings else "入口不可达",
        attempts=attempt, port=plan.port,
        checked_at=datetime.now().astimezone().isoformat(timespec="seconds"),
    )


class EdgeConnection(http.client.HTTPSConnection):
    def __init__(self, address, port):
        super().__init__(SPEED_HOST, port, timeout=3, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        transport = socket.create_connection((self.address, self.port), timeout=self.timeout)
        try:
            self.sock = self._context.wrap_socket(transport, server_hostname=SPEED_HOST)
        except BaseException:
            transport.close()
            raise


class DownloadBudget:
    """Only the serial download stage consumes this allowance."""
    def __init__(self, plan, deadline):
        self.plan = plan
        self.deadline = deadline
        self.used = 0

    @property
    def remaining(self):
        return self.plan.budget_mb * MB - self.used


def probe_download(result, cancelled, budget):
    plan = budget.plan
    size = min(budget.remaining, max(12, plan.seconds * 5) * MB)
    connection = None
    result = replace(result, speed=None, status="下载未完成")
    try:
        connection = EdgeConnection(result.address, plan.port)
        connection.request("GET", f"/__down?bytes={size}", headers={"Accept-Encoding": "identity"})
        with connection.getresponse() as response:
            if response.status != 200 or response.getheader("Content-Encoding", "identity") != "identity":
                return replace(result, status=f"下载响应异常 · {response.status}")
            colo = response.getheader("CF-Ray", "").rsplit("-", 1)[-1].upper()
            result = replace(result, colo=colo if re.fullmatch("[A-Z]{3}", colo) else "")
            start = monotonic()
            received = 0
            while received < size and monotonic() - start < plan.seconds:
                if cancelled.is_set() or monotonic() >= budget.deadline:
                    return result
                chunk = response.read1(min(65536, size - received))
                if not chunk:
                    return result
                received += len(chunk)
                budget.used += len(chunk)
            elapsed = monotonic() - start
            if (cancelled.is_set() or monotonic() >= budget.deadline or not received
                    or (elapsed < 1 and received < 2 * MB)):
                return result
            return replace(result, speed=received / max(elapsed, 0.001) / MB, status="HTTPS 通过")
    except (OSError, http.client.HTTPException):
        return replace(result, status="HTTPS 或下载失败")
    finally:
        if connection is not None:
            connection.close()


class CfIpTest:
    def __init__(self, addresses, tcp=None, download=None, *, plan=PLANS[0]):
        self.addresses = list(dict.fromkeys(addresses))
        if len(self.addresses) > MAX_CANDIDATES or not all(cloudflare_address(a) for a in self.addresses):
            raise ValueError("候选 IP 必须位于 Cloudflare 代理网段且不超过单轮上限。")
        self.plan = plan
        self.tcp = tcp
        self.download = download
        self.cancelled = Event()
        self.results = {}
        self.downloaded = 0
        self.passed = 0
        self.used_bytes = 0
        self.reason = ""

    def cancel(self):
        self.cancelled.set()

    def _screen(self, progress, deadline):
        pending = set()
        addresses = iter(self.addresses)

        def probe(address):
            if self.tcp:
                return self.tcp(address, self.cancelled)
            return probe_entry(address, self.cancelled, self.plan, deadline)

        with ThreadPoolExecutor(max_workers=32) as pool:
            last = 0
            while not self.cancelled.is_set() and monotonic() < deadline:
                while len(pending) < 32:
                    address = next(addresses, None)
                    if address is None:
                        break
                    pending.add(pool.submit(probe, address))
                if not pending:
                    break
                done, pending = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    row = future.result()
                    if row is None:
                        continue
                    if row.latency is not None:
                        if row.failure_rate * 100 > self.plan.max_failure:
                            row = replace(row, status="连接不稳定")
                        elif row.latency > self.plan.max_latency:
                            row = replace(row, status="延迟过高")
                        else:
                            row = replace(row, status="初筛通过")
                    self.results[row.address] = row
                if monotonic() - last > 0.15 or len(self.results) == len(self.addresses):
                    progress("TCP 初筛", len(self.results), len(self.addresses))
                    last = monotonic()

    def run(self, progress):
        plan = self.plan
        deadline = monotonic() + 60 * plan.minutes
        budget = DownloadBudget(plan, deadline)
        self._screen(progress, deadline)
        for row in download_queue(self.results.values()):
            if self.cancelled.is_set() or monotonic() >= deadline or budget.remaining < 2 * MB:
                break
            self.downloaded += 1
            speeds = []
            for phase in (("下载测速", "稳定性复测") if plan.repeat else ("下载测速",)):
                if self.cancelled.is_set() or monotonic() >= deadline or budget.remaining < 2 * MB:
                    row = replace(row, status="复测未完成")
                    break
                progress(f"{phase} · 第 {self.downloaded} 个 IP · 已达标", self.passed, plan.target)
                if self.cancelled.is_set():
                    row = replace(row, status="测试未完成")
                    break
                row = (self.download(row, self.cancelled) if self.download
                       else probe_download(row, self.cancelled, budget))
                self.used_bytes = budget.used
                if self.cancelled.is_set() or monotonic() >= deadline:
                    row = replace(row, status="测试未完成")
                    break
                if row.status != "HTTPS 通过" or row.speed is None:
                    break
                if row.speed < plan.min_speed:
                    row = replace(row, status="复测未达标" if speeds else "速度不足")
                    break
                speeds.append(row.speed)
            else:
                row = replace(row, status="达标", speed=min(speeds))
                self.passed += 1
            self.results[row.address] = replace(row, checked_at=datetime.now().astimezone().isoformat(timespec="seconds"))
            if self.passed >= plan.target:
                break
        if self.cancelled.is_set():
            return "已停止"
        if self.passed >= plan.target:
            self.reason = "已达到目标"
        elif monotonic() >= deadline:
            self.reason = "达到时间上限"
        elif budget.remaining < 2 * MB:
            self.reason = "剩余流量不足"
        else:
            self.reason = "候选已测完" if self.downloaded else "没有通过初筛的 IP"
        return "已完成"


def optimized_uri(uri, address, resolve=socket.getaddrinfo):
    if not cloudflare_address(address):
        raise ValueError("所选地址不在 Cloudflare 代理网段。")
    outbound = outbound_for(uri)
    stream = outbound.get("streamSettings", {})
    network = stream.get("network")
    server = server_for(outbound)
    hostname, port = server["address"], server["port"]
    scheme = uri.split("://", 1)[0].lower()
    if scheme not in {"vless", "trojan", "vmess"} or stream.get("security") != "tls" or network not in {"ws", "grpc", "xhttp"} or port not in HTTPS_PORTS:
        raise ValueError("节点需要使用受支持的 Cloudflare TLS 传输及端口。")
    resolved = resolve(hostname, port, type=socket.SOCK_STREAM)
    if not resolved or not all(cloudflare_address(record[4][0]) for record in resolved):
        raise ValueError("节点入口需要指向 Cloudflare 代理网段。")
    if ipaddress.ip_address(resolved[0][4][0]) == ipaddress.ip_address(address):
        raise ValueError("候选与原节点的首选入口相同。")
    if scheme == "vmess":
        payload = json.loads(decode_uri_b64(uri.split("://", 1)[1].split("#", 1)[0]))
        payload["add"] = address
        payload["sni"] = payload.get("sni") or payload.get("host") or hostname
        if network == "ws":
            payload["host"] = payload.get("host") or hostname
        payload["ps"] = (payload.get("ps") or hostname) + " · 优选"
        return "vmess://" + base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False).encode()).decode().rstrip("=")
    url = urlsplit(uri)
    userinfo = url.netloc.rsplit("@", 1)[0]
    selected = f"[{address}]" if ":" in address else address
    query = parse_qsl(url.query, keep_blank_values=True)
    params = dict(query)
    if not (params.get("sni") or params.get("peer")):
        query.append(("sni", hostname))
    if network in {"ws", "xhttp"} and not params.get("host"):
        query.append(("host", hostname))
    return urlunsplit((url.scheme, f"{userinfo}@{selected}:{port}", url.path, urlencode(query), url.fragment))


def compare_verdict(original, optimized):
    def passed(results):
        return [row.latency_ms for row in results if row.status == "passed" and row.latency_ms is not None]

    before, after = passed(original), passed(optimized)
    old_ms = int(median(before)) if before else None
    new_ms = int(median(after)) if after else None
    improved = len(after) >= 2 and (
        len(after) > len(before)
        or (len(after) == len(before) and old_ms - new_ms >= max(15, old_ms * 0.1))
    )
    return len(before), old_ms, len(after), new_ms, improved


class CfComparison:
    def __init__(self, uri, address, core, probe=verify_node):
        self.uri, self.address, self.core, self.probe = uri, address, core, probe
        self.cancelled = Event()
        self.optimized = ""
        self.original_results = []
        self.optimized_results = []
        self.error = ""

    def cancel(self):
        self.cancelled.set()

    def run(self, progress):
        try:
            self.optimized = optimized_uri(self.uri, self.address)
        except OSError:
            self.error = "无法解析原节点的入口地址。"
            return "失败"
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            self.error = "请使用支持 Cloudflare TLS 传输的节点，并选择一个不同于原入口的候选 IP。"
            return "失败"
        sides = ((self.uri, self.original_results), (self.optimized, self.optimized_results))
        for index in range(SAMPLES):
            for uri, results in sides[::(-1 if index % 2 else 1)]:
                if self.cancelled.is_set():
                    return "已停止"
                result = self.probe(self.core, uri, self.cancelled)
                if result is not None:
                    results.append(result)
                progress("原节点与优选入口对照", len(self.original_results) + len(self.optimized_results), SAMPLES * 2)
        return "已停止" if self.cancelled.is_set() else "已完成"
