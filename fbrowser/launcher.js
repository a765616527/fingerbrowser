// Runs one Camoufox profile as a Playwright browser server backed by its
// persistent profile directory. The profile keeps its cookies and storage, and
// automation clients can attach with `firefox.connect(wsEndpoint)`.
//
// argv[2]: path of the Playwright driver package (it bundles playwright-core).
// stdin:   line 1 is base64(JSON) {options, cookies, startUrls}; every later
//          line is a JSON command {id, cmd, ...}. EOF on stdin closes the browser.
// stdout:  JSON lines -- {"event":"ready",...}, {"event":"post",...},
//          {"event":"reply","id":...}, {"event":"closed",...}, {"event":"error",...}

const path = require('path')
const readline = require('readline')
const playwright = require(path.join(process.argv[2], 'index.js'))

function emit(obj) {
    process.stdout.write(JSON.stringify(obj) + '\n')
}

let server = null
let closing = false
let firstLine = null
const lines = readline.createInterface({ input: process.stdin, terminal: false })

async function shutdown() {
    if (closing) return
    closing = true
    if (!server) process.exit(0)
    try { await server.close() } catch (e) {}
    // server 'close' exits the process; this is the fallback.
    setTimeout(() => process.exit(0), 15000).unref()
}

// Attach to our own server to drive the default (persistent) context.
async function withContext(fn) {
    const browser = await playwright.firefox.connect(server.wsEndpoint(), { timeout: 30000 })
    try {
        const ctx = browser.contexts()[0]
        if (!ctx) throw new Error('browser has no default context')
        return await fn(ctx)
    } finally {
        // A shared server ignores close() from clients: this only disconnects.
        await browser.close().catch(() => {})
    }
}

async function openUrls(ctx, urls, reuseBlank) {
    const errors = []
    for (let i = 0; i < urls.length; i++) {
        try {
            let page = null
            if (reuseBlank && i === 0) {
                page = ctx.pages().find((p) => p.url() === 'about:blank') || null
            }
            if (!page) page = await ctx.newPage()
            await page.goto(urls[i], { waitUntil: 'commit', timeout: 30000 }).catch((e) => {
                errors.push(`${urls[i]}: ${e.message.split('\n')[0]}`)
            })
        } catch (e) {
            errors.push(`${urls[i]}: ${e.message.split('\n')[0]}`)
        }
    }
    return errors
}

async function postLaunch(frame) {
    const cookies = frame.cookies || []
    const urls = frame.startUrls || []
    if (!cookies.length && !urls.length) return
    const result = { event: 'post', cookies: 0, errors: [] }
    try {
        await withContext(async (ctx) => {
            if (cookies.length) {
                try {
                    await ctx.addCookies(cookies)
                    result.cookies = cookies.length
                } catch (e) {
                    result.errors.push('cookies: ' + e.message.split('\n')[0])
                }
            }
            if (urls.length) result.errors.push(...await openUrls(ctx, urls, true))
        })
    } catch (e) {
        result.errors.push(e.message.split('\n')[0])
    }
    emit(result)
}

async function command(msg) {
    const reply = { event: 'reply', id: msg.id }
    try {
        if (msg.cmd === 'cookies') {
            reply.cookies = await withContext((ctx) => ctx.cookies())
        } else if (msg.cmd === 'add_cookies') {
            await withContext((ctx) => ctx.addCookies(msg.cookies || []))
            reply.ok = true
        } else if (msg.cmd === 'open') {
            reply.errors = await withContext((ctx) => openUrls(ctx, msg.urls || [], false))
        } else {
            throw new Error('unknown command ' + msg.cmd)
        }
    } catch (e) {
        reply.error = e.message.split('\n')[0]
    }
    emit(reply)
}

async function start(frame) {
    try {
        server = await playwright.firefox.launchServer(frame.options)
    } catch (e) {
        emit({ event: 'error', message: String((e && e.message) || e) })
        process.exit(2)
    }
    server.on('close', (code, signal) => {
        emit({ event: 'closed', code, signal })
        process.exit(0)
    })
    const proc = server.process()
    emit({ event: 'ready', wsEndpoint: server.wsEndpoint(), pid: proc ? proc.pid : null })
    if (closing) return shutdown()
    await postLaunch(frame)
}

lines.on('line', (line) => {
    if (firstLine === null) {
        firstLine = line
        let frame
        try {
            frame = JSON.parse(Buffer.from(line, 'base64').toString())
        } catch (e) {
            emit({ event: 'error', message: 'bad launch frame: ' + e.message })
            process.exit(2)
        }
        start(frame)
        return
    }
    if (!line.trim()) return
    let msg
    try { msg = JSON.parse(line) } catch (e) { return }
    if (!server) return emit({ event: 'reply', id: msg.id, error: 'browser not ready' })
    command(msg)
})
lines.on('close', shutdown)
process.on('SIGTERM', shutdown)
process.on('SIGINT', shutdown)
