// Starts and stops the Python backend (FastAPI + browser manager).
//
// Packaged: resources/python holds a private Python with every dependency and
// the fbrowser package installed. Development: the project's .venv.

const { app } = require('electron')
const { spawn } = require('child_process')
const fs = require('fs')
const http = require('http')
const net = require('net')
const path = require('path')

const DEFAULT_PORT = 50326
const PROJECT_ROOT = path.resolve(__dirname, '..')

function pythonCommand() {
  const win = process.platform === 'win32'
  if (process.env.FB_PYTHON) return { python: process.env.FB_PYTHON, cwd: PROJECT_ROOT }
  if (app.isPackaged) {
    const base = path.join(process.resourcesPath, 'python')
    return { python: win ? path.join(base, 'python.exe') : path.join(base, 'bin', 'python3'), cwd: base }
  }
  const venv = path.join(PROJECT_ROOT, '.venv')
  return { python: win ? path.join(venv, 'Scripts', 'python.exe') : path.join(venv, 'bin', 'python'), cwd: PROJECT_ROOT }
}

function portFree(port) {
  return new Promise((resolve) => {
    const srv = net.createServer()
    srv.once('error', () => resolve(false))
    srv.once('listening', () => srv.close(() => resolve(true)))
    srv.listen(port, '127.0.0.1')
  })
}

function anyFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer()
    srv.once('error', reject)
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address()
      srv.close(() => resolve(port))
    })
  })
}

function request(port, method, urlPath, timeout = 3000) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, path: urlPath, method, timeout,
      headers: method === 'POST' ? { 'Content-Type': 'application/json', 'Content-Length': 2 } : {} }, (res) => {
      let body = ''
      res.setEncoding('utf8')
      res.on('data', (c) => (body += c))
      res.on('end', () => {
        let data = body
        try { data = JSON.parse(body) } catch {}
        resolve({ status: res.statusCode, data })
      })
    })
    req.on('timeout', () => req.destroy(new Error('timeout')))
    req.on('error', reject)
    if (method === 'POST') req.write('{}')
    req.end()
  })
}

class Backend {
  constructor() {
    this.proc = null
    this.port = null
    this.logFile = path.join(app.getPath('logs'), 'backend.log')
    this.exitListeners = []
    this.stopping = false
  }

  get url() { return `http://127.0.0.1:${this.port}` }

  onUnexpectedExit(fn) { this.exitListeners.push(fn) }

  async start() {
    // Keep the AdsPower-style default port so scripts can rely on it; fall back when taken.
    if (!this.port) this.port = (await portFree(DEFAULT_PORT)) ? DEFAULT_PORT : await anyFreePort()
    else if (!(await portFree(this.port))) this.port = await anyFreePort()

    const { python, cwd } = pythonCommand()
    if (!fs.existsSync(python)) throw new Error(`找不到 Python 运行时：${python}`)

    fs.mkdirSync(path.dirname(this.logFile), { recursive: true })
    try { if (fs.statSync(this.logFile).size > 5 * 1024 * 1024) fs.rmSync(this.logFile) } catch {}
    const log = fs.openSync(this.logFile, 'a')
    fs.writeSync(log, `\n==== ${new Date().toISOString()} start ${python} port ${this.port}\n`)

    const args = ['-m', 'fbrowser', '--port', String(this.port), '--no-open', '--no-access-log', '--parent-pid', String(process.pid)]
    this.stopping = false
    const proc = spawn(python, args, {
      cwd,
      env: { ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
      stdio: ['ignore', log, log],
      windowsHide: true,
    })
    fs.closeSync(log)
    this.proc = proc
    let exited = null
    proc.on('exit', (code, signal) => {
      exited = { code, signal }
      if (this.proc === proc) this.proc = null
      if (!this.stopping) this.exitListeners.forEach((fn) => fn(code, signal))
    })
    proc.on('error', (err) => { exited = { code: -1, error: err } })

    const deadline = Date.now() + 90_000
    while (Date.now() < deadline) {
      if (exited) throw new Error(`后台服务启动失败（退出码 ${exited.code}${exited.error ? '，' + exited.error.message : ''}）`)
      try {
        const res = await request(this.port, 'GET', '/api/system/status', 1500)
        if (res.status === 200) return this.url
      } catch {}
      await new Promise((r) => setTimeout(r, 250))
    }
    throw new Error('后台服务启动超时')
  }

  async runningCount() {
    if (!this.proc) return 0
    try {
      const res = await request(this.port, 'GET', '/api/browser/active', 2000)
      return Array.isArray(res.data) ? res.data.filter((r) => r.status === 'running').length : 0
    } catch {
      return 0
    }
  }

  /** Ask the backend to close every browser and exit; kill it if it does not. */
  async stop(timeoutMs = 20_000) {
    const proc = this.proc
    if (!proc) return
    this.stopping = true
    const done = new Promise((resolve) => proc.once('exit', resolve))
    try { await request(this.port, 'POST', '/api/app/shutdown', 3000) } catch {}
    const timer = new Promise((resolve) => setTimeout(() => resolve('timeout'), timeoutMs))
    if ((await Promise.race([done, timer])) === 'timeout') {
      proc.kill()
      await Promise.race([done, new Promise((r) => setTimeout(r, 3000))])
    }
    this.proc = null
  }

  tail(lines = 30) {
    try {
      return fs.readFileSync(this.logFile, 'utf8').split(/\r?\n/).slice(-lines).join('\n')
    } catch {
      return ''
    }
  }
}

module.exports = { Backend }
