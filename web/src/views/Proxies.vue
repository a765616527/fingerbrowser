<script setup>
import { ref, reactive, computed, onMounted, onActivated } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, flag, fmtTime, timeAgo, fmtBytes, fmtDate, proxyLabel, nodeDetail } from '../api'
import { shared, loadProxies, loadSubscriptions, loadMeta } from '../store'
import ProxyForm from '../components/ProxyForm.vue'
import SubscriptionDialog from '../components/SubscriptionDialog.vue'

const loading = ref(false)
const everLoaded = ref(false)
const selected = ref([])
const checking = reactive({})
const refreshing = reactive({})
const checkingMany = ref(false)
const source = ref('all') // 'all' | 'manual' | subscription id
const keyword = ref('')
const dlg = reactive({ visible: false, id: null, form: null, saving: false, subName: '' })
const imp = reactive({ visible: false, text: '', type: 'http', saving: false })
const subDlg = ref(null)

async function load() {
  loading.value = true
  try {
    await Promise.all([loadProxies(), loadSubscriptions(), shared.meta ? null : loadMeta()])
    if (typeof source.value === 'number' && !shared.subscriptions.some((s) => s.id === source.value)) source.value = 'all'
    everLoaded.value = true
  } finally {
    loading.value = false
  }
}
onMounted(load)
onActivated(load)

const manualCount = computed(() => shared.proxies.filter((p) => !p.subscription_id).length)
const currentSub = computed(() => (typeof source.value === 'number'
  ? shared.subscriptions.find((s) => s.id === source.value) : null))
const rows = computed(() => {
  let list = shared.proxies
  if (source.value === 'manual') list = list.filter((p) => !p.subscription_id)
  else if (typeof source.value === 'number') list = list.filter((p) => p.subscription_id === source.value)
  const k = keyword.value.trim().toLowerCase()
  if (k) {
    list = list.filter((p) => [p.name, p.host, p.remark, proxyLabel(p.type), p.check?.ip]
      .some((v) => String(v || '').toLowerCase().includes(k)))
  }
  return list
})
const showSource = computed(() => source.value === 'all' && shared.subscriptions.length > 0)
const checkLabel = computed(() => {
  if (selected.value.length) return `检测所选 ${selected.value.length} 个`
  return source.value === 'all' && !keyword.value ? '全部检测' : `检测这 ${rows.value.length} 个`
})

// ------------------------------------------------------------ proxies
function openEdit(row = null) {
  dlg.id = row?.id || null
  dlg.subName = row?.subscription_id ? (row.subscription_name || '订阅') : ''
  dlg.form = reactive(row
    ? JSON.parse(JSON.stringify(row))
    : { name: '', type: 'http', host: '', port: null, username: '', password: '', remark: '', outbound: null })
  dlg.visible = true
}

async function save() {
  const f = dlg.form
  if (!f.host || !f.port) return ElMessage.warning('请填写主机和端口，或粘贴节点链接')
  dlg.saving = true
  try {
    const body = {
      name: f.name, type: f.type, host: f.host, port: f.port, username: f.username, password: f.password,
      remark: f.remark, outbound: f.outbound || null,
    }
    if (dlg.id) await api.put(`/api/proxies/${dlg.id}`, body)
    else await api.post('/api/proxies', body)
    dlg.visible = false
    ElMessage.success('已保存')
    load()
  } finally {
    dlg.saving = false
  }
}

async function check(row) {
  checking[row.id] = true
  try {
    row.check = await api.post(`/api/proxies/${row.id}/check`)
  } finally {
    delete checking[row.id]
  }
}

