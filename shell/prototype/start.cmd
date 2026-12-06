@echo off
REM =====================================================================
REM  Yuuka Pet - minimal prototype launcher
REM
REM  Starts the local Python server (brain + TTS + renderer) and then the
REM  transparent Electron window that shows Yuuka and talks to her.
REM
REM  Two processes on purpose: the renderer can be opened in an ordinary
REM  browser at http://127.0.0.1:8765/ for debugging, which is impossible
REM  when the UI is baked into the shell.
REM
REM  Keep this file ASCII-only: cmd.exe reads it in the console codepage,
REM  so non-ASCII bytes here would be mangled.
REM =====================================================================

setlocal enabledelayedexpansion

set PY=D:\dev\venvs\gsv\Scripts\python.exe
set HERE=%~dp0
set SERVER=%HERE%server.py
set SHELL=%HERE%electron
set PORT=18765
set URL=http://127.0.0.1:%PORT%/
set YUUKA_URL=%URL%

REM Electron refuses to behave as a desktop app when this is set: it makes
REM require('electron') return a path string instead of the API object, so
REM `app` is undefined and the window never opens.
set ELECTRON_RUN_AS_NODE=
set ELECTRON_DISABLE_SECURITY_WARNINGS=1
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

echo.
echo   ============================================================
echo     Yuuka Pet  -  prototype
echo   ============================================================
echo.

if not exist "%PY%" (
  echo   [X] python not found:
  echo       %PY%
  pause
  exit /b 1
)

REM --- locate electron: first match wins -------------------------------
set ELECTRON=
for %%P in (
  "%HERE%electron\dist\electron.exe"
  "D:\dev\yuuka-shell\electron\dist\electron.exe"
  "D:\dev\electron-probe\node_modules\electron\dist\electron.exe"
  "D:\dev\electron\electron.exe"
) do (
  if not defined ELECTRON if exist %%P set ELECTRON=%%~P
)

if not defined ELECTRON (
  echo   [X] electron.exe not found. Looked in:
  echo       %HERE%electron\dist\
  echo       D:\dev\yuuka-shell\electron\dist\
  echo       D:\dev\electron-probe\node_modules\electron\dist\
  echo       D:\dev\electron\
  echo.
  echo   The renderer still works in a browser: start the server and open
  echo       %URL%
  echo   Install notes are in docs\spike\S4-??????.md
  pause
  exit /b 1
)
echo   electron: !ELECTRON!

REM --- reuse an already running Yuuka server (verify service id) ---------
set ALREADY=
for /f "tokens=*" %%A in ('powershell -NoProfile -Command "try{$j=(Invoke-RestMethod -TimeoutSec 3 '%URL%api/health'); if($j.service -eq 'yuuka-pet'){'OK'}}catch{''}"') do set ALREADY=%%A

if "!ALREADY!"=="OK" (
  echo   [i] yuuka-pet server already running on %PORT%, reusing it
  goto :launch
)

echo   [1/2] starting the local server on port %PORT% (first start loads the model)...
start "Yuuka server" /min "%PY%" "%SERVER%" --port %PORT%

REM No readiness polling here on purpose. An earlier version polled
REM /api/health from inside a FOR /F loop and never returned: the nested
REM quotes plus the escaped pipe made PowerShell fail, so the launcher sat
REM waiting forever with the server already up. The page itself polls
REM /api/health and shows "waking Yuuka up" until the models are ready, so all
REM the launcher needs is for the port to be listening - which the server does
REM immediately, before it loads anything.
echo   [2/2] starting the window (it shows its own warm-up progress)...
timeout /t 3 /nobreak >nul

:launch
echo.
echo   launching the window...
echo.
echo   ------------------------------------------------------------
echo     drag the top of the window to move her
echo     type in the box at the bottom, Enter to send
echo     close the window to exit
echo   ------------------------------------------------------------
echo.

"!ELECTRON!" "%SHELL%"

echo.
echo   window closed.
echo   The server is still running in a minimised console window.
echo   Close that window (or run  taskkill /IM python.exe /F  ) to stop it.
echo.
pause
