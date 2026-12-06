# =====================================================================
#  setup_dev_env.ps1  -  yuuka-pet portable dev toolchain installer
#  Installs everything under D:\dev  (no admin rights, no winget).
#  NOTE: ASCII-only on purpose - Windows PowerShell 5.1 reads BOM-less
#        files as the ANSI codepage, so non-ASCII chars break parsing.
#  Run:  powershell -NoProfile -ExecutionPolicy Bypass -File <this file>
# =====================================================================
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls11

$DEV = 'D:\dev'
$DL  = 'D:\dev\_dl'
$LOG = "$DEV\setup.log"
$PROXY = 'http://127.0.0.1:7892'
$env:HTTP_PROXY  = $PROXY
$env:HTTPS_PROXY = $PROXY

foreach ($d in @($DEV, $DL, "$DEV\_tmp", "$DEV\pypi-cache", "$DEV\venvs", "$DEV\tools", "$DEV\models", "$DEV\GPT-SoVITS")) {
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

function Test-Url($url) {
    try {
        $req = [System.Net.HttpWebRequest]::Create($url)
        $req.Method = 'HEAD'; $req.Timeout = 30000; $req.AllowAutoRedirect = $true
        $req.UserAgent = 'Mozilla/5.0'
        $r = $req.GetResponse(); $len = $r.ContentLength; $r.Close()
        return @{ ok = $true; len = $len }
    } catch { return @{ ok = $false; len = -1 } }
}

# Download with retries. curl.exe honours HTTPS_PROXY; 7z.exe does not,
# so curl is always used first and 7z only as a fallback (no proxy var).
function Download($url, $dest, $proxyUrl) {
    if ((Test-Path $dest) -and (Get-Item $dest).Length -gt 0) {
        Log ("  = exists, skip ({0:N0} B): {1}" -f (Get-Item $dest).Length, (Split-Path $dest -Leaf))
        return $true
    }
    $env:HTTP_PROXY = $proxyUrl; $env:HTTPS_PROXY = $proxyUrl
    for ($i = 1; $i -le 4; $i++) {
        Log ("  > GET [{0}/4] {1}" -f $i, $url)
        & curl.exe -sS -L --fail --retry 2 --retry-delay 3 --connect-timeout 30 --max-time 7200 -C - -o $dest $url 2>$null
        if ((Test-Path $dest) -and (Get-Item $dest).Length -gt 0) {
            Log ("  + OK {0:N1} MB" -f ((Get-Item $dest).Length / 1MB))
            return $true
        }
        Start-Sleep -Seconds 4
    }
    Log "  X download failed: $url"
    return $false
}

function Expand7z($archive, $destDir) {
    New-Item -ItemType Directory -Force -Path $destDir | Out-Null
    $sevenZip = SevenZipExe
    if ($sevenZip) {
        & $sevenZip x $archive "-o$destDir" -y -bso0 -bsp0 | Out-Null
        if ($LASTEXITCODE -eq 0) { return $true }
        Log "  ! 7z exit $LASTEXITCODE, falling back to tar"
    }
    & "$env:WINDIR\system32\tar.exe" -xf $archive -C $destDir
    return ($LASTEXITCODE -eq 0)
}

function ExpandZip($archive, $destDir) {
    New-Item -ItemType Directory -Force -Path $destDir | Out-Null
    try { Expand-Archive -Path $archive -DestinationPath $destDir -Force; return $true }
    catch { Log "  ! Expand-Archive failed, using tar"; & "$env:WINDIR\system32\tar.exe" -xf $archive -C $destDir; return ($LASTEXITCODE -eq 0) }
}

function SevenZipExe {
    foreach ($p in @("$DEV\7z\7z.exe", 'D:\Software\Bandizip\bz.exe', 'C:\Program Files\7-Zip\7z.exe', 'D:\Software\7-Zip\7z.exe')) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

Log "================ SETUP START ================"
Log "DEV=$DEV  DL=$DL  PROXY=$PROXY"

# ------------------------------------------------------------- [0/6] 7-Zip
Log "`n--- [0/6] 7-Zip ---"
if (-not (Test-Path "$DEV\7z\7z.exe")) {
    $zurl = $null
    $z7 = Get-Json 'https://api.github.com/repos/ip7z/7zip/releases/latest'
    if ($z7) { $zurl = ($z7.assets | Where-Object { $_.name -match '^7z\d+-x64\.exe$' } | Select-Object -First 1).browser_download_url }
    if (-not $zurl) { $zurl = 'https://www.7-zip.org/a/7z2501-x64.exe'; Log "  ! using fallback URL" }
    $zfile = "$DL\7z-x64.exe"
    if (Download $zurl $zfile $PROXY) {
        New-Item -ItemType Directory -Force -Path "$DEV\7z" | Out-Null
        Start-Process -FilePath $zfile -ArgumentList '/S', "/D=$DEV\7z" -Wait
        Log ("  + 7z.exe present: " + (Test-Path "$DEV\7z\7z.exe"))
    }
} else { Log "  = already installed" }

# ------------------------------------------------------ [1/6] PortableGit
Log "`n--- [1/6] PortableGit ---"
if (-not (Test-Path "$DEV\PortableGit\cmd\git.exe")) {
    $giturl = $null
    $rel = Get-Json 'https://api.github.com/repos/git-for-windows/git/releases/latest'
    if ($rel) {
        Log ("  latest tag: " + $rel.tag_name)
        $giturl = ($rel.assets | Where-Object { $_.name -match '^PortableGit-.*-64-bit\.7z\.exe$' } | Select-Object -First 1).browser_download_url
    }
    if (-not $giturl) {
        $giturl = 'https://github.com/git-for-windows/git/releases/download/v2.51.0.windows.1/PortableGit-2.51.0-64-bit.7z.exe'
        Log "  ! using fallback URL v2.51.0"
    }
    $gfile = "$DL\PortableGit.exe"
    if (Download $giturl $gfile $PROXY) {
        Log "  extracting (self-extractor, 1-3 min) ..."
        Start-Process -FilePath $gfile -ArgumentList "-o`"$DEV\PortableGit`"", '-y' -Wait
        Log ("  + git.exe present: " + (Test-Path "$DEV\PortableGit\cmd\git.exe"))
    }
} else { Log "  = already installed" }

# ---------------------------------------------------------- [2/6] Python
Log "`n--- [2/6] Python 3.11 -> $DEV\Python311 ---"
if (-not (Test-Path "$DEV\Python311\python.exe")) {
    $pyver = $null
    # NOTE: the python.org HTML listing contains version numbers that have NO
    # Windows installer (verified: 3.11.10 .. 3.11.17 all return 404 for
    # python-<v>-amd64.exe). So every candidate must be HEAD-probed.
    try {
        $list = (Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/' -UseBasicParsing -TimeoutSec 40).Content
        $vers = [regex]::Matches($list, 'href="(3\.11\.\d+)/"') | ForEach-Object { $_.Groups[1].Value } | Sort-Object -Unique
        if ($vers) {
            Log ("  python.org lists 3.11.x: " + ($vers -join ', '))
            # probe newest-first, accept the first version that really has amd64.exe
            $ordered = $vers | Sort-Object { [version]$_ } -Descending
            foreach ($c in $ordered) {
                $probe = Test-Url "https://www.python.org/ftp/python/$c/python-$c-amd64.exe"
                if ($probe.ok) {
                    $pyver = $c
                    Log ("  probed newest-first -> usable installer: " + $c + " (" + [math]::Round($probe.len / 1MB, 1) + " MB)")
                    break
                } else {
                    Log ("    skip " + $c + " (no amd64.exe)")
                }
            }
        }
    } catch { Log "  ! listing failed: $($_.Exception.Message)" }
    if (-not $pyver) {
        foreach ($c in '3.11.9', '3.11.8', '3.11.7', '3.11.6', '3.11.5') {
            if ((Test-Url "https://www.python.org/ftp/python/$c/python-$c-amd64.exe").ok) { $pyver = $c; break }
        }
        Log ("  ! fallback version: " + $pyver)
    }
    if ($pyver) {
        $purl = "https://www.python.org/ftp/python/$pyver/python-$pyver-amd64.exe"
        $pfile = "$DL\python-$pyver-amd64.exe"
        if (Download $purl $pfile $PROXY) {
            Log "  silent install ..."
            $iargs = @('/quiet', 'InstallAllUsers=0', "TargetDir=$DEV\Python311",
                       'PrependPath=0', 'Include_launcher=0', 'Include_test=0', 'Include_doc=0',
                       'Include_pip=1', 'Include_tcltk=1', 'Include_tools=0', 'AssociateFiles=0',
                       'Shortcuts=0', 'CompileAll=0')
            $proc = Start-Process -FilePath $pfile -ArgumentList $iargs -Wait -PassThru
            Log ("  installer exit code: " + $proc.ExitCode)
            Log ("  + python.exe present: " + (Test-Path "$DEV\Python311\python.exe"))
        }
    } else { Log "  X could not determine a Python 3.11 version" }
} else { Log "  = already installed" }

# ---------------------------------------------------------- [3/6] ffmpeg
Log "`n--- [3/6] ffmpeg ---"
if (-not (Test-Path "$DEV\ffmpeg\bin\ffmpeg.exe")) {
    $furl = $null
    $fr = Get-Json 'https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest'
    if ($fr) {
        Log ("  latest tag: " + $fr.tag_name)
        $furl = ($fr.assets | Where-Object { $_.name -match 'win64-gpl\.zip$' } | Select-Object -First 1).browser_download_url
        if (-not $furl) { $furl = ($fr.assets | Where-Object { $_.name -match 'win64-gpl-shared\.zip$' } | Select-Object -First 1).browser_download_url }
    }
    if (-not $furl) { $furl = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip'; Log "  ! using fallback URL" }
    $ffile = "$DL\ffmpeg.zip"
    if (Download $furl $ffile $PROXY) {
        $ext = "$DEV\_tmp\ffmpeg"
        Remove-Item $ext -Recurse -Force -ErrorAction SilentlyContinue
        Log "  extracting ..."
        if (ExpandZip $ffile $ext) {
            $bin = Get-ChildItem $ext -Recurse -Filter 'ffmpeg.exe' -File | Select-Object -First 1
            if ($bin) {
                $src = $bin.Directory.Parent.FullName
                Remove-Item "$DEV\ffmpeg" -Recurse -Force -ErrorAction SilentlyContinue
                Move-Item $src "$DEV\ffmpeg"
                Log ("  + ffmpeg present: " + (Test-Path "$DEV\ffmpeg\bin\ffmpeg.exe"))
                $dlls = (Get-ChildItem "$DEV\ffmpeg\bin" -Filter '*.dll' -ErrorAction SilentlyContinue | Measure-Object).Count
                Log ("  DLLs in bin: $dlls  (shared build if > 0)")
                $lib = Test-Path "$DEV\ffmpeg\lib"
                Log ("  lib\ present: $lib")
            } else { Log "  X ffmpeg.exe not found after extract" }
        } else { Log "  X extract failed" }
    }
} else { Log "  = already installed" }

# ------------------------------------------------------------ [4/6] Node
Log "`n--- [4/6] Node.js 20 LTS ---"
if (-not (Test-Path "$DEV\nodejs\node.exe")) {
    $ver = $null
    $idx = Get-Json 'https://nodejs.org/dist/index.json'
    if ($idx) {
        $ver = ($idx | Where-Object { $_.version -like 'v20.*' } | Select-Object -First 1).version
        Log ("  nodejs.org latest 20.x: " + $ver)
    }
    if (-not $ver) { $ver = 'v20.19.5'; Log "  ! using fallback version $ver" }
    $nurl = "https://nodejs.org/dist/$ver/node-$ver-win-x64.zip"
    $nfile = "$DL\node-$ver-win-x64.zip"
    if (Download $nurl $nfile $PROXY) {
        $ext = "$DEV\_tmp\node"
        Remove-Item $ext -Recurse -Force -ErrorAction SilentlyContinue
        Log "  extracting ..."
        if (ExpandZip $nfile $ext) {
            $inner = Get-ChildItem $ext -Directory | Select-Object -First 1
            Remove-Item "$DEV\nodejs" -Recurse -Force -ErrorAction SilentlyContinue
            Move-Item $inner.FullName "$DEV\nodejs"
            Log ("  + node present: " + (Test-Path "$DEV\nodejs\node.exe"))
        } else { Log "  X extract failed" }
    }
} else { Log "  = already installed" }

# -------------------------------------------------- [5/6] GPT-SoVITS code
Log "`n--- [5/6] GPT-SoVITS source ---"
$env:GIT_TERMINAL_PROMPT = '0'
$GSV = "$DEV\GPT-SoVITS"
if (-not (Test-Path "$GSV\api_v2.py")) {
    $gitExe = "$DEV\PortableGit\cmd\git.exe"
    if (Test-Path $gitExe) {
        if (Test-Path "$GSV\.git") { Remove-Item $GSV -Recurse -Force -ErrorAction SilentlyContinue }
        New-Item -ItemType Directory -Force -Path $GSV | Out-Null
        Log "  git clone --depth 1 ..."
        & $gitExe -c "http.proxy=$PROXY" -c "https.proxy=$PROXY" clone --depth 1 https://github.com/RVC-Boss/GPT-SoVITS.git $GSV 2>&1 | ForEach-Object { Log "    $_" }
        Log ("  + api_v2.py present: " + (Test-Path "$GSV\api_v2.py"))
        if (Test-Path "$GSV\.git") { & $gitExe -C $GSV log -1 --format='  commit %H %ad' 2>&1 | ForEach-Object { Log $_ } }
    } else { Log "  X git missing, cannot clone" }
} else { Log "  = source already present" }

# --------------------------------------------------- [6/6] base models
Log "`n--- [6/6] GPT-SoVITS v2 base models ---"
# NOTE: verified via the HF tree API - lj1995/GPT-SoVITS has NO fast_langdetect
# directory (that path 404s). lid.176.bin actually lives in the installer bundle
# repo XXXXRT/GPT-SoVITS-Pretrained under pretrained_models/fast_langdetect/.
$HFL  = 'https://hf-mirror.com/lj1995/GPT-SoVITS/resolve/main'
$HFL2 = 'https://huggingface.co/lj1995/GPT-SoVITS/resolve/main'
$HFX  = 'https://hf-mirror.com/XXXXRT/GPT-SoVITS-Pretrained/resolve/main/pretrained_models'
$HFX2 = 'https://huggingface.co/XXXXRT/GPT-SoVITS-Pretrained/resolve/main/pretrained_models'
$models = @(
    @("$HFL/chinese-hubert-base/config.json",                       "$DEV\models\chinese-hubert-base\config.json",                       "$HFL2/chinese-hubert-base/config.json"),
    @("$HFL/chinese-hubert-base/preprocessor_config.json",          "$DEV\models\chinese-hubert-base\preprocessor_config.json",          "$HFL2/chinese-hubert-base/preprocessor_config.json"),
    @("$HFL/chinese-hubert-base/pytorch_model.bin",                 "$DEV\models\chinese-hubert-base\pytorch_model.bin",                 "$HFL2/chinese-hubert-base/pytorch_model.bin"),
    @("$HFL/chinese-roberta-wwm-ext-large/config.json",            "$DEV\models\chinese-roberta-wwm-ext-large\config.json",            "$HFL2/chinese-roberta-wwm-ext-large/config.json"),
    @("$HFL/chinese-roberta-wwm-ext-large/tokenizer.json",         "$DEV\models\chinese-roberta-wwm-ext-large\tokenizer.json",         "$HFL2/chinese-roberta-wwm-ext-large/tokenizer.json"),
    @("$HFL/chinese-roberta-wwm-ext-large/pytorch_model.bin",      "$DEV\models\chinese-roberta-wwm-ext-large\pytorch_model.bin",      "$HFL2/chinese-roberta-wwm-ext-large/pytorch_model.bin"),
    @("$HFX/fast_langdetect/lid.176.bin",                          "$DEV\models\fast_langdetect\lid.176.bin",                          "$HFX2/fast_langdetect/lid.176.bin"),
    @("$HFX/fast_langdetect/lid.176.ftz",                          "$DEV\models\fast_langdetect\lid.176.ftz",                          "$HFX2/fast_langdetect/lid.176.ftz")
)
foreach ($m in $models) {
    $url = $m[0]; $dest = $m[1]; $alt = $m[2]
    New-Item -ItemType Directory -Force -Path (Split-Path $dest -Parent) | Out-Null
    $ok = Download $url $dest $PROXY
    if (-not $ok) {
        Log "  ! mirror failed, trying huggingface.co directly"
        $ok = Download $alt $dest $PROXY
    }
    if (-not $ok) { Log ("  X COULD NOT FETCH " + $dest) }
}

# lid.176.bin must sit where the code hard-codes it
$lidSrc = "$DEV\models\fast_langdetect\lid.176.bin"
$lidDst = "$GSV\GPT_SoVITS\pretrained_models\fast_langdetect\lid.176.bin"
if (Test-Path $lidSrc) {
    New-Item -ItemType Directory -Force -Path (Split-Path $lidDst -Parent) | Out-Null
    Copy-Item $lidSrc $lidDst -Force
    Log "  + lid.176.bin copied to code-hardcoded path"
}

# runtime\ffmpeg.exe is what tools\portable_runtime.py expects
if (Test-Path "$DEV\ffmpeg\bin\ffmpeg.exe") {
    New-Item -ItemType Directory -Force -Path "$GSV\runtime" | Out-Null
    Copy-Item "$DEV\ffmpeg\bin\ffmpeg.exe"  "$GSV\runtime\ffmpeg.exe"  -Force
    Copy-Item "$DEV\ffmpeg\bin\ffprobe.exe" "$GSV\runtime\ffprobe.exe" -Force
    Log "  + runtime\ffmpeg.exe / ffprobe.exe staged"
}

# ------------------------------------------------------------- verify
Log "`n--- VERIFY ---"
function Ver($exe, $arguments, $label) {
    if (-not (Test-Path $exe)) { Log ("  X MISSING: " + $label + " -> " + $exe); return }
    try {
        $o = & $exe @arguments 2>&1 | Select-Object -First 2
        Log ("  OK " + $label + ": " + (($o | Out-String).Trim() -replace "`r?`n", ' | '))
    } catch { Log ("  X RUN FAIL " + $label + " :: " + $_.Exception.Message) }
}
Ver "$DEV\PortableGit\cmd\git.exe" @('--version') 'git'
Ver "$DEV\Python311\python.exe"    @('--version') 'python'
Ver "$DEV\ffmpeg\bin\ffmpeg.exe"   @('-version')  'ffmpeg'
Ver "$DEV\nodejs\node.exe"         @('--version') 'node'
if (Test-Path "$DEV\7z\7z.exe") { Ver "$DEV\7z\7z.exe" @('i') '7z' }

Log "`n--- ARTIFACT CHECK ---"
$checks = @(
    @("$DEV\PortableGit\cmd\git.exe",                                            'PortableGit'),
    @("$DEV\Python311\python.exe",                                               'Python 3.11'),
    @("$DEV\ffmpeg\bin\ffmpeg.exe",                                              'ffmpeg'),
    @("$DEV\ffmpeg\bin\ffprobe.exe",                                             'ffprobe'),
    @("$DEV\nodejs\node.exe",                                                    'Node.js'),
    @("$DEV\nodejs\npm.cmd",                                                     'npm'),
    @("$DEV\7z\7z.exe",                                                          '7-Zip'),
    @("$GSV\api_v2.py",                                                          'GPT-SoVITS api_v2.py'),
    @("$GSV\GPT_SoVITS\TTS_infer_pack\TTS.py",                                   'TTS_infer_pack'),
    @("$DEV\models\chinese-hubert-base\pytorch_model.bin",                       'cn-hubert (180MB)'),
    @("$DEV\models\chinese-roberta-wwm-ext-large\pytorch_model.bin",             'cn-roberta-large (621MB)'),
    @("$DEV\models\fast_langdetect\lid.176.bin",                                 'lid.176.bin (125MB)'),
    @("$GSV\GPT_SoVITS\pretrained_models\fast_langdetect\lid.176.bin",           'lid.176.bin (hardcoded path)'),
    @("$GSV\runtime\ffmpeg.exe",                                                 'runtime ffmpeg')
)
$missing = 0
foreach ($c in $checks) {
    if (Test-Path $c[0]) {
        $sz = if ((Get-Item $c[0]).PSIsContainer) { 0 } else { [math]::Round((Get-Item $c[0]).Length / 1MB, 1) }
        Log ("  OK   {0,-34} {1} MB" -f $c[1], $sz)
    } else {
        Log ("  MISS {0,-34} {1}" -f $c[1], $c[0]); $missing++
    }
}
Log "  -> missing: $missing"

Log "`n--- DISK ---"
try { Log ("  D: free {0:N1} GB" -f ((New-Object System.IO.DriveInfo('D')).AvailableFreeSpace / 1GB)) } catch { }
try { Log ("  C: free {0:N1} GB" -f ((New-Object System.IO.DriveInfo('C')).AvailableFreeSpace / 1GB)) } catch { }

Log "================ SETUP DONE (missing=$missing) ================"