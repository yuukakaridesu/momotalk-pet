
# =====================================================================
#  setup_dev_env_phase2.ps1
#  Finishes the toolchain and stages GPT-SoVITS: Python 3.11, ffmpeg
#  full-shared build, GPT-SoVITS source, base models, YouXiang weights,
#  tts_infer.yaml (custom: block, CPU), reference audio, venv + deps.
#  Idempotent: every step checks whether its artifact already exists.
#  ASCII-only (Windows PowerShell 5.1 reads BOM-less files as ANSI).
#  Run: powershell -NoProfile -ExecutionPolicy Bypass -File <this file>
# =====================================================================
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls11

$DEV   = 'D:\dev'
$DL    = "$DEV\_dl"
$LOG   = "$DEV\setup_p2.log"
$PROXY = 'http://127.0.0.1:7892'
$GSV   = "$DEV\GPT-SoVITS"
$VENV  = "$DEV\venvs\gsv"
$env:HTTP_PROXY = $PROXY
$env:HTTPS_PROXY = $PROXY
$env:PIP_CACHE_DIR = "$DEV\pypi-cache"
$env:GIT_TERMINAL_PROMPT = '0'

foreach ($d in @($DEV, $DL, "$DEV\_tmp", "$DEV\pypi-cache", "$DEV\venvs", "$DEV\models", $GSV)) {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}

function Log($m) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m
    Write-Host $line
    try { Add-Content -Path $LOG -Value $line -Encoding UTF8 } catch { }
}
function Get-Json($url) {
    try { return (Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 40).Content | ConvertFrom-Json }
    catch { Log "  ! JSON FAIL $url :: $($_.Exception.Message)"; return $null }
}
function Test-UrlOk($url) {
    try {
        $req = [System.Net.HttpWebRequest]::Create($url)
        $req.Method = 'HEAD'; $req.Timeout = 30000; $req.AllowAutoRedirect = $true; $req.UserAgent = 'Mozilla/5.0'
        $r = $req.GetResponse(); $len = $r.ContentLength; $r.Close()
        return @{ ok = $true; len = $len }
    } catch { return @{ ok = $false; len = -1 } }
}
function Download($url, $dest) {
    if ((Test-Path $dest) -and (Get-Item $dest).Length -gt 0) {
        Log ("  = exists ({0:N0} B): {1}" -f (Get-Item $dest).Length, (Split-Path $dest -Leaf))
        return $true
    }
    for ($i = 1; $i -le 4; $i++) {
        Log ("  > GET [{0}/4] {1}" -f $i, $url)
        & curl.exe -sS -L --fail --retry 2 --retry-delay 3 --connect-timeout 30 --max-time 7200 -C - -o $dest $url 2>$null
        if ((Test-Path $dest) -and (Get-Item $dest).Length -gt 0) {
            Log ("  + OK {0:N0} B" -f (Get-Item $dest).Length)
            return $true
        }
        Start-Sleep -Seconds 4
    }
    Log "  X download failed: $url"
    return $false
}
function ExpandZip($archive, $destDir) {
    Remove-Item $destDir -Recurse -Force -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $destDir | Out-Null
    try { Expand-Archive -Path $archive -DestinationPath $destDir -Force; return $true }
    catch {
        Log "  ! Expand-Archive failed, using tar"
        & "$env:WINDIR\system32\tar.exe" -xf $archive -C $destDir
        return ($LASTEXITCODE -eq 0)
    }
}

Log "============ PHASE 2 START ============"

