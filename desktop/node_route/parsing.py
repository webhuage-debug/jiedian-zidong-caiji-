"""Desktop parsing extracted from node_collector.py at 9e578a9."""

import base64
import json
import re
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import yaml


NODE_SCHEMES = (
    "vless",
    "vmess",
    "ss",
    "ssr",
    "trojan",
    "hysteria",
    "hysteria2",
    "hy2",
    "tuic",
    "wireguard",
    "wg",
    "mieru",
    "juicity",
    "naive+https",
    "socks",
    "socks5",
)


SCHEME_PATTERN = "|".join(re.escape(item) for item in sorted(NODE_SCHEMES, key=len, reverse=True))


NODE_RE = re.compile(r"(?i)(?<![A-Za-z0-9+.-])(" + SCHEME_PATTERN + r")://[^\s\"'<>`\]\[{}|]+")




BASE64_RE = re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/_-]{32,}={0,2}(?![A-Za-z0-9+/=_-])")


TEXT_SUFFIXES = {
    ".txt", ".yaml", ".yml", ".json", ".conf", ".config", ".list", ".csv",
    ".md", ".ini", ".toml", ".sub", ".base64", ".b64", ".jsonl",
}


LIKELY_NAMES = (
    "sub", "subscription", "node", "nodes", "proxy", "config", "clash", "sing", "singbox",
    "xray", "v2ray", "base64", "vless", "vmess", "ss", "shadowsocks", "trojan", "hy2",
    "hysteria", "tuic", "wireguard", "protocol",
)


HIGH_VALUE_PATHS = (
    "sub", "subs", "subscriptions", "subscription", "protocols", "protocol", "base64", "raw",
    "clash", "singbox", "sing-box", "surge", "proxy", "proxies",
    "v2ray", "xray", "vless", "vmess", "shadowsocks", "trojan", "ssr", "hy2",
    "hysteria", "tuic", "wireguard",
)


LOW_VALUE_PATHS = (
    "/.github/", "/.git/", "/node_modules/", "/vendor/", "/dist/", "/build/",
    "/docs/", "/doc/", "/website/", "/site/", "/test/", "/tests/", "/script/", "/scripts/",
    "/assets/", "/asset/", "/images/", "/image/", "/icons/", "/icon/", "/textures/", "/texture/",
    "/css/", "/js/", "/pages/", "/public/assets/", "/src/settings/", "/src/contents/", "/src/utils/",
)


LOW_VALUE_FILES = ("license", "changelog", "contributing", "code_of_conduct", ".lock")


README_NODE_HINTS = ("vmess://", "vless://", "trojan://", "ss://", "ssr://")


TRAILING_PUNCTUATION = ".,;:!?)]}"


def trim_value(value: str) -> str:
    return value.rstrip(TRAILING_PUNCTUATION)


def decode_base64(candidate: str) -> Optional[str]:
    compact = "".join(candidate.split())
    if len(compact) < 32:
        return None
    padded = compact + "=" * (-len(compact) % 4)
    for altchars in (None, b"-_"):
        try:
            decoded = base64.b64decode(padded, altchars=altchars, validate=True)
            text = decoded.decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        printable = sum(char.isprintable() or char in "\r\n\t" for char in text)
        if text and printable / len(text) > 0.9:
            return text
    return None


def encoded(value) -> str:
    return urllib.parse.quote(str(value), safe="")


def first_present(*values):
    for value in values:
        if value not in (None, "", False):
            return value
    return None


def nested_get(value: dict, *path):
    current = value
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def add_query(query: dict, key: str, value) -> None:
    if value not in (None, "", False):
        query[key] = value


