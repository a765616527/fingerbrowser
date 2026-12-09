"""Where data and the kernel live: redirection, checks and the first-run file."""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

from fbrowser import paths, system

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_kernel_dir_redirects_camoufox(tmp_path):
    # camoufox reads its folders when imported, so this needs a fresh interpreter.
    code = (
        "import sys; from fbrowser import paths; paths.apply_kernel_dir(sys.argv[1]);"
        "from camoufox import pkgman, geolocation, multiversion;"
        "print(pkgman.INSTALL_DIR); print(geolocation.GEOIP_DIR); print(multiversion.BROWSERS_DIR)"
    )
    out = subprocess.run([sys.executable, "-c", code, str(tmp_path / "k")], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout.split()
    assert out == [str(tmp_path / "k"), str(tmp_path / "k" / "geoip"), str(tmp_path / "k" / "browsers")]


def test_kernel_dir_refused_after_import():
    code = "import camoufox.pkgman; from fbrowser import paths; paths.apply_kernel_dir('/x')"
    res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert res.returncode != 0 and "before camoufox is imported" in res.stderr


def test_check_dir_creates_nothing(tmp_path):
    target = tmp_path / "a" / "b"
    res = system.check_dir(str(target), "data")
    assert res["ok"] and not res["existing"]
    assert list(tmp_path.iterdir()) == []


def test_check_dir_rules(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "notes.txt").write_text("x")
    assert not system.check_dir(str(other), "kernel")["ok"]
    assert not system.check_dir(str(other / "notes.txt"), "data")["ok"]
    assert not system.check_dir("relative/path", "data")["ok"]

    ours = tmp_path / "data"
    ours.mkdir()
    (ours / "data.db").write_bytes(b"")
    res = system.check_dir(str(ours), "data")
    assert res["ok"] and res["existing"]
    # A data folder is not a kernel folder
    assert not system.check_dir(str(ours), "kernel")["ok"]

    kernel = tmp_path / "kernel"
    (kernel / "browsers").mkdir(parents=True)
    assert system.check_dir(str(kernel), "kernel")["existing"]


def test_nested():
    assert system.nested("/a/b", "/a/b")
    assert system.nested("/a/b", "/a/b/c")
    assert system.nested("/a/b/c", "/a/b")
    assert not system.nested("/a/b", "/a/bc")
    assert not system.nested("/a/data", "/a/kernel")


def test_bootstrap_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "_config_file", tmp_path / "cfg" / "locations.json")
    assert paths.load_bootstrap() is None
    paths.save_bootstrap(str(tmp_path / "d"), str(tmp_path / "k"))
    assert paths.load_bootstrap() == {"data_dir": str(tmp_path / "d"), "kernel_dir": str(tmp_path / "k")}
    (tmp_path / "cfg" / "locations.json").write_text(json.dumps({"data_dir": "x"}))
    assert paths.load_bootstrap() is None  # incomplete files are ignored


def test_configure_adopts_legacy_install(tmp_path, monkeypatch):
    from fbrowser import __main__ as cli

    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "data.db").write_bytes(b"")
    monkeypatch.setattr(paths, "_config_file", tmp_path / "cfg" / "locations.json")
    monkeypatch.setattr(paths, "legacy_data_dir", lambda: legacy)
    applied = {}
    monkeypatch.setattr(paths, "apply_kernel_dir", lambda p: applied.setdefault("kernel", p))
    monkeypatch.setattr(paths, "set_data_dir", lambda p: applied.setdefault("data", p))
    args = SimpleNamespace(config=None, data_dir=None, kernel_dir=None)
    assert cli.configure(args)
    assert applied["data"] == str(legacy)
    assert paths.load_bootstrap()["data_dir"] == str(legacy)


def test_configure_unconfigured(tmp_path, monkeypatch):
    from fbrowser import __main__ as cli

    monkeypatch.setattr(paths, "_config_file", tmp_path / "cfg" / "locations.json")
    monkeypatch.setattr(paths, "legacy_data_dir", lambda: tmp_path / "nothing")
    args = SimpleNamespace(config=None, data_dir=None, kernel_dir=None)
    assert not cli.configure(args)
    assert not (tmp_path / "cfg").exists()
