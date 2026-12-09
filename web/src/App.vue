<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import Profiles from './views/Profiles.vue'
import Proxies from './views/Proxies.vue'
import Groups from './views/Groups.vue'
import Settings from './views/Settings.vue'
import Setup from './views/Setup.vue'
import TitleBar from './components/TitleBar.vue'
import { api } from './api'
import { shared, desktop, loadMeta, loadSystem, kernelReady, restartApp } from './store'

const NAV = [
  { key: 'profiles', label: '环境', icon: 'Monitor' },
  { key: 'proxies', label: '代理', icon: 'Connection' },
  { key: 'groups', label: '分组', icon: 'Files' },
]
const VIEWS = { profiles: Profiles, proxies: Proxies, groups: Groups, settings: Settings }

const current = ref('profiles')
const booted = ref(false)
const inSetup = ref(false)
const bootError = ref('')

function fromHash() {
  const key = location.hash.replace('#/', '')
  current.value = VIEWS[key] ? key : 'profiles'
}
function go(key) { location.hash = '#/' + key }
const view = computed(() => VIEWS[current.value])

const sys = computed(() => shared.system || {})
const job = computed(() => sys.value.kernel_job || {})
const kernelPct = computed(() => (job.value.total ? Math.floor((job.value.downloaded / job.value.total) * 100) : null))
const kernelStep = computed(() => (job.value.phase && job.value.phase !== 'prepare' ? `正在${job.value.phase_label}` : '正在准备下载浏览器内核'))

let timer = null
async function tick() {
  if (!shared.system?.configured || inSetup.value) return
  try {
    if (!kernelReady() || job.value.state === 'running') await loadSystem()
    const active = await api.get('/api/browser/active', { quiet: true })
    shared.runningCount = active.filter((a) => a.status === 'running').length
  } catch {}
}

async function boot() {
  try {
    await loadSystem()
  } catch (e) {
    bootError.value = '无法连接后台服务：' + e.message
    return
  }
  inSetup.value = !shared.system.configured
  booted.value = true
  if (shared.system.configured && !shared.system.restart_required) loadMeta().catch(() => {})
}

function leaveSetup() {
  inSetup.value = false
  loadMeta().catch(() => {})
}

async function installKernel() {
  await api.post('/api/system/kernel/install')
  loadSystem()
}

onMounted(() => {
  if (desktop) document.body.classList.add('is-desktop')
  fromHash()
  window.addEventListener('hashchange', fromHash)
  boot()
  timer = setInterval(tick, 2000)
})
onBeforeUnmount(() => {
  window.removeEventListener('hashchange', fromHash)
  clearInterval(timer)
})
</script>

<template>
  <div class="app" :class="{ desktop: !!desktop }">
    <TitleBar v-if="desktop" />

    <div v-if="bootError" class="center-note">
      <p>{{ bootError }}</p>
      <el-button @click="boot">重试</el-button>
    </div>

    <template v-else-if="booted">
      <Setup v-if="inSetup" @done="leaveSetup" />

      <div v-else-if="sys.restart_required" class="center-note">
        <h2>位置已更改</h2>
        <p class="muted">{{ sys.move_job?.state === 'running' ? sys.move_job.phase_label + '……' : '重新启动后使用新的位置。' }}</p>
        <el-button type="primary" :disabled="sys.move_job?.state === 'running'" @click="restartApp">
          {{ desktop ? '重新启动' : '我已重新启动后台，刷新' }}
        </el-button>
      </div>

      <div v-else class="body">
        <aside class="side">
          <div v-if="!desktop" class="side-brand">
            <img src="/favicon.svg" alt="" width="20" height="20" />
            <span>FingerBrowser</span>
          </div>
          <nav>
            <a v-for="n in NAV" :key="n.key" href="#" :class="['nav', { active: current === n.key }]" @click.prevent="go(n.key)">
              <el-icon :size="16"><component :is="n.icon" /></el-icon>
              <span>{{ n.label }}</span>
            </a>
          </nav>
          <div class="side-foot">
            <div class="running" :class="{ on: shared.runningCount }">
              <span v-if="shared.runningCount" class="live-dot" />
              <span>{{ shared.runningCount ? `${shared.runningCount} 个环境运行中` : '没有运行中的环境' }}</span>
            </div>
            <a href="#" :class="['nav', { active: current === 'settings' }]" @click.prevent="go('settings')">
              <el-icon :size="16"><Setting /></el-icon>
              <span>设置</span>
            </a>
          </div>
        </aside>

        <main class="sheet">
          <div v-if="!kernelReady()" class="kernel-strip" :class="{ err: job.state === 'error' }" role="status">
            <template v-if="job.state === 'running'">
              <span>{{ kernelStep }}{{ kernelPct != null ? `，${kernelPct}%` : '' }}。全部完成后才能打开环境。</span>
              <el-progress v-if="kernelPct != null" :percentage="kernelPct" :stroke-width="4" :show-text="false" class="strip-bar" />
            </template>
            <template v-else-if="job.state === 'error'">
              <span>浏览器内核下载失败：{{ job.error }}</span>
              <el-button size="small" @click="installKernel">重新下载</el-button>
            </template>
            <template v-else>
              <span>还没有安装浏览器内核，安装后才能打开环境。</span>
              <el-button size="small" type="primary" @click="installKernel">下载内核</el-button>
            </template>
          </div>
          <div class="view">
            <keep-alive>
              <component :is="view" />
            </keep-alive>
          </div>
        </main>
      </div>
    </template>
  </div>
</template>

<style scoped>
.app { height: 100%; display: flex; flex-direction: column; background: var(--frame); }
.body { flex: 1; min-height: 0; display: flex; }
.side { width: 184px; flex: none; display: flex; flex-direction: column; padding: 6px 10px 12px; }
.app:not(.desktop) .side { padding-top: 16px; }
.side-brand { display: flex; align-items: center; gap: 9px; font-weight: 600; padding: 0 10px 18px; }
nav { display: flex; flex-direction: column; gap: 2px; }
.nav {
  display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 7px; color: #3a414a;
  font-size: 13.5px; user-select: none; text-decoration: none;
}
.nav:hover { background: rgba(30, 35, 41, .05); text-decoration: none; }
.nav.active { background: #fff; color: var(--ink); font-weight: 500; box-shadow: 0 1px 2px rgba(20, 28, 38, .06); }
.nav.active .el-icon { color: var(--live); }
.side-foot { margin-top: auto; display: flex; flex-direction: column; gap: 6px; }
.running { display: flex; align-items: center; gap: 9px; padding: 8px 10px; font-size: 12px; color: var(--faint); }
.running.on { color: var(--live); font-weight: 500; }
.sheet {
  flex: 1; min-width: 0; display: flex; flex-direction: column; background: var(--sheet);
  border-top-left-radius: 12px; border: 1px solid var(--rule); border-right: 0; border-bottom: 0; overflow: hidden;
}
.app:not(.desktop) .sheet { margin-top: 8px; }
.view { flex: 1; min-height: 0; }
.kernel-strip {
  display: flex; align-items: center; gap: 14px; padding: 9px 28px; background: var(--live-tint); color: #075a53;
  font-size: 12.5px; border-bottom: 1px solid #d3e8e5; flex-wrap: wrap;
}
.kernel-strip.err { background: #faecec; color: #8f2a2a; border-color: #f1d4d4; }
.strip-bar { width: 200px; }
.center-note { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; text-align: center; padding: 24px; }
.center-note h2 { margin: 0; font-size: 20px; font-weight: 600; }
.center-note p { margin: 0 0 12px; }
</style>
