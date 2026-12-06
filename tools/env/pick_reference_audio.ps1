
# pick_reference_audio.ps1
# Choose a 3-10 s Yuuka reference wav (GPT-SoVITS hard limit) with an exact
# transcript, preferring the MemorialLobby / Lobby / LogIn lines the pet will
# actually open with. Writes yuuka_ref_01.wav + .txt into the repo.
# ASCII-only.
param(
  [string]$SrcDir = '',
  [string]$OutDir = 'D:\dev\GPT-SoVITS\reference'
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

# --- locate the extracted wavs and all.txt (source path contains Chinese, so discover it)
if (-not $SrcDir) {
    foreach ($d in (Get-ChildItem 'D:\BigFatFishWorkspace' -Directory -ErrorAction SilentlyContinue)) {
        $hit = Get-ChildItem $d.FullName -Directory -ErrorAction SilentlyContinue |
               Where-Object { $_.Name -like 'BA*' } | Select-Object -First 1
        if ($hit) {
            $inner = Get-ChildItem $hit.FullName -Directory -ErrorAction SilentlyContinue |
                     Where-Object { Test-Path (Join-Path $_.FullName 'all.txt') } | Select-Object -First 1
            if ($inner) { $SrcDir = $inner.FullName; break }
        }
    }
}
if (-not $SrcDir) { throw 'could not locate the voice asset directory' }
Write-Host "source: $SrcDir"

$wavRoot = 'D:\dev\_tmp\allwav'
if (-not (Get-ChildItem $wavRoot -Recurse -Filter '*.wav' -File -ErrorAction SilentlyContinue)) {
    $sevenZip = $null
    foreach ($c in @('D:\dev\7z\7z.exe', 'D:\Software\Bandizip\bz.exe')) { if (Test-Path $c) { $sevenZip = $c; break } }
    Write-Host 'extracting all.zip ...'
    & $sevenZip x (Join-Path $SrcDir 'all.zip') "-o$wavRoot" -y -bso0 -bsp0 | Out-Null
}

$txt = Get-Content (Join-Path $SrcDir 'all.txt') -Encoding UTF8
if (($txt -join '') -match [char]0xFFFD) { $txt = Get-Content (Join-Path $SrcDir 'all.txt') -Encoding Default }

$ffprobe = 'D:\dev\ffmpeg\bin\ffprobe.exe'
# Preference order: the canon opening lines, then lobby chatter, then anything.
$prefs = @('MemorialLobby_6_2', 'MemorialLobby_6_1', 'MemorialLobby_4_3', 'MemorialLobby_2_2',
           'MemorialLobby_1_2', 'Lobby_1', 'Lobby_2', 'LogIn_1', 'LogIn_2',
           'Relationship_Up_1', 'Season_Birthday')

$all = Get-ChildItem $wavRoot -Recurse -Filter '*.wav' -File |
       Where-Object { $_.BaseName -match '^[A-Za-z0-9_\-\.]+$' }
Write-Host ("candidate wavs: " + $all.Count)

$rows = New-Object System.Collections.Generic.List[object]
foreach ($c in $all) {
    $dur = 0.0
    try {
        $o = & $ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 $c.FullName 2>$null
        $dur = [double]($o | Select-Object -First 1)
    } catch { continue }
    if ($dur -lt 3.0 -or $dur -gt 10.0) { continue }
    $line = $txt | Where-Object { $_ -match [regex]::Escape($c.BaseName) } | Select-Object -First 1
    if (-not $line) { continue }
    $rows.Add([pscustomobject]@{ base = $c.BaseName; file = $c.FullName; dur = $dur; line = $line })
}
Write-Host ("3-10 s with transcript: " + $rows.Count)

function Show($r) {
    $t = ($r.line -split '\|')[-1].Trim()
    Write-Host ("  {0,-32} {1,6:N2}s  {2}" -f $r.base, $r.dur, $t)
}

$chosen = $null
foreach ($p in $prefs) {
    $hit = $rows | Where-Object { $_.base -match $p } | Select-Object -First 1
    if ($hit) { $chosen = $hit; Write-Host ("preferred match: " + $p); break }
}
if (-not $chosen) {
    Write-Host 'no preferred name matched; using the shortest 3-10 s line'
    $chosen = $rows | Sort-Object dur | Select-Object -First 1
}
if (-not $chosen) { throw 'no usable reference audio found' }

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
Copy-Item $chosen.file (Join-Path $OutDir 'yuuka_ref_01.wav') -Force
$refText = ($chosen.line -split '\|')[-1].Trim()
[System.IO.File]::WriteAllText((Join-Path $OutDir 'yuuka_ref_01.txt'), $refText,
                               (New-Object System.Text.UTF8Encoding($true)))

Write-Host ''
Write-Host '=== CHOSEN ==='
Show $chosen
Write-Host ("wrote: " + (Join-Path $OutDir 'yuuka_ref_01.wav'))
Write-Host ("text bytes: " + (Get-Item (Join-Path $OutDir 'yuuka_ref_01.txt')).Length)

Write-Host ''
Write-Host '=== other MemorialLobby / Lobby / LogIn lines (for reference) ==='
$rows | Where-Object { $_.base -match 'MemorialLobby|^Yuuka_Lobby|^Yuuka_LogIn' } |
    Sort-Object base | Select-Object -First 25 | ForEach-Object { Show $_ }
