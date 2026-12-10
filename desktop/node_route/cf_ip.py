import base64
import csv
import http.client
import ipaddress
import json
import re
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor, as_completed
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
MAX_CANDIDATES = 48
SPEED_HOST = "speed.cloudflare.com"
DOWNLOAD_BYTES = 1_000_000
DOWNLOAD_LIMIT = 5
SAMPLES = 3
HTTPS_PORTS = {443, 2053, 2083, 2087, 2096, 8443}


def cloudflare_address(value):
    address = ipaddress.ip_address(value)
    return any(address in network for network in NETWORKS)


def sample(network, count):
    return [
        str(network.network_address + (network.num_addresses * index // (count + 1)))
        for index in range(1, count + 1)
    ]


DEFAULT_ADDRESSES = tuple(sample(network, 1)[0] for network in NETWORKS)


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
        count = min(network.num_addresses, 4)
        addresses.update(dict.fromkeys(sample(network, count)))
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


def probe_entry(address, cancelled):
    timings = []
    for _ in range(SAMPLES):
        if cancelled.is_set():
            return None
        start = monotonic()
        try:
            with socket.create_connection((address, 443), timeout=1.5):
                timings.append(max(1, round((monotonic() - start) * 1000)))
        except OSError:
            continue
    return IpResult(
        address, int(median(timings)) if timings else None, SAMPLES - len(timings),
        status="入口可达" if timings else "入口不可达",
        checked_at=datetime.now().astimezone().isoformat(timespec="seconds"),
    )


class EdgeConnection(http.client.HTTPSConnection):
    def __init__(self, address):
        super().__init__(SPEED_HOST, timeout=5, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        transport = socket.create_connection((self.address, 443), timeout=self.timeout)
        try:
            self.sock = self._context.wrap_socket(transport, server_hostname=SPEED_HOST)
        except BaseException:
            transport.close()
            raise


def probe_download(result, cancelled):
    connection = None
    try:
        connection = EdgeConnection(result.address)
        connection.request("GET", f"/__down?bytes={DOWNLOAD_BYTES}", headers={"Accept-Encoding": "identity"})
        with connection.getresponse() as response:
            if response.status != 200:
                return replace(result, status=f"HTTPS 返回 {response.status}")
            ray = response.getheader("CF-Ray", "")
            colo = ray.rsplit("-", 1)[-1].upper()
            colo = colo if re.fullmatch(r"[A-Z]{3}", colo) else ""
            start = monotonic()
            received = 0
            while received < DOWNLOAD_BYTES:
                if cancelled.is_set():
                    return result
                if monotonic() - start > 10:
                    return replace(result, colo=colo, status="下载超时")
                chunk = response.read(min(DOWNLOAD_BYTES - received, 32_768))
                if not chunk:
                    break
                received += len(chunk)
            if received != DOWNLOAD_BYTES:
                return replace(result, colo=colo, status="下载未完成")
            speed = received / max(monotonic() - start, 0.001) / 1_000_000
            return replace(result, colo=colo, speed=round(speed, 2), status="HTTPS 通过")
    except (OSError, http.client.HTTPException):
        return replace(result, status="HTTPS 或下载失败")
    finally:
        if connection is not None:
            connection.close()


class CfIpTest:
    def __init__(self, addresses, tcp=probe_entry, download=probe_download):
        self.addresses = list(dict.fromkeys(addresses))[:MAX_CANDIDATES]
        if not all(cloudflare_address(address) for address in self.addresses):
            raise ValueError("候选 IP 必须位于 Cloudflare 代理网段。")
        self.tcp = tcp
        self.download = download
        self.cancelled = Event()
        self.results = {}

    def cancel(self):
        self.cancelled.set()

    def run(self, progress):
        with ThreadPoolExecutor(max_workers=6) as pool:
            scheduled = [pool.submit(self.tcp, address, self.cancelled) for address in self.addresses]
            for future in as_completed(scheduled):
                result = future.result()
                if result is not None:
                    self.results[result.address] = result
                    progress("入口初筛", len(self.results), len(self.addresses))
        best = sorted(
            (row for row in self.results.values() if row.latency is not None),
            key=lambda row: (row.failed, row.latency),
        )[:DOWNLOAD_LIMIT]
        for index, row in enumerate(best, 1):
            if self.cancelled.is_set():
                break
            progress("HTTPS 复测与下载", index, len(best))
            self.results[row.address] = self.download(row, self.cancelled)
        return "已停止" if self.cancelled.is_set() else "已完成"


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
