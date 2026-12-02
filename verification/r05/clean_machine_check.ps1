<#
.SYNOPSIS
    Zero-Python operator helper for independent R05 clean-machine Windows verification.
.DESCRIPTION
    Verifies SHA256.json integrity against the distribution files, checks HKCU installation
    state, shortcuts, and runtime data preservation without bypassing Windows security controls.
#>
param(
    [Parameter(Mandatory)][string]$DistDir,
    [ValidateSet('VerifyHashes', 'VerifyInstalled', 'VerifyUninstalled')]
    [string]$Step = 'VerifyHashes',
    [string]$FormerInstallDir
)
$ErrorActionPreference = 'Stop'
$dist = (Resolve-Path -LiteralPath $DistDir).Path
$manifestPath = Join-Path $dist 'SHA256.json'
$regPath = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ProductClassifierV2'
$desktopLnk = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'Product Classifier V2.lnk'
$startMenuLnk = Join-Path ([Environment]::GetFolderPath('Programs')) 'Product Classifier V2.lnk'
$runtimeDir = Join-Path $env:LOCALAPPDATA 'ProductClassifierV2'

if ($Step -eq 'VerifyHashes') {
    if (!(Test-Path -LiteralPath $manifestPath)) { throw "Missing SHA256.json in $dist" }
    $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding utf8 | ConvertFrom-Json
    Write-Host "Version       : $($manifest.version) (Windows $($manifest.windows_version), $($manifest.architecture))"
    Write-Host "Source Commit : $($manifest.source_commit)"
    Write-Host "Source Dirty  : $($manifest.source_dirty)"
    Write-Host "Code Signed   : $($manifest.signed)"
    if ($manifest.source_dirty -isnot [bool] -or $manifest.source_dirty -or $manifest.architecture -ne 'x64' `
        -or $manifest.version -notmatch '^\d+\.\d+\.\d+(?:-rc\.\d+)?$' -or $manifest.source_commit -notmatch '^[a-f0-9]{40}$') {
        throw 'Invalid source or architecture metadata.'
    }
    foreach ($name in @("ProductClassifierV2-$($manifest.version)-x64-Setup.exe", "ProductClassifierV2-$($manifest.version)-x64-Portable.zip")) {
        $items = @($manifest.artifacts | Where-Object name -CEQ $name)
        if ($items.Count -ne 1) { throw "Expected exactly one manifest entry for $name" }
        $item = $items[0]
        $candidate = Join-Path $dist $item.name
        if (!(Test-Path -LiteralPath $candidate -PathType Leaf)) { throw "Missing distribution file: $name" }
        $actualHash = (Get-FileHash -LiteralPath $candidate -Algorithm SHA256).Hash.ToLowerInvariant()
        $actualBytes = (Get-Item -LiteralPath $candidate).Length
        if ($actualHash -ne $item.sha256 -or $actualBytes -ne $item.bytes) {
            throw "Hash/size mismatch for $($item.name): expected $($item.sha256) ($($item.bytes)B), got $actualHash ($actualBytes B)"
        }
        Write-Host "[PASS] $($item.name) : $actualBytes bytes : $actualHash"
    }
    exit 0
}

if ($Step -eq 'VerifyInstalled') {
    if (!(Test-Path -LiteralPath $regPath)) { throw 'Missing HKCU Uninstall registry entry.' }
    $reg = Get-ItemProperty -LiteralPath $regPath
    $installLoc = $reg.InstallLocation
    $exe = Join-Path $installLoc 'app\ProductClassifierV2.exe'
    $marker = Join-Path $installLoc '.pcv2-install'
    if (!(Test-Path -LiteralPath $exe)) { throw "Missing installed executable: $exe" }
    if (!(Test-Path -LiteralPath $marker)) { throw "Missing ownership marker: $marker" }
    if (!(Test-Path -LiteralPath $desktopLnk)) { throw "Missing Desktop shortcut: $desktopLnk" }
    if (!(Test-Path -LiteralPath $startMenuLnk)) { throw "Missing Start Menu shortcut: $startMenuLnk" }
    $scProc = Start-Process -FilePath $exe -ArgumentList '--self-check' -Wait -PassThru
    if ($scProc.ExitCode -ne 0) { throw "Installed executable --self-check failed with code $($scProc.ExitCode)" }
    Write-Host "[PASS] Installed version $($reg.DisplayVersion) at $installLoc"
    Write-Host "[PASS] Desktop & Start Menu shortcuts verified; --self-check exited 0."
    if (Test-Path -LiteralPath $runtimeDir) {
        Write-Host "[INFO] Runtime data directory present: $runtimeDir"
    }
    exit 0
}

if ($Step -eq 'VerifyUninstalled') {
    if (!$FormerInstallDir) { throw 'Supply the directory recorded during VerifyInstalled via -FormerInstallDir.' }
    if (Test-Path -LiteralPath (Join-Path $FormerInstallDir 'app\ProductClassifierV2.exe')) { throw 'Installed executable still exists.' }
    if (Test-Path -LiteralPath $regPath) { throw 'HKCU Uninstall registry entry still exists.' }
    if (Test-Path -LiteralPath $desktopLnk) { throw 'Desktop shortcut was not removed.' }
    if (Test-Path -LiteralPath $startMenuLnk) { throw 'Start Menu shortcut was not removed.' }
    if (!(Test-Path -LiteralPath $runtimeDir)) { throw "Runtime data directory was unexpectedly removed: $runtimeDir" }
    Write-Host "[PASS] Binaries, shortcuts, and HKCU registry removed."
    Write-Host "[PASS] Runtime directory still exists: $runtimeDir. Compare job/config hashes recorded before uninstall."
    exit 0
}
