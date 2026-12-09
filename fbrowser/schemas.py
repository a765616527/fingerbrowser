"""Request/response and stored-document models."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from .nodes import DEFAULT_EXCLUDE, NODE_TYPES

PlainProxyType = Literal["http", "https", "socks5"]
# Airport node protocols, carried out by sing-box (see nodes.NODE_TYPES).
ProxyType = Literal["http", "https", "socks5", "shadowsocks", "vmess", "vless", "trojan", "hysteria",
                    "hysteria2", "tuic", "anytls"]
OsName = Literal["windows", "macos", "linux"]


class ProxyFields(BaseModel):
    type: ProxyType = "http"
    host: str = ""
    port: Optional[int] = None
    username: str = ""
    password: str = ""
    # A node: its sing-box outbound (from a share link or subscription).
    outbound: Optional[Dict[str, Any]] = None

    @field_validator("host")
    @classmethod
    def _strip_host(cls, v: str) -> str:
        return (v or "").strip()

    @model_validator(mode="after")
    def _node_fields(self):
        if self.outbound:
            kind = self.outbound.get("type")
            if kind not in NODE_TYPES:
                raise ValueError(f"不支持的节点类型：{kind}")
            self.outbound = {k: v for k, v in self.outbound.items() if k not in ("tag", "detour")}
            self.type = kind
            self.host = str(self.outbound.get("server") or "").strip()
            self.port = self.outbound.get("server_port")
            self.username = self.password = ""
        elif self.type not in ("http", "https", "socks5"):
            if getattr(self, "mode", "custom") == "custom":
                raise ValueError("节点缺少配置，请重新粘贴节点链接")
            self.type = "http"  # leftover from an earlier custom node; unused in this mode
        return self


class ProfileProxy(ProxyFields):
    """A profile's proxy: none, one from the proxy list, or its own."""

    mode: Literal["none", "saved", "custom"] = "none"
    proxy_id: Optional[int] = None


class FingerprintSettings(BaseModel):
    """What the user chose for a profile. The drawn fingerprint itself is stored
    separately (Profile.fingerprint) so it stays the same across launches."""

    os: OsName = "windows"
    # "auto" or "WIDTHxHEIGHT": a constraint used when the fingerprint is drawn.
    screen: str = "auto"
    # "auto" or "WIDTHxHEIGHT": fixed outer window size.
    window: str = "auto"

    # WebRTC: "proxy" claims the exit IP, "block" disables WebRTC, "real" leaves it.
    webrtc: Literal["proxy", "block", "real"] = "proxy"

    timezone_mode: Literal["auto", "custom", "real"] = "auto"
    timezone: str = ""

    locale_mode: Literal["auto", "custom"] = "auto"
    # One or more locales, comma separated: "zh-CN,zh,en-US". The first drives Intl.
    locale: str = ""

    geo_mode: Literal["auto", "custom", "block"] = "auto"
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    accuracy: Optional[float] = None

    # Canvas: "auto" (Camoufox decides), "noise" (always cover readback), "real".
    canvas: Literal["auto", "noise", "real"] = "auto"

    webgl_mode: Literal["auto", "custom", "block"] = "auto"
    webgl_vendor: str = ""
    webgl_renderer: str = ""

    # CPU cores: "real" reports the host's (snapped) count; "pin" keeps the drawn
    # count and pins the browser to that many cores (Linux/Windows).
    cpu_mode: Literal["real", "pin"] = "real"

    block_images: bool = False
    disable_coop: bool = False
    restore_session: bool = False
    enable_cache: bool = True
    humanize: bool = False

    start_urls: List[str] = Field(default_factory=list)
    args: List[str] = Field(default_factory=list)
    prefs: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("screen", "window")
    @classmethod
    def _check_size(cls, v: str) -> str:
        v = (v or "auto").strip().lower()
        if v == "auto":
            return v
        parts = v.split("x")
        if len(parts) != 2 or not all(p.isdigit() and 200 <= int(p) <= 10000 for p in parts):
            raise ValueError("size must be 'auto' or WIDTHxHEIGHT")
        return v

    @field_validator("start_urls")
    @classmethod
    def _clean_urls(cls, v: List[str]) -> List[str]:
        out = []
        for url in v or []:
            url = url.strip()
            if not url:
                continue
            if "://" not in url and not url.startswith(("about:", "data:")):
                url = "https://" + url
            out.append(url)
        return out


class ProfileIn(BaseModel):
    name: str = ""
    group_id: Optional[int] = None
    remark: str = ""
    tags: List[str] = Field(default_factory=list)
    proxy: ProfileProxy = Field(default_factory=ProfileProxy)
    settings: FingerprintSettings = Field(default_factory=FingerprintSettings)
    # The drawn identity. Omit it to have one drawn for settings.os/screen.
    fingerprint: Optional[Dict[str, Any]] = None
    # Cookies to load on the next launch (JSON list or Netscape text).
    cookies: Optional[Any] = None


class ProfileBatchIn(ProfileIn):
    count: int = Field(1, ge=1, le=500)
    # One proxy per line; profiles take them in turn.
    proxy_lines: str = ""


class ProfilePatch(BaseModel):
    name: Optional[str] = None
    group_id: Optional[int] = None
    remark: Optional[str] = None
    tags: Optional[List[str]] = None
    proxy: Optional[ProfileProxy] = None
    settings: Optional[FingerprintSettings] = None
    fingerprint: Optional[Dict[str, Any]] = None
    cookies: Optional[Any] = None


class GroupIn(BaseModel):
    name: str
    remark: str = ""


class ProxyIn(ProxyFields):
    name: str = ""
    remark: str = ""


class ProxyImport(BaseModel):
    text: str
    type: PlainProxyType = "http"


class ProxyCheckIn(ProxyFields):
    pass


class SubscriptionIn(BaseModel):
    name: str = ""
    url: str
    user_agent: str = ""
    # Nodes whose name matches are skipped (airports list traffic left,
    # expiry and their website as fake nodes).
    exclude: str = DEFAULT_EXCLUDE
    interval_hours: int = Field(24, ge=0, le=24 * 30)

    @field_validator("url", "name", "user_agent", "exclude")
    @classmethod
    def _strip(cls, v: str) -> str:
        return (v or "").strip()

    @field_validator("exclude")
    @classmethod
    def _regex(cls, v: str) -> str:
        import re

        try:
            re.compile(v)
        except re.error as exc:
            raise ValueError(f"排除规则不是有效的正则表达式：{exc}") from None
        return v


class FingerprintPreviewIn(BaseModel):
    os: OsName = "windows"
    screen: str = "auto"
    window: str = "auto"


class IdsIn(BaseModel):
    ids: List[str]


class MoveIn(BaseModel):
    ids: List[str]
    group_id: Optional[int] = None


class StartIn(BaseModel):
    headless: Optional[bool] = None
    start_urls: Optional[List[str]] = None


class AppSettings(BaseModel):
    # "headful" (windows on this desktop), "headless", or "virtual" (Xvfb, Linux).
    launch_mode: Literal["headful", "headless", "virtual"] = "headful"
    api_key: str = ""
    # Max seconds to wait for a browser to come up.
    launch_timeout: int = Field(90, ge=10, le=600)


class SetupIn(BaseModel):
    data_dir: str
    kernel_dir: str


class LocationsIn(BaseModel):
    data_dir: str
    kernel_dir: str
    move: bool = True


class CheckDirIn(BaseModel):
    path: str
    kind: Literal["data", "kernel"]
