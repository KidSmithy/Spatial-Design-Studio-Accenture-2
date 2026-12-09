<#
.SYNOPSIS
  Renames the local (gitignored) blender_soilworks data folders to the new names.

.DESCRIPTION
  civil                  -> zone1_civil
  civil_dual_optical     -> zone1_civil_optical
  huntington_v2_optical  -> huntington_optical

  Dry run by default: prints what would move. Pass -Apply to move.
  Safe to rerun. If the new folder already exists (for example because git created it for tracked
  files), the old folder's contents are merged into it; nothing is overwritten. Close Blender and any
  running pipeline first, because open .blend files and running scripts hold paths in the old folders.

.EXAMPLE
  powershell -File scripts/tools/migrate_local_folders.ps1          # dry run
  powershell -File scripts/tools/migrate_local_folders.ps1 -Apply   # do it
#>
param([switch]$Apply)

$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$base = Join-Path $root "blender_soilworks"
$map = [ordered]@{
    "civil"                 = "zone1_civil"
    "civil_dual_optical"    = "zone1_civil_optical"
    "huntington_v2_optical" = "huntington_optical"
}

function Get-Size($p) {
    $s = (Get-ChildItem $p -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
    if ($null -eq $s) { 0 } else { $s }
}

foreach ($old in $map.Keys) {
    $new = $map[$old]
    $src = Join-Path $base $old
    $dst = Join-Path $base $new
    if (-not (Test-Path $src)) { Write-Host ("skip   {0}: not present (already migrated?)" -f $old); continue }
    $mb = "{0:N1} MB" -f ((Get-Size $src) / 1MB)
    if (-not (Test-Path $dst)) {
        Write-Host ("move   {0} -> {1}   ({2})" -f $old, $new, $mb)
        if ($Apply) { Move-Item -LiteralPath $src -Destination $dst }
        continue
    }
    Write-Host ("merge  {0} -> {1}   ({2}); existing files in {1} are kept" -f $old, $new, $mb)
    foreach ($child in Get-ChildItem -LiteralPath $src -Force) {
        $target = Join-Path $dst $child.Name
        if (Test-Path $target) {
            if ($child.PSIsContainer) {
                Write-Host ("         merge dir  {0}" -f $child.Name)
                if ($Apply) {
                    Get-ChildItem -LiteralPath $child.FullName -Force | ForEach-Object {
                        $t2 = Join-Path $target $_.Name
                        if (-not (Test-Path $t2)) { Move-Item -LiteralPath $_.FullName -Destination $t2 }
                        else { Write-Host ("         kept existing {0}" -f $t2) }
                    }
                }
            } else {
                Write-Host ("         kept existing {0}" -f $child.Name)
            }
        } else {
            Write-Host ("         move       {0}" -f $child.Name)
            if ($Apply) { Move-Item -LiteralPath $child.FullName -Destination $target }
        }
    }
    if ($Apply -and -not (Get-ChildItem -LiteralPath $src -Recurse -Force -ErrorAction SilentlyContinue)) {
        Remove-Item -LiteralPath $src -Recurse -Force
    }
}
if (-not $Apply) { Write-Host "`nDry run only. Re-run with -Apply to move the folders." }
