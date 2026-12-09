<script setup>
// First run: choose where data and the browser kernel go, then download the kernel.
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { shared, loadSystem } from '../store'
import PathField from '../components/PathField.vue'

const emit = defineEmits(['done'])

const GB = 1024 ** 3
const form = reactive({ data_dir: '', kernel_dir: '' })
const checks = reactive({ data: null, kernel: null })
const saving = ref(false)
const error = ref('')
const sys = computed(() => shared.system || {})
const step = computed(() => (sys.value.configured ? 2 : 1))
const isWin = computed(() => sys.value.platform === 'win32')
const sep = computed(() => (isWin.value ? '\\' : '/'))
const job = computed(() => sys.value.kernel_job || {})
const ready = computed(() => !!sys.value.kernel?.installed)

onMounted(() => {
  const s = sys.value.suggested
  if (s && !form.data_dir) Object.assign(form, { data_dir: s.data_dir, kernel_dir: s.kernel_dir })
})

const chosenDrive = computed(() => {
  const d = (sys.value.drives || []).find((x) => form.data_dir.toUpperCase().startsWith(x.path.toUpperCase()))
  return d?.path
})

function useDrive(d) {
  const root = d.path.replace(/[\\/]+$/, '') + sep.value + 'FingerBrowser'
  form.data_dir = root + sep.value + 'data'
  form.kernel_dir = root + sep.value + 'kernel'
}

const canSave = computed(() => checks.data?.ok && checks.kernel?.ok && !saving.value)

async function save() {
  saving.value = true
  error.value = ''
  try {
    shared.system = await api.post('/api/system/setup', { data_dir: form.data_dir, kernel_dir: form.kernel_dir }, { quiet: true })
  } catch (e) {
    error.value = e.message
  } finally {
    saving.value = false
  }
}

async function retry() {
  await api.post('/api/system/kernel/install')
  loadSystem()
}

let timer = setInterval(() => { if (step.value === 2 && !ready.value) loadSystem() }, 1000)
onBeforeUnmount(() => clearInterval(timer))

// download speed from successive samples
const speed = ref(0)
let last = null
const progress = computed(() => {
  const j = job.value
  if (!j.total) return null
  return Math.min(100, Math.floor((j.downloaded / j.total) * 100))
})
const bytesLine = computed(() => {
  const j = job.value
  if (!j.total) return ''
  const now = Date.now()
  if (last && last.phase === j.phase && j.downloaded >= last.bytes && now > last.t) {
    const inst = ((j.downloaded - last.bytes) / (now - last.t)) * 1000
    speed.value = speed.value ? speed.value * 0.7 + inst * 0.3 : inst
  } else speed.value = 0
  last = { phase: j.phase, bytes: j.downloaded, t: now }
  const mb = (n) => (n / 1024 ** 2).toFixed(0)
  return `${mb(j.downloaded)} / ${mb(j.total)} MB` + (speed.value > 1024 ? `，${(speed.value / 1024 ** 2).toFixed(1)} MB/s` : '')
})
</script>