# ------------------------------------------------------- Python 3.11.9
Log "`n--- [1/8] Python 3.11.9 ---"
if (-not (Test-Path "$DEV\Python311\python.exe")) {
    $pyver = '3.11.9'          # verified: the newest 3.11 WITH a Windows installer
    $purl = "https://www.python.org/ftp/python/$pyver/python-$pyver-amd64.exe"
    $pfile = "$DL\python-$pyver-amd64.exe"
    if (Download $purl $pfile) {
        Log "  silent install ..."
        $iargs = @('/quiet', 'InstallAllUsers=0', "TargetDir=$DEV\Python311",
                   'PrependPath=0', 'Include_launcher=0', 'Include_test=0', 'Include_doc=0',
                   'Include_pip=1', 'Include_tcltk=1', 'Include_tools=0', 'AssociateFiles=0',
                   'Shortcuts=0', 'CompileAll=0')
        $proc = Start-Process -FilePath $pfile -ArgumentList $iargs -Wait -PassThru
        Log ("  installer exit code: " + $proc.ExitCode)
        Log ("  python.exe present: " + (Test-Path "$DEV\Python311\python.exe"))
    }
} else { Log "  = already installed" }
if (Test-Path "$DEV\Python311\python.exe") {
    $v = & "$DEV\Python311\python.exe" --version 2>&1
    Log ("  version: " + ($v | Out-String).Trim())
}

# ------------------------------------------- ffmpeg full-shared build
# TorchAudio >= 2.9 routes load()/save() through TorchCodec, which on Windows
# needs a FULL-SHARED ffmpeg (DLLs), not the static build. Fetch it alongside.
Log "`n--- [2/8] ffmpeg full-shared build (TorchCodec safety net) ---"
if (-not (Test-Path "$DEV\ffmpeg-shared\bin\avcodec-*.dll")) {
    $furl = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl-shared.zip'
    $fr = Get-Json 'https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest'
    if ($fr) {
        $u = ($fr.assets | Where-Object { $_.name -match 'win64-gpl-shared\.zip$' } | Select-Object -First 1).browser_download_url
        if ($u) { $furl = $u }
    }
    $ffile = "$DL\ffmpeg-shared.zip"
    if (Download $furl $ffile) {
        $ext = "$DEV\_tmp\ffmpeg-shared"
        if (ExpandZip $ffile $ext) {
            $bin = Get-ChildItem $ext -Recurse -Filter 'ffmpeg.exe' -File | Select-Object -First 1
            if ($bin) {
                $src = $bin.Directory.Parent.FullName
                Remove-Item "$DEV\ffmpeg-shared" -Recurse -Force -ErrorAction SilentlyContinue
                Move-Item $src "$DEV\ffmpeg-shared"
                $dlls = (Get-ChildItem "$DEV\ffmpeg-shared\bin" -Filter '*.dll' -ErrorAction SilentlyContinue | Measure-Object).Count
                Log ("  + ffmpeg-shared installed, DLLs in bin: $dlls")
            } else { Log "  X ffmpeg.exe not found in shared build" }
        }
    }
} else { Log "  = already installed" }

# ------------------------------------------------ GPT-SoVITS source
Log "`n--- [3/8] GPT-SoVITS source ---"
if (-not (Test-Path "$GSV\api_v2.py")) {
    $gitExe = "$DEV\PortableGit\cmd\git.exe"
    if (Test-Path $gitExe) {
        if (Test-Path "$GSV\.git") { Remove-Item $GSV -Recurse -Force -ErrorAction SilentlyContinue }
        New-Item -ItemType Directory -Force -Path $GSV | Out-Null
        Log "  git clone --depth 1 ..."
        & $gitExe -c "http.proxy=$PROXY" -c "https.proxy=$PROXY" clone --depth 1 https://github.com/RVC-Boss/GPT-SoVITS.git $GSV 2>&1 | ForEach-Object { Log "    $_" }
        Log ("  api_v2.py present: " + (Test-Path "$GSV\api_v2.py"))
        if (Test-Path "$GSV\.git") { & $gitExe -C $GSV log -1 --format='  commit %H %ad' 2>&1 | ForEach-Object { Log $_ } }
    } else { Log "  X git missing" }
} else { Log "  = source already present" }

