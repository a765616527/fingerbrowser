<script setup>
import { ref, reactive, computed, onMounted, onActivated } from 'vue'
import { ElMessage } from 'element-plus'
import { api, apiKey, copyText } from '../api'
import { shared, loadMeta, loadSystem, desktop, restartApp } from '../store'
import PathField from '../components/PathField.vue'

const form = reactive({ launch_mode: 'headful', api_key: '', launch_timeout: 90 })
const saving = ref(false)
const base = computed(() => location.origin)

onMounted(async () => {
  Object.assign(form, await api.get('/api/settings'))
  if (!shared.meta) loadMeta()
})
onActivated(() => loadSystem())

const sys = computed(() => shared.system || {})
const sbJob = computed(() => sys.value.singbox_job || {})
const sbPct = computed(() => (sbJob.value.total ? Math.floor((sbJob.value.downloaded / sbJob.value.total) * 100) : null))
let sbTimer = null

async function installSingbox() {
  await api.post('/api/system/singbox/install')
  await loadSystem()
  clearInterval(sbTimer)
  sbTimer = setInterval(async () => {
    await loadSystem()
    if (sbJob.value.state !== 'running') {
      clearInterval(sbTimer)
      if (sbJob.value.state === 'done') ElMessage.success('sing-box 已就绪')
    }
  }, 1000)
}
const loc = reactive({ visible: false, data_dir: '', kernel_dir: '', move: true, busy: false, error: '' })
const locChecks = reactive({ data: null, kernel: null })
const dataChanged = computed(() => loc.data_dir.trim() && loc.data_dir.trim() !== sys.value.data_dir)
const kernelChanged = computed(() => loc.kernel_dir.trim() && loc.kernel_dir.trim() !== sys.value.kernel_dir)
const locOk = computed(() => (dataChanged.value || kernelChanged.value)
  && (!dataChanged.value || locChecks.data?.ok) && (!kernelChanged.value || locChecks.kernel?.ok))

function openLoc() {
  Object.assign(loc, { visible: true, data_dir: sys.value.data_dir, kernel_dir: sys.value.kernel_dir, move: true, error: '' })
}
async function applyLoc() {
  loc.busy = true
  loc.error = ''
  try {
    await api.post('/api/system/locations', { data_dir: loc.data_dir.trim(), kernel_dir: loc.kernel_dir.trim(), move: loc.move }, { quiet: true })
    loc.visible = false
    await loadSystem()
  } catch (e) {
    loc.error = e.message
  } finally {
    loc.busy = false
  }
}
function reveal(path) { desktop?.openPath(path) }

