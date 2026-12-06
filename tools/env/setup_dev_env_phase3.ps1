
# =====================================================================
#  setup_dev_env_phase3.ps1
#  Installs GPT-SoVITS Python dependencies into D:\dev\venvs\gsv with the
#  Windows-specific workarounds this machine needs:
#    * torch/torchaudio from the CPU wheel index (no CUDA, no ROCm)
#    * pyopenjtalk-plus instead of pyopenjtalk (prebuilt wheel, bundled dict,
#      still imported as `import pyopenjtalk`)
#    * opencc wheel instead of the `--no-binary=opencc` source build
#    * onnxruntime-gpu dropped (the platform marker installs it on any x64
#      Windows box; v2 TTS inference does not use ONNX at all)
#    * numpy pinned below 2.0
#  ASCII-only (Windows PowerShell 5.1 reads BOM-less files as ANSI).
#  Run: powershell -NoProfile -ExecutionPolicy Bypass -File <this file>
# =====================================================================
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls11

$DEV   = 'D:\dev'
$LOG   = "$DEV\setup_p3.log"
$PROXY = 'http://127.0.0.1:7892'
$GSV   = "$DEV\GPT-SoVITS"
$PY    = "$DEV\venvs\gsv\Scripts\python.exe"
$REQ   = "$GSV\requirements.txt"
$REQ2  = "$GSV\requirements.phase3.txt"

$env:HTTP_PROXY = $PROXY
$env:HTTPS_PROXY = $PROXY
$env:PIP_CACHE_DIR = "$DEV\pypi-cache"
$env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
$env:PIP_NO_INPUT = '1'

function Log($m) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m
    Write-Host $line
    try { Add-Content -Path $LOG -Value $line -Encoding UTF8 } catch { }
}
function Run-Pip($pipArgs) {
    Log ("  $ pip " + ($pipArgs -join ' '))
    & $PY -m pip @pipArgs 2>&1 | ForEach-Object {
        $s = [string]$_
        if ($s -match 'Downloading|Installing collected|Successfully installed|ERROR|error:|FAILED|Building wheel|Attempting uninstall|WARNING: ') {
            Log ("      " + $s.Trim())
        }
    }
    Log ("      -> exit " + $LASTEXITCODE)
    return $LASTEXITCODE
}
function PyCheck($code) {
    # NOTE: do NOT use `2>&1` here. Python emits warnings on stderr, and
    # PowerShell turns those into NativeCommandError records that pollute the
    # returned string. Send stderr to $null and keep stdout only.
    $out = & $PY -c $code 2>$null
    return (($out | Out-String).Trim())
}
# Python one-liners are passed as SEPARATE ARGUMENTS to avoid nested-quote hell:
# PowerShell would otherwise interpolate { } and mangle inner quotes.
function PyCheckArgs($codeArgs) {
    $out = & $PY -c @codeArgs 2>$null
    return (($out | Out-String).Trim())
}

Log "============ PHASE 3 START ============"
Log ("python: " + (Test-Path $PY) + "   requirements: " + (Test-Path $REQ))
if (-not (Test-Path $PY)) { Log "X venv python missing, aborting"; exit 1 }
if (-not (Test-Path $REQ)) { Log "X requirements.txt missing, aborting"; exit 1 }

# ---------------------------------------------------- base pip / setuptools
Log "`n--- [0/6] pip bootstrap ---"
Run-Pip @('install', '-q', '-U', 'pip', 'setuptools', 'wheel') | Out-Null
Log ("  pip version: " + (PyCheck 'import pip;print(pip.__version__)'))

# ------------------------------------------------------------ torch (CPU)
Log "`n--- [1/6] torch / torchaudio / torchcodec (CPU wheels) ---"
$tv = PyCheck 'import torch;print(torch.__version__)'
if ($tv -match '\d+\.\d+') {
    Log ("  torch already installed: " + $tv)
} else {
    Run-Pip @('install', 'torch', 'torchaudio', 'torchcodec', '--index-url', 'https://download.pytorch.org/whl/cpu') | Out-Null
}
Log ("  " + (PyCheckArgs @('import torch;print("torch",torch.__version__,"cuda_available",torch.cuda.is_available())')))
Log ("  " + (PyCheckArgs @('import torchaudio;print("torchaudio",torchaudio.__version__)')))

