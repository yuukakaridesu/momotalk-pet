
# =====================================================================
#  setup_dev_env_phase5.ps1
#  Finishes the GPT-SoVITS dependency install on a machine with NO MSVC.
#
#  The blocker: requirements.txt lists jieba_fast, which has no Windows wheel
#  and must be compiled with MSVC. GPT-SoVITS imports it unconditionally
#  (GPT_SoVITS/text/chinese.py line 19: `import jieba_fast`), so it cannot
#  simply be dropped.
#
#  The fix: jieba_fast is a drop-in faster fork of jieba. Install plain jieba
#  and create a tiny shim package named jieba_fast that re-exports it. Then
#  install the remaining requirements with jieba_fast excluded.
#
#  Also excluded (already handled or deliberately skipped):
#    --no-binary=opencc, opencc        -> wheel installed in phase 4
#    onnxruntime / onnxruntime-gpu     -> CUDA build on any x64 Windows; v2
#                                         TTS inference never uses ONNX
#    pyopenjtalk                       -> provided by pyopenjtalk-plus
#    jieba_fast                        -> the shim below
#  ASCII-only (Windows PowerShell 5.1 reads BOM-less files as ANSI).
#  Run: powershell -NoProfile -ExecutionPolicy Bypass -File <this file>
# =====================================================================
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls11

$DEV   = 'D:\dev'
$LOG   = "$DEV\setup_p5.log"
$PROXY = 'http://127.0.0.1:7892'
$GSV   = "$DEV\GPT-SoVITS"
$PY    = "$DEV\venvs\gsv\Scripts\python.exe"
$REQ   = "$GSV\requirements.txt"
$REQ2  = "$GSV\requirements.phase5.txt"
$SP    = "$DEV\venvs\gsv\Lib\site-packages"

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
function Run-Pip($pipArgs) {
    $shown = ($pipArgs | Where-Object { $_ -notmatch '^--' }) -join ' '
    Log ("  `$ pip " + $shown)
    $all = & $PY -m pip @pipArgs 2>&1
    $code = $LASTEXITCODE
    $all | ForEach-Object {
        $s = ([string]$_).TrimEnd()
        if ($s -match 'Successfully installed|ERROR|error:|FAILED|Building wheel|No matching distribution|Cannot install|conflict|Downloading .*\.whl \(') {
            Log ("      " + $s)
        }
    }
    Log ("      -> exit " + $code)
    return $code
}
# Run a python file, return its exit code; log every stdout/stderr line.
function Run-PyFile($path) {
    $all = & $PY $path 2>&1
    $code = $LASTEXITCODE
    $all | ForEach-Object { Log ("      " + ([string]$_).TrimEnd()) }
    return $code
}

Log "============ PHASE 5 START ============"
if (-not (Test-Path $PY)) { Log 'X venv python missing, aborting'; exit 1 }

# ------------------------------------------------------------ [1] jieba
Log "`n--- [1/5] install plain jieba (base for the shim) ---"
Run-Pip @('install', 'jieba') | Out-Null

# -------------------------------------------------- [2] jieba_fast shim
Log "`n--- [2/5] create the jieba_fast shim ---"
$shimDir = Join-Path $SP 'jieba_fast'
New-Item -ItemType Directory -Force -Path $shimDir | Out-Null

$init = @'
"""Shim: jieba_fast re-exported from jieba.

jieba_fast has no Windows wheel and requires MSVC to build. It is a drop-in
faster fork of jieba, and GPT-SoVITS only uses it for tokenisation and POS
tagging, so plain jieba is a correct (merely slower) substitute.

Imported as `import jieba_fast` and `import jieba_fast.posseg as psg`.
"""
import jieba as _jieba
from jieba import *                      # noqa: F401,F403
from jieba import __version__            # noqa: F401

if not hasattr(_jieba, "setLogLevel"):
    def setLogLevel(level):
        return None
setLogLevel = getattr(_jieba, "setLogLevel", setLogLevel)

import sys as _sys
import jieba.posseg as _posseg
_sys.modules[__name__ + ".posseg"] = _posseg
posseg = _posseg
'@
[System.IO.File]::WriteAllText((Join-Path $shimDir '__init__.py'), $init,
                               (New-Object System.Text.UTF8Encoding($false)))

$posseg = @'
"""Shim for jieba_fast.posseg -> jieba.posseg."""
from jieba.posseg import *               # noqa: F401,F403
from jieba.posseg import dt, pair, cut, lcut, initialize  # noqa: F401
'@
[System.IO.File]::WriteAllText((Join-Path $shimDir 'posseg.py'), $posseg,
                               (New-Object System.Text.UTF8Encoding($false)))
Log ("  wrote shim: " + $shimDir)

