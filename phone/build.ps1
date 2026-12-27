# phone/build.ps1: builds Jarvis.apk. The Flutter SDK, Android SDK, JDK and signing key live in one
# folder: JARVIS_ANDROID_TOOLS, or D:ndroid-build if that is not set.
param([switch]$Pilot)
$ErrorActionPreference = "Stop"
$env:JARVIS_PHONE_PILOT = if ($Pilot) { "1" } else { "0" }
$out = if ($Pilot) { "Jarvis-pilot.apk" } else { "Jarvis.apk" }
$tools = if ($env:JARVIS_ANDROID_TOOLS) { $env:JARVIS_ANDROID_TOOLS } else { "D:\android-build" }
$env:JAVA_HOME         = (Get-ChildItem $tools -Directory -Filter "jdk-*" | Select-Object -First 1).FullName
$env:ANDROID_HOME      = Join-Path $tools "sdk"
$env:ANDROID_SDK_ROOT  = $env:ANDROID_HOME
$env:ANDROID_USER_HOME = Join-Path $tools "android-user-home"
$env:GRADLE_USER_HOME  = Join-Path $tools "gradle-home"
$env:PUB_CACHE         = Join-Path $tools "pub-cache"
$env:Path = "$tools\flutter\bin;$env:JAVA_HOME\bin;$env:ANDROID_HOME\platform-tools;$env:Path"

Set-Location $PSScriptRoot
# Flutter keeps its own record of the JDK and SDK (in %APPDATA%\.flutter_settings),
# which still named C: after the move; point it at D: every time.
flutter config --jdk-dir $env:JAVA_HOME --android-sdk $env:ANDROID_HOME | Out-Null
# Tools write harmless notes to stderr (javac: "uses a deprecated API"); only the exit code
# says whether a build failed, so stderr must not stop the script.
$ErrorActionPreference = "Continue"
flutter pub get
if ($LASTEXITCODE -ne 0) { throw "flutter pub get failed ($LASTEXITCODE)" }
flutter build apk --release --split-per-abi --target-platform android-arm64
if ($LASTEXITCODE -ne 0) { throw "flutter build failed ($LASTEXITCODE)" }
Copy-Item "build\app\outputs\flutter-apk\app-arm64-v8a-release.apk" (Join-Path (Split-Path $PSScriptRoot) $out) -Force
if (-not $Pilot) {
    # What the phone is offered over Wi-Fi (GET /api/phone/app): written last, so it never names a half-copied file.
    $apk = Join-Path (Split-Path $PSScriptRoot) $out
    $v = ((Select-String -Path "pubspec.yaml" -Pattern '^version: ([\d.]+)\+').Matches[0]).Groups[1].Value
    $j = @{ version = $v; size = (Get-Item $apk).Length; sha256 = (Get-FileHash $apk -Algorithm SHA256).Hash.ToLower() } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText("$apk.json", $j)
}
Write-Host "$out updated in $(Split-Path $PSScriptRoot)"
