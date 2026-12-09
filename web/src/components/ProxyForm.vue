<script setup>
import { ref, computed } from 'vue'
import { ElMessage } from 'element-plus'
import { api, flag, proxyLabel, nodeDetail } from '../api'

const props = defineProps({
  modelValue: { type: Object, required: true },
  withMeta: { type: Boolean, default: false },
})
const p = props.modelValue // edited in place

const paste = ref('')
const checking = ref(false)
const result = ref(null)
const isNode = computed(() => !!p.outbound)

async function parse() {
  const text = paste.value.trim()
  if (!text) return
  const res = await api.post('/api/proxies/parse', { text, type: isNode.value ? 'http' : p.type })
  const name = res.name
  delete res.name
  Object.assign(p, { username: '', password: '', ...res })
  if (props.withMeta && name && !p.name) p.name = name
  paste.value = ''
  result.value = null
  ElMessage.success(res.outbound ? `已识别 ${proxyLabel(res.type)} 节点` : '已识别')
}

function clearNode() {
  Object.assign(p, { outbound: null, type: 'http', host: '', port: null })
  result.value = null
}

async function check() {
  if (!p.host || !p.port) return ElMessage.warning('请先填写主机和端口')
  checking.value = true
  result.value = null
  try {
    result.value = await api.post('/api/proxies/check', {
      type: p.type, host: p.host, port: p.port, username: p.username, password: p.password, outbound: p.outbound || null,
    })
  } finally {
    checking.value = false
  }
}
</script>

<template>
  <div>
    <el-form-item v-if="withMeta" label="名称">
      <el-input v-model="p.name" placeholder="可选，便于识别" />
    </el-form-item>
    <el-form-item :label="isNode ? '替换节点' : '快速识别'">
      <div style="display: flex; gap: 8px; width: 100%">
        <el-input v-model="paste" class="mono" @keyup.enter="parse"
                  placeholder="粘贴节点链接 vmess:// vless:// ss:// trojan:// hy2:// …，或 host:port:user:pass" />
        <el-button @click="parse">识别</el-button>
      </div>
    </el-form-item>

    <el-form-item v-if="isNode" label="节点">
      <div class="node-card">
        <div class="node-main">
          <span class="ptype">{{ proxyLabel(p.type) }}</span>
          <span class="num">{{ p.host }}:{{ p.port }}</span>
          <span v-if="nodeDetail(p.outbound)" class="node-detail">{{ nodeDetail(p.outbound) }}</span>
        </div>
        <div class="hint">本地 sing-box 连接这个节点，再作为 HTTP 代理提供给浏览器。</div>
        <el-button link type="primary" class="node-clear" @click="clearNode">改用 HTTP / SOCKS5 代理</el-button>
      </div>
    </el-form-item>

    <template v-else>
      <el-form-item label="代理类型">
        <el-radio-group v-model="p.type">
          <el-radio-button value="http">HTTP</el-radio-button>
          <el-radio-button value="https">HTTPS</el-radio-button>
          <el-radio-button value="socks5">SOCKS5</el-radio-button>
        </el-radio-group>
      </el-form-item>
      <el-form-item label="主机 : 端口">
        <div style="display: flex; gap: 8px; width: 100%">
          <el-input v-model="p.host" placeholder="IP 或域名" style="flex: 1" />
          <el-input v-model.number="p.port" placeholder="端口" style="width: 110px" />
        </div>
      </el-form-item>
      <el-form-item label="账号 / 密码">
        <div style="display: flex; gap: 8px; width: 100%">
          <el-input v-model="p.username" placeholder="账号（可选）" autocomplete="off" />
          <el-input v-model="p.password" placeholder="密码（可选）" type="password" show-password autocomplete="new-password" />
        </div>
      </el-form-item>
    </template>

    <el-form-item v-if="withMeta" label="备注">
      <el-input v-model="p.remark" />
    </el-form-item>
    <el-form-item label=" ">
      <el-button :loading="checking" icon="Connection" @click="check">{{ isNode ? '检测节点' : '检测代理' }}</el-button>
      <span v-if="result" style="margin-left: 12px" class="small">
        <template v-if="result.ok">
          <el-tag type="success" size="small">可用</el-tag>
          {{ flag(result.country_code) }} <span class="mono">{{ result.ip }}</span>
          <span class="muted"> · {{ [result.city, result.timezone].filter(Boolean).join(' · ') }} · {{ result.latency_ms }}ms</span>
        </template>
        <template v-else>
          <el-tag type="danger" size="small">不可用</el-tag>
          <span class="muted">{{ result.error }}</span>
        </template>
      </span>
    </el-form-item>
  </div>
</template>

<style scoped>
.node-card { width: 100%; border: 1px solid var(--rule); border-radius: 8px; padding: 10px 12px; }
.node-main { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.node-detail { color: var(--slate); font-size: 12px; }
.node-card .hint { margin-top: 4px; }
.node-clear { margin-top: 2px; }
</style>
