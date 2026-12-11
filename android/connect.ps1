[CmdletBinding()]
param(
    [string] $Device,
    [string] $Apk,
    [string] $AdbPath
)
$ErrorActionPreference = 'Stop'
if (-not $AdbPath) {
    $command = Get-Command adb.exe -ErrorAction SilentlyContinue
    if ($command) { $AdbPath = $command.Source }
    elseif ($env:ANDROID_HOME) { $AdbPath = Join-Path $env:ANDROID_HOME 'platform-tools/adb.exe' }
    elseif ($env:LOCALAPPDATA) { $AdbPath = Join-Path $env:LOCALAPPDATA 'Android/Sdk/platform-tools/adb.exe' }
}
if (-not $AdbPath -or -not (Test-Path -LiteralPath $AdbPath -PathType Leaf)) {
    throw 'Install Android SDK Platform-Tools or supply -AdbPath with the path to adb.exe.'
}
if ($Apk) { $Apk = (Resolve-Path -LiteralPath $Apk).Path }
$health = Invoke-RestMethod -Uri 'http://localhost:8080/api/v1/health/ready' -TimeoutSec 5
if (-not $health.ok) { throw 'Start the local Ukrytie server on port 8080.' }
$listing = & $AdbPath devices
if ($LASTEXITCODE -ne 0) { throw 'ADB could not list devices.' }
$online = @(foreach ($line in $listing) {
    if ($line -match '^(\S+)\s+device\s*$') { $Matches[1] }
})
if (-not $online.Count) { throw 'Connect and unlock the phone, enable USB debugging, and approve this computer.' }
if (-not $Device) {
    if ($online.Count -ne 1) { throw 'Several devices are online. Choose one with -Device (see adb devices).' }
    $Device = $online[0]
}
if ($online -notcontains $Device) { throw 'The selected device is offline or has not approved USB debugging.' }
& $AdbPath -s $Device reverse tcp:8080 tcp:8080
if ($LASTEXITCODE -ne 0) { throw 'ADB could not connect device port 8080 to the local server.' }
if ($Apk) {
    & $AdbPath -s $Device install -r $Apk
    if ($LASTEXITCODE -ne 0) { throw 'APK installation failed.' }
}
$launch = & $AdbPath -s $Device shell am start -W -n ru.ukrytie.mobile/.MainActivity
if ($LASTEXITCODE -ne 0 -or -not ($launch -match '^Status: ok\s*$')) {
    throw 'The app could not start. If this is the first run, supply -Apk.'
}
Write-Output 'Ukrytie is running. Keep the USB connection active while using the local server.'
