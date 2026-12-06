// End-to-end driver for the prototype: open the window, send a real chat
// message through the UI, wait for Yuuka to answer, then keep the window open
// so an external screenshot can capture the bubble.
//
// This is the verification step for the whole prototype slice:
//   typing -> server -> brain -> contract -> TTS -> audio -> bubble
//
// Writes progress to drive-result.json because an Electron GUI process has no
// console on Windows.
//
// ASCII-only source.

const fs = require('fs');
const path = require('path');

const OUT = path.join(__dirname, 'drive-result.json');
const rec = { startedAt: new Date().toISOString(), log: [], result: null };
function flush() {
  try { fs.writeFileSync(OUT, JSON.stringify(rec, null, 2), 'utf-8'); } catch (e) {}
}
function log() {
  rec.log.push(Array.prototype.slice.call(arguments).join(' '));
  flush();
}

const { app, BrowserWindow } = require('electron');

const URL = process.env.YUUKA_URL || 'http://127.0.0.1:8765/';
const PROMPT = process.env.YUUKA_PROMPT || '\u4f18\u9999\uff0c\u6211\u4eca\u5929\u53c8\u6c2a\u91d1\u4e86\u3002';
const HOLD_MS = Number(process.env.YUUKA_HOLD_MS || 25000);

app.commandLine.appendSwitch('enable-transparent-visuals');

log('starting; prompt =', PROMPT);

app.whenReady().then(async () => {
  const win = new BrowserWindow({
    width: 460, height: 660,
    x: Number(process.env.YUUKA_X || 100),
    y: Number(process.env.YUUKA_Y || 100),
    frame: false, transparent: true, backgroundColor: '#00000000',
    resizable: false, maximizable: false, hasShadow: false,
    alwaysOnTop: true, show: false,
    webPreferences: {
      contextIsolation: true, nodeIntegration: false,
      // Without this the window counts as occluded when it is not focused, and
      // Chromium throttles requestAnimationFrame to zero: the render loop stops,
      // the canvas is never painted, and the frame stays fully transparent while
      // offscreen rendering (used by the camera fit) still works. That looked
      // exactly like "the model failed to load".
      backgroundThrottling: false,
    },
  });
  win.setAlwaysOnTop(true, 'screen-saver');
  win.once('ready-to-show', () => win.show());
  win.webContents.on('console-message', function () {
    var a = Array.prototype.slice.call(arguments);
    var m = typeof a[2] === 'string' ? a[2] : (a[1] && a[1].message);
    if (m && m.indexOf('Security Warning') < 0) log('[console]', String(m));
  });
  win.webContents.on('render-process-gone', (_e, d) => log('[gone]', JSON.stringify(d)));

  await win.loadURL(URL + '?cachebust=' + Date.now());
  log('page loaded');

  // wait for the model and the server to be ready
  const ready = await win.webContents.executeJavaScript(`
    new Promise((resolve) => {
      let n = 0;
      const t = setInterval(() => {
        n++;
        const d = window.__yuukaDebug || {};
        const sendable = typeof window.__yuukaSend === 'function';
        if (d.modelLoaded && sendable) { clearInterval(t); resolve('ready after ' + n + ' polls'); }
        if (n > 120) { clearInterval(t); resolve('TIMEOUT modelLoaded=' + d.modelLoaded); }
      }, 250);
    })
  `);
  log('readiness:', ready);

  log('sending message through the UI');
  const t0 = Date.now();
  // __yuukaSend resolves when the whole turn (including audio playback) is done
  const sendResult = await win.webContents.executeJavaScript(
    'window.__yuukaSend(' + JSON.stringify(PROMPT) + ').then(function(){return "done";})' +
    '.catch(function(e){return "ERR " + e.message;})'
  );
  const ms = Date.now() - t0;
  log('send finished in', ms, 'ms ->', sendResult);

  // read back what the page shows
  rec.result = await win.webContents.executeJavaScript(`
    (function(){
      var b = document.getElementById('bubble');
      return {
        bubbleShown: b.classList.contains('show'),
        bubbleLeft: b.style.left,
        bubbleTop: b.style.top,
        zh: (document.getElementById('zh')||{}).textContent,
        ja: (document.getElementById('ja')||{}).textContent,
        status: (document.getElementById('msg')||{}).textContent,
        fit: (window.__yuukaDebug||{}).fit || null
      };
    })()
  `);
  log('page state:', JSON.stringify(rec.result));

  log('holding window for screenshot');
  await new Promise((r) => setTimeout(r, HOLD_MS));
  log('done');
  app.quit();
}).catch((e) => {
  log('FATAL', String((e && e.stack) || e));
  app.quit();
});
