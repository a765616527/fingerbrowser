import { ElMessage } from 'element-plus'

export const apiKey = {
  get: () => localStorage.getItem('fb_api_key') || '',
  set: (v) => (v ? localStorage.setItem('fb_api_key', v) : localStorage.removeItem('fb_api_key')),
}

async function request(method, url, body, { quiet = false } = {}) {
  const headers = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (apiKey.get()) headers['X-API-Key'] = apiKey.get()
  let resp
  try {
    resp = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  } catch (e) {
    if (!quiet) ElMessage.error('无法连接后台服务：' + e.message)
    throw e
  }
  const text = await resp.text()
  let data = null
  try { data = text ? JSON.parse(text) : null } catch { data = text }
  if (!resp.ok) {
    let msg = (data && (data.detail || data.msg)) || resp.statusText
    if (Array.isArray(msg)) msg = msg.map((d) => `${(d.loc || []).slice(1).join('.')}: ${d.msg}`).join('；')
    const err = new Error(msg)
    err.status = resp.status
    if (!quiet) ElMessage.error({ message: String(msg), duration: 6000, showClose: true })
    throw err
  }
  return data
}

export const api = {
  get: (url, opts) => request('GET', url, undefined, opts),
  post: (url, body = {}, opts) => request('POST', url, body, opts),
  put: (url, body = {}, opts) => request('PUT', url, body, opts),
  del: (url, opts) => request('DELETE', url, undefined, opts),
}

export function flag(cc) {
  if (!cc || cc.length !== 2) return ''
  return String.fromCodePoint(...[...cc.toUpperCase()].map((c) => 0x1f1a5 + c.charCodeAt(0)))
}

export function timeAgo(ts) {
  if (!ts) return '—'
  const s = Date.now() / 1000 - ts
  if (s < 60) return '刚刚'
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`
  if (s < 86400 * 30) return `${Math.floor(s / 86400)} 天前`
  return new Date(ts * 1000).toLocaleDateString()
}

export function fmtTime(ts) {
  return ts ? new Date(ts * 1000).toLocaleString() : '—'
}

export const OS_LABEL = { windows: 'Windows', macos: 'macOS', linux: 'Linux' }

export async function copyText(text, label = '已复制') {
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    const ta = document.createElement('textarea')
    ta.value = text
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    ta.remove()
  }
  ElMessage.success(label)
}

export function download(filename, content) {
  const blob = new Blob([content], { type: 'application/json' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
