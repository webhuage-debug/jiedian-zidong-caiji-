"""Xray outbound conversion adapted from the project's legacy node_validator.py."""

import json
import urllib.parse
from typing import Dict

from .identity import decode_uri_b64 as decode_b64

SUPPORTED = {"vless", "vmess", "trojan", "ss", "socks", "socks5", "hysteria2", "hy2"}


class UnsupportedNode(ValueError):
    pass


def first(query: Dict[str, list], key: str, default: str = "") -> str:
    return query.get(key, [default])[0]


def stream_settings(query: Dict[str, list]) -> dict:
    network = first(query, "type", first(query, "net", "tcp")) or "tcp"
    security = first(query, "security") or "none"
    if network not in {"tcp", "raw", "ws", "grpc", "xhttp"} or security not in {"none", "tls", "reality"}:
        raise UnsupportedNode()
    if first(query, "headerType") not in {"", "none"} or first(query, "extra"):
        raise UnsupportedNode()
    settings = {"network": network}
    if security in ("tls", "reality"):
        settings["security"] = security
        target = {
            "serverName": first(query, "sni", first(query, "peer")),
            "fingerprint": first(query, "fp"),
        }
        if security == "reality":
            if not target["serverName"] or not first(query, "pbk"):
                raise ValueError("missing REALITY parameters")
            target.update({
                "publicKey": first(query, "pbk"),
                "shortId": first(query, "sid"),
                "spiderX": first(query, "spx", "/"),
            })
        elif first(query, "alpn"):
            target["alpn"] = first(query, "alpn").split(",")
        settings[security + "Settings"] = {key: value for key, value in target.items() if value not in ("", False)}
    if network == "ws":
        ws = {"path": first(query, "path", "/")}
        if first(query, "host"):
            ws["headers"] = {"Host": first(query, "host")}
        settings["wsSettings"] = ws
    elif network == "grpc":
        settings["grpcSettings"] = {
            "serviceName": first(query, "serviceName"), "multiMode": first(query, "mode") == "multi"
        }
    elif network == "xhttp":
        settings["xhttpSettings"] = {
            key: value for key, value in {
                "path": first(query, "path", "/"),
                "host": first(query, "host"),
                "mode": first(query, "mode"),
            }.items() if value
        }
    return settings


def parse_standard(node: str, scheme: str) -> dict:
    parsed = urllib.parse.urlsplit(node)
    if not parsed.hostname or not parsed.port:
        raise ValueError("missing server or port")
    query = urllib.parse.parse_qs(parsed.query)
    if scheme == "trojan":
        query.setdefault("security", ["tls"])
    credential = urllib.parse.unquote(parsed.username or "")
    if scheme == "vless":
        user = {"id": credential, "encryption": first(query, "encryption", "none")}
        if first(query, "flow"):
            user["flow"] = first(query, "flow")
        settings = {"vnext": [{"address": parsed.hostname, "port": parsed.port, "users": [user]}]}
    elif scheme == "trojan":
        settings = {"servers": [{"address": parsed.hostname, "port": parsed.port, "password": credential}]}
    else:
        settings = {"servers": [{"address": parsed.hostname, "port": parsed.port}]}
        if credential:
            settings["servers"][0]["users"] = [{"user": credential, "pass": urllib.parse.unquote(parsed.password or "")}]
    return {"protocol": "socks" if scheme == "socks5" else scheme, "settings": settings, "streamSettings": stream_settings(query)}


def parse_vmess(node: str) -> dict:
    payload = json.loads(decode_b64(node.split("://", 1)[1].split("#", 1)[0]))
    if payload.get("type") not in (None, "", "none"):
        raise UnsupportedNode()
    query = {
        "type": [str(payload.get("net", "tcp"))],
        "security": [str(payload.get("tls", ""))],
        "sni": [str(payload.get("sni") or payload.get("host") or "")],
        "host": [str(payload.get("host", ""))],
        "path": [str(payload.get("path", ""))],
        "fp": [str(payload.get("fp") or "")],
        "alpn": [str(payload.get("alpn") or "")],
    }
    user = {"id": payload["id"], "alterId": int(payload.get("aid", 0)), "security": payload.get("scy", "auto")}
    settings = {"vnext": [{"address": payload["add"], "port": int(payload["port"]), "users": [user]}]}
    return {"protocol": "vmess", "settings": settings, "streamSettings": stream_settings(query)}


def parse_ss(node: str) -> dict:
    if "plugin" in urllib.parse.parse_qs(urllib.parse.urlsplit(node).query):
        raise UnsupportedNode()
    value = node.split("://", 1)[1].split("#", 1)[0]
    value = value.split("?", 1)[0]
    if "@" in value:
        userinfo, address = value.rsplit("@", 1)
        secret = decode_b64(userinfo) if ":" not in userinfo else urllib.parse.unquote(userinfo)
    else:
        secret, address = decode_b64(value).rsplit("@", 1)
    method, password = secret.split(":", 1)
    parsed = urllib.parse.urlsplit("//" + address)
    if not parsed.hostname or not parsed.port:
        raise ValueError("missing server or port")
    settings = {"servers": [{"address": parsed.hostname, "port": parsed.port, "method": method, "password": password}]}
    return {"protocol": "shadowsocks", "settings": settings}


def outbound_for(node: str) -> dict:
    scheme = node.split("://", 1)[0].lower()
    if scheme not in SUPPORTED:
        raise UnsupportedNode()
    if scheme == "vmess":
        return parse_vmess(node)
    if scheme == "ss":
        return parse_ss(node)
    if scheme in {"hy2", "hysteria2"}:
        return parse_hysteria2(node)
    return parse_standard(node, scheme)


def parse_hysteria2(node):
    url = urllib.parse.urlsplit(node)
    query = urllib.parse.parse_qs(url.query)
    if first(query, "obfs") or first(query, "mport") or first(query, "pinSHA256"):
        raise UnsupportedNode()
    if not url.hostname or not url.username:
        raise ValueError("missing host or authentication")
    password = urllib.parse.unquote(url.netloc.rsplit("@", 1)[0])
    tls = {"serverName": first(query, "sni", url.hostname), "alpn": ["h3"]}
    return {
        "protocol": "hysteria",
        "settings": {"version": 2, "address": url.hostname, "port": url.port or 443},
        "streamSettings": {
            "network": "hysteria", "security": "tls", "tlsSettings": tls,
            "hysteriaSettings": {"version": 2, "auth": password},
        },
    }


def server_for(outbound):
    settings = outbound["settings"]
    return settings if outbound["protocol"] == "hysteria" else settings.get("vnext", settings.get("servers"))[0]