// Nodes in one request share one sing-box process; chunks keep results coming.
async function checkMany() {
  const list = [...(selected.value.length ? selected.value : rows.value)]
  if (!list.length || checkingMany.value) return
  list.forEach((p) => (checking[p.id] = true))
  checkingMany.value = true
  let ok = 0
  try {
    for (let i = 0; i < list.length; i += 24) {
      const chunk = list.slice(i, i + 24)
      try {
        const res = await api.post('/api/proxies/check-many', { ids: chunk.map((p) => p.id) })
        for (const p of chunk) {
          if (res[p.id]) {
            p.check = res[p.id]
            if (res[p.id].ok) ok++
          }
        }
      } finally {
        chunk.forEach((p) => delete checking[p.id])
      }
    }
  } finally {
    list.forEach((p) => delete checking[p.id])
    checkingMany.value = false
  }
  ElMessage.success(`检测完成：${ok} / ${list.length} 个可用`)
}

async function remove(list) {
  const used = list.filter((r) => r.profile_count > 0)
  const fromSub = list.filter((r) => r.subscription_id).length
  const extra = [
    used.length ? `其中 ${used.length} 个正被环境使用，删除后这些环境需要重新选择代理才能打开。` : '',
    fromSub ? '订阅里的节点会在下次更新订阅时重新出现。' : '',
  ].join('')
  await ElMessageBox.confirm(`确定删除 ${list.length} 个代理？${extra}`, '删除代理', { type: 'warning', confirmButtonText: '删除' })
  for (const r of list) await api.del(`/api/proxies/${r.id}`)
  ElMessage.success('已删除')
  load()
}

async function doImport() {
  if (!imp.text.trim()) return
  imp.saving = true
  try {
    const res = await api.post('/api/proxies/import', { text: imp.text, type: imp.type })
    if (res.errors.length) {
      ElMessage.warning({ message: `导入 ${res.created} 个；${res.errors.length} 条无法导入：${res.errors[0]}`, duration: 8000, showClose: true })
    } else {
      ElMessage.success(`已导入 ${res.created} 个`)
    }
    imp.visible = false
    imp.text = ''
    if (shared.subscriptions.length) source.value = 'manual'
    load()
  } finally {
    imp.saving = false
  }
}

// ------------------------------------------------------- subscriptions
const subDefaults = () => shared.meta?.subscription_defaults || {}

function reportSync(res, created) {
  const parts = [created ? `已导入 ${res.added} 个节点` : `订阅已更新：新增 ${res.added} 个，移除 ${res.removed} 个`]
  if (res.skipped) parts.push(`跳过 ${res.skipped} 个流量/到期提示`)
  if (res.unsupported?.length) parts.push(`${res.unsupported.length} 个节点不支持，已跳过（${res.unsupported[0]}${res.unsupported.length > 1 ? ' 等' : ''}）`)
  let message = parts.join('，')
  if (res.affected_profiles) {
    message += `。有 ${res.affected_profiles} 个环境使用的节点已从订阅中移除，需要重新选择代理。`
    ElMessage.warning({ message, duration: 10000, showClose: true })
  } else {
    ElMessage.success({ message, duration: res.unsupported?.length ? 8000 : 4000, showClose: true })
  }
}

async function onSubSaved(res, created) {
  if (res.added !== undefined) reportSync(res, created)
  else ElMessage.success('已保存')
  await load()
  if (res.subscription) source.value = res.subscription.id
}

async function refreshSub(sub) {
  refreshing[sub.id] = true
  try {
    reportSync(await api.post(`/api/subscriptions/${sub.id}/refresh`), false)
  } finally {
    delete refreshing[sub.id]
    load()
  }
}

async function removeSub(sub) {
  const extra = sub.profile_count ? `其中的节点正被 ${sub.profile_count} 个环境使用，删除后这些环境需要重新选择代理才能打开。` : ''
  await ElMessageBox.confirm(`删除订阅「${sub.name || sub.url}」和它的 ${sub.node_count} 个节点？${extra}`, '删除订阅',
    { type: 'warning', confirmButtonText: '删除' })
  await api.del(`/api/subscriptions/${sub.id}`)
  source.value = 'all'
  ElMessage.success('已删除订阅')
  load()
}

function usage(sub) {
  const u = sub?.userinfo
  if (!u || !u.total) return null
  const used = (u.upload || 0) + (u.download || 0)
  return { used, total: u.total, pct: Math.min(100, (used / u.total) * 100) }
}

