// Preload for the Yuuka Pet shell.
//
// Exposes a minimal, safe IPC bridge for window controls, click-through,
// outfit switching, and mouse-tracking gaze.
//
// ASCII-only source.

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('yuukaShell', {
  minimize: () => ipcRenderer.send('yuuka:minimize'),
  hideToTray: () => ipcRenderer.send('yuuka:hide'),
  close: () => ipcRenderer.send('yuuka:hide'),
  quit: () => ipcRenderer.send('yuuka:quit'),
  openConsole: () => ipcRenderer.send('yuuka:open-console'),
  setIgnoreMouse: (ignore) => ipcRenderer.send('yuuka:ignore-mouse', !!ignore),
  dragStart: () => ipcRenderer.send('yuuka:drag-start'),
  dragEnd: () => ipcRenderer.send('yuuka:drag-end'),
  getSize: () => ipcRenderer.sendSync('yuuka:get-size'),
  onSetOutfit: (cb) => ipcRenderer.on('yuuka:set-outfit', (_e, outfit) => cb(outfit)),
  onCursor: (cb) => ipcRenderer.on('yuuka:cursor', (_e, pos) => cb(pos)),
  onClickThroughMode: (cb) => ipcRenderer.on('yuuka:clickthrough-mode', (_e, enabled) => cb(enabled)),
  onFocusChat: (cb) => ipcRenderer.on('yuuka:focus-chat', () => cb()),
  onToggleVoice: (cb) => ipcRenderer.on('yuuka:toggle-voice', () => cb()),
  // Native Control Center window controls
  winMinimize: () => ipcRenderer.send('console:minimize'),
  winToggleMax: () => ipcRenderer.send('console:toggle-max'),
  winClose: () => ipcRenderer.send('console:close'),
  petSetOutfit: (outfit) => ipcRenderer.send('console:set-outfit', outfit),
  petToggleShow: () => ipcRenderer.send('console:toggle-pet'),
  petResetPos: () => ipcRenderer.send('console:reset-pos'),
});
