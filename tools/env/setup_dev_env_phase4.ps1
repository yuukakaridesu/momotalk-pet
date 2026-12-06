
# =====================================================================
#  setup_dev_env_phase4.ps1
#  Final dependency install for GPT-SoVITS, with the Windows workarounds
#  this machine needs. Order matters:
#    1. numpy<2.0 FIRST. requirements.txt pins numpy<2.0 because numba and
#       librosa need it, but pyopenjtalk-plus declares numpy without an upper
#       bound and would otherwise drag in 2.x.
#    2. pyopenjtalk-plus with --no-deps, so it keeps the numpy<2.0 install
#       instead of upgrading NumPy under numba's feet.
#    3. the rest of requirements.txt, filtered (see below).
#    4. verify by importing everything.
#  Filtered out of requirements.txt:
#    --no-binary=opencc      -> source build; we install the opencc wheel
#    onnxruntime-gpu / onnxruntime -> the platform marker installs the CUDA
#                                     build on any x64 Windows box, and v2 TTS
#                                     inference never uses ONNX
#    pyopenjtalk             -> sourced from pyopenjtalk-plus
#    opencc                  -> installed separately as a wheel
#  ASCII-only (Windows PowerShell 5.1 reads BOM-less files as ANSI).
#  Run: powershell -NoProfile -ExecutionPolicy Bypass -File <this file>
# =====================================================================
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls11

$DEV   = 'D:\dev'
$LOG   = "$DEV\setup_p4.log"
$PROXY = 'http://127.0.0.1:7892'
$GSV   = "$DEV\GPT-SoVITS"
$PY    = "$DEV\venvs\gsv\Scripts\python.exe"
$REQ   = "$GSV\requirements.txt"
$REQ2  = "$GSV\requirements.phase4.txt"

$env:HTTP_PROXY = $PROXY
$env:HTTPS_PROXY = $PROXY
$env:PIP_CACHE_DIR = "$DEV\pypi-cache"
$env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
$env:PIP_NO_INPUT = '1'
$env:PIP_DEFAULT_TIMEOUT = '120'

function Log($m) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m
    Write-Host $line
    try { Add-Content -Path $LOG -Value $line -Encoding UTF8 } catch { }
}
# Keep stdout AND stderr; log everything, classify lines. Never let a native
# command's stderr abort the script ($ErrorActionPreference is Continue).
function Run-Pip($pipArgs) {
    $shown = ($pipArgs | Where-Object { $_ -notmatch '^--' }) -join ' '
    Log ("  `$ pip " + $shown)
    $all = & $PY -m pip @pipArgs 2>&1
    $code = $LASTEXITCODE
    $all | ForEach-Object {
        $s = ([string]$_).TrimEnd()
        if ($s -match 'Successfully installed|ERROR|error:|FAILED|Building wheel|Attempting uninstall|No matching distribution|Cannot install|conflict') {
            Log ("      " + $s)
        }
    }
    Log ("      -> exit " + $code)
    return $code
}
# Python stdout only; stderr dropped (Python warnings are noise here).
function PyOut($codeArgs) {
    $out = & $PY -c @codeArgs 2>$null
    return (($out | Out-String).Trim())
}

Log "============ PHASE 4 START ============"
Log ("python present: " + (Test-Path $PY) + "   requirements: " + (Test-Path $REQ))
if (-not (Test-Path $PY)) { Log 'X venv python missing, aborting'; exit 1 }
if (-not (Test-Path $REQ)) { Log 'X requirements.txt missing, aborting'; exit 1 }

# ------------------------------------------------------------ [0] tooling
Log "`n--- [0/6] pip bootstrap ---"
Run-Pip @('install', '-q', '-U', 'pip', 'setuptools', 'wheel') | Out-Null
Log ("  pip " + (PyOut @('import pip;print(pip.__version__)')))

# ------------------------------------- [1] numpy FIRST (numba needs <2.0)
Log "`n--- [1/6] numpy<2.0 (pinned before pyopenjtalk-plus) ---"
Log ("  before: numpy " + (PyOut @('import numpy;print(numpy.__version__)')))
Run-Pip @('install', '--force-reinstall', '--no-cache-dir', '"numpy<2.0"') | Out-Null
$nv = PyOut @('import numpy;print(numpy.__version__)')
Log ("  after : numpy " + $nv)

