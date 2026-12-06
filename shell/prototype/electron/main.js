// Yuuka Pet shell - transparent desktop companion window with system tray,
// saved window position, dynamic click-through, outfit menu, and gaze cursor feed.
//
// ASCII-only source.

const { app, BrowserWindow, Menu, Tray, globalShortcut, ipcMain, nativeImage, screen, shell } = require('electron');
const fs = require('fs');
const http = require('http');
const path = require('path');

const SERVER_URL = process.env.YUUKA_URL || 'http://127.0.0.1:18765/';
const WIN_W = Number(process.env.YUUKA_W || 330);
const WIN_H = Number(process.env.YUUKA_H || 490);
const ICON_PATH = path.join(__dirname, '..', '..', '..', 'tools', 'launcher', 'yuuka.ico');
const POS_PATH = path.join(__dirname, '..', '..', '..', 'core', 'data', 'memory', 'window_pos.json');

let mainWindow = null;
let consoleWindow = null;
let tray = null;
let isQuitting = false;
let clickThroughEnabled = true;
let autostartEnabled = false;
let currentOutfit = 'original';
let cursorTimer = null;

function syncAutostartFromServer() {
  try {
    const u = new URL('/api/state', SERVER_URL);
    http.get({ hostname: u.hostname, port: u.port, path: u.pathname, timeout: 1500 }, (res) => {
      let body = '';
      res.on('data', (c) => { body += c; });
      res.on('end', () => {
        try {
          const d = JSON.parse(body);
          if (typeof d.autostart === 'boolean') autostartEnabled = d.autostart;
          if (d.outfit) currentOutfit = d.outfit;
          rebuildTrayMenu();
        } catch (e) {}
      });
    }).on('error', () => {});
  } catch (e) {}
}

// Single-instance lock: clicking YuukaPet.exe again brings her back from tray.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
    }
  });
}

function defaultPos() {
  const area = screen.getPrimaryDisplay().workArea;
  return {
    x: Math.round(area.x + area.width - WIN_W - 24),
    y: Math.round(area.y + area.height - WIN_H - 8),
  };
}

function loadSavedPos() {
  try {
    const data = JSON.parse(fs.readFileSync(POS_PATH, 'utf-8'));
    if (typeof data.x === 'number' && typeof data.y === 'number') {
      // Ensure the saved coordinates still overlap some connected display
      const disp = screen.getDisplayNearestPoint({ x: data.x + WIN_W / 2, y: data.y + WIN_H / 2 });
      const a = disp.workArea;
      const x = Math.max(a.x - WIN_W + 80, Math.min(a.x + a.width - 80, Math.round(data.x)));
      const y = Math.max(a.y, Math.min(a.y + a.height - 80, Math.round(data.y)));
      return { x, y };
    }
  } catch (e) {}
  return defaultPos();
}

function savePos(x, y) {
  try {
    fs.mkdirSync(path.dirname(POS_PATH), { recursive: true });
    fs.writeFileSync(POS_PATH, JSON.stringify({ x, y }), 'utf-8');
  } catch (e) {}
}

function postJson(urlPath, payload) {
  try {
    const u = new URL(urlPath, SERVER_URL);
    const body = Buffer.from(JSON.stringify(payload || {}), 'utf-8');
    const req = http.request({
      hostname: u.hostname, port: u.port, path: u.pathname, method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Content-Length': body.length },
      timeout: 1500,
    });
    req.on('error', () => {});
    req.write(body);
    req.end();
  } catch (e) {}
}

function setOutfit(outfit) {
  currentOutfit = outfit;
  postJson('/api/outfit', { outfit });
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('yuuka:set-outfit', outfit);
  }
  rebuildTrayMenu();
}

function rebuildTrayMenu() {
  if (!tray) return;
  const visible = mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible();
  const menu = Menu.buildFromTemplate([
    {
      label: visible ? '隐藏优香到托盘' : '显示优香',
      click: () => toggleWindow(),
    },
    {
      label: '打开优香控制中心',
      click: () => openConsoleWindow(),
    },
    { type: 'separator' },
    {
      label: '换装（3 套官方模型）',
      submenu: [
        { label: '原皮 · 千禧年制服', type: 'radio', checked: currentOutfit === 'original', click: () => setOutfit('original') },
        { label: '睡衣 · Pajama', type: 'radio', checked: currentOutfit === 'pajama', click: () => setOutfit('pajama') },
        { label: '体操服 · Sportswear', type: 'radio', checked: currentOutfit === 'sportswear', click: () => setOutfit('sportswear') },
      ],
    },
    {
      label: '空白区域点击穿透',
      type: 'checkbox',
      checked: clickThroughEnabled,
      click: (item) => {
        clickThroughEnabled = !!item.checked;
        if (!clickThroughEnabled && mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.setIgnoreMouseEvents(false);
        }
        if (mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.webContents.send('yuuka:clickthrough-mode', clickThroughEnabled);
        }
      },
    },
    {
      label: '开机自动启动',
      type: 'checkbox',
      checked: autostartEnabled,
      click: (item) => {
        autostartEnabled = !!item.checked;
        postJson('/api/features', { autostart: autostartEnabled });
        rebuildTrayMenu();
      },
    },
    {
      label: '重置位置到右下角',
      click: () => {
        if (!mainWindow || mainWindow.isDestroyed()) return;
        const p = defaultPos();
        mainWindow.setPosition(p.x, p.y);
        savePos(p.x, p.y);
        mainWindow.show();
      },
    },
    { type: 'separator' },
    {
      label: '彻底退出优香桌宠',
      click: () => {
        isQuitting = true;
        app.quit();
      },
    },
  ]);
  tray.setContextMenu(menu);
}

