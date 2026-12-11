param(
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$MakeNsis,
    [string]$Version = '0.4.0-rc.28',
    # RC.25: also open the frozen Desktop window once on synthetic Demo data (needs an interactive desktop).
    [switch]$DesktopSmoke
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
& $Python -c "import platform; assert platform.machine() == 'AMD64' and platform.python_version() == '3.12.6'"
if ($LASTEXITCODE) { throw 'Expected CPython 3.12.6 Windows AMD64' }

$stage = Join-Path $root "runtime/r04-build/$Version"
$out = Join-Path $root "runtime/r04-dist/$Version"
New-Item -ItemType Directory -Force $stage, $out | Out-Null
$icon = Join-Path $stage 'app.ico'
& $Python "$PSScriptRoot/icon.py" $icon
if ($LASTEXITCODE) { throw 'Failed to generate icon' }
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$resource = Join-Path $stage 'version.txt'
$versionContent = @"
VSVersionInfo(ffi=FixedFileInfo(filevers=($tuple), prodvers=($tuple), mask=0x3f, flags=0,
 OS=0x40004, fileType=1, subtype=0, date=(0,0)), kids=[
 StringFileInfo([StringTable('040904B0', [
  StringStruct('ProductName', 'Product Classifier V2'),
  StringStruct('FileDescription', 'Product Classifier V2 Desktop'),
  StringStruct('OriginalFilename', 'ProductClassifierV2.exe'),
  StringStruct('FileVersion', '$Version'), StringStruct('ProductVersion', '$Version')])]),
 VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"@
[System.IO.File]::WriteAllText($resource, $versionContent, $utf8NoBom)

$workerFiles = & $Python -c "import sys; sys.path.insert(0,r'$root/src'); from product_classifier.production import WORKER_MODULES; extra = ('__init__','modal_app_entry','modal_backend','modal_background','modal_connection','modal_response','modal_worker','production','production_artifacts','production_media','production_recovery','production_worker','linux_worker','remote','remote_artifacts','io','input_selection','evidence','deploy_config','user_messages'); fast = tuple('fast_v2/' + p.stem for p in __import__('pathlib').Path(r'$root/src/product_classifier/fast_v2').glob('*.py')); mods = sorted(set(WORKER_MODULES) | set(extra) | set(fast)); print(' '.join(x+'.py' for x in mods))"
if ($LASTEXITCODE -or !$workerFiles) { throw 'Could not enumerate pinned worker sources' }
$dataArgs = @(
    '--add-data', "$root/src/product_classifier/ui_assets:product_classifier/ui_assets"
)
foreach ($file in $workerFiles.Split(' ')) {
    # Keep each source in its package folder (fast_v2/*.py must not land flat in product_classifier/): the
    # Modal image is built from this folder, and the worker fingerprint covers deploy_config and fast_v2.
    $dest = 'product_classifier/' + (Split-Path -Parent $file)
    $dataArgs += @('--add-data', "$root/src/product_classifier/${file}:$($dest.TrimEnd('/'))")
}
$prevPyPath = $env:PYTHONPATH
$env:PYTHONPATH = "$root/src"
try {
    # PIL is excluded: the Desktop never decodes images (the worker does); only icon.py uses it, at build time.
    & $Python -m PyInstaller --noconfirm --clean --noupx --onedir --windowed --name ProductClassifierV2 `
        --workpath "$stage/work" --distpath "$stage/dist" --specpath $stage --paths "$root/src" `
        --icon $icon --version-file $resource --add-data "${icon}:." --collect-data product_classifier `
        --collect-data certifi --collect-data modal --collect-submodules modal --collect-submodules modal_proto `
        --collect-submodules aiohttp --copy-metadata modal --hidden-import modal `
        --hidden-import aiohttp.web --hidden-import webview.platforms.winforms `
        --hidden-import webview.platforms.edgechromium --hidden-import clr --copy-metadata pywebview `
        --copy-metadata pythonnet --exclude-module PIL @dataArgs "$PSScriptRoot/desktop.py"
    if ($LASTEXITCODE) { throw 'PyInstaller failed' }
} finally {
    $env:PYTHONPATH = $prevPyPath
}
$payload = "$stage/dist/ProductClassifierV2"

# Third-party notices next to the executable (internal use only; all bundled licenses are permissive).
& $Python "$PSScriptRoot/notices.py" "$PSScriptRoot/requirements-build.txt" "$payload/THIRD_PARTY_NOTICES.txt"
if ($LASTEXITCODE) { throw 'Failed to write third-party notices' }
# Update AI builds the Modal image from these bundled sources: each must be byte-identical to the release tree.
foreach ($file in $workerFiles.Split(' ')) {
    $bundled = "$payload/_internal/product_classifier/$file"
    if (!(Test-Path -LiteralPath $bundled) -or (Get-FileHash -LiteralPath $bundled).Hash -ne
            (Get-FileHash -LiteralPath "$root/src/product_classifier/$file").Hash) {
        throw "Bundled worker source missing or different: $file"
    }
}
# PyMuPDF (AGPL) belongs to the remote worker image only; it must never ship in the Windows payload.
if (Get-ChildItem -LiteralPath $payload -Recurse | Where-Object { $_.Name -match '^(fitz|pymupdf|PyMuPDF)' }) {
    throw 'PyMuPDF must not be bundled in the Desktop payload'
}

# Verify bundled UI assets, Modal SDK builder data files, zero leaked private files, and frozen runtime self-check.
foreach ($asset in @('index.html', 'styles.css', 'app.js')) {
    if (!(Test-Path -LiteralPath "$payload/_internal/product_classifier/ui_assets/$asset")) {
        throw "Missing bundled UI asset: $asset"
    }
}
if (!(Test-Path -LiteralPath "$payload/_internal/modal/builder/base-images.json")) {
    throw 'Missing bundled Modal SDK data file: modal/builder/base-images.json'
}
foreach ($lib in @('Microsoft.Web.WebView2.Core.dll', 'Microsoft.Web.WebView2.WinForms.dll',
                   'runtimes/win-x64/native/WebView2Loader.dll')) {
    if (!(Test-Path -LiteralPath "$payload/_internal/webview/lib/$lib")) { throw "Missing bundled WebView2 SDK file: $lib" }
}
$forbidden = Get-ChildItem -LiteralPath $payload -Recurse -File | Where-Object {
    $isPublicCa = $_.FullName -like "*\_internal\certifi\cacert.pem"
    !$isPublicCa -and (
        $_.Name -match '^(admin\.json|admin_config\.json|kaggle\.json|\.env)$' -or
        $_.Extension -match '^\.(sqlite|sqlite3|csv|xlsx|pem|key)$'
    )
}
if ($forbidden) { throw "Forbidden private/runtime artifact found in payload: $($forbidden[0].FullName)" }
# The payload is a GUI-subsystem exe: PowerShell's `&` would not wait for it, so wait explicitly for the exit code.
$check = Start-Process -FilePath "$payload/ProductClassifierV2.exe" -ArgumentList '--self-check' -Wait -PassThru
if ($check.ExitCode) { throw "Frozen executable self-check failed ($($check.ExitCode))" }
if ($DesktopSmoke) {
    $smokeDir = Join-Path $stage 'desktop-smoke'
    Remove-Item -LiteralPath $smokeDir -Recurse -Force -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force $smokeDir | Out-Null
    $report = Join-Path $smokeDir 'report.json'
    $smoke = Start-Process -FilePath "$payload/ProductClassifierV2.exe" -Wait -PassThru `
        -ArgumentList @('--data-dir', "`"$smokeDir/data`"", '--smoke-test', "`"$report`"")
    $result = Get-Content -LiteralPath $report -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($smoke.ExitCode -or $result.renderer -ne 'edgechromium' -or !$result.has_dashboard -or !$result.styles_loaded -or
        $result.upload_rows -ne 2 -or $result.demo_state -ne 'COMPLETED' -or $result.download_status -ne 200) {
        throw "Frozen Desktop smoke test failed: $(Get-Content -LiteralPath $report -Raw)"
    }
}

$setup = "$out/ProductClassifierV2-$Version-x64-Setup.exe"
& $MakeNsis /INPUTCHARSET UTF8 "/DVERSION=$Version" "/DWINDOWS_VERSION=$numeric" `
    "/DAPP_ICON=$icon" "/DPAYLOAD=$payload" "/DSETUP=$setup" "$PSScriptRoot/setup.nsi"
if ($LASTEXITCODE) { throw 'NSIS failed' }

$zip = "$out/ProductClassifierV2-$Version-x64-Portable.zip"
Compress-Archive -LiteralPath $payload -DestinationPath $zip -Force
$commit = (git -C $root rev-parse HEAD).Trim()
$dirty = [bool](git -C $root status --porcelain)
# The worker this Desktop deploys with Cập nhật AI, by full fingerprint (what the release allowlists and pins).
$worker = & $Python -c "import sys; sys.path.insert(0,r'$root/src'); from product_classifier import production as p, deploy_profiles as d; print(p.worker_compatibility_sha256(), p.worker_bundle_sha256(), d.RELEASE_PROFILE)"
if ($LASTEXITCODE -or !$worker) { throw 'Could not compute the worker fingerprint' }
$worker = $worker.Split(' ')
$manifest = [ordered]@{ version=$Version; windows_version=$numeric; architecture='x64';
    source_commit=$commit; source_dirty=$dirty; signed=$false;
    worker_sha256=$worker[0]; worker_bundle_sha256=$worker[1]; release_profile=$worker[2]; artifacts=@() }
foreach ($artifact in @($setup, $zip, "$payload/ProductClassifierV2.exe")) {
    $entry = Get-Item -LiteralPath $artifact
    $manifest.artifacts += [ordered]@{ name=$entry.Name; bytes=$entry.Length;
        sha256=(Get-FileHash -LiteralPath $entry.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
}
[System.IO.File]::WriteAllText("$out/SHA256.json", ($manifest | ConvertTo-Json -Depth 5) + "`n", $utf8NoBom)
Write-Output $out
