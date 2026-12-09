<script setup>
import { ref, reactive, computed } from 'vue'
import { ElMessage } from 'element-plus'
import { api, flag, OS_LABEL, proxyLabel } from '../api'
import { shared, loadGroups, loadProxies, loadSubscriptions, loadMeta } from '../store'
import ProxyForm from './ProxyForm.vue'

const emit = defineEmits(['saved'])

const visible = ref(false)
const saving = ref(false)
const regenerating = ref(false)
const tab = ref('basic')
const editId = ref(null)
const detail = ref(null) // existing profile (edit mode)

const DEFAULT_SETTINGS = () => ({
  os: 'windows', screen: 'auto', window: 'auto', webrtc: 'proxy',
  timezone_mode: 'auto', timezone: '', locale_mode: 'auto', locale: '',
  geo_mode: 'auto', latitude: null, longitude: null, accuracy: null,
  canvas: 'auto', webgl_mode: 'auto', webgl_vendor: '', webgl_renderer: '',
  cpu_mode: 'real', block_images: false, disable_coop: false, restore_session: false,
  enable_cache: true, humanize: false, start_urls: [], args: [], prefs: {},
})

const form = reactive({
  name: '', group_id: null, remark: '', tags: [],
  proxy: { mode: 'none', proxy_id: null, type: 'http', host: '', port: null, username: '', password: '', outbound: null },
  settings: DEFAULT_SETTINGS(),
  fingerprint: null,
  cookies: '',
  count: 1,
  proxy_lines: '',
})
const summary = ref({})
const text = reactive({ start_urls: '', args: '', prefs: '', locales: [] })
const sizeMode = reactive({ screen: 'auto', window: 'auto', windowCustom: '' })

const isEdit = computed(() => !!editId.value)
const catalog = computed(() => shared.meta?.catalog || { screens: [], locales: [], timezones: [], webgl: {} })
const gpus = computed(() => catalog.value.webgl?.[form.settings.os] || [])
const gpuVendors = computed(() => [...new Set(gpus.value.map((g) => g[0]))])
const gpuRenderers = computed(() => gpus.value.filter((g) => g[0] === form.settings.webgl_vendor).map((g) => g[1]))

async function open(id = null) {
  tab.value = 'basic'
  editId.value = id
  detail.value = null
  if (!shared.meta) await loadMeta().catch(() => {})
  loadGroups(); loadProxies(); loadSubscriptions()
  if (id) {
    const p = await api.get(`/api/profiles/${id}`)
    detail.value = p
    Object.assign(form, {
      name: p.name, group_id: p.group_id, remark: p.remark, tags: [...p.tags],
      proxy: { mode: 'none', proxy_id: null, type: 'http', host: '', port: null, username: '', password: '', outbound: null, ...p.proxy },
      settings: { ...DEFAULT_SETTINGS(), ...p.settings },
      fingerprint: p.fingerprint, cookies: '', count: 1, proxy_lines: '',
    })
    summary.value = p.summary
  } else {
    Object.assign(form, {
      name: '', group_id: null, remark: '', tags: [],
      proxy: { mode: 'none', proxy_id: null, type: 'http', host: '', port: null, username: '', password: '', outbound: null },
      settings: DEFAULT_SETTINGS(), fingerprint: null, cookies: '', count: 1, proxy_lines: '',
    })
    summary.value = {}
    regenerate()
  }
  text.start_urls = form.settings.start_urls.join('\n')
  text.args = form.settings.args.join('\n')
  text.prefs = Object.keys(form.settings.prefs || {}).length ? JSON.stringify(form.settings.prefs, null, 2) : ''
  text.locales = form.settings.locale ? form.settings.locale.split(',').map((s) => s.trim()).filter(Boolean) : []
  sizeMode.screen = form.settings.screen
  sizeMode.window = form.settings.window === 'auto' ? 'auto' : 'custom'
  sizeMode.windowCustom = form.settings.window === 'auto' ? '' : form.settings.window
  visible.value = true
}

