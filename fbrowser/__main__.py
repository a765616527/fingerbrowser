"""Command line: `python -m fbrowser [serve|fetch] [--port 50326] [--data-dir DIR] [--kernel-dir DIR]`.

Where data and the kernel live comes from, in order: the command line, the
bootstrap file (written by the first-run setup), and, for installs made before
that file existed, ~/.fbrowser with Camoufox's default kernel folder. With none
of these the app starts unconfigured and the UI asks the user to choose.
"""

import argparse
import logging
import os
import sys
import threading
import time
import webbrowser

from . import __version__, paths


def configure(args) -> bool:
    """Apply the data and kernel folders; False when the user has yet to choose."""
    if args.config:
        paths.set_config_file(args.config)
    boot = paths.load_bootstrap() or {}
    data_dir = args.data_dir or boot.get("data_dir")
    kernel_dir = args.kernel_dir or boot.get("kernel_dir")
    if not data_dir and (paths.legacy_data_dir() / "data.db").exists():
        data_dir = str(paths.legacy_data_dir())
        kernel_dir = kernel_dir or str(paths.default_kernel_dir())
        paths.save_bootstrap(data_dir, kernel_dir)
    if not (data_dir and kernel_dir):
        return False
    paths.set_data_dir(data_dir)
    paths.apply_kernel_dir(kernel_dir)
    return True


def fetch() -> None:
    from . import system

    print(f"内核目录: {paths.kernel_dir()}")
    if system.kernel_installed().get("installed"):
        print("内核已安装，检查是否有更新……")
    system.install_kernel()
    last = ""
    while True:
        st = system.kernel_job.snapshot()
        if st["state"] != "running":
            break
        total, done = st.get("total") or 0, st.get("downloaded") or 0
        line = st.get("phase_label", "")
        if total:
            line += f"  {done * 100 // total}%  ({system.human(done)} / {system.human(total)})"
        if line != last:
            print("\r" + line.ljust(60), end="", flush=True)
            last = line
        time.sleep(0.3)
    print()
    if st["state"] == "error":
        sys.exit(f"下载失败：{st.get('error')}")
    print("完成：", system.kernel_installed())


def watch_parent(pid: int, stop) -> None:
    """Quit when the desktop shell that started us is gone (crash, kill)."""

    def alive() -> bool:
        if sys.platform == "win32":
            import ctypes

            handle = ctypes.windll.kernel32.OpenProcess(0x1000 | 0x00100000, False, pid)  # QUERY_LIMITED | SYNCHRONIZE
            if not handle:
                return False
            try:
                return ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return os.getppid() == pid

    def loop() -> None:
        while alive():
            time.sleep(1.0)
        logging.getLogger("fbrowser").warning("desktop shell (pid %s) exited, shutting down", pid)
        stop()

    threading.Thread(target=loop, name="fb-parent-watch", daemon=True).start()


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="fbrowser", description="FingerBrowser — Camoufox 指纹浏览器管理器")
    parser.add_argument("command", nargs="?", default="serve", choices=["serve", "fetch"],
                        help="serve: 启动管理界面（默认）；fetch: 下载/更新 Camoufox 浏览器内核")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认仅本机 127.0.0.1）")
    parser.add_argument("--port", type=int, default=50326, help="监听端口（默认 50326）")
    parser.add_argument("--data-dir", help="数据目录（环境、数据库、日志）")
    parser.add_argument("--kernel-dir", help="浏览器内核目录（Camoufox 浏览器和 IP 地理库）")
    parser.add_argument("--config", help="位置配置文件（默认在用户配置目录）")
    parser.add_argument("--no-open", action="store_true", help="启动后不自动打开管理界面")
    parser.add_argument("--parent-pid", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--log-level", default="info")
    parser.add_argument("--no-access-log", action="store_true", help="不记录每个 HTTP 请求")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    configured = configure(args)

    if args.command == "fetch":
        if not configured:
            sys.exit("尚未设置存放位置：请用 --data-dir 和 --kernel-dir 指定，或先在界面中完成首次设置。")
        fetch()
        return

    import uvicorn

    from .api import create_app

    server_box = {}

    def shutdown() -> None:
        server = server_box.get("server")
        if server:
            server.should_exit = True

    app = create_app(bind_host=args.host, shutdown=shutdown)
    ctx = app.state.ctx
    if ctx.ready:
        key = ctx.mgr.app_settings().api_key
        if args.host not in ("127.0.0.1", "localhost", "::1") and not key:
            print("警告：监听在非本机地址，但尚未设置 API Key —— 远程请求会被拒绝。请先在本机界面的「设置」里设置 API Key。")

    url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{args.port}/"
    print(f"FingerBrowser {__version__}")
    if configured:
        print(f"数据目录: {paths.data_dir()}")
        print(f"内核目录: {paths.kernel_dir()}")
    else:
        print("首次运行：请在管理界面中选择数据和内核的存放位置")
    print(f"管理界面: {url}", flush=True)
    if not args.no_open:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    config = uvicorn.Config(app, host=args.host, port=args.port, log_level=args.log_level.lower(),
                            access_log=not args.no_access_log)
    server = uvicorn.Server(config)
    server_box["server"] = server
    if args.parent_pid:
        watch_parent(args.parent_pid, shutdown)
    server.run()


if __name__ == "__main__":
    main()
