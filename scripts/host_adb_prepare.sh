#!/usr/bin/env bash
# PocketHost Universal ADB Preparation Script (for any non-rooted Android 10-15 phone)
# Run from a PC with USB Debugging enabled and Android SDK Platform Tools (`adb`) installed.

set -euo pipefail

echo "=== PocketHost Universal Android ADB Setup ==="

if ! command -v adb >/dev/null 2>&1; then
  echo "Error: 'adb' not found. Download Android SDK Platform Tools from:" >&2
  echo "  https://developer.android.com/tools/releases/platform-tools" >&2
  exit 1
fi

echo "[1/5] Waiting for connected Android device..."
adb wait-for-device
DEVICE_STATE="$(adb get-state || true)"
if [[ "$DEVICE_STATE" != "device" ]]; then
  echo "Error: ADB device not ready (state='$DEVICE_STATE'). Accept USB debugging prompt on phone." >&2
  exit 1
fi

MANUFACTURER="$(adb shell getprop ro.product.manufacturer | tr -d '\r')"
MODEL="$(adb shell getprop ro.product.model | tr -d '\r')"
ANDROID_VER="$(adb shell getprop ro.build.version.release | tr -d '\r')"
SDK_INT="$(adb shell getprop ro.build.version.sdk | tr -d '\r')"
ABI="$(adb shell getprop ro.product.cpu.abi | tr -d '\r')"

echo "Detected: Manufacturer=$MANUFACTURER, Model=$MODEL, Android=$ANDROID_VER (SDK $SDK_INT), ABI=$ABI"

echo "[2/5] Configuring background process limits..."
if [[ "${SDK_INT:-0}" -ge 31 ]]; then
  echo "Android 12+ detected: disabling Phantom Process Killer..."
  adb shell "/system/bin/device_config set_sync_disabled_for_tests persistent" >/dev/null 2>&1 || true
  adb shell "/system/bin/device_config put activity_manager max_phantom_processes 2147483647" >/dev/null 2>&1 || true
  adb shell "settings put global settings_enable_monitor_phantom_procs false" >/dev/null 2>&1 || true
else
  echo "Android < 12 (SDK $SDK_INT): Phantom Process Killer not applicable."
fi

echo "[3/5] Whitelisting Termux packages from Doze / Battery Optimization..."
for pkg in com.termux com.termux.api com.termux.boot com.termux.widget; do
  adb shell "dumpsys deviceidle whitelist +$pkg" >/dev/null 2>&1 || true
  adb shell "cmd appops set $pkg RUN_ANY_IN_BACKGROUND allow" >/dev/null 2>&1 || true
  adb shell "cmd appops set $pkg RUN_IN_BACKGROUND allow" >/dev/null 2>&1 || true
done
adb shell "cmd appops set com.termux MANAGE_EXTERNAL_STORAGE allow" >/dev/null 2>&1 || true

echo "[4/5] Keeping Wi-Fi active during sleep..."
adb shell "settings put global wifi_sleep_policy 2" >/dev/null 2>&1 || true

echo "[5/5] Checking manufacturer battery protection..."
if echo "$MANUFACTURER" | grep -qi "samsung"; then
  adb shell "settings put global protect_battery 1" >/dev/null 2>&1 || true
  adb shell "settings put system protect_battery 1" >/dev/null 2>&1 || true
  echo "Samsung device detected: enabled Protect Battery (85% charge limit)."
else
  echo "Tip: Enable your phone's 80-85% charge limit in Android Battery Settings for 24/7 plugged-in safety."
fi

echo ""
echo "ADB preparation complete!"
echo "Next steps:"
echo "  1. Ensure Termux, Termux:API, Termux:Boot, and Termux:Widget (all F-Droid builds) are installed."
echo "  2. In Android App Settings, set Battery usage to Unrestricted (and Autostart on Xiaomi/OnePlus)."
echo "  3. Inside Termux, clone this repo and run: bash scripts/termux_bootstrap.sh"
