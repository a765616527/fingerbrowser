<script setup>
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'

const emit = defineEmits(['saved'])

// Airports answer a Clash user agent with a Clash.Meta config: the most
// complete node list. Others are here for panels that only serve some clients.
const USER_AGENTS = [
  { value: 'clash-verge/v2.2.3', label: 'Clash Verge（默认）' },
  { value: 'mihomo/1.19.13', label: 'mihomo' },
  { value: 'ClashX Meta/1.4.18', label: 'ClashX Meta' },
  { value: 'clash.meta', label: 'Clash.Meta' },
  { value: 'v2rayN/7.13.8', label: 'v2rayN（Base64 链接）' },
  { value: 'sing-box 1.14.8', label: 'sing-box' },
]
const INTERVALS = [
  { value: 0, label: '不自动更新' },
  { value: 6, label: '每 6 小时' },
  { value: 12, label: '每 12 小时' },
  { value: 24, label: '每天' },
  { value: 72, label: '每 3 天' },
]

const state = reactive({ visible: false, id: null, saving: false, advanced: false, error: '' })
const form = reactive({ name: '', url: '', interval_hours: 24, user_agent: '', exclude: '' })
const defaultExclude = ref('')

function open(sub = null, defaults = {}) {
  state.id = sub?.id || null
  state.error = ''
  state.advanced = !!(sub && (sub.user_agent || sub.exclude !== defaults.exclude))
  defaultExclude.value = defaults.exclude || ''
  Object.assign(form, sub
    ? { name: sub.name, url: sub.url, interval_hours: sub.interval_hours, user_agent: sub.user_agent, exclude: sub.exclude }
    : { name: '', url: '', interval_hours: 24, user_agent: '', exclude: defaults.exclude || '' })
  state.visible = true
}
defineExpose({ open })

async function save() {
  if (!/^https?:\/\//i.test(form.url.trim())) {
    state.error = '订阅地址要以 http:// 或 https:// 开头'
    return
  }
  state.saving = true
  state.error = ''
  try {
    const body = { ...form, url: form.url.trim() }
    const res = state.id
      ? await api.put(`/api/subscriptions/${state.id}`, body, { quiet: true })
      : await api.post('/api/subscriptions', body, { quiet: true })
    state.visible = false
    emit('saved', res, !state.id)
  } catch (e) {
    state.error = e.message
  } finally {
    state.saving = false
  }
}
</script>

<template>
  <el-dialog v-model="state.visible" :title="state.id ? '编辑订阅' : '添加机场订阅'" width="600px" destroy-on-close
             :close-on-click-modal="!state.saving">
    <el-form label-width="96px" label-position="left" @submit.prevent>
      <el-form-item label="订阅地址">
        <el-input v-model="form.url" type="textarea" :autosize="{ minRows: 2, maxRows: 4 }" class="mono"
                  placeholder="机场提供的订阅链接，https://…" />
      </el-form-item>
      <el-form-item label="名称">
        <el-input v-model="form.name" placeholder="留空则使用机场名称" />
      </el-form-item>
      <el-form-item label="自动更新">
        <el-select v-model="form.interval_hours" style="width: 180px">
          <el-option v-for="o in INTERVALS" :key="o.value" :value="o.value" :label="o.label" />
        </el-select>
      </el-form-item>
      <el-form-item v-if="!state.advanced" label=" ">
        <el-button link type="primary" @click="state.advanced = true">请求头和节点过滤</el-button>
      </el-form-item>
      <template v-else>
        <el-form-item label="User-Agent">
          <el-select v-model="form.user_agent" filterable allow-create default-first-option clearable
                     placeholder="clash-verge/v2.2.3" style="width: 100%">
            <el-option v-for="o in USER_AGENTS" :key="o.value" :value="o.value" :label="o.label">
              <span>{{ o.label }}</span><span class="ua mono">{{ o.value }}</span>
            </el-option>
          </el-select>
          <div class="hint">下载订阅时使用的客户端标识。默认按 Clash 请求，机场会返回包含全部节点参数的 Clash 配置。</div>
        </el-form-item>
        <el-form-item label="排除节点">
          <el-input v-model="form.exclude" class="mono" placeholder="不排除" />
          <div class="hint">
            名称匹配这个正则表达式的节点不导入。默认排除机场用来显示剩余流量、到期时间和官网的提示条目。
            <el-button v-if="form.exclude !== defaultExclude" link type="primary" size="small"
                       @click="form.exclude = defaultExclude">恢复默认</el-button>
          </div>
        </el-form-item>
      </template>
      <div v-if="state.error" class="err">{{ state.error }}</div>
    </el-form>
    <template #footer>
      <el-button @click="state.visible = false">取消</el-button>
      <el-button type="primary" :loading="state.saving" @click="save">
        {{ state.saving ? '正在下载订阅' : state.id ? '保存' : '添加并导入节点' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.ua { float: right; color: var(--faint); font-size: 12px; margin-left: 16px; }
.err { color: var(--danger); background: #faecec; border-radius: 8px; padding: 8px 12px; margin-top: 4px; word-break: break-all; }
</style>
