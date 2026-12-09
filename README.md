# FingerBrowser

基于 [Camoufox](https://github.com/daijro/camoufox) 的开源指纹浏览器，用法类似 AdsPower：创建多个互相隔离的浏览器环境，每个环境有自己固定的指纹、代理、Cookie 和登录状态。可以手动使用，也可以用 Playwright 写脚本控制。支持直接导入机场订阅。

![环境列表](docs/screenshots/environments.png)

Camoufox 在 Firefox 的 C++ 层面修改指纹（不是往网页里注入 JS），指纹来自真实设备数据，并且各项之间互相一致。

## 下载

**Windows 10 / 11（64 位）**：到 [Releases](https://github.com/a765616527/fingerbrowser/releases) 下载 `FingerBrowser-<版本>-win-x64.zip`，解压到任意位置（例如 `D:\FingerBrowser`），双击 `FingerBrowser.exe`。程序自带运行环境，不需要安装 Python。

- 程序没有代码签名。第一次打开时 Windows 可能提示「Windows 已保护你的电脑」，点「更多信息」→「仍要运行」。
- 第一次打开会让你选两个文件夹（有其他磁盘时默认不放 C 盘）：

  | 文件夹 | 放什么 | 大小 |
  | --- | --- | --- |
  | 环境数据 | 数据库，每个环境的 Cookie、登录状态和缓存 | 每个环境用过后几十到几百 MB |
  | 浏览器内核 | Camoufox 浏览器（含字体）、IP 地理位置库、sing-box | 约 2.5 GB |

  选好后，内核会在后台从 GitHub 下载到你选的文件夹，下载完成前不能打开环境。之后可以在「设置 → 存放位置」更换文件夹，并选择是否把现有数据一起搬过去。
- C 盘上只留很小的配置：位置记录 `%LOCALAPPDATA%\FingerBrowser\locations.json`，界面缓存和日志 `%APPDATA%\FingerBrowser`。

**macOS / Linux**：暂时没有打包好的版本，可以[从源码运行](#从源码运行)。

## 功能

- **环境管理**：新建（支持批量）、编辑、复制、删除、分组、标签、备注、搜索，批量打开和关闭。
- **固定指纹**：指纹在创建环境时生成并保存，之后每次打开都一样，包括 UA、屏幕、窗口、WebGL、字体、语音、媒体设备等。
- **指纹设置**：操作系统（Windows / macOS / Linux）、分辨率、窗口大小、WebRTC、时区、语言、地理位置、Canvas、WebGL 显卡、CPU 核心数、禁止加载图片、恢复上次会话等。
- **代理**：HTTP、HTTPS、SOCKS5，包括带账号密码的 SOCKS5（Firefox 本身不支持，这里用本机中转实现）。可以批量导入，检测出口 IP、国家、城市、时区和延迟。
- **机场订阅和节点**：直接导入机场订阅，或粘贴 `vmess://`、`vless://`、`ss://`、`trojan://`、`hy2://` 等节点链接。每个环境由本机的 sing-box 连接节点。
- **按 IP 自动匹配**：打开环境时先通过代理查出口 IP，据此设置时区、语言、地理位置和 WebRTC 地址。代理不通时不会打开环境，以免暴露真实 IP。
- **Cookie**：导入（EditThisCookie / AdsPower / Playwright 的 JSON 格式，或 Netscape cookies.txt）和导出。环境运行中立即写入，没运行时下次打开写入。
- **本地 API**：接口风格类似 AdsPower，`/api/v1/browser/start` 返回 Playwright 的连接地址。
- **运行方式**：正常窗口、无界面（headless）、虚拟显示器（Linux 服务器上用 Xvfb）。
- **桌面程序**：关闭窗口时如果还有环境在运行，可以收到托盘继续运行，或者退出并关闭所有环境。

## 使用说明

### 代理和机场订阅

![代理和订阅](docs/screenshots/proxies.png)

在「代理」页可以添加普通代理，也可以点「添加订阅」，填入机场给的订阅链接：

- **下载订阅**：默认以 Clash 客户端的身份请求（User-Agent `clash-verge/v2.2.3`），机场会返回带全部节点参数的 Clash（mihomo）配置。也能识别 Base64 链接列表和 sing-box 配置。少数机场只给特定客户端完整内容，可以在「请求头和节点过滤」里换成 mihomo、v2rayN、sing-box 等。
- **流量和到期**：订阅栏显示已用流量和剩余天数（来自订阅响应的 `subscription-userinfo`）。
- **过滤**：默认不导入名字里带「剩余流量」「到期」「官网」之类的提示条目，规则可以改。
- **更新**：可以设置每 6 小时到每 3 天自动更新，也可以手动更新。节点改名后仍能对应上原来的节点，已经选用它的环境不受影响；从订阅里消失的节点会被删除，并提示有几个环境受影响。订阅返回空内容时保留原有节点。
- **单个节点**：在「导入」里逐行粘贴节点链接，可以和普通代理混在一起，也可以整份粘贴 Clash 配置。新建环境时，「自定义」代理和「批量代理」也接受节点链接。

支持的节点协议：Shadowsocks（含 obfs、v2ray-plugin）、VMess、VLESS（含 Reality）、Trojan、Hysteria、Hysteria2（含端口跳跃）、TUIC、AnyTLS；传输方式 WebSocket、gRPC、HTTP/2、HTTPUpgrade。sing-box 不支持的节点（SSR、xhttp 传输等）导入时会跳过并提示。

节点的工作方式：

- 打开使用节点的环境时，程序在本机启动一个 sing-box 进程，把节点转成一个 HTTP 代理给浏览器用。这个代理只监听 `127.0.0.1`，并带随机账号密码，本机其他程序借用不了。网址的域名在节点那一端解析。
- 环境关闭时 sing-box 随之退出。在 Windows 上，即使程序意外退出，sing-box 也会被系统结束。
- 检测多个节点时只启动一个 sing-box，同时检测。
- sing-box（1.14.8）和浏览器内核放在同一个文件夹里。

### 指纹设置

![指纹设置](docs/screenshots/fingerprint.png)

| 设置 | 选项 | 说明 |
| --- | --- | --- |
| 操作系统 | Windows / macOS / Linux | 决定 UA、平台、字体、语音、显卡候选等；切换后会重新生成指纹 |
| 分辨率 | 随机 / 指定 | 随机时按真实设备的分布抽取；有显示器时不会超过本机屏幕 |
| WebRTC | 替换为出口 IP / 禁用 / 真实 | 默认把网页能看到的 IP 地址替换成代理的出口 IP |
| 时区、语言、地理位置 | 基于 IP / 自定义 | 基于 IP 时使用 Camoufox 自带的离线 IP 地理库，三者互相一致 |
| Canvas | 自动 / 始终遮蔽 / 真实 | 见下方说明 |
| WebGL | 自动 / 指定显卡 / 禁用 | 只能选择 Camoufox 真实采集过的显卡，参数按该显卡的记录填写 |
| CPU 核心数 | 本机真实 / 绑定 CPU | 网页能通过并行计算测出真实核心数；绑定 CPU 会把浏览器限制在指纹声明的核心数上（Linux / Windows） |

**Canvas 与 WebGL**：画面是本机显卡真实画出来的，不可能伪造成另一块显卡的结果。所以「自动」的策略是：

- 指纹的系统与本机相同、并且声明的就是本机显卡时，输出真实画面，与声明一致；
- 否则（例如在 Linux 上伪装成 Windows），遮蔽 Canvas 读取（返回随机数据，等同 Firefox 的「抵抗指纹」模式），避免「声明 A 卡、画出 B 卡」的矛盾。

注意：同一台电脑上、系统与本机相同的多个环境，Canvas 结果是一样的（同一块显卡画的）。如果需要它们互不相同，请选择「始终遮蔽」。

## 自动化（本地 API）

返回格式是 `{"code": 0, "msg": "success", "data": {...}}`，`code` 不为 0 表示失败。完整接口文档在 <http://127.0.0.1:50326/docs>。

```python
import requests
from playwright.sync_api import sync_playwright

API = "http://127.0.0.1:50326"
r = requests.get(f"{API}/api/v1/browser/start", params={"user_id": "环境ID"}).json()
ws = r["data"]["ws"]["playwright"]

with sync_playwright() as p:
    browser = p.firefox.connect(ws)        # Camoufox 是 Firefox 内核
    context = browser.contexts[0]          # 这个环境的持久化上下文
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

在「设置」里填了 API Key 后，请求需要带 `X-API-Key` 头（或 `?api_key=` 参数）。

Camoufox 不支持 Chrome DevTools 协议，所以 Puppeteer、Selenium 的 CDP 连接方式用不了，请用 Playwright（Python、Node.js、Java、.NET 都可以）。

## 从源码运行

需要 Python 3.10 或更新版本。

```bash
git clone https://github.com/a765616527/fingerbrowser.git
cd fingerbrowser

./start.sh          # Linux / macOS，在浏览器里打开管理界面
start.bat           # Windows（双击也可以）

# 桌面窗口（开发模式，使用项目里的 .venv）
cd desktop && npm install && npx electron .
```

不带桌面外壳运行时，启动后会自动在浏览器里打开管理界面 <http://127.0.0.1:50326/>，第一次同样会让你选择存放位置。

命令行参数（`python -m fbrowser`）：

| 参数 | 说明 |
| --- | --- |
| `--port 50326` | 监听端口 |
| `--host 127.0.0.1` | 监听地址。改成 `0.0.0.0` 可以从局域网访问，但必须先在「设置」里配置 API Key |
| `--data-dir DIR` | 环境数据文件夹（不填则用首次设置时选的位置） |
| `--kernel-dir DIR` | 浏览器内核文件夹（同上） |
| `--no-open` | 启动后不自动打开浏览器 |
| `fetch` | `python -m fbrowser fetch`：下载或更新 Camoufox 内核 |

在 Linux 服务器上没有图形桌面时，「正常窗口」会自动改用虚拟显示器（需要安装 Xvfb）。

## 构建 Windows 程序

在 Windows 上（需要 Python 3.12 和 Node.js 18+）双击 `build-win.bat`，产物在 `desktop\dist\`：安装版 exe 和便携版 zip。安装版可以选择安装目录，电脑有 D 盘时默认装到 `D:\FingerBrowser`。

在 Linux / macOS 上也能交叉构建便携版（安装版的卸载程序需要 wine，不装 wine 时只能出 zip）：

```bash
cd web && npm install && npm run build && cd ..
.venv/bin/python desktop/scripts/build_runtime.py --target win-x64   # 下载 Windows 版 Python 和依赖
cd desktop && npm install && npx electron-builder --win zip --x64
```

## 常见问题

**内核下载很慢或失败**：内核从 GitHub 下载，网络不好时会很慢。失败后在界面顶部点「重新下载」即可，已经选好的位置不变。

**打不开环境，提示「代理检测失败」**：说明通过这个代理查不到出口 IP，可能是代理或节点不可用。为了不暴露真实 IP，这种情况下不会打开环境。可以先在「代理」页检测一下。

**机场订阅导入失败**：先确认订阅链接在浏览器里能打开。程序下载订阅时是直连的，如果你的网络打不开机场的订阅域名，需要先解决访问问题。也可以换一个 User-Agent 试试。

**杀毒软件报毒**：程序没有代码签名，并且自带 Python 运行环境，个别杀毒软件可能误报。介意的话可以按上面的步骤从源码自己构建。

**数据怎么备份或迁移到另一台电脑**：关闭程序后，把「环境数据」文件夹整个复制过去，在新电脑上首次设置时选择这个文件夹即可。

**能不能伪装成 Chrome**：不能。Camoufox 是 Firefox 内核，伪装成 Chrome 会因为 UA 和引擎特征对不上而被识破。必须用 Chrome 指纹的网站不适合本工具。

## 已知限制

- 只有 Firefox 内核，见上一节。
- 节点通过 HTTP 代理交给浏览器，只转发 TCP：网页的 WebRTC、QUIC 等 UDP 流量不走节点（WebRTC 默认会替换成出口 IP）。
- 环境运行中修改设置，需要关闭后重新打开才生效。
- macOS 上关闭最后一个窗口不会退出浏览器（系统行为），需要按 ⌘Q 或在管理界面点「关闭」。

## 开发

```bash
# 后端
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest

# 前端（构建产物输出到 fbrowser/static，由后端直接提供）
cd web
npm install
npm run dev      # 开发服务器，/api 转发到 127.0.0.1:50326
npm run build
```

### 工作原理

```
管理界面 (Vue + Element Plus)  ──HTTP──▶  FastAPI 服务 (fbrowser)
                                            │  SQLite：环境 / 代理 / 订阅 / 分组
                                            │  按环境生成 Camoufox 启动参数（固定指纹 + 出口 IP 地理信息）
                                            ▼
                                  每个运行中的环境一个 Node 进程 (launcher.js)
                                  Playwright launchServer + 持久化用户目录
                                            │  ws://127.0.0.1:xxxx/<随机路径>  ◀── 自动化客户端
                                            ▼
                                       Camoufox 浏览器 ──▶ 代理 / 本机 sing-box ──▶ 节点
```

- 指纹在创建环境时由 Camoufox 的指纹生成器抽取并保存；启动时原样传入，Camoufox 用它的哈希作为种子决定字体、语音、显卡等，所以每次启动身份一致。
- 浏览器以 Playwright 浏览器服务的方式运行在环境自己的数据目录上：手动使用时就是普通的 Firefox 窗口，自动化脚本随时可以连接和断开，不影响浏览器。
- 带账号密码的 SOCKS5 代理先在本机起一个无需认证的 SOCKS5 中转（只监听 127.0.0.1），由它向上游认证。
- 机场节点由每个环境自己的 sing-box 进程转成本机 HTTP 代理。
- 桌面版由 Electron 启动自带的 Python 后台（`resources/python`），界面就是后台提供的同一个网页。Electron 退出时让后台先关闭所有浏览器；Electron 意外崩溃时，后台发现后也会自行清理退出。

环境数据文件夹里有 `data.db`（数据库）、`profiles/<环境ID>/`（各环境的 Firefox 配置目录）、`logs/<环境ID>.log`（启动日志）。内核文件夹就是 Camoufox 的安装目录（`browsers/`、`geoip/`），外加 `sing-box/`。

### 目录结构

```
fbrowser/
  __main__.py      命令行入口
  api.py           HTTP 接口（界面用的 REST + /api/v1 本地 API）
  manager.py       启动 / 跟踪 / 关闭浏览器进程
  launcher.js      每个环境的 Node 启动器（Playwright launchServer）
  fingerprint.py   指纹生成，环境设置 → Camoufox 启动参数
  proxyutil.py     代理解析、检测、出口 IP 定位、SOCKS5 中转
  nodes.py         机场订阅下载，节点链接 / Clash / sing-box 格式解析
  singbox.py       sing-box 下载、进程管理（节点 → 本机 HTTP 代理）、节点检测
  cookies.py       Cookie 导入导出
  store.py         SQLite 存储
  paths.py         数据文件夹、内核文件夹、位置记录
  system.py        文件夹检查、内核下载（带进度）、数据迁移
  static/          前端构建产物
web/               前端源码（Vue 3 + Element Plus）
desktop/           Electron 桌面外壳
  main.js          窗口、托盘、关闭流程
  backend.js       启动 / 停止 Python 后台
  preload.js       给界面用的桌面能力（窗口按钮、选择文件夹……）
  scripts/build_runtime.py   打包用的 Windows Python 运行时
build-win.bat      在 Windows 上一键构建
tests/             单元测试
```

欢迎提 Issue 和 Pull Request。

## 致谢

- [Camoufox](https://github.com/daijro/camoufox)：指纹浏览器内核
- [sing-box](https://github.com/SagerNet/sing-box)：节点连接
- [Playwright](https://playwright.dev/)、[Electron](https://www.electronjs.org/)、[FastAPI](https://fastapi.tiangolo.com/)、[Vue](https://vuejs.org/)、[Element Plus](https://element-plus.org/)

## 免责声明

本项目用于隐私保护、多账号管理、网页测试和研究。请遵守你所在地区的法律法规和各网站的服务条款，使用本软件产生的后果由使用者自行承担。

## 许可证

本项目代码采用 [MIT 许可证](LICENSE)。

Camoufox 浏览器（MPL-2.0）和 sing-box（GPL-3.0）不包含在本仓库和安装包里，程序首次运行时从它们的官方发布页下载，分别遵循各自的许可证。
