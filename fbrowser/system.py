"""Storage locations, the Camoufox kernel install, and moving data between folders."""

import logging
import os
import shutil
import string
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import paths

log = logging.getLogger("fbrowser.system")

KERNEL_MARKERS = (".0.5_FLAG", "browsers", "geoip")


def _human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def _existing_parent(path: Path) -> Path:
    p = path
    while not p.exists() and p.parent != p:
        p = p.parent
    return p


def free_space(path: Path) -> Optional[int]:
    try:
        return shutil.disk_usage(_existing_parent(path)).free
    except OSError:
        return None


def drives() -> List[Dict[str, Any]]:
    """Places to suggest for storage: every drive on Windows, the home folder elsewhere."""
    out = []
    if sys.platform == "win32":
        for letter in string.ascii_uppercase[2:]:
            root = f"{letter}:\\"
            if os.path.exists(root):
                try:
                    usage = shutil.disk_usage(root)
                except OSError:
                    continue
                out.append({"path": root, "free": usage.free, "total": usage.total, "system": letter == "C"})
    else:
        home = Path.home()
        usage = shutil.disk_usage(home)
        out.append({"path": str(home), "free": usage.free, "total": usage.total, "system": False})
    return out


def suggested_root() -> str:
    """A default storage folder: the roomiest non-system drive on Windows."""
    if sys.platform == "win32":
        candidates = [d for d in drives() if not d["system"] and d["free"] > 5 * 1024**3]
        if candidates:
            best = max(candidates, key=lambda d: d["free"])
            return str(Path(best["path"]) / "FingerBrowser")
    return str(Path.home() / "FingerBrowser")


def check_dir(path: str, kind: str) -> Dict[str, Any]:
    """Whether `path` can hold FingerBrowser data (kind="data") or the kernel
    (kind="kernel"). A folder that already has other files is refused: the
    kernel installer clears folders it does not recognise as its own."""
    result: Dict[str, Any] = {"path": path, "ok": False, "error": "", "existing": False, "free": None}
    if not path or not os.path.isabs(path):
        result["error"] = "请填写完整的绝对路径"
        return result
    p = Path(path)
    result["free"] = free_space(p)
    if p.exists():
        if not p.is_dir():
            result["error"] = "这是一个文件，不是文件夹"
            return result
        entries = [e for e in os.listdir(p) if e not in ("desktop.ini", ".DS_Store", "Thumbs.db")]
        if entries:
            ours = (p / "data.db").exists() if kind == "data" else any((p / m).exists() for m in KERNEL_MARKERS)
            if not ours:
                result["error"] = "文件夹里已经有其他文件，请选择一个空文件夹或新建一个"
                return result
            result["existing"] = True
    # Checked as the user types, so nothing is created here: probe the folder
    # itself, or the nearest folder that exists above it.
    target = p if p.exists() else _existing_parent(p)
    if not target.is_dir():
        result["error"] = "上级路径不是文件夹"
        return result
    try:
        # A folder, not a file: users may create folders, but not files, in C:\
        probe = Path(tempfile.mkdtemp(prefix=".fb-check-", dir=target))
        (probe / "w").write_bytes(b"ok")
        shutil.rmtree(probe, ignore_errors=True)
    except OSError as exc:
        result["error"] = f"无法写入该位置：{exc.strerror or exc}"
        return result
    result["ok"] = True
    return result


def nested(a: str, b: str) -> bool:
    """Whether one folder is the other or inside it."""
    pa, pb = Path(os.path.abspath(a)), Path(os.path.abspath(b))
    norm = (lambda p: Path(os.path.normcase(str(p)))) if sys.platform == "win32" else (lambda p: p)
    pa, pb = norm(pa), norm(pb)
    return pa == pb or pa in pb.parents or pb in pa.parents


def dir_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