# --------------------- [2] pyopenjtalk-plus with --no-deps (keep numpy 1.x)
Log "`n--- [2/6] pyopenjtalk-plus (--no-deps, keeps numpy<2.0) ---"
$jt = PyOut @('import pyopenjtalk;print("ok")')
if ($jt -eq 'ok') {
    Log "  already importable"
} else {
    Run-Pip @('install', 'pyopenjtalk-plus', '--no-deps') | Out-Null
}
Log ("  g2p test: " + (PyOut @('import pyopenjtalk;print(pyopenjtalk.g2p("\u3053\u3093\u306b\u3061\u306f"))')))
Log ("  numpy now: " + (PyOut @('import numpy;print(numpy.__version__)')))

# -------------------------------------------------- [3] opencc as a wheel
Log "`n--- [3/6] opencc wheel ---"
if ((PyOut @('import opencc;print("ok")')) -eq 'ok') { Log "  already importable" }
else {
    if ((Run-Pip @('install', 'opencc', '--only-binary', ':all:')) -ne 0) {
        Log "  ! no wheel; source build with llvmlite"
        Run-Pip @('install', 'llvmlite') | Out-Null
        Run-Pip @('install', 'opencc', '--no-binary', 'opencc') | Out-Null
    }
}

# ------------------------------------- [4] filtered requirements, the rest
Log "`n--- [4/6] filtered requirements.txt ---"
$kept = New-Object System.Collections.Generic.List[string]
$dropped = New-Object System.Collections.Generic.List[string]
foreach ($ln in (Get-Content $REQ -Encoding UTF8)) {
    $t = $ln.Trim()
    if ($t -eq '') { continue }
    if ($t -eq '--no-binary=opencc' -or $t -match '^onnxruntime' -or
        $t -match '^pyopenjtalk\b' -or $t -match '^opencc\s*$') {
        $dropped.Add($t); continue
    }
    $kept.Add($ln)
}
$kept | Set-Content -Path $REQ2 -Encoding UTF8
Log ("  kept {0}, dropped {1}: {2}" -f $kept.Count, $dropped.Count, ($dropped -join ' | '))
Run-Pip @('install', '-r', $REQ2) | Out-Null

# ---------------------------------------------------- [5] repair + verify
Log "`n--- [5/6] repair pass ---"
$nv2 = PyOut @('import numpy;print(numpy.__version__)')
Log ("  numpy after full install: " + $nv2)
if ($nv2 -match '^2\.') {
    Log "  ! numpy got upgraded to 2.x; forcing <2.0 and re-checking numba"
    Run-Pip @('install', '--force-reinstall', '--no-cache-dir', '"numpy<2.0"') | Out-Null
    Log ("  numpy now: " + (PyOut @('import numpy;print(numpy.__version__)')))
}

Log "`n--- [6/6] import smoke test ---"
$probeFile = "$DEV\_tmp\dep_probe4.py"
$probe = @'
import importlib, traceback
mods = ["torch","torchaudio","numpy","scipy","librosa","soundfile","transformers",
        "pyopenjtalk","opencc","jieba","pypinyin","yaml","fastapi","gradio",
        "ffmpeg","ctranslate2","sentencepiece","peft","x_transformers",
        "split_lang","fast_langdetect","numba","tqdm","psutil","chardet"]
ok, bad = [], []
for m in mods:
    try:
        importlib.import_module(m); ok.append(m)
    except Exception as e:
        bad.append("%s -> %s: %s" % (m, type(e).__name__, e))
print("OK  (%d): %s" % (len(ok), ", ".join(ok)))
print("BAD (%d): %s" % (len(bad), " ;; ".join(bad) if bad else "(none)"))
import torch, numpy
print("torch=%s cuda=%s numpy=%s" % (torch.__version__, torch.cuda.is_available(), numpy.__version__))
'@
$probe | Set-Content -Path $probeFile -Encoding UTF8
& $PY $probeFile 2>&1 | ForEach-Object { Log ("  " + ([string]$_).TrimEnd()) }

Log "`n--- summary ---"
Log ("  torch  : " + (PyOut @('import torch;print(torch.__version__)')))
Log ("  numpy  : " + (PyOut @('import numpy;print(numpy.__version__)')))
Log ("  g2p    : " + (PyOut @('import pyopenjtalk;print(pyopenjtalk.g2p("\u3053\u3093\u306b\u3061\u306f"))')))
Log "============ PHASE 4 DONE ============"
