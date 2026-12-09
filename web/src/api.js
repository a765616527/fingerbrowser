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

// Proxy and airport-node protocols as people know them.
export const PROXY_LABEL = {
  http: 'HTTP', https: 'HTTPS', socks5: 'SOCKS5', shadowsocks: 'SS', vmess: 'VMess', vless: 'VLESS',
  trojan: 'Trojan', hysteria: 'Hysteria', hysteria2: 'Hysteria2', tuic: 'TUIC', anytls: 'AnyTLS',
}
export const proxyLabel = (type) => PROXY_LABEL[type] || String(type || '').toUpperCase()

/** Transport and security of a node, e.g. "ws · tls" or "reality". */
export function nodeDetail(o) {
  if (!o) return ''
  const bits = []
  if (o.transport?.type) bits.push(o.transport.type)
  if (o.tls?.reality?.enabled) bits.push('reality')
  else if (o.tls?.enabled && ['vmess', 'vless'].includes(o.type)) bits.push('tls')
  if (o.plugin) bits.push(o.plugin)
  if (o.obfs) bits.push('obfs')
  return bits.join(' · ')
}

export function fmtBytes(n) {
  if (n == null) return '—'
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
  let i = 0
  let v = Number(n)
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++ }
  return `${v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)} ${units[i]}`
}

export function fmtDate(ts) {
  return ts ? new Date(ts * 1000).toLocaleDateString() : '—'
}
