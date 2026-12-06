
# probe_hf_tree.ps1 - list the lj1995/GPT-SoVITS repo tree via the HF mirror API.
# ASCII-only.
param([string]$Repo = 'lj1995/GPT-SoVITS', [string]$Sub = '', [string]$Mirror = 'https://hf-mirror.com')
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$u = "$Mirror/api/models/$Repo/tree/main"
if ($Sub) { $u = "$u/$Sub" }
Write-Host "GET $u"
$raw = & curl.exe -sS --max-time 40 $u
if (-not $raw) { Write-Host '  (empty response)'; exit 1 }
try { $items = $raw | ConvertFrom-Json } catch { Write-Host "  JSON parse failed: $($_.Exception.Message)"; Write-Host $raw; exit 2 }
if ($items -isnot [System.Array]) { $items = @($items) }
foreach ($it in $items) {
    $sz = ''
    if ($it.PSObject.Properties.Name -contains 'size' -and $it.size) { $sz = ('{0:N1} MB' -f ([double]$it.size / 1MB)) }
    Write-Host ("  {0,-6} {1,-52} {2}" -f $it.type, $it.path, $sz)
}
Write-Host ("  total entries: " + $items.Count)
