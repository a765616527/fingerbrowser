"""Fingerprints: drawing one per profile, and turning a profile into launch options.

A profile's identity is an fpgen fingerprint drawn once, at creation, and
stored. Camoufox salts every per-identity draw (fonts, voices, WebGL device,
media devices) with a hash of the fingerprint it is given, so passing the same
stored fingerprint on every launch gives the same identity every time.
"""

import json
import logging
import re
import threading
import warnings
import zoneinfo
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from .schemas import FingerprintSettings

log = logging.getLogger("fbrowser.fingerprint")

OS_KEYS = {"windows": "win", "macos": "mac", "linux": "lin"}

COMMON_LOCALES = [
    "zh-CN", "zh-TW", "zh-HK", "en-US", "en-GB", "en-CA", "en-AU", "en-IN", "en-SG",
    "ja-JP", "ko-KR", "de-DE", "fr-FR", "es-ES", "es-MX", "pt-BR", "pt-PT", "it-IT",
    "ru-RU", "uk-UA", "pl-PL", "nl-NL", "sv-SE", "tr-TR", "ar-SA", "he-IL", "hi-IN",
    "th-TH", "vi-VN", "id-ID", "ms-MY", "fil-PH",
]

COMMON_SCREENS = [
    "1920x1080", "2560x1440", "1366x768", "1536x864", "1440x900", "1680x1050",
    "1600x900", "1280x800", "1280x720", "1920x1200", "2560x1600", "3840x2160",
]

_SIZE = re.compile(r"^(\d+)x(\d+)$")
_launch_lock = threading.Lock()


def parse_size(value: Optional[str]) -> Optional[Tuple[int, int]]:
    m = _SIZE.match((value or "").strip().lower())
    return (int(m.group(1)), int(m.group(2))) if m else None


@lru_cache(maxsize=1)
def firefox_version() -> str:
    """Major version of the installed Camoufox build, e.g. '158'."""
    from camoufox.utils import resolve_verstr

    return resolve_verstr(None).split(".", 1)[0]


def _with_version(ua: str) -> str:
    try:
        ver = firefox_version()
    except Exception:  # noqa: BLE001 - browser not installed yet
        return ua
    return re.sub(r"(?<!\d)(1[0-9]{2})(\.0)(?!\d)", rf"{ver}\2", ua)


def _display_bound():
    """The real monitor's size, when there is one, so drawn screens fit it."""
    try:
        from camoufox.utils import get_screen_cons

        return get_screen_cons(False)
    except Exception:  # noqa: BLE001 - no display (server, CI)
        return None


def generate(os_name: str = "windows", screen: str = "auto", window: str = "auto") -> Dict[str, Any]:
    """Draw a new fpgen fingerprint for one OS, optionally pinning the screen
    and outer window size."""
    from camoufox.fingerprints import Screen, generate_fingerprint

    size = parse_size(screen)
    win = parse_size(window)
    if size:
        bound = Screen(min_width=size[0], max_width=size[0], min_height=size[1], max_height=size[1])
    else:
        bound = _display_bound()
    with _launch_lock:
        fp = generate_fingerprint(screen=bound, window=None, os=os_name)
    if size:
        _force_screen(fp, *size)
    if win:
        from camoufox.fingerprints import handle_window_size

        handle_window_size(fp, min(win[0], fp["screen"]["width"]), min(win[1], fp["screen"]["height"]))
    return json.loads(json.dumps(fp, default=str))


def _force_screen(fp: Dict[str, Any], width: int, height: int) -> None:
    """fpgen drops a screen bound it has no record for; apply it by hand."""
    scr = fp.setdefault("screen", {})
    if scr.get("width") == width and scr.get("height") == height:
        return
    taskbar = max(0, (scr.get("height") or height) - (scr.get("availHeight") or height))
    scr.update(width=width, height=height, availWidth=width, availHeight=max(0, height - taskbar))
    win = fp.setdefault("window", {})
    for key, limit in (("outerWidth", width), ("outerHeight", height - taskbar)):
        if (win.get(key) or 0) > limit:
            win[key] = limit
    for key, outer in (("innerWidth", "outerWidth"), ("innerHeight", "outerHeight")):
        if win.get(key) and win[key] > win.get(outer, win[key]):
            win[key] = win[outer]
    mm = fp.get("matchMedia") or {}
    if isinstance(mm.get("screenQuery"), dict):
        mm["screenQuery"].update(width=width, height=height)