function openConsoleWindow() {
  if (consoleWindow && !consoleWindow.isDestroyed()) {
    if (consoleWindow.isMinimized()) consoleWindow.restore();
    consoleWindow.show();
    consoleWindow.focus();
    return;
  }
  consoleWindow = new BrowserWindow({
    width: 1080,
    height: 700,
    minWidth: 880,
    minHeight: 580,
    icon: ICON_PATH,
    frame: false,
    transparent: false,
    backgroundColor: '#ffffff',
    show: false,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      preload: path.join(__dirname, 'preload.js'),
    },
  });
  consoleWindow.once('ready-to-show', () => {
    consoleWindow.show();
    consoleWindow.focus();
  });
  consoleWindow.on('closed', () => { consoleWindow = null; });
  consoleWindow.loadURL(SERVER_URL.replace(/\/+$/, '') + '/console');
}

function toggleWindow() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isVisible()) {
    mainWindow.hide();
  } else {
    mainWindow.show();
    mainWindow.focus();
  }
  rebuildTrayMenu();
}

function createTray() {
  try {
    const img = nativeImage.createFromPath(ICON_PATH);
    tray = new Tray(img);
    tray.setToolTip('早濑优香桌宠 · Yuuka Pet');
    tray.on('click', () => toggleWindow());
    rebuildTrayMenu();
  } catch (e) {
    console.error('[shell] tray init failed:', e);
  }
}

