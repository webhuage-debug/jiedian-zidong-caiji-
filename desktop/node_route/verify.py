import base64
import http.client
import json
import os
import secrets
import socket
import ssl
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import batched
from pathlib import Path
from threading import Event
from time import monotonic

from .entry_test import ProbeResult, public_address
from .xray_config import UnsupportedNode, outbound_for, server_for


PROBE_HOST = "www.gstatic.com"
PROBE_PATH = "/generate_204"
RUNTIME_FAILURES = {"core_error", "tls_init"}
VERIFY_LABELS = {
    "passed": "真连通过",
    "timeout": "真连超时",
    "failed": "真连失败",
    "unsupported": "暂不支持",
    "invalid": "配置无效",
    "non_public": "已跳过非公网入口",
    "core_error": "检测核心启动失败",
    "tls_init": "HTTPS 环境初始化失败",
    "tls_certificate": "HTTPS 证书校验失败",
    "tls_error": "HTTPS 握手失败",
}


def bundled_core():
    application_dir = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    name = "xray.exe" if os.name == "nt" else "xray"
    return application_dir / "node-route-core" / name


def pin_public_server(outbound):
    server = server_for(outbound)
    host = server["address"]
    addresses = socket.getaddrinfo(host, server["port"], type=socket.SOCK_STREAM)
    choices = [item[4][0] for item in addresses if public_address(item[4][0])]
    if not choices:
        return False
    stream = outbound.get("streamSettings", {})
    if stream.get("security") in {"tls", "reality"}:
        tls = stream[stream["security"] + "Settings"]
        tls["serverName"] = tls.get("serverName") or host
    if stream.get("network") == "ws":
        stream["wsSettings"].setdefault("headers", {}).setdefault("Host", host)
    if stream.get("network") == "xhttp":
        stream["xhttpSettings"].setdefault("host", host)
    server["address"] = choices[0]
    return True


def localhost_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def probe_config(outbound, port, password):
    return {
        "log": {"loglevel": "none"},
        "inbounds": [{
            "listen": "127.0.0.1", "port": port, "protocol": "http",
            "settings": {"accounts": [{"user": "probe", "pass": password}], "allowTransparent": False},
        }],
        "outbounds": [{"protocol": "blackhole", "tag": "block"}, {**outbound, "tag": "node"}],
        "routing": {"rules": [{
            "type": "field", "domain": [f"full:{PROBE_HOST}"], "port": "443", "outboundTag": "node",
        }]},
    }


def verify_node(core, uri, cancelled):
    if cancelled.is_set():
        return None
    try:
        outbound = outbound_for(uri)
        if not pin_public_server(outbound):
            return ProbeResult("non_public")
    except UnsupportedNode:
        return ProbeResult("unsupported")
    except (KeyError, ValueError, TypeError, AttributeError, IndexError):
        return ProbeResult("invalid")
    except OSError:
        return ProbeResult("failed")

    try:
        tls_context = ssl.create_default_context()
    except OSError:
        return ProbeResult("tls_init")

    port = localhost_port()
    password = secrets.token_hex(24)
    config = json.dumps(probe_config(outbound, port, password)).encode()
    try:
        with subprocess.Popen(
            [str(core), "run", "-c", "stdin:"], stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        ) as process:
            try:
                process.stdin.write(config)
                process.stdin.close()
                deadline = monotonic() + 3
                while monotonic() < deadline and process.poll() is None:
                    if cancelled.is_set():
                        return None
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                            break
                    except OSError:
                        cancelled.wait(0.05)
                else:
                    return ProbeResult("core_error")

                auth = base64.b64encode(f"probe:{password}".encode()).decode()
                connection = http.client.HTTPSConnection(
                    "127.0.0.1", port, timeout=6, context=tls_context
                )
                connection.set_tunnel(PROBE_HOST, 443, headers={"Proxy-Authorization": f"Basic {auth}"})
                start = monotonic()
                try:
                    connection.request("GET", PROBE_PATH)
                    with connection.getresponse() as response:
                        if response.status == 204:
                            return ProbeResult("passed", max(1, round((monotonic() - start) * 1000)))
                    return ProbeResult("failed")
                except TimeoutError:
                    return ProbeResult("timeout")
                except ssl.SSLCertVerificationError:
                    return ProbeResult("tls_certificate")
                except ssl.SSLError:
                    return ProbeResult("tls_error")
                except (OSError, http.client.HTTPException):
                    return ProbeResult("failed")
                finally:
                    connection.close()
            finally:
                if process.poll() is None:
                    process.kill()
    except OSError:
        return ProbeResult("core_error")


class ProtocolTest:
    def __init__(self, store, candidates, core, probe=verify_node):
        self.store = store
        self.candidates = candidates
        self.core = core
        self.probe = probe
        self.cancelled = Event()
        self.results = {}

    def cancel(self):
        self.cancelled.set()

    def run(self, progress):
        passed = 0
        total = len(self.candidates)
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                for batch in batched(self.candidates, 4):
                    if self.cancelled.is_set():
                        break
                    running = {
                        pool.submit(self.probe, self.core, uri, self.cancelled): fingerprint
                        for fingerprint, uri, *_ in batch
                    }
                    for future in as_completed(running):
                        result = future.result()
                        if result is None or self.cancelled.is_set():
                            continue
                        fingerprint = running[future]
                        self.store.record_verification(fingerprint, result)
                        self.results[fingerprint] = result
                        passed += result.status == "passed"
                        progress(len(self.results), total, passed)
        except (OSError, ValueError):
            return "失败", len(self.results), total, passed
        state = "已停止" if self.cancelled.is_set() else "已完成"
        statuses = {result.status for result in self.results.values()}
        if state == "已完成" and statuses & RUNTIME_FAILURES and statuses <= RUNTIME_FAILURES | {"unsupported", "invalid"}:
            state = "失败"
        return state, len(self.results), total, passed