def proxy_uri(proxy: dict) -> Optional[str]:
    kind = str(proxy.get("type", "")).lower()
    scheme = {"shadowsocks": "ss", "hy2": "hysteria2"}.get(kind, kind)
    server = proxy.get("server") or proxy.get("address")
    port = proxy.get("port") or proxy.get("server_port")
    name = encoded(proxy.get("name") or proxy.get("tag") or "")
    if not scheme or not server or not port:
        return None
    suffix = "#" + name if name else ""
    if scheme == "ss":
        method = proxy.get("cipher") or proxy.get("method")
        password = proxy.get("password")
        if not method or password is None:
            return None
        secret = base64.urlsafe_b64encode((str(method) + ":" + str(password)).encode()).decode().rstrip("=")
        return "ss://" + secret + "@" + str(server) + ":" + str(port) + suffix
    if scheme == "vmess":
        payload = {
            "v": "2",
            "ps": proxy.get("name") or proxy.get("tag") or "",
            "add": server,
            "port": str(port),
            "id": proxy.get("uuid") or proxy.get("id") or "",
            "aid": str(proxy.get("alterId") or proxy.get("alter_id") or 0),
            "scy": proxy.get("cipher") or "auto",
            "net": proxy.get("network") or proxy.get("transport", {}).get("type") or "tcp",
            "type": "none",
            "host": proxy.get("servername") or proxy.get("sni") or "",
            "path": "",
            "tls": "tls" if proxy.get("tls") or proxy.get("security") == "tls" else "",
        }
        if not payload["id"]:
            return None
        return "vmess://" + base64.urlsafe_b64encode(
            json.dumps(payload, separators=(",", ":")).encode()
        ).decode().rstrip("=")
    credential = proxy.get("uuid") or proxy.get("password") or proxy.get("token")
    if scheme == "tuic" and proxy.get("uuid") and proxy.get("password"):
        credential = str(proxy["uuid"]) + ":" + str(proxy["password"])
    if credential is None:
        return None
    query = {}
    transport = proxy.get("transport") if isinstance(proxy.get("transport"), dict) else {}
    network = first_present(proxy.get("network"), transport.get("type"))
    if not network:
        for flag, name in (("ws-opts", "ws"), ("grpc-opts", "grpc"), ("xhttp-opts", "xhttp")):
            if isinstance(proxy.get(flag), dict):
                network = name
                break
    add_query(query, "type", network)
    add_query(query, "flow", proxy.get("flow"))
    add_query(query, "sni", first_present(proxy.get("servername"), proxy.get("sni"), transport.get("serverName")))
    add_query(query, "security", proxy.get("security"))
    add_query(query, "alpn", proxy.get("alpn"))
    add_query(query, "fp", first_present(proxy.get("client-fingerprint"), proxy.get("client_fingerprint")))
    add_query(query, "allowInsecure", proxy.get("skip-cert-verify"))
    if proxy.get("tls") and "security" not in query:
        query["security"] = "tls"
    reality_opts = proxy.get("reality-opts") if isinstance(proxy.get("reality-opts"), dict) else {}
    add_query(query, "pbk", first_present(reality_opts.get("public-key"), reality_opts.get("public_key"), proxy.get("public-key"), proxy.get("public_key")))
    add_query(query, "sid", first_present(reality_opts.get("short-id"), reality_opts.get("short_id"), proxy.get("short-id"), proxy.get("short_id")))
    add_query(query, "spx", first_present(reality_opts.get("spider-x"), reality_opts.get("spider_x")))
    if "pbk" in query:
        query["security"] = "reality"
    ws_opts = proxy.get("ws-opts") if isinstance(proxy.get("ws-opts"), dict) else {}
    xhttp_opts = proxy.get("xhttp-opts") if isinstance(proxy.get("xhttp-opts"), dict) else {}
    headers = ws_opts.get("headers") if isinstance(ws_opts.get("headers"), dict) else {}
    add_query(query, "path", first_present(ws_opts.get("path"), xhttp_opts.get("path"), transport.get("path"), proxy.get("path")))
    add_query(query, "host", first_present(headers.get("Host"), headers.get("host"), ws_opts.get("host"), xhttp_opts.get("host"), transport.get("host"), proxy.get("host")))
    grpc_opts = proxy.get("grpc-opts") if isinstance(proxy.get("grpc-opts"), dict) else {}
    add_query(query, "serviceName", first_present(grpc_opts.get("grpc-service-name"), grpc_opts.get("serviceName"), nested_get(transport, "grpcSettings", "serviceName")))
    add_query(query, "mode", first_present(xhttp_opts.get("mode"), nested_get(transport, "xhttpSettings", "mode")))
    query_text = urllib.parse.urlencode(query, doseq=True)
    return (
        scheme + "://" + encoded(credential) + "@" + str(server) + ":" + str(port)
        + ("?" + query_text if query_text else "") + suffix
    )