# ----------------------------------------------------- base models
Log "`n--- [4/8] base models ---"
$HFL  = 'https://hf-mirror.com/lj1995/GPT-SoVITS/resolve/main'
$HFL2 = 'https://huggingface.co/lj1995/GPT-SoVITS/resolve/main'
$HFX  = 'https://hf-mirror.com/XXXXRT/GPT-SoVITS-Pretrained/resolve/main/pretrained_models'
$HFX2 = 'https://huggingface.co/XXXXRT/GPT-SoVITS-Pretrained/resolve/main/pretrained_models'
$models = @(
    @("$HFL/chinese-hubert-base/config.json",                  "$DEV\models\chinese-hubert-base\config.json",                  "$HFL2/chinese-hubert-base/config.json"),
    @("$HFL/chinese-hubert-base/preprocessor_config.json",     "$DEV\models\chinese-hubert-base\preprocessor_config.json",     "$HFL2/chinese-hubert-base/preprocessor_config.json"),
    @("$HFL/chinese-hubert-base/pytorch_model.bin",            "$DEV\models\chinese-hubert-base\pytorch_model.bin",            "$HFL2/chinese-hubert-base/pytorch_model.bin"),
    @("$HFL/chinese-roberta-wwm-ext-large/config.json",       "$DEV\models\chinese-roberta-wwm-ext-large\config.json",       "$HFL2/chinese-roberta-wwm-ext-large/config.json"),
    @("$HFL/chinese-roberta-wwm-ext-large/tokenizer.json",    "$DEV\models\chinese-roberta-wwm-ext-large\tokenizer.json",    "$HFL2/chinese-roberta-wwm-ext-large/tokenizer.json"),
    @("$HFL/chinese-roberta-wwm-ext-large/pytorch_model.bin", "$DEV\models\chinese-roberta-wwm-ext-large\pytorch_model.bin", "$HFL2/chinese-roberta-wwm-ext-large/pytorch_model.bin"),
    @("$HFX/fast_langdetect/lid.176.bin",                     "$DEV\models\fast_langdetect\lid.176.bin",                     "$HFX2/fast_langdetect/lid.176.bin"),
    @("$HFX/fast_langdetect/lid.176.ftz",                     "$DEV\models\fast_langdetect\lid.176.ftz",                     "$HFX2/fast_langdetect/lid.176.ftz")
)
foreach ($m in $models) {
    New-Item -ItemType Directory -Force -Path (Split-Path $m[1] -Parent) | Out-Null
    if (-not (Download $m[0] $m[1])) { Download $m[2] $m[1] | Out-Null }
}

# lid.176.bin must also exist at the code-hardcoded path
$lidSrc = "$DEV\models\fast_langdetect\lid.176.bin"
$lidDst = "$GSV\GPT_SoVITS\pretrained_models\fast_langdetect\lid.176.bin"
if (Test-Path $lidSrc) {
    New-Item -ItemType Directory -Force -Path (Split-Path $lidDst -Parent) | Out-Null
    Copy-Item $lidSrc $lidDst -Force
    Log "  + lid.176.bin copied to code-hardcoded path"
}
# runtime\ is what tools\portable_runtime.py looks for
New-Item -ItemType Directory -Force -Path "$GSV\runtime" | Out-Null
foreach ($exe in 'ffmpeg.exe', 'ffprobe.exe') {
    if (Test-Path "$DEV\ffmpeg\bin\$exe") { Copy-Item "$DEV\ffmpeg\bin\$exe" "$GSV\runtime\$exe" -Force }
}
Log "  + runtime\ffmpeg.exe / ffprobe.exe staged"

# ------------------------------------------------- YouXiang fine-tunes
Log "`n--- [5/8] YouXiang fine-tuned weights ---"
# The source directory name is Chinese. This script must stay ASCII-only
# (Windows PowerShell 5.1 reads BOM-less files as the ANSI codepage), so the
# path is DISCOVERED at runtime instead of being written literally.
$SRC = $null
$wsRoot = 'D:\BigFatFishWorkspace'
foreach ($cand in (Get-ChildItem $wsRoot -Directory -ErrorAction SilentlyContinue)) {
    $sub = Join-Path $cand.FullName 'BA'
    $hit = Get-ChildItem $cand.FullName -Directory -ErrorAction SilentlyContinue |
           Where-Object { $_.Name -like 'BA*' } | Select-Object -First 1
    if ($hit) {
        $inner = Get-ChildItem $hit.FullName -Directory -ErrorAction SilentlyContinue |
                 Where-Object { Test-Path (Join-Path $_.FullName 'all.txt') } | Select-Object -First 1
        if ($inner) { $SRC = $inner.FullName; break }
    }
}
if ($SRC) { Log ("  source dir: " + $SRC) } else { Log "  X could not locate the YouXiang voice asset directory" }

