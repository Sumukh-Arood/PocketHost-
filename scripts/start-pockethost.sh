#!/data/data/com.termux/files/usr/bin/bash
# PocketHost Headless Boot & Watchdog Launcher (Termux:Boot -> ~/.termux/boot/start-pockethost.sh)

set -euo pipefail

PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
if [[ -d "$PREFIX/var/lib/proot-distro/containers/ubuntu/rootfs" ]]; then
  UBUNTU_ROOTFS="$PREFIX/var/lib/proot-distro/containers/ubuntu/rootfs"
else
  UBUNTU_ROOTFS="$PREFIX/var/lib/proot-distro/installed-rootfs/ubuntu"
fi
PH_DIR="$UBUNTU_ROOTFS/opt/pockethost"
TRIGGER_FILE="$PH_DIR/run/speak_ip.trigger"

mkdir -p "$PH_DIR/logs" "$PH_DIR/run"

# 1. Keep CPU & Wi-Fi alive when screen is off or failing
termux-wake-lock || true

# 2. Ensure Termux SSH daemon is running on port 8022
if ! pgrep -x sshd >/dev/null 2>&1; then
  sshd || true
fi

# 3. Start Physical Volume-Button IP Speaker Daemon in Termux host tmux session
if ! tmux has-session -t pockethost-speaker 2>/dev/null; then
  tmux new-session -d -s pockethost-speaker \
    "while true; do python3 '$PH_DIR/scripts/button_ip_speaker.py' --port 8080 --boot-delay 45 --trigger-file '$TRIGGER_FILE' >> '$PH_DIR/logs/speaker.log' 2>&1; sleep 3; done"
fi

# 4. Launch Ubuntu PRoot Supervisor tmux session (Nginx + Gunicorn + Cloudflared + Watchdog)
if ! tmux has-session -t pockethost-proot 2>/dev/null; then
  tmux new-session -d -s pockethost-proot -n nginx \
    "proot-distro login ubuntu --shared-tmp -- bash -lc 'cd /opt/pockethost && while true; do nginx -g \"daemon off;\" -c /opt/pockethost/nginx/nginx.conf >> /opt/pockethost/logs/nginx_supervisor.log 2>&1; sleep 3; done'"

  tmux new-window -t pockethost-proot -n admin \
    "proot-distro login ubuntu --shared-tmp -- bash -lc 'cd /opt/pockethost && while true; do /opt/pockethost/venv/bin/gunicorn --bind 127.0.0.1:5050 --workers 2 --threads 4 --timeout 120 \"app.app:create_app()\" >> /opt/pockethost/logs/admin.log 2>&1; sleep 3; done'"

  tmux new-window -t pockethost-proot -n tunnel \
    "proot-distro login ubuntu --shared-tmp -- bash -lc 'cd /opt/pockethost && while true; do TOKEN=\$(grep -E \"^PH_CLOUDFLARED_TOKEN=\" /opt/pockethost/.env 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d \"\\r\"); MODE=\$(grep -E \"^PH_TUNNEL_MODE=\" /opt/pockethost/.env 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d \"\\r\"); if [ \"\$MODE\" = \"quick\" ]; then cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8080 > /opt/pockethost/logs/cloudflared.log 2>&1; elif [ -n \"\$TOKEN\" ]; then cloudflared tunnel --no-autoupdate run --token \"\$TOKEN\" > /opt/pockethost/logs/cloudflared.log 2>&1; else echo \"[cloudflared] Tunnel is off\" > /opt/pockethost/logs/cloudflared.log; sleep 2; continue; fi; sleep 2; done'"

  tmux new-window -t pockethost-proot -n watchdog \
    "proot-distro login ubuntu --shared-tmp -- bash -lc 'while true; do curl -fsS http://127.0.0.1:8080/healthz >/dev/null 2>&1 || echo \"\$(date): healthcheck failed\" >> /opt/pockethost/logs/watchdog.log; sleep 30; done'"
fi

echo "PocketHost services started in tmux sessions: pockethost-speaker, pockethost-proot"
