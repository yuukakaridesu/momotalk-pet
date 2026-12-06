
# inspect_glb_textures.ps1
# Decodes PNG textures embedded in a GLB and reports dimensions + opaque-pixel
# ratio. For a chibi/2-3-head character, the face texture covers a large share
# of the body texture's height; for adult proportions it is a small patch.
# ASCII-only.
param(
  [Parameter(Mandatory=$true)][string]$Glb,
  [string]$OutDir,
  [string]$Report
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

Add-Type -AssemblyName System.Drawing

$bytes = [System.IO.File]::ReadAllBytes($Glb)
$total = [BitConverter]::ToUInt32($bytes, 8)
$json = $null
$off = 12
while ($off -lt $total) {
    $clen = [BitConverter]::ToUInt32($bytes, $off)
    $ctype = [BitConverter]::ToUInt32($bytes, $off + 4)
    $cstart = $off + 8
    if ($ctype -eq 0x4E4F534A) { $json = [Text.Encoding]::UTF8.GetString($bytes, $cstart, $clen) | ConvertFrom-Json }
    $off = $cstart + $clen
}
$bufferViews = $json.bufferViews
# locate BIN chunk start again for slicing
$off = 12; $binStart = -1
while ($off -lt $total) {
    $clen = [BitConverter]::ToUInt32($bytes, $off)
    $ctype = [BitConverter]::ToUInt32($bytes, $off + 4)
    $cstart = $off + 8
    if ($ctype -eq 0x004E4942) { $binStart = $cstart }
    $off = $cstart + $clen
}

if ($OutDir) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }

$L = New-Object 'System.Collections.Generic.List[string]'
function A($s) { $L.Add($s) }
A "# Embedded texture inspection: ``$(Split-Path $Glb -Leaf)``"
A ''
A '| # | name | mime | px W | px H | aspect | opaque% | bytes |'
A '|---|---|---|---|---|---|---|---|'

$i = 0
$results = @()
foreach ($img in $json.images) {
    $nm = $img.name; if (-not $nm) { $nm = "image$i" }
    $bv = $bufferViews[[int]$img.bufferView]
    $start = $binStart + [int]$bv.byteOffset
    $len = [int]$bv.byteLength
    $ms = New-Object System.IO.MemoryStream
    $ms.Write($bytes, $start, $len)
    $ms.Position = 0
    $bmp = [System.Drawing.Bitmap]::FromStream($ms)
    $w = $bmp.Width; $h = $bmp.Height
    # opaque ratio via sampled grid (every 4th px) on the alpha channel
    $opaque = 0; $samples = 0
    for ($y = 0; $y -lt $h; $y += 4) {
        for ($x = 0; $x -lt $w; $x += 4) {
            $samples++
            if ($bmp.GetPixel($x, $y).A -gt 16) { $opaque++ }
        }
    }
    $pct = if ($samples -gt 0) { [math]::Round(100.0 * $opaque / $samples, 1) } else { 0 }
    $aspect = if ($h -gt 0) { [math]::Round($w / $h, 3) } else { 0 }
    A ("| {0} | ``{1}`` | {2} | {3} | {4} | {5} | {6} | {7} |" -f $i, $nm, $img.mimeType, $w, $h, $aspect, $pct, $len)
    $results += [pscustomobject]@{ Name = $nm; W = $w; H = $h; Opaque = $pct; Bytes = $len }
    if ($OutDir) {
        $safe = ($nm -replace '[^\w\-]', '_')
        $png = Join-Path $OutDir ("{0:D2}_{1}.png" -f $i, $safe)
        $bmp.Save($png, [System.Drawing.Imaging.ImageFormat]::Png)
    }
    $bmp.Dispose(); $ms.Dispose()
    $i++
}

A ''
A '## Interpretation aids'
A ''
$face = $results | Where-Object { $_.Name -match 'Face' } | Select-Object -First 1
$body = $results | Where-Object { $_.Name -match 'Body' } | Select-Object -First 1
$hair = $results | Where-Object { $_.Name -match 'Hair' } | Select-Object -First 1
foreach ($r in @($body, $face, $hair)) {
    if ($r) { A ("- ``{0}``: {1}x{2} px, {3}% opaque" -f $r.Name, $r.W, $r.H, $r.Opaque) }
}
A ''
A 'Rule of thumb: if the body atlas is a tall full-body UV sheet and the face'
A 'texture is a small square patch, the character is adult-proportioned. For a'
A '2-3 head chibi, the face occupies a much larger share of the body atlas.'

$txt = $L -join "`r`n"
if ($Report) { Set-Content -Path $Report -Value $txt -Encoding UTF8; Write-Host "wrote $Report" } else { Write-Host $txt }
