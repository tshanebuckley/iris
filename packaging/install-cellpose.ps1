# recap @VERSION@: the Cellpose add-on for Windows (PyTorch and Cellpose-SAM, CPU).
#   install-cellpose.ps1 [recap folder]   default: %LOCALAPPDATA%\recap\@VERSION@ (where recap's installer puts it)
# recap's own installer runs this when this folder is next to it.
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$target = if ($args.Count -gt 0) { $args[0] } else { Join-Path $env:LOCALAPPDATA 'recap\@VERSION@' }
$launcher = Join-Path $target 'recap.bat'
if (-not (Test-Path $launcher)) { throw "recap @VERSION@ is not installed in ${target}: install recap first (Install recap.exe)" }
Write-Host "Installing Cellpose into $target\cellpose (a few minutes)..."
$dest = Join-Path $target 'cellpose'
if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
& (Join-Path $here 'pixi-unpack.exe') (Join-Path $here 'recap-cellpose-env.tar') -o $dest -s cmd -q
if ($LASTEXITCODE) { throw "unpacking failed ($LASTEXITCODE)" }

# Cellpose-SAM's weights, if this folder carries them (else Cellpose downloads them on first use)
$weights = @((Join-Path $here 'cellpose-models'), $here, (Split-Path -Parent $here)) | ForEach-Object {
    Get-ChildItem $_ -Filter 'cpsam' -File -ErrorAction SilentlyContinue
} | Select-Object -First 1
if ($weights) {
    $wdest = Join-Path $env:USERPROFILE '.cellpose\models'
    New-Item -ItemType Directory -Force -Path $wdest | Out-Null
    if (Test-Path (Join-Path $wdest 'cpsam')) { Write-Host "Cellpose-SAM weights already in $wdest (kept)" }
    else { Write-Host "Copying Cellpose-SAM's weights (about 1.1 GB)..."; Copy-Item $weights.FullName $wdest }
}
Write-Host "Checking that Cellpose runs here..."
& $launcher cellpose
if ($LASTEXITCODE) { throw "Cellpose does not run (see above)" }
Write-Host "Cellpose is installed: choose it in the app (Settings > 2. Segmentation > Model)."