$shimTest = "$DEV\_tmp\test_jieba_fast_shim.py"
# Japanese sample text is built from codepoints to keep this file ASCII-only.
@'
import jieba_fast
import jieba_fast.posseg as psg
SAMPLE = "".join(chr(c) for c in (0x6771, 0x4EAC, 0x90FD, 0x306B, 0x4F4F, 0x3093, 0x3067, 0x3044, 0x307E, 0x3059))
print("jieba_fast:", getattr(jieba_fast, "__version__", "?"))
print("setLogLevel:", callable(jieba_fast.setLogLevel))
print("cut    :", jieba_fast.lcut(SAMPLE))
print("posseg :", [(w.word, w.flag) for w in psg.cut(SAMPLE)][:5])
print("SHIM OK")
'@ | Set-Content -Path $shimTest -Encoding UTF8
if ((Run-PyFile $shimTest) -ne 0) { Log '  X shim self-test failed' } else { Log '  + shim works' }

# ------------------------------------- [3] remaining requirements, filtered
Log "`n--- [3/5] remaining requirements (jieba_fast excluded) ---"
$kept = New-Object System.Collections.Generic.List[string]
$dropped = New-Object System.Collections.Generic.List[string]
foreach ($ln in (Get-Content $REQ -Encoding UTF8)) {
    $t = $ln.Trim()
    if ($t -eq '') { continue }
    if ($t -eq '--no-binary=opencc' -or $t -match '^onnxruntime' -or
        $t -match '^pyopenjtalk\b' -or $t -match '^opencc\s*$' -or
        $t -match '^jieba_fast') {
        $dropped.Add($t); continue
    }
    $kept.Add($ln)
}
$kept | Set-Content -Path $REQ2 -Encoding UTF8
Log ("  kept {0}, dropped {1}: {2}" -f $kept.Count, $dropped.Count, ($dropped -join ' | '))
Run-Pip @('install', '-r', $REQ2) | Out-Null

# --------------------------------------------------------- [4] repair pass
Log "`n--- [4/5] repair pass ---"
$nv = (& $PY -c 'import numpy;print(numpy.__version__)' 2>$null | Out-String).Trim()
Log ("  numpy: " + $nv)
if ($nv -match '^2\.') {
    Run-Pip @('install', '--force-reinstall', '--no-cache-dir', '"numpy<2.0"') | Out-Null
}
# jieba_fast may have been clobbered if anything reinstalled jieba
if (-not (Test-Path (Join-Path $shimDir '__init__.py'))) {
    Log '  ! shim vanished, rewriting'
    New-Item -ItemType Directory -Force -Path $shimDir | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $shimDir '__init__.py'), $init, (New-Object System.Text.UTF8Encoding($false)))
    [System.IO.File]::WriteAllText((Join-Path $shimDir 'posseg.py'), $posseg, (New-Object System.Text.UTF8Encoding($false)))
}

# -------------------------------------- [5] import smoke test + patched line
Log "`n--- [5/5] import smoke test ---"
$probe = "$DEV\_tmp\dep_probe5.py"
@'
import importlib
mods = ["torch","torchaudio","numpy","scipy","librosa","soundfile","transformers",
        "pyopenjtalk","opencc","jieba","jieba_fast","jieba_fast.posseg","pypinyin",
        "yaml","fastapi","gradio","ffmpeg","ctranslate2","sentencepiece","peft",
        "x_transformers","split_lang","fast_langdetect","numba","tqdm","psutil",
        "chardet","cn2an","wordsegment","pytorch_lightning","torchmetrics"]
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
'@ | Set-Content -Path $probe -Encoding UTF8
Run-PyFile $probe | Out-Null

# The real test: can GPT-SoVITS's own text frontend be imported?
Log "`n--- GPT-SoVITS frontend import test ---"
$fe = "$DEV\_tmp\test_gsv_frontend.py"
@'
import os, sys
REPO = r"D:\dev\GPT-SoVITS"
os.chdir(REPO)
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "GPT_SoVITS"))
from tools.portable_runtime import activate
activate(change_cwd=True)
from GPT_SoVITS.TTS_infer_pack.TTS import TTS, TTS_Config
print("TTS_infer_pack imported OK")
cfg = TTS_Config("GPT_SoVITS/configs/tts_infer.yaml")
for k in ("version","device","is_half","t2s_weights_path","vits_weights_path","bert_base_path","cnhuhbert_base_path"):
    print("  %-22s %s" % (k, cfg.configs.get(k)))
print("FRONTEND OK")
'@ | Set-Content -Path $fe -Encoding UTF8
Run-PyFile $fe | Out-Null

Log "`n--- summary ---"
Log ("  numpy : " + ((& $PY -c 'import numpy;print(numpy.__version__)' 2>$null | Out-String).Trim()))
Log ("  torch : " + ((& $PY -c 'import torch;print(torch.__version__)' 2>$null | Out-String).Trim()))
Log "============ PHASE 5 DONE ============"
