<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, copyText, download } from '../api'

const emit = defineEmits(['changed'])
const visible = ref(false)
const row = ref(null)
const input = ref('')
const exported = ref('')
const busy = ref(false)
const tab = ref('import')

function open(r) {
  row.value = r
  input.value = ''
  exported.value = ''
  tab.value = 'import'
  visible.value = true
}

async function doImport() {
  if (!input.value.trim()) return
  busy.value = true
  try {
    const res = await api.post(`/api/profiles/${row.value.id}/cookies`, { cookies: input.value })
    ElMessage.success(res.state === 'added' ? `已导入 ${res.count} 条 Cookie` : `已加入队列：${res.count} 条 Cookie 将在下次打开时导入`)
    visible.value = false
    emit('changed')
  } finally {
    busy.value = false
  }
}

async function doExport() {
  busy.value = true
  try {
    const list = await api.get(`/api/profiles/${row.value.id}/cookies`)
    exported.value = JSON.stringify(list, null, 2)
    ElMessage.success(`共 ${list.length} 条 Cookie`)
  } finally {
    busy.value = false
  }
}

defineExpose({ open })
</script>

<template>
  <el-dialog v-model="visible" :title="`Cookie · ${row?.name || ''}`" width="680px">
    <el-tabs v-model="tab">
      <el-tab-pane label="导入" name="import">
        <el-input v-model="input" type="textarea" :rows="12" class="mono"
                  placeholder='支持 JSON 数组（EditThisCookie / AdsPower / Playwright 格式）或 Netscape cookies.txt：&#10;[{"domain": ".example.com", "name": "sid", "value": "...", "path": "/", "expirationDate": 1799999999}]' />
        <div class="hint">环境运行中会立即写入；未运行时会在下次打开时导入。</div>
      </el-tab-pane>
      <el-tab-pane label="导出" name="export">
        <el-button :loading="busy" icon="Download" @click="doExport">读取 Cookie</el-button>
        <template v-if="exported">
          <el-button icon="CopyDocument" @click="copyText(exported)">复制</el-button>
          <el-button icon="Document" @click="download(`cookies-${row.id}.json`, exported)">下载 JSON</el-button>
          <pre class="code" style="max-height: 46vh">{{ exported }}</pre>
        </template>
      </el-tab-pane>
    </el-tabs>
    <template #footer v-if="tab === 'import'">
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="busy" @click="doImport">导入</el-button>
    </template>
  </el-dialog>
</template>
