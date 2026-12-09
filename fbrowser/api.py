"""HTTP API: the management UI's REST endpoints and an AdsPower-style local API."""

import asyncio
import ipaddress
import logging
import os
import shutil
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from . import cookies as cookie_util
from . import fingerprint as fpmod
from . import nodes, paths, proxyutil, singbox, system
from .manager import BrowserManager, LaunchError, has_display
from .schemas import (
    AppSettings,
    FingerprintPreviewIn,
    FingerprintSettings,
    GroupIn,
    IdsIn,
    MoveIn,
    ProfileBatchIn,
    ProfileIn,
    ProfilePatch,
    ProfileProxy,
    ProxyCheckIn,
    ProxyImport,
    ProxyIn,
    CheckDirIn,
    LocationsIn,
    SetupIn,
    StartIn,
    SubscriptionIn,
)
from .store import Store

log = logging.getLogger("fbrowser.api")
STATIC_DIR = Path(__file__).with_name("static")


# ------------------------------------------------------------------ helpers
def _mask_proxy(p: Optional[Dict[str, Any]]) -> str:
    if not p or not p.get("host"):
        return ""
    auth = "***@" if p.get("username") else ""
    return f"{p.get('type', 'http')}://{auth}{p['host']}:{p.get('port')}"


def _proxy_display(store: Store, proxy: Dict[str, Any]) -> Dict[str, Any]:
    mode = (proxy or {}).get("mode", "none")
    if mode == "saved" and proxy.get("proxy_id"):
        saved = store.get_proxy(int(proxy["proxy_id"]))
        if saved:
            label = saved.get("name") or _mask_proxy(saved)
            return {"mode": mode, "label": label, "check": saved.get("check"), "type": saved.get("type")}
        return {"mode": mode, "label": "(已删除的代理)", "check": None}
    if mode == "custom":
        return {"mode": mode, "label": _mask_proxy(proxy), "check": None, "type": proxy.get("type")}
    return {"mode": "none", "label": "", "check": None}


def _profile_out(store: Store, mgr: BrowserManager, p: Dict[str, Any], groups: Dict[int, str],
                 detail: bool = False) -> Dict[str, Any]:
    settings = p.get("settings") or {}
    out = {
        "id": p["id"],
        "seq": p["seq"],
        "name": p["name"],
        "group_id": p.get("group_id"),
        "group_name": groups.get(p.get("group_id") or -1, ""),
        "remark": p.get("remark", ""),
        "tags": p.get("tags") or [],
        "os": fpmod.os_of(p.get("fingerprint")) or settings.get("os", "windows"),
        "proxy_display": _proxy_display(store, p.get("proxy") or {}),
        "summary": fpmod.summary(p.get("fingerprint")),
        "last_ip": p.get("last_ip"),
        "last_geo": p.get("last_geo"),
        "created_at": p.get("created_at"),
        "updated_at": p.get("updated_at"),
        "last_opened_at": p.get("last_opened_at"),
        "last_closed_at": p.get("last_closed_at"),
        "pending_cookies": len(p.get("pending_cookies") or []),
        "runtime": mgr.status(p["id"]),
    }
    if detail:
        out.update(
            proxy=p.get("proxy") or {"mode": "none"},
            settings=FingerprintSettings(**settings).model_dump(),
            fingerprint=p.get("fingerprint"),
            last_config=p.get("last_config"),
            data_dir=str(paths.profile_dir(p["id"])),
        )
    return out


def _group_names(store: Store) -> Dict[int, str]:
    return {g["id"]: g["name"] for g in store.list_groups()}


def _is_loopback(host: Optional[str]) -> bool:
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Ctx:
    """What the routes work on. Storage opens once the user has chosen where
    data and the kernel live; after moving them the app needs a restart."""

    def __init__(self, shutdown: Optional[Callable[[], None]] = None):
        self.store: Optional[Store] = None
        self.mgr: Optional[BrowserManager] = None
        self.restart_required = False
        self.shutdown = shutdown

    @property
    def ready(self) -> bool:
        return self.store is not None and not self.restart_required

    def open(self) -> None:
        self.store = Store()
        self.mgr = BrowserManager(self.store)

    def ensure_kernel(self) -> None:
        """Start the kernel download when it is missing."""
        try:
            status = system.kernel_installed()
            if not status.get("installed"):
                system.install_kernel()
            elif not status["singbox"]["installed"]:
                system.install_singbox()  # kernels from before sing-box was bundled
        except Exception:  # noqa: BLE001
            log.exception("kernel check failed")


