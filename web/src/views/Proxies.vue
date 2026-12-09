<script setup>
import { ref, reactive, onMounted, onActivated } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, flag, fmtTime } from '../api'
import { shared, loadProxies } from '../store'
import ProxyForm from '../components/ProxyForm.vue'

const loading = ref(false)
const selected = ref([])
const checking = reactive({})
const dlg = reactive({ visible: false, id: null, form: null, saving: false })
const imp = reactive({ visible: false, text: '', type: 'http', saving: false })

async function load() {
  loading.value = true
  try { await loadProxies() } finally { loading.value = false }
}
onMounted(load)
onActivated(load)

function openEdit(row = null) {
  dlg.id = row?.id || null
  dlg.form = reactive(row ? { ...row } : { name: '', type: 'http', host: '', port: null, username: '', password: '', remark: '' })
  dlg.visible = true
}

async function save() {
  const f = dlg.form
  if (!f.host || !f.port) return ElMessage.warning('请填写主机和端口')
  dlg.saving = true
  try {
    const body = { name: f.name, type: f.type, host: f.host, port: f.port, username: f.username, password: f.password, remark: f.remark }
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

async function checkMany() {
  const list = selected.value.length ? selected.value : shared.proxies
  const queue = [...list]
  const worker = async () => { while (queue.length) await check(queue.shift()).catch(() => {}) }
  await Promise.all([worker(), worker(), worker(), worker()])
  ElMessage.success('检测完成')
}

async function remove(rows) {
  const used = rows.filter((r) => r.profile_count > 0)
  const extra = used.length ? `其中 ${used.length} 个正被环境使用，删除后这些环境将无法启动，需要重新选择代理。` : ''
  await ElMessageBox.confirm(`确定删除 ${rows.length} 个代理？${extra}`, '删除代理', { type: 'warning' })
  for (const r of rows) await api.del(`/api/proxies/${r.id}`)
  ElMessage.success('已删除')
  load()
}

async function doImport() {
  if (!imp.text.trim()) return
  imp.saving = true
  try {
    const res = await api.post('/api/proxies/import', { text: imp.text, type: imp.type })
    if (res.errors.length) ElMessage.warning({ message: `导入 ${res.created} 个；${res.errors.length} 行无法识别：${res.errors[0]}`, duration: 8000, showClose: true })
    else ElMessage.success(`已导入 ${res.created} 个代理`)
    imp.visible = false
    imp.text = ''
    load()
  } finally {
    imp.saving = false
  }
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <h2 class="page-title">代理 <span class="count num">{{ shared.proxies.length }}</span></h2>
      <div class="grow" />
      <el-button @click="checkMany">{{ selected.length ? `检测所选 ${selected.length} 个` : '全部检测' }}</el-button>
      <el-button v-if="selected.length" @click="remove(selected)">删除所选</el-button>
      <el-button icon="Upload" @click="imp.visible = true">批量导入</el-button>
      <el-button type="primary" icon="Plus" @click="openEdit()">添加代理</el-button>
    </div>
    <div class="table-area">
      <el-table :data="shared.proxies" v-loading="loading" height="100%" @selection-change="(v) => (selected = v)">
        <template #empty>
          <div class="empty">
            <p class="empty-title">还没有代理</p>
            <p>保存常用代理后，可以在环境里直接选用。支持 HTTP、HTTPS 和 SOCKS5，包括带账号密码的代理。</p>
          </div>
        </template>
        <el-table-column type="selection" width="44" />
        <el-table-column label="代理" min-width="260">
          <template #default="{ row }">
            <div v-if="row.name" class="pname ellipsis">{{ row.name }}</div>
            <div :class="row.name ? 'muted small' : ''">
              <span class="ptype">{{ row.type.toUpperCase() }}</span>
              <span class="num">{{ row.host }}:{{ row.port }}</span>
              <span v-if="row.username" class="user">账号 {{ row.username }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="检测结果" min-width="250">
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

    <el-dialog v-model="dlg.visible" :title="dlg.id ? '编辑代理' : '添加代理'" width="600px" destroy-on-close>
      <el-form v-if="dlg.form" label-width="96px" label-position="left">
        <ProxyForm v-model="dlg.form" with-meta />
      </el-form>
      <template #footer>
        <el-button @click="dlg.visible = false">取消</el-button>
        <el-button type="primary" :loading="dlg.saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="imp.visible" title="批量导入代理" width="600px">
      <el-form label-width="110px" label-position="left">
        <el-form-item label="默认类型">
          <el-radio-group v-model="imp.type">
            <el-radio-button value="http">HTTP</el-radio-button>
            <el-radio-button value="https">HTTPS</el-radio-button>
            <el-radio-button value="socks5">SOCKS5</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <el-input v-model="imp.text" type="textarea" :rows="10" class="mono"
                placeholder="每行一个，支持：&#10;host:port&#10;host:port:user:pass&#10;user:pass@host:port&#10;socks5://user:pass@host:port（带协议的行忽略默认类型）" />
      <template #footer>
        <el-button @click="imp.visible = false">取消</el-button>
        <el-button type="primary" :loading="imp.saving" @click="doImport">导入</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.table-area { flex: 1; min-height: 0; margin: 0 -28px; }
.table-area :deep(.el-table) { padding: 0 16px; }
.ptype { font-size: 11px; font-weight: 500; color: #4a525c; background: #f1f3f5; padding: 1px 6px; border-radius: 4px; margin-right: 8px; }
.pname { font-weight: 500; }
.user { color: var(--slate); font-size: 12px; margin-left: 10px; }
.latency { color: var(--slate); margin-left: 8px; font-size: 12px; }
.bad { color: var(--danger); font-weight: 500; }
.empty { padding: 56px 0 40px; color: var(--slate); }
.empty p { margin: 0 0 6px; }
.empty .empty-title { color: var(--ink); font-size: 15px; font-weight: 600; }
</style>
