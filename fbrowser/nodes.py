"""Airport ("机场") nodes: subscriptions and share links → sing-box outbounds.

A node is stored as a proxy whose `outbound` holds a sing-box outbound (without
its tag). Supported: Shadowsocks (incl. obfs / v2ray-plugin), VMess, VLESS
(incl. REALITY), Trojan, Hysteria, Hysteria2, TUIC and AnyTLS, read from:

* Clash / mihomo YAML (`proxies:`), which most airports send to a Clash user agent;
* base64 or plain lists of share links (ss:// vmess:// vless:// trojan:// hy2:// tuic:// ...);
* sing-box JSON (`outbounds:`).

Plain HTTP / SOCKS5 entries become ordinary proxies (no sing-box needed).
"""

import base64
import binascii
import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

import httpx

from .proxyutil import ProxyError, parse_proxy_line

# Most airport panels answer a Clash user agent with a Clash.Meta (mihomo)
# config, which carries every node type with all its parameters.
DEFAULT_USER_AGENT = "clash-verge/v2.2.3"
# Airports list traffic / expiry / website notices as fake nodes.
DEFAULT_EXCLUDE = r"剩余|流量|到期|过期|重置|套餐|官网|网址|更新|订阅|客服|群|expire|traffic|reset|官方"

NODE_TYPES = ("shadowsocks", "vmess", "vless", "trojan", "hysteria", "hysteria2", "tuic", "anytls")
TYPE_LABEL = {
    "shadowsocks": "SS", "vmess": "VMess", "vless": "VLESS", "trojan": "Trojan", "hysteria": "Hysteria",
    "hysteria2": "Hysteria2", "tuic": "TUIC", "anytls": "AnyTLS",
}


class NodeError(ProxyError):
    pass


# --------------------------------------------------------------- helpers
def _b64decode(text: str) -> bytes:
    s = re.sub(r"\s+", "", text).replace("-", "+").replace("_", "/")
    return base64.b64decode(s + "=" * (-len(s) % 4), validate=True)


def _b64text(text: str) -> Optional[str]:
    try:
        return _b64decode(text).decode("utf-8")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None


def _port(value: Any) -> int:
    try:
        port = int(str(value).strip())
    except (TypeError, ValueError):
        raise NodeError(f"端口无效：{value!r}") from None
    if not 0 < port < 65536:
        raise NodeError(f"端口无效：{value!r}")
    return port


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _first(q: Dict[str, List[str]], *keys: str, default: str = "") -> str:
    for key in keys:
        if q.get(key) and q[key][0] != "":
            return q[key][0]
    return default


def _alpn(value: Any) -> List[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(v) for v in value if v]
    return [v.strip() for v in str(value).split(",") if v.strip()]