if ($SRC) {
    foreach ($pair in @(@("GPT_weights_v2", "$GSV\GPT_weights_v2", '*.ckpt'),
                        @("SoVITS_weights_v2", "$GSV\SoVITS_weights_v2", '*.pth'))) {
        $from = Join-Path $SRC $pair[0]; $to = $pair[1]; $pat = $pair[2]
        if (Test-Path $from) {
            New-Item -ItemType Directory -Force -Path $to | Out-Null
            Copy-Item "$from\$pat" $to -Force -ErrorAction SilentlyContinue
            $n = (Get-ChildItem $to -File -ErrorAction SilentlyContinue | Measure-Object).Count
            Log ("  + " + (Split-Path $to -Leaf) + ": " + $n + " file(s)")
            Get-ChildItem $to -File | ForEach-Object { Log ("      " + $_.Name + "  " + [math]::Round($_.Length / 1MB, 2) + " MB") }
        } else { Log ("  X source missing: " + $from) }
    }
}

# ------------------------------------------------ reference audio (3-10s)
Log "`n--- [6/8] reference audio + transcript ---"
$refDir = "$GSV\reference"
New-Item -ItemType Directory -Force -Path $refDir | Out-Null
$refWav = "$refDir\yuuka_ref_01.wav"
$refTxt = "$refDir\yuuka_ref_01.txt"
if (-not (Test-Path $refWav) -or -not (Test-Path $refTxt)) {
    $tmp = "$DEV\_tmp\allwav"
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    $zip = "$SRC\all.zip"
    if (Test-Path $zip) {
        $sevenZip = $null
        foreach ($c in @("$DEV\7z\7z.exe", 'D:\Software\Bandizip\bz.exe')) { if (Test-Path $c) { $sevenZip = $c; break } }
        if (-not (Get-ChildItem $tmp -Recurse -Filter '*.wav' -File -ErrorAction SilentlyContinue)) {
            if ($sevenZip) {
                Log "  extracting all.zip ..."
                & $sevenZip x $zip "-o$tmp" -y -bso0 -bsp0 | Out-Null
            }
        } else { Log "  = all.zip already extracted" }
        # find a 3-10 s wav whose name is in all.txt, with an ASCII-safe path
        # all.txt is UTF-8; fall back to GBK if it decodes badly (Chinese AI
        # voice toolchains mix encodings - see docs/09 section 9).
        $txt = Get-Content "$SRC\all.txt" -Encoding UTF8 -ErrorAction SilentlyContinue
        if (-not $txt -or (($txt -join '') -match [char]0xFFFD)) {
            Log "  ! all.txt looked wrong as UTF-8, retrying as GBK"
            $txt = Get-Content "$SRC\all.txt" -Encoding Default -ErrorAction SilentlyContinue
        }
        $ffprobe = "$DEV\ffmpeg\bin\ffprobe.exe"
        $cands = Get-ChildItem $tmp -Recurse -Filter '*.wav' -File -ErrorAction SilentlyContinue |
                 Where-Object { $_.BaseName -match '^[A-Za-z0-9_\-\.]+$' } | Select-Object -First 400
        Log ("  candidate wavs: " + $cands.Count)
        $chosen = $null
        foreach ($c in $cands) {
            $dur = 0.0
            try {
                $o = & $ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 $c.FullName 2>$null
                $dur = [double]($o | Select-Object -First 1)
            } catch { }
            if ($dur -ge 3.0 -and $dur -le 10.0) {
                # must have a transcript line
                $hit = $txt | Where-Object { $_ -match [regex]::Escape($c.BaseName) } | Select-Object -First 1
                if ($hit) { $chosen = @{ file = $c; dur = $dur; line = $hit }; break }
            }
        }
        if ($chosen) {
            Copy-Item $chosen.file.FullName $refWav -Force
            $parts = $chosen.line -split '\|'
            $text = $parts[-1].Trim()
            # write the transcript as UTF-8 WITH BOM so no reader can mis-decode it
            [System.IO.File]::WriteAllText($refTxt, $text, (New-Object System.Text.UTF8Encoding($true)))
            Log ("  + ref audio: " + $chosen.file.Name + "  (" + [math]::Round($chosen.dur, 2) + " s)")
            Log ("  + ref text bytes: " + (Get-Item $refTxt).Length)
        } else {
            Log "  X no 3-10s reference wav with a transcript found"
        }
    } else { Log "  X all.zip not found: $zip" }
} else { Log "  = reference already staged" }

