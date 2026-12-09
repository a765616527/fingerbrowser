// Renders ../web/public/favicon.svg to build/icon.png (512x512, transparent corners).
// Run: xvfb-run -a npx electron scripts/render_icon.js --no-sandbox
const { app, BrowserWindow } = require('electron')
const fs = require('fs')
const path = require('path')

app.disableHardwareAcceleration()
app.whenReady().then(async () => {
  const svg = fs.readFileSync(path.join(__dirname, '..', '..', 'web', 'public', 'favicon.svg'), 'utf8')
  const html = `<html><body style="margin:0;background:transparent"><img src="data:image/svg+xml;base64,${Buffer.from(svg).toString('base64')}" width="512" height="512" style="display:block"></body></html>`
  const win = new BrowserWindow({ width: 512, height: 512, show: false, transparent: true, frame: false,
    webPreferences: { offscreen: true } })
  await win.loadURL('data:text/html;base64,' + Buffer.from(html).toString('base64'))
  await new Promise((r) => setTimeout(r, 500))
  const image = await win.webContents.capturePage({ x: 0, y: 0, width: 512, height: 512 })
  fs.writeFileSync(path.join(__dirname, '..', 'build', 'icon.png'), image.resize({ width: 512, height: 512 }).toPNG())
  app.quit()
})