# ------------------------------------------------------------------ kernel
def kernel_installed() -> Dict[str, Any]:
    """Whether the paired Camoufox build is installed in the kernel dir."""
    try:
        from camoufox.pkgman import camoufox_path

        path = camoufox_path(download_if_missing=False)
    except Exception as exc:  # noqa: BLE001 - missing or outdated
        return {"installed": False, "reason": f"{type(exc).__name__}", "singbox": singbox_status()}
    try:
        from camoufox.geolocation import get_mmdb_path

        geoip = get_mmdb_path("ipv4").exists()
    except Exception:  # noqa: BLE001
        geoip = False
    version = None
    try:
        from camoufox.utils import resolve_verstr

        version = resolve_verstr(None)
    except Exception:  # noqa: BLE001
        pass
    return {"installed": geoip, "browser": True, "geoip": geoip, "path": str(path), "version": version,
            "singbox": singbox_status()}


def singbox_status() -> Dict[str, Any]:
    from . import singbox

    return {"installed": singbox.installed(), "version": singbox.VERSION, "path": str(singbox.binary_path())}


class Job:
    """A background task with progress the UI can poll."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.state: Dict[str, Any] = {"state": "idle"}
        self.thread: Optional[threading.Thread] = None

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            return dict(self.state)

    def update(self, **fields: Any) -> None:
        with self.lock:
            self.state.update(fields)

    @property
    def running(self) -> bool:
        return self.state.get("state") == "running"

    def start(self, target: Callable[[], None], **initial: Any) -> bool:
        with self.lock:
            if self.state.get("state") == "running":
                return False
            self.state = {"state": "running", "started_at": time.time(), **initial}

        def run() -> None:
            try:
                target()
                self.update(state="done", finished_at=time.time())
            except BaseException as exc:  # noqa: BLE001 - reported to the UI
                log.exception("job failed")
                message = str(exc) or type(exc).__name__
                if isinstance(exc, SystemExit):
                    message = self.state.get("last_message") or f"退出码 {exc.code}"
                self.update(state="error", error=message, finished_at=time.time())

        self.thread = threading.Thread(target=run, name="fb-job", daemon=True)
        self.thread.start()
        return True


kernel_job = Job()

PHASES = {
    "browser": "下载浏览器内核",
    "extract": "解压浏览器内核",
    "geoip": "下载 IP 地理库",
    "model": "下载指纹模型",
    "singbox": "下载 sing-box（机场节点）",
    "prepare": "准备中",
}


singbox_job = Job()


def install_singbox() -> bool:
    """Download sing-box alone (kernels installed before it was bundled)."""
    from . import singbox

    def run() -> None:
        singbox.install(lambda done, total: singbox_job.update(downloaded=done, total=total))

    return singbox_job.start(run, downloaded=0, total=0)


def install_kernel() -> bool:
    """Download the paired Camoufox build, the GeoIP database and the
    fingerprint model into the kernel dir, in the background."""
    return kernel_job.start(_install_kernel, phase="prepare", phase_label=PHASES["prepare"], downloaded=0, total=0)


def _install_kernel() -> None:
    import camoufox.__main__ as cli
    from camoufox import fpgen_model, geolocation, multiversion, pkgman

    # `camoufox fetch` wipes a non-empty folder without its layout flag, which
    # would take our temp folder with it: run that check first, then flag the
    # (possibly fresh) folder as current before creating anything in it.
    multiversion.remove_incompatible_data()
    multiversion.INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    multiversion.COMPAT_FLAG.touch()
    tmp = paths.kernel_dir() / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    originals = {
        "webdl": pkgman.webdl,
        "unzip": multiversion.unzip,
        "rprints": [(m, m.rprint) for m in (cli, pkgman, multiversion, geolocation) if hasattr(m, "rprint")],
    }

    def progress(done: int, total: int) -> None:
        kernel_job.update(downloaded=done, total=total)

    in_flight = []
    in_flight_lock = threading.Lock()

    def hooked_webdl(url, desc=None, buffer=None, bar=True, progress_callback=None):
        lower = url.lower()
        phase = "geoip" if ("geoip" in lower or "mmdb" in lower) else ("model" if "fingerprint" in lower else "browser")
        with in_flight_lock:
            # Creating a profile meanwhile fetches the fingerprint model on its
            # own thread: that one must not take over the progress shown.
            quiet = bool(in_flight)
            if not quiet:
                in_flight.append(phase)
        if quiet:
            return originals["webdl"](url, desc=desc, buffer=buffer, bar=False, progress_callback=progress_callback)
        kernel_job.update(phase=phase, phase_label=PHASES[phase], downloaded=0, total=0)
        try:
            return originals["webdl"](url, desc=desc, buffer=buffer, bar=False, progress_callback=progress)
        finally:
            with in_flight_lock:
                in_flight.clear()

    def hooked_unzip(*args, **kwargs):
        kernel_job.update(phase="extract", phase_label=PHASES["extract"])
        kwargs["bar"] = False
        return originals["unzip"](*args, **kwargs)

    def quiet_rprint(msg, fg=None, nl=True):
        text = str(msg).strip()
        if text:
            kernel_job.update(last_message=text)
            log.info("camoufox: %s", text)

    pkgman.webdl = hooked_webdl
    geolocation.webdl = hooked_webdl
    fpgen_model.webdl = hooked_webdl
    multiversion.unzip = hooked_unzip
    for module, _ in originals["rprints"]:
        module.rprint = quiet_rprint
    tempfile.tempdir = str(tmp)  # keep the large download off the system drive too
    try:
        cli.fetch.callback(None)  # the same steps as `camoufox fetch`
    finally:
        tempfile.tempdir = None
        pkgman.webdl = originals["webdl"]
        geolocation.webdl = originals["webdl"]
        fpgen_model.webdl = originals["webdl"]
        multiversion.unzip = originals["unzip"]
        for module, fn in originals["rprints"]:
            module.rprint = fn
        shutil.rmtree(tmp, ignore_errors=True)
    status = kernel_installed()
    if not status.get("installed"):
        raise RuntimeError(f"安装后仍未检测到内核：{status}")
    # sing-box is only needed for airport nodes: a failure here does not fail
    # the install (it is fetched again the first time a node is used).
    from . import singbox

    kernel_job.update(phase="singbox", phase_label=PHASES["singbox"], downloaded=0, total=0)
    try:
        singbox.install(progress)
    except Exception as exc:  # noqa: BLE001
        log.warning("sing-box download failed: %s", exc)
        kernel_job.update(singbox_error=str(exc))


# ------------------------------------------------------------- moving data
move_job = Job()


def _move_tree(src: Path, dst: Path, label: str) -> None:
    if not src.exists() or src.resolve() == dst.resolve():
        return
    if dst.exists() and not any(dst.iterdir()):
        dst.rmdir()
    dst.parent.mkdir(parents=True, exist_ok=True)
    move_job.update(phase_label=f"正在移动{label}", downloaded=0, total=0)
    if not dst.exists():
        try:
            os.rename(src, dst)  # same drive: instant
            return
        except OSError:
            pass
    total = dir_size(src)
    copied = [0]
    move_job.update(total=total)

    def copy(s: str, d: str) -> None:
        shutil.copy2(s, d)
        copied[0] += os.path.getsize(d)
        move_job.update(downloaded=copied[0])

    shutil.copytree(src, dst, copy_function=copy, dirs_exist_ok=True)
    shutil.rmtree(src, ignore_errors=True)


def change_locations(new_data: str, new_kernel: str, move: bool) -> bool:
    """Move (optionally) and switch to new folders; the app must restart after."""
    old_data, old_kernel = paths.data_dir(), paths.kernel_dir()

    def run() -> None:
        if move:
            if Path(new_data).resolve() != old_data.resolve():
                _move_tree(old_data, Path(new_data), "环境数据")
            if Path(new_kernel).resolve() != old_kernel.resolve():
                _move_tree(old_kernel, Path(new_kernel), "浏览器内核")
        Path(new_data).mkdir(parents=True, exist_ok=True)
        Path(new_kernel).mkdir(parents=True, exist_ok=True)
        paths.save_bootstrap(new_data, new_kernel)
        move_job.update(phase_label="完成，重启后生效")

    return move_job.start(run, phase_label="准备中", downloaded=0, total=0)


def human(n: Optional[float]) -> str:
    return _human(n) if n is not None else "未知"