function genKey() {
  const bytes = crypto.getRandomValues(new Uint8Array(18))
  form.api_key = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

async function save() {
  saving.value = true
  try {
    Object.assign(form, await api.put('/api/settings', form))
    apiKey.set(form.api_key)
    ElMessage.success('设置已保存')
  } finally {
    saving.value = false
  }
}

const keyHeader = computed(() => (form.api_key ? `, headers={"X-API-Key": "${form.api_key}"}` : ''))
const pyExample = computed(() => `import requests
from playwright.sync_api import sync_playwright

API = "${base.value}"
USER_ID = "环境ID"   # 在环境列表「复制环境 ID」

# 1. 打开环境，拿到 Playwright 连接地址
r = requests.get(f"{API}/api/v1/browser/start", params={"user_id": USER_ID}${keyHeader.value}).json()
ws = r["data"]["ws"]["playwright"]

# 2. 用 Playwright 连接（Camoufox 基于 Firefox，用 firefox.connect）
with sync_playwright() as p:
    browser = p.firefox.connect(ws)
    context = browser.contexts[0]          # 该环境的持久化上下文（含 Cookie / 登录状态）
    page = context.pages[0] if context.pages else context.new_page()
    page.goto("https://www.example.com")
    print(page.title())
    browser.close()                        # 仅断开连接，浏览器继续运行

# 3. 用完后关闭环境
requests.get(f"{API}/api/v1/browser/stop", params={"user_id": USER_ID}${keyHeader.value})`)

const jsExample = computed(() => `const { firefox } = require('playwright');

const API = '${base.value}';
const res = await fetch(\`\${API}/api/v1/browser/start?user_id=环境ID\`${form.api_key ? `, { headers: { 'X-API-Key': '${form.api_key}' } }` : ''});
const { data } = await res.json();
const browser = await firefox.connect(data.ws.playwright);
const context = browser.contexts()[0];
const page = context.pages()[0] ?? await context.newPage();
await page.goto('https://www.example.com');`)

const endpoints = [
  ['GET', '/api/v1/browser/start?user_id=&headless=0&open_urls=', '打开环境，返回 data.ws.playwright'],
  ['GET', '/api/v1/browser/stop?user_id=', '关闭环境'],
  ['GET', '/api/v1/browser/active?user_id=', '查询环境运行状态'],
  ['GET', '/api/v1/browser/local-active', '列出所有运行中的环境'],
  ['GET', '/api/v1/user/list?group_id=&page=1&page_size=50', '环境列表'],
  ['POST', '/api/v1/user/create', '创建环境（name, group_id, remark, fingerprint_config, user_proxy_config, cookie）'],
  ['POST', '/api/v1/user/delete', '删除环境 {"user_ids": [...]}'],
  ['GET', '/api/v1/group/list', '分组列表'],
  ['POST', '/api/v1/group/create', '创建分组 {"group_name": "..."}'],
  ['GET', '/status', '服务状态'],
]
</script>

<template>
  <div class="page">
    <div class="page-head">
      <h2 class="page-title">设置</h2>
    </div>
    <div class="page-scroll">
      <div class="wrap">
        <section class="block">
          <div class="block-head">
            <h3>打开方式</h3>
            <p>环境以什么形式运行。</p>
          </div>
          <el-form label-position="top" class="form">
            <el-form-item label="浏览器窗口">
              <el-radio-group v-model="form.launch_mode">
                <el-radio value="headful">正常窗口</el-radio>
                <el-radio value="headless">无界面（headless）</el-radio>
                <el-radio value="virtual" :disabled="shared.meta && shared.meta.platform !== 'linux'">虚拟显示器（仅 Linux）</el-radio>
              </el-radio-group>
              <div class="hint">
                正常窗口适合手动操作。无界面模式不显示窗口，适合脚本批量运行，但更容易被网站识别。虚拟显示器用于没有桌面的 Linux 服务器。
                <template v-if="shared.meta && !shared.meta.has_display">当前系统没有图形桌面，「正常窗口」会自动改用{{ shared.meta.platform === 'linux' ? '虚拟显示器' : '无界面模式' }}。</template>
              </div>
            </el-form-item>
            <el-form-item label="启动超时">
              <el-input-number v-model="form.launch_timeout" :min="10" :max="600" controls-position="right" style="width: 140px" />
              <span class="unit">秒</span>
            </el-form-item>
            <el-form-item label="API Key">
              <div class="key-row">
                <el-input v-model="form.api_key" placeholder="留空则本机调用不需要密钥" class="mono-input" clearable />
                <el-button @click="genKey">随机生成</el-button>
              </div>
              <div class="hint">设置后，调用 /api/v1 时要在请求头带上 <span class="mono">X-API-Key</span>。如果要让局域网里的其他电脑调用，必须设置。</div>
            </el-form-item>
            <el-button type="primary" :loading="saving" @click="save">保存</el-button>
          </el-form>
        </section>

        <section class="block">
          <div class="block-head">
            <h3>存放位置</h3>
            <p>环境数据和浏览器内核所在的文件夹。</p>
          </div>
          <div>
            <div class="loc">
              <div class="loc-label">环境数据</div>
              <div class="loc-path mono">{{ sys.data_dir }}</div>
              <el-button v-if="desktop" link type="primary" @click="reveal(sys.data_dir)">打开</el-button>
            </div>
            <div class="loc">
              <div class="loc-label">浏览器内核</div>
              <div class="loc-path mono">{{ sys.kernel_dir }}</div>
              <el-button v-if="desktop" link type="primary" @click="reveal(sys.kernel_dir)">打开</el-button>
            </div>
            <div class="loc" v-if="sys.kernel">
              <div class="loc-label">内核版本</div>
              <div class="loc-path">{{ sys.kernel.installed ? `Camoufox ${sys.kernel.version || ''}` : '未安装' }}</div>
            </div>
            <div class="loc" v-if="sys.kernel?.singbox">
              <div class="loc-label">sing-box</div>
              <div class="loc-path">
                <template v-if="sbJob.state === 'running'">正在下载{{ sbPct != null ? `，${sbPct}%` : '' }}</template>
                <template v-else-if="sys.kernel.singbox.installed">{{ sys.kernel.singbox.version }}<span class="muted">，用于连接机场节点</span></template>
                <template v-else>
                  未安装<span class="muted">，使用机场节点时会自动下载</span>
                  <div v-if="sbJob.state === 'error'" class="loc-err">{{ sbJob.error }}</div>
                </template>
              </div>
              <el-button v-if="!sys.kernel.singbox.installed && sbJob.state !== 'running'" link type="primary" @click="installSingbox">下载</el-button>
            </div>
            <el-button style="margin-top: 14px" @click="openLoc">更改位置</el-button>
          </div>
        </section>

        <section class="block">
          <div class="block-head">
            <h3>本地 API</h3>
            <p>用脚本打开环境并控制浏览器，接口风格与 AdsPower 类似。</p>
          </div>
          <div>
            <div class="base">接口地址 <span class="mono">{{ base }}</span>
              <el-button link type="primary" @click="copyText(base)">复制</el-button>
            </div>
            <table class="endpoints">
              <tr v-for="e in endpoints" :key="e[1]">
                <td class="m"><span :class="['method', e[0].toLowerCase()]">{{ e[0] }}</span></td>
                <td class="mono p">{{ e[1] }}</td>
                <td class="d">{{ e[2] }}</td>
              </tr>
            </table>
            <div class="hint">返回格式为 <span class="mono">{"code": 0, "msg": "success", "data": {...}}</span>，code 不为 0 表示失败。完整文档见 <a :href="base + '/docs'" target="_blank">{{ base }}/docs</a></div>

            <div class="section-title">Python 示例
              <el-button size="small" link type="primary" @click="copyText(pyExample)">复制代码</el-button>
            </div>
            <pre class="code">{{ pyExample }}</pre>
            <div class="section-title">Node.js 示例
              <el-button size="small" link type="primary" @click="copyText(jsExample)">复制代码</el-button>
            </div>
            <pre class="code">{{ jsExample }}</pre>
            <div class="hint">Camoufox 是 Firefox 内核，不支持 Puppeteer 和 Selenium 的 CDP 连接方式，请用 Playwright 的 <span class="mono">firefox.connect()</span>。</div>
          </div>
        </section>

        <section class="block" v-if="shared.meta">
          <div class="block-head">
            <h3>关于</h3>
          </div>
          <div class="kv">
            <div class="k">FingerBrowser</div><div class="v">{{ shared.meta.version }}</div>
            <div class="k">Camoufox</div><div class="v">{{ shared.meta.camoufox }}，浏览器 Firefox {{ shared.meta.firefox }}</div>
            <div class="k">系统</div><div class="v">{{ shared.meta.platform }}{{ shared.meta.has_display ? '' : '（无图形桌面）' }}</div>
          </div>
        </section>
      </div>
    </div>

    <el-dialog v-model="loc.visible" title="更改存放位置" width="560px" :close-on-click-modal="!loc.busy">
      <div class="loc-form">
        <label>环境数据</label>
        <PathField v-model="loc.data_dir" kind="data" :skip-check="!dataChanged" @checked="(r) => (locChecks.data = r)" />
        <label>浏览器内核</label>
        <PathField v-model="loc.kernel_dir" kind="kernel" :skip-check="!kernelChanged" @checked="(r) => (locChecks.kernel = r)" />
        <el-checkbox v-model="loc.move">把现有数据移动到新位置</el-checkbox>
        <div class="hint" style="margin-top: 0">
          {{ loc.move ? '移动期间请不要关闭软件。跨磁盘移动内核（约 2.5 GB）需要几分钟。' : '不移动时，新位置从空白开始：环境列表为空，内核需要重新下载。旧文件夹保持原样。' }}
          完成后软件会重新启动，运行中的环境会被关闭。
        </div>
        <div v-if="loc.error" class="loc-err">{{ loc.error }}</div>
      </div>
      <template #footer>
        <el-button @click="loc.visible = false">取消</el-button>
        <el-button type="primary" :disabled="!locOk" :loading="loc.busy" @click="applyLoc">{{ loc.move ? '移动并重启' : '更改并重启' }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.wrap { max-width: 980px; }
.form { max-width: 560px; }
.unit { margin-left: 8px; color: var(--slate); }
.key-row { display: flex; gap: 8px; width: 100%; }
.mono-input :deep(input) { font-family: var(--font-mono); font-size: 12.5px; }
.loc { display: grid; grid-template-columns: 88px minmax(0, 1fr) auto; gap: 12px; align-items: baseline; padding: 6px 0; }
.loc-label { color: var(--slate); }
.loc-path { word-break: break-all; font-size: 12.5px; }
.base { margin-bottom: 10px; }
.base .mono { margin-left: 8px; font-size: 12.5px; }
.endpoints { border-collapse: collapse; width: 100%; margin-bottom: 8px; font-size: 12.5px; }
.endpoints td { padding: 7px 10px 7px 0; border-top: 1px solid var(--rule); vertical-align: top; }
.endpoints tr:first-child td { border-top: 0; }
.endpoints .m { width: 52px; }
.endpoints .p { word-break: break-all; }
.endpoints .d { color: var(--slate); width: 38%; }
.method { font-family: var(--font-mono); font-size: 11px; font-weight: 500; padding: 1px 6px; border-radius: 4px; }
.method.get { background: var(--live-tint); color: #07655d; }
.method.post { background: #f8eddf; color: #8a4a12; }
.loc-form { display: flex; flex-direction: column; gap: 6px; }
.loc-form label { font-weight: 500; margin-top: 6px; }
.loc-form .el-checkbox { margin-top: 10px; }
.loc-err { color: var(--danger); background: #faecec; border-radius: 8px; padding: 8px 12px; margin-top: 8px; }
@media (max-width: 900px) { :deep(.block) { grid-template-columns: 1fr; gap: 10px; } }
</style>
