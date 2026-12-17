#!/data/data/com.termux/files/usr/bin/bash
# PocketHost Termux Host Bootstrap Script
# Run directly inside Termux (NOT inside proot) from the PocketHost repository directory.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

resolve_ubuntu_rootfs() {
  if [[ -d "$PREFIX/var/lib/proot-distro/containers/ubuntu/rootfs" ]]; then
    echo "$PREFIX/var/lib/proot-distro/containers/ubuntu/rootfs"
  else
    echo "$PREFIX/var/lib/proot-distro/installed-rootfs/ubuntu"
  fi
}

echo "=== PocketHost Termux Bootstrap ==="
echo "Repository root: $REPO_ROOT"

echo "[1/7] Updating Termux packages and installing host dependencies..."
export DEBIAN_FRONTEND=noninteractive
yes "" | pkg update -y || true
yes "" | apt-get dist-upgrade -y -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" || true
pkg install -y -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" \
  openssh proot-distro termux-api tmux curl unzip python git

echo "[2/7] Acquiring Termux wake lock..."
termux-wake-lock || true

echo "[3/7] Configuring OpenSSH daemon on port 8022..."
mkdir -p "$PREFIX/etc/ssh" "$HOME/.ssh"
if [[ ! -f "$PREFIX/etc/ssh/ssh_host_ed25519_key" ]]; then
  ssh-keygen -A
fi
if grep -qE '^#?Port ' "$PREFIX/etc/ssh/sshd_config" 2>/dev/null; then
  sed -i 's/^#\?Port .*/Port 8022/' "$PREFIX/etc/ssh/sshd_config"
else
  echo "Port 8022" >> "$PREFIX/etc/ssh/sshd_config"
fi
pkill -x sshd 2>/dev/null || true
sshd

echo "[4/7] Installing Ubuntu via proot-distro (if not installed)..."
if [[ ! -d "$PREFIX/var/lib/proot-distro/containers/ubuntu/rootfs" && ! -d "$PREFIX/var/lib/proot-distro/installed-rootfs/ubuntu" ]]; then
  proot-distro install ubuntu
fi
UBUNTU_ROOTFS="$(resolve_ubuntu_rootfs)"
echo "Ubuntu PRoot rootfs: $UBUNTU_ROOTFS"

echo "[5/7] Syncing PocketHost codebase into Ubuntu /opt/pockethost..."
mkdir -p "$UBUNTU_ROOTFS/opt/pockethost"
cp -r "$REPO_ROOT/app" "$UBUNTU_ROOTFS/opt/pockethost/"
cp -r "$REPO_ROOT/nginx" "$UBUNTU_ROOTFS/opt/pockethost/"
cp -r "$REPO_ROOT/scripts" "$UBUNTU_ROOTFS/opt/pockethost/"
cp -r "$REPO_ROOT/tests" "$UBUNTU_ROOTFS/opt/pockethost/"
cp "$REPO_ROOT/requirements.txt" "$UBUNTU_ROOTFS/opt/pockethost/"
cp "$REPO_ROOT/.env.example" "$UBUNTU_ROOTFS/opt/pockethost/"

echo "[6/7] Running Ubuntu PRoot setup_ubuntu.sh..."
proot-distro login ubuntu -- bash /opt/pockethost/scripts/setup_ubuntu.sh

echo "[7/7] Installing Termux:Boot, Termux:Widget shortcuts, and CLI helpers..."
mkdir -p "$HOME/.termux/boot"
cp "$REPO_ROOT/scripts/start-pockethost.sh" "$HOME/.termux/boot/start-pockethost.sh"
chmod +x "$HOME/.termux/boot/start-pockethost.sh"
chmod +x "$UBUNTU_ROOTFS/opt/pockethost/scripts/"*.sh "$UBUNTU_ROOTFS/opt/pockethost/scripts/"*.py

cat > "$PREFIX/bin/pockethost-speak-ip" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
exec python3 "$UBUNTU_ROOTFS/opt/pockethost/scripts/button_ip_speaker.py" --speak-now "\$@"
EOF
chmod +x "$PREFIX/bin/pockethost-speak-ip"

mkdir -p "$HOME/.shortcuts/tasks"
cat > "$HOME/.shortcuts/tasks/PocketHost Start-Restart.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
for pat in gunicorn nginx cloudflared button_ip_speaker.py; do
  pkill -f "\$pat" 2>/dev/null || true
done
tmux kill-session -t pockethost-proot 2>/dev/null || true
tmux kill-session -t pockethost-speaker 2>/dev/null || true
sleep 1
bash "\$HOME/.termux/boot/start-pockethost.sh"
termux-toast "PocketHost started!" 2>/dev/null || true
sleep 4
pockethost-speak-ip >/dev/null 2>&1 || true
EOF

cat > "$HOME/.shortcuts/tasks/PocketHost Speak IP.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
termux-toast "Speaking PocketHost address..." 2>/dev/null || true
pockethost-speak-ip >/dev/null 2>&1 || true
EOF

cat > "$HOME/.shortcuts/PocketHost Status.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
echo "=== PocketHost Live Status ==="
tmux ls 2>/dev/null || echo "No tmux sessions running"
echo ""
pockethost-speak-ip --dry-run
echo ""
grep -oE 'https://[a-z0-9-]+\\.trycloudflare\\.com' "$UBUNTU_ROOTFS/opt/pockethost/logs/cloudflared.log" 2>/dev/null | tail -n 1 || true
read -rp "Press Enter to close..."
EOF
chmod +x "$HOME/.shortcuts/tasks/"*.sh "$HOME/.shortcuts/"*.sh

echo ""
echo "=== Termux Bootstrap Complete! ==="
echo "Start all services immediately:"
echo "  bash ~/.termux/boot/start-pockethost.sh"
echo "Test spoken IP announcement:"
echo "  pockethost-speak-ip"
echo "SSH access inside Termux is running on port 8022 (user: $(whoami))."