def structured_nodes(text: str) -> List[str]:
    if len(text) > 4 * 1024 * 1024:
        return []
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError:
        return []
    nodes: List[str] = []
    visited = set()

    def visit(value) -> None:
        if isinstance(value, (dict, list)):
            if id(value) in visited:
                return
            visited.add(id(value))
        if isinstance(value, dict):
            if value.get("type") and (value.get("server") or value.get("address")):
                uri = proxy_uri(value)
                if uri:
                    nodes.append(uri)
            for key in ("proxies", "outbounds"):
                visit(value.get(key))
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(document)
    return nodes


def extract_node_links(
    text: str,
    depth: int = 0,
    seen_payloads: Optional[Set[str]] = None,
) -> List[str]:
    findings = [trim_value(match.group(0)) for match in NODE_RE.finditer(text)]
    seen_payloads = seen_payloads if seen_payloads is not None else set()
    findings.extend(structured_nodes(text))

    if depth >= 2:
        return findings

    candidates = [text.strip()] if len(text.strip()) >= 32 else []
    candidates.extend(match.group(0) for match in BASE64_RE.finditer(text))
    for candidate in candidates:
        decoded = decode_base64(candidate)
        if not decoded or decoded in seen_payloads or decoded == text:
            continue
        seen_payloads.add(decoded)
        findings.extend(extract_node_links(decoded, depth + 1, seen_payloads))
    return findings


def should_download(path: str, size: Optional[int], max_bytes: int) -> bool:
    lowered = "/" + path.lower()
    if size is not None and (size <= 0 or size > max_bytes):
        return False
    if is_low_value_path(path):
        return False
    suffix = Path(path).suffix.lower()
    name = Path(path).name.lower()
    if any(name.startswith(item) or item in name for item in LOW_VALUE_FILES):
        return False
    return suffix in TEXT_SUFFIXES or any(hint in lowered for hint in LIKELY_NAMES)


def is_high_value_path(path: str) -> bool:
    lowered = path.lower()
    return any(hint in lowered for hint in HIGH_VALUE_PATHS)


def is_low_value_path(path: str) -> bool:
    normalized = "/" + path.strip("/").lower() + "/"
    if "/src/" in normalized and is_high_value_path(path):
        return False
    return any(part in normalized for part in LOW_VALUE_PATHS)


def should_parse_file_content(path: str, text: str) -> bool:
    if Path(path).name.lower().startswith("readme"):
        lowered = text.lower()
        return any(hint in lowered for hint in README_NODE_HINTS)
    return True


def path_priority(path: str, profile_scores: Optional[Dict[str, int]] = None) -> Tuple[int, int, str]:
    lowered = path.lower()
    profile_score = (profile_scores or {}).get(path, 0)
    if any(hint in lowered for hint in HIGH_VALUE_PATHS):
        return (0, -profile_score, lowered)
    if Path(path).name.lower().startswith("readme"):
        return (3, -profile_score, lowered)
    if any(hint in lowered for hint in LIKELY_NAMES):
        return (1, -profile_score, lowered)
    return (2, -profile_score, lowered)
