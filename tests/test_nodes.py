"""Airport nodes: share links, Clash / base64 / sing-box subscriptions, sync."""

import base64
import io
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

import pytest

from fbrowser import nodes, singbox
from fbrowser.proxyutil import ProxyError
from fbrowser.schemas import ProfileProxy, ProxyIn, SubscriptionIn
from fbrowser.store import Store

UUID = "8c075608-d756-4da0-8fde-d3abc8597f91"
PBK = "ohXoibQn4yvtQHFpJ8N6VCOwDEu21RJaHSm0x7y8xB4"


def b64(text: str, urlsafe: bool = False) -> str:
    fn = base64.urlsafe_b64encode if urlsafe else base64.b64encode
    return fn(text.encode()).decode().rstrip("=")


VMESS_WS = "vmess://" + b64(json.dumps({
    "v": "2", "ps": "香港 01", "add": "hk.example.com", "port": "443", "id": UUID, "aid": "0", "scy": "auto",
    "net": "ws", "host": "cdn.example.com", "path": "/ray?ed=2048", "tls": "tls", "sni": "", "fp": "chrome",
}))
LINKS = [
    f"ss://{b64('aes-256-gcm:pa:ss@word', urlsafe=True)}@1.2.3.4:8388#SS%20%E6%97%A5%E6%9C%AC",
    "ss://2022-blake3-aes-128-gcm:vuJ%2BVTfQ7RDxsS5%2Fls%2BF7Q%3D%3D@1.2.3.4:8389#SS2022",
    "ss://" + b64("chacha20-ietf-poly1305:pw@5.6.7.8:443") + "#legacy",
    f"ss://{b64('aes-128-gcm:pw')}@1.2.3.4:80/?plugin=obfs-local%3Bobfs%3Dhttp%3Bobfs-host%3Dbing.com#obfs",
    VMESS_WS,
    f"vless://{UUID}@9.9.9.9:443?security=reality&sni=www.microsoft.com&fp=chrome&pbk={PBK}&sid=a1b2"
    "&flow=xtls-rprx-vision&type=tcp#Reality",
    "trojan://p%40ss@t.example.com:443?sni=t.example.com&type=grpc&serviceName=gsvc&allowInsecure=1#Trojan",
    "hy2://secret@h.example.com:443,20000-30000/?sni=h.example.com&obfs=salamander&obfs-password=x&insecure=1#HY2",
    f"tuic://{UUID}:pw@u.example.com:443?congestion_control=bbr&alpn=h3&sni=u.example.com#TUIC",
    "anytls://pw@a.example.com:443?sni=a.example.com#AnyTLS",
    f"vless://{UUID}@v.example.com:443?security=tls&sni=v.example.com&type=httpupgrade&path=%2Fup&host=v.example.com#HU",
]

CLASH = f"""
mixed-port: 7890
proxies:
  - {{name: 剩余流量：99 GB, type: ss, server: 1.1.1.1, port: 1, cipher: aes-128-gcm, password: x}}
  - {{name: C-SS, type: ss, server: 1.2.3.4, port: 8388, cipher: aes-256-gcm, password: "pa:ss"}}
  - {{name: C-WS, type: vmess, server: w.example.com, port: 443, uuid: {UUID}, alterId: 0, cipher: auto, tls: true,
      servername: w.example.com, network: ws, ws-opts: {{path: /vm, headers: {{Host: cdn.example.com}}}}}}
  - name: C-Reality
    type: vless
    server: r.example.com
    port: 443
    uuid: {UUID}
    flow: xtls-rprx-vision
    tls: true
    servername: www.microsoft.com
    client-fingerprint: chrome
    reality-opts: {{public-key: {PBK}, short-id: a1b2}}
  - {{name: C-HY2, type: hysteria2, server: h.example.com, port: 443, password: pw, up: "50 Mbps", down: "200 Mbps"}}
  - {{name: C-TUIC, type: tuic, server: u.example.com, port: 443, uuid: {UUID}, password: pw, congestion-controller: bbr}}
  - {{name: C-SSR, type: ssr, server: 1.1.1.1, port: 1, cipher: none, password: x, obfs: plain, protocol: origin}}
  - {{name: C-HTTP, type: http, server: 2.2.2.2, port: 3128, username: u, password: p, tls: true}}
proxy-groups:
  - {{name: Proxy, type: select, proxies: [C-SS]}}
"""