async function regenerate() {
  regenerating.value = true
  try {
    const res = await api.post('/api/fingerprint/preview', {
      os: form.settings.os, screen: form.settings.screen, window: form.settings.window,
    })
    form.fingerprint = res.fingerprint
    summary.value = res.summary
  } finally {
    regenerating.value = false
  }
}

function onOsChange() {
  form.settings.webgl_vendor = ''
  form.settings.webgl_renderer = ''
  if (form.settings.webgl_mode === 'custom') form.settings.webgl_mode = 'auto'
  regenerate()
}
function onScreenChange(v) { form.settings.screen = v; regenerate() }
function onWindowChange() {
  if (sizeMode.window === 'auto') form.settings.window = 'auto'
  else if (/^\d{3,5}x\d{3,5}$/.test(sizeMode.windowCustom.trim())) form.settings.window = sizeMode.windowCustom.trim()
  else return
  regenerate()
}

function collect() {
  const s = form.settings
  s.start_urls = text.start_urls.split('\n').map((x) => x.trim()).filter(Boolean)
  s.args = text.args.split('\n').map((x) => x.trim()).filter(Boolean)
  if (text.prefs.trim()) {
    try {
      s.prefs = JSON.parse(text.prefs)
    } catch (e) {
      tab.value = 'advanced'
      throw new Error('Firefox 首选项不是合法的 JSON：' + e.message)
    }
  } else s.prefs = {}
  s.locale = text.locales.join(',')
  if (s.locale_mode === 'custom' && !s.locale) { tab.value = 'fingerprint'; throw new Error('请选择至少一个语言') }
  if (s.timezone_mode === 'custom' && !s.timezone) { tab.value = 'fingerprint'; throw new Error('请选择时区') }
  if (s.geo_mode === 'custom' && (s.latitude == null || s.longitude == null)) { tab.value = 'fingerprint'; throw new Error('请填写经纬度') }
  if (s.webgl_mode === 'custom' && (!s.webgl_vendor || !s.webgl_renderer)) { tab.value = 'fingerprint'; throw new Error('请选择 WebGL 厂商和渲染器') }
  const p = form.proxy
  if (p.mode === 'saved' && !p.proxy_id) { tab.value = 'proxy'; throw new Error('请选择一个代理') }
  if (p.mode === 'custom' && (!p.host || !p.port)) { tab.value = 'proxy'; throw new Error('请填写代理主机和端口') }
}

async function save() {
  try { collect() } catch (e) { return ElMessage.error(e.message) }
  saving.value = true
  try {
    const body = {
      name: form.name, group_id: form.group_id ?? null, remark: form.remark, tags: form.tags,
      proxy: form.proxy, settings: form.settings, fingerprint: form.fingerprint,
    }
    if (form.cookies.trim()) body.cookies = form.cookies
    if (isEdit.value) {
      const res = await api.put(`/api/profiles/${editId.value}`, body)
      ElMessage.success(res.restart_required ? '已保存，重新打开环境后生效' : '已保存')
    } else {
      const res = await api.post('/api/profiles', { ...body, count: form.count, proxy_lines: form.proxy_lines })
      ElMessage.success(`已创建 ${res.length} 个环境`)
    }
    visible.value = false
    emit('saved')
    loadGroups()
  } finally {
    saving.value = false
  }
}

const newGroup = ref('')
async function addGroup() {
  const name = newGroup.value.trim()
  if (!name) return
  const g = await api.post('/api/groups', { name })
  await loadGroups()
  form.group_id = g.id
  newGroup.value = ''
}

const last = computed(() => detail.value?.last_config)

// Saved proxies grouped by where they came from, filtered by what was typed.
const proxyQuery = ref('')
const proxyGroups = computed(() => {
  const q = proxyQuery.value.trim().toLowerCase()
  const hit = (p) => !q || [p.name, p.host, proxyLabel(p.type), p.check?.ip].some((v) => String(v || '').toLowerCase().includes(q))
  const groups = [{ key: 'manual', label: '手动添加', items: shared.proxies.filter((p) => !p.subscription_id && hit(p)) }]
  for (const s of shared.subscriptions) {
    groups.push({ key: `s${s.id}`, label: s.name || '未命名订阅', items: shared.proxies.filter((p) => p.subscription_id === s.id && hit(p)) })
  }
  return groups.filter((g) => g.items.length)
})
defineExpose({ open })
</script>

