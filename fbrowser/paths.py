"""Where FingerBrowser keeps its data, and where Camoufox keeps its browser.

Two folders, both chosen by the user on first run (so nothing large lands on
the system drive unless they want it there):

* data dir: the database, every profile's Firefox directory, logs;
* kernel dir: the Camoufox browser builds and the GeoIP database.

Their locations live in a small bootstrap file in the per-user config folder.
Camoufox reads its own location from platformdirs when it is imported, so
apply_kernel_dir() must run before anything imports camoufox.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import platformdirs

_original_user_cache_dir = platformdirs.user_cache_dir

_data_dir: Optional[Path] = None
_kernel_dir: Optional[Path] = None
_config_file: Path = Path(
    os.environ.get("FB_CONFIG") or Path(platformdirs.user_config_dir("FingerBrowser", appauthor=False)) / "locations.json"
)


# ------------------------------------------------------------- bootstrap
def config_file() -> Path:
    return _config_file


def set_config_file(path: str) -> None:
    global _config_file
    _config_file = Path(path).expanduser().resolve()


def load_bootstrap() -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(_config_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("data_dir") and data.get("kernel_dir") else None


def save_bootstrap(data_dir: str, kernel_dir: str) -> None:
    _config_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = _config_file.with_suffix(".tmp")
    tmp.write_text(json.dumps({"data_dir": str(data_dir), "kernel_dir": str(kernel_dir)}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    os.replace(tmp, _config_file)


def legacy_data_dir() -> Path:
    """The data dir used before the bootstrap file existed."""
    return Path(os.environ.get("FB_DATA_DIR") or Path.home() / ".fbrowser").expanduser()


def default_kernel_dir() -> Path:
    """Where Camoufox would put its browser if left alone."""
    return Path(_original_user_cache_dir("camoufox"))


# ------------------------------------------------------------------ apply
def set_data_dir(path: str) -> None:
    global _data_dir
    _data_dir = Path(path).expanduser().resolve()


def apply_kernel_dir(path: str) -> None:
    """Point Camoufox at `path` for its browser builds and GeoIP database."""
    global _kernel_dir
    if "camoufox" in sys.modules:
        raise RuntimeError("apply_kernel_dir() must run before camoufox is imported")
    target = Path(path).expanduser().resolve()

    def user_cache_dir(appname: Optional[str] = None, *args: Any, **kwargs: Any) -> str:
        if appname == "camoufox":
            return str(target)
        return _original_user_cache_dir(appname, *args, **kwargs)

    platformdirs.user_cache_dir = user_cache_dir  # camoufox does `from platformdirs import user_cache_dir`
    _kernel_dir = target


def is_configured() -> bool:
    return _data_dir is not None and _kernel_dir is not None


def data_dir() -> Path:
    if _data_dir is None:
        raise RuntimeError("data dir not configured")
    return _data_dir


def kernel_dir() -> Path:
    return _kernel_dir or default_kernel_dir()


def db_path() -> Path:
    data_dir().mkdir(parents=True, exist_ok=True)
    return data_dir() / "data.db"


def profiles_dir() -> Path:
    path = data_dir() / "profiles"
    path.mkdir(parents=True, exist_ok=True)
    return path


def profile_dir(profile_id: str) -> Path:
    """The Firefox profile directory (user data dir) of one profile."""
    if not profile_id or not profile_id.isalnum():
        raise ValueError(f"invalid profile id: {profile_id!r}")
    return profiles_dir() / profile_id


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
