"""Proxy parsing, checking, exit-IP geolocation, and a local SOCKS5 relay.

Firefox's proxy layer (and Playwright's Juggler on top of it) cannot
authenticate to a SOCKS5 proxy. A profile whose proxy is SOCKS5 with a
username/password is therefore pointed at a local, unauthenticated SOCKS5
relay that authenticates upstream on its behalf.
"""

import asyncio
import ipaddress
import logging
import struct
import threading
import time
from typing import Any, Dict, Optional
from urllib.parse import quote, unquote, urlsplit

import httpx

log = logging.getLogger("fbrowser.proxy")

PROXY_SCHEMES = {"http", "https", "socks5", "socks5h"}


class ProxyError(Exception):
    pass


# ------------------------------------------------------------------ parsing
def parse_proxy_line(line: str, default_type: str = "http") -> Dict[str, Any]:
    """Parse one proxy written in any of the common forms:

        host:port
        host:port:user:pass
        user:pass@host:port
        scheme://[user:pass@]host:port
    """
    raw = line.strip()
    if not raw:
        raise ProxyError("empty proxy line")
    ptype = default_type
    if "://" in raw:
        parts = urlsplit(raw)
        scheme = parts.scheme.lower()
        if scheme not in PROXY_SCHEMES:
            raise ProxyError(f"unsupported proxy scheme: {scheme}")
        ptype = "socks5" if scheme.startswith("socks5") else scheme
        if not parts.hostname or not parts.port:
            raise ProxyError(f"proxy needs host and port: {raw}")
        return {
            "type": ptype,
            "host": parts.hostname,
            "port": parts.port,
            "username": unquote(parts.username or ""),
            "password": unquote(parts.password or ""),
        }
    # Without a scheme the forms are ambiguous when a password holds '@' or
    # ':', so try each reading and keep the first that yields host + port.
    candidates = []
    fields = raw.split(":")
    if len(fields) == 2:
        candidates.append((fields[0], fields[1], "", ""))
    elif len(fields) >= 4:
        candidates.append((fields[0], fields[1], fields[2], ":".join(fields[3:])))
    if "@" in raw:
        cred, _, hostport = raw.rpartition("@")
        user, _, password = cred.partition(":")
        host, _, port = hostport.rpartition(":")
        candidates.insert(0, (host, port, user, password))
    for host, port, user, password in candidates:
        host = host.strip().strip("[]")
        if host and port.strip().isdigit() and 0 < int(port) < 65536 and "@" not in host:
            return {"type": ptype, "host": host, "port": int(port), "username": user, "password": password}
    raise ProxyError(f"cannot parse proxy: {raw}")


def proxy_url(proxy: Dict[str, Any]) -> str:
    ptype = proxy.get("type") or "http"
    auth = ""
    if proxy.get("username"):
        auth = quote(proxy["username"], safe="")
        if proxy.get("password"):
            auth += ":" + quote(proxy["password"], safe="")
        auth += "@"
    host = proxy["host"]
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{ptype}://{auth}{host}:{int(proxy['port'])}"


def needs_relay(proxy: Optional[Dict[str, Any]]) -> bool:
    return bool(proxy and proxy.get("type") == "socks5" and proxy.get("username"))


def playwright_proxy(proxy: Dict[str, Any]) -> Dict[str, str]:
    """Playwright's proxy option. HTTP(S) credentials are answered by the
    browser's auth prompt handler; SOCKS5 credentials need the relay."""
    host = proxy["host"]
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    out = {"server": f"{proxy.get('type') or 'http'}://{host}:{int(proxy['port'])}"}
    if proxy.get("username") and proxy.get("type") in ("http", "https"):
        out["username"] = proxy["username"]
        out["password"] = proxy.get("password", "")
    return out


# --------------------------------------------------------------- checking
IP_ENDPOINTS = (
    ("https://ipinfo.io/json", "ipinfo"),
    ("http://ip-api.com/json/?fields=status,message,query,country,countryCode,regionName,city,timezone,isp", "ipapi"),
    ("https://api.ipify.org?format=json", "ipify"),
)


def _valid_ip(ip: str) -> bool:
    try:
        ipaddress.ip_address(ip)
        return True
    except ValueError:
        return False