function createWindow() {
  const pos = loadSavedPos();

  mainWindow = new BrowserWindow({
    width: WIN_W,
    height: WIN_H,
    x: pos.x,
    y: pos.y,
    icon: ICON_PATH,
    frame: false,
    transparent: true,
    resizable: false,
    maximizable: false,
    minimizable: true,
    fullscreenable: false,
    hasShadow: false,
    skipTaskbar: false,
    alwaysOnTop: true,
    backgroundColor: '#00000000',
    show: false,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      backgroundThrottling: false,
      preload: path.join(__dirname, 'preload.js'),
    },
  });

  mainWindow.setAlwaysOnTop(true, 'screen-saver');

  // Persist dragged position (debounced)
  let saveTimer = null;
  mainWindow.on('moved', () => {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      if (!mainWindow || mainWindow.isDestroyed()) return;
      const [x, y] = mainWindow.getPosition();
      savePos(x, y);
    }, 300);
  });

  // Closing the window hides to tray (keeping TTS warm for 0.1s reopen) unless quitting
  mainWindow.on('close', (e) => {
    if (!isQuitting && tray) {
      e.preventDefault();
      mainWindow.hide();
      rebuildTrayMenu();
    }
  });

  ipcMain.on('yuuka:minimize', () => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.minimize();
  });
  ipcMain.on('yuuka:hide', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      if (tray) {
        mainWindow.hide();
        rebuildTrayMenu();
      } else {
        isQuitting = true;
        mainWindow.close();
      }
    }
  });
  ipcMain.on('yuuka:quit', () => {
    isQuitting = true;
    app.quit();
  });
  ipcMain.on('yuuka:open-console', () => {
    openConsoleWindow();
  });
  ipcMain.on('console:minimize', () => {
    if (consoleWindow && !consoleWindow.isDestroyed()) consoleWindow.minimize();
  });
  ipcMain.on('console:toggle-max', () => {
    if (!consoleWindow || consoleWindow.isDestroyed()) return;
    if (consoleWindow.isMaximized()) consoleWindow.unmaximize();
    else consoleWindow.maximize();
  });
  ipcMain.on('console:close', () => {
    if (consoleWindow && !consoleWindow.isDestroyed()) consoleWindow.close();
  });
  ipcMain.on('console:set-outfit', (_e, outfit) => {
    if (outfit) setOutfit(outfit);
  });
  ipcMain.on('console:toggle-pet', () => {
    toggleWindow();
  });
  ipcMain.on('console:reset-pos', () => {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    const p = defaultPos();
    mainWindow.setPosition(p.x, p.y);
    savePos(p.x, p.y);
    mainWindow.show();
  });
  ipcMain.on('yuuka:ignore-mouse', (_e, ignore) => {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    if (!clickThroughEnabled) {
      mainWindow.setIgnoreMouseEvents(false);
      return;
    }
    mainWindow.setIgnoreMouseEvents(!!ignore, { forward: true });
  });
  // Silky-smooth 60fps main-process cursor-pinned drag (never loses cursor,
  // never inflates window size on Windows High-DPI scaling!)
  let dragTimer = null;
  let dragStartCursor = null;
  let dragStartBounds = null;
  function stopNativeDrag() {
    if (dragTimer) {
      clearInterval(dragTimer);
      dragTimer = null;
      if (mainWindow && !mainWindow.isDestroyed()) {
        const b = mainWindow.getBounds();
        savePos(b.x, b.y);
      }
    }
  }
  ipcMain.on('yuuka:drag-start', () => {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    stopNativeDrag();
    dragStartCursor = screen.getCursorScreenPoint();
    dragStartBounds = mainWindow.getBounds();
    dragTimer = setInterval(() => {
      if (!mainWindow || mainWindow.isDestroyed()) { stopNativeDrag(); return; }
      const cur = screen.getCursorScreenPoint();
      mainWindow.setBounds({
        x: Math.round(dragStartBounds.x + (cur.x - dragStartCursor.x)),
        y: Math.round(dragStartBounds.y + (cur.y - dragStartCursor.y)),
        width: WIN_W,
        height: WIN_H,
      });
    }, 16);
  });
  ipcMain.on('yuuka:drag-end', () => {
    stopNativeDrag();
  });
  mainWindow.on('blur', () => {
    stopNativeDrag();
  });
  ipcMain.on('yuuka:get-size', (event) => {
    if (!mainWindow || mainWindow.isDestroyed()) {
      event.returnValue = { width: WIN_W, height: WIN_H };
      return;
    }
    const b = mainWindow.getBounds();
    event.returnValue = { width: b.width, height: b.height };
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: 'deny' };
  });

  mainWindow.once('ready-to-show', () => {
    // Ignore cache on startup so shader/UI updates always take effect immediately
    mainWindow.webContents.session.clearCache().catch(() => {});
    mainWindow.show();
    syncAutostartFromServer();
    rebuildTrayMenu();
  });

  // Lightweight 20Hz cursor feed so Yuuka's eyes/head gently follow the mouse
  // even when clicking through or working in other apps.
  cursorTimer = setInterval(() => {
    if (!mainWindow || mainWindow.isDestroyed() || !mainWindow.isVisible()) return;
    try {
      const pt = screen.getCursorScreenPoint();
      const b = mainWindow.getBounds();
      const nx = (pt.x - (b.x + b.width * 0.5)) / 500;
      const ny = (pt.y - (b.y + b.height * 0.42)) / 420;
      mainWindow.webContents.send('yuuka:cursor', {
        x: Math.max(-1, Math.min(1, nx)),
        y: Math.max(-1, Math.min(1, ny)),
        inside: pt.x >= b.x && pt.x <= b.x + b.width && pt.y >= b.y && pt.y <= b.y + b.height,
      });
    } catch (e) {}
  }, 50);

  let attempts = 0;
  const load = () => {
    attempts += 1;
    mainWindow.loadURL(SERVER_URL).catch(() => {
      if (attempts < 40) setTimeout(load, 500);
    });
  };
  load();

  mainWindow.webContents.on('did-fail-load', (_e, code, desc) => {
    console.error('[shell] load failed', code, desc);
    if (attempts < 40) setTimeout(load, 500);
  });

  mainWindow.webContents.on('render-process-gone', (_e, details) => {
    console.error('[shell] renderer gone:', details);
  });

  mainWindow.on('closed', () => {
    if (cursorTimer) clearInterval(cursorTimer);
    mainWindow = null;
  });
}

app.commandLine.appendSwitch('enable-transparent-visuals');

app.whenReady().then(() => {
  try {
    const { session } = require('electron');
    session.defaultSession.setPermissionRequestHandler((_wc, permission, cb) => {
      if (permission === 'media' || permission === 'audioCapture') return cb(true);
      cb(false);
    });
  } catch (e) {}
  createTray();
  createWindow();
  // Global hotkey Alt+Y: summon Yuuka & open compact chat capsule from anywhere!
  try {
    globalShortcut.register('Alt+Y', () => {
      if (!mainWindow || mainWindow.isDestroyed()) return;
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.setIgnoreMouseEvents(false);
      mainWindow.focus();
      mainWindow.webContents.send('yuuka:focus-chat');
      rebuildTrayMenu();
    });
  } catch (e) {
    console.error('[shell] globalShortcut Alt+Y failed:', e);
  }
  // Global hotkey Alt+V: toggle hands-free local SenseVoice-Small voice input!
  try {
    globalShortcut.register('Alt+V', () => {
      if (!mainWindow || mainWindow.isDestroyed()) return;
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.setIgnoreMouseEvents(false);
      mainWindow.focus();
      mainWindow.webContents.send('yuuka:toggle-voice');
      rebuildTrayMenu();
    });
  } catch (e) {
    console.error('[shell] globalShortcut Alt+V failed:', e);
  }
});

app.on('will-quit', () => {
  try { globalShortcut.unregisterAll(); } catch (e) {}
});

app.on('before-quit', () => {
  isQuitting = true;
  if (cursorTimer) clearInterval(cursorTimer);
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin' && isQuitting) app.quit();
});
