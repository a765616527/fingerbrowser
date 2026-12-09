"""sing-box: the core that connects to airport nodes.

Each running environment that uses a node gets its own sing-box process with
one local HTTP inbound (127.0.0.1, random port) and the node as its only
outbound; the browser uses that HTTP proxy. Checking many nodes at once uses a
single temporary process with one inbound per node.

The binary is downloaded on first use into the kernel folder the user chose.
"""

import atexit
import collections
import io
import json
import logging
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import weakref
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx

from . import paths
from .proxyutil import ProxyError

log = logging.getLogger("fbrowser.singbox")

VERSION = "1.14.8"
_install_lock = threading.Lock()


class SingBoxError(ProxyError):
    pass


# --------------------------------------------------------------- install
def _asset() -> str:
    osname = {"win32": "windows", "darwin": "darwin"}.get(sys.platform, "linux")
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "amd64"
    ext = "zip" if osname == "windows" else "tar.gz"
    return f"sing-box-{VERSION}-{osname}-{arch}.{ext}"


def binary_path() -> Path:
    name = "sing-box.exe" if sys.platform == "win32" else "sing-box"
    return paths.kernel_dir() / "sing-box" / VERSION / name


def installed() -> bool:
    return binary_path().is_file()


def install(progress: Optional[Callable[[int, int], None]] = None) -> Path:
    """Download the pinned sing-box release into the kernel folder."""
    with _install_lock:
        target = binary_path()
        if target.is_file():
            return target
        asset = _asset()
        url = f"https://github.com/SagerNet/sing-box/releases/download/v{VERSION}/{asset}"
        _claim_kernel_dir()
        tmp_dir = paths.kernel_dir() / "sing-box" / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        log.info("downloading %s", url)
        with tempfile.TemporaryFile(dir=tmp_dir) as buf:
            try:
                with httpx.stream("GET", url, follow_redirects=True, timeout=60) as resp:
                    resp.raise_for_status()
                    total = int(resp.headers.get("content-length") or 0)
                    done = 0
                    for chunk in resp.iter_bytes(65536):
                        buf.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(done, total)
            except httpx.HTTPError as exc:
                raise SingBoxError(f"下载 sing-box 失败：{type(exc).__name__}: {exc}") from exc
            buf.seek(0)
            files = _extract(buf, asset)
        if target.name not in files:
            raise SingBoxError(f"压缩包里没有找到 {target.name}")
        # Unpack beside, then swap in whole: a half-written folder never looks installed.
        staging = target.parent.with_name(f"{VERSION}.part")
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        for name, data in files.items():
            (staging / name).write_bytes(data)
        (staging / target.name).chmod(0o755)
        shutil.rmtree(target.parent, ignore_errors=True)
        os.replace(staging, target.parent)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return target


def _claim_kernel_dir() -> None:
    """Camoufox deletes a non-empty kernel folder that lacks its layout flag
    (see system._install_kernel): settle that before adding anything to it."""
    from camoufox import multiversion

    multiversion.remove_incompatible_data()
    multiversion.INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    multiversion.COMPAT_FLAG.touch()


def _extract(buf: io.BufferedIOBase, asset: str) -> Dict[str, bytes]:
    """Every file of the release folder, flattened (Windows ships
    libcronet.dll beside sing-box.exe)."""
    out: Dict[str, bytes] = {}
    if asset.endswith(".zip"):
        with zipfile.ZipFile(buf) as zf:
            for info in zf.infolist():
                name = info.filename.rsplit("/", 1)[-1]
                if not info.is_dir() and name and not name.startswith("."):
                    out[name] = zf.read(info)
    else:
        with tarfile.open(fileobj=buf, mode="r:gz") as tf:
            for member in tf.getmembers():
                name = member.name.rsplit("/", 1)[-1]
                fh = tf.extractfile(member) if member.isfile() else None
                if fh and name and not name.startswith("."):
                    out[name] = fh.read()
    return out


def ensure() -> Path:
    try:
        return install()
    except SingBoxError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise SingBoxError(f"无法安装 sing-box：{exc}") from exc


# -------------------------------------------------- tie children to us
_job = None