async def lookup_exit(proxy: Optional[Dict[str, Any]], timeout: float = 12.0) -> Dict[str, Any]:
    """Find the exit IP seen through `proxy` (or directly), with what the
    lookup service says about it. Raises ProxyError when nothing answers."""
    url = proxy_url(proxy) if proxy else None
    errors = []
    started = time.monotonic()
    async with httpx.AsyncClient(proxy=url, timeout=timeout, follow_redirects=True,
                                 headers={"User-Agent": "curl/8.5.0", "Accept": "application/json"}) as client:
        for endpoint, kind in IP_ENDPOINTS:
            try:
                resp = await client.get(endpoint)
                resp.raise_for_status()
                data = resp.json()
            except Exception as exc:  # noqa: BLE001 - any failure moves to the next service
                errors.append(f"{kind}: {type(exc).__name__}: {exc}")
                continue
            latency = int((time.monotonic() - started) * 1000)
            if kind == "ipinfo" and _valid_ip(str(data.get("ip", ""))):
                return {
                    "ip": data["ip"], "country_code": data.get("country", ""), "region": data.get("region", ""),
                    "city": data.get("city", ""), "timezone": data.get("timezone", ""),
                    "isp": data.get("org", ""), "latency_ms": latency, "source": kind,
                }
            if kind == "ipapi" and data.get("status") == "success" and _valid_ip(str(data.get("query", ""))):
                return {
                    "ip": data["query"], "country_code": data.get("countryCode", ""),
                    "region": data.get("regionName", ""), "city": data.get("city", ""),
                    "timezone": data.get("timezone", ""), "isp": data.get("isp", ""),
                    "latency_ms": latency, "source": kind,
                }
            if kind == "ipify" and _valid_ip(str(data.get("ip", ""))):
                return {"ip": data["ip"], "latency_ms": latency, "source": kind}
            errors.append(f"{kind}: unexpected answer {str(data)[:120]}")
    raise ProxyError("无法获取出口 IP（代理不可用或网络不通）: " + "; ".join(errors[-3:]))


def local_geo(ip: str) -> Dict[str, Any]:
    """Geolocate an IP with Camoufox's offline GeoIP database: the same source
    Camoufox itself uses, so timezone/locale/position agree with each other."""
    from camoufox.geolocation import get_geolocation

    geo = get_geolocation(ip)
    locale = geo.locale.as_string
    return {
        "ip": ip,
        "country_code": geo.locale.region or "",
        "timezone": geo.timezone,
        "locale": locale,
        "latitude": geo.latitude,
        "longitude": geo.longitude,
        "config": geo.as_config(),
    }


_direct_cache: Dict[str, Any] = {}


