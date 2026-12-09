"""Starting, tracking and stopping profile browsers.

Each running profile is one Node process (launcher.js, on the Node runtime
bundled with Playwright) that hosts a Playwright browser server over the
profile's persistent directory. The manager talks to it over stdin/stdout:
closing its stdin closes the browser gracefully, and the process exits by
itself when the person closes the browser.
"""

import asyncio
import base64
import itertools
import json
import logging
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import cookies as cookie_util
from . import fingerprint as fpmod
from . import paths, proxyutil, singbox
from .schemas import AppSettings, FingerprintSettings
from .store import Store

log = logging.getLogger("fbrowser.manager")

LAUNCHER_JS = Path(__file__).with_name("launcher.js")


class LaunchError(Exception):
    pass


@dataclass
class Running:
    profile_id: str
    proc: subprocess.Popen
    ws_endpoint: str = ""
    browser_pid: Optional[int] = None
    started_at: float = field(default_factory=time.time)
    mode: str = "headful"
    relay: Optional[proxyutil.SocksRelay] = None
    bridge: Optional[singbox.Bridge] = None
    exit_ip: Optional[str] = None
    exit_geo: Dict[str, Any] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)
    post: Optional[Dict[str, Any]] = None
    replies: Dict[int, "asyncio.Future[Dict[str, Any]]"] = field(default_factory=dict)
    loop: Optional[asyncio.AbstractEventLoop] = None
    ready: threading.Event = field(default_factory=threading.Event)
    ready_event: Optional[Dict[str, Any]] = None
    stopping: bool = False
    launch_geo: Optional[Dict[str, Any]] = None
    launch_opts: Dict[str, Any] = field(default_factory=dict)

    def info(self) -> Dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "status": "running" if self.ws_endpoint else "starting",
            "ws_endpoint": self.ws_endpoint,
            "pid": self.browser_pid,
            "started_at": self.started_at,
            "mode": self.mode,
            "exit_ip": self.exit_ip,
            "exit_geo": self.exit_geo,
            "notes": self.notes,
        }


def _node_paths() -> Tuple[str, str]:
    from camoufox.server import get_nodejs

    node = get_nodejs()
    return node, str(Path(node).parent / "package")


def has_display() -> bool:
    if sys.platform != "linux":
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