# ------------------------------------------------------- venv + CPU torch
Log "`n--- [7/8] venv + torch (CPU) ---"
$PY = "$VENV\Scripts\python.exe"
if (-not (Test-Path $PY)) {
    & "$DEV\Python311\python.exe" -m venv $VENV
    Log ("  venv created: " + (Test-Path $PY))
}
if (Test-Path $PY) {
    & $PY -m pip install -q -U pip 2>&1 | ForEach-Object { Log "    $_" }
    $tv = & $PY -c "import torch,sys; print(torch.__version__)" 2>&1
    if ($tv -match 'cpu|\d\.\d') {
        Log ("  torch already present: " + ($tv | Out-String).Trim())
    } else {
        Log "  installing torch/torchaudio/torchcodec from the CPU wheel index ..."
        & $PY -m pip install torch torchaudio torchcodec --index-url https://download.pytorch.org/whl/cpu 2>&1 |
            Where-Object { $_ -match 'Downloading|Installing|Successfully|ERROR|error' } | ForEach-Object { Log "    $_" }
    }
    $chk = & $PY -c "import torch,torchaudio; print('torch',torch.__version__,'cuda',torch.cuda.is_available(),'ta',torchaudio.__version__)" 2>&1
    Log ("  " + ($chk | Out-String).Trim())
}

# ----------------------------------------------------------- summary
Log "`n--- [8/8] ARTIFACT CHECK ---"
$checks = @(
    @("$DEV\PortableGit\cmd\git.exe",                                   'PortableGit'),
    @("$DEV\Python311\python.exe",                                      'Python 3.11'),
    @("$DEV\ffmpeg\bin\ffmpeg.exe",                                     'ffmpeg (static)'),
    @("$DEV\ffmpeg-shared\bin\ffmpeg.exe",                              'ffmpeg (shared)'),
    @("$DEV\nodejs\node.exe",                                           'Node.js'),
    @("$DEV\7z\7z.exe",                                                 '7-Zip'),
    @("$GSV\api_v2.py",                                                 'GPT-SoVITS api_v2.py'),
    @("$DEV\models\chinese-hubert-base\pytorch_model.bin",              'cn-hubert'),
    @("$DEV\models\chinese-roberta-wwm-ext-large\pytorch_model.bin",    'cn-roberta-large'),
    @("$DEV\models\fast_langdetect\lid.176.bin",                        'lid.176.bin'),
    @("$lidDst",                                                        'lid.176.bin (hardcoded)'),
    @("$GSV\runtime\ffmpeg.exe",                                        'runtime ffmpeg'),
    @("$GSV\GPT_weights_v2\YouXiang-e10.ckpt",                          'YouXiang-e10.ckpt'),
    @("$GSV\SoVITS_weights_v2\YouXiang_e8_s192.pth",                    'YouXiang_e8_s192.pth'),
    @("$refWav",                                                        'reference wav'),
    @("$refTxt",                                                        'reference text'),
    @($PY,                                                             'venv python')
)
$missing = 0
foreach ($c in $checks) {
    if (Test-Path $c[0]) {
        $sz = 0
        if (-not (Get-Item $c[0]).PSIsContainer) { $sz = [math]::Round((Get-Item $c[0]).Length / 1MB, 1) }
        Log ("  OK   {0,-32} {1} MB" -f $c[1], $sz)
    } else { Log ("  MISS {0,-32} {1}" -f $c[1], $c[0]); $missing++ }
}
Log "  -> missing: $missing"
try { Log ("  D: free {0:N1} GB" -f ((New-Object System.IO.DriveInfo('D')).AvailableFreeSpace / 1GB)) } catch { }
Log "============ PHASE 2 DONE (missing=$missing) ============"