async def resolve_geo(proxy: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Exit IP + its geolocation, used to make a launch match its proxy."""
    if not proxy:
        cached = _direct_cache.get("v")
        if cached and time.time() - cached["at"] < 600:
            return cached["geo"]
    exit_info = await lookup_exit(proxy)
    try:
        geo = await asyncio.to_thread(local_geo, exit_info["ip"])
    except Exception as exc:  # noqa: BLE001
        log.warning("offline GeoIP lookup failed for %s: %s", exit_info["ip"], exc)
        geo = {"ip": exit_info["ip"], "config": {}}
        if exit_info.get("timezone"):
            geo["timezone"] = exit_info["timezone"]
            geo["config"]["timezone"] = exit_info["timezone"]
    merged = {**exit_info, **{k: v for k, v in geo.items() if v not in (None, "")}}
    # Prefer the lookup service's own country/timezone for display when present.
    merged["country_code"] = exit_info.get("country_code") or geo.get("country_code", "")
    if not proxy:
        _direct_cache["v"] = {"at": time.time(), "geo": merged}
    return merged


async def check_proxy(proxy: Dict[str, Any]) -> Dict[str, Any]:
    try:
        info = await resolve_geo(proxy)
    except ProxyError as exc:
        return {"ok": False, "error": str(exc), "checked_at": time.time()}
    info.pop("config", None)
    return {"ok": True, **info, "checked_at": time.time()}


# ------------------------------------------------------------ SOCKS5 relay
async def _read_exact(reader: asyncio.StreamReader, n: int) -> bytes:
    return await reader.readexactly(n)


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError, OSError):
        pass
    finally:
        try:
            writer.close()
        except Exception:  # noqa: BLE001
            pass


class SocksRelay:
    """A local unauthenticated SOCKS5 server that forwards every CONNECT to an
    upstream SOCKS5 proxy, authenticating with username/password."""

    def __init__(self, upstream: Dict[str, Any]):
        self.upstream = upstream
        self.port: Optional[int] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._server: Optional[asyncio.base_events.Server] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._error: Optional[BaseException] = None

    def start(self) -> int:
        self._thread = threading.Thread(target=self._run, name="socks-relay", daemon=True)
        self._thread.start()
        self._ready.wait(10)
        if self._error or not self.port:
            raise ProxyError(f"无法启动本地 SOCKS5 中转: {self._error}")
        return self.port

    def stop(self) -> None:
        loop = self._loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(loop.stop)
        if self._thread:
            self._thread.join(5)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            self._server = loop.run_until_complete(
                asyncio.start_server(self._handle, host="127.0.0.1", port=0)
            )
            self.port = self._server.sockets[0].getsockname()[1]
        except BaseException as exc:  # noqa: BLE001
            self._error = exc
            self._ready.set()
            return
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            self._server.close()
            for task in asyncio.all_tasks(loop):
                task.cancel()
            loop.run_until_complete(asyncio.sleep(0))
            loop.close()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        up_writer = None
        try:
            # Client greeting: VER NMETHODS METHODS...
            ver, nmethods = await _read_exact(reader, 2)
            if ver != 5:
                return
            await _read_exact(reader, nmethods)
            writer.write(b"\x05\x00")  # no authentication
            await writer.drain()
            # Request: VER CMD RSV ATYP DST.ADDR DST.PORT
            ver, cmd, _rsv, atyp = await _read_exact(reader, 4)
            if atyp == 1:
                addr = await _read_exact(reader, 4)
            elif atyp == 3:
                (length,) = await _read_exact(reader, 1)
                addr = bytes([length]) + await _read_exact(reader, length)
            elif atyp == 4:
                addr = await _read_exact(reader, 16)
            else:
                return
            port = await _read_exact(reader, 2)
            if cmd != 1:  # only CONNECT
                writer.write(b"\x05\x07\x00\x01" + b"\x00" * 6)
                await writer.drain()
                return
            up_reader, up_writer = await asyncio.wait_for(
                asyncio.open_connection(self.upstream["host"], int(self.upstream["port"])), 20
            )
            # Upstream greeting with username/password auth (RFC 1929).
            up_writer.write(b"\x05\x01\x02")
            await up_writer.drain()
            ver, method = await _read_exact(up_reader, 2)
            if method == 0x02:
                user = str(self.upstream.get("username", "")).encode()
                pwd = str(self.upstream.get("password", "")).encode()
                up_writer.write(b"\x01" + bytes([len(user)]) + user + bytes([len(pwd)]) + pwd)
                await up_writer.drain()
                _, status = await _read_exact(up_reader, 2)
                if status != 0:
                    writer.write(b"\x05\x02\x00\x01" + b"\x00" * 6)  # not allowed by ruleset
                    await writer.drain()
                    log.warning("upstream SOCKS5 rejected credentials for %s", self.upstream["host"])
                    return
            elif method != 0x00:
                writer.write(b"\x05\x01\x00\x01" + b"\x00" * 6)
                await writer.drain()
                return
            up_writer.write(b"\x05\x01\x00" + bytes([atyp]) + addr + port)
            await up_writer.drain()
            # Upstream reply: VER REP RSV ATYP BND.ADDR BND.PORT, relayed verbatim.
            head = await _read_exact(up_reader, 4)
            if head[3] == 1:
                bnd = await _read_exact(up_reader, 4)
            elif head[3] == 3:
                (length,) = await _read_exact(up_reader, 1)
                bnd = bytes([length]) + await _read_exact(up_reader, length)
            elif head[3] == 4:
                bnd = await _read_exact(up_reader, 16)
            else:
                return
            bnd_port = await _read_exact(up_reader, 2)
            writer.write(head + bnd + bnd_port)
            await writer.drain()
            if head[1] != 0:
                return
            await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))
        except (asyncio.IncompleteReadError, ConnectionError, OSError, asyncio.TimeoutError, struct.error):
            pass
        finally:
            for w in (writer, up_writer):
                if w is not None:
                    try:
                        w.close()
                    except Exception:  # noqa: BLE001
                        pass
