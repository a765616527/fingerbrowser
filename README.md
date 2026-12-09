# FingerBrowser — 基于 Camoufox 的指纹浏览器

类似 AdsPower 的多环境指纹浏览器管理器。每个「环境」是一个独立的浏览器身份：独立指纹、独立代理、独立的 Cookie / 登录状态 / 缓存，可手动使用，也可以通过本地 API 接入 Playwright 自动化。

内核是 [Camoufox](https://github.com/daijro/camoufox)：在 Firefox C++ 层面修改指纹（不是注入 JS），由真实设备数据生成指纹，并带有一致性校验。

## 功能

- **环境管理**：新建（支持批量）、编辑、复制、删除、分组、标签、备注、搜索；批量打开 / 关闭
- **固定指纹**：指纹在创建时生成并保存，每次打开都完全一致（UA、屏幕、窗口、WebGL、字体、语音、媒体设备……）
- **指纹设置**：操作系统（Windows / macOS / Linux）、分辨率、窗口尺寸、WebRTC、时区、语言、地理位置、Canvas、WebGL 显卡、CPU 核心数、禁图、恢复会话等
- **代理**：HTTP / HTTPS / SOCKS5，**包括带账号密码的 SOCKS5**（Firefox 本身不支持，这里用内置的本地中转实现）；代理列表、批量导入、检测（出口 IP、国家、城市、时区、延迟）
- **机场节点和订阅**：直接导入机场订阅（默认以 Clash 客户端身份请求，解析 Clash / Base64 / sing-box 格式），或粘贴节点链接；本机为每个环境起一个 sing-box，把节点转成 HTTP 代理给浏览器用。支持 Shadowsocks（含 obfs / v2ray-plugin）、VMess、VLESS（含 Reality）、Trojan、Hysteria、Hysteria2（含端口跳跃）、TUIC、AnyTLS
- **按 IP 自动匹配**：打开环境时先通过代理查询出口 IP，自动设置时区、语言、地理位置和 WebRTC IP；代理不通时拒绝启动，避免暴露真实 IP
- **Cookie**：导入（JSON：EditThisCookie / AdsPower / Playwright 格式，或 Netscape cookies.txt）、导出；运行中立即写入，未运行时下次打开写入
- **本地 API**（AdsPower 风格）：`/api/v1/browser/start` 返回 Playwright 连接地址，可直接 `firefox.connect()` 进行自动化
- **运行方式**：有界面窗口 / 无头 / 虚拟显示器（Linux 服务器上用 Xvfb）

## 桌面版（Windows）

桌面版是一个独立的 Electron 程序，自带 Python 运行时，电脑上不需要装 Python。

- **便携版**：`FingerBrowser-<版本>-win-x64.zip`。解压到任意位置（例如 `D:\FingerBrowser`），双击 `FingerBrowser.exe`。
- **安装版**：`FingerBrowser-Setup-<版本>.exe`。可以选择安装目录；电脑有 D 盘时默认装到 `D:\FingerBrowser`。

第一次打开会让你选择两个文件夹，二者都不会默认放在 C 盘（有其他磁盘时）：

| 文件夹 | 内容 | 大小 |
| --- | --- | --- |
| 环境数据 | 数据库，每个环境的 Cookie、登录状态和缓存 | 每个环境使用后几十到几百 MB |
| 浏览器内核 | Camoufox 浏览器（含字体）、IP 地理位置库 | 约 2.5 GB |

选好后程序会在后台把内核下载到你选的文件夹，下载用的临时文件也放在那里。之后可以在「设置 → 存放位置」更换，并选择是否把现有数据一起移过去。

C 盘上只会留下很小的配置：位置记录 `%LOCALAPPDATA%\FingerBrowser\locations.json`，以及界面缓存和日志 `%APPDATA%\FingerBrowser`。

关闭窗口时如果还有环境在运行，可以选择收到托盘继续运行，或退出并关闭所有环境。

### 构建 Windows 安装包

在 Windows 上（需要 Python 3.12 和 Node.js 18+）双击 `build-win.bat`，产物在 `desktop\dist\`：安装版 exe 和便携版 zip。

在 Linux / macOS 上也能交叉构建便携版。安装版的卸载程序需要 wine，不装 wine 时只能出 zip：

```bash
cd web && npm install && npm run build && cd ..
.venv/bin/python desktop/scripts/build_runtime.py --target win-x64   # 下载 Windows 版 Python 和依赖
cd desktop && npm install && npx electron-builder --win zip --x64
```

## 从源码运行

需要 Python 3.9+。

```bash
# Linux / macOS：浏览器里打开管理界面
./start.sh
# Windows：双击 start.bat

# 桌面窗口（开发模式，使用项目的 .venv）
cd desktop && npm install && npx electron .
```

不带桌面外壳时，启动后会自动在浏览器里打开管理界面 <http://127.0.0.1:50326/>，首次同样会让你选择存放位置。

命令行参数（`python -m fbrowser`）：

| 参数 | 说明 |
| --- | --- |
| `--port 50326` | 监听端口 |
| `--host 127.0.0.1` | 监听地址。改为 `0.0.0.0` 可局域网访问，但必须先在「设置」里配置 API Key |
| `--data-dir DIR` | 环境数据目录（不填则用首次设置时选的位置） |
| `--kernel-dir DIR` | 浏览器内核目录（同上） |
| `--no-open` | 启动后不自动打开浏览器 |
| `fetch` | `python -m fbrowser fetch`：下载 / 更新 Camoufox 内核到内核目录 |

旧版本的数据在 `~/.fbrowser`，升级后会自动沿用，内核位置保持 Camoufox 默认的缓存目录，可以在「设置」里迁走。

## 指纹设置说明

| 设置 | 选项 | 说明 |
| --- | --- | --- |
| 操作系统 | Windows / macOS / Linux | 决定 UA、平台、字体、语音、显卡候选等；切换后重新生成指纹 |
| 分辨率 | 随机 / 指定 | 随机时按真实设备分布抽取；有显示器时不会超过本机屏幕 |
| WebRTC | 替换为出口 IP / 禁用 / 真实 | 默认把 ICE 候选地址替换成代理出口 IP |
| 时区、语言、地理位置 | 基于 IP / 自定义 | 基于 IP 时使用 Camoufox 自带的离线 GeoIP 库，三者互相一致 |
| Canvas | 自动 / 始终遮蔽 / 真实 | 见下方「Canvas 与 WebGL」 |
| WebGL | 自动 / 指定显卡 / 禁用 | 只能指定 Camoufox 真实采集过的显卡，参数按该显卡的记录填充 |
| CPU 核心数 | 本机真实 / 绑定 CPU | 网页可以通过并行计算测出真实核心数；绑定 CPU 会把浏览器限制在指纹声明的核心数（Linux / Windows） |

### Canvas 与 WebGL

Canvas / WebGL 的像素由本机显卡真实渲染，无法凭空伪造成另一块显卡的结果。Camoufox 的策略（「自动」）是：

- 指纹的系统与本机相同、且声明的就是本机显卡时：输出真实画面，与声明一致；
- 否则（例如在 Linux 上伪装 Windows）：遮蔽 Canvas 读取（返回随机数据，等同 Firefox「抵抗指纹」模式），避免「声明 A 卡、画出 B 卡」的矛盾。

注意：同一台电脑上、系统与本机相同的多个环境，Canvas 结果是相同的（同一块显卡）。如果需要这些环境的 Canvas 互不相同，请选择「始终遮蔽」。

## 机场节点与订阅

在「代理」页点「添加订阅」，填入机场给的订阅链接：

- **下载订阅**：默认带 `clash-verge/v2.2.3` 的 User-Agent 请求，机场会返回包含全部节点参数的 Clash（mihomo）配置；也认 Base64 链接列表和 sing-box 配置。少数机场只给特定客户端完整内容，可以在「请求头和节点过滤」里换成 mihomo、v2rayN、sing-box 等。
- **流量和到期**：读取订阅响应里的 `subscription-userinfo`，在订阅栏显示已用流量和剩余天数。
- **过滤**：默认跳过名称里带「剩余流量」「到期」「官网」等字样的提示条目（正则可改）。sing-box 不支持的节点（SSR、xhttp 传输等）会跳过并提示。
- **更新**：可设每 6 小时到每 3 天自动更新，也可手动更新。更新时按名称、再按协议+地址匹配原有节点，**节点 ID 不变**，选用它的环境不受影响；从订阅里消失的节点会被删除，并提示有几个环境受影响。订阅返回空内容时保留原有节点。
- **单个节点**：「导入」里可以逐行粘贴 `vmess://` `vless://` `ss://` `trojan://` `hy2://` `tuic://` `anytls://` 链接，和普通代理混在一起；也能直接粘贴整份 Clash 配置。新建环境的「自定义」代理和批量代理同样接受节点链接。

工作方式：

- 打开使用节点的环境时，后台启动一个 sing-box 进程：入站是只监听 `127.0.0.1`、带随机账号密码的 HTTP 代理，出站就是这个节点。浏览器和出口 IP 查询都走这个本地代理，DNS 也在节点那一端解析。环境关闭时 sing-box 随之退出；Windows 上用 Job Object 保证后台意外退出时 sing-box 也会被结束。
- 检测多个节点时只起一个 sing-box（每个节点一个本地入站），并发查询出口 IP。
- sing-box（固定 1.14.8）和内核一起下载到「浏览器内核」目录下的 `sing-box/`，不会放到 C 盘；已经装好内核的旧版本会在启动时自动补下载，也可以在「设置」里手动下载。

## 自动化（本地 API）

返回格式：`{"code": 0, "msg": "success", "data": {...}}`，code 非 0 表示失败。完整接口文档见 <http://127.0.0.1:50326/docs>。

```python
import requests
from playwright.sync_api import sync_playwright

API = "http://127.0.0.1:50326"
r = requests.get(f"{API}/api/v1/browser/start", params={"user_id": "环境ID"}).json()
ws = r["data"]["ws"]["playwright"]

with sync_playwright() as p:
    browser = p.firefox.connect(ws)        # Camoufox 是 Firefox 内核
    context = browser.contexts[0]          # 该环境的持久化上下文
    page = context.pages[0] if context.pages else context.new_page()
    page.goto("https://www.example.com")
    browser.close()                        # 只断开连接，浏览器继续运行

requests.get(f"{API}/api/v1/browser/stop", params={"user_id": "环境ID"})
```

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/browser/start?user_id=&headless=0&open_urls=` | 打开环境，返回 `data.ws.playwright` |
| GET | `/api/v1/browser/stop?user_id=` | 关闭环境 |
| GET | `/api/v1/browser/active?user_id=` | 运行状态 |
| GET | `/api/v1/browser/local-active` | 所有运行中的环境 |
| GET | `/api/v1/user/list?group_id=&page=&page_size=` | 环境列表 |
| POST | `/api/v1/user/create` | 创建环境：`name`、`group_id`、`remark`、`fingerprint_config`（字段同界面设置，如 `{"os": "macos", "webrtc": "block"}`）、`user_proxy_config`（`proxy_type`、`proxy_host`、`proxy_port`、`proxy_user`、`proxy_password`）或 `proxyid`、`cookie` |
| POST | `/api/v1/user/delete` | `{"user_ids": [...]}` |
| GET / POST | `/api/v1/group/list`、`/api/v1/group/create` | 分组 |

设置了 API Key 后，请求需带 `X-API-Key` 头（或 `?api_key=`）。

注意：Camoufox 不支持 Chrome DevTools 协议，Puppeteer / Selenium 的 CDP 连接方式不可用，请使用 Playwright（Python / Node.js / Java / .NET 均可）。

## 工作原理

```
管理界面 (Vue + Element Plus)  ──HTTP──▶  FastAPI 服务 (fbrowser)
                                            │  SQLite：环境 / 代理 / 分组
                                            │  按环境生成 Camoufox 启动参数（固定指纹 + 出口 IP 地理信息）
                                            ▼
                                  每个运行中的环境一个 Node 进程 (launcher.js)
                                  Playwright launchServer + 持久化用户目录
                                            │  ws://127.0.0.1:xxxx/<随机路径>  ◀── 自动化客户端
                                            ▼
                                       Camoufox 浏览器
```

- 指纹在创建环境时由 Camoufox 的指纹生成器抽取并保存；启动时原样传入，Camoufox 用它的哈希作为种子决定字体、语音、显卡等，所以每次启动身份一致。
- 浏览器以 Playwright 浏览器服务的方式运行在环境自己的数据目录上：手动使用时就是普通 Firefox 窗口，自动化客户端随时可以连接、断开，不影响浏览器。
- 用户关闭浏览器窗口后进程自动退出，界面状态随之更新。
- 带认证的 SOCKS5 代理会先在本机起一个无认证的 SOCKS5 中转（仅监听 127.0.0.1），由它向上游认证。
- 机场节点由每个环境自己的 sing-box 进程转成本地 HTTP 代理（见上一节）。

环境数据目录：`data.db`（数据库）、`profiles/<环境ID>/`（各环境的 Firefox 配置目录）、`logs/<环境ID>.log`（启动日志）。内核目录就是 Camoufox 的安装目录（`browsers/`、`geoip/`），外加 `sing-box/`；程序启动时把 Camoufox 指向它。

桌面版由 Electron 启动自带的 Python 后台（`resources/python`），界面就是后台提供的同一个网页。Electron 退出时会让后台先关闭所有浏览器；Electron 意外崩溃时，后台发现父进程消失也会自行清理退出。

## 开发

```bash
# 后端
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest

# 前端（构建产物输出到 fbrowser/static，由后端直接托管）
cd web
npm install
npm run dev      # 开发服务器，/api 代理到 127.0.0.1:50326
npm run build
```

```
fbrowser/
  __main__.py      命令行入口
  api.py           HTTP 接口（界面 REST + /api/v1 本地 API）
  manager.py       启动 / 跟踪 / 关闭浏览器进程
  launcher.js      每个环境的 Node 启动器（Playwright launchServer）
  fingerprint.py   指纹生成、环境设置 → Camoufox 启动参数
  proxyutil.py     代理解析、检测、出口 IP 定位、SOCKS5 中转
  nodes.py         机场订阅下载、节点链接 / Clash / sing-box 格式解析
  singbox.py       sing-box 下载、进程管理（节点 → 本地 HTTP 代理）、节点检测
  cookies.py       Cookie 导入导出
  store.py         SQLite 存储
  paths.py         数据目录、内核目录、位置记录
  system.py        目录检查、内核下载（带进度）、迁移
  static/          前端构建产物
web/               前端源码（Vue 3 + Element Plus）
desktop/           Electron 桌面外壳
  main.js          窗口、托盘、关闭流程
  backend.js       启动 / 停止 Python 后台
  preload.js       给界面用的桌面能力（窗口按钮、选择文件夹……）
  scripts/build_runtime.py   打包用的 Windows Python 运行时
build-win.bat      在 Windows 上一键构建安装包
tests/             单元测试
```

## 已知限制

- 只有 Firefox 内核：无法伪装成 Chrome / Edge（UA 与引擎特征不符会被识破）。需要 Chrome 指纹的站点不适合用本工具。
- macOS 上关闭最后一个窗口不会退出浏览器（系统行为），需按 ⌘Q 或在管理界面点「关闭」。
- 环境运行中修改设置，需要关闭后重新打开才生效。
- 节点经 HTTP 代理交给浏览器，只转发 TCP：网页的 WebRTC / QUIC 等 UDP 流量不走节点（WebRTC 默认会被替换为出口 IP，见指纹设置）。
- 下载订阅本身是直连的；如果机场的订阅域名在你的网络里打不开，需要先让系统能访问它。
- 在 Linux 服务器上没有桌面时，「有界面」模式会自动改为虚拟显示器（需要安装 Xvfb）。
