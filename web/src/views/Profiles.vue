<script setup>
import { ref, reactive, computed, onMounted, onActivated, onDeactivated, onBeforeUnmount } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, flag, timeAgo, fmtTime, OS_LABEL, copyText } from '../api'
import { shared, loadGroups, loadProxies, kernelReady } from '../store'
import ProfileEditor from '../components/ProfileEditor.vue'
import CookieDialog from '../components/CookieDialog.vue'
import IdentityMark from '../components/IdentityMark.vue'

const rows = ref([])
const loading = ref(false)
const selected = ref([])
const filters = reactive({ group_id: null, keyword: '' })
const table = ref(null)
const everLoaded = ref(false)
const runtime = reactive({}) // id -> runtime info
const busy = reactive({}) // id -> 'starting' | 'stopping'

const editor = ref(null)
const cookieDlg = ref(null)
const logDlg = reactive({ visible: false, text: '', title: '' })
const openDlg = reactive({ visible: false, id: '', urls: '' })
const moveDlg = reactive({ visible: false, group_id: null })

async function load() {
  loading.value = true
  try {
    const params = new URLSearchParams()
    if (filters.group_id !== null && filters.group_id !== undefined && filters.group_id !== '') params.set('group_id', filters.group_id)
    if (filters.keyword) params.set('keyword', filters.keyword)
    rows.value = await api.get('/api/profiles?' + params)
    for (const r of rows.value) runtime[r.id] = r.runtime
    everLoaded.value = true
  } finally {
    loading.value = false
  }
}

let timer = null
async function poll() {
  try {
    const active = await api.get('/api/browser/active', { quiet: true })
    const ids = new Set(active.map((a) => a.profile_id))
    for (const a of active) runtime[a.profile_id] = a
    for (const id of Object.keys(runtime)) {
      if (!ids.has(id) && runtime[id]?.status !== 'stopped') {
        runtime[id] = { status: 'stopped' }
        const row = rows.value.find((r) => r.id === id)
        if (row) row.last_closed_at = Date.now() / 1000
      }
    }
  } catch {}
}
function startPolling() { stopPolling(); timer = setInterval(poll, 2000) }
function stopPolling() { if (timer) clearInterval(timer); timer = null }

onMounted(() => { load(); loadGroups(); loadProxies(); startPolling() })
onActivated(() => { load(); loadGroups(); startPolling() })
onDeactivated(stopPolling)
onBeforeUnmount(stopPolling)

const isRunning = (id) => runtime[id]?.status === 'running'
const runningCount = computed(() => Object.values(runtime).filter((r) => r?.status === 'running').length)

async function start(row) {
  busy[row.id] = 'starting'
  try {
    const info = await api.post(`/api/profiles/${row.id}/start`, {})
    runtime[row.id] = info
    row.last_opened_at = Date.now() / 1000
    if (info.exit_ip) row.last_ip = info.exit_ip
    if (info.exit_geo) row.last_geo = info.exit_geo
    if (info.notes?.length) ElMessage.warning({ message: info.notes.join('；'), duration: 6000, showClose: true })
    else ElMessage.success(`「${row.name}」已打开`)
  } finally {
    delete busy[row.id]
  }
}

async function stop(row) {
  busy[row.id] = 'stopping'
  try {
    await api.post(`/api/profiles/${row.id}/stop`)
    runtime[row.id] = { status: 'stopped' }
  } finally {
    delete busy[row.id]
  }
}

async function batchStart() {
  const ids = selected.value.map((r) => r.id).filter((id) => !isRunning(id))
  if (!ids.length) return ElMessage.info('所选环境都已在运行')
  ids.forEach((id) => (busy[id] = 'starting'))
  try {
    const res = await api.post('/api/browser/start-batch', { ids })
    const failed = Object.entries(res).filter(([, v]) => !v.ok)
    for (const [id, v] of Object.entries(res)) if (v.ok) runtime[id] = v
    if (failed.length) ElMessage.error({ message: `${failed.length} 个环境启动失败：${failed[0][1].error}`, duration: 8000, showClose: true })
    else ElMessage.success(`已打开 ${ids.length} 个环境`)
  } finally {
    ids.forEach((id) => delete busy[id])
  }
}

async function batchStop() {
  const ids = selected.value.map((r) => r.id).filter(isRunning)
  if (!ids.length) return
  ids.forEach((id) => (busy[id] = 'stopping'))
  try {
    await api.post('/api/browser/stop-batch', { ids })
    ids.forEach((id) => (runtime[id] = { status: 'stopped' }))
  } finally {
    ids.forEach((id) => delete busy[id])
  }
}

