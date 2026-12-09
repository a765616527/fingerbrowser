"""Cookie import/export: JSON (EditThisCookie / AdsPower / Playwright) and Netscape cookies.txt."""

import json
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

_SAME_SITE = {
    "strict": "Strict", "lax": "Lax", "none": "None", "no_restriction": "None",
    "unspecified": "Lax", "": "Lax",
}


# Firefox silently refuses a cookie whose expiry lies beyond its lifetime cap
# (400 days, as for cookies set by sites), and long-lived exports from other
# browsers routinely exceed it. Clamp to just under the cap instead.
MAX_LIFETIME = 399 * 86400


class CookieError(ValueError):
    pass


def clamp(cookies: List[Dict[str, Any]], now: float = 0) -> List[Dict[str, Any]]:
    """Cookies Firefox will accept: expiry clamped under the cap, expired ones dropped."""
    now = now or time.time()
    out = []
    for c in cookies:
        exp = c.get("expires")
        if exp is not None and exp > 0:
            if exp <= now:
                continue
            c = {**c, "expires": min(float(exp), now + MAX_LIFETIME)}
        out.append(c)
    return out


def _to_playwright(c: Dict[str, Any]) -> Dict[str, Any]:
    name = c.get("name")
    if name is None or c.get("value") is None:
        raise CookieError(f"cookie without name/value: {str(c)[:80]}")
    domain = c.get("domain") or c.get("host") or ""
    url = c.get("url")
    out: Dict[str, Any] = {"name": str(name), "value": str(c["value"])}
    if domain:
        out["domain"] = str(domain)
        out["path"] = str(c.get("path") or "/")
    elif url:
        out["url"] = str(url)
    else:
        raise CookieError(f"cookie {name!r} has neither domain nor url")
    expires = c.get("expires", c.get("expirationDate", c.get("expiry")))
    session = c.get("session")
    if expires not in (None, "", -1) and not session:
        try:
            value = float(expires)
            # Some exporters write milliseconds.
            out["expires"] = value / 1000 if value > 1e11 else value
        except (TypeError, ValueError):
            pass
    out["httpOnly"] = bool(c.get("httpOnly", False))
    out["secure"] = bool(c.get("secure", False))
    same_site = _SAME_SITE.get(str(c.get("sameSite") or "").lower(), "Lax")
    if same_site == "None" and not out["secure"]:
        same_site = "Lax"  # browsers reject SameSite=None without Secure
    out["sameSite"] = same_site
    return out


def _parse_netscape(text: str) -> List[Dict[str, Any]]:
    cookies = []
    for line in text.splitlines():
        http_only = False
        if line.startswith("#HttpOnly_"):
            http_only = True
            line = line[len("#HttpOnly_"):]
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) < 7:
            raise CookieError(f"bad cookies.txt line: {line[:80]}")
        domain, _flag, path, secure, expiry, name, value = fields[:7]
        cookies.append({
            "domain": domain, "path": path, "secure": secure.upper() == "TRUE",
            "expires": int(expiry) if expiry.strip().isdigit() and int(expiry) > 0 else None,
            "name": name, "value": value.rstrip("\r\n"), "httpOnly": http_only,
        })
    return cookies


def parse(data: Any) -> List[Dict[str, Any]]:
    """Cookies in Playwright's format from a JSON list/object or cookies.txt text."""
    if data is None or data == "":
        return []
    if isinstance(data, str):
        text = data.strip()
        if text.startswith(("[", "{")):
            try:
                data = json.loads(text)
            except ValueError as exc:
                raise CookieError(f"invalid cookie JSON: {exc}") from exc
        else:
            data = _parse_netscape(text)
    if isinstance(data, dict):
        data = data.get("cookies", [data])
    if not isinstance(data, list):
        raise CookieError("cookies must be a list")
    return clamp([_to_playwright(c) for c in data])


def _from_playwright(c: Dict[str, Any]) -> Dict[str, Any]:
    expires = c.get("expires", -1)
    return {
        "domain": c.get("domain", ""),
        "name": c.get("name", ""),
        "value": c.get("value", ""),
        "path": c.get("path", "/"),
        "expirationDate": expires if expires and expires > 0 else None,
        "session": not (expires and expires > 0),
        "secure": bool(c.get("secure")),
        "httpOnly": bool(c.get("httpOnly")),
        "sameSite": str(c.get("sameSite", "Lax")).lower(),
    }


def export_json(cookies: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [_from_playwright(c) for c in cookies]


def read_profile_cookies(profile_dir: Path) -> List[Dict[str, Any]]:
    """Read cookies straight from a stopped profile's cookies.sqlite."""
    db = profile_dir / "cookies.sqlite"
    if not db.exists():
        return []
    with tempfile.TemporaryDirectory() as tmp:
        # Copy with the WAL so uncheckpointed writes are included.
        for suffix in ("", "-wal", "-shm"):
            src = profile_dir / f"cookies.sqlite{suffix}"
            if src.exists():
                shutil.copy2(src, Path(tmp) / f"cookies.sqlite{suffix}")
        con = sqlite3.connect(str(Path(tmp) / "cookies.sqlite"))
        try:
            rows = con.execute(
                "SELECT host, name, value, path, expiry, isSecure, isHttpOnly, sameSite FROM moz_cookies"
            ).fetchall()
        finally:
            con.close()
    same_site = {0: "None", 1: "Lax", 2: "Strict", 256: "Lax"}
    out = []
    for host, name, value, path, expiry, secure, http_only, ss in rows:
        # Firefox stores expiry in seconds (older) or milliseconds (newer).
        exp = float(expiry or 0)
        if exp > 1e11:
            exp /= 1000
        out.append({
            "domain": host, "name": name, "value": value, "path": path,
            "expires": exp if exp > 0 else -1, "secure": bool(secure),
            "httpOnly": bool(http_only), "sameSite": same_site.get(int(ss or 0), "None"),
        })
    return out
