import ipaddress
import socket
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from itertools import batched
from threading import Event
from time import monotonic
from urllib import request

from .identity import uri_metadata


STATUS_LABELS = {
    "reachable": "入口可达",
    "timeout": "连接超时",
    "unreachable": "连接失败",
    "dns_failed": "解析失败",
    "non_public": "已跳过非公网入口",
    "protocol_only": "需协议测试",
}
RETRYABLE_STATUSES = ("timeout", "unreachable", "dns_failed")
EXCLUDED_STATUSES = (*RETRYABLE_STATUSES, "non_public")
TCP_PROTOCOLS = {"vmess", "vless", "trojan", "ss", "ssr", "socks", "socks5", "naive+https"}
UDP_VERIFY_PROTOCOLS = ("hysteria2", "hy2")
UDP_TRANSPORTS = {"udp", "kcp", "mkcp", "quic", "h3", "udp2raw"}
PROXY_KEYS = {"http", "https", "all", "socks", "socks5"}
MAX_CONCURRENT = 8


def windows_proxy_configured():
    import winreg

    key = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as settings:
            def read(name):
                try:
                    return winreg.QueryValueEx(settings, name)[0]
                except OSError:
                    return None

            return bool((read("ProxyEnable") and read("ProxyServer")) or read("AutoConfigURL"))
    except OSError:
        return False


def proxy_sources():
    sources = []
    if PROXY_KEYS.intersection(request.getproxies_environment()):
        sources.append("代理环境变量")
    if sys.platform == "win32" and windows_proxy_configured():
        sources.append("Windows 系统代理")
    elif sys.platform == "darwin":
        try:
            if PROXY_KEYS.intersection(request.getproxies_macosx_sysconf()):
                sources.append("macOS 系统代理")
        except OSError:
            pass
    return tuple(sources)


@dataclass(frozen=True)
class ProbeResult:
    status: str
    latency_ms: int | None = None
    exit_ip: str = ""
    exit_country: str = ""


def public_address(value):
    address = ipaddress.ip_address(value)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global and not (address.is_multicast or address.is_reserved)


def verification_ready(status, protocol):
    return status == "reachable" or (status == "protocol_only" and protocol in UDP_VERIFY_PROTOCOLS)


def probe_tcp(host, port, cancelled, timeout=2.5):
    if cancelled.is_set():
        return None
    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return ProbeResult("dns_failed")

    timed_out = False
    public = False
    deadline = monotonic() + timeout
    for family, socktype, proto, _, endpoint in addresses:
        if cancelled.is_set():
            return None
        if not public_address(endpoint[0]):
            continue
        public = True
        start = monotonic()
        remaining = deadline - start
        if remaining <= 0:
            timed_out = True
            break
        try:
            with socket.socket(family, socktype, proto) as connection:
                connection.settimeout(remaining)
                connection.connect(endpoint)
                latency_ms = max(1, round((monotonic() - start) * 1000))
            return ProbeResult("reachable", latency_ms)
        except TimeoutError:
            timed_out = True
        except OSError:
            continue
    if not public:
        return ProbeResult("non_public")
    return ProbeResult("timeout" if timed_out else "unreachable")


class EntryTest:
    def __init__(self, store, candidates, probe=probe_tcp):
        self.store = store
        self.candidates = candidates
        self.probe = probe
        self.cancelled = Event()
        self.excluded = {}

    def cancel(self):
        self.cancelled.set()

    def check_endpoint(self, host, port):
        result = self.probe(host, port, self.cancelled)
        if result is not None and result.status in RETRYABLE_STATUSES and not self.cancelled.is_set():
            return self.probe(host, port, self.cancelled)
        return result

    def run(self, on_progress):
        by_endpoint = {}
        unsupported = []
        done = reachable = 0
        total = len(self.candidates)
        try:
            for fingerprint, uri, protocol, host, port in self.candidates:
                if self.cancelled.is_set():
                    return "已停止", done, total, reachable
                if protocol not in TCP_PROTOCOLS or str(uri_metadata(uri)["network"]).lower() in UDP_TRANSPORTS:
                    unsupported.append(fingerprint)
                else:
                    by_endpoint.setdefault((host, port), []).append(fingerprint)
            if unsupported:
                self.store.record_entry_checks(unsupported, ProbeResult("protocol_only"))
                done += len(unsupported)
            on_progress(done, total, reachable)
            with ThreadPoolExecutor(max_workers=MAX_CONCURRENT) as pool:
                for endpoints in batched(by_endpoint, MAX_CONCURRENT):
                    if self.cancelled.is_set():
                        break
                    checks = {
                        pool.submit(self.check_endpoint, host, port): by_endpoint[(host, port)]
                        for host, port in endpoints
                    }
                    for future in as_completed(checks):
                        result = future.result()
                        if result is None:
                            continue
                        fingerprints = checks[future]
                        self.store.record_entry_checks(fingerprints, result)
                        if result.status in EXCLUDED_STATUSES:
                            self.excluded.update(dict.fromkeys(fingerprints, result.status))
                        done += len(fingerprints)
                        if result.status == "reachable":
                            reachable += len(fingerprints)
                        on_progress(done, total, reachable)
        except Exception:
            return "失败", done, total, reachable
        return "已停止" if self.cancelled.is_set() else "已完成", done, total, reachable