# ------------------------------------------------------------ share links
def test_every_share_link_parses():
    parsed = [nodes.parse_link(link) for link in LINKS]
    assert [p["type"] for p in parsed] == [
        "shadowsocks", "shadowsocks", "shadowsocks", "shadowsocks", "vmess", "vless", "trojan", "hysteria2", "tuic",
        "anytls", "vless",
    ]
    for p in parsed:
        assert p["outbound"]["server"] == p["host"] and p["outbound"]["server_port"] == p["port"]
        assert "tag" not in p["outbound"]


def test_shadowsocks_forms():
    sip002, plain, legacy, obfs = (nodes.parse_link(link) for link in LINKS[:4])
    assert sip002["name"] == "SS 日本" and sip002["outbound"]["password"] == "pa:ss@word"
    assert plain["outbound"]["password"] == "vuJ+VTfQ7RDxsS5/ls+F7Q=="
    assert (legacy["host"], legacy["port"], legacy["outbound"]["method"]) == ("5.6.7.8", 443, "chacha20-ietf-poly1305")
    assert obfs["outbound"]["plugin"] == "obfs-local" and "obfs-host=bing.com" in obfs["outbound"]["plugin_opts"]


def test_vmess_ws_early_data_and_tls():
    o = nodes.parse_link(VMESS_WS)["outbound"]
    assert o["transport"] == {"type": "ws", "path": "/ray", "headers": {"Host": "cdn.example.com"},
                              "max_early_data": 2048, "early_data_header_name": "Sec-WebSocket-Protocol"}
    assert o["tls"]["server_name"] == "cdn.example.com"  # falls back to the Host header
    assert o["tls"]["utls"] == {"enabled": True, "fingerprint": "chrome"}


def test_vless_reality_and_hysteria2_hopping():
    reality = nodes.parse_link(LINKS[5])["outbound"]
    assert reality["flow"] == "xtls-rprx-vision"
    assert reality["tls"]["reality"] == {"enabled": True, "public_key": PBK, "short_id": "a1b2"}
    assert reality["tls"]["utls"]["enabled"]
    hy2 = nodes.parse_link(LINKS[7])["outbound"]
    assert hy2["server_port"] == 443 and hy2["server_ports"] == ["443:443", "20000:30000"]
    assert hy2["obfs"] == {"type": "salamander", "password": "x"} and hy2["tls"]["insecure"]


def test_unsupported_and_plain_links():
    with pytest.raises(ProxyError):
        nodes.parse_link("ssr://abc")
    with pytest.raises(ProxyError):
        nodes.parse_link(f"vless://{UUID}@x.com:443?type=xhttp#x")
    plain = nodes.parse_link("socks5://u:p@5.6.7.8:1080#我的")
    assert plain["outbound"] is None and plain["type"] == "socks5" and plain["name"] == "我的"


# ----------------------------------------------------------- subscriptions
def test_clash_yaml():
    found, errors = nodes.parse_text(CLASH)
    names = [n["name"] for n in found]
    assert "C-SSR" not in names and len(errors) == 1 and "ssr" in errors[0]
    by = {n["name"]: n for n in found}
    assert by["C-WS"]["outbound"]["transport"]["headers"] == {"Host": "cdn.example.com"}
    assert by["C-Reality"]["outbound"]["tls"]["reality"]["public_key"] == PBK
    assert by["C-HY2"]["outbound"]["up_mbps"] == 50 and by["C-HY2"]["outbound"]["down_mbps"] == 200
    assert by["C-TUIC"]["outbound"]["congestion_control"] == "bbr"
    assert by["C-HTTP"]["type"] == "https" and by["C-HTTP"]["outbound"] is None
    kept = [n for n in found if not nodes.excluded(n["name"], nodes.DEFAULT_EXCLUDE)]
    assert "剩余流量：99 GB" not in [n["name"] for n in kept] and len(kept) == len(found) - 1


