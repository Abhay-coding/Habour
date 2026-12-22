# Owner-approved, unattended update for a closed Windows installation.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Installed,
    [Parameter(Mandatory)][ValidatePattern('^v[0-9]+\.[0-9]+\.[0-9]+$')][string]$Version,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$Sha256,
    [string]$Downloaded
)
$ErrorActionPreference = 'Stop'

function Assert-HarborPackage([string]$Path, [string]$Expected) {
    if ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $Expected) {
        throw 'Harbor package checksum mismatch.'
    }
    $process = Start-Process -FilePath $Path -ArgumentList '--self-test' -WindowStyle Hidden -PassThru
    if (!$process.WaitForExit(90000) -or $process.ExitCode -ne 0) {
        throw 'Harbor package failed its isolated startup check.'
    }
}

$file = Get-Item -LiteralPath $Installed
if ($file.Name -ne 'Harbor.exe' -or $file.PSIsContainer -or
    ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'Select an existing, direct Harbor.exe file.'
}
$live = $file.FullName
$lock = [IO.File]::Open("$live.update.lock", 'OpenOrCreate', 'ReadWrite', 'None')
try {
    $original = (Get-FileHash -LiteralPath $live -Algorithm SHA256).Hash
    if ($original -eq $Sha256) {
        Write-Output 'The approved build is already installed.'
        return
    }
    if (Get-Process -Name Harbor -ErrorAction SilentlyContinue | Where-Object { !$_.Path -or $_.Path -eq $live }) {
        throw 'Harbor is running. Update deferred until it is closed.'
    }
    $folder = Join-Path $file.DirectoryName ("Harbor-update-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $folder | Out-Null
    $incoming = Join-Path $folder 'download.bin'
    $candidate = Join-Path $folder 'candidate.exe'
    $previous = Join-Path $folder 'previous.exe'
    $failed = Join-Path $folder 'failed.bin'
    if ($Downloaded) {
        Copy-Item -LiteralPath $Downloaded -Destination $incoming
    } else {
        $url = "https://github.com/Abhay-coding/Habour/releases/download/$Version/Harbor.exe"
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $incoming -TimeoutSec 180
    }
    if ((Get-FileHash -LiteralPath $incoming).Hash -ne $Sha256) {
        throw 'Harbor package checksum mismatch.'
    }
    Move-Item -LiteralPath $incoming -Destination $candidate
    Assert-HarborPackage $candidate $Sha256
    if ((Get-FileHash -LiteralPath $live).Hash -ne $original -or
        (Get-FileHash -LiteralPath $candidate).Hash -ne $Sha256) {
        throw 'Files changed during staging. Update cancelled.'
    }
    [IO.File]::Replace($candidate, $live, $previous)
    try {
        Assert-HarborPackage $live $Sha256
    } catch {
        if ((Get-FileHash -LiteralPath $previous).Hash -ne $original) {
            throw "Previous file changed. Inspect $folder before restoring."
        }
        [IO.File]::Replace($previous, $live, $failed)
        Assert-HarborPackage $live $original
        throw 'Update failed. The previous version was restored and checked.'
    }
    Write-Output "Harbor $Version installed and checked. Previous EXE saved at $previous"
} finally {
    $lock.Dispose()
}