def _bind_to_parent(proc: subprocess.Popen) -> None:
    """Windows: a job object that kills sing-box when the backend goes away,
    however it ends. Elsewhere a normal shutdown stops it (Bridge.stop)."""
    global _job
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        if _job is None:
            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [(n, ctypes.c_ulonglong) for n in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

            class BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class EXTENDED(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO_COUNTERS),
                            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

            kernel32.CreateJobObjectW.restype = wintypes.HANDLE
            job = kernel32.CreateJobObjectW(None, None)
            info = EXTENDED()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                raise OSError(ctypes.get_last_error())
            _job = job
        if not kernel32.AssignProcessToJobObject(_job, wintypes.HANDLE(int(proc._handle))):  # type: ignore[attr-defined]
            raise OSError(ctypes.get_last_error())
    except Exception as exc:  # noqa: BLE001 - best effort
        log.warning("could not tie sing-box to the backend's lifetime: %s", exc)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ------------------------------------------------------------------ bridge
_live: "weakref.WeakSet[Bridge]" = weakref.WeakSet()


@atexit.register
def _stop_all() -> None:
    for bridge in list(_live):
        bridge.stop()


class Bridge:
    """A sing-box process: one local HTTP proxy per outbound."""

    def __init__(self, outbounds: List[Dict[str, Any]], auth: bool = False):
        self.outbounds = outbounds
        # With auth, other programs on this computer cannot use the node
        # through the port while the environment runs.
        self.username = secrets.token_hex(6) if auth else ""
        self.password = secrets.token_urlsafe(18) if auth else ""
        self.ports: List[int] = []
        self.proc: Optional[subprocess.Popen] = None
        self._stderr: collections.deque = collections.deque(maxlen=40)

    @property
    def port(self) -> int:
        return self.ports[0]

    def config(self) -> Dict[str, Any]:
        inbounds, outbounds, rules = [], [], []
        for i, (outbound, port) in enumerate(zip(self.outbounds, self.ports)):
            inbound: Dict[str, Any] = {"type": "http", "tag": f"in{i}", "listen": "127.0.0.1", "listen_port": port}
            if self.username:
                inbound["users"] = [{"username": self.username, "password": self.password}]
            inbounds.append(inbound)
            outbounds.append({**outbound, "tag": f"out{i}"})
            rules.append({"inbound": [f"in{i}"], "outbound": f"out{i}"})
        return {
            "log": {"level": "warn", "timestamp": False},
            "inbounds": inbounds,
            "outbounds": outbounds + [{"type": "direct", "tag": "direct"}],
            "route": {"rules": rules, "final": "out0" if len(outbounds) == 1 else "direct"},
        }

    def start(self, timeout: float = 15) -> int:
        binary = ensure()
        self.ports = [_free_port() for _ in self.outbounds]
        kwargs: Dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
        work = binary.parent
        self.proc = subprocess.Popen(  # noqa: S603 - fixed argv
            [str(binary), "run", "-c", "stdin", "-D", str(work), "--disable-color"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd=str(work), **kwargs,
        )
        _bind_to_parent(self.proc)
        _live.add(self)
        threading.Thread(target=self._drain, name="sing-box-log", daemon=True).start()
        assert self.proc.stdin is not None
        try:
            self.proc.stdin.write(json.dumps(self.config()).encode())
            self.proc.stdin.close()
        except OSError:
            pass
        deadline = time.monotonic() + timeout
        pending = set(self.ports)
        while pending and time.monotonic() < deadline:
            if self.proc.poll() is not None:
                break
            for port in list(pending):
                with socket.socket() as s:
                    s.settimeout(0.3)
                    if s.connect_ex(("127.0.0.1", port)) == 0:
                        pending.discard(port)
            if pending:
                time.sleep(0.05)
        if pending:
            time.sleep(0.2)  # let the reader collect the error message
            self.stop()
            raise SingBoxError("sing-box 启动失败：" + (self.last_error() or "超时"))
        return self.port

    def _drain(self) -> None:
        proc = self.proc
        if not proc or not proc.stderr:
            return
        for raw in proc.stderr:
            line = raw.decode("utf-8", "replace").rstrip()
            if line:
                self._stderr.append(line)
                log.debug("sing-box: %s", line)

    def last_error(self) -> str:
        lines = [ln for ln in self._stderr if "FATAL" in ln or "ERROR" in ln] or list(self._stderr)
        return lines[-1][:400] if lines else ""

    def alive(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if not proc:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(5)


    def proxy(self, index: int = 0) -> Dict[str, Any]:
        """The local HTTP proxy for outbound `index`, as a proxy dict."""
        return {"type": "http", "host": "127.0.0.1", "port": self.ports[index],
                "username": self.username, "password": self.password}


# ------------------------------------------------------------------ checks
async def check(proxy: Dict[str, Any]) -> Dict[str, Any]:
    """Exit IP and location seen through a proxy or node."""
    import asyncio

    from .proxyutil import check_proxy

    if not proxy.get("outbound"):
        return await check_proxy(proxy)
    bridge = Bridge([proxy["outbound"]])
    try:
        await asyncio.to_thread(bridge.start)
    except ProxyError as exc:
        return {"ok": False, "error": str(exc), "checked_at": time.time()}
    try:
        return await check_proxy(bridge.proxy())
    finally:
        await asyncio.to_thread(bridge.stop)


async def check_many(proxies: List[Dict[str, Any]], concurrency: int = 8) -> List[Dict[str, Any]]:
    """Check many proxies; all the nodes among them share one sing-box process."""
    import asyncio

    from .proxyutil import check_proxy

    targets: List[Optional[Dict[str, Any]]] = [None if p.get("outbound") else p for p in proxies]
    nodes = [i for i, p in enumerate(proxies) if p.get("outbound")]
    bridge = None
    if nodes:
        bridge = Bridge([proxies[i]["outbound"] for i in nodes])
        try:
            await asyncio.to_thread(bridge.start)
        except ProxyError:
            # One node sing-box rejects would sink them all: check one by one.
            bridge = None
            log.warning("batch check: sing-box refused the combined config, checking nodes one by one")
    if bridge:
        for slot, i in enumerate(nodes):
            targets[i] = bridge.proxy(slot)
    gate = asyncio.Semaphore(concurrency)

    async def one(i: int) -> Dict[str, Any]:
        async with gate:
            target = targets[i]
            return await (check_proxy(target) if target else check(proxies[i]))

    try:
        return list(await asyncio.gather(*(one(i) for i in range(len(proxies)))))
    finally:
        if bridge:
            await asyncio.to_thread(bridge.stop)
