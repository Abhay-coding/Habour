# Run from any directory using Windows PowerShell with Python 3.11+ installed.
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$python = '.harbor-tools\buildenv\Scripts\python.exe'
if (!(Test-Path $python)) {
    python -m venv .harbor-tools\buildenv
    if ($LASTEXITCODE) { throw 'Cannot create packaging environment' }
}
& $python -m pip install --disable-pip-version-check -r requirements.txt pyinstaller==6.22.0
if ($LASTEXITCODE) { throw 'Dependency installation failed' }
& $python deploy/icon.py
if ($LASTEXITCODE) { throw 'Cannot build icon' }
& $python -m PyInstaller --noconfirm --windowed --onefile --noupx --log-level WARN --name Harbor --icon "$PWD\build\Harbor.ico" --add-data "$PWD\build\Harbor.ico:." --specpath build --paths . --add-data "$PWD\harbor\static:harbor/static" --copy-metadata flask harbor\desktop.py
if ($LASTEXITCODE) { throw 'Build failed' }
$exe = (Resolve-Path dist\Harbor.exe).Path
$check = Start-Process -FilePath $exe -ArgumentList '--self-test' -WindowStyle Hidden -PassThru
if (!$check.WaitForExit(90000) -or $check.ExitCode -ne 0) { throw 'Packaged application check failed' }
$hash = (Get-FileHash -Algorithm SHA256 $exe).Hash.ToLowerInvariant()
Set-Content -Encoding ascii -Path "$exe.sha256" -Value "$hash  Harbor.exe"
Write-Output "$exe  $hash"