# ---------------------------------------------------------------------- app
def create_app(bind_host: str = "127.0.0.1", shutdown: Optional[Callable[[], None]] = None) -> FastAPI:
    """The app starts without storage when the user has not chosen where data
    and the kernel go yet; /api/system/setup then opens it (see Ctx)."""
    ctx = Ctx(shutdown=shutdown)
    if paths.is_configured():
        ctx.open()

    sub_locks: Dict[int, asyncio.Lock] = {}
    sub_attempts: Dict[int, float] = {}

    async def refresh_subscription(sub_id: int) -> Dict[str, Any]:
        """Download a subscription and make its nodes match. Raises ProxyError."""
        async with sub_locks.setdefault(sub_id, asyncio.Lock()):
            sub = ctx.store.get_subscription(sub_id)
            if not sub:
                raise proxyutil.ProxyError("订阅不存在")
            sub_attempts[sub_id] = time.time()
            try:
                got = await nodes.fetch(sub["url"], sub["user_agent"] or nodes.DEFAULT_USER_AGENT)
                keep = [n for n in got["nodes"] if not nodes.excluded(n["name"], sub["exclude"])]
                if not keep:
                    # Keep what we have: an empty answer is usually a server hiccup.
                    raise nodes.NodeError("订阅里没有可用的节点" + (f"（{got['errors'][0]}）" if got["errors"] else ""))
            except proxyutil.ProxyError as exc:
                ctx.store.set_subscription_state(sub_id, last_error=str(exc))
                raise
            stats = ctx.store.sync_subscription(sub_id, keep)
            name = sub["name"] or got["title"] or (urlsplit(sub["url"]).hostname or "")
            ctx.store.set_subscription_state(sub_id, userinfo=got["userinfo"], last_error="",
                                             updated_at=time.time(), name=name)
            return {**stats, "skipped": len(got["nodes"]) - len(keep), "unsupported": got["errors"],
                    "subscription": ctx.store.get_subscription(sub_id)}

    async def auto_refresh() -> None:
        await asyncio.sleep(30)
        while True:
            if ctx.ready:
                now = time.time()
                for sub in ctx.store.list_subscriptions():
                    hours = sub["interval_hours"]
                    due = hours > 0 and now - (sub["updated_at"] or 0) >= hours * 3600
                    # After a failure, wait half an hour before trying again.
                    if due and now - sub_attempts.get(sub["id"], 0) >= 1800:
                        try:
                            await refresh_subscription(sub["id"])
                        except Exception as exc:  # noqa: BLE001
                            log.warning("subscription %s refresh failed: %s", sub["id"], exc)
            await asyncio.sleep(600)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if ctx.ready:
            asyncio.get_running_loop().run_in_executor(None, ctx.ensure_kernel)
        refresher = asyncio.create_task(auto_refresh())
        yield
        refresher.cancel()
        if ctx.mgr:
            await ctx.mgr.stop_all()

    app = FastAPI(title="FingerBrowser", version=__version__, lifespan=lifespan)
    app.state.ctx = ctx
    public_bind = not _is_loopback(bind_host)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api") or path == "/status":
            # DNS rebinding: a web page cannot reach this API through a name it controls.
            host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
            if not public_bind and not _is_loopback(host):
                return JSONResponse({"code": -1, "msg": "forbidden host"}, status_code=403)
            # Cross-site requests from web pages (img/form/fetch) are refused;
            # scripts and the bundled UI (same origin) are not affected.
            origin = request.headers.get("origin")
            if request.headers.get("sec-fetch-site") == "cross-site" or (
                origin and urlsplit(origin).netloc != request.headers.get("host")
            ):
                return JSONResponse({"code": -1, "msg": "cross-site request refused"}, status_code=403)
            key = ctx.mgr.app_settings().api_key if ctx.ready else ""
            client = request.client.host if request.client else ""
            needs_key = bool(key) and (path.startswith("/api/v1") or not _is_loopback(client))
            if not key and not _is_loopback(client):
                return JSONResponse({"code": -1, "msg": "remote access requires an API key"}, status_code=403)
            if needs_key:
                given = (
                    request.headers.get("x-api-key")
                    or request.headers.get("authorization", "").removeprefix("Bearer ").strip()
                    or request.query_params.get("api_key")
                )
                if given != key:
                    return JSONResponse({"code": -1, "msg": "invalid api key"}, status_code=401)
            if not ctx.ready and not path.startswith(("/api/system", "/api/app")):
                reason = "restart_required" if ctx.restart_required else "setup_required"
                return JSONResponse({"code": -1, "msg": reason, "detail": reason}, status_code=409)
        return await call_next(request)

    @app.exception_handler(LaunchError)
    async def _launch_error(_request: Request, exc: LaunchError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    # --------------------------------------------------------------- system
    def _status() -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "configured": ctx.store is not None,
            "restart_required": ctx.restart_required,
            "platform": sys.platform,
            "config_file": str(paths.config_file()),
            "kernel_job": system.kernel_job.snapshot(),
            "move_job": system.move_job.snapshot(),
            "singbox_job": system.singbox_job.snapshot(),
        }
        if ctx.store is not None:
            out["data_dir"] = str(paths.data_dir())
            out["kernel_dir"] = str(paths.kernel_dir())
            out["kernel"] = system.kernel_installed() if not system.kernel_job.running else {"installed": False}
        else:
            root = system.suggested_root()
            out["suggested"] = {"root": root, "data_dir": str(Path(root) / "data"),
                                "kernel_dir": str(Path(root) / "kernel")}
            out["drives"] = system.drives()
        return out

    @app.get("/api/system/status")
    async def system_status():
        return await asyncio.to_thread(_status)

    @app.post("/api/system/check-dir")
    async def check_dir(body: CheckDirIn):
        return await asyncio.to_thread(system.check_dir, body.path.strip(), body.kind)

    def _check_pair(data_dir: str, kernel_dir: str) -> None:
        if system.nested(data_dir, kernel_dir):
            raise HTTPException(400, "数据目录和内核目录要分开，不能是同一个文件夹，也不能一个在另一个里面")
        for path, kind, label in ((data_dir, "data", "数据目录"), (kernel_dir, "kernel", "内核目录")):
            res = system.check_dir(path, kind)
            if not res["ok"]:
                raise HTTPException(400, f"{label}：{res['error']}")

    @app.post("/api/system/setup")
    async def setup(body: SetupIn):
        if ctx.store is not None:
            raise HTTPException(400, "已经设置过存放位置，请在「设置」中修改")
        data_dir, kernel_dir = body.data_dir.strip(), body.kernel_dir.strip()
        await asyncio.to_thread(_check_pair, data_dir, kernel_dir)
        if "camoufox" in sys.modules:
            raise HTTPException(500, "内部错误：内核模块已提前加载，请重启程序后再设置")
        for folder in (data_dir, kernel_dir):
            Path(folder).mkdir(parents=True, exist_ok=True)
        paths.save_bootstrap(data_dir, kernel_dir)
        paths.set_data_dir(data_dir)
        paths.apply_kernel_dir(kernel_dir)
        ctx.open()
        await asyncio.to_thread(ctx.ensure_kernel)
        return await asyncio.to_thread(_status)

    @app.post("/api/system/kernel/install")
    async def kernel_install():
        if not ctx.ready:
            raise HTTPException(409, "请先设置存放位置")
        system.install_kernel()
        return system.kernel_job.snapshot()

    @app.post("/api/system/singbox/install")
    async def singbox_install():
        if not ctx.ready:
            raise HTTPException(409, "请先设置存放位置")
        system.install_singbox()
        return system.singbox_job.snapshot()

    @app.post("/api/system/locations")
    async def change_locations(body: LocationsIn):
        if not ctx.ready:
            raise HTTPException(409, "当前无法修改位置")
        if ctx.mgr.running:
            raise HTTPException(400, "请先关闭所有运行中的环境")
        if system.kernel_job.running or system.singbox_job.running:
            raise HTTPException(400, "内核正在下载，请等待完成后再修改")
        data_dir, kernel_dir = body.data_dir.strip(), body.kernel_dir.strip()
        same_data = os.path.normcase(os.path.abspath(data_dir)) == os.path.normcase(str(paths.data_dir()))
        same_kernel = os.path.normcase(os.path.abspath(kernel_dir)) == os.path.normcase(str(paths.kernel_dir()))
        if same_data and same_kernel:
            raise HTTPException(400, "位置没有变化")
        if system.nested(data_dir, kernel_dir):
            raise HTTPException(400, "数据目录和内核目录要分开，不能是同一个文件夹，也不能一个在另一个里面")
        old_data, old_kernel = str(paths.data_dir()), str(paths.kernel_dir())
        for new, label, same in ((data_dir, "数据目录", same_data), (kernel_dir, "内核目录", same_kernel)):
            if not same and (system.nested(new, old_data) or system.nested(new, old_kernel)):
                raise HTTPException(400, f"{label}：新位置不能和现有的数据目录或内核目录互相包含")
        for path, kind, label, same in ((data_dir, "data", "数据目录", same_data),
                                        (kernel_dir, "kernel", "内核目录", same_kernel)):
            if not same:
                res = await asyncio.to_thread(system.check_dir, path, kind)
                if not res["ok"]:
                    raise HTTPException(400, f"{label}：{res['error']}")
                if body.move and res["existing"]:
                    raise HTTPException(400, f"{label}：目标文件夹里已有数据，无法把现有数据移过去")
        # The database is closed before its folder moves; the app restarts after.
        ctx.restart_required = True
        await ctx.mgr.stop_all()
        ctx.store.close()
        system.change_locations(data_dir, kernel_dir, body.move)
        return system.move_job.snapshot()

    @app.post("/api/app/shutdown")
    async def app_shutdown(request: Request):
        if not _is_loopback(request.client.host if request.client else ""):
            raise HTTPException(403, "forbidden")
        if ctx.shutdown:
            asyncio.get_running_loop().call_later(0.2, ctx.shutdown)
        return {"ok": True}

    # ----------------------------------------------------------------- meta
    @app.get("/api/meta")
    async def meta():
        try:
            ff = fpmod.firefox_version()
        except Exception:  # noqa: BLE001
            ff = None
        try:
            from importlib.metadata import version as _pkg_version

            cf_version = _pkg_version("camoufox")
        except Exception:  # noqa: BLE001
            cf_version = None
        catalog = await asyncio.to_thread(fpmod.options_catalog)
        return {
            "version": __version__,
            "camoufox": cf_version,
            "firefox": ff,
            "platform": sys.platform,
            "has_display": has_display(),
            "data_dir": str(paths.data_dir()),
            "kernel_dir": str(paths.kernel_dir()),
            "catalog": catalog,
            "singbox": singbox.VERSION,
            "subscription_defaults": {"user_agent": nodes.DEFAULT_USER_AGENT, "exclude": nodes.DEFAULT_EXCLUDE},
        }

    @app.get("/api/settings")
    async def get_settings():
        return ctx.mgr.app_settings().model_dump()

    @app.put("/api/settings")
    async def put_settings(body: AppSettings):
        ctx.store.set_setting("app", body.model_dump())
        return body.model_dump()

    # --------------------------------------------------------------- groups
    @app.get("/api/groups")
    async def list_groups():
        return ctx.store.list_groups()

    @app.post("/api/groups")
    async def create_group(body: GroupIn):
        if not body.name.strip():
            raise HTTPException(400, "分组名称不能为空")
        try:
            return ctx.store.create_group(body.name.strip(), body.remark)
        except Exception as exc:  # sqlite IntegrityError
            raise HTTPException(400, f"分组已存在：{body.name}") from exc

    @app.put("/api/groups/{group_id}")
    async def update_group(group_id: int, body: GroupIn):
        if not ctx.store.get_group(group_id):
            raise HTTPException(404, "分组不存在")
        try:
            return ctx.store.update_group(group_id, body.name.strip(), body.remark)
        except Exception as exc:
            raise HTTPException(400, f"分组已存在：{body.name}") from exc

    @app.delete("/api/groups/{group_id}")
    async def delete_group(group_id: int):
        ctx.store.delete_group(group_id)
        return {"ok": True}

    # -------------------------------------------------------------- proxies
    @app.get("/api/proxies")
    async def list_proxies():
        return ctx.store.list_proxies()

    def _check_proxy_fields(body: ProxyIn) -> None:
        if not body.host or not body.port:
            raise HTTPException(400, "代理主机和端口不能为空")

    @app.post("/api/proxies")
    async def create_proxy(body: ProxyIn):
        _check_proxy_fields(body)
        return ctx.store.create_proxy(body.model_dump())

    @app.put("/api/proxies/{proxy_id}")
    async def update_proxy(proxy_id: int, body: ProxyIn):
        _check_proxy_fields(body)
        if not ctx.store.get_proxy(proxy_id):
            raise HTTPException(404, "代理不存在")
        return ctx.store.update_proxy(proxy_id, body.model_dump())

    @app.delete("/api/proxies/{proxy_id}")
    async def delete_proxy(proxy_id: int):
        ctx.store.delete_proxy(proxy_id)
        return {"ok": True}

    @app.post("/api/proxies/import")
    async def import_proxies(body: ProxyImport):
        """Proxies one per line, share links (ss:// vmess:// ...), or a whole
        subscription body pasted in (Clash YAML, base64)."""
        try:
            items, errors = nodes.parse_many(body.text, body.type)
        except proxyutil.ProxyError as exc:
            raise HTTPException(400, str(exc)) from exc
        for item in items:
            ctx.store.create_proxy(item)
        return {"created": len(items), "errors": errors}

    @app.post("/api/proxies/parse")
    async def parse_proxy(text: str = Body(..., embed=True), type: str = Body("http", embed=True)):
        try:
            return nodes.parse_line(text.strip(), type if type in ("http", "https", "socks5") else "http")
        except proxyutil.ProxyError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/proxies/check")
    async def check_proxy_adhoc(body: ProxyCheckIn):
        if not body.host or not body.port:
            raise HTTPException(400, "代理主机和端口不能为空")
        return await singbox.check(body.model_dump())

    @app.post("/api/proxies/check-many")
    async def check_proxies(ids: List[int] = Body(..., embed=True)):
        proxies = ctx.store.get_proxies(ids[:200])
        results = await singbox.check_many(proxies)
        for proxy, result in zip(proxies, results):
            ctx.store.set_proxy_check(proxy["id"], result)
        return {str(p["id"]): r for p, r in zip(proxies, results)}

    @app.post("/api/proxies/{proxy_id}/check")
    async def check_proxy(proxy_id: int):
        saved = ctx.store.get_proxy(proxy_id)
        if not saved:
            raise HTTPException(404, "代理不存在")
        result = await singbox.check(saved)
        ctx.store.set_proxy_check(proxy_id, result)
        return result

    # -------------------------------------------------------- subscriptions
    @app.get("/api/subscriptions")
    async def list_subscriptions():
        return ctx.store.list_subscriptions()

    @app.post("/api/subscriptions")
    async def create_subscription(body: SubscriptionIn):
        sub = ctx.store.create_subscription(body.model_dump())
        try:
            return await refresh_subscription(sub["id"])
        except proxyutil.ProxyError as exc:
            # Nothing to keep yet: let the user fix the address and try again.
            ctx.store.delete_subscription(sub["id"])
            raise HTTPException(400, str(exc)) from exc

    @app.put("/api/subscriptions/{sub_id}")
    async def update_subscription(sub_id: int, body: SubscriptionIn):
        old = ctx.store.get_subscription(sub_id)
        if not old:
            raise HTTPException(404, "订阅不存在")
        sub = ctx.store.update_subscription(sub_id, body.model_dump())
        if any(old[k] != sub[k] for k in ("url", "user_agent", "exclude")):
            try:
                return await refresh_subscription(sub_id)
            except proxyutil.ProxyError as exc:
                raise HTTPException(400, f"已保存，但更新节点失败：{exc}") from exc
        return {"subscription": sub}

    @app.post("/api/subscriptions/{sub_id}/refresh")
    async def refresh_subscription_ep(sub_id: int):
        if not ctx.store.get_subscription(sub_id):
            raise HTTPException(404, "订阅不存在")
        try:
            return await refresh_subscription(sub_id)
        except proxyutil.ProxyError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/subscriptions/{sub_id}")
    async def delete_subscription(sub_id: int):
        ctx.store.delete_subscription(sub_id)
        return {"ok": True}

    # ---------------------------------------------------------- fingerprint
    @app.post("/api/fingerprint/preview")
    async def preview_fingerprint(body: FingerprintPreviewIn):
        try:
            fp = await asyncio.to_thread(fpmod.generate, body.os, body.screen, body.window)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(400, f"生成指纹失败：{exc}") from exc
        return {"fingerprint": fp, "summary": fpmod.summary(fp)}

    # ------------------------------------------------------------- profiles
    @app.get("/api/profiles")
    async def list_profiles(group_id: Optional[int] = None, keyword: str = ""):
        groups = _group_names(ctx.store)
        return [_profile_out(ctx.store, ctx.mgr, p, groups) for p in ctx.store.list_profiles(group_id, keyword.strip())]

    def _get_profile(profile_id: str) -> Dict[str, Any]:
        p = ctx.store.get_profile(profile_id)
        if not p:
            raise HTTPException(404, "环境不存在")
        return p

    @app.get("/api/profiles/{profile_id}")
    async def get_profile(profile_id: str):
        return _profile_out(ctx.store, ctx.mgr, _get_profile(profile_id), _group_names(ctx.store), detail=True)

    def _validate_proxy(proxy: ProfileProxy) -> None:
        if proxy.mode == "saved" and (not proxy.proxy_id or not ctx.store.get_proxy(proxy.proxy_id)):
            raise HTTPException(400, "请选择一个有效的已保存代理")
        if proxy.mode == "custom" and (not proxy.host or not proxy.port):
            raise HTTPException(400, "自定义代理需要填写主机和端口")

    def _parse_cookies(data: Any) -> Optional[List[Dict[str, Any]]]:
        if data in (None, "", []):
            return None
        try:
            return cookie_util.parse(data)
        except cookie_util.CookieError as exc:
            raise HTTPException(400, f"Cookie 格式错误：{exc}") from exc

    async def _fingerprint_for(settings: FingerprintSettings, given: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if given and fpmod.os_of(given) == settings.os:
            return given
        return await asyncio.to_thread(fpmod.generate, settings.os, settings.screen, settings.window)

    @app.post("/api/profiles")
    async def create_profiles(body: ProfileBatchIn):
        _validate_proxy(body.proxy)
        if body.group_id is not None and not ctx.store.get_group(body.group_id):
            raise HTTPException(400, "分组不存在")
        cookies = _parse_cookies(body.cookies)
        proxies: List[Dict[str, Any]] = []
        for n, line in enumerate(body.proxy_lines.splitlines(), 1):
            if line.strip():
                try:
                    plain = body.proxy.type if body.proxy.type in ("http", "https", "socks5") else "http"
                    item = nodes.parse_line(line.strip(), plain)
                    proxies.append({k: item.get(k) for k in ("type", "host", "port", "username", "password", "outbound")})
                except proxyutil.ProxyError as exc:
                    raise HTTPException(400, f"代理第 {n} 行：{exc}") from exc
        created = []
        for i in range(body.count):
            proxy = body.proxy.model_dump()
            if proxies:
                proxy = {"mode": "custom", "proxy_id": None, **proxies[i % len(proxies)]}
            # Every profile of a batch gets its own identity.
            fp = await _fingerprint_for(body.settings, body.fingerprint if i == 0 else None)
            name = body.name.strip()
            if name and body.count > 1:
                name = f"{name}-{i + 1}"
            created.append(ctx.store.create_profile({
                "name": name,
                "group_id": body.group_id,
                "remark": body.remark,
                "tags": body.tags,
                "proxy": proxy,
                "settings": body.settings.model_dump(),
                "fingerprint": fp,
                "pending_cookies": cookies,
            }))
        groups = _group_names(ctx.store)
        return [_profile_out(ctx.store, ctx.mgr, p, groups) for p in created]

    @app.put("/api/profiles/{profile_id}")
    async def update_profile(profile_id: str, body: ProfilePatch):
        current = _get_profile(profile_id)
        fields: Dict[str, Any] = {}
        data = body.model_dump(exclude_unset=True)
        for key in ("name", "group_id", "remark", "tags"):
            if key in data:
                fields[key] = data[key]
        if body.proxy is not None:
            _validate_proxy(body.proxy)
            fields["proxy"] = body.proxy.model_dump()
        if body.settings is not None:
            fields["settings"] = body.settings.model_dump()
            fp = body.fingerprint or current.get("fingerprint")
            if fpmod.os_of(fp) != body.settings.os:
                fp = await asyncio.to_thread(fpmod.generate, body.settings.os, body.settings.screen, body.settings.window)
            fields["fingerprint"] = fp
        elif body.fingerprint is not None:
            fields["fingerprint"] = body.fingerprint
        if body.cookies not in (None, "", []):
            cookies = _parse_cookies(body.cookies) or []
            await ctx.mgr.add_cookies(profile_id, cookies)
        updated = ctx.store.update_profile(profile_id, fields)
        out = _profile_out(ctx.store, ctx.mgr, updated, _group_names(ctx.store), detail=True)
        if ctx.mgr.is_running(profile_id):
            out["restart_required"] = True
        return out

    @app.post("/api/profiles/{profile_id}/clone")
    async def clone_profile(profile_id: str):
        src = _get_profile(profile_id)
        settings = FingerprintSettings(**(src.get("settings") or {}))
        fp = await asyncio.to_thread(fpmod.generate, settings.os, settings.screen, settings.window)
        p = ctx.store.create_profile({
            "name": f"{src['name']} 副本",
            "group_id": src.get("group_id"),
            "remark": src.get("remark", ""),
            "tags": src.get("tags") or [],
            "proxy": src.get("proxy"),
            "settings": src.get("settings"),
            "fingerprint": fp,
        })
        return _profile_out(ctx.store, ctx.mgr, p, _group_names(ctx.store))

    @app.post("/api/profiles/delete")
    async def delete_profiles(body: IdsIn):
        deleted = 0
        for pid in body.ids:
            if not ctx.store.get_profile(pid):
                continue
            await ctx.mgr.stop(pid)
            ctx.store.delete_profile(pid)
            await asyncio.to_thread(shutil.rmtree, paths.profile_dir(pid), True)
            deleted += 1
        return {"deleted": deleted}

    @app.post("/api/profiles/move")
    async def move_profiles(body: MoveIn):
        if body.group_id is not None and not ctx.store.get_group(body.group_id):
            raise HTTPException(400, "分组不存在")
        for pid in body.ids:
            ctx.store.update_profile(pid, {"group_id": body.group_id})
        return {"ok": True}

    @app.post("/api/profiles/{profile_id}/clear-cache")
    async def clear_cache(profile_id: str):
        _get_profile(profile_id)
        if ctx.mgr.is_running(profile_id):
            raise HTTPException(400, "请先关闭该环境")
        root = paths.profile_dir(profile_id)
        for name in ("cache2", "startupCache", "thumbnails", "shader-cache"):
            await asyncio.to_thread(shutil.rmtree, root / name, True)
        return {"ok": True}

    @app.get("/api/profiles/{profile_id}/cookies")
    async def export_cookies(profile_id: str):
        _get_profile(profile_id)
        return cookie_util.export_json(await ctx.mgr.get_cookies(profile_id))

    @app.post("/api/profiles/{profile_id}/cookies")
    async def import_cookies(profile_id: str, cookies: Any = Body(..., embed=True)):
        _get_profile(profile_id)
        parsed = _parse_cookies(cookies) or []
        state = await ctx.mgr.add_cookies(profile_id, parsed)
        return {"count": len(parsed), "state": state}

    @app.get("/api/profiles/{profile_id}/log")
    async def profile_log(profile_id: str, lines: int = Query(200, le=5000)):
        path = paths.logs_dir() / f"{profile_id}.log"
        if not path.exists():
            return {"log": ""}
        text = path.read_text(errors="replace").splitlines()[-lines:]
        return {"log": "\n".join(text)}

    # -------------------------------------------------------------- browser
    @app.post("/api/profiles/{profile_id}/start")
    async def start_profile(profile_id: str, body: Optional[StartIn] = None):
        _get_profile(profile_id)
        body = body or StartIn()
        return await ctx.mgr.start(profile_id, body.headless, body.start_urls)

    @app.post("/api/profiles/{profile_id}/stop")
    async def stop_profile(profile_id: str):
        return {"stopped": await ctx.mgr.stop(profile_id)}

    @app.post("/api/profiles/{profile_id}/open")
    async def open_urls(profile_id: str, urls: List[str] = Body(..., embed=True)):
        reply = await ctx.mgr.command(profile_id, "open", urls=FingerprintSettings(start_urls=urls).start_urls)
        return {"errors": reply.get("errors") or []}

    @app.post("/api/browser/start-batch")
    async def start_batch(body: IdsIn):
        results = {}

        async def one(pid: str) -> None:
            try:
                results[pid] = {"ok": True, **(await ctx.mgr.start(pid))}
            except Exception as exc:  # noqa: BLE001
                results[pid] = {"ok": False, "error": str(exc)}

        # A few at a time: each launch is CPU heavy for a moment.
        sem = asyncio.Semaphore(3)

        async def guarded(pid: str) -> None:
            async with sem:
                await one(pid)

        await asyncio.gather(*(guarded(pid) for pid in body.ids))
        return results

    @app.post("/api/browser/stop-batch")
    async def stop_batch(body: IdsIn):
        await asyncio.gather(*(ctx.mgr.stop(pid) for pid in body.ids), return_exceptions=True)
        return {"ok": True}

    @app.get("/api/browser/active")
    async def active():
        return ctx.mgr.active()

    # ------------------------------------------------- local API (AdsPower-style)
    def ok(data: Any = None) -> Dict[str, Any]:
        return {"code": 0, "msg": "success", "data": data if data is not None else {}}

    def fail(msg: str) -> Dict[str, Any]:
        return {"code": -1, "msg": msg, "data": {}}

    @app.get("/status")
    async def status():
        return ok({"version": __version__, "running": len(ctx.mgr.running)})

    @app.get("/api/v1/browser/start")
    async def v1_start(user_id: str, headless: int = 0, open_urls: str = ""):
        if not ctx.store.get_profile(user_id):
            return fail(f"user_id {user_id} not found")
        urls = [u for u in open_urls.split(",") if u.strip()] if open_urls else None
        try:
            info = await ctx.mgr.start(user_id, True if headless else None, urls)
        except LaunchError as exc:
            return fail(str(exc))
        return ok({"ws": {"playwright": info["ws_endpoint"]}, "pid": info["pid"], "browser": "camoufox",
                   "exit_ip": info.get("exit_ip")})

    @app.get("/api/v1/browser/stop")
    async def v1_stop(user_id: str):
        await ctx.mgr.stop(user_id)
        return ok()

    @app.get("/api/v1/browser/active")
    async def v1_active(user_id: str):
        info = ctx.mgr.status(user_id)
        status_ = "Active" if info.get("status") == "running" else "Inactive"
        data: Dict[str, Any] = {"status": status_}
        if status_ == "Active":
            data["ws"] = {"playwright": info["ws_endpoint"]}
        return ok(data)

    @app.get("/api/v1/browser/local-active")
    async def v1_local_active():
        return ok({"list": [{"user_id": r["profile_id"], "ws": {"playwright": r["ws_endpoint"]}}
                            for r in ctx.mgr.active() if r["status"] == "running"]})

    @app.get("/api/v1/user/list")
    async def v1_user_list(group_id: Optional[int] = None, user_id: str = "", page: int = 1, page_size: int = 50):
        rows = ctx.store.list_profiles(group_id, ids=[user_id] if user_id else None)
        groups = _group_names(ctx.store)
        start = max(0, (page - 1) * page_size)
        items = [{
            "user_id": p["id"], "serial_number": p["seq"], "name": p["name"],
            "group_id": p.get("group_id"), "group_name": groups.get(p.get("group_id") or -1, ""),
            "remark": p.get("remark", ""), "ip": p.get("last_ip") or "",
            "created_time": int(p["created_at"]), "last_open_time": int(p.get("last_opened_at") or 0),
        } for p in rows[start:start + page_size]]
        return ok({"list": items, "page": page, "page_size": page_size, "total": len(rows)})

    @app.post("/api/v1/user/create")
    async def v1_user_create(body: Dict[str, Any] = Body(...)):
        try:
            payload = _v1_profile_payload(body)
            settings = payload["settings"]
            _validate_proxy(payload["proxy"])
            cookies = _parse_cookies(body.get("cookie"))
            fp = await _fingerprint_for(settings, None)
        except HTTPException as exc:
            return fail(str(exc.detail))
        except Exception as exc:  # noqa: BLE001 - validation errors
            return fail(str(exc))
        p = ctx.store.create_profile({
            "name": payload["name"], "group_id": payload["group_id"], "remark": payload["remark"],
            "proxy": payload["proxy"].model_dump(), "settings": settings.model_dump(), "fingerprint": fp,
            "pending_cookies": cookies,
        })
        return ok({"id": p["id"], "serial_number": p["seq"]})

    @app.post("/api/v1/user/delete")
    async def v1_user_delete(body: Dict[str, Any] = Body(...)):
        ids = body.get("user_ids") or []
        await delete_profiles(IdsIn(ids=ids))
        return ok()

    @app.get("/api/v1/group/list")
    async def v1_group_list():
        return ok({"list": [{"group_id": g["id"], "group_name": g["name"], "remark": g["remark"]}
                            for g in ctx.store.list_groups()]})

    @app.post("/api/v1/group/create")
    async def v1_group_create(body: Dict[str, Any] = Body(...)):
        name = str(body.get("group_name") or "").strip()
        if not name:
            return fail("group_name required")
        try:
            g = ctx.store.create_group(name, str(body.get("remark") or ""))
        except Exception:  # noqa: BLE001
            return fail("group already exists")
        return ok({"group_id": g["id"], "group_name": g["name"]})

    def _v1_profile_payload(body: Dict[str, Any]) -> Dict[str, Any]:
        fc = body.get("fingerprint_config") or {}
        settings_fields = {k: v for k, v in fc.items() if k in FingerprintSettings.model_fields}
        settings = FingerprintSettings(**settings_fields)
        pc = body.get("user_proxy_config") or {}
        if pc.get("proxy_soft") in (None, "", "no_proxy") or not pc.get("proxy_host"):
            proxy = ProfileProxy(mode="none")
        else:
            proxy = ProfileProxy(
                mode="custom", type=pc.get("proxy_type", "http"), host=pc["proxy_host"],
                port=int(pc.get("proxy_port") or 0) or None, username=pc.get("proxy_user", ""),
                password=pc.get("proxy_password", ""),
            )
        if body.get("proxyid"):
            proxy = ProfileProxy(mode="saved", proxy_id=int(body["proxyid"]))
        gid = body.get("group_id")
        return {
            "name": str(body.get("name") or ""),
            "group_id": int(gid) if gid not in (None, "", "0", 0) else None,
            "remark": str(body.get("remark") or ""),
            "settings": settings,
            "proxy": proxy,
        }

    # ------------------------------------------------------------------- UI
    if STATIC_DIR.is_dir() and (STATIC_DIR / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets", check_dir=False), name="assets")

        @app.get("/", include_in_schema=False)
        async def index():
            return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})

        @app.get("/favicon.svg", include_in_schema=False)
        async def favicon():
            return FileResponse(STATIC_DIR / "favicon.svg")
    else:
        @app.get("/", include_in_schema=False)
        async def no_ui():
            return JSONResponse({"msg": "UI not built: run `npm install && npm run build` in web/", "time": time.time()})

    return app