class BrowserManager:
    def __init__(self, store: Store):
        self.store = store
        self.running: Dict[str, Running] = {}
        self._starting: Dict[str, asyncio.Lock] = {}
        self._ids = itertools.count(1)
        self._vdisplay = None
        self._vdisplay_lock = threading.Lock()

    # ------------------------------------------------------------ settings
    def app_settings(self) -> AppSettings:
        data = self.store.get_setting("app", None) or {}
        settings = AppSettings(**data)
        if not data:
            # First run: open windows where there is a desktop, otherwise run
            # them on a virtual display so automation still works.
            settings.launch_mode = "headful" if has_display() else (
                "virtual" if sys.platform == "linux" else "headless"
            )
        return settings

    def _virtual_display(self) -> str:
        with self._vdisplay_lock:
            if self._vdisplay is None:
                from camoufox.virtdisplay import VirtualDisplay

                self._vdisplay = VirtualDisplay()
            return self._vdisplay.get()

    # -------------------------------------------------------------- status
    def is_running(self, profile_id: str) -> bool:
        return profile_id in self.running

    def status(self, profile_id: str) -> Dict[str, Any]:
        run = self.running.get(profile_id)
        return run.info() if run else {"profile_id": profile_id, "status": "stopped"}

    def active(self) -> List[Dict[str, Any]]:
        return [r.info() for r in list(self.running.values())]

    # --------------------------------------------------------------- start
    def _resolve_proxy(self, profile: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        p = profile.get("proxy") or {}
        mode = p.get("mode", "none")
        if mode == "saved":
            if not p.get("proxy_id"):
                raise LaunchError("环境选择了代理列表中的代理，但没有指定是哪一个")
            saved = self.store.get_proxy(int(p["proxy_id"]))
            if not saved:
                raise LaunchError(f"代理 #{p['proxy_id']} 不存在（可能已被删除）")
            return saved
        if mode == "custom":
            if not p.get("host") or not p.get("port"):
                raise LaunchError("自定义代理缺少主机或端口")
            return p
        return None

    async def start(
        self,
        profile_id: str,
        headless: Optional[bool] = None,
        start_urls: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        lock = self._starting.setdefault(profile_id, asyncio.Lock())
        async with lock:
            if profile_id in self.running:
                return self.running[profile_id].info()
            return await self._start(profile_id, headless, start_urls)

    async def _start(self, profile_id: str, headless: Optional[bool], start_urls: Optional[List[str]]) -> Dict[str, Any]:
        profile = self.store.get_profile(profile_id)
        if not profile:
            raise LaunchError(f"环境 {profile_id} 不存在")
        app = self.app_settings()
        settings = FingerprintSettings(**(profile.get("settings") or {}))
        fingerprint = profile.get("fingerprint") or {}
        if not fingerprint:
            fingerprint = await asyncio.to_thread(fpmod.generate, settings.os, settings.screen, settings.window)
            self.store.update_profile(profile_id, {"fingerprint": fingerprint})

        proxy = self._resolve_proxy(profile)
        relay = None
        bridge = None
        try:
            # What the browser (and the exit-IP lookup) actually connects to.
            upstream = proxy
            if proxy and proxy.get("outbound"):
                # An airport node: a local sing-box turns it into an HTTP proxy.
                bridge = singbox.Bridge([proxy["outbound"]], auth=True)
                try:
                    await asyncio.to_thread(bridge.start)
                except proxyutil.ProxyError as exc:
                    raise LaunchError(f"节点启动失败：{exc}") from exc
                upstream = bridge.proxy()
            elif proxyutil.needs_relay(proxy):
                relay = proxyutil.SocksRelay(proxy)
                port = await asyncio.to_thread(relay.start)
                upstream = {"type": "socks5", "host": "127.0.0.1", "port": port}
            run = await self._launch(profile_id, profile, app, settings, fingerprint, upstream, headless, start_urls)
        except BaseException:
            if relay:
                relay.stop()
            if bridge:
                await asyncio.to_thread(bridge.stop)
            raise
        return self._started(profile_id, run, relay, bridge)

    async def _launch(self, profile_id, profile, app, settings, fingerprint, proxy, headless, start_urls) -> Running:
        wants_geo = (
            settings.timezone_mode == "auto"
            or settings.locale_mode == "auto"
            or settings.geo_mode == "auto"
            or settings.webrtc == "proxy"
        )
        geo = None
        notes: List[str] = []
        if wants_geo:
            try:
                geo = await proxyutil.resolve_geo(proxy)
            except proxyutil.ProxyError as exc:
                if proxy:
                    # Launching anyway would show the host's timezone and IP
                    # behind the proxy's address: refuse instead.
                    raise LaunchError(f"代理检测失败，已取消启动：{exc}") from exc
                notes.append(f"无法获取本机出口 IP，时区/语言/位置使用默认值：{exc}")

        mode = app.launch_mode
        if headless is True:
            mode = "headless"
        elif headless is False and mode == "headless":
            mode = "headful" if has_display() else "virtual"
        if mode == "headful" and not has_display():
            mode = "virtual" if sys.platform == "linux" else "headless"
        virtual = None
        if mode == "virtual":
            virtual = await asyncio.to_thread(self._virtual_display)

        pw_proxy = proxyutil.playwright_proxy(proxy) if proxy else None
        kwargs = fpmod.build_kwargs(settings, fingerprint, pw_proxy, geo, mode == "headless", virtual)
        try:
            opts, warn_notes = await asyncio.to_thread(fpmod.camoufox_options, kwargs)
        except Exception as exc:  # noqa: BLE001 - surface Camoufox's reason
            raise LaunchError(f"生成启动参数失败：{type(exc).__name__}: {exc}") from exc
        notes += [n for n in warn_notes if "proxy_without_geoip" not in n]
        user_dir = paths.profile_dir(profile_id)
        user_dir.mkdir(parents=True, exist_ok=True)
        params = fpmod.server_params(opts, str(user_dir), app.launch_timeout * 1000)

        # Clamped again: a queued cookie's lifetime is counted from now.
        pending = cookie_util.clamp(profile.get("pending_cookies") or [])
        urls = settings.start_urls if start_urls is None else start_urls
        frame = {"options": params, "cookies": pending, "startUrls": urls}

        run = await asyncio.to_thread(
            self._spawn, profile_id, frame, settings.cpu_mode == "pin", opts, app.launch_timeout
        )
        run.mode = mode
        run.exit_ip = (geo or {}).get("ip")
        run.exit_geo = {k: (geo or {}).get(k) for k in ("country_code", "timezone", "city") if (geo or {}).get(k)}
        run.notes[:0] = notes  # launcher.js may already have reported post-launch errors
        run.launch_geo = geo
        run.launch_opts = opts
        return run

    def _started(self, profile_id: str, run: Running, relay, bridge) -> Dict[str, Any]:
        geo = run.launch_geo
        opts = run.launch_opts
        run.relay = relay
        run.bridge = bridge
        run.loop = asyncio.get_running_loop()
        self.running[profile_id] = run
        # Queued cookies go in with this launch; the reader drops them from the
        # queue once launcher.js reports them added ("post" event).

        effective = fpmod.effective_summary(opts)
        self.store.update_profile(
            profile_id,
            {
                "last_opened_at": time.time(),
                "last_config": effective,
                "last_ip": (geo or {}).get("ip"),
                "last_geo": {k: v for k, v in (geo or {}).items() if k != "config"} or None,
            },
            touch=False,
        )
        if run.proc.poll() is not None:
            # The browser already went away before it was registered.
            self._on_exit(run)
        return run.info()

    def _spawn(self, profile_id: str, frame: Dict[str, Any], pin: bool, opts: Dict[str, Any], timeout: int) -> Running:
        node, package = _node_paths()
        log_file = open(paths.logs_dir() / f"{profile_id}.log", "ab")
        log_file.write(f"\n==== launch {time.strftime('%Y-%m-%d %H:%M:%S')} ====\n".encode())
        log_file.flush()
        creationflags = 0
        if sys.platform == "win32":
            creationflags = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
        proc = subprocess.Popen(  # noqa: S603 - fixed argv
            [node, str(LAUNCHER_JS), package],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log_file,
            cwd=package,
            creationflags=creationflags,
        )
        log_file.close()
        if pin:
            count = fpmod.camou_config(opts).get("navigator.hardwareConcurrency")
            if isinstance(count, int):
                try:
                    from camoufox import cpu_affinity

                    cpu_affinity.pin(proc.pid, count)  # inherited by the browser it starts
                except Exception as exc:  # noqa: BLE001
                    log.warning("could not pin %s to %s cores: %s", profile_id, count, exc)

        run = Running(profile_id=profile_id, proc=proc)
        threading.Thread(target=self._reader, args=(run,), name=f"reader-{profile_id}", daemon=True).start()
        assert proc.stdin is not None
        proc.stdin.write(base64.b64encode(json.dumps(frame).encode()) + b"\n")
        proc.stdin.flush()

        if not run.ready.wait(timeout + 15):
            self._kill(run)
            raise LaunchError(f"浏览器启动超时（{timeout}s），详见日志 {paths.logs_dir() / (profile_id + '.log')}")
        ev = run.ready_event or {}
        if ev.get("event") != "ready":
            self._kill(run)
            message = ev.get("message") or "浏览器进程意外退出"
            raise LaunchError(f"浏览器启动失败：{message.splitlines()[0][:500]}")
        run.ws_endpoint = ev["wsEndpoint"]
        run.browser_pid = ev.get("pid")
        return run

    # -------------------------------------------------------------- events
    def _reader(self, run: Running) -> None:
        stdout = run.proc.stdout
        assert stdout is not None
        for raw in stdout:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            kind = ev.get("event")
            if kind in ("ready", "error") and not run.ready.is_set():
                run.ready_event = ev
                run.ready.set()
            elif kind == "post":
                run.post = ev
                if ev.get("cookies"):
                    self.store.update_profile(run.profile_id, {"pending_cookies": None}, touch=False)
                if ev.get("errors"):
                    run.notes.extend(ev["errors"])
            elif kind == "reply":
                fut = run.replies.pop(ev.get("id"), None)
                if fut and run.loop:
                    run.loop.call_soon_threadsafe(lambda f=fut, e=ev: f.done() or f.set_result(e))
        run.proc.wait()
        if not run.ready.is_set():
            run.ready_event = {"event": "error", "message": f"launcher exited with code {run.proc.returncode}"}
            run.ready.set()
        self._on_exit(run)

    def _on_exit(self, run: Running) -> None:
        if self.running.get(run.profile_id) is run:
            del self.running[run.profile_id]
            self.store.update_profile(run.profile_id, {"last_closed_at": time.time()}, touch=False)
        if run.relay:
            run.relay.stop()
        if run.bridge:
            run.bridge.stop()
        for fut in list(run.replies.values()):
            if run.loop:
                run.loop.call_soon_threadsafe(lambda f=fut: f.done() or f.set_result({"error": "browser closed"}))
        run.replies.clear()

    async def command(self, profile_id: str, cmd: str, timeout: float = 30, **payload: Any) -> Dict[str, Any]:
        run = self.running.get(profile_id)
        if not run or not run.ws_endpoint:
            raise LaunchError("环境未运行")
        msg_id = next(self._ids)
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        run.replies[msg_id] = fut
        line = json.dumps({"id": msg_id, "cmd": cmd, **payload}).encode() + b"\n"

        def write() -> None:
            assert run.proc.stdin is not None
            run.proc.stdin.write(line)
            run.proc.stdin.flush()

        try:
            await asyncio.to_thread(write)
            reply = await asyncio.wait_for(fut, timeout)
        except (OSError, ValueError) as exc:
            raise LaunchError(f"无法与浏览器通信：{exc}") from exc
        except asyncio.TimeoutError as exc:
            raise LaunchError("浏览器无响应") from exc
        finally:
            run.replies.pop(msg_id, None)
        if reply.get("error"):
            raise LaunchError(reply["error"])
        return reply

    # ---------------------------------------------------------------- stop
    @staticmethod
    def _kill(run: Running) -> None:
        try:
            run.proc.kill()
        except OSError:
            pass
        if run.browser_pid:
            try:
                os.kill(run.browser_pid, 9)
            except (OSError, AttributeError):
                pass

    def _stop_sync(self, run: Running, timeout: float = 20) -> None:
        run.stopping = True
        try:
            if run.proc.stdin and not run.proc.stdin.closed:
                run.proc.stdin.close()
        except OSError:
            pass
        try:
            run.proc.wait(timeout)
            return
        except subprocess.TimeoutExpired:
            pass
        run.proc.terminate()
        try:
            run.proc.wait(5)
        except subprocess.TimeoutExpired:
            self._kill(run)
            run.proc.wait(5)

    async def stop(self, profile_id: str) -> bool:
        run = self.running.get(profile_id)
        if not run:
            return False
        await asyncio.to_thread(self._stop_sync, run)
        # The reader thread finishes the bookkeeping; wait for it briefly.
        for _ in range(50):
            if profile_id not in self.running:
                break
            await asyncio.sleep(0.1)
        return True

    async def stop_all(self) -> None:
        await asyncio.gather(*(self.stop(pid) for pid in list(self.running)), return_exceptions=True)
        with self._vdisplay_lock:
            if self._vdisplay is not None:
                try:
                    self._vdisplay.kill()
                except Exception:  # noqa: BLE001
                    pass
                self._vdisplay = None

    # ------------------------------------------------------------- cookies
    async def get_cookies(self, profile_id: str) -> List[Dict[str, Any]]:
        if profile_id in self.running:
            reply = await self.command(profile_id, "cookies")
            return reply.get("cookies") or []
        return await asyncio.to_thread(cookie_util.read_profile_cookies, paths.profile_dir(profile_id))

    async def add_cookies(self, profile_id: str, cookies: List[Dict[str, Any]]) -> str:
        """Add cookies now when running, else queue them for the next launch."""
        cookies = cookie_util.clamp(cookies)
        if profile_id in self.running:
            await self.command(profile_id, "add_cookies", cookies=cookies)
            return "added"
        profile = self.store.get_profile(profile_id) or {}
        queued = (profile.get("pending_cookies") or []) + cookies
        self.store.update_profile(profile_id, {"pending_cookies": queued}, touch=False)
        return "queued"
