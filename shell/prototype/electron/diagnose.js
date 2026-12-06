// Diagnostic probe: open the prototype renderer and record every console
// message, page error, and failed request to a FILE.
//
// Why a file: on Windows an Electron GUI process has no console attached, so
// console.log from the main process is silently discarded when launched from a
// script. Redirecting stdout does not help. Writing to disk is the only
// reliable channel.
//
// ASCII-only source.

const { app, BrowserWindow } = require('electron');
const fs = require('fs');
const path = require('path');

const URL = process.env.YUUKA_URL || 'http://127.0.0.1:8765/';
const OUT = path.join(__dirname, 'diagnose-result.json');

const rec = { startedAt: new Date().toISOString(), url: URL, log: [], page: null };

function log() {
  const line = Array.prototype.slice.call(arguments).join(' ');
  rec.log.push(line);
}

function flush() {
  try { fs.writeFileSync(OUT, JSON.stringify(rec, null, 2), 'utf-8'); } catch (e) {}
}

app.commandLine.appendSwitch('enable-transparent-visuals');

app.whenReady().then(async () => {
  const win = new BrowserWindow({
    width: 460, height: 660, show: true, frame: false, transparent: true,
    backgroundColor: '#00000000',
    webPreferences: { contextIsolation: true, nodeIntegration: false },
  });

  win.webContents.on('console-message', (_e, level, message, line, source) => {
    log('[console]', message, '(' + source + ':' + line + ')');
    flush();
  });
  win.webContents.on('did-fail-load', (_e, code, desc, url) => {
    log('[did-fail-load]', code, desc, url); flush();
  });
  win.webContents.on('render-process-gone', (_e, d) => {
    log('[renderer-gone]', JSON.stringify(d)); flush();
  });
  win.webContents.session.webRequest.onCompleted((d) => {
    if (d.url.indexOf('127.0.0.1') >= 0) {
      log('[req]', d.statusCode, d.url.replace('http://127.0.0.1:8765', ''));
      flush();
    }
  });
  win.webContents.session.webRequest.onErrorOccurred((d) => {
    log('[req-err]', d.error, d.url); flush();
  });

  await new Promise((r) => setTimeout(r, 8000));

  try {
    rec.page = await win.webContents.executeJavaScript(`(function(){
      try {
        var c = document.querySelector('canvas');
        var gl = c && (c.getContext('webgl2') || c.getContext('webgl'));
        return {
          href: location.href,
          canvas: c ? (c.width + 'x' + c.height) : null,
          hasWebGL: !!gl,
          msg: (document.getElementById('msg')||{}).textContent,
          hint: (document.getElementById('hint')||{}).textContent,
          bubbleShown: document.getElementById('bubble').classList.contains('show'),
          bodyBg: getComputedStyle(document.body).backgroundColor,
          debug: window.__yuukaDebug || null
        };
      } catch (e) { return { error: e.message }; }
    })()`);
  } catch (e) {
    rec.page = { error: 'executeJavaScript failed: ' + e.message };
  }

  flush();
  await new Promise((r) => setTimeout(r, 500));
  app.quit();
});

process.on('uncaughtException', (err) => {
  log('[uncaught]', String(err && err.stack || err));
  flush();
});
