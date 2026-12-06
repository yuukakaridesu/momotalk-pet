
# analyze_glb_proportions.ps1
# Measures a GLB's real world-space geometry: bounding box, per-mesh boxes,
# height-slice volume/width histogram, and a geometric head-to-body ratio.
# ASCII-only (Windows PowerShell 5.1 reads BOM-less files as the ANSI codepage).
param(
  [Parameter(Mandatory=$true)][string]$Glb,
  [string]$Out,
  [int]$Slices = 24
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
trap {
    Write-Host ("TRAP at line " + $_.InvocationInfo.ScriptLineNumber + " : " + $_.Exception.Message)
    Write-Host ("  source: " + $_.InvocationInfo.Line.Trim())
    Write-Host ($_.ScriptStackTrace)
    exit 3
}

$bytes = [System.IO.File]::ReadAllBytes($Glb)
$magic = [Text.Encoding]::ASCII.GetString($bytes, 0, 4)
if ($magic -ne 'glTF') { throw "not a GLB: magic=$magic" }
$total = [BitConverter]::ToUInt32($bytes, 8)

$json = $null; $binc = $null
$off = 12
while ($off -lt $total) {
    $clen = [BitConverter]::ToUInt32($bytes, $off)
    $ctype = [BitConverter]::ToUInt32($bytes, $off + 4)
    $cstart = $off + 8
    if ($ctype -eq 0x4E4F534A) {
        $json = [Text.Encoding]::UTF8.GetString($bytes, $cstart, $clen) | ConvertFrom-Json
    } elseif ($ctype -eq 0x004E4942) {
        $binc = New-Object byte[] $clen
        [Array]::Copy($bytes, $cstart, $binc, 0, $clen)
    }
    $off = $cstart + $clen
}
if (-not $json) { throw 'no JSON chunk' }
if (-not $binc) { throw 'no BIN chunk' }

$nodes = $json.nodes
$meshes = $json.meshes
$accessors = $json.accessors
$bufferViews = $json.bufferViews

$compSize = @{ 5120 = 1; 5121 = 1; 5122 = 2; 5123 = 2; 5125 = 4; 5126 = 4 }
$compFmt  = @{ 5120 = 'b'; 5121 = 'B'; 5122 = 'h'; 5123 = 'H'; 5125 = 'I'; 5126 = 'f' }
$ncomp    = @{ SCALAR = 1; VEC2 = 2; VEC3 = 3; VEC4 = 4; MAT2 = 4; MAT3 = 9; MAT4 = 16 }

function Read-Accessor([int]$idx, [int]$want) {
    # want = component index to extract (0=x,1=y,2=z); returns double[]
    $acc = $accessors[$idx]
    $n = [int]$acc.count
    $nc = $ncomp[$acc.type]
    $size = $compSize[[int]$acc.componentType]
    $fmt = $compFmt[[int]$acc.componentType]
    $res = New-Object double[] $n
    if ($null -eq $acc.bufferView) { return $res }
    $bv = $bufferViews[[int]$acc.bufferView]
    $base = 0
    if ($bv.PSObject.Properties.Name -contains 'byteOffset') { $base += [int]$bv.byteOffset }
    if ($acc.PSObject.Properties.Name -contains 'byteOffset') { $base += [int]$acc.byteOffset }
    $stride = $nc * $size
    if ($bv.PSObject.Properties.Name -contains 'byteStride' -and $bv.byteStride) { $stride = [int]$bv.byteStride }
    for ($i = 0; $i -lt $n; $i++) {
        $res[$i] = [BitConverter]::ToSingle($binc, $base + $i * $stride + $want * $size)
    }
    return $res
}

# ---- parent map + world matrices (column-major 4x4 as double[16])
$parentOf = @{}
for ($i = 0; $i -lt $nodes.Count; $i++) {
    if ($nodes[$i].PSObject.Properties.Name -contains 'children') {
        foreach ($c in $nodes[$i].children) { if (-not $parentOf.ContainsKey([int]$c)) { $parentOf[[int]$c] = $i } }
    }
}
function Mat-Mul($a, $b) {
    $o = New-Object double[] 16
    for ($c = 0; $c -lt 4; $c++) {
        for ($r = 0; $r -lt 4; $r++) {
            $s = 0.0
            for ($k = 0; $k -lt 4; $k++) { $s += $a[$k * 4 + $r] * $b[$c * 4 + $k] }
            $o[$c * 4 + $r] = $s
        }
    }
    return $o
}
function Mat-FromNode($nd) {
    if ($nd.PSObject.Properties.Name -contains 'matrix' -and $nd.matrix) {
        $src = $nd.matrix
        $mm = New-Object double[] 16
        for ($q = 0; $q -lt 16; $q++) { $mm[$q] = [double]$src[$q] }
        return $mm
    }
    $t = @(0.0, 0.0, 0.0); $r = @(0.0, 0.0, 0.0, 1.0); $s = @(1.0, 1.0, 1.0)
    if ($nd.PSObject.Properties.Name -contains 'translation' -and $nd.translation) { $t = $nd.translation }
    if ($nd.PSObject.Properties.Name -contains 'rotation' -and $nd.rotation) { $r = $nd.rotation }
    if ($nd.PSObject.Properties.Name -contains 'scale' -and $nd.scale) { $s = $nd.scale }
    $x = [double]$r[0]; $y = [double]$r[1]; $z = [double]$r[2]; $w = [double]$r[3]
    $m = New-Object double[] 16
    $m[0] = 1 - 2 * ($y * $y + $z * $z); $m[1] = 2 * ($x * $y + $z * $w); $m[2] = 2 * ($x * $z - $y * $w); $m[3] = 0
    $m[4] = 2 * ($x * $y - $z * $w); $m[5] = 1 - 2 * ($x * $x + $z * $z); $m[6] = 2 * ($y * $z + $x * $w); $m[7] = 0
    $m[8] = 2 * ($x * $z + $y * $w); $m[9] = 2 * ($y * $z - $x * $w); $m[10] = 1 - 2 * ($x * $x + $y * $y); $m[11] = 0
    for ($c = 0; $c -lt 3; $c++) { for ($rr = 0; $rr -lt 3; $rr++) { $m[$c * 4 + $rr] = $m[$c * 4 + $rr] * [double]$s[$c] } }
    $m[12] = [double]$t[0]; $m[13] = [double]$t[1]; $m[14] = [double]$t[2]; $m[15] = 1
    return $m
}
$world = @{}
function Get-World([int]$i, $seen) {
    if ($world.ContainsKey($i)) { return $world[$i] }
    if ($null -eq $seen) { $seen = New-Object 'System.Collections.Generic.HashSet[int]' }
    if (-not $seen.Add($i)) { return [double[]]@(1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1) }
    $local = Mat-FromNode $nodes[$i]
    if ($parentOf.ContainsKey($i)) { $m = Mat-Mul (Get-World $parentOf[$i] $seen) $local } else { $m = $local }
    $world[$i] = $m
    return $m
}
for ($i = 0; $i -lt $nodes.Count; $i++) { [void](Get-World $i $null) }

# Report the scene roots - a GLB can have several, each with its own transform.
$rootIdx = @()
if ($json.PSObject.Properties.Name -contains 'scenes' -and $json.scenes.Count -gt 0) {
    $si = 0
    if ($json.PSObject.Properties.Name -contains 'scene' -and $null -ne $json.scene) { $si = [int]$json.scene }
    if ($json.scenes[$si].PSObject.Properties.Name -contains 'nodes') { $rootIdx = @($json.scenes[$si].nodes | ForEach-Object { [int]$_ }) }
}
$roots = @()
foreach ($ri in $rootIdx) {
    $nm = $nodes[$ri].name; if (-not $nm) { $nm = "node$ri" }
    $rm = $world[$ri]
    $hasRot = -not ([math]::Abs($rm[0] - 1) -lt 1e-6 -and [math]::Abs($rm[5] - 1) -lt 1e-6 -and [math]::Abs($rm[10] - 1) -lt 1e-6)
    $roots += [pscustomobject]@{ idx = $ri; name = $nm; rotated = $hasRot }
}

function Xform($m, $x, $y, $z) {
    $dx = [double]$x; $dy = [double]$y; $dz = [double]$z
    $a0 = [double]$m[0]; $a4 = [double]$m[4]; $a8 = [double]$m[8]; $a12 = [double]$m[12]
    $b1 = [double]$m[1]; $b5 = [double]$m[5]; $b9 = [double]$m[9]; $b13 = [double]$m[13]
    $c2 = [double]$m[2]; $c6 = [double]$m[6]; $c10 = [double]$m[10]; $c14 = [double]$m[14]
    $X = (($a0 * $dx) + ($a4 * $dy) + ($a8 * $dz)) + $a12
    $Y = (($b1 * $dx) + ($b5 * $dy) + ($b9 * $dz)) + $b13
    $Z = (($c2 * $dx) + ($c6 * $dy) + ($c10 * $dz)) + $c14
    return @([double]$X, [double]$Y, [double]$Z)
}

# ---- gather world-space points per mesh
$meshBoxes = [ordered]@{}
$allX = New-Object 'System.Collections.Generic.List[double]'
$allY = New-Object 'System.Collections.Generic.List[double]'
$allZ = New-Object 'System.Collections.Generic.List[double]'
$totalVerts = 0

for ($i = 0; $i -lt $nodes.Count; $i++) {
    $nd = $nodes[$i]
    if (-not ($nd.PSObject.Properties.Name -contains 'mesh')) { continue }
    $mesh = $meshes[[int]$nd.mesh]
    $m = $world[$i]
    $pts = New-Object 'System.Collections.Generic.List[object]'
    $lpts = New-Object 'System.Collections.Generic.List[object]'
    foreach ($prim in $mesh.primitives) {
        if (-not ($prim.attributes.PSObject.Properties.Name -contains 'POSITION')) { continue }
        $axis = @(
            (Read-Accessor ([int]$prim.attributes.POSITION) 0),
            (Read-Accessor ([int]$prim.attributes.POSITION) 1),
            (Read-Accessor ([int]$prim.attributes.POSITION) 2)
        )
        for ($k = 0; $k -lt $axis[0].Length; $k++) {
            $lx = [double]$axis[0][$k]; $ly = [double]$axis[1][$k]; $lz = [double]$axis[2][$k]
            $lpts.Add(@($lx, $ly, $lz))
            $pts.Add((Xform $m $lx $ly $lz))
        }
    }
    if ($pts.Count -eq 0) { continue }
    $px = @($pts | ForEach-Object { $_[0] }); $py = @($pts | ForEach-Object { $_[1] }); $pz = @($pts | ForEach-Object { $_[2] })
    $name = $mesh.name; if (-not $name) { $name = "mesh$($nd.mesh)" }
    $key = $name; $suffix = 0
    while ($meshBoxes.Contains($key)) { $suffix++; $key = "$name`#$suffix" }
    # local-frame bbox (mesh's own coordinate system, before node transform)
    $lxs = @($lpts | ForEach-Object { [double]$_[0] }); $lys = @($lpts | ForEach-Object { [double]$_[1] }); $lzs = @($lpts | ForEach-Object { [double]$_[2] })
    $meshBoxes[$key] = [pscustomobject]@{
        node = $nd.name; verts = $pts.Count
        minX = ($px | Measure-Object -Minimum).Minimum; maxX = ($px | Measure-Object -Maximum).Maximum
        minY = ($py | Measure-Object -Minimum).Minimum; maxY = ($py | Measure-Object -Maximum).Maximum
        minZ = ($pz | Measure-Object -Minimum).Minimum; maxZ = ($pz | Measure-Object -Maximum).Maximum
        lmin = @(($lxs | Measure-Object -Minimum).Minimum, ($lys | Measure-Object -Minimum).Minimum, ($lzs | Measure-Object -Minimum).Minimum)
        lmax = @(($lxs | Measure-Object -Maximum).Maximum, ($lys | Measure-Object -Maximum).Maximum, ($lzs | Measure-Object -Maximum).Maximum)
        rotated = $roots | Where-Object { $_.idx -eq $i } | ForEach-Object { $_.rotated }
    }
    if ($mesh.name -match '_Body$' -and -not $script:bodyLocalPts) {
        $script:bodyLocalPts = $lpts
        $script:bodyNodeIdx = $i
    }
    if ($mesh.name -match '_Body$') {
        $script:bodyWorldPts = $pts
    }
    foreach ($v in $px) { $allX.Add($v) }
    foreach ($v in $py) { $allY.Add($v) }
    foreach ($v in $pz) { $allZ.Add($v) }
    $totalVerts += $pts.Count
}

# ---- helper: up-axis + slice histogram + geometric head/body ratio
function Measure-Points($pts, [int]$Slices) {
    $xs = New-Object 'System.Collections.Generic.List[double]'
    $ys = New-Object 'System.Collections.Generic.List[double]'
    $zs = New-Object 'System.Collections.Generic.List[double]'
    foreach ($p in $pts) { $xs.Add([double]$p[0]); $ys.Add([double]$p[1]); $zs.Add([double]$p[2]) }
    $mn = @(($xs | Measure-Object -Minimum).Minimum, ($ys | Measure-Object -Minimum).Minimum, ($zs | Measure-Object -Minimum).Minimum)
    $mx = @(($xs | Measure-Object -Maximum).Maximum, ($ys | Measure-Object -Maximum).Maximum, ($zs | Measure-Object -Maximum).Maximum)
    $sz = @(($mx[0] - $mn[0]), ($mx[1] - $mn[1]), ($mx[2] - $mn[2]))
    $up = 0; if ($sz[1] -gt $sz[$up]) { $up = 1 }; if ($sz[2] -gt $sz[$up]) { $up = 2 }
    $span = $sz[$up]
    $hAxes = @(0, 1, 2) | Where-Object { $_ -ne $up }
    $hAxis = if ($sz[$hAxes[0]] -ge $sz[$hAxes[1]]) { $hAxes[0] } else { $hAxes[1] }
    $valsAll = @{ 0 = $xs; 1 = $ys; 2 = $zs }
    $vals = $valsAll[$up]; $hVals = $valsAll[$hAxis]
    $lo = $mn[$up]
    $bh = $span / $Slices
    $hist = New-Object int[] $Slices
    $wmin = New-Object double[] $Slices; $wmax = New-Object double[] $Slices
    for ($s = 0; $s -lt $Slices; $s++) { $wmin[$s] = [double]::MaxValue; $wmax[$s] = [double]::MinValue }
    for ($k = 0; $k -lt $vals.Count; $k++) {
        $s = [int][math]::Floor(([double]$vals[$k] - $lo) / $bh)
        if ($s -lt 0) { $s = 0 }; if ($s -ge $Slices) { $s = $Slices - 1 }
        $hist[$s]++
        $h = [double]$hVals[$k]
        if ($h -lt $wmin[$s]) { $wmin[$s] = $h }
        if ($h -gt $wmax[$s]) { $wmax[$s] = $h }
    }
    $widths = New-Object double[] $Slices
    for ($s = 0; $s -lt $Slices; $s++) { if ($hist[$s] -gt 0) { $widths[$s] = $wmax[$s] - $wmin[$s] } }
    $chinIdx = -1
    for ($s = $Slices - 2; $s -ge 1; $s--) {
        if ($hist[$s] -gt 0 -and $widths[$s] -lt $widths[$s + 1] -and $widths[$s] -le $widths[$s - 1]) { $chinIdx = $s; break }
    }
    $headH = $null; $heads = $null; $chinCoord = $null
    if ($chinIdx -ge 0) {
        $chinCoord = $lo + ($chinIdx + 1) * $bh
        $headH = $mx[$up] - $chinCoord
        if ($headH -gt 0) { $heads = $span / $headH }
    }
    return [pscustomobject]@{
        min = $mn; max = $mx; size = $sz; up = $up; upName = 'XYZ'[$up]; span = $span
        lo = $lo; bh = $bh; hist = $hist; widths = $widths
        chinIdx = $chinIdx; chinCoord = $chinCoord; headH = $headH; heads = $heads
    }
}


# ---- aggregate stats: the Body mesh (the actual character), world space and
#      its own local frame. Props (halo/weapon/calculator) are excluded here,
#      they would otherwise inflate the height and ruin the proportions.
$allPts = New-Object 'System.Collections.Generic.List[object]'
for ($i = 0; $i -lt $nodes.Count; $i++) {
    $nd = $nodes[$i]
    if (-not ($nd.PSObject.Properties.Name -contains 'mesh')) { continue }
    $mesh = $meshes[[int]$nd.mesh]
    if ($mesh.name -notmatch '_Body$') { continue }
    $m = $world[$i]
    foreach ($prim in $mesh.primitives) {
        if (-not ($prim.attributes.PSObject.Properties.Name -contains 'POSITION')) { continue }
        $axis = @(
            (Read-Accessor ([int]$prim.attributes.POSITION) 0),
            (Read-Accessor ([int]$prim.attributes.POSITION) 1),
            (Read-Accessor ([int]$prim.attributes.POSITION) 2)
        )
        for ($k = 0; $k -lt $axis[0].Length; $k++) { $allPts.Add((Xform $m ([double]$axis[0][$k]) ([double]$axis[1][$k]) ([double]$axis[2][$k]))) }
    }
    break
}

$sceneM = Measure-Points $allPts $Slices
$up = $sceneM.up; $upName = $sceneM.upName; $span = $sceneM.span
$lo = $sceneM.lo; $bh = $sceneM.bh; $hist = $sceneM.hist; $widths = $sceneM.widths
$top = $sceneM.max[$up]
$chinIdx = $sceneM.chinIdx; $chinCoord = $sceneM.chinCoord; $headH = $sceneM.headH; $heads = $sceneM.heads
$bMinX = $sceneM.min[0]; $bMinY = $sceneM.min[1]; $bMinZ = $sceneM.min[2]
$bMaxX = $sceneM.max[0]; $bMaxY = $sceneM.max[1]; $bMaxZ = $sceneM.max[2]
$sx = $sceneM.size[0]; $sy = $sceneM.size[1]; $sz = $sceneM.size[2]

# Body mesh measured in ITS OWN local axes (this is the character's real body)
$bodyLocalM = $null
if ($bodyLocalPts) { $bodyLocalM = Measure-Points $bodyLocalPts $Slices }

# bone world positions
$boneNames = @('Bip001 Pelvis', 'Bip001 Spine', 'Bip001 Spine1', 'Bip001 Neck', 'Bip001 Head', 'Bip001 L Foot', 'Bip001 R Foot')
$bones = [ordered]@{}
for ($i = 0; $i -lt $nodes.Count; $i++) {
    $nm = $nodes[$i].name
    if ($nm -and ($boneNames -contains $nm)) {
        $m = $world[$i]
        $bones[$nm] = @($m[12], $m[13], $m[14])
    }
}
$headJoint = $null; $neckJoint = $null
if ($bones.Contains('Bip001 Head')) { $headJoint = $bones['Bip001 Head'] }
if ($bones.Contains('Bip001 Neck')) { $neckJoint = $bones['Bip001 Neck'] }

# ---------------------------------------------------------------- report
$L = New-Object 'System.Collections.Generic.List[string]'
function A($s) { $L.Add($s) }
A "# GLB geometry measurements: ``$(Split-Path $Glb -Leaf)``"
A ''
A "> Generated by ``tools/analyze_glb_proportions.ps1`` (zero third-party deps)."
A ''
A '## 0. Scene roots (a GLB can have several, each with its own transform)'
A ''
A '| node | name | non-identity rotation |'
A '|---|---|---|'
foreach ($r in $roots) { A ("| {0} | ``{1}`` | {2} |" -f $r.idx, $r.name, $r.rotated) }
A ''
A '> The body mesh carries its own root transform (MeshRootZUp / FBX Z-up -> Y-up),'
A '> so the mesh is authored Z-up while the exported scene is Y-up. Any analysis that'
A '> ignores this reports a wrong up-axis and wrong height.'
A ''
A '## 1. Body mesh, world space (props excluded)'
A ''
A '| axis | min | max | size |'
A '|---|---|---|---|'
for ($k = 0; $k -lt 3; $k++) {
    A ("| {0} | {1:F4} | {2:F4} | **{3:F4}** |" -f 'XYZ'[$k], $sceneM.min[$k], $sceneM.max[$k], $sceneM.size[$k])
}
A ''
A "- up axis = **$upName**; **character height = $('{0:F4}' -f $span) units**"
A "- body vertices measured: $totalVerts"
A ''
A '## 2. Per-mesh boxes (world space, node transforms applied)'
A ''
A '| mesh | node | verts | minY | maxY | height | minX | maxX |'
A '|---|---|---|---|---|---|---|---|'
foreach ($k in $meshBoxes.Keys) {
    $v = $meshBoxes[$k]
    A ("| ``{0}`` | {1} | {2} | {3:F4} | {4:F4} | {5:F4} | {6:F4} | {7:F4} |" -f $k, $v.node, $v.verts, $v.minY, $v.maxY, ($v.maxY - $v.minY), $v.minX, $v.maxX)
}
A ''
A '### 2b. Body mesh in its own local axes (pre-transform)'
A ''
if ($bodyLocalM) {
    A '| axis | min | max | size |'
    A '|---|---|---|---|'
    for ($k = 0; $k -lt 3; $k++) {
        A ("| {0} | {1:F4} | {2:F4} | **{3:F4}** |" -f 'XYZ'[$k], $bodyLocalM.min[$k], $bodyLocalM.max[$k], $bodyLocalM.size[$k])
    }
    A ''
    A ("- local up axis = **{0}**; local height = **{1:F4} units**" -f $bodyLocalM.upName, $bodyLocalM.span)
    A ("- **local head-to-body ratio = {0:F2} heads**" -f $bodyLocalM.heads)
    A ("  - local chin at {0:F4}, local head height {1:F4}" -f $bodyLocalM.chinCoord, $bodyLocalM.headH)
} else { A '- body local points unavailable' }
A ''
A "## 3. Height-slice histogram along $upName ($Slices slices, $('{0:F4}' -f $bh) units each)"
A ''
A '| slice | from | to | verts | horiz width |'
A '|---|---|---|---|---|'
for ($s = 0; $s -lt $Slices; $s++) {
    A ("| {0} | {1:F3} | {2:F3} | {3} | {4:F4} |" -f $s, ($lo + $s * $bh), ($lo + ($s + 1) * $bh), $hist[$s], $widths[$s])
}
A ''
A '## 4. Head-to-body ratio'
A ''
A "- character height (body mesh, world space): **$('{0:F4}' -f $span) units**"
if ($bodyLocalM) {
    A ("- **head-to-body ratio = {0:F2} heads (local frame)**" -f $bodyLocalM.heads)
    $hv = if ($bodyLocalM.heads -le 3.6) { '**chibi / SD (<=3.6 heads)**' } elseif ($bodyLocalM.heads -le 5.5) { 'semi-chibi (3.6-5.5 heads)' } else { '**adult proportions (>=5.5 heads)**' }
    A ("  - verdict: $hv")
}
if ($headJoint -and $neckJoint) {
    $nj = @($neckJoint | ForEach-Object { [double]$_ })
    $headBoneY = [double]$headJoint[1]
    $neckBoneY = [double]$nj[1]
    A ("- bone check (world space): neck at Y={0:F4}, head at Y={1:F4}, top of body at Y={2:F4}" -f $neckBoneY, $headBoneY, $sceneM.max[1])
    $scaleGuess = $span / 1.60
    A ("- if the character is 160 cm tall, 1 unit = {0:F3} m and the head is about {1:F1} cm" -f $scaleGuess, (($bodyLocalM.headH) * $scaleGuess * 100))
}
A ''
A '## 5. Key bone world positions'
A ''
A '| bone | X | Y | Z |'
A '|---|---|---|---|'
foreach ($k in $bones.Keys) {
    $c = $bones[$k]
    A ("| ``{0}`` | {1:F4} | {2:F4} | {3:F4} |" -f $k, $c[0], $c[1], $c[2])
}
A ''
$txt = $L -join "`r`n"
if ($Out) {
    Set-Content -Path $Out -Value $txt -Encoding UTF8
    Write-Host "wrote $Out"
} else {
    Write-Host $txt
}
