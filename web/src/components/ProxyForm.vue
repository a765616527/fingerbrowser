<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, flag } from '../api'

const props = defineProps({
  modelValue: { type: Object, required: true },
  withMeta: { type: Boolean, default: false },
})
const p = props.modelValue // edited in place

const paste = ref('')
const checking = ref(false)
const result = ref(null)

async function parse() {
  if (!paste.value.trim()) return
  const res = await api.post('/api/proxies/parse', { text: paste.value.trim(), type: p.type })
  Object.assign(p, res)
  paste.value = ''
  ElMessage.success('已识别')
}

async function check() {
  if (!p.host || !p.port) return ElMessage.warning('请先填写主机和端口')
  checking.value = true
  result.value = null
  try {
    result.value = await api.post('/api/proxies/check', {
      type: p.type, host: p.host, port: p.port, username: p.username, password: p.password,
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
    <el-form-item label="快速识别">
      <div style="display: flex; gap: 8px; width: 100%">
        <el-input v-model="paste" class="mono" placeholder="粘贴 host:port:user:pass 或 socks5://user:pass@host:port" @keyup.enter="parse" />
        <el-button @click="parse">识别</el-button>
      </div>
    </el-form-item>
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
    <el-form-item v-if="withMeta" label="备注">
      <el-input v-model="p.remark" />
    </el-form-item>
    <el-form-item label=" ">
      <el-button :loading="checking" icon="Connection" @click="check">检测代理</el-button>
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
