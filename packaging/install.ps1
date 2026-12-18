# recap @VERSION@: offline installer for Windows. Started by "Install recap.exe" (packaging/installer.cs).
#   install.ps1 [folder]     default: %LOCALAPPDATA%\recap\@VERSION@
# Set RECAP_NO_ICON=1 to skip the desktop icon, RECAP_QUIET_INSTALL=1 for no message box at the end
# (recap Setup sets it: it says itself how the installation went).
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$target = if ($args.Count -gt 0) { $args[0] } else { Join-Path $env:LOCALAPPDATA 'recap\@VERSION@' }

# At the end, a message box says that recap is installed, or that it is not and why (also when this
# window is behind others). Not from recap Setup, in a test (CI), or where there is no desktop.
function Tell([string]$text, [bool]$ok) {
    if ($env:RECAP_QUIET_INSTALL -eq '1' -or $env:CI) { return }
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $icon = if ($ok) { [System.Windows.Forms.MessageBoxIcon]::Information } else { [System.Windows.Forms.MessageBoxIcon]::Error }
        [void][System.Windows.Forms.MessageBox]::Show($text, 'recap @VERSION@', [System.Windows.Forms.MessageBoxButtons]::OK, $icon)
    } catch { }
}
trap {
    Write-Host ""
    Write-Host "NOT INSTALLED: $_"
    Tell "recap @VERSION@ was NOT installed.`n`n$_`n`nThe installer's window has the details." $false
    exit 1
}
Write-Host "Installing recap @VERSION@ into $target (a few minutes)..."
# a recap already in that folder (an older version installed there) is replaced, not mixed with
if ((Test-Path (Join-Path $target 'recap.bat')) -and (Test-Path (Join-Path $target 'env'))) {
    Write-Host "Replacing the recap that is in $target (close it first if it is open)..."
    try { Remove-Item -Recurse -Force $target }
    catch { throw "The recap in $target is in use: close recap, then run this installer again." }
}
New-Item -ItemType Directory -Force -Path $target | Out-Null
# pixi-unpack reads the pack from disk (a self-extracting script this size does not fit in PowerShell)
& (Join-Path $here 'pixi-unpack.exe') (Join-Path $here 'recap-env.tar') -o $target -s cmd -q
if ($LASTEXITCODE) { throw "unpacking failed ($LASTEXITCODE)" }

# the pretrained StarDist model, so the first run needs no internet (kept if already there)
$keras = Join-Path $env:USERPROFILE '.keras\models'
if (Test-Path (Join-Path $keras 'StarDist2D\2D_versatile_fluo')) {
    Write-Host "StarDist model already in $keras (kept)"
} else {
    New-Item -ItemType Directory -Force -Path $keras | Out-Null
    Copy-Item -Recurse -Force (Join-Path $here 'stardist-models\StarDist2D') $keras
}

$launcher = Join-Path $target 'recap.bat'
@'
@echo off
rem recap launcher: activates the installed environment and runs recap.
setlocal
if exist "%~dp0activate.bat" (
    call "%~dp0activate.bat"
) else (
    set "PATH=%~dp0env;%~dp0env\Library\mingw-w64\bin;%~dp0env\Library\usr\bin;%~dp0env\Library\bin;%~dp0env\Scripts;%PATH%"
)
set "RECAP_LAUNCHER=%~f0"
"%~dp0env\python.exe" -m recap %*
'@ | Set-Content -Encoding ASCII $launcher
& $launcher --version
if ($LASTEXITCODE) { throw "recap does not start after unpacking (code $LASTEXITCODE)" }

# older versions next to this one are removed (set RECAP_KEEP_OLDER=1 to keep them); workspaces are never touched
if ($env:RECAP_KEEP_OLDER -ne '1') { & $launcher remove-older }
# the script AI apps (Claude, OpenCode...) start recap with now starts this version
& $launcher stable-launcher | Out-Null
if ($env:RECAP_NO_ICON -ne '1') { & $launcher desktop-icon }
Write-Host ""
Write-Host "Done. Open recap from its desktop icon, or run:  `"$launcher`" --help"
Tell "recap @VERSION@ is installed in`n$target`n`nOpen it from the recap icon on the desktop." $true
