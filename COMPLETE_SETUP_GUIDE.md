# PocketHost Complete Beginner-to-Production Setup Guide

This guide walks you through **every single step**—from a completely untouched Android phone and PC—to turn any **non-rooted Android 10–15 phone** into an always-on, multi-site web server reachable on your local network and globally over HTTPS.

---

## Table of Contents
1. [What You Need Before Starting](#1-what-you-need-before-starting)
2. [Step 1: Prepare Your Android Phone (Developer Mode & USB Debugging)](#2-step-1-prepare-your-android-phone-developer-mode--usb-debugging)
3. [Step 2: Download Android SDK Platform Tools (`adb`) on Your PC](#3-step-2-download-android-sdk-platform-tools-adb-on-your-pc)
4. [Step 3: Install the 4 Required Termux Apps (F-Droid Signing Rule)](#4-step-3-install-the-4-required-termux-apps-f-droid-signing-rule)
5. [Step 4: Disable Android Background Killers via ADB (From PC)](#5-step-4-disable-android-background-killers-via-adb-from-pc)
6. [Step 5: Install PocketHost Inside Termux & Ubuntu PRoot](#6-step-5-install-pockethost-inside-termux--ubuntu-proot)
7. [Step 6: Create Your Admin Login & Start the Server](#7-step-6-create-your-admin-login--start-the-server)
8. [Step 7: Make Your Websites Accessible Anywhere in the World (Cloudflare Tunnel)](#8-step-7-make-your-websites-accessible-anywhere-in-the-world-cloudflare-tunnel)
9. [Step 8: Add One-Tap Home Screen Buttons & Test Headless Mode](#9-step-8-add-one-tap-home-screen-buttons--test-headless-mode)
10. [OEM Battery Settings & Troubleshooting](#10-oem-battery-settings--troubleshooting)

---

## 1. What You Need Before Starting

- **Any Android phone (Android 10–15, ARM64 `aarch64` recommended, 3+ GB RAM, 4+ GB free space).** Does **not** need root or an unlocked bootloader.
- **A PC (Windows, macOS, or Linux)** for initial setup.
- **A USB-C / Micro-USB data cable** (make sure it supports data transfer, not charging-only).
- **Wi-Fi connection** on the phone (or a USB-C OTG Ethernet adapter).

---

## 2. Step 1: Prepare Your Android Phone (Developer Mode & USB Debugging)

### 2.1 Turn On Developer Options
1. Open **Settings** on your Android phone.
2. Scroll down and open **About phone** (on Samsung: **About phone → Software information**; on Xiaomi: **About phone → Detailed info and specs**).
3. Find **Build number** (on Xiaomi/MIUI/HyperOS: **OS version / MIUI version**).
4. **Tap it 7 times quickly** until you see *"You are now a developer!"* (enter your PIN if asked).

### 2.2 Enable USB Debugging
1. Go back to **Settings** → open **System → Developer options** (on Samsung/Xiaomi, **Developer options** appears at the bottom of **Settings** or under **Additional settings**).
2. Turn **On**:
   - **USB debugging**
   - *(Xiaomi / POCO / Redmi only)* Also turn on **USB debugging (Security settings)** and **Install via USB**.
3. *(Optional for dead-screen prep)* Save your home or travel hotspot Wi-Fi network in **Settings → Network & internet / Wi-Fi** with **Auto-reconnect** turned on.
4. Enable battery protection if your phone supports an 80–85% charging limit (e.g., Samsung *Protect Battery*, Pixel *Charging optimization → Limit to 80%*).

---

## 3. Step 2: Download Android SDK Platform Tools (`adb`) on Your PC

You do **not** need the full 1 GB+ Android Studio IDE—you only need the lightweight official **Android SDK Platform Tools** (~15 MB), which contains `adb`.

### On Windows
1. Download the official zip from Google:  
   **https://developer.android.com/tools/releases/platform-tools** → Click **Download SDK Platform-Tools for Windows**.
2. Extract `platform-tools-latest-windows.zip` to a permanent folder, for example: `C:\platform-tools\`.
3. Add `C:\platform-tools` to your Windows `PATH` (or install quickly via PowerShell with `winget`):
   ```powershell
   winget install --id Google.PlatformTools -e
   ```
4. Open a **new** PowerShell / Command Prompt window and verify:
   ```powershell
   adb version
   ```

### On macOS
```bash
brew install android-platform-tools
adb version
```
*(Or download the macOS zip from the official link above and run `./adb` from inside the extracted `platform-tools` folder.)*

### On Linux (Ubuntu / Debian)
```bash
sudo apt update && sudo apt install -y android-tools-adb
adb version
```

### Connect Your Phone & Authorize USB Debugging
1. Plug the phone into your PC via USB.
2. Run:
   ```bash
   adb devices
   ```
3. Look at your phone screen: a popup **"Allow USB debugging?"** will appear. Check **Always allow from this computer** and tap **Allow**.
4. Run `adb devices` again—you should see `<SERIAL_ID>    device` (not `unauthorized`).

---

## 4. Step 3: Install the 4 Required Termux Apps (F-Droid Signing Rule)

> **IMPORTANT:** Do **not** install Termux from Google Play Store. All four apps below **must** be downloaded from **F-Droid** so they share the exact same cryptographic signature and can talk to each other.

Download these 4 APKs from F-Droid (or install the F-Droid store app from `https://f-droid.org` and search for each):
1. **Termux** (`https://f-droid.org/packages/com.termux/`)
2. **Termux:API** (`https://f-droid.org/packages/com.termux.api/`)
3. **Termux:Boot** (`https://f-droid.org/packages/com.termux.boot/`)
4. **Termux:Widget** (`https://f-droid.org/packages/com.termux.widget/`)

### Handling the Google Play Protect Popup on `Termux`
When installing **Termux**, Android 12+ may show a popup saying *"Unsafe app blocked / Built for an older version of Android"*.
- **Why?** Termux intentionally targets Android 9 (`targetSdk=28`) because newer Android SDK targets block executing downloaded Linux binaries (`nginx`, `python`, `proot`) inside an app's home folder.
- **What to do:** Tap **More details → Install anyway** on the phone screen.

### First-Launch Activation (Important!)
After installing all 4 apps:
1. Open **Termux** once (wait ~5 seconds until you see the `$` prompt).
2. Open **Termux:Boot** once (this registers Android's auto-start-on-reboot receiver).

---

## 5. Step 4: Disable Android Background Killers via ADB (From PC)

Android 12+ includes a **Phantom Process Killer** that terminates background Linux processes inside Termux after a short time. Disable it persistently and whitelist all 4 Termux apps from Doze:

### On Windows PowerShell:
```powershell
.\scripts\host_adb_prepare.ps1
```

### On Linux / macOS / Git Bash:
```bash
bash scripts/host_adb_prepare.sh
```

What this automatically configures on your phone:
- Sets `activity_manager max_phantom_processes` to `2147483647` (Android 12+).
- Adds `com.termux`, `com.termux.api`, `com.termux.boot`, and `com.termux.widget` to the Doze battery whitelist and enables `RUN_ANY_IN_BACKGROUND`.
- Keeps Wi-Fi active when the screen is off (`wifi_sleep_policy = 2`).
- Enables battery charge limit if supported (e.g., Samsung `protect_battery`).

---

## 6. Step 5: Install PocketHost Inside Termux & Ubuntu PRoot

Open **Termux** on your phone and run:

```bash
pkg update -y && pkg install -y git
git clone https://github.com/Sumukh-Arood/PocketHost-.git ~/PocketHost
cd ~/PocketHost
bash scripts/termux_bootstrap.sh
```

*(If you edited files locally on your PC instead of cloning from GitHub, push the folder with `adb push app nginx scripts tests requirements.txt .env.example /sdcard/Download/PocketHost/`, then inside Termux run `termux-setup-storage && cp -r /sdcard/Download/PocketHost ~/PocketHost && cd ~/PocketHost && bash scripts/termux_bootstrap.sh`.)*

The bootstrap script automatically:
1. Upgrades Termux libraries cleanly (`apt-get dist-upgrade`) and installs `openssh`, `proot-distro`, `termux-api`, `tmux`, `curl`, `unzip`, `python`, and `git`.
2. Starts `sshd` on port **8022** for emergency remote SSH access and acquires `termux-wake-lock`.
3. Installs **Ubuntu ARM64** via `proot-distro install ubuntu`.
4. Provisions `/opt/pockethost` inside Ubuntu with **Nginx**, **Python 3 venv**, **Flask/Gunicorn**, **`cloudflared`**, and default landing pages for `site1`, `site2`, and `site3`.
5. Installs auto-boot (`~/.termux/boot/start-pockethost.sh`), the `pockethost-speak-ip` CLI, and 1-tap Home Screen widgets (`~/.shortcuts/`).

---

## 7. Step 6: Create Your Admin Login & Start the Server

1. **Set your Admin username and password** inside Ubuntu PRoot:
   ```bash
   proot-distro login ubuntu -- /opt/pockethost/venv/bin/python /opt/pockethost/scripts/set_password.py --env-file /opt/pockethost/.env
   ```
2. **Start all services immediately:**
   ```bash
   bash ~/.termux/boot/start-pockethost.sh
   ```
3. **Find your phone's IP & open the Admin Panel:**
   Run `pockethost-speak-ip` (or press **Volume Up → Volume Down → Volume Up** within 4 seconds), then open in any browser on the same Wi-Fi:
   - **Admin Dashboard:** `http://<PHONE_IP>:8080/admin`
   - **Hosted Sites:** `http://<PHONE_IP>:8080/site1/`, `/site2/`, `/site3/`

---

## 8. Step 7: Make Your Websites Accessible Anywhere in the World (Cloudflare Tunnel)

Local Wi-Fi IPs (`192.168.x.x`) only work on the same Wi-Fi router because your router/ISP blocks incoming internet connections. PocketHost includes **Cloudflare Tunnel (`cloudflared`)** so anyone worldwide can visit your sites over HTTPS with **zero router port forwarding**.

### Option A: Instant Free Quick Tunnel (No Account or Domain Needed)
1. Sign in to `http://<PHONE_IP>:8080/admin`.
2. In the **Anywhere-in-the-World Internet Access** card, click **Start Free Quick Tunnel (`*.trycloudflare.com`)**.
3. Wait ~4–6 seconds—the dashboard polls automatically and displays your live `https://xxxx.trycloudflare.com` URL.
4. Anyone on cellular 4G/5G or any Wi-Fi worldwide can open `/site1/`, `/site2/`, `/site3/`, or `/admin` using that URL. *(Note: Quick Tunnel URLs change whenever the phone reboots.)*

### Option B: Permanent Custom Domain (Cloudflare Free Zero Trust Plan)
1. Add your domain to a free Cloudflare account and open **Cloudflare Zero Trust → Networks → Tunnels → Create a tunnel**.
2. Choose **Cloudflared**, name your tunnel, and copy the **Tunnel Token** (starts with `eyJ...`).
3. Add a **Public Hostname** pointing your domain/subdomain (e.g. `host.yourdomain.com`) to service type **HTTP** and URL `127.0.0.1:8080`. *(Optional: also map `site1.yourdomain.com`, `site2.yourdomain.com`, `site3.yourdomain.com` to `HTTP 127.0.0.1:8080` for direct subdomain hosting.)*
4. On your PocketHost Admin Dashboard, expand *"Or connect your permanent Cloudflare Zero Trust domain token"*, paste the `eyJ...` token, and click **Save Token & Start Permanent Tunnel**.

---

## 9. Step 8: Add One-Tap Home Screen Buttons & Test Headless Mode

To control your phone server with **zero typing**:
1. Long-press your Android Home Screen → **Widgets** → scroll to **Termux:Widget**.
2. Drag **Termux shortcuts** (or individual 1×1 shortcut icons) onto your Home Screen:
   - **`PocketHost Start-Restart`** — starts or restarts Nginx, Flask, Tunnel, and Speaker and announces the IP.
   - **`PocketHost Speak IP`** — speaks your active Wi-Fi, Ethernet, and tunnel status out loud.
   - **`PocketHost Status`** — opens a quick terminal view showing `tmux` sessions and active URLs.

### Testing Physical Volume-Button IP Speaker
Ensure media/ring volume is not pinned at 0 or max (15), then press the phone's side buttons within 4 seconds:
**Volume Up → Volume Down → Volume Up**  
Your phone will raise media volume to 70% and speak all active Admin URLs clearly.

---

## 10. OEM Battery Settings & Troubleshooting

### Manufacturer Battery Settings (Do This Once!)
- **Samsung (OneUI):** *Settings → Apps → Termux / Termux:API / Termux:Boot / Termux:Widget → Battery → Unrestricted*.
- **Xiaomi / POCO / Redmi (MIUI / HyperOS):** Enable **Autostart** for all 4 Termux apps and set *Battery saver → No restrictions*.
- **OnePlus / Oppo / Realme:** *App info → Battery usage → Allow background activity + Allow auto-launch*.
- **Google Pixel / Motorola:** *App info → App battery usage → Unrestricted*.

### Common Issues & Fixes
- **Admin Dashboard looks plain / unstyled:** Hard-refresh browser (`Ctrl+F5`); verify `/admin/static/style.css` returns HTTP `200`.
- **Server stopped after hours:** Re-run `host_adb_prepare` over USB and verify OEM battery restrictions are set to **Unrestricted**.
- **Volume Up/Down/Up didn't speak:** If media/ring volume was already at max (`15`) or `0`, press Volume Down twice first to move off max, then press **Volume Up → Volume Down → Volume Up**.
- **TTS silent or slow on Samsung/other phones:** Test `termux-tts-engines` in Termux and set `PH_TTS_ENGINE=<preferred_engine>` in `/opt/pockethost/.env` (e.g. `com.google.android.tts` or `com.samsung.SMT`), then tap **PocketHost Start-Restart**.
- **Emergency SSH access from PC:** `ssh -p 8022 <termux_user>@<PHONE_IP>` (find your Termux username by running `whoami` inside Termux).
