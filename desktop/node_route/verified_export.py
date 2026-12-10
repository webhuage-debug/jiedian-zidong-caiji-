import base64
import json

import yaml

from .xray_config import UnsupportedNode, outbound_for, server_for


VERIFIED_FORMATS = (
    ("原始节点链接", "nodes.txt"),
    ("Base64 节点列表", "nodes-base64.txt"),
    ("Mihomo / Clash Meta", "node-route.yaml"),
    ("sing-box", "sing-box.json"),
    ("Xray", "xray-client.json"),
)


def mihomo_proxy(uri, index):
    outbound = outbound_for(uri)
    server = server_for(outbound)
    protocol = outbound["protocol"]
    kind = {"shadowsocks": "ss", "socks": "socks5", "hysteria": "hysteria2"}.get(protocol, protocol)
    proxy = {"name": f"{index:03d} {kind} · {server['address']}", "type": kind,
             "server": server["address"], "port": server["port"]}
    if kind in {"vless", "vmess"}:
        user = server["users"][0]
        proxy["uuid"] = user["id"]
        if kind == "vmess":
            proxy.update({"alterId": user["alterId"], "cipher": user["security"]})
        else:
            if user["encryption"] != "none":
                proxy["encryption"] = user["encryption"]
            if user.get("flow"):
                proxy["flow"] = user["flow"]
    elif kind == "ss":
        proxy.update({"cipher": server["method"], "password": server["password"]})
    elif kind == "trojan":
        proxy["password"] = server["password"]
    elif kind == "hysteria2":
        proxy["password"] = outbound["streamSettings"]["hysteriaSettings"]["auth"]
    elif server.get("users"):
        account = server["users"][0]
        proxy.update({"username": account["user"], "password": account["pass"]})

    stream = outbound.get("streamSettings", {})
    security = stream.get("security")
    if security in {"tls", "reality"}:
        options = stream[security + "Settings"]
        proxy["tls"] = True
        if options.get("serverName"):
            proxy["sni" if kind in {"trojan", "hysteria2"} else "servername"] = options["serverName"]
        if options.get("fingerprint"):
            proxy["client-fingerprint"] = options["fingerprint"]
        if options.get("alpn"):
            proxy["alpn"] = options["alpn"]
        if security == "reality":
            proxy["reality-opts"] = {"public-key": options["publicKey"], "short-id": options.get("shortId", "")}
    network = stream.get("network", "tcp")
    if network == "ws":
        proxy.update({"network": "ws", "ws-opts": stream["wsSettings"]})
    elif network == "grpc":
        settings = stream["grpcSettings"]
        if settings["multiMode"]:
            raise UnsupportedNode()
        proxy.update({"network": "grpc", "grpc-opts": {"grpc-service-name": settings["serviceName"]}})
    elif network == "xhttp":
        if kind != "vless":
            raise UnsupportedNode()
        proxy.update({"network": "xhttp", "xhttp-opts": stream["xhttpSettings"]})
    return proxy


def singbox_outbound(uri, index):
    proxy = mihomo_proxy(uri, index)
    kind = {"ss": "shadowsocks", "socks5": "socks"}.get(proxy["type"], proxy["type"])
    outbound = {"type": kind, "tag": proxy["name"], "server": proxy["server"], "server_port": proxy["port"]}
    if kind in {"vless", "vmess"}:
        outbound["uuid"] = proxy["uuid"]
        if kind == "vmess":
            outbound.update(security=proxy["cipher"], alter_id=proxy["alterId"])
        elif proxy.get("encryption"):
            raise UnsupportedNode()
        elif proxy.get("flow"):
            outbound["flow"] = proxy["flow"]
    elif kind == "shadowsocks":
        outbound.update(method=proxy["cipher"], password=proxy["password"])
    elif kind in {"trojan", "hysteria2"}:
        outbound["password"] = proxy["password"]
    elif "username" in proxy:
        outbound.update(username=proxy["username"], password=proxy.get("password", ""))
    if kind == "socks":
        outbound["version"] = "5"
    if proxy.get("tls"):
        tls = {"enabled": True}
        server_name = proxy.get("servername") or proxy.get("sni")
        if server_name:
            tls["server_name"] = server_name
        if proxy.get("alpn"):
            tls["alpn"] = proxy["alpn"]
        if proxy.get("client-fingerprint"):
            tls["utls"] = {"enabled": True, "fingerprint": proxy["client-fingerprint"]}
        if "reality-opts" in proxy:
            options = proxy["reality-opts"]
            tls["reality"] = {"enabled": True, "public_key": options["public-key"], "short_id": options["short-id"]}
        outbound["tls"] = tls
    elif kind == "trojan":
        raise UnsupportedNode()
    network = proxy.get("network")
    if network == "ws":
        outbound["transport"] = {"type": "ws", **proxy["ws-opts"]}
    elif network == "grpc":
        outbound["transport"] = {"type": "grpc", "service_name": proxy["grpc-opts"]["grpc-service-name"]}
    elif network == "xhttp":
        raise UnsupportedNode()
    return outbound


def xray_outbound(uri, index):
    return {**outbound_for(uri), "tag": f"node-{index}"}


def render_verified(uris, format_index):
    if format_index in (0, 1):
        links = "\n".join(uris) + "\n" if uris else ""
        content = base64.b64encode(links.encode()).decode() if format_index == 1 else links
        return content, len(uris)

    convert = {2: mihomo_proxy, 3: singbox_outbound, 4: xray_outbound}[format_index]
    proxies = []
    for index, uri in enumerate(uris, 1):
        try:
            proxies.append(convert(uri, index))
        except (KeyError, ValueError, TypeError, AttributeError, IndexError):
            continue
    if not proxies:
        return "", 0
    if format_index == 3:
        config = {
            "dns": {"servers": [{"type": "local", "tag": "local"}]},
            "inbounds": [{"type": "mixed", "tag": "mixed-in", "listen": "127.0.0.1", "listen_port": 7890}],
            "outbounds": [{"type": "selector", "tag": "节点航线",
                           "outbounds": [proxy["tag"] for proxy in proxies]}, *proxies],
            "route": {"final": "节点航线", "default_domain_resolver": "local"},
        }
        return json.dumps(config, ensure_ascii=False, indent=2) + "\n", len(proxies)
    if format_index == 4:
        config = {
            "log": {"loglevel": "warning"},
            "inbounds": [{"listen": "127.0.0.1", "port": 10808, "protocol": "socks"}],
            "outbounds": proxies,
        }
        return json.dumps(config, ensure_ascii=False, indent=2) + "\n", len(proxies)
    config = {
        "mixed-port": 7890,
        "allow-lan": False,
        "mode": "rule",
        "proxies": proxies,
        "proxy-groups": [{
            "name": "节点航线", "type": "select", "proxies": [proxy["name"] for proxy in proxies],
        }],
        "rules": ["MATCH,节点航线"],
    }
    return yaml.safe_dump(config, allow_unicode=True, sort_keys=False), len(proxies)
