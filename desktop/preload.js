// The small, fixed set of desktop features the management UI may use.
const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('desktop', {
  platform: process.platform,
  minimize: () => ipcRenderer.invoke('win:minimize'),
  toggleMaximize: () => ipcRenderer.invoke('win:toggleMaximize'),
  close: () => ipcRenderer.invoke('win:close'),
  isMaximized: () => ipcRenderer.invoke('win:isMaximized'),
  onMaximizedChange: (cb) => ipcRenderer.on('win:maximized', (_e, value) => cb(!!value)),
  pickFolder: (defaultPath) => ipcRenderer.invoke('dialog:pickFolder', defaultPath),
  openPath: (p) => ipcRenderer.invoke('shell:openPath', p),
  restartBackend: () => ipcRenderer.invoke('app:restartBackend'),
  version: () => ipcRenderer.invoke('app:version'),
})
