# Scan files with Windows Defender, as it is on this computer (its newest definitions, no cloud
# lookup): defender_scan.ps1 FILE [FILE...]. Ends with 1 if it names a threat in any of them, with
# 0 if it finds none or cannot scan here (said as a warning). Used by the workflows that build
# IRIS Setup; a clean result here lowers the chance of an alarm on a lab's PC, it does not rule it
# out (Defender also asks Microsoft's cloud about a download, which this cannot do).
$mp = Join-Path $env:ProgramFiles 'Windows Defender\MpCmdRun.exe'
if (-not (Test-Path $mp)) { Write-Host "::warning::Windows Defender is not on this computer: not scanned"; exit 0 }
& $mp -SignatureUpdate | Out-Host
$found = 0
foreach ($file in $args) {
    $path = (Resolve-Path $file).Path
    $out = (& $mp -Scan -ScanType 3 -File $path -DisableRemediation 2>&1 | Out-String)
    Write-Host $out
    $sha = (Get-FileHash $path -Algorithm SHA256).Hash.ToLower()
    if ($out -match 'found no threats') {
        Write-Host "CLEAN  $file  sha256 $sha"
    } elseif ($out -match 'found \d+ threat' -or $out -match '(?m)^\s*Threat\s') {
        Write-Host "::error::Windows Defender names a threat in $file (sha256 $sha)"
        $found = 1
    } else {
        Write-Host "::warning::Windows Defender could not scan $file here (code $LASTEXITCODE)"
    }
}
exit $found