function expiry(sub) {
  const e = sub?.userinfo?.expire
  if (!e) return null
  return { date: fmtDate(e), days: Math.ceil((e - Date.now() / 1000) / 86400) }
}

const intervalText = (h) => (!h ? '不自动更新' : h % 24 === 0 ? (h === 24 ? '每天自动更新' : `每 ${h / 24} 天自动更新`) : `每 ${h} 小时自动更新`)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <h2 class="page-title">代理 <span class="count num" v-if="everLoaded">{{ shared.proxies.length }}</span></h2>
      <div class="grow" />
      <el-input v-model="keyword" placeholder="搜索名称、地址或 IP" clearable prefix-icon="Search" style="width: 220px" />
      <el-button icon="Link" @click="subDlg.open(null, subDefaults())">添加订阅</el-button>
      <el-button icon="Upload" @click="imp.visible = true">导入</el-button>
      <el-button type="primary" icon="Plus" @click="openEdit()">添加代理</el-button>
    </div>

    <div class="sources">
      <div v-if="shared.subscriptions.length" class="tabs" role="tablist" aria-label="按来源筛选">
        <button role="tab" :aria-selected="source === 'all'" :class="{ on: source === 'all' }" @click="source = 'all'">
          全部 <span class="n num">{{ shared.proxies.length }}</span>
        </button>
        <button role="tab" :aria-selected="source === 'manual'" :class="{ on: source === 'manual' }" @click="source = 'manual'">
          手动添加 <span class="n num">{{ manualCount }}</span>
        </button>
        <button v-for="s in shared.subscriptions" :key="s.id" role="tab" :aria-selected="source === s.id"
                :class="{ on: source === s.id, failed: !!s.last_error }" :title="s.last_error ? '上次更新失败' : ''"
                @click="source = s.id">
          {{ s.name || '未命名订阅' }} <span class="n num">{{ s.node_count }}</span>
        </button>
      </div>
      <div class="grow" />
      <el-button v-if="selected.length" size="small" @click="remove(selected)">删除所选</el-button>
      <el-button v-if="rows.length" size="small" icon="Connection" :loading="checkingMany" @click="checkMany">
        {{ checkingMany ? '正在检测' : checkLabel }}</el-button>
    </div>

    <div v-if="currentSub" class="sub-strip">
      <div class="sub-info">
        <div class="sub-name ellipsis">{{ currentSub.name || '未命名订阅' }}</div>
        <div class="sub-meta">
          <span v-if="refreshing[currentSub.id]">正在更新…</span>
          <span v-else>{{ currentSub.updated_at ? `${timeAgo(currentSub.updated_at)}更新` : '尚未更新' }}</span>
          <span class="dot" />
          <span>{{ intervalText(currentSub.interval_hours) }}</span>
        </div>
        <div v-if="currentSub.last_error" class="sub-error">上次更新失败：{{ currentSub.last_error }}</div>
      </div>
      <div v-if="usage(currentSub)" class="sub-usage" :title="`已用 ${usage(currentSub).pct.toFixed(1)}%`">
        <div class="meter"><i :class="{ warn: usage(currentSub).pct >= 90 }" :style="{ width: usage(currentSub).pct + '%' }" /></div>
        <div class="small">已用 <span class="num">{{ fmtBytes(usage(currentSub).used) }}</span>
          <span class="faint"> / {{ fmtBytes(usage(currentSub).total) }}</span></div>
      </div>
      <div v-if="expiry(currentSub)" class="sub-expire small" :class="{ soon: expiry(currentSub).days <= 7 }">
        <div>{{ expiry(currentSub).days > 0 ? `剩 ${expiry(currentSub).days} 天` : '已到期' }}</div>
        <div class="faint">{{ expiry(currentSub).date }} 到期</div>
      </div>
      <div class="sub-actions">
        <el-button size="small" :loading="!!refreshing[currentSub.id]" @click="refreshSub(currentSub)">更新订阅</el-button>
        <el-button size="small" link @click="subDlg.open(currentSub, subDefaults())">编辑</el-button>
        <el-button size="small" link type="danger" @click="removeSub(currentSub)">删除</el-button>
      </div>
    </div>

    <div class="table-area">
      <el-table :data="rows" v-loading="loading && !everLoaded" height="100%" row-key="id"
                @selection-change="(v) => (selected = v)">
        <template #empty>
          <div v-if="keyword" class="empty"><p class="empty-title">没有匹配「{{ keyword }}」的代理</p></div>
          <div v-else-if="source === 'manual'" class="empty">
            <p class="empty-title">没有手动添加的代理</p>
            <p>添加单个代理，或一次导入多行代理和节点链接。</p>
          </div>
          <div v-else-if="everLoaded" class="empty">
            <p class="empty-title">还没有代理</p>
            <p>添加 HTTP、HTTPS、SOCKS5 代理，或者导入机场订阅。</p>
            <p>机场节点由本机的 sing-box 连接，支持 VMess、VLESS（含 Reality）、Trojan、Shadowsocks、Hysteria2、TUIC 等协议。</p>
            <div class="empty-actions">
              <el-button icon="Link" @click="subDlg.open(null, subDefaults())">添加订阅</el-button>
              <el-button type="primary" icon="Plus" @click="openEdit()">添加代理</el-button>
            </div>
          </div>
        </template>
        <el-table-column type="selection" width="44" />
        <el-table-column label="代理" min-width="280">
          <template #default="{ row }">
            <div v-if="row.name" class="pname ellipsis" :title="row.name">{{ row.name }}</div>
            <div class="paddr" :class="{ 'muted small': row.name }">
              <span class="ptype">{{ proxyLabel(row.type) }}</span>
              <span class="num ellipsis">{{ row.host }}:{{ row.port }}</span>
              <span v-if="row.outbound && nodeDetail(row.outbound)" class="pdetail">{{ nodeDetail(row.outbound) }}</span>
              <span v-else-if="row.username" class="pdetail">账号 {{ row.username }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column v-if="showSource" label="来源" min-width="120">
          <template #default="{ row }">
            <span v-if="row.subscription_id" class="ellipsis">{{ row.subscription_name || '订阅' }}</span>
            <span v-else class="faint">手动添加</span>
          </template>
        </el-table-column>
        <el-table-column label="检测结果" min-width="230">
          <template #default="{ row }">
            <span v-if="checking[row.id]" class="muted small"><el-icon class="is-loading"><Loading /></el-icon> 正在检测</span>
            <template v-else-if="row.check">
              <div v-if="row.check.ok">
                {{ flag(row.check.country_code) }} <span class="num">{{ row.check.ip }}</span>
                <span class="latency num">{{ row.check.latency_ms }} ms</span>
                <div class="muted small ellipsis">{{ [row.check.city, row.check.isp].filter(Boolean).join('，') }}</div>
              </div>
              <el-tooltip v-else :content="row.check.error" placement="top">
                <span class="bad">不可用</span>
              </el-tooltip>
              <div class="faint small">{{ fmtTime(row.check.checked_at) }}</div>
            </template>
            <span v-else class="faint">未检测</span>
          </template>
        </el-table-column>
        <el-table-column label="使用环境" prop="profile_count" width="90" />
        <el-table-column label="备注" prop="remark" min-width="100" show-overflow-tooltip />
        <el-table-column label="" width="170" fixed="right" align="right">
          <template #default="{ row }">
            <el-button size="small" link @click="check(row)">检测</el-button>
            <el-button size="small" link @click="openEdit(row)">编辑</el-button>
            <el-button size="small" link type="danger" @click="remove([row])">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="dlg.visible" :title="dlg.id ? (dlg.form?.outbound ? '编辑节点' : '编辑代理') : '添加代理'"
               width="600px" destroy-on-close>
      <el-form v-if="dlg.form" label-width="96px" label-position="left">
        <ProxyForm v-model="dlg.form" with-meta />
        <div v-if="dlg.subName" class="hint">这个节点来自订阅「{{ dlg.subName }}」。更新订阅时，名称和连接参数会按订阅内容重新写入，备注会保留。</div>
      </el-form>
      <template #footer>
        <el-button @click="dlg.visible = false">取消</el-button>
        <el-button type="primary" :loading="dlg.saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="imp.visible" title="导入代理和节点" width="620px">
      <el-input v-model="imp.text" type="textarea" :rows="11" class="mono"
                placeholder="每行一个：&#10;host:port&#10;host:port:user:pass&#10;socks5://user:pass@host:port&#10;vmess://…  vless://…  ss://…  trojan://…  hy2://…  tuic://…&#10;&#10;也可以直接粘贴整份 Clash 配置或 Base64 订阅内容。" />
      <div class="imp-type">
        <span class="muted">没写协议的行按</span>
        <el-radio-group v-model="imp.type" size="small">
          <el-radio-button value="http">HTTP</el-radio-button>
          <el-radio-button value="https">HTTPS</el-radio-button>
          <el-radio-button value="socks5">SOCKS5</el-radio-button>
        </el-radio-group>
        <span class="muted">导入</span>
      </div>
      <template #footer>
        <el-button @click="imp.visible = false">取消</el-button>
        <el-button type="primary" :loading="imp.saving" @click="doImport">导入</el-button>
      </template>
    </el-dialog>

    <SubscriptionDialog ref="subDlg" @saved="onSubSaved" />
  </div>
</template>

<style scoped>
.sources { display: flex; align-items: center; gap: 8px; margin: -4px 0 10px; min-height: 30px; }
.tabs { display: flex; gap: 4px; flex-wrap: wrap; }
.tabs button {
  border: 0; background: transparent; font: inherit; color: var(--slate); padding: 5px 11px; border-radius: 999px;
  cursor: pointer; display: inline-flex; align-items: center; gap: 6px;
}
.tabs button:hover { background: var(--hover); color: var(--ink); }
.tabs button.on { background: var(--ink); color: #fff; }
.tabs button.failed::after { content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--danger); }
.tabs .n { font-size: 11.5px; opacity: .65; }

.sub-strip {
  display: grid; grid-template-columns: minmax(0, 1fr) auto auto auto; gap: 28px; align-items: center;
  background: var(--sheet); border: 1px solid var(--rule); border-radius: 10px; padding: 12px 16px; margin-bottom: 12px;
}
.sub-name { font-weight: 600; font-size: 14px; }
.sub-meta { color: var(--slate); font-size: 12px; margin-top: 2px; display: flex; align-items: center; gap: 8px; }
.sub-meta .dot { width: 3px; height: 3px; border-radius: 50%; background: var(--faint); }
.sub-error { color: var(--danger); font-size: 12px; margin-top: 4px; word-break: break-all; }
.sub-usage { width: 190px; }
.meter { height: 6px; border-radius: 3px; background: var(--frame); overflow: hidden; margin-bottom: 5px; }
.meter i { display: block; height: 100%; background: var(--slate); border-radius: 3px; }
.meter i.warn { background: var(--danger); }
.sub-expire { text-align: right; white-space: nowrap; }
.sub-expire.soon > div:first-child { color: var(--danger); font-weight: 500; }
.sub-actions { display: flex; align-items: center; gap: 4px; }

.table-area { flex: 1; min-height: 0; margin: 0 -28px; }
.table-area :deep(.el-table) { padding: 0 16px; }
.pname { font-weight: 500; }
.paddr { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
.pdetail { color: var(--slate); font-size: 12px; white-space: nowrap; }
.latency { color: var(--slate); margin-left: 8px; font-size: 12px; }
.bad { color: var(--danger); font-weight: 500; }
.empty { padding: 56px 0 40px; color: var(--slate); }
.empty p { margin: 0 0 6px; }
.empty .empty-title { color: var(--ink); font-size: 15px; font-weight: 600; }
.empty-actions { margin-top: 16px; }
.imp-type { display: flex; align-items: center; gap: 8px; margin-top: 12px; }

@media (max-width: 1100px) {
  .sub-strip { grid-template-columns: minmax(0, 1fr) auto; }
}
</style>
