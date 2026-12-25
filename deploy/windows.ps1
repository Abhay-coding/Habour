# Run from any directory using Windows PowerShell with Python 3.11+ installed.
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$destination = if ($env:HARBOR_BUILD_DIR) { $env:HARBOR_BUILD_DIR } else { 'dist' }
$python = '.harbor-tools\buildenv\Scripts\python.exe'
if (!(Test-Path $python)) {
    python -m venv .harbor-tools\buildenv
    if ($LASTEXITCODE) { throw 'Cannot create packaging environment' }
}
& $python -m pip install --disable-pip-version-check -r requirements.txt pyinstaller==6.22.0
if ($LASTEXITCODE) { throw 'Dependency installation failed' }
& $python deploy/icon.py
if ($LASTEXITCODE) { throw 'Cannot build icon' }
& $python -m PyInstaller --distpath $destination --noconfirm --windowed --onefile --noupx --log-level WARN --name Harbor --icon "$PWD\build\Harbor.ico" --add-data "$PWD\build\Harbor.ico:." --specpath build --paths . --add-data "$PWD\harbor\static:harbor/static" --copy-metadata flask harbor\desktop.py
if ($LASTEXITCODE) { throw 'Build failed' }
$exe = (Resolve-Path -LiteralPath (Join-Path $destination 'Harbor.exe')).Path
if ($env:HARBOR_SIGNING_THUMBPRINT) {
    $thumbprint = $env:HARBOR_SIGNING_THUMBPRINT.Trim()
    if ($thumbprint -notmatch '^[A-Fa-f0-9]{40}$') { throw 'Invalid signing certificate thumbprint' }
    $cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert |
        Where-Object { $_.Thumbprint -eq $thumbprint -and $_.HasPrivateKey }
    if (!$cert) { throw 'Signing certificate with its private key is required' }
    $signature = Set-AuthenticodeSignature -FilePath $exe -Certificate $cert -HashAlgorithm SHA256
    if ($signature.Status -ne 'Valid' -or (Get-AuthenticodeSignature -FilePath $exe).Status -ne 'Valid') {
        throw 'Harbor.exe signing failed'
    }
} else {
    Write-Warning 'Unsigned preview. Set HARBOR_SIGNING_THUMBPRINT for a signed build.'
}
$check = Start-Process -FilePath $exe -ArgumentList '--self-test' -WindowStyle Hidden -PassThru
if (!$check.WaitForExit(90000) -or $check.ExitCode -ne 0) { throw 'Packaged application check failed' }
$hash = (Get-FileHash -Algorithm SHA256 $exe).Hash.ToLowerInvariant()
Set-Content -Encoding ascii -Path "$exe.sha256" -Value "$hash  Harbor.exe"
Write-Output "$exe  $hash"
