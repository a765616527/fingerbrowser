"""Unit tests for the parts that need no browser: parsing, cookies, launch mapping, storage."""

import time

import pytest

from fbrowser import cookies, fingerprint, proxyutil
from fbrowser.schemas import FingerprintSettings
from fbrowser.store import Store


# ------------------------------------------------------------------ proxies
@pytest.mark.parametrize(
    "line, expected",
    [
        ("1.2.3.4:8080", ("http", "1.2.3.4", 8080, "", "")),
        ("1.2.3.4:8080:user:pass", ("http", "1.2.3.4", 8080, "user", "pass")),
        ("127.0.0.1:11080:u1:p@ss:w#rd", ("http", "127.0.0.1", 11080, "u1", "p@ss:w#rd")),
        ("user:pass@1.2.3.4:80", ("http", "1.2.3.4", 80, "user", "pass")),
        ("u1:p@ss@1.2.3.4:8080", ("http", "1.2.3.4", 8080, "u1", "p@ss")),
        ("socks5://u:p@ss@h.example:1080", ("socks5", "h.example", 1080, "u", "p@ss")),
        ("socks5h://h.example:1080", ("socks5", "h.example", 1080, "", "")),
        ("http://u1:p%40ss@1.2.3.4:3128", ("http", "1.2.3.4", 3128, "u1", "p@ss")),
    ],
)
def test_parse_proxy_line(line, expected):
    p = proxyutil.parse_proxy_line(line)
    assert (p["type"], p["host"], p["port"], p["username"], p["password"]) == expected


@pytest.mark.parametrize("line", ["", "nonsense", "host:notaport", "ftp://h:21", "1.2.3.4:70000"])
def test_parse_proxy_line_rejects(line):
    with pytest.raises(proxyutil.ProxyError):
        proxyutil.parse_proxy_line(line)


def test_proxy_url_escapes_credentials():
    url = proxyutil.proxy_url({"type": "socks5", "host": "h", "port": 1, "username": "a@b", "password": "p:/#"})
    assert url == "socks5://a%40b:p%3A%2F%23@h:1"


def test_playwright_proxy_only_passes_http_credentials():
    http = proxyutil.playwright_proxy({"type": "http", "host": "h", "port": 3128, "username": "u", "password": "p"})
    assert http == {"server": "http://h:3128", "username": "u", "password": "p"}
    socks = proxyutil.playwright_proxy({"type": "socks5", "host": "h", "port": 1080, "username": "u", "password": "p"})
    assert socks == {"server": "socks5://h:1080"}
    assert proxyutil.needs_relay({"type": "socks5", "username": "u"})
    assert not proxyutil.needs_relay({"type": "socks5", "username": ""})
    assert not proxyutil.needs_relay({"type": "http", "username": "u"})


# ------------------------------------------------------------------ cookies
def test_cookie_json_formats():
    future = time.time() + 3600
    parsed = cookies.parse([
        {"domain": ".a.com", "name": "x", "value": "1", "expirationDate": future, "sameSite": "no_restriction", "secure": True},
        {"url": "https://b.com", "name": "y", "value": "2", "session": True},
        {"domain": "c.com", "name": "z", "value": "3", "expires": future * 1000},  # milliseconds
    ])
    assert parsed[0]["sameSite"] == "None" and parsed[0]["domain"] == ".a.com"
    assert "expires" not in parsed[1] and parsed[1]["url"] == "https://b.com"
    assert abs(parsed[2]["expires"] - future) < 1


def test_cookie_netscape_and_clamp():
    text = "# Netscape HTTP Cookie File\n#HttpOnly_.a.com\tTRUE\t/\tTRUE\t1999999999\tsid\tabc\n.b.com\tTRUE\t/\tFALSE\t0\ts\tv\n"
    parsed = cookies.parse(text)
    assert [c["name"] for c in parsed] == ["sid", "s"]
    assert parsed[0]["httpOnly"] and parsed[0]["secure"]
    # Far-future expiry is clamped under Firefox's 400-day cap.
    assert parsed[0]["expires"] <= time.time() + cookies.MAX_LIFETIME + 1
    assert "expires" not in parsed[1]


def test_cookie_clamp_drops_expired():
    assert cookies.clamp([{"name": "a", "value": "", "expires": 10}]) == []


def test_cookie_none_samesite_requires_secure():
    (c,) = cookies.parse([{"domain": "a.com", "name": "n", "value": "v", "sameSite": "none"}])
    assert c["sameSite"] == "Lax"