def summary(fp: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """What the UI shows for a stored fingerprint."""
    if not fp:
        return {}
    nav = fp.get("navigator") or {}
    scr = fp.get("screen") or {}
    win = fp.get("window") or {}
    return {
        "user_agent": _with_version(str(nav.get("userAgent", ""))),
        "platform": nav.get("platform", ""),
        "oscpu": nav.get("oscpu", ""),
        "os": fp.get("os", ""),
        "screen": f"{scr.get('width')}x{scr.get('height')}" if scr.get("width") else "",
        "window": f"{win.get('outerWidth')}x{win.get('outerHeight')}" if win.get("outerWidth") else "",
        "device_pixel_ratio": win.get("devicePixelRatio"),
        "color_depth": scr.get("colorDepth"),
        "hardware_concurrency": nav.get("hardwareConcurrency"),
        "max_touch_points": nav.get("maxTouchPoints"),
        "languages": nav.get("languages") or [],
    }


def os_of(fp: Optional[Dict[str, Any]]) -> Optional[str]:
    platform = str(((fp or {}).get("navigator") or {}).get("platform", ""))
    if platform.startswith("Win"):
        return "windows"
    if platform.startswith("Mac"):
        return "macos"
    if platform.startswith("Linux"):
        return "linux"
    return None


def options_catalog() -> Dict[str, Any]:
    """Choices the UI offers."""
    from camoufox.webgl import firefox_gpus

    gpus = {}
    for name, key in OS_KEYS.items():
        try:
            gpus[name] = [list(pair) for pair in sorted(firefox_gpus(key))]
        except Exception:  # noqa: BLE001
            gpus[name] = []
    return {
        "os": list(OS_KEYS),
        "screens": COMMON_SCREENS,
        "locales": COMMON_LOCALES,
        "timezones": sorted(zoneinfo.available_timezones()),
        "webgl": gpus,
    }


# --------------------------------------------------------------- launching
def _locale_config(locales: str) -> Dict[str, Any]:
    from camoufox.locales import handle_locales

    cfg: Dict[str, Any] = {}
    handle_locales(locales, cfg)
    return cfg


def build_kwargs(
    settings: FingerprintSettings,
    fingerprint: Dict[str, Any],
    proxy: Optional[Dict[str, str]],
    geo: Optional[Dict[str, Any]],
    headless: bool,
    virtual_display: Optional[str],
) -> Dict[str, Any]:
    """camoufox.launch_options() keyword arguments for one profile launch.

    `proxy` is Playwright's proxy option; `geo` is the exit IP's geolocation
    (proxyutil.resolve_geo), used for the "auto" timezone/locale/position and
    the WebRTC address.
    """
    s = settings
    config: Dict[str, Any] = {}
    prefs: Dict[str, Any] = dict(s.prefs or {})
    geo_cfg = (geo or {}).get("config") or {}

    # Language: an explicit list, or the exit IP's country. Camoufox derives
    # navigator.language(s) and Accept-Language from these keys itself;
    # setting navigator.* here would switch off its own coherence fix-ups.
    if s.locale_mode == "custom" and s.locale.strip():
        config.update(_locale_config(s.locale))
    else:
        for key in ("locale:language", "locale:region", "locale:script"):
            if geo_cfg.get(key):
                config[key] = geo_cfg[key]

    # Timezone
    if s.timezone_mode == "custom" and s.timezone:
        config["timezone"] = s.timezone
    elif s.timezone_mode == "auto" and geo_cfg.get("timezone"):
        config["timezone"] = geo_cfg["timezone"]

    # Geolocation
    if s.geo_mode == "custom" and s.latitude is not None and s.longitude is not None:
        config["geolocation:latitude"] = float(s.latitude)
        config["geolocation:longitude"] = float(s.longitude)
        config["geolocation:accuracy"] = float(s.accuracy or 50)
    elif s.geo_mode == "auto" and "geolocation:latitude" in geo_cfg:
        config["geolocation:latitude"] = geo_cfg["geolocation:latitude"]
        config["geolocation:longitude"] = geo_cfg["geolocation:longitude"]
        config["geolocation:accuracy"] = geo_cfg.get("geolocation:accuracy") or 100.0
    elif s.geo_mode == "block":
        prefs["permissions.default.geo"] = 2

    # WebRTC: claim the exit IP so ICE candidates match the proxy.
    ip = (geo or {}).get("ip")
    if s.webrtc == "proxy" and ip:
        config["webrtc:ipv6" if ":" in ip else "webrtc:ipv4"] = ip

    if s.restore_session:
        prefs.setdefault("browser.startup.page", 3)
        prefs.setdefault("browser.sessionstore.resume_from_crash", True)

    kwargs: Dict[str, Any] = {
        "fingerprint": fingerprint,
        "os": os_of(fingerprint) or s.os,
        "config": config,
        "headless": headless,
        "i_know_what_im_doing": True,
        "block_webrtc": s.webrtc == "block",
        "block_images": s.block_images,
        "disable_coop": s.disable_coop,
        "enable_cache": s.enable_cache,
        "firefox_user_prefs": prefs,
        "args": list(s.args or []),
        "canvas_noise": {"auto": None, "noise": True, "real": False}[s.canvas],
        "pin_cpu_cores": s.cpu_mode == "pin",
    }
    if s.humanize:
        kwargs["humanize"] = True
    if s.webgl_mode == "block":
        kwargs["block_webgl"] = True
    elif s.webgl_mode == "custom" and s.webgl_vendor and s.webgl_renderer:
        kwargs["webgl_config"] = (s.webgl_vendor, s.webgl_renderer)
    if proxy:
        kwargs["proxy"] = proxy
    if virtual_display:
        kwargs["virtual_display"] = virtual_display
    return kwargs


def camoufox_options(kwargs: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Run camoufox.launch_options(), collecting its warnings."""
    from camoufox import launch_options

    with _launch_lock, warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        opts = launch_options(**kwargs)
    notes = []
    for w in caught:
        text = str(w.message).strip().splitlines()[0] if str(w.message).strip() else ""
        if text and text not in notes:
            notes.append(text)
    return opts, notes


def server_params(opts: Dict[str, Any], user_data_dir: str, timeout_ms: int) -> Dict[str, Any]:
    """Playwright launchServer() options (protocol format) for a persistent,
    shared browser server built from camoufox.launch_options() output."""
    params: Dict[str, Any] = {
        "executablePath": opts["executable_path"],
        "args": list(opts.get("args") or []),
        "env": {k: str(v) for k, v in (opts.get("env") or {}).items()},
        "headless": bool(opts.get("headless")),
        "firefoxUserPrefs": opts.get("firefox_user_prefs") or {},
        # A person drives this window: the page must follow the real window
        # size, and Camoufox's own window spoofing needs it too (camoufox#666).
        "noDefaultViewport": True,
        # Report the host's own media features instead of Playwright's
        # emulated defaults (camoufox utils.STOCK_MEDIA_DEFAULTS).
        "colorScheme": "no-override",
        "reducedMotion": "no-override",
        "forcedColors": "no-override",
        "contrast": "no-override",
        # Downloads behave as in a normal Firefox: saved where the user chooses.
        "acceptDownloads": "internal-browser-default",
        "timeout": timeout_ms,
        "_userDataDir": user_data_dir,
        "_sharedBrowser": True,
        "host": "127.0.0.1",
        "port": 0,
    }
    if opts.get("proxy"):
        params["proxy"] = opts["proxy"]
    return params


def camou_config(opts: Dict[str, Any]) -> Dict[str, Any]:
    """The CAMOU_CONFIG a launch will run with, reassembled from its env."""
    env = opts.get("env") or {}
    chunks = sorted(
        (int(k.rsplit("_", 1)[1]), v) for k, v in env.items() if k.startswith("CAMOU_CONFIG_")
    )
    try:
        return json.loads("".join(v for _, v in chunks)) if chunks else {}
    except ValueError:
        return {}


def effective_summary(opts: Dict[str, Any]) -> Dict[str, Any]:
    """The identity a launch actually presented, for display."""
    cfg = camou_config(opts)
    prefs = opts.get("firefox_user_prefs") or {}
    from camoufox.host_rendering import has_canvas_placeholder

    locale = "-".join(p for p in (cfg.get("locale:language"), cfg.get("locale:region")) if p)
    return {
        "user_agent": cfg.get("navigator.userAgent"),
        "platform": cfg.get("navigator.platform"),
        "hardware_concurrency": cfg.get("navigator.hardwareConcurrency"),
        "screen": f"{cfg.get('screen.width')}x{cfg.get('screen.height')}" if cfg.get("screen.width") else None,
        "window": f"{cfg.get('window.outerWidth')}x{cfg.get('window.outerHeight')}" if cfg.get("window.outerWidth") else None,
        "timezone": cfg.get("timezone"),
        "locale": locale or None,
        "languages": cfg.get("navigator.languages"),
        "latitude": cfg.get("geolocation:latitude"),
        "longitude": cfg.get("geolocation:longitude"),
        "webrtc_ip": cfg.get("webrtc:ipv4") or cfg.get("webrtc:ipv6"),
        "webrtc_blocked": prefs.get("media.peerconnection.enabled") is False,
        "webgl_vendor": cfg.get("webGl:vendor"),
        "webgl_renderer": cfg.get("webGl:renderer"),
        "webgl_blocked": bool(prefs.get("webgl.disabled")),
        "canvas_covered": has_canvas_placeholder(prefs),
        "fonts": len(cfg.get("fonts") or []),
        "voices": len(cfg.get("voices") or []),
    }