<template>
  <div class="setup">
    <div class="panel">
      <ol class="steps" aria-label="设置步骤">
        <li :class="{ on: step === 1, done: step > 1 }"><span>1</span>选择存放位置</li>
        <li :class="{ on: step === 2 }"><span>2</span>下载浏览器内核</li>
      </ol>

      <template v-if="step === 1">
        <h1>数据和内核放在哪里？</h1>
        <p class="lead">浏览器内核约 2.5 GB，每个环境使用一段时间后还会占用几百 MB。建议选一块空间充足的非系统盘。以后可以在「设置」里更换位置。</p>

        <div v-if="isWin && sys.drives?.length" class="drives">
          <button v-for="d in sys.drives" :key="d.path" type="button" class="drive"
                  :class="{ on: chosenDrive === d.path }" @click="useDrive(d)">
            <span class="letter">{{ d.path.replace('\\', '') }}</span>
            <span class="free">剩余 {{ (d.free / GB).toFixed(0) }} GB</span>
            <span v-if="d.system" class="tag">系统盘</span>
          </button>
        </div>

        <div class="field">
          <label>环境数据</label>
          <p>数据库，以及每个环境的 Cookie、登录状态和缓存</p>
          <PathField v-model="form.data_dir" kind="data" :need="GB" @checked="(r) => (checks.data = r)" />
        </div>
        <div class="field">
          <label>浏览器内核</label>
          <p>Camoufox 浏览器和 IP 地理位置库</p>
          <PathField v-model="form.kernel_dir" kind="kernel" :need="3 * GB" @checked="(r) => (checks.kernel = r)" />
        </div>

        <div v-if="error" class="error">{{ error }}</div>
        <div class="actions">
          <el-button type="primary" size="large" :disabled="!canSave" :loading="saving" @click="save">保存并下载内核</el-button>
        </div>
      </template>

      <template v-else>
        <h1>{{ ready ? '内核已就绪' : job.state === 'error' ? '内核下载失败' : '正在下载浏览器内核' }}</h1>
        <p class="lead" v-if="!ready && job.state !== 'error'">
          下载到 <span class="mono">{{ sys.kernel_dir }}</span>。文件较大，请保持网络畅通。你可以先进入软件创建环境，下载会在后台继续。
        </p>
        <p class="lead" v-else-if="ready">一切就绪，可以开始创建和打开环境了。</p>

        <div v-if="!ready && job.state !== 'error'" class="progress">
          <div class="progress-head">
            <span>{{ job.phase_label || '准备中' }}</span>
            <span class="muted num">{{ bytesLine }}</span>
          </div>
          <el-progress :percentage="progress ?? 0" :indeterminate="progress == null" :duration="1.4"
                       :stroke-width="6" :show-text="false" />
        </div>
        <div v-if="job.state === 'error'" class="error">
          {{ job.error }}
          <div class="muted small" style="margin-top: 6px">请检查网络连接（下载源为 GitHub），然后重试。</div>
        </div>

        <div class="actions">
          <el-button v-if="job.state === 'error'" type="primary" size="large" @click="retry">重新下载</el-button>
          <el-button v-if="ready" type="primary" size="large" @click="emit('done')">开始使用</el-button>
          <el-button v-else size="large" @click="emit('done')">先进入软件</el-button>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.setup { flex: 1; min-height: 0; overflow: auto; display: flex; justify-content: center; align-items: flex-start; padding: 6vh 24px 40px; }
.panel { width: 100%; max-width: 600px; background: var(--sheet); border-radius: 14px; padding: 34px 40px 32px; border: 1px solid var(--rule); }
.steps { list-style: none; display: flex; gap: 22px; padding: 0; margin: 0 0 26px; font-size: 12.5px; color: var(--faint); }
.steps li { display: flex; align-items: center; gap: 8px; }
.steps span { width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; font-size: 11px; font-weight: 600; border: 1px solid var(--rule); color: var(--faint); }
.steps li.on { color: var(--ink); font-weight: 500; }
.steps li.on span { background: var(--live); border-color: var(--live); color: #fff; }
.steps li.done span { border-color: var(--live); color: var(--live); }
h1 { font-size: 22px; font-weight: 600; letter-spacing: -.015em; margin: 0 0 8px; }
.lead { color: var(--slate); margin: 0 0 24px; line-height: 1.7; max-width: 52ch; }
.lead .mono { color: var(--ink); word-break: break-all; }
.drives { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 24px; }
.drive {
  display: grid; grid-template-columns: auto auto; column-gap: 10px; align-items: baseline; text-align: left;
  border: 1px solid var(--el-border-color); background: #fff; border-radius: 9px; padding: 9px 14px; cursor: pointer;
  font: inherit; color: var(--ink);
}
.drive:hover { border-color: var(--el-color-primary-light-5); }
.drive.on { border-color: var(--live); box-shadow: 0 0 0 1px var(--live) inset; background: var(--live-tint); }
.drive .letter { font-weight: 600; font-size: 15px; }
.drive .free { color: var(--slate); font-size: 12px; }
.drive .tag { grid-column: 1 / -1; font-size: 11px; color: #b9661c; }
.field { margin-bottom: 20px; }
.field label { font-weight: 600; font-size: 13.5px; }
.field p { margin: 2px 0 8px; color: var(--slate); font-size: 12px; }
.error { color: var(--danger); background: #faecec; border-radius: 8px; padding: 10px 12px; margin: 4px 0 14px; word-break: break-word; }
.actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 8px; }
.progress { margin: 8px 0 24px; }
.progress-head { display: flex; justify-content: space-between; margin-bottom: 8px; font-size: 13px; }
</style>