def test_base64_and_singbox_json():
    found, errors = nodes.parse_text(base64.b64encode("\n".join(LINKS).encode()).decode())
    assert len(found) == len(LINKS) and not errors
    config = {"outbounds": [{"type": "selector", "tag": "s", "outbounds": ["a"]},
                            {"type": "trojan", "tag": "a", "server": "t.com", "server_port": 443, "password": "x",
                             "detour": "z"},
                            {"type": "direct", "tag": "direct"}]}
    found, _ = nodes.parse_text(json.dumps(config))
    assert [(n["name"], n["type"]) for n in found] == [("a", "trojan")]
    assert "detour" not in found[0]["outbound"]


def test_parse_many_mixed_lines_and_whole_documents():
    items, errors = nodes.parse_many("1.2.3.4:8080:u:p\n\n" + LINKS[6] + "\nnot a proxy", "socks5")
    assert [i["type"] for i in items] == ["socks5", "trojan"] and errors == ["第 4 行：无法识别：not a proxy"]
    items, errors = nodes.parse_many(CLASH)
    assert len(items) == 7 and len(errors) == 1


def test_userinfo_header():
    info = nodes.parse_userinfo("upload=1; download=2.0; total=1073741824; expire=1798761600")
    assert info == {"upload": 1, "download": 2, "total": 1073741824, "expire": 1798761600}
    assert nodes.parse_userinfo("") is None


# ------------------------------------------------------------------ store
@pytest.fixture()
def store(tmp_path):
    s = Store(str(tmp_path / "t.db"))
    yield s
    s.close()


def node(name, host, port=443, kind="trojan"):
    return {"name": name, "type": kind, "host": host, "port": port,
            "outbound": {"type": kind, "server": host, "server_port": port, "password": "x"}}


def test_sync_keeps_ids_and_reports_removed(store):
    sub = store.create_subscription({"url": "https://example.com/sub"})
    store.sync_subscription(sub["id"], [node("A", "a.com"), node("B", "b.com"), node("C", "c.com")])
    ids = {p["name"]: p["id"] for p in store.list_proxies()}
    for name in ("A", "C"):
        store.create_profile({"name": name, "proxy": {"mode": "saved", "proxy_id": ids[name]}})
    store.set_proxy_check(ids["A"], {"ok": True})
    # B renamed (same address), C gone, D new, A's server moved.
    stats = store.sync_subscription(sub["id"], [node("D", "d.com"), node("A", "a2.com"), node("B2", "b.com")])
    assert stats == {"added": 1, "updated": 2, "removed": 1, "affected_profiles": 1}
    after = {p["name"]: p for p in store.list_proxies()}
    assert after["A"]["id"] == ids["A"] and after["A"]["host"] == "a2.com" and after["A"]["check"] is None
    assert after["B2"]["id"] == ids["B"]
    assert [p["name"] for p in store.list_proxies()] == ["D", "A", "B2"]  # subscription order
    listed = store.list_subscriptions()[0]
    assert listed["node_count"] == 3 and listed["profile_count"] == 1


def test_delete_subscription_removes_nodes_only(store):
    sub = store.create_subscription({"url": "https://example.com/sub"})
    store.sync_subscription(sub["id"], [node("A", "a.com")])
    store.create_proxy({"type": "http", "host": "1.2.3.4", "port": 8080})
    store.delete_subscription(sub["id"])
    assert [p["host"] for p in store.list_proxies()] == ["1.2.3.4"]


