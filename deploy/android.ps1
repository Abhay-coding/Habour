# Build the signed Harbor.apk that phones download after pairing.
# Needs Node.js, JAVA_HOME (JDK 17), ANDROID_HOME and HARBOR_ANDROID_KEY.
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
Set-Location $project

# A build signed with another key can never update an installed app, so never guess one.
$keyFile = $env:HARBOR_ANDROID_KEY
if (!$keyFile -or !(Test-Path -LiteralPath $keyFile)) { throw 'Set HARBOR_ANDROID_KEY to your signing key.properties file' }
$key = @{}
foreach ($line in Get-Content -LiteralPath $keyFile) {
    $name, $value = $line -split '=', 2
    if ($value) { $key[$name.Trim()] = $value.Trim() }
}
foreach ($name in 'storeFile', 'storePassword', 'keyAlias', 'keyPassword') {
    if (!$key[$name]) { throw "The signing file has no $name" }
}
if (!(Test-Path -LiteralPath $key.storeFile)) { throw 'The signing key is missing' }
foreach ($name in 'JAVA_HOME', 'ANDROID_HOME') {
    $folder = [Environment]::GetEnvironmentVariable($name)
    if (!$folder -or !(Test-Path -LiteralPath $folder)) { throw "Set $name first" }
}

# Android's native tools fail in folders with spaces.
$work = if ($env:HARBOR_ANDROID_WORK) { $env:HARBOR_ANDROID_WORK } else { Join-Path $env:SystemDrive 'harbor-build' }
if ($work -match '\s') { throw 'Set HARBOR_ANDROID_WORK to a folder without spaces' }
$app = Join-Path $work 'mobile'
# Java cannot open its internal sockets under some Windows temp paths.
$temp = Join-Path $work 'temp'
New-Item -ItemType Directory -Force $temp | Out-Null
$env:TEMP = $env:TMP = $temp
$source = Join-Path $project 'mobile'
# Full paths, so the Android code inside mobile\modules is still copied.
$skip = foreach ($root in $source, $app) { foreach ($name in 'android', 'ios') { Join-Path $root $name } }
robocopy $source $app /MIR /XD @skip node_modules .expo dist /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw 'Cannot copy the phone app' }

$version = [regex]::Match((Get-Content -Raw harbor/__init__.py), 'VERSION = "(\d+)\.(\d+)\.(\d+)"')
if (!$version.Success) { throw 'Release builds need a plain version number' }
$major, $minor, $patch = 1..3 | ForEach-Object { [int]$version.Groups[$_].Value }
$env:HARBOR_APP_VERSION = "$major.$minor.$patch"
$env:HARBOR_APP_CODE = "$($major * 1000000 + $minor * 10000 + $patch)"
$env:CI = '1'
$env:EXPO_NO_TELEMETRY = '1'
$secrets = @{
    'ORG_GRADLE_PROJECT_android.injected.signing.store.file' = $key.storeFile
    'ORG_GRADLE_PROJECT_android.injected.signing.store.password' = $key.storePassword
    'ORG_GRADLE_PROJECT_android.injected.signing.key.alias' = $key.keyAlias
    'ORG_GRADLE_PROJECT_android.injected.signing.key.password' = $key.keyPassword
}
Push-Location $app
# npm, Expo and Gradle write progress to the error stream. Exit codes decide.
$ErrorActionPreference = 'Continue'
try {
    npm ci --no-audit --no-fund
    if ($LASTEXITCODE) { throw 'Cannot install the phone app packages' }
    # React Native draws native views such as the camera only with its exact React version.
    $react = (Get-Content -Raw node_modules/react/package.json | ConvertFrom-Json).version
    $renderer = 'node_modules/react-native/Libraries/Renderer/implementations/ReactNativeRenderer-prod.js'
    if (!(Select-String -Quiet -SimpleMatch "reconcilerVersion: `"$react`"" $renderer)) { throw "React $react does not match React Native" }
    npx expo prebuild --platform android --clean --no-install
    if ($LASTEXITCODE) { throw 'Cannot prepare the Android project' }
    foreach ($name in $secrets.Keys) { [Environment]::SetEnvironmentVariable($name, $secrets[$name]) }
    Set-Location android
    ./gradlew.bat assembleRelease --no-daemon --console=plain '-PreactNativeArchitectures=arm64-v8a,armeabi-v7a,x86_64'
    if ($LASTEXITCODE) { throw 'Android build failed' }
} finally {
    foreach ($name in $secrets.Keys) { [Environment]::SetEnvironmentVariable($name, $null) }
    Pop-Location
    $ErrorActionPreference = 'Stop'
}

$built = Join-Path $app 'android\app\build\outputs\apk\release\app-release.apk'
$tools = Get-ChildItem (Join-Path $env:ANDROID_HOME 'build-tools') | Sort-Object { [version]($_.Name -replace '-.*') } | Select-Object -Last 1
$signer = & (Join-Path $tools.FullName 'apksigner.bat') verify --print-certs $built
if ($LASTEXITCODE) { throw 'The app is not signed correctly' }
if ($signer -match 'CN=Android Debug') { throw 'The app was signed with a test key' }
New-Item -ItemType Directory -Force dist | Out-Null
Copy-Item -LiteralPath $built dist/Harbor.apk -Force
$hash = (Get-FileHash -Algorithm SHA256 dist/Harbor.apk).Hash.ToLowerInvariant()
Set-Content -Encoding ascii -Path dist/Harbor.apk.sha256 -Value "$hash  Harbor.apk"
Write-Output "Harbor.apk $env:HARBOR_APP_VERSION $hash"
