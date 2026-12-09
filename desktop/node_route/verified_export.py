import base64

import yaml

from .xray_config import UnsupportedNode, outbound_for, server_for


VERIFIED_FORMATS = (
    ("原始节点链接", "nodes.txt"),
    ("Base64 节点列表", "nodes-base64.txt"),
    ("Mihomo / Clash Meta", "node-route.yaml"),
)


def mihomo_proxy(uri, index):
    outbound = outbound_for(uri)
    server = server_for(outbound)
    protocol = outbound["protocol"]
    kind = {"shadowsocks": "ss", "socks": "socks5"}.get(protocol, protocol)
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
    elif server.get("users"):
        account = server["users"][0]
        proxy.update({"username": account["user"], "password": account["pass"]})

    stream = outbound.get("streamSettings", {})
    security = stream.get("security")
    if security in {"tls", "reality"}:
        options = stream[security + "Settings"]
        proxy["tls"] = True
        if options.get("serverName"):
            proxy["sni" if kind == "trojan" else "servername"] = options["serverName"]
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


def render_verified(uris, format_index):
    if format_index in (0, 1):
        links = "\n".join(uris) + "\n" if uris else ""
        content = base64.b64encode(links.encode()).decode() if format_index == 1 else links
        return content, len(uris)

    proxies = []
    for index, uri in enumerate(uris, 1):
        try:
            proxies.append(mihomo_proxy(uri, index))
        except (KeyError, ValueError, TypeError, AttributeError, IndexError):
            continue
    if not proxies:
        return "", 0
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
