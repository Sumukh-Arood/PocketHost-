# PocketHost Universal ADB Preparation Script (Windows PowerShell)
# Run from Windows PowerShell with USB Debugging enabled and `adb.exe` installed.

$ErrorActionPreference = "Stop"
Write-Host "=== PocketHost Universal Android ADB Setup (Windows) ==="

if (-not (Get-Command adb -ErrorAction SilentlyContinue)) {
    Write-Error "adb.exe not found in PATH. Install Android SDK Platform Tools: winget install --id Google.PlatformTools -e"
    exit 1
}

Write-Host "[1/5] Waiting for connected Android device..."
adb wait-for-device
$state = (adb get-state).Trim()
if ($state -ne "device") {
    Write-Error "ADB device not ready (state='$state'). Accept the USB Debugging prompt on your phone."
    exit 1
}

$manufacturer = (adb shell getprop ro.product.manufacturer).Trim()
$model = (adb shell getprop ro.product.model).Trim()
$androidVer = (adb shell getprop ro.build.version.release).Trim()
$sdkInt = [int]((adb shell getprop ro.build.version.sdk).Trim())
$abi = (adb shell getprop ro.product.cpu.abi).Trim()
Write-Host "Detected: Manufacturer=$manufacturer, Model=$model, Android=$androidVer (SDK $sdkInt), ABI=$abi"

Write-Host "[2/5] Configuring background process limits..."
if ($sdkInt -ge 31) {
    adb shell "/system/bin/device_config set_sync_disabled_for_tests persistent" | Out-Null
    adb shell "/system/bin/device_config put activity_manager max_phantom_processes 2147483647" | Out-Null
    adb shell "settings put global settings_enable_monitor_phantom_procs false" | Out-Null
    Write-Host "Android 12+ Phantom Process Killer disabled."
} else {
    Write-Host "Android < 12 (SDK $sdkInt): Phantom Process Killer not applicable."
}

Write-Host "[3/5] Whitelisting Termux packages from Doze / Battery Optimization..."
foreach ($pkg in @("com.termux", "com.termux.api", "com.termux.boot", "com.termux.widget")) {
    adb shell "dumpsys deviceidle whitelist +$pkg" | Out-Null
    adb shell "cmd appops set $pkg RUN_ANY_IN_BACKGROUND allow" | Out-Null
    adb shell "cmd appops set $pkg RUN_IN_BACKGROUND allow" | Out-Null
}
adb shell "cmd appops set com.termux MANAGE_EXTERNAL_STORAGE allow" | Out-Null

Write-Host "[4/5] Keeping Wi-Fi active during sleep..."
adb shell "settings put global wifi_sleep_policy 2" | Out-Null

Write-Host "[5/5] Checking manufacturer battery protection..."
if ($manufacturer -match "samsung") {
    adb shell "settings put global protect_battery 1" | Out-Null
    adb shell "settings put system protect_battery 1" | Out-Null
    Write-Host "Samsung device detected: enabled Protect Battery (85% charge limit)."
} else {
    Write-Host "Tip: Enable your phone's 80-85% charging limit in Android Battery Settings."
}

Write-Host "`nADB preparation complete! Next, install F-Droid Termux apps and run scripts/termux_bootstrap.sh inside Termux."
