import { reactive } from 'vue'
import { api } from './api'

// Shared, lazily refreshed reference data.
export const shared = reactive({
  meta: null,
  groups: [],
  proxies: [],
  subscriptions: [],
  system: null, // /api/system/status
  runningCount: 0,
})

// The Electron shell's bridge (preload.js); null in a plain browser.
export const desktop = window.desktop || null

export async function loadMeta() {
  shared.meta = await api.get('/api/meta')
  return shared.meta
}

export async function loadGroups() {
  shared.groups = await api.get('/api/groups')
  return shared.groups
}

export async function loadProxies() {
  shared.proxies = await api.get('/api/proxies')
  return shared.proxies
}

export async function loadSubscriptions() {
  shared.subscriptions = await api.get('/api/subscriptions')
  return shared.subscriptions
}

export async function loadSystem() {
  shared.system = await api.get('/api/system/status', { quiet: true })
  return shared.system
}

export const kernelReady = () => !!shared.system?.kernel?.installed

/** Restart after the data or kernel folders moved. */
export async function restartApp() {
  if (desktop) return desktop.restartBackend()
  location.reload()
}