async function remove(list) {
  const names = list.length === 1 ? `「${list[0].name}」` : `${list.length} 个环境`
  await ElMessageBox.confirm(`删除${names}后，其浏览器数据（Cookie、登录状态、缓存等）将被永久删除，无法恢复。`, '删除环境', {
    type: 'warning', confirmButtonText: '删除', confirmButtonClass: 'el-button--danger',
  })
  await api.post('/api/profiles/delete', { ids: list.map((r) => r.id) })
  ElMessage.success('已删除')
  load()
}

async function clone(row) {
  await api.post(`/api/profiles/${row.id}/clone`)
  ElMessage.success('已复制（新环境使用新的随机指纹）')
  load()
}

async function clearCache(row) {
  await api.post(`/api/profiles/${row.id}/clear-cache`)
  ElMessage.success('缓存已清除')
}

async function showLog(row) {
  const { log } = await api.get(`/api/profiles/${row.id}/log?lines=400`)
  Object.assign(logDlg, { visible: true, text: log || '（暂无日志）', title: `运行日志 · ${row.name}` })
}

function openUrls(row) { Object.assign(openDlg, { visible: true, id: row.id, urls: '' }) }
async function submitOpen() {
  const urls = openDlg.urls.split('\n').map((s) => s.trim()).filter(Boolean)
  if (!urls.length) return
  const { errors } = await api.post(`/api/profiles/${openDlg.id}/open`, { urls })
  if (errors?.length) ElMessage.warning(errors.join('；'))
  openDlg.visible = false
}

function wsOf(row) { return runtime[row.id]?.ws_endpoint }

async function submitMove() {
  await api.post('/api/profiles/move', { ids: selected.value.map((r) => r.id), group_id: moveDlg.group_id || null })
  moveDlg.visible = false
  ElMessage.success('已移动')
  load(); loadGroups()
}

function onCommand(cmd, row) {
  ({
    edit: () => editor.value.open(row.id),
    clone: () => clone(row),
    cookies: () => cookieDlg.value.open(row),
    open: () => openUrls(row),
    ws: () => copyText(wsOf(row), '已复制 Playwright 连接地址'),
    id: () => copyText(row.id, '已复制环境 ID'),
    log: () => showLog(row),
    cache: () => clearCache(row),
    del: () => remove([row]),
  })[cmd]?.()
}


