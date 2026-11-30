param(
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$MakeNsis,
    [string]$Version = '0.4.0-rc.1'
)
$ErrorActionPreference = 'Stop'
if ($Version -notmatch '^(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?$') { throw 'Expected x.y.z or x.y.z-rc.n' }
$parts = @([int]$Matches[1], [int]$Matches[2], [int]$Matches[3], [int]$Matches[4])
if ($parts | Where-Object { $_ -gt 65535 }) { throw 'Windows version component out of range' }
$numeric = $parts -join '.'
$tuple = $parts -join ','
$root = (Resolve-Path "$PSScriptRoot/../..").Path
$Python = (Resolve-Path -LiteralPath $Python).Path
$MakeNsis = (Resolve-Path -LiteralPath $MakeNsis).Path
$env:NSISDIR = (Resolve-Path "$MakeNsis/../../share/nsis" -ErrorAction SilentlyContinue).Path
if (!$env:NSISDIR) { $env:NSISDIR = Split-Path -Parent $MakeNsis }
if ((& $MakeNsis /VERSION) -ne 'v3.12') { throw 'Expected NSIS 3.12' }
& $Python -c 'import platform; assert platform.machine() == "AMD64" and platform.python_version() == "3.12.6"'
if ($LASTEXITCODE) { throw 'Expected CPython 3.12.6 Windows AMD64' }

$stage = Join-Path $root "runtime/r04-build/$Version"
$out = Join-Path $root "runtime/r04-dist/$Version"
New-Item -ItemType Directory -Force $stage, $out | Out-Null
$icon = Join-Path $stage 'app.ico'
& $Python "$PSScriptRoot/icon.py" $icon
if ($LASTEXITCODE) { throw 'Failed to generate icon' }
$resource = Join-Path $stage 'version.txt'
@"
VSVersionInfo(ffi=FixedFileInfo(filevers=($tuple), prodvers=($tuple), mask=0x3f, flags=0,
 OS=0x40004, fileType=1, subtype=0, date=(0,0)), kids=[
 StringFileInfo([StringTable('040904B0', [
  StringStruct('ProductName', 'Product Classifier V2'),
  StringStruct('FileDescription', 'Product Classifier V2 Desktop'),
  StringStruct('OriginalFilename', 'ProductClassifierV2.exe'),
  StringStruct('FileVersion', '$Version'), StringStruct('ProductVersion', '$Version')])]),
 VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"@ | Set-Content -Encoding utf8 $resource

$workerFiles = & $Python -c "import sys; sys.path.insert(0,r'$root/src'); from product_classifier.production import WORKER_MODULES; print(' '.join(x+'.py' for x in (*WORKER_MODULES,'production_worker')))"
if ($LASTEXITCODE -or !$workerFiles) { throw 'Could not enumerate pinned worker sources' }
$dataArgs = @()
foreach ($file in $workerFiles.Split(' ')) {
    $dataArgs += @('--add-data', "$root/src/product_classifier/${file}:product_classifier")
}
& $Python -m PyInstaller --noconfirm --clean --noupx --onedir --windowed --name ProductClassifierV2 `
    --workpath "$stage/work" --distpath "$stage/dist" --specpath $stage --paths "$root/src" `
    --icon $icon --version-file $resource --add-data "${icon}:." --collect-data product_classifier `
    --collect-submodules modal_proto --copy-metadata modal --hidden-import modal @dataArgs "$PSScriptRoot/desktop.py"
if ($LASTEXITCODE) { throw 'PyInstaller failed' }
$payload = "$stage/dist/ProductClassifierV2"
$setup = "$out/ProductClassifierV2-$Version-x64-Setup.exe"
& $MakeNsis /INPUTCHARSET UTF8 "/DVERSION=$Version" "/DWINDOWS_VERSION=$numeric" `
    "/DAPP_ICON=$icon" "/DPAYLOAD=$payload" "/DSETUP=$setup" "$PSScriptRoot/setup.nsi"
if ($LASTEXITCODE) { throw 'NSIS failed' }

$zip = "$out/ProductClassifierV2-$Version-x64-Portable.zip"
Compress-Archive -LiteralPath $payload -DestinationPath $zip -Force
$commit = git -C $root rev-parse HEAD
$dirty = [bool](git -C $root status --porcelain)
$manifest = [ordered]@{ version=$Version; windows_version=$numeric; architecture='x64';
    source_commit=$commit; source_dirty=$dirty; signed=$false; artifacts=@() }
foreach ($artifact in @($setup, $zip, "$payload/ProductClassifierV2.exe")) {
    $entry = Get-Item -LiteralPath $artifact
    $manifest.artifacts += [ordered]@{ name=$entry.Name; bytes=$entry.Length;
        sha256=(Get-FileHash -LiteralPath $entry.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
}
$manifest | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 "$out/SHA256.json"
Write-Output $out
