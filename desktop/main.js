// FingerBrowser desktop shell: one window around the local management UI.

const { app, BrowserWindow, Menu, Tray, dialog, ipcMain, nativeImage, shell } = require('electron')
const fs = require('fs')
const path = require('path')
const { Backend } = require('./backend')

const isMac = process.platform === 'darwin'
const ICON = path.join(__dirname, 'build', 'icon.png')

if (!app.requestSingleInstanceLock()) {
  app.quit()
  process.exit(0)
}

const backend = new Backend()
let win = null
let tray = null
let quitting = false
let backendUrl = null

function showWindow() {
  if (!win) return
  if (win.isMinimized()) win.restore()
  win.show()
  win.focus()
}

function createWindow() {
  win = new BrowserWindow({
    width: 1320,
    height: 840,
    minWidth: 1040,
    minHeight: 640,
    show: false,
    title: 'FingerBrowser',
    icon: ICON,
    backgroundColor: '#eef0f2',
    frame: isMac,
    titleBarStyle: isMac ? 'hiddenInset' : undefined,
    trafficLightPosition: isMac ? { x: 16, y: 13 } : undefined,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
    },
  })
  Menu.setApplicationMenu(isMac ? Menu.buildFromTemplate([{ role: 'appMenu' }, { role: 'editMenu' }, { role: 'windowMenu' }]) : null)

  win.once('ready-to-show', () => win.show())
  win.on('maximize', () => win.webContents.send('win:maximized', true))
  win.on('unmaximize', () => win.webContents.send('win:maximized', false))

  // Only the local UI runs inside the window; any other link opens in the system browser.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url)
    return { action: 'deny' }
  })
  win.webContents.on('will-navigate', (event, url) => {
    if (backendUrl && url.startsWith(backendUrl)) return
    if (url.startsWith('file:')) return
    event.preventDefault()
    if (/^https?:\/\//i.test(url)) shell.openExternal(url)
  })
  win.webContents.on('before-input-event', (_e, input) => {
    if (input.type === 'keyDown' && (input.key === 'F12' || (input.control && input.shift && input.key === 'I'))) {
      win.webContents.toggleDevTools()
    }
  })

  win.on('close', async (event) => {
    if (quitting) return
    event.preventDefault()
    const running = await backend.runningCount()
    if (!running) return quit()
    const { response } = await dialog.showMessageBox(win, {
      type: 'question',
      title: 'FingerBrowser',
      message: `还有 ${running} 个环境在运行`,
      detail: '退出软件会同时关闭这些浏览器窗口。也可以把软件收到系统托盘，环境继续运行。',
      buttons: ['收到托盘', '退出并关闭环境', '取消'],
      defaultId: 0,
      cancelId: 2,
      noLink: true,
    })
    if (response === 0) {
      ensureTray()
      win.hide()
    } else if (response === 1) {
      quit()
    }
  })

  win.loadFile(path.join(__dirname, 'loading.html'))
}

function ensureTray() {
  if (tray) return
  const image = nativeImage.createFromPath(ICON).resize({ width: isMac ? 18 : 16, height: isMac ? 18 : 16 })
  tray = new Tray(image)
  tray.setToolTip('FingerBrowser')
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: '显示主窗口', click: showWindow },
    { type: 'separator' },
    { label: '退出', click: () => quit() },
  ]))
  tray.on('click', showWindow)
}

async function startBackend() {
  try {
    backendUrl = await backend.start()
    await win.loadURL(backendUrl + '/')
  } catch (err) {
    const choice = dialog.showMessageBoxSync(win, {
      type: 'error',
      title: 'FingerBrowser',
      message: '后台服务没有启动',
      detail: `${err.message}\n\n日志：${backend.logFile}\n\n${backend.tail(15)}`,
      buttons: ['重试', '打开日志文件夹', '退出'],
      defaultId: 0,
      noLink: true,
    })
    if (choice === 0) return startBackend()
    if (choice === 1) shell.openPath(path.dirname(backend.logFile))
    quit()
  }
}

async function restartBackend() {
  await win.loadFile(path.join(__dirname, 'loading.html'))
  await backend.stop()
  await startBackend()
}

backend.onUnexpectedExit(async (code) => {
  if (quitting || !win) return
  const { response } = await dialog.showMessageBox(win, {
    type: 'error',
    title: 'FingerBrowser',
    message: '后台服务意外退出',
    detail: `退出码 ${code}。日志：${backend.logFile}\n\n${backend.tail(12)}`,
    buttons: ['重新启动', '退出'],
    defaultId: 0,
    noLink: true,
  })
  if (response === 0) restartBackend()
  else quit()
})

let quitPromise = null
function quit() {
  if (!quitPromise) {
    quitting = true
    quitPromise = (async () => {
      if (win && !win.isDestroyed()) win.hide()
      await backend.stop()
      if (tray) tray.destroy()
      app.exit(0)
    })()
  }
  return quitPromise
}

// --------------------------------------------------------------- bridge
ipcMain.handle('win:minimize', () => win?.minimize())
ipcMain.handle('win:toggleMaximize', () => (win?.isMaximized() ? win.unmaximize() : win?.maximize()))
ipcMain.handle('win:close', () => win?.close())
ipcMain.handle('win:isMaximized', () => !!win?.isMaximized())
ipcMain.handle('dialog:pickFolder', async (_e, defaultPath) => {
  let start = typeof defaultPath === 'string' ? defaultPath : undefined
  while (start && !fs.existsSync(start) && path.dirname(start) !== start) start = path.dirname(start)
  const res = await dialog.showOpenDialog(win, {
    title: '选择文件夹',
    defaultPath: start,
    properties: ['openDirectory', 'createDirectory', 'promptToCreate'],
  })
  return res.canceled ? null : res.filePaths[0]
})
ipcMain.handle('shell:openPath', async (_e, p) => {
  if (typeof p === 'string' && path.isAbsolute(p) && fs.existsSync(p) && fs.statSync(p).isDirectory()) {
    return shell.openPath(p)
  }
  return 'not a folder'
})
ipcMain.handle('app:restartBackend', () => restartBackend())
ipcMain.handle('app:version', () => app.getVersion())

// ---------------------------------------------------------------- start
app.on('second-instance', showWindow)
app.on('before-quit', (event) => {
  if (!quitting) {
    event.preventDefault()
    quit()
  }
})
app.on('window-all-closed', () => {})
app.on('activate', showWindow)

app.whenReady().then(() => {
  createWindow()
  startBackend()
})
