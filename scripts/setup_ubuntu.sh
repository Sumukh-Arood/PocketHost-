#!/usr/bin/env bash
# PocketHost Idempotent Ubuntu PRoot Provisioning Script
# Runs inside Ubuntu (proot-distro) to build /opt/pockethost, Nginx, Python venv, and cloudflared.

set -euo pipefail

BASE_DIR="${PH_BASE_DIR:-/opt/pockethost}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ADMIN_PASSWORD_ARG="${1:-}"

echo "=== PocketHost Ubuntu PRoot Setup ($BASE_DIR) ==="

echo "[1/7] Installing Ubuntu system packages..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y --no-install-recommends \
  nginx \
  python3 \
  python3-venv \
  python3-pip \
  curl \
  tmux \
  iproute2 \
  ca-certificates \
  unzip

echo "[2/7] Creating $BASE_DIR directory layout..."
mkdir -p \
  "$BASE_DIR/app" \
  "$BASE_DIR/sites/site1/releases" \
  "$BASE_DIR/sites/site2/releases" \
  "$BASE_DIR/sites/site3/releases" \
  "$BASE_DIR/uploads" \
  "$BASE_DIR/nginx" \
  "$BASE_DIR/scripts" \
  "$BASE_DIR/logs" \
  "$BASE_DIR/run"

if [[ "$SRC_ROOT" != "$BASE_DIR" ]]; then
  echo "Syncing application files from $SRC_ROOT to $BASE_DIR..."
  cp -r "$SRC_ROOT/app" "$BASE_DIR/"
  cp -r "$SRC_ROOT/nginx" "$BASE_DIR/"
  cp -r "$SRC_ROOT/scripts" "$BASE_DIR/"
  cp -r "$SRC_ROOT/tests" "$BASE_DIR/"
  cp "$SRC_ROOT/requirements.txt" "$BASE_DIR/"
  cp "$SRC_ROOT/.env.example" "$BASE_DIR/"
fi

echo "[3/7] Installing cloudflared binary..."
ARCH="$(uname -m)"
case "$ARCH" in
  aarch64|arm64) CF_ARCH="arm64" ;;
  x86_64|amd64)  CF_ARCH="amd64" ;;
  armv7l|armhf)  CF_ARCH="arm" ;;
  *)             CF_ARCH="arm64" ;;
esac

if ! command -v cloudflared >/dev/null 2>&1; then
  CF_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${CF_ARCH}"
  echo "Downloading $CF_URL ..."
  curl -fsSL "$CF_URL" -o /usr/local/bin/cloudflared
  chmod +x /usr/local/bin/cloudflared
else
  echo "cloudflared already installed: $(cloudflared --version | head -n1)"
fi

echo "[4/7] Creating Python virtual environment and installing dependencies..."
if [[ ! -d "$BASE_DIR/venv" ]]; then
  python3 -m venv "$BASE_DIR/venv"
fi
"$BASE_DIR/venv/bin/pip" install --upgrade pip
"$BASE_DIR/venv/bin/pip" install -r "$BASE_DIR/requirements.txt"

echo "[5/7] Configuring .env and Admin credentials..."
if [[ ! -f "$BASE_DIR/.env" ]]; then
  cp "$BASE_DIR/.env.example" "$BASE_DIR/.env"
  chmod 600 "$BASE_DIR/.env"
fi

if ! grep -qE '^PH_ADMIN_PASSWORD_HASH=.+$' "$BASE_DIR/.env"; then
  if [[ -n "$ADMIN_PASSWORD_ARG" ]]; then
    "$BASE_DIR/venv/bin/python" "$BASE_DIR/scripts/set_password.py" \
      --env-file "$BASE_DIR/.env" \
      --username admin \
      --password "$ADMIN_PASSWORD_ARG"
  elif [[ -t 0 ]]; then
    "$BASE_DIR/venv/bin/python" "$BASE_DIR/scripts/set_password.py" --env-file "$BASE_DIR/.env"
  else
    echo "Notice: Non-interactive shell and no password set yet."
    echo "Run: $BASE_DIR/venv/bin/python $BASE_DIR/scripts/set_password.py --env-file $BASE_DIR/.env"
  fi
fi

echo "[6/7] Initializing site1, site2, site3 default landing pages..."
(cd "$BASE_DIR" && "$BASE_DIR/venv/bin/python" -m app.deploy --init --base-dir "$BASE_DIR")

echo "[7/7] Validating PRoot-safe Nginx configuration & CLI helpers..."
rm -f /etc/nginx/sites-enabled/default || true
nginx -t -c "$BASE_DIR/nginx/nginx.conf"

cat > /usr/local/bin/pockethost-speak-ip <<EOF
#!/usr/bin/env bash
mkdir -p "$BASE_DIR/run"
date +%s > "$BASE_DIR/run/speak_ip.trigger"
echo "Triggered IP announcement via $BASE_DIR/run/speak_ip.trigger"
EOF
chmod +x /usr/local/bin/pockethost-speak-ip

echo ""
echo "=== Ubuntu PRoot Setup Complete ==="
echo "Run pytest verification with:"
echo "  cd $BASE_DIR && $BASE_DIR/venv/bin/python -m pytest -v"