# ------------------------------------- pyopenjtalk-plus (Japanese frontend)
Log "`n--- [2/6] pyopenjtalk-plus (Japanese G2P, prebuilt wheel) ---"
$jt = PyCheck 'import pyopenjtalk;print("pyopenjtalk ok")'
if ($jt -match 'ok') {
    Log "  already importable"
} else {
    Run-Pip @('install', 'pyopenjtalk-plus') | Out-Null
}
$jt2 = PyCheck 'import pyopenjtalk;print(pyopenjtalk.g2p("\u3053\u3093\u306b\u3061\u306f"))'
Log ("  g2p test: " + $jt2)

# --------------------------------------------------------------- opencc
Log "`n--- [3/6] opencc (wheel, avoid the source build) ---"
$oc = PyCheck 'import opencc;print("opencc ok")'
if ($oc -match 'ok') { Log "  already importable" }
else {
    $rc = Run-Pip @('install', 'opencc', '--only-binary', ':all:')
    if ($rc -ne 0) {
        Log "  ! no wheel; trying a source build with llvmlite/libclang"
        Run-Pip @('install', 'llvmlite') | Out-Null
        Run-Pip @('install', 'opencc', '--no-binary', 'opencc') | Out-Null
    }
}

# ----------------------------------- filtered requirements for the rest
Log "`n--- [4/6] remaining requirements (filtered) ---"
$lines = Get-Content $REQ -Encoding UTF8
$kept = New-Object System.Collections.Generic.List[string]
$dropped = New-Object System.Collections.Generic.List[string]
foreach ($ln in $lines) {
    $t = $ln.Trim()
    if ($t -eq '--no-binary=opencc')                      { $dropped.Add($t); continue }
    if ($t -match '^onnxruntime-gpu')                      { $dropped.Add($t); continue }
    if ($t -match '^onnxruntime;')                         { $dropped.Add($t); continue }
    if ($t -match '^pyopenjtalk\b')                        { $dropped.Add($t); continue }
    if ($t -match '^opencc\s*$')                           { $dropped.Add($t); continue }
    if ($t -match '^torchaudio\s*$')                       { $kept.Add($t); continue }
    $kept.Add($ln)
}
$kept | Set-Content -Path $REQ2 -Encoding UTF8
Log ("  kept {0} line(s), dropped {1}:" -f $kept.Count, $dropped.Count)
foreach ($d in $dropped) { Log ("      - " + $d) }

Run-Pip @('install', '-r', $REQ2) | Out-Null

# ------------------------------------------------ post-install repairs
Log "`n--- [5/6] post-install checks ---"
$nv = PyCheck 'import numpy;print(numpy.__version__)'
Log ("  numpy: " + $nv)
if ($nv -match '^2\.') {
    Log "  ! numpy 2.x detected, pinning back to <2.0"
    Run-Pip @('install', '"numpy<2.0"') | Out-Null
}

Log "`n--- [6/6] dependency smoke test ---"
$probe = @'
mods = ["torch","torchaudio","numpy","scipy","librosa","soundfile","transformers",
        "pyopenjtalk","jieba","pypinyin","yaml","fastapi","gradio","onnxruntime",
        "ffmpeg","ctranslate2","sentencepiece","peft","x_transformers","split_lang"]
import importlib
ok, bad = [], []
for m in mods:
    try:
        importlib.import_module(m); ok.append(m)
    except Exception as e:
        bad.append("%s: %s" % (m, type(e).__name__))
print("OK  :", ", ".join(ok))
print("BAD :", "; ".join(bad) if bad else "(none)")
'@
$probeFile = "$DEV\_tmp\dep_probe.py"
$probe | Set-Content -Path $probeFile -Encoding UTF8
& $PY $probeFile 2>&1 | ForEach-Object { Log ("  " + $_) }

Log "`n--- summary ---"
Log ("  torch  : " + (PyCheck 'import torch;print(torch.__version__)'))
Log ("  numpy  : " + (PyCheck 'import numpy;print(numpy.__version__)'))
Log ("  nl     : " + (PyCheck 'import pyopenjtalk;print(pyopenjtalk.g2p("\u3053\u3093\u306b\u3061\u306f"))'))
Log ("  disk D free: " + (PyCheck 'import shutil;print(round(shutil.disk_usage("D:/").free/2**30,1),"GB")'))
Log "============ PHASE 3 DONE ============"