function setGroup(id) {
  filters.group_id = id
  load()
}
let searchTimer = null
function onSearch() {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(load, 250)
}
function clearSelection() { table.value?.clearSelection() }
const isFiltered = computed(() => filters.keyword || (filters.group_id !== null && filters.group_id !== ''))
const runningSelected = computed(() => selected.value.filter((r) => isRunning(r.id)).length)
function geoLine(row) {
  const g = row.last_geo || {}
  return [g.city, g.timezone].filter(Boolean).join('，')
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <h2 class="page-title">环境 <span class="count num" v-if="everLoaded">{{ rows.length }}</span></h2>
      <div class="grow" />
      <el-input v-model="filters.keyword" placeholder="搜索名称、序号、备注或标签" clearable prefix-icon="Search"
                style="width: 260px" @input="onSearch" @clear="load" />
      <el-button type="primary" icon="Plus" @click="editor.open()">新建环境</el-button>
    </div>

    <div class="groups" role="tablist" aria-label="按分组筛选">
      <button role="tab" :aria-selected="filters.group_id === null" :class="{ on: filters.group_id === null }" @click="setGroup(null)">全部</button>
      <button role="tab" :aria-selected="filters.group_id === 0" :class="{ on: filters.group_id === 0 }" @click="setGroup(0)">未分组</button>
      <button v-for="g in shared.groups" :key="g.id" role="tab" :aria-selected="filters.group_id === g.id"
              :class="{ on: filters.group_id === g.id }" @click="setGroup(g.id)">
        {{ g.name }} <span class="n num">{{ g.profile_count }}</span>
      </button>
    </div>

    <div class="table-area" :class="{ 'has-sel': selected.length }">
      <el-table ref="table" :data="rows" v-loading="loading && !everLoaded" height="100%" row-key="id"
                @selection-change="(v) => (selected = v)">
        <template #empty>
          <div class="empty" v-if="everLoaded">
            <template v-if="isFiltered">
              <p>没有符合条件的环境。</p>
            </template>
            <template v-else>
              <p class="empty-title">还没有环境</p>
              <p>每个环境都是一个独立的浏览器身份，有自己的指纹、代理和 Cookie。</p>
              <el-button type="primary" icon="Plus" @click="editor.open()">新建环境</el-button>
            </template>
          </div>
        </template>
        <el-table-column type="selection" width="44" />
        <el-table-column label="环境" min-width="230">
          <template #default="{ row }">
            <div class="who">
              <IdentityMark :seed="row.id" :live="isRunning(row.id)" />
              <div class="who-text">
                <div class="name ellipsis" :title="row.name">{{ row.name }}</div>
                <div class="sub ellipsis">
                  <span class="num">#{{ row.seq }}</span>
                  <span v-if="row.group_name" class="grp">{{ row.group_name }}</span>
                  <span v-for="t in row.tags" :key="t" class="tag">{{ t }}</span>
                  <span v-if="row.remark" class="remark" :title="row.remark">{{ row.remark }}</span>
                </div>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="设备" min-width="150">
          <template #default="{ row }">
            <div>{{ OS_LABEL[row.os] }}</div>
            <el-tooltip :content="row.summary.user_agent" placement="top" :show-after="400">
              <div class="sub num">{{ row.summary.screen }}</div>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column label="代理与出口 IP" min-width="210">
          <template #default="{ row }">
            <div v-if="row.proxy_display.mode === 'none'" class="faint">直连</div>
            <div v-else class="ellipsis" :title="row.proxy_display.label">{{ row.proxy_display.label }}</div>
            <div v-if="row.last_ip" class="sub ellipsis" :title="geoLine(row)">
              {{ flag(row.last_geo?.country_code) }} <span class="num">{{ row.last_ip }}</span>
              <span v-if="row.last_geo?.city" class="faint">{{ row.last_geo.city }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="最近打开" width="110">
          <template #default="{ row }">
            <el-tooltip :content="fmtTime(row.last_opened_at)" placement="top" :show-after="300">
              <span :class="row.last_opened_at ? '' : 'faint'">{{ timeAgo(row.last_opened_at) }}</span>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column label="" width="196" fixed="right" align="right">
          <template #default="{ row }">
            <div class="act">
              <span v-if="isRunning(row.id)" class="state"><span class="live-dot" />运行中</span>
              <el-button v-if="isRunning(row.id)" size="small" :loading="busy[row.id] === 'stopping'" @click="stop(row)">关闭</el-button>
              <el-tooltip v-else :disabled="kernelReady()" content="浏览器内核还没有下载完成" placement="top">
                <el-button size="small" type="primary" plain class="open-btn" :disabled="!kernelReady()"
                           :loading="busy[row.id] === 'starting'" @click="start(row)">
                  {{ busy[row.id] === 'starting' ? '启动中' : '打开' }}
                </el-button>
              </el-tooltip>
              <el-dropdown trigger="click" @command="(c) => onCommand(c, row)">
                <el-button size="small" text class="more" aria-label="更多操作"><el-icon><MoreFilled /></el-icon></el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="edit" icon="Edit">编辑</el-dropdown-item>
                    <el-dropdown-item command="clone" icon="CopyDocument">复制环境</el-dropdown-item>
                    <el-dropdown-item command="cookies" icon="Tickets">导入或导出 Cookie</el-dropdown-item>
                    <el-dropdown-item command="open" icon="Link" :disabled="!isRunning(row.id)">在此环境打开网址</el-dropdown-item>
                    <el-dropdown-item command="ws" icon="Cpu" :disabled="!isRunning(row.id)">复制自动化连接地址</el-dropdown-item>
                    <el-dropdown-item command="id" icon="Key">复制环境 ID</el-dropdown-item>
                    <el-dropdown-item command="log" icon="Document">运行日志</el-dropdown-item>
                    <el-dropdown-item command="cache" icon="Brush" :disabled="isRunning(row.id)">清除缓存</el-dropdown-item>
                    <el-dropdown-item command="del" icon="Delete" divided class="danger-item">删除</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
          </template>
        </el-table-column>
      </el-table>

      <transition name="bar">
        <div v-if="selected.length" class="selbar" role="toolbar" aria-label="批量操作">
          <span class="count">已选 <b class="num">{{ selected.length }}</b> 个</span>
          <button :disabled="!kernelReady() || runningSelected === selected.length" @click="batchStart">
            <el-icon><VideoPlay /></el-icon>打开
          </button>
          <button :disabled="!runningSelected" @click="batchStop"><el-icon><VideoPause /></el-icon>关闭</button>
          <button @click="moveDlg.visible = true"><el-icon><Files /></el-icon>移动分组</button>
          <button class="danger" @click="remove(selected)"><el-icon><Delete /></el-icon>删除</button>
          <button class="x" aria-label="取消选择" @click="clearSelection"><el-icon><Close /></el-icon></button>
        </div>
      </transition>
    </div>

    <ProfileEditor ref="editor" @saved="load" />
    <CookieDialog ref="cookieDlg" @changed="load" />

    <el-dialog v-model="moveDlg.visible" title="移动到分组" width="380px">
      <el-select v-model="moveDlg.group_id" placeholder="未分组" clearable style="width: 100%">
        <el-option v-for="g in shared.groups" :key="g.id" :value="g.id" :label="g.name" />
      </el-select>
      <template #footer>
        <el-button @click="moveDlg.visible = false">取消</el-button>
        <el-button type="primary" @click="submitMove">移动</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="openDlg.visible" title="在此环境打开网址" width="480px">
      <el-input v-model="openDlg.urls" type="textarea" :rows="5" placeholder="每行一个网址，例如 https://www.google.com" />
      <template #footer>
        <el-button @click="openDlg.visible = false">取消</el-button>
        <el-button type="primary" @click="submitOpen">打开</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="logDlg.visible" :title="logDlg.title" width="820px">
      <pre class="code" style="max-height: 60vh; white-space: pre-wrap">{{ logDlg.text }}</pre>
    </el-dialog>
  </div>
</template>

<style scoped>
.groups { display: flex; gap: 4px; flex-wrap: wrap; margin: -4px 0 10px; }
.groups button {
  border: 0; background: transparent; font: inherit; color: var(--slate); padding: 5px 11px; border-radius: 999px;
  cursor: pointer; display: inline-flex; align-items: center; gap: 6px;
}
.groups button:hover { background: var(--hover); color: var(--ink); }
.groups button.on { background: var(--ink); color: #fff; }
.groups .n { font-size: 11.5px; opacity: .65; }

.table-area { flex: 1; min-height: 0; position: relative; margin: 0 -28px; }
.table-area :deep(.el-table) { padding: 0 16px; }
.table-area.has-sel :deep(.el-table__body-wrapper .el-scrollbar__view) { padding-bottom: 72px; }
.who { display: flex; align-items: center; gap: 12px; min-width: 0; }
.who-text { min-width: 0; }
.name { font-weight: 600; font-size: 13.5px; }
.sub { color: var(--slate); font-size: 12px; margin-top: 1px; }
.sub > span + span { margin-left: 8px; }
.sub .grp { color: #3a414a; }
.sub .tag { background: #f1f3f5; color: #4a525c; padding: 0 6px; border-radius: 4px; font-size: 11.5px; }
.sub .remark { color: var(--faint); }
.act { display: flex; align-items: center; justify-content: flex-end; gap: 6px; }
.act .el-button + .el-button { margin-left: 0; }
.state { display: inline-flex; align-items: center; gap: 7px; color: var(--live); font-size: 12px; font-weight: 500; margin-right: 6px; white-space: nowrap; }
.open-btn { min-width: 60px; }
.more { width: 28px; padding: 0; color: var(--slate); }
.empty { padding: 56px 0 40px; color: var(--slate); }
.empty p { margin: 0 0 6px; }
.empty .empty-title { color: var(--ink); font-size: 15px; font-weight: 600; }
.empty .el-button { margin-top: 14px; }
:deep(.danger-item) { color: var(--danger); }

.selbar {
  position: absolute; left: 50%; bottom: 22px; transform: translateX(-50%); z-index: 10;
  display: flex; align-items: center; gap: 2px; padding: 6px; border-radius: 12px;
  background: var(--ink); color: #fff; box-shadow: 0 12px 32px rgba(20, 28, 38, .28);
}
.selbar .count { padding: 0 12px 0 10px; font-size: 12.5px; color: #c9ced5; white-space: nowrap; }
.selbar .count b { color: #fff; font-weight: 600; }
.selbar button {
  display: inline-flex; align-items: center; gap: 6px; border: 0; background: transparent; color: #fff; font: inherit;
  font-size: 12.5px; padding: 7px 12px; border-radius: 8px; cursor: pointer; white-space: nowrap;
}
.selbar button:hover:not(:disabled) { background: rgba(255, 255, 255, .1); }
.selbar button:disabled { opacity: .38; cursor: default; }
.selbar button.danger { color: #ff9b9b; }
.selbar button.x { padding: 7px 9px; color: #9aa1ab; margin-left: 4px; border-left: 1px solid rgba(255, 255, 255, .12); border-radius: 0 8px 8px 0; }
.bar-enter-active, .bar-leave-active { transition: opacity .16s ease, transform .16s ease; }
.bar-enter-from, .bar-leave-to { opacity: 0; transform: translate(-50%, 8px); }
@media (prefers-reduced-motion: reduce) { .bar-enter-active, .bar-leave-active { transition: none; } }
</style>
