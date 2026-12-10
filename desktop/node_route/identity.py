"""Desktop parsing extracted from node_database.py at 9e578a9."""

import base64
import hashlib
import json
import urllib.parse
from typing import Dict, Tuple


def decode_uri_b64(value: str) -> str:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("utf-8", errors="replace")


def _b64_decode_best_effort(value: str) -> str:
    try:
        return decode_uri_b64(value)
    except Exception:
        try:
            return base64.b64decode(value + "=" * (-len(value) % 4)).decode("utf-8", errors="replace")
        except Exception:
            return ""


def _split_host_port(value: str) -> Tuple[str, str]:
    text = str(value or "").strip()
    if not text:
        return "", ""
    if text.startswith("[") and "]:" in text:
        host, port = text.rsplit(":", 1)
        return host.strip("[]"), port
    if ":" in text:
        host, port = text.rsplit(":", 1)
        return host, port
    return text, ""


def uri_metadata(uri: str) -> Dict[str, object]:
    text = str(uri or "")
    protocol = protocol_of(text)
    meta: Dict[str, object] = {
        "protocol": protocol,
        "server": "",
        "port": "",
        "network": "",
        "tls": False,
        "uuid_present": False,
        "credential": "",
        "host": "",
        "sni": "",
        "path": "",
    }
    try:
        if protocol == "vmess":
            payload = text.split("://", 1)[1].split("#", 1)[0]
            data = json.loads(decode_uri_b64(payload))
            meta["server"] = str(data.get("add") or "")
            meta["port"] = str(data.get("port") or "")
            meta["network"] = str(data.get("net") or "")
            meta["tls"] = str(data.get("tls") or "").lower() in ("tls", "true", "1")
            meta["credential"] = str(data.get("id") or "")
            meta["uuid_present"] = bool(str(meta["credential"]).strip())
            meta["host"] = str(data.get("host") or "")
            meta["sni"] = str(data.get("sni") or "")
            meta["path"] = str(data.get("path") or "")
        elif protocol in {"ss", "ssr"}:
            body = text.split("://", 1)[1].split("#", 1)[0].split("?", 1)[0]
            decoded = _b64_decode_best_effort(body)
            candidate = decoded or urllib.parse.unquote(body)
            if "@" in candidate:
                credential, endpoint = candidate.rsplit("@", 1)
                server, port = _split_host_port(endpoint)
            else:
                parsed = urllib.parse.urlsplit(text)
                credential = parsed.username or ""
                server = parsed.hostname or ""
                port = str(parsed.port or "")
            meta["server"] = server
            meta["port"] = str(port or "")
            meta["credential"] = credential
            meta["uuid_present"] = bool(credential)
        else:
            parsed = urllib.parse.urlsplit(text)
            query = urllib.parse.parse_qs(parsed.query)
            meta["server"] = parsed.hostname or ""
            meta["port"] = str(parsed.port or (443 if protocol in {"hy2", "hysteria2"} else ""))
            meta["network"] = (query.get("type") or query.get("net") or [""])[0]
            security = (query.get("security") or [""])[0]
            meta["tls"] = security in ("tls", "reality") or str((query.get("tls") or [""])[0]).lower() in ("1", "true")
            meta["credential"] = urllib.parse.unquote(parsed.username or "")
            if protocol in {"hy2", "hysteria2"} and parsed.password is not None:
                meta["credential"] += ":" + urllib.parse.unquote(parsed.password)
            meta["uuid_present"] = bool(meta["credential"])
            meta["host"] = (query.get("host") or [""])[0]
            meta["sni"] = (query.get("sni") or query.get("peer") or [""])[0]
            meta["path"] = (query.get("path") or [""])[0]
    except (ValueError, KeyError, AttributeError, UnicodeDecodeError, IndexError):
        meta["server"] = ""
    return meta


def node_fingerprint(uri: str) -> str:
    meta = uri_metadata(uri)
    credential = str(meta.get("credential") or "")
    parts = [
        str(meta.get("protocol") or protocol_of(uri)).lower(),
        str(meta.get("server") or "").lower(),
        str(meta.get("port") or ""),
        credential.lower() if meta["protocol"] in ("vless", "vmess") else credential,
        str(meta.get("network") or "").lower(),
        str(meta.get("host") or "").lower(),
        str(meta.get("sni") or "").lower(),
        str(meta.get("path") or ""),
    ]
    if not parts[1] or not parts[2]:
        return hashlib.sha256(str(uri or "").encode("utf-8")).hexdigest()
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def protocol_of(uri: str) -> str:
    return uri.split("://", 1)[0].lower() if "://" in uri else ""
