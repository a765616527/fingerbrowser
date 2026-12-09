<script setup>
// A folder path with a "choose" button (desktop app) and a live check of
// whether the folder can be used, and how much room is left on its drive.
import { ref, watch } from 'vue'
import { api } from '../api'
import { desktop } from '../store'

const props = defineProps({
  modelValue: { type: String, default: '' },
  kind: { type: String, required: true }, // data | kernel
  need: { type: Number, default: 0 }, // bytes the folder should have room for
  skipCheck: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue', 'checked'])

const state = ref(null) // {ok, error, free, existing}
let seq = 0
let timer = null

function gb(n) { return n == null ? '未知' : (n / 1024 ** 3).toFixed(n > 100 * 1024 ** 3 ? 0 : 1) + ' GB' }

async function check(path) {
  const my = ++seq
  if (!path || props.skipCheck) { state.value = null; emit('checked', null); return }
  try {
    const res = await api.post('/api/system/check-dir', { path, kind: props.kind }, { quiet: true })
    if (my !== seq) return
    state.value = res
    emit('checked', res)
  } catch {}
}

watch(() => [props.modelValue, props.skipCheck], ([v]) => {
  clearTimeout(timer)
  timer = setTimeout(() => check(v), 350)
}, { immediate: true })

async function pick() {
  const chosen = await desktop.pickFolder(props.modelValue || undefined)
  if (chosen) emit('update:modelValue', chosen)
}

defineExpose({ recheck: () => check(props.modelValue) })
</script>

<template>
  <div class="path-field">
    <div class="row">
      <el-input :model-value="modelValue" @update:model-value="(v) => emit('update:modelValue', v)"
                class="path-input" spellcheck="false" placeholder="例如 D:\FingerBrowser" />
      <el-button v-if="desktop" @click="pick">选择文件夹</el-button>
    </div>
    <div class="status" v-if="state">
      <template v-if="state.ok">
        <span :class="need && state.free != null && state.free < need ? 'warn' : 'muted'">
          所在磁盘剩余 {{ gb(state.free) }}<template v-if="need && state.free != null && state.free < need">，空间可能不足（需要约 {{ gb(need) }}）</template>
        </span>
        <span v-if="state.existing" class="muted">，已有 FingerBrowser 数据，将直接使用</span>
      </template>
      <span v-else class="err">{{ state.error }}</span>
    </div>
  </div>
</template>

<style scoped>
.row { display: flex; gap: 8px; }
.path-input :deep(input) { font-family: var(--font-mono); font-size: 12.5px; }
.status { font-size: 12px; margin-top: 6px; min-height: 18px; }
.err { color: var(--danger); }
.warn { color: #b9661c; }
</style>