<template>
  <el-drawer v-model="visible" :title="isEdit ? `编辑环境 · ${form.name}` : '新建环境'" size="760px" :close-on-click-modal="false" destroy-on-close>
    <el-tabs v-model="tab" class="editor-tabs">
      <!-- ============================== basic -->
      <el-tab-pane label="基本信息" name="basic">
        <el-form label-width="96px" label-position="left">
          <el-form-item label="名称">
            <el-input v-model="form.name" placeholder="留空自动命名" maxlength="60" />
          </el-form-item>
          <el-form-item v-if="!isEdit" label="创建数量">
            <el-input-number v-model="form.count" :min="1" :max="500" />
            <span class="hint" style="margin-left: 10px">批量创建时每个环境都会生成独立的随机指纹</span>
          </el-form-item>
          <el-form-item label="分组">
            <div style="display: flex; gap: 8px; width: 100%">
              <el-select v-model="form.group_id" placeholder="未分组" clearable style="flex: 1">
                <el-option v-for="g in shared.groups" :key="g.id" :value="g.id" :label="g.name" />
              </el-select>
              <el-input v-model="newGroup" placeholder="新分组名" style="width: 140px" @keyup.enter="addGroup" />
              <el-button @click="addGroup" :disabled="!newGroup.trim()">新建</el-button>
            </div>
          </el-form-item>
          <el-form-item label="标签">
            <el-select v-model="form.tags" multiple filterable allow-create default-first-option placeholder="输入后回车添加" style="width: 100%" />
          </el-form-item>
          <el-form-item label="备注">
            <el-input v-model="form.remark" type="textarea" :rows="2" placeholder="账号、用途等" />
          </el-form-item>
          <el-form-item label="启动网址">
            <el-input v-model="text.start_urls" type="textarea" :rows="3" placeholder="每行一个，打开环境时自动打开；留空则打开空白页" />
          </el-form-item>
          <el-form-item label="Cookie">
            <el-input v-model="form.cookies" type="textarea" :rows="4" class="mono"
                      :placeholder="isEdit ? '可选：粘贴要追加导入的 Cookie（JSON 或 Netscape cookies.txt 格式）' : '可选：粘贴 Cookie（JSON 数组，或 Netscape cookies.txt 格式），首次打开时自动导入'" />
          </el-form-item>
        </el-form>
      </el-tab-pane>

      <!-- ============================== proxy -->
      <el-tab-pane label="代理" name="proxy">
        <el-form label-width="96px" label-position="left">
          <el-form-item label="代理方式">
            <el-radio-group v-model="form.proxy.mode">
              <el-radio-button value="none">不使用代理</el-radio-button>
              <el-radio-button value="saved">从代理列表选择</el-radio-button>
              <el-radio-button value="custom">自定义</el-radio-button>
            </el-radio-group>
          </el-form-item>
          <el-form-item v-if="form.proxy.mode === 'saved'" label="选择代理">
            <el-select v-model="form.proxy.proxy_id" filterable placeholder="搜索名称、地址或协议" style="width: 100%"
                       :filter-method="(q) => (proxyQuery = q)" @visible-change="(v) => v || (proxyQuery = '')">
              <el-option-group v-for="g in proxyGroups" :key="g.key" :label="g.label">
                <el-option v-for="p in g.items" :key="p.id" :value="p.id" :label="p.name || `${p.host}:${p.port}`">
                  <div class="popt">
                    <span class="ptype">{{ proxyLabel(p.type) }}</span>
                    <span class="ellipsis">{{ p.name || `${p.host}:${p.port}` }}</span>
                    <span v-if="p.check?.ok" class="popt-ip muted small">{{ flag(p.check.country_code) }} {{ p.check.ip }}</span>
                    <span v-else-if="p.check" class="popt-ip small bad">不可用</span>
                  </div>
                </el-option>
              </el-option-group>
            </el-select>
          </el-form-item>
          <ProxyForm v-if="form.proxy.mode === 'custom'" v-model="form.proxy" />
          <template v-if="!isEdit && form.count > 1">
            <el-form-item label="批量代理">
              <el-input v-model="form.proxy_lines" type="textarea" :rows="5" class="mono"
                        placeholder="可选：每行一个代理或节点链接，批量创建的环境依次轮流使用&#10;host:port:user:pass&#10;socks5://user:pass@host:port&#10;vmess://…  trojan://…  hy2://…" />
              <div class="hint">填写后将覆盖上面的代理设置；没写协议的行按 {{ ['http', 'https', 'socks5'].includes(form.proxy.type) ? form.proxy.type.toUpperCase() : 'HTTP' }} 代理处理。</div>
            </el-form-item>
          </template>
          <el-alert type="info" :closable="false" show-icon style="margin-top: 8px"
                    title="打开环境时会先通过代理查询出口 IP，并据此设置时区、语言、地理位置和 WebRTC（可在「指纹」页改为自定义）。代理不通时环境不会启动，以免暴露真实 IP。" />
        </el-form>
      </el-tab-pane>

      <!-- ============================== fingerprint -->
      <el-tab-pane label="指纹" name="fingerprint">
        <div class="fp-card">
          <div class="fp-head">
            <span>指纹概览</span>
            <el-button size="small" icon="Refresh" :loading="regenerating" @click="regenerate">随机生成新指纹</el-button>
          </div>
          <div class="kv" v-if="summary.user_agent">
            <div class="k">User-Agent</div><div class="v mono">{{ summary.user_agent }}</div>
            <div class="k">平台</div><div class="v">{{ summary.platform }} <span class="muted" v-if="summary.oscpu">· {{ summary.oscpu }}</span></div>
            <div class="k">屏幕 / 窗口</div><div class="v">{{ summary.screen }} / {{ summary.window }} <span class="muted">· DPR {{ summary.device_pixel_ratio }} · {{ summary.color_depth }} 位色</span></div>
          </div>
          <div v-else class="muted small">生成中…</div>
          <div class="hint" v-if="isEdit">指纹在创建时生成并固定保存，每次打开都完全一致。重新生成会让网站将其识别为一台新设备。</div>
        </div>

        <el-form label-width="104px" label-position="left">
          <div class="section-title">设备</div>
          <el-form-item label="操作系统">
            <el-radio-group v-model="form.settings.os" @change="onOsChange">
              <el-radio-button v-for="o in ['windows', 'macos', 'linux']" :key="o" :value="o">{{ OS_LABEL[o] }}</el-radio-button>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="屏幕分辨率">
            <el-select :model-value="form.settings.screen" style="width: 220px" @change="onScreenChange">
              <el-option value="auto" label="随机（真实设备分布）" />
              <el-option v-for="s in catalog.screens" :key="s" :value="s" :label="s" />
            </el-select>
          </el-form-item>
          <el-form-item label="窗口尺寸">
            <el-radio-group v-model="sizeMode.window" @change="onWindowChange">
              <el-radio value="auto">跟随指纹</el-radio>
              <el-radio value="custom">固定</el-radio>
            </el-radio-group>
            <el-input v-if="sizeMode.window === 'custom'" v-model="sizeMode.windowCustom" placeholder="如 1280x800" style="width: 140px; margin-left: 12px" @change="onWindowChange" />
          </el-form-item>
          <el-form-item label="CPU 核心数">
            <el-radio-group v-model="form.settings.cpu_mode">
              <el-radio value="real">本机真实核心数（推荐）</el-radio>
              <el-radio value="pin">使用指纹值并绑定 CPU</el-radio>
            </el-radio-group>
            <div class="hint">网页可以通过并行计算测出真实核心数。「绑定 CPU」会把浏览器限制在指纹声明的核心数上（Linux/Windows），使两者一致，但会占用性能。</div>
          </el-form-item>

          <div class="section-title">网络与地区</div>
          <el-form-item label="WebRTC">
            <el-radio-group v-model="form.settings.webrtc">
              <el-radio value="proxy">替换为出口 IP（推荐）</el-radio>
              <el-radio value="block">禁用</el-radio>
              <el-radio value="real">真实</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="时区">
            <el-radio-group v-model="form.settings.timezone_mode">
              <el-radio value="auto">基于 IP</el-radio>
              <el-radio value="custom">自定义</el-radio>
              <el-radio value="real">本机</el-radio>
            </el-radio-group>
            <el-select v-if="form.settings.timezone_mode === 'custom'" v-model="form.settings.timezone" filterable placeholder="选择时区" style="width: 240px; margin-left: 12px">
              <el-option v-for="tz in catalog.timezones" :key="tz" :value="tz" :label="tz" />
            </el-select>
          </el-form-item>
          <el-form-item label="语言">
            <el-radio-group v-model="form.settings.locale_mode">
              <el-radio value="auto">基于 IP</el-radio>
              <el-radio value="custom">自定义</el-radio>
            </el-radio-group>
            <el-select v-if="form.settings.locale_mode === 'custom'" v-model="text.locales" multiple filterable allow-create default-first-option
                       placeholder="按优先级选择，如 zh-CN、en-US" style="width: 320px; margin-left: 12px">
              <el-option v-for="l in catalog.locales" :key="l" :value="l" :label="l" />
            </el-select>
            <div class="hint">决定 navigator.language、Accept-Language、Intl 格式以及浏览器界面语言。</div>
          </el-form-item>
          <el-form-item label="地理位置">
            <el-radio-group v-model="form.settings.geo_mode">
              <el-radio value="auto">基于 IP</el-radio>
              <el-radio value="custom">自定义</el-radio>
              <el-radio value="block">禁止</el-radio>
            </el-radio-group>
            <div v-if="form.settings.geo_mode === 'custom'" style="display: flex; gap: 8px; margin-top: 8px; width: 100%">
              <el-input-number v-model="form.settings.latitude" :min="-90" :max="90" :precision="6" :step="0.01" placeholder="纬度" controls-position="right" />
              <el-input-number v-model="form.settings.longitude" :min="-180" :max="180" :precision="6" :step="0.01" placeholder="经度" controls-position="right" />
              <el-input-number v-model="form.settings.accuracy" :min="1" :max="100000" placeholder="精度(米)" controls-position="right" />
            </div>
          </el-form-item>

          <div class="section-title">渲染</div>
          <el-form-item label="Canvas">
            <el-radio-group v-model="form.settings.canvas">
              <el-radio value="auto">自动（推荐）</el-radio>
              <el-radio value="noise">始终遮蔽</el-radio>
              <el-radio value="real">真实</el-radio>
            </el-radio-group>
            <div class="hint">自动：指纹系统/显卡与本机一致时输出真实画面；不一致时遮蔽 Canvas 读取，避免画面与声明的设备矛盾。</div>
          </el-form-item>
          <el-form-item label="WebGL">
            <el-radio-group v-model="form.settings.webgl_mode">
              <el-radio value="auto">自动匹配</el-radio>
              <el-radio value="custom">指定显卡</el-radio>
              <el-radio value="block">禁用</el-radio>
            </el-radio-group>
            <div v-if="form.settings.webgl_mode === 'custom'" style="display: flex; gap: 8px; margin-top: 8px; width: 100%">
              <el-select v-model="form.settings.webgl_vendor" placeholder="厂商" style="width: 190px" @change="form.settings.webgl_renderer = ''">
                <el-option v-for="v in gpuVendors" :key="v" :value="v" :label="v" />
              </el-select>
              <el-select v-model="form.settings.webgl_renderer" placeholder="渲染器" filterable style="flex: 1">
                <el-option v-for="r in gpuRenderers" :key="r" :value="r" :label="r" />
              </el-select>
            </div>
            <div class="hint" v-if="form.settings.webgl_mode === 'custom'">只能选择 Camoufox 实际采集过的 {{ OS_LABEL[form.settings.os] }} 显卡，参数会按该显卡的真实记录填充。</div>
          </el-form-item>

          <div class="section-title">其他</div>
          <el-form-item label="浏览选项">
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 6px 24px">
              <el-checkbox v-model="form.settings.restore_session">恢复上次打开的标签页</el-checkbox>
              <el-checkbox v-model="form.settings.enable_cache">启用页面缓存</el-checkbox>
              <el-checkbox v-model="form.settings.block_images">禁止加载图片</el-checkbox>
              <el-checkbox v-model="form.settings.humanize">拟人化鼠标轨迹（自动化）</el-checkbox>
              <el-checkbox v-model="form.settings.disable_coop">关闭 COOP（便于点击跨域 iframe）</el-checkbox>
            </div>
          </el-form-item>
        </el-form>

        <template v-if="last">
          <div class="section-title">上次启动时的实际指纹</div>
          <div class="kv fp-last">
            <div class="k">出口 IP</div><div class="v">{{ flag(detail.last_geo?.country_code) }} {{ detail.last_ip || '—' }}</div>
            <div class="k">时区 / 语言</div><div class="v">{{ last.timezone || '本机' }} / {{ last.locale || '—' }}</div>
            <div class="k">地理位置</div><div class="v">{{ last.latitude != null ? `${last.latitude}, ${last.longitude}` : '未设置' }}</div>
            <div class="k">WebRTC</div><div class="v">{{ last.webrtc_blocked ? '已禁用' : (last.webrtc_ip || '真实') }}</div>
            <div class="k">CPU 核心</div><div class="v">{{ last.hardware_concurrency }}</div>
            <div class="k">屏幕 / 窗口</div><div class="v">{{ last.screen }} / {{ last.window }}</div>
            <div class="k">WebGL</div><div class="v">{{ last.webgl_blocked ? '已禁用' : `${last.webgl_vendor} · ${last.webgl_renderer}` }}</div>
            <div class="k">Canvas</div><div class="v">{{ last.canvas_covered ? '遮蔽' : '真实' }}</div>
            <div class="k">字体 / 语音</div><div class="v">{{ last.fonts }} 种字体 · {{ last.voices }} 个语音</div>
          </div>
        </template>
      </el-tab-pane>

      <!-- ============================== advanced -->
      <el-tab-pane label="高级" name="advanced">
        <el-form label-position="top">
          <el-form-item label="浏览器启动参数（每行一个）">
            <el-input v-model="text.args" type="textarea" :rows="3" class="mono" placeholder="例如 --kiosk" />
          </el-form-item>
          <el-form-item label="Firefox 首选项（JSON，about:config 中的键值）">
            <el-input v-model="text.prefs" type="textarea" :rows="6" class="mono" placeholder='{"browser.startup.homepage": "https://example.com"}' />
            <div class="hint">会覆盖 Camoufox 的默认值，修改不当可能产生指纹矛盾，请谨慎使用。</div>
          </el-form-item>
          <template v-if="detail">
            <div class="section-title">数据</div>
            <div class="kv">
              <div class="k">环境 ID</div><div class="v mono">{{ detail.id }}</div>
              <div class="k">数据目录</div><div class="v mono">{{ detail.data_dir }}</div>
            </div>
          </template>
        </el-form>
      </el-tab-pane>
    </el-tabs>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="save">{{ isEdit ? '保存' : (form.count > 1 ? `创建 ${form.count} 个环境` : '创建环境') }}</el-button>
    </template>
  </el-drawer>
</template>

<style scoped>
.popt { display: flex; align-items: center; gap: 8px; min-width: 0; }
.popt .ellipsis { flex: 1; min-width: 0; }
.popt-ip { flex-shrink: 0; }
.popt .bad { color: var(--danger); }
.editor-tabs { padding: 0 22px; }
.editor-tabs :deep(.el-tabs__content) { padding: 8px 2px 24px; }
.fp-card { background: #f7f8f9; border: 1px solid var(--rule); border-radius: 10px; padding: 12px 14px; margin-bottom: 8px; }
.fp-head { display: flex; justify-content: space-between; align-items: center; font-weight: 600; margin-bottom: 10px; }
.fp-last { background: #fafbfc; border: 1px dashed var(--rule); border-radius: 8px; padding: 12px; }
</style>
