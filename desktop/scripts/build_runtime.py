"""Build the private Python runtime the desktop app ships with.

    python desktop/scripts/build_runtime.py --target win-x64

Produces dist/runtime/win-x64/python: the official Windows "embeddable" Python
with every dependency (Windows wheels) and the fbrowser package installed in
Lib/site-packages. It runs on any OS (it only downloads and unpacks), so a
Windows build can be made from Linux or macOS. Electron-builder then copies the
folder into the app's resources (see desktop/package.json, extraResources).

The browser kernel itself is not bundled: the app downloads it on first run
into the folder the user chooses.
"""

import argparse
import importlib.metadata as md
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
PY_VERSION = "3.12.10"  # last 3.12 release with a Windows embeddable package
PY_TAG = "312"

# Packages from this environment that the app does not need at run time.
DEV_ONLY = {"pytest", "iniconfig", "pluggy", "pip", "setuptools", "wheel", "fingerbrowser"}
# Linux/macOS-only packages, and Windows-only ones their dependants need there.
NOT_ON_WINDOWS = {"uvloop"}
WINDOWS_EXTRA = ["colorama", "ansicon", "tzdata"]


def log(msg: str) -> None:
    print(f"[runtime] {msg}", flush=True)


def download(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    log(f"download {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url) as resp, open(tmp, "wb") as fh:
        shutil.copyfileobj(resp, fh)
    tmp.replace(dest)
    return dest


def pinned_requirements() -> list:
    """Every installed distribution of this (development) environment, pinned,
    so the Windows build gets the versions this code was tested with."""
    reqs = []
    for dist in md.distributions():
        name = dist.metadata["Name"]
        key = name.lower().replace("_", "-")
        if key in DEV_ONLY or key in NOT_ON_WINDOWS:
            continue
        reqs.append(f"{name}=={dist.version}")
    have = {r.split("==")[0].lower().replace("_", "-") for r in reqs}
    return sorted(set(reqs), key=str.lower) + [x for x in WINDOWS_EXTRA if x not in have]


def pip(*args: str) -> None:
    cmd = [sys.executable, "-m", "pip", "--disable-pip-version-check", *args]
    log(" ".join(cmd[3:])[:200])
    subprocess.check_call(cmd)


def copy_fpgen_model(site: Path) -> None:
    """fpgen reads its fingerprint model from its package folder; ship the
    pinned model instead of letting it download on the user's machine."""
    import fpgen  # noqa: F401  (the dev environment's copy)
    from camoufox.fpgen_model import fpgen_data_dir, is_pinned

    src = fpgen_data_dir()
    if not is_pinned(src):
        from camoufox.fpgen_model import ensure_fpgen_model

        ensure_fpgen_model(src)
    dst = site / "fpgen" / "data"
    shutil.copytree(src, dst, dirs_exist_ok=True)
    if not is_pinned(dst):
        raise SystemExit("fpgen model copy does not match the pinned hashes")
    log(f"fpgen model: {sum(f.stat().st_size for f in dst.rglob('*') if f.is_file()) // 1024} KB")


def build_windows(out: Path) -> None:
    if not (ROOT / "fbrowser" / "static" / "index.html").exists():
        raise SystemExit("先构建前端：cd web && npm install && npm run build")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    embed = download(
        f"https://www.python.org/ftp/python/{PY_VERSION}/python-{PY_VERSION}-embed-amd64.zip",
        DIST / "cache" / f"python-{PY_VERSION}-embed-amd64.zip",
    )
    with zipfile.ZipFile(embed) as zf:
        zf.extractall(out)
    # Let the embedded interpreter find site-packages (and nothing from the host).
    (out / f"python{PY_TAG}._pth").write_text(
        f"python{PY_TAG}.zip\n.\nLib\\site-packages\nimport site\n", encoding="ascii"
    )
    site = out / "Lib" / "site-packages"
    site.mkdir(parents=True)

    reqs = DIST / "cache" / "requirements-win.txt"
    reqs.write_text("\n".join(pinned_requirements()) + "\n", encoding="utf-8")
    pip("install", "--target", str(site), "--no-deps", "--only-binary=:all:",
        "--platform", "win_amd64", "--python-version", PY_VERSION[:4], "--implementation", "cp",
        "--abi", f"cp{PY_TAG}", "-r", str(reqs))
    pip("install", "--target", str(site), "--no-deps", "--no-compile", str(ROOT))
    copy_fpgen_model(site)

    for junk in list(site.rglob("__pycache__")):
        shutil.rmtree(junk, ignore_errors=True)
    for name in ("bin",):  # console-script shims made for the build host
        shutil.rmtree(site / name, ignore_errors=True)
    shutil.rmtree(ROOT / "build", ignore_errors=True)  # setuptools' scratch folders
    shutil.rmtree(ROOT / "fingerbrowser.egg-info", ignore_errors=True)

    node = site / "playwright" / "driver" / "node.exe"
    if not node.exists():
        raise SystemExit(f"playwright's Windows driver is missing: {node}")
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    log(f"done: {out} ({size / 1024 ** 2:.0f} MB)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="win-x64", choices=["win-x64"])
    args = ap.parse_args()
    build_windows(DIST / "runtime" / args.target / "python")


if __name__ == "__main__":
    main()