def test_cookie_errors():
    with pytest.raises(cookies.CookieError):
        cookies.parse("[not json")
    with pytest.raises(cookies.CookieError):
        cookies.parse([{"name": "x", "value": "1"}])  # no domain or url


# -------------------------------------------------------------- launch map
GEO = {
    "ip": "203.0.113.7",
    "config": {
        "geolocation:latitude": 35.0, "geolocation:longitude": 139.0, "timezone": "Asia/Tokyo",
        "locale:language": "ja", "locale:region": "JP",
    },
}
FP = {"navigator": {"platform": "Win32", "userAgent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0)"}}


def test_build_kwargs_auto_follows_exit_ip():
    kw = fingerprint.build_kwargs(FingerprintSettings(), FP, {"server": "http://h:1"}, GEO, False, None)
    cfg = kw["config"]
    assert cfg["timezone"] == "Asia/Tokyo"
    assert cfg["locale:language"] == "ja" and cfg["locale:region"] == "JP"
    assert cfg["geolocation:latitude"] == 35.0
    assert cfg["webrtc:ipv4"] == "203.0.113.7"
    assert kw["os"] == "windows" and kw["proxy"] == {"server": "http://h:1"}
    assert kw["canvas_noise"] is None and kw["block_webrtc"] is False
    # navigator.* must stay unset so Camoufox keeps its own coherence fix-ups.
    assert not any(k.startswith("navigator.") for k in cfg)


def test_build_kwargs_custom_and_block():
    s = FingerprintSettings(
        timezone_mode="custom", timezone="Europe/Berlin", locale_mode="custom", locale="de-DE,en-US",
        geo_mode="block", webrtc="block", canvas="noise", webgl_mode="block", cpu_mode="pin",
        restore_session=True, block_images=True,
    )
    kw = fingerprint.build_kwargs(s, FP, None, GEO, True, ":99")
    cfg = kw["config"]
    assert cfg["timezone"] == "Europe/Berlin"
    assert cfg["locale:language"] == "de" and cfg["locale:region"] == "DE"
    assert "geolocation:latitude" not in cfg and kw["firefox_user_prefs"]["permissions.default.geo"] == 2
    assert kw["block_webrtc"] and "webrtc:ipv4" not in cfg
    assert kw["canvas_noise"] is True and kw["block_webgl"] is True and kw["pin_cpu_cores"] is True
    assert kw["firefox_user_prefs"]["browser.startup.page"] == 3
    assert kw["virtual_display"] == ":99" and kw["headless"] is True and kw["block_images"]


def test_build_kwargs_real_timezone_and_no_geo():
    s = FingerprintSettings(timezone_mode="real")
    kw = fingerprint.build_kwargs(s, FP, None, None, False, None)
    assert "timezone" not in kw["config"] and "webrtc:ipv4" not in kw["config"]


def test_settings_validation():
    s = FingerprintSettings(screen="1920X1080", start_urls=["example.com", " ", "about:blank"])
    assert s.screen == "1920x1080"
    assert s.start_urls == ["https://example.com", "about:blank"]
    with pytest.raises(ValueError):
        FingerprintSettings(screen="huge")


def test_os_of():
    assert fingerprint.os_of(FP) == "windows"
    assert fingerprint.os_of({"navigator": {"platform": "MacIntel"}}) == "macos"
    assert fingerprint.os_of({}) is None


# -------------------------------------------------------------------- store
def test_store_roundtrip(tmp_path):
    st = Store(str(tmp_path / "t.db"))
    g = st.create_group("G")
    px = st.create_proxy({"type": "socks5", "host": "h", "port": 1080, "username": "u"})
    a = st.create_profile({"name": "A", "group_id": g["id"], "proxy": {"mode": "saved", "proxy_id": px["id"]}, "tags": ["t1"]})
    b = st.create_profile({})
    assert a["seq"] == 1 and b["seq"] == 2 and b["name"] == "环境 2"
    assert st.list_proxies()[0]["profile_count"] == 1
    assert [p["id"] for p in st.list_profiles(keyword="t1")] == [a["id"]]
    assert [p["id"] for p in st.list_profiles(group_id=0)] == [b["id"]]
    st.update_profile(a["id"], {"settings": {"os": "linux"}, "pending_cookies": [{"name": "x"}]})
    assert st.get_profile(a["id"])["settings"] == {"os": "linux"}
    st.delete_group(g["id"])
    assert st.get_profile(a["id"])["group_id"] is None
    st.set_setting("app", {"x": 1})
    assert st.get_setting("app") == {"x": 1}
    st.close()