def _mbps(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    m = re.match(r"\s*(\d+(?:\.\d+)?)", str(value))
    return int(float(m.group(1))) if m else None


def _port_ranges(text: Any) -> List[str]:
    """Port hopping list '443,20000-30000' → sing-box's ['443:443', '20000:30000']."""
    out = []
    for part in re.split(r"[,/]", str(text or "")):
        part = part.strip().replace("-", ":")
        if part:
            out.append(part if ":" in part else f"{part}:{part}")
    return out


def _tls(server_name: str = "", insecure: bool = False, alpn: Any = None, fingerprint: str = "",
         reality_key: str = "", reality_sid: str = "") -> Dict[str, Any]:
    tls: Dict[str, Any] = {"enabled": True}
    if server_name:
        tls["server_name"] = server_name
    if insecure:
        tls["insecure"] = True
    if _alpn(alpn):
        tls["alpn"] = _alpn(alpn)
    if reality_key:
        tls["reality"] = {"enabled": True, "public_key": reality_key, "short_id": reality_sid or ""}
        fingerprint = fingerprint or "chrome"  # REALITY needs uTLS in sing-box
    if fingerprint and fingerprint != "none":
        tls["utls"] = {"enabled": True, "fingerprint": fingerprint}
    return tls


def _ws(path: str = "/", host: str = "", headers: Optional[Dict[str, Any]] = None,
        max_early_data: Any = None, early_header: str = "") -> Dict[str, Any]:
    path = path or "/"
    # v2ray convention: early data size in the path, e.g. /ws?ed=2048
    m = re.search(r"[?&]ed=(\d+)", path)
    if m and not max_early_data:
        max_early_data = int(m.group(1))
        path = re.sub(r"[?&]ed=\d+", "", path) or "/"
        early_header = early_header or "Sec-WebSocket-Protocol"
    t: Dict[str, Any] = {"type": "ws", "path": path}
    hdrs = {str(k): str(v) for k, v in (headers or {}).items() if v}
    if host:
        hdrs["Host"] = host
    if hdrs:
        t["headers"] = hdrs
    if max_early_data:
        t["max_early_data"] = int(max_early_data)
        t["early_data_header_name"] = early_header or "Sec-WebSocket-Protocol"
    return t


def _transport(net: str, host: str = "", path: str = "", service_name: str = "",
               header_type: str = "", headers: Optional[Dict[str, Any]] = None,
               max_early_data: Any = None, early_header: str = "") -> Optional[Dict[str, Any]]:
    net = (net or "tcp").lower()
    if net in ("tcp", "raw", ""):
        if header_type == "http":  # HTTP header camouflage over plain TCP
            t: Dict[str, Any] = {"type": "http", "method": "GET", "path": path or "/"}
            if host:
                t["host"] = [h.strip() for h in host.split(",") if h.strip()]
            return t
        return None
    if net == "ws":
        return _ws(path, host, headers, max_early_data, early_header)
    if net == "grpc":
        return {"type": "grpc", "service_name": service_name or path or ""}
    if net in ("h2", "http"):
        t = {"type": "http", "path": path or "/"}
        if host:
            t["host"] = [h.strip() for h in host.split(",") if h.strip()]
        return t
    if net == "httpupgrade":
        t = {"type": "httpupgrade", "path": path or "/"}
        if host:
            t["host"] = host
        return t
    if net == "quic":
        return {"type": "quic"}
    raise NodeError(f"sing-box 不支持 {net} 传输方式")


def _node(name: str, outbound: Dict[str, Any]) -> Dict[str, Any]:
    if not outbound.get("server") or not outbound.get("server_port"):
        raise NodeError("节点缺少服务器地址或端口")
    return {
        "name": (name or f"{outbound['server']}:{outbound['server_port']}").strip(),
        "type": outbound["type"],
        "host": outbound["server"],
        "port": int(outbound["server_port"]),
        "outbound": outbound,
    }


def _plain(name: str, proxy: Dict[str, Any]) -> Dict[str, Any]:
    proxy = dict(proxy)
    proxy["name"] = name or ""
    proxy["outbound"] = None
    return proxy


# ------------------------------------------------------------ share links
def _ss_plugin(raw: str) -> Tuple[str, str]:
    """SIP003 plugin string 'obfs-local;obfs=http;obfs-host=x' → (name, opts)."""
    name, _, opts = unquote(raw).partition(";")
    name = {"simple-obfs": "obfs-local", "obfs": "obfs-local"}.get(name, name)
    if name not in ("obfs-local", "v2ray-plugin"):
        raise NodeError(f"sing-box 不支持 Shadowsocks 插件 {name}")
    return name, opts


def parse_ss(link: str) -> Dict[str, Any]:
    body = link[len("ss://"):]
    body, _, frag = body.partition("#")
    name = unquote(frag)
    body, _, query = body.partition("?")
    body = body.rstrip("/")
    if "@" in body:
        userinfo, _, hostport = body.rpartition("@")
        decoded = _b64text(userinfo) if ":" not in unquote(userinfo) else None
        method, _, password = (decoded or unquote(userinfo)).partition(":")
    else:  # legacy: everything base64-encoded
        decoded = _b64text(body)
        if not decoded or "@" not in decoded:
            raise NodeError("无法解析 ss 链接")
        cred, _, hostport = decoded.rpartition("@")
        method, _, password = cred.partition(":")
    host, _, port = hostport.rpartition(":")
    out: Dict[str, Any] = {"type": "shadowsocks", "server": host.strip("[]"), "server_port": _port(port),
                           "method": method, "password": password}
    plugin = _first(parse_qs(query), "plugin")
    if plugin:
        out["plugin"], out["plugin_opts"] = _ss_plugin(plugin)
    return _node(name, out)


def parse_vmess(link: str) -> Dict[str, Any]:
    text = _b64text(link[len("vmess://"):].split("#")[0])
    if not text:
        raise NodeError("无法解析 vmess 链接")
    try:
        v = json.loads(text)
    except ValueError:
        raise NodeError("无法解析 vmess 链接（不是 v2rayN 格式）") from None
    host = str(v.get("host") or "")
    out: Dict[str, Any] = {
        "type": "vmess", "server": str(v.get("add", "")).strip(), "server_port": _port(v.get("port")),
        "uuid": str(v.get("id", "")), "security": str(v.get("scy") or "auto"), "alter_id": int(v.get("aid") or 0),
    }
    if str(v.get("tls", "")).lower() == "tls":
        out["tls"] = _tls(str(v.get("sni") or host.split(",")[0]), _truthy(v.get("allowInsecure", v.get("insecure", ""))),
                          v.get("alpn"), str(v.get("fp") or ""))
    transport = _transport(str(v.get("net") or "tcp"), host, str(v.get("path") or ""),
                           service_name=str(v.get("path") or ""), header_type=str(v.get("type") or ""))
    if transport:
        out["transport"] = transport
    return _node(str(v.get("ps") or ""), out)


def _url_node(link: str):
    parts = urlsplit(link)
    if not parts.hostname:
        raise NodeError("链接缺少服务器地址")
    return parts, parse_qs(parts.query), unquote(parts.fragment)


def parse_vless(link: str) -> Dict[str, Any]:
    p, q, name = _url_node(link)
    out: Dict[str, Any] = {"type": "vless", "server": p.hostname, "server_port": _port(p.port),
                           "uuid": unquote(p.username or "")}
    flow = _first(q, "flow")
    if flow:
        out["flow"] = flow
    security = _first(q, "security", default="none").lower()
    host = _first(q, "host")
    if security in ("tls", "xtls", "reality"):
        out["tls"] = _tls(_first(q, "sni", "peer") or host, _truthy(_first(q, "allowInsecure", "insecure")),
                          _first(q, "alpn"), _first(q, "fp"),
                          _first(q, "pbk") if security == "reality" else "", _first(q, "sid"))
    net = _first(q, "type", default="tcp")
    if net == "xhttp":
        raise NodeError("sing-box 不支持 xhttp 传输方式")
    transport = _transport(net, host, _first(q, "path"), _first(q, "serviceName"), _first(q, "headerType"))
    if transport:
        out["transport"] = transport
    return _node(name, out)


def parse_trojan(link: str) -> Dict[str, Any]:
    p, q, name = _url_node(link)
    host = _first(q, "host")
    out: Dict[str, Any] = {"type": "trojan", "server": p.hostname, "server_port": _port(p.port),
                           "password": unquote(p.username or ""),
                           "tls": _tls(_first(q, "sni", "peer") or host, _truthy(_first(q, "allowInsecure", "insecure")),
                                       _first(q, "alpn"), _first(q, "fp"),
                                       _first(q, "pbk") if _first(q, "security") == "reality" else "", _first(q, "sid"))}
    transport = _transport(_first(q, "type", default="tcp"), host, _first(q, "path"), _first(q, "serviceName"),
                           _first(q, "headerType"))
    if transport:
        out["transport"] = transport
    return _node(name, out)


def parse_hysteria2(link: str) -> Dict[str, Any]:
    # hysteria2://auth@host:port[,more-ports]/?sni=..&obfs=salamander&obfs-password=..&insecure=1#name
    body = re.sub(r"^(hysteria2|hy2)://", "", link)
    body, _, frag = body.partition("#")
    body, _, query = body.partition("?")
    auth, _, hostport = body.rstrip("/").rpartition("@")
    host, _, ports = hostport.rpartition(":")
    q = parse_qs(query)
    first_port, _, _more = ports.partition(",")
    out: Dict[str, Any] = {"type": "hysteria2", "server": host.strip("[]"), "server_port": _port(first_port.split("-")[0]),
                           "password": unquote(auth),
                           "tls": _tls(_first(q, "sni", "peer"), _truthy(_first(q, "insecure", "allowInsecure")), _first(q, "alpn"))}
    hop = _first(q, "mport") or (ports if ("," in ports or "-" in ports) else "")
    if hop:
        out["server_ports"] = _port_ranges(hop)
    if _first(q, "obfs") == "salamander":
        out["obfs"] = {"type": "salamander", "password": _first(q, "obfs-password", "obfs_password")}
    return _node(unquote(frag), out)


def parse_tuic(link: str) -> Dict[str, Any]:
    p, q, name = _url_node(link)
    out = {"type": "tuic", "server": p.hostname, "server_port": _port(p.port),
           "uuid": unquote(p.username or ""), "password": unquote(p.password or ""),
           "congestion_control": _first(q, "congestion_control", "congestion-control", default="cubic"),
           "udp_relay_mode": _first(q, "udp_relay_mode", "udp-relay-mode", default="native"),
           "tls": _tls(_first(q, "sni"), _truthy(_first(q, "allow_insecure", "insecure", "allowInsecure")),
                       _first(q, "alpn") or "h3")}
    return _node(name, out)


def parse_hysteria(link: str) -> Dict[str, Any]:
    p, q, name = _url_node(link)
    out: Dict[str, Any] = {"type": "hysteria", "server": p.hostname, "server_port": _port(p.port),
                           "up_mbps": _mbps(_first(q, "upmbps", "up")) or 10,
                           "down_mbps": _mbps(_first(q, "downmbps", "down")) or 50,
                           "tls": _tls(_first(q, "peer", "sni"), _truthy(_first(q, "insecure")), _first(q, "alpn") or "hysteria")}
    if _first(q, "auth"):
        out["auth_str"] = _first(q, "auth")
    if _first(q, "obfsParam", "obfs-password"):
        out["obfs"] = _first(q, "obfsParam", "obfs-password")
    return _node(name, out)


def parse_anytls(link: str) -> Dict[str, Any]:
    p, q, name = _url_node(link)
    out = {"type": "anytls", "server": p.hostname, "server_port": _port(p.port), "password": unquote(p.username or ""),
           "tls": _tls(_first(q, "sni"), _truthy(_first(q, "insecure", "allowInsecure")), _first(q, "alpn"), _first(q, "fp"))}
    return _node(name, out)


LINK_PARSERS = {
    "ss": parse_ss, "vmess": parse_vmess, "vless": parse_vless, "trojan": parse_trojan,
    "hysteria2": parse_hysteria2, "hy2": parse_hysteria2, "tuic": parse_tuic, "hysteria": parse_hysteria,
    "anytls": parse_anytls,
}


def parse_link(link: str) -> Dict[str, Any]:
    link = link.strip()
    scheme = link.split("://", 1)[0].lower() if "://" in link else ""
    if scheme in LINK_PARSERS:
        return LINK_PARSERS[scheme](link)
    if scheme in ("http", "https", "socks5", "socks5h", "socks"):
        url, _, name = link.partition("#")
        return _plain(unquote(name), parse_proxy_line(url.replace("socks://", "socks5://", 1)))
    if scheme == "ssr":
        raise NodeError("不支持 SSR 节点")
    raise NodeError(f"不认识的节点链接：{link[:40]}")


def is_link(line: str) -> bool:
    return bool(re.match(r"^(ss|ssr|vmess|vless|trojan|hysteria2?|hy2|tuic|anytls)://", line.strip(), re.I))


# ----------------------------------------------------------------- clash
def from_clash(p: Dict[str, Any]) -> Dict[str, Any]:
    kind = str(p.get("type", "")).lower()
    name = str(p.get("name", ""))
    server, port = str(p.get("server", "")).strip(), p.get("port")
    sni = str(p.get("servername") or p.get("sni") or "")
    insecure = bool(p.get("skip-cert-verify"))
    fp = str(p.get("client-fingerprint") or "")
    net = str(p.get("network") or "tcp")
    ws = p.get("ws-opts") or {}
    ws_headers = dict(ws.get("headers") or {})
    ws_host = ws_headers.pop("Host", "") or ws_headers.pop("host", "")

    def transport() -> Optional[Dict[str, Any]]:
        if net == "ws" and ws.get("v2ray-http-upgrade"):
            return _transport("httpupgrade", ws_host, ws.get("path", "/"))
        if net == "ws":
            return _ws(ws.get("path", "/"), ws_host, ws_headers, ws.get("max-early-data"), ws.get("early-data-header-name", ""))
        if net == "grpc":
            return _transport("grpc", service_name=str((p.get("grpc-opts") or {}).get("grpc-service-name", "")))
        if net == "h2":
            h2 = p.get("h2-opts") or {}
            hosts = h2.get("host") or []
            return _transport("h2", ",".join(hosts) if isinstance(hosts, list) else str(hosts), h2.get("path", "/"))
        if net == "http":
            h = p.get("http-opts") or {}
            paths = h.get("path") or ["/"]
            hosts = (h.get("headers") or {}).get("Host") or []
            return _transport("tcp", ",".join(hosts) if isinstance(hosts, list) else str(hosts),
                              paths[0] if isinstance(paths, list) else str(paths), header_type="http")
        return _transport(net)

    base = {"server": server, "server_port": _port(port)}
    if kind == "ss":
        out: Dict[str, Any] = {"type": "shadowsocks", **base, "method": p.get("cipher", ""), "password": str(p.get("password", ""))}
        plugin = p.get("plugin")
        if plugin:
            opts = p.get("plugin-opts") or {}
            if plugin == "obfs":
                out["plugin"] = "obfs-local"
                out["plugin_opts"] = f"obfs={opts.get('mode', 'http')}" + (f";obfs-host={opts['host']}" if opts.get("host") else "")
            elif plugin == "v2ray-plugin":
                parts = [f"mode={opts.get('mode', 'websocket')}"]
                if opts.get("tls"):
                    parts.append("tls")
                if opts.get("host"):
                    parts.append(f"host={opts['host']}")
                if opts.get("path"):
                    parts.append(f"path={opts['path']}")
                out["plugin"], out["plugin_opts"] = "v2ray-plugin", ";".join(parts)
            else:
                raise NodeError(f"sing-box 不支持 Shadowsocks 插件 {plugin}")
    elif kind == "vmess":
        out = {"type": "vmess", **base, "uuid": str(p.get("uuid", "")), "security": p.get("cipher") or "auto",
               "alter_id": int(p.get("alterId") or 0)}
        if p.get("tls"):
            out["tls"] = _tls(sni or ws_host, insecure, p.get("alpn"), fp)
    elif kind == "vless":
        out = {"type": "vless", **base, "uuid": str(p.get("uuid", ""))}
        if p.get("flow"):
            out["flow"] = p["flow"]
        reality = p.get("reality-opts") or {}
        if p.get("tls") or reality:
            out["tls"] = _tls(sni or ws_host, insecure, p.get("alpn"), fp,
                              reality.get("public-key", ""), str(reality.get("short-id", "")))
    elif kind == "trojan":
        reality = p.get("reality-opts") or {}
        out = {"type": "trojan", **base, "password": str(p.get("password", "")),
               "tls": _tls(sni or ws_host, insecure, p.get("alpn"), fp, reality.get("public-key", ""),
                           str(reality.get("short-id", "")))}
    elif kind in ("hysteria2", "hy2"):
        out = {"type": "hysteria2", **base, "password": str(p.get("password") or p.get("auth") or ""),
               "tls": _tls(sni, insecure, p.get("alpn"), fp)}
        if p.get("obfs"):
            out["obfs"] = {"type": str(p["obfs"]), "password": str(p.get("obfs-password", ""))}
        if p.get("ports"):
            out["server_ports"] = _port_ranges(p["ports"])
        for key, field in (("up", "up_mbps"), ("down", "down_mbps")):
            if _mbps(p.get(key)):
                out[field] = _mbps(p.get(key))
    elif kind == "hysteria":
        out = {"type": "hysteria", **base, "up_mbps": _mbps(p.get("up")) or 10, "down_mbps": _mbps(p.get("down")) or 50,
               "tls": _tls(sni, insecure, p.get("alpn") or ["hysteria"], fp)}
        if p.get("auth-str") or p.get("auth_str"):
            out["auth_str"] = str(p.get("auth-str") or p.get("auth_str"))
        if p.get("obfs"):
            out["obfs"] = str(p["obfs"])
    elif kind == "tuic":
        out = {"type": "tuic", **base, "uuid": str(p.get("uuid", "")), "password": str(p.get("password", "")),
               "congestion_control": p.get("congestion-controller") or "cubic",
               "udp_relay_mode": p.get("udp-relay-mode") or "native",
               "tls": _tls(sni, insecure, p.get("alpn") or ["h3"], fp)}
        if p.get("reduce-rtt"):
            out["zero_rtt_handshake"] = True
    elif kind == "anytls":
        out = {"type": "anytls", **base, "password": str(p.get("password", "")), "tls": _tls(sni, insecure, p.get("alpn"), fp)}
    elif kind in ("http", "socks5"):
        ptype = "https" if kind == "http" and p.get("tls") else kind
        return _plain(name, {"type": ptype, "host": server, "port": _port(port),
                             "username": str(p.get("username") or ""), "password": str(p.get("password") or "")})
    else:
        raise NodeError(f"不支持 {kind or '未知'} 节点")
    if kind in ("vmess", "vless", "trojan"):
        t = transport()
        if t:
            out["transport"] = t
    return _node(name, out)


def from_singbox(o: Dict[str, Any]) -> Dict[str, Any]:
    if o.get("type") not in NODE_TYPES:
        raise NodeError(f"跳过 {o.get('type')} 出站")
    out = {k: v for k, v in o.items() if k not in ("tag", "detour", "domain_strategy")}
    return _node(str(o.get("tag", "")), out)


# ---------------------------------------------------------- subscription
def parse_text(text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Nodes from a subscription body or pasted text, whatever its format."""
    text = text.strip().lstrip("﻿")
    nodes: List[Dict[str, Any]] = []
    errors: List[str] = []

    def add(fn, item, label) -> None:
        try:
            nodes.append(fn(item))
        except (ProxyError, KeyError, TypeError, ValueError, AttributeError) as exc:
            errors.append(f"{label}：{exc}")

    if text.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("outbounds"), list):
            for o in data["outbounds"]:
                if isinstance(o, dict) and o.get("type") in NODE_TYPES:
                    add(from_singbox, o, o.get("tag", "?"))
            return nodes, errors
    if re.search(r"^proxies\s*:", text, re.M):
        import yaml

        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise NodeError(f"Clash 配置格式错误：{exc}") from None
        for p in (data or {}).get("proxies") or []:
            if isinstance(p, dict):
                add(from_clash, p, str(p.get("name", "?")))
        return nodes, errors
    if "://" not in text:
        decoded = _b64text(text)
        if decoded and "://" in decoded:
            text = decoded
    for line in text.splitlines():
        line = line.strip()
        if line and "://" in line:
            add(parse_link, line, line.split("#")[-1][:40] if "#" in line else line[:40])
    return nodes, errors


def parse_userinfo(header: str) -> Optional[Dict[str, int]]:
    """`subscription-userinfo: upload=1; download=2; total=3; expire=4`"""
    if not header:
        return None
    info = {}
    for part in header.split(";"):
        key, _, value = part.strip().partition("=")
        if key in ("upload", "download", "total", "expire") and value.strip().split(".")[0].isdigit():
            info[key] = int(value.strip().split(".")[0])
    return info or None


async def fetch(url: str, user_agent: str = DEFAULT_USER_AGENT, timeout: float = 30) -> Dict[str, Any]:
    if not re.match(r"^https?://", url.strip(), re.I):
        raise NodeError("订阅地址要以 http:// 或 https:// 开头")
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True,
                                     headers={"User-Agent": user_agent or DEFAULT_USER_AGENT}) as client:
            resp = await client.get(url.strip())
    except httpx.HTTPError as exc:
        raise NodeError(f"无法下载订阅：{type(exc).__name__}: {exc}") from exc
    if resp.status_code >= 400:
        raise NodeError(f"订阅服务器返回 {resp.status_code}")
    nodes, errors = parse_text(resp.text)
    if not nodes and not errors:
        raise NodeError("订阅里没有找到节点")
    disposition = resp.headers.get("content-disposition", "")
    m = re.search(r"filename\*=UTF-8''([^;]+)", disposition) or re.search(r'filename="?([^";]+)', disposition)
    return {
        "nodes": nodes,
        "errors": errors,
        "userinfo": parse_userinfo(resp.headers.get("subscription-userinfo", "")),
        "title": unquote(m.group(1)) if m else "",
        "fetched_at": time.time(),
    }


def excluded(name: str, pattern: str) -> bool:
    if not pattern:
        return False
    try:
        return re.search(pattern, name, re.I) is not None
    except re.error:
        return False



# ------------------------------------------------------------- pasted text
def parse_line(line: str, default_type: str = "http") -> Dict[str, Any]:
    """One proxy or node: a share link, scheme://host:port, or host:port[:user:pass]."""
    if "://" in line:
        return parse_link(line)
    return _plain("", parse_proxy_line(line, default_type))


def _whole_document(text: str) -> bool:
    if text.startswith("{") or re.search(r"^proxies\s*:", text, re.M):
        return True
    if "://" in text:
        return False
    decoded = _b64text(text)
    return bool(decoded and "://" in decoded)


def parse_many(text: str, default_type: str = "http") -> Tuple[List[Dict[str, Any]], List[str]]:
    """Pasted proxies: a whole subscription body (Clash YAML, sing-box JSON,
    base64), or one proxy / share link per line."""
    text = text.strip().lstrip("﻿")
    if _whole_document(text):
        return parse_text(text)
    items, errors = [], []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            items.append(parse_line(line.strip(), default_type))
        except ProxyError as exc:
            errors.append(f"第 {n} 行：{exc}")
    return items, errors


def describe(outbound: Optional[Dict[str, Any]]) -> str:
    """Short transport/security summary, e.g. 'ws · tls' or 'reality'."""
    if not outbound:
        return ""
    bits = []
    t = (outbound.get("transport") or {}).get("type")
    if t:
        bits.append(t)
    tls = outbound.get("tls") or {}
    if tls.get("reality", {}).get("enabled"):
        bits.append("reality")
    elif tls.get("enabled") and outbound.get("type") in ("vmess", "vless"):
        bits.append("tls")
    if outbound.get("plugin"):
        bits.append(outbound["plugin"])
    if outbound.get("obfs"):
        bits.append("obfs")
    return " · ".join(bits)
