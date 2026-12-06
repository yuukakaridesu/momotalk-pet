
# dump_glb_tree.ps1 - print GLB scene graph with local and world transforms.
# ASCII-only.
param(
  [Parameter(Mandatory=$true)][string]$Glb,
  [string]$Out,
  [int]$MaxLines = 200
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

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

$L = New-Object 'System.Collections.Generic.List[string]'
function A($s) { $L.Add($s) }

A "# GLB scene graph: ``$(Split-Path $Glb -Leaf)``"
A ''
A "scenes: $($json.scenes.Count)  nodes: $($json.nodes.Count)  meshes: $($json.meshes.Count)  skins: $($json.skins.Count)"
if ($json.PSObject.Properties.Name -contains 'scene') { A "default scene index: $($json.scene)" }
A ''
if ($json.skins) {
    A '## skins'
    A ''
    A '| # | name | joints | skeleton |'
    A '|---|---|---|---|'
    for ($s = 0; $s -lt $json.skins.Count; $s++) {
        $sk = $json.skins[$s]
        $skn = $sk.name; if (-not $skn) { $skn = '(unnamed)' }
        $skel = $sk.skeleton; if ($null -eq $skel) { $skel = '-' }
        A ("| {0} | ``{1}`` | {2} | {3} |" -f $s, $skn, $sk.joints.Count, $skel)
    }
    A ''
}
A '## nodes'
A ''
A '| # | name | mesh | skin | T | R | S | children |'
A '|---|---|---|---|---|---|---|---|'
for ($i = 0; $i -lt $json.nodes.Count; $i++) {
    $nd = $json.nodes[$i]
    $nm = $nd.name; if (-not $nm) { $nm = '(unnamed)' }
    $mesh = if ($nd.PSObject.Properties.Name -contains 'mesh') { $nd.mesh } else { '-' }
    $skin = if ($nd.PSObject.Properties.Name -contains 'skin') { $nd.skin } else { '-' }
    $t = '-'; $r = '-'; $s = '-'
    if ($nd.PSObject.Properties.Name -contains 'translation' -and $nd.translation) { $t = ($nd.translation | ForEach-Object { '{0:F4}' -f [double]$_ }) -join ',' }
    if ($nd.PSObject.Properties.Name -contains 'rotation' -and $nd.rotation) { $r = ($nd.rotation | ForEach-Object { '{0:F4}' -f [double]$_ }) -join ',' }
    if ($nd.PSObject.Properties.Name -contains 'scale' -and $nd.scale) { $s = ($nd.scale | ForEach-Object { '{0:F4}' -f [double]$_ }) -join ',' }
    if ($nd.PSObject.Properties.Name -contains 'matrix' -and $nd.matrix) { $t = 'MATRIX'; $r = ($nd.matrix | ForEach-Object { '{0:F3}' -f [double]$_ }) -join ',' }
    $ch = '-'
    if ($nd.PSObject.Properties.Name -contains 'children' -and $nd.children) { $ch = ($nd.children -join ',') }
    A ("| {0} | ``{1}`` | {2} | {3} | {4} | {5} | {6} | {7} |" -f $i, $nm, $mesh, $skin, $t, $r, $s, $ch)
    if ($L.Count -gt $MaxLines) { A ''; A "... truncated ..."; break }
}

$txt = $L -join "`r`n"
if ($Out) { Set-Content -Path $Out -Value $txt -Encoding UTF8; Write-Host "wrote $Out ($($L.Count) lines)" } else { Write-Host $txt }
