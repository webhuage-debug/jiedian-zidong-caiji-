import base64
import hashlib
import http.client
import socket
import ssl
from time import monotonic
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from urllib.request import getproxies, proxy_bypass

from .entry_test import public_address


MAX_BYTES = 2 * 1024 * 1024
GITHUB_RAW_HOST = "raw.githubusercontent.com"


def normalize_subscription(value):
    value = value.strip()
    if not value or len(value) > 2048 or any(ord(char) < 33 or ord(char) == 127 for char in value):
        raise ValueError("请输入完整的 HTTPS 订阅地址。")
    url = urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username is not None or url.port not in (None, 443) or "%" in url.netloc:
        raise ValueError("订阅来源需要使用公网 HTTPS 地址。")
    host = url.hostname.rstrip(".").encode("idna").decode("ascii")
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("订阅来源需要使用公网 HTTPS 地址。")
    authority = f"[{host}]" if ":" in host else host
    path = quote(url.path or "/", safe="/:@!$&'()*+,;=-._~%")
    query = quote(url.query, safe="/?:@!$&'()*+,;=-._~%")
    return urlunsplit(("https", authority, path, query, ""))


def subscription_key(url):
    return "url:" + hashlib.sha256(url.encode()).hexdigest()


def subscription_label(url, key):
    return f"{urlsplit(url).hostname} · {key[-6:]}"


class PinnedConnection(http.client.HTTPSConnection):
    def __init__(self, hostname, address, timeout, proxy=None):
        super().__init__(hostname, timeout=timeout, context=ssl.create_default_context())
        self.address = address
        self.proxy = proxy

    def connect(self):
        if not self.proxy or self.host != GITHUB_RAW_HOST:
            try:
                self._connect_tls((self.address, 443))
                return
            except ssl.SSLCertVerificationError:
                raise
            except OSError:
                if not self.proxy:
                    raise
        headers = {}
        if self.proxy.username is not None:
            credential = f"{unquote(self.proxy.username)}:{unquote(self.proxy.password or '')}"
            headers["Proxy-Authorization"] = "Basic " + base64.b64encode(credential.encode()).decode()
        target = self.host if self.host == GITHUB_RAW_HOST else self.address
        self.set_tunnel(f"[{target}]" if ":" in target else target, 443, headers)
        self._connect_tls((self.proxy.hostname, self.proxy.port or 80))

    def _connect_tls(self, endpoint):
        transport = socket.create_connection(endpoint, timeout=self.timeout)
        self.sock = transport
        try:
            if self._tunnel_host:
                self._tunnel()
            self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)
        except BaseException:
            transport.close()
            self.sock = None
            raise


def subscription_proxy(host):
    value = getproxies().get("https")
    if not value or proxy_bypass(host):
        return None
    proxy = urlsplit(value if "://" in value else f"http://{value}")
    return proxy if proxy.scheme == "http" and proxy.hostname else None


def fetch_subscription(url, cancelled):
    deadline = monotonic() + 18
    for _ in range(4):
        if cancelled.is_set():
            return ""
        url = normalize_subscription(url)
        parts = urlsplit(url)
        endpoints = socket.getaddrinfo(parts.hostname, 443, type=socket.SOCK_STREAM)
        addresses = list(dict.fromkeys(result[4][0] for result in endpoints))
        if not addresses or any(not public_address(value) for value in addresses):
            raise ValueError("来源解析到了非公网地址。")
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError()
        address = next((value for value in addresses if ":" not in value), addresses[0])
        connection = PinnedConnection(parts.hostname, address, min(6, remaining), subscription_proxy(parts.hostname))
        try:
            target = parts.path + ("?" + parts.query if parts.query else "")
            connection.request("GET", target, headers={
                "Accept": "text/plain, application/yaml, application/json, */*",
                "Accept-Encoding": "identity", "User-Agent": "NodeRoute-Desktop",
            })
            with connection.getresponse() as response:
                if response.status in {301, 302, 303, 307, 308} and response.getheader("Location"):
                    url = urljoin(url, response.getheader("Location"))
                    continue
                if response.status != 200:
                    raise ValueError(f"来源返回 HTTP {response.status}。")
                if "text/html" in response.getheader("Content-Type", "").lower():
                    raise ValueError("请提供订阅或文本文件地址。")
                body = bytearray()
                while len(body) <= MAX_BYTES:
                    if cancelled.is_set():
                        return ""
                    if monotonic() >= deadline:
                        raise TimeoutError()
                    chunk = response.read1(min(65536, MAX_BYTES + 1 - len(body)))
                    if not chunk:
                        return body.decode("utf-8-sig", errors="replace")
                    body.extend(chunk)
                raise ValueError("订阅超过大小限制。")
        finally:
            connection.close()
    raise ValueError("订阅重定向次数过多。")
