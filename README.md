# PocketHost — Turn Any Non-Rooted Android Phone Into a 24/7 Web Server

**PocketHost** is an open-source, self-hosted multi-site web hosting platform and password-protected Admin Control Panel designed to repurpose **any non-rooted Android 10–15 smartphone** (even one with a cracked or dead screen) into an always-on, battery-backed web server.

It runs inside **Termux + Ubuntu (`proot-distro`)**, behind **Nginx** (`0.0.0.0:8080`), **Gunicorn/Flask** (`127.0.0.1:5050`), and **Cloudflare Tunnel (`cloudflared`)**—with **zero rooting, zero bootloader unlocking, and zero router port forwarding**.

---

## Features

- **3 Independent Website Slots (`/site1/`, `/site2/`, `/site3/`):** Served by Nginx with atomic symlink switching (plus optional `site1.*`–`site3.*` subdomain routing).
- **One-Click ZIP Deploy & Auto-Flatten:** Upload a `.zip` bundle in the browser; PocketHost blocks `Zip-Slip` (`../`) and symlink escapes, strips single wrapper folders so `index.html` lands at root, and keeps the **3 most recent versions** per site.
- **Instant Rollback, Backup ZIP Download & Live Code Editor:** Switch between stored releases in one click, download release archives, or create/upload/delete/edit `.html`, `.css`, `.js`, `.json`, and `.md` files right in your browser (`Ctrl+S` save).
- **Global HTTPS Access From Anywhere in the World:**
  - **1-Click Free Quick Tunnel (`*.trycloudflare.com`):** No Cloudflare account or domain required—click once in the dashboard to get a public HTTPS URL.
  - **Permanent Named Tunnel:** Connect your own domain on Cloudflare Zero Trust's Free plan.
- **Zero-Screen Headless Operation:**
  - **Hardware Volume Trigger:** Press **Volume Up → Volume Down → Volume Up** within 4 seconds to make the phone speak its active Wi-Fi, USB-C OTG Ethernet, Bluetooth PAN, and tunnel status out loud.
  - **Auto-Announce on Boot:** Speaks its Admin address automatically 45 seconds after reboot via `Termux:Boot`.
  - **One-Tap Phone Controls:** Home Screen buttons via `Termux:Widget` (`Start-Restart`, `Speak IP`, `Status`).
- **Works Across All Phone Networks:** Saved Wi-Fi (`wlan0`), plug-and-play USB-C OTG Ethernet (`eth0`/`usb0`), Bluetooth PAN (`bt-pan`), and public Cloudflare HTTPS.

---

## Quick Start Overview

> **New to Android ADB or Termux?** Follow the complete beginner-friendly walkthrough in **[COMPLETE_SETUP_GUIDE.md](./COMPLETE_SETUP_GUIDE.md)**—it explains every step from turning on Developer Options and downloading Android SDK Platform Tools to going live worldwide.

1. **Phone Setup:** Enable **Developer Options → USB Debugging**, install matching **F-Droid** builds of `Termux`, `Termux:API`, `Termux:Boot`, and `Termux:Widget`.
2. **PC ADB Hardening:** Run `bash scripts/host_adb_prepare.sh` (or `.\scripts\host_adb_prepare.ps1` on Windows PowerShell).
3. **Bootstrap Termux & Ubuntu:** Inside Termux on the phone:
   ```bash
   git clone https://github.com/Sumukh-Arood/PocketHost-.git ~/PocketHost
   cd ~/PocketHost
   bash scripts/termux_bootstrap.sh
   ```
4. **Set Admin Password:**
   ```bash
   proot-distro login ubuntu -- /opt/pockethost/venv/bin/python /opt/pockethost/scripts/set_password.py
   ```
5. **Start & Open:** Tap **PocketHost Start-Restart** on your Home Screen (or run `bash ~/.termux/boot/start-pockethost.sh`) and open `http://<PHONE_IP>:8080/admin`.

---

## Running Tests Locally

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pytest -v
```

## License

Released under the [MIT License](./LICENSE).