def test_old_database_gains_node_columns(tmp_path):
    import sqlite3

    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("CREATE TABLE proxies (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL DEFAULT '', "
               "type TEXT NOT NULL DEFAULT 'http', host TEXT NOT NULL, port INTEGER NOT NULL, username TEXT NOT NULL "
               "DEFAULT '', password TEXT NOT NULL DEFAULT '', remark TEXT NOT NULL DEFAULT '', check_json TEXT, "
               "created_at REAL NOT NULL)")
    db.execute("INSERT INTO proxies(host, port, created_at) VALUES('1.2.3.4', 80, 0)")
    db.commit()
    db.close()
    s = Store(str(tmp_path / "old.db"))
    p = s.list_proxies()[0]
    assert p["outbound"] is None and p["subscription_id"] is None and p["host"] == "1.2.3.4"
    s.close()


# ---------------------------------------------------------------- schemas
def test_node_schema_takes_address_from_outbound():
    o = nodes.parse_link(LINKS[6])["outbound"]
    p = ProxyIn(type="http", host="wrong", port=1, username="u", outbound={**o, "tag": "x"})
    assert (p.type, p.host, p.port, p.username) == ("trojan", "t.example.com", 443, "")
    assert "tag" not in p.outbound
    with pytest.raises(ValueError):
        ProxyIn(outbound={"type": "direct", "server": "x", "server_port": 1})
    with pytest.raises(ValueError):
        ProxyIn(type="vmess", host="x", port=1)
    assert ProfileProxy(mode="none", type="vmess").type == "http"
    with pytest.raises(ValueError):
        SubscriptionIn(url="https://x", exclude="(")


# ------------------------------------------------------------- sing-box
def test_bridge_config_routes_each_inbound_to_its_node():
    b = singbox.Bridge([nodes.parse_link(LINKS[6])["outbound"], nodes.parse_link(LINKS[7])["outbound"]], auth=True)
    b.ports = [41000, 41001]
    cfg = b.config()
    assert [i["listen_port"] for i in cfg["inbounds"]] == [41000, 41001]
    assert all(i["listen"] == "127.0.0.1" and i["users"][0]["username"] == b.username for i in cfg["inbounds"])
    assert cfg["route"]["rules"] == [{"inbound": ["in0"], "outbound": "out0"}, {"inbound": ["in1"], "outbound": "out1"}]
    assert cfg["route"]["final"] == "direct"
    single = singbox.Bridge([cfg["outbounds"][0]])
    single.ports = [41002]
    assert single.config()["route"]["final"] == "out0" and "users" not in single.config()["inbounds"][0]
    assert b.proxy(1) == {"type": "http", "host": "127.0.0.1", "port": 41001, "username": b.username,
                          "password": b.password}


def test_release_zip_keeps_dlls():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("sing-box-1.14.8-windows-amd64/sing-box.exe", b"exe")
        zf.writestr("sing-box-1.14.8-windows-amd64/libcronet.dll", b"dll")
        zf.writestr("sing-box-1.14.8-windows-amd64/LICENSE", b"l")
    buf.seek(0)
    files = singbox._extract(buf, "sing-box-1.14.8-windows-amd64.zip")
    assert files == {"sing-box.exe": b"exe", "libcronet.dll": b"dll", "LICENSE": b"l"}


@pytest.mark.skipif(not os.environ.get("SINGBOX_BIN"), reason="set SINGBOX_BIN to a sing-box binary")
def test_sing_box_accepts_every_generated_config():
    outbounds = [n["outbound"] for n in nodes.parse_text("\n".join(LINKS))[0]]
    outbounds += [n["outbound"] for n in nodes.parse_text(CLASH)[0] if n["outbound"]]
    b = singbox.Bridge(outbounds, auth=True)
    b.ports = list(range(42000, 42000 + len(outbounds)))
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(b.config(), fh)
    try:
        res = subprocess.run([os.environ["SINGBOX_BIN"], "check", "-c", fh.name], capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
    finally:
        os.unlink(fh.name)
