<script setup>
import { ref, onMounted } from 'vue'
import { desktop } from '../store'

const maximized = ref(false)
const isMac = desktop?.platform === 'darwin'

onMounted(async () => {
  if (!desktop) return
  maximized.value = await desktop.isMaximized()
  desktop.onMaximizedChange((v) => (maximized.value = v))
})
</script>

<template>
  <header class="titlebar" :class="{ mac: isMac }" @dblclick="!isMac && desktop.toggleMaximize()">
    <div class="brand">
      <img src="/favicon.svg" alt="" width="18" height="18" />
      <span>FingerBrowser</span>
    </div>
    <div class="grow" />
    <slot />
    <div v-if="!isMac" class="controls" @dblclick.stop>
      <button title="最小化" aria-label="最小化" @click="desktop.minimize()">
        <svg width="10" height="10" viewBox="0 0 10 10"><path d="M0 5h10" stroke="currentColor" /></svg>
      </button>
      <button :title="maximized ? '还原' : '最大化'" :aria-label="maximized ? '还原' : '最大化'" @click="desktop.toggleMaximize()">
        <svg v-if="maximized" width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor">
          <rect x="0.5" y="2.5" width="7" height="7" /><path d="M2.5 2.5v-2h7v7h-2" />
        </svg>
        <svg v-else width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor"><rect x="0.5" y="0.5" width="9" height="9" /></svg>
      </button>
      <button class="close" title="关闭" aria-label="关闭" @click="desktop.close()">
        <svg width="10" height="10" viewBox="0 0 10 10"><path d="M0 0l10 10M10 0L0 10" stroke="currentColor" stroke-width="1.1" /></svg>
      </button>
    </div>
  </header>
</template>

<style scoped>
.titlebar {
  height: 40px; flex: none; display: flex; align-items: center; padding-left: 16px;
  background: var(--frame); -webkit-app-region: drag; user-select: none;
}
.titlebar.mac { padding-left: 84px; }
.brand { display: flex; align-items: center; gap: 8px; font-weight: 600; font-size: 13px; color: var(--ink); }
.controls { display: flex; height: 100%; -webkit-app-region: no-drag; }
.controls button {
  width: 46px; height: 100%; border: 0; background: transparent; color: var(--ink);
  display: grid; place-items: center; cursor: default;
}
.controls button:hover { background: rgba(30, 35, 41, .07); }
.controls button.close:hover { background: #d93a3a; color: #fff; }
:slotted(*) { -webkit-app-region: no-drag; }
</style>
