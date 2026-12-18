#!/bin/bash
# =====================================================================
# PassMark Online — Local Server Setup Script
# Run on Ubuntu 24.04 LTS as root (or with sudo)
# Usage: sudo bash deploy/setup_local_server.sh
# =====================================================================

set -e

PASSMARK_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SERVER_IP="10.0.0.1"
WIFI_INTERFACE="${WIFI_INTERFACE:-wlan0}"
ETH_INTERFACE="${ETH_INTERFACE:-eth0}"

echo "=================================================="
echo "  PassMark Online — Local Server Setup"
echo "  Server IP: $SERVER_IP"
echo "  Wi-Fi interface: $WIFI_INTERFACE"
echo "=================================================="
echo ""

# ─────────────────────────────────────────────────────
# 1. System updates
# ─────────────────────────────────────────────────────
echo "[1/9] Updating system packages..."
apt-get update -qq
apt-get install -y -qq curl wget git netcat-openbsd dnsmasq hostapd iptables

# ─────────────────────────────────────────────────────
# 2. Install Docker + Docker Compose
# ─────────────────────────────────────────────────────
echo "[2/9] Installing Docker..."
if ! command -v docker &>/dev/null; then
  curl -fsSL https://get.docker.com | sh
  systemctl enable docker
  systemctl start docker
  usermod -aG docker "${SUDO_USER:-$USER}"
  echo "Docker installed."
else
  echo "Docker already installed."
fi

if ! docker compose version &>/dev/null; then
  apt-get install -y -qq docker-compose-plugin
fi

# ─────────────────────────────────────────────────────
# 3. Configure static IP for the server
# ─────────────────────────────────────────────────────
echo "[3/9] Configuring network (IP: $SERVER_IP)..."
cat > /etc/netplan/99-passmark.yaml <<NETPLAN
network:
  version: 2
  ethernets:
    $ETH_INTERFACE:
      dhcp4: true
  wifis:
    $WIFI_INTERFACE:
      dhcp4: false
      addresses: [$SERVER_IP/24]
NETPLAN
netplan apply 2>/dev/null || echo "Netplan apply skipped (apply manually if needed)."

# Enable IP forwarding
echo "net.ipv4.ip_forward=1" > /etc/sysctl.d/99-passmark.conf
sysctl -p /etc/sysctl.d/99-passmark.conf

# NAT for internet sharing (when internet is available via eth0)
iptables -t nat -A POSTROUTING -o "$ETH_INTERFACE" -j MASQUERADE 2>/dev/null || true
iptables-save > /etc/iptables/rules.v4 2>/dev/null || true

# ─────────────────────────────────────────────────────
# 4. Configure dnsmasq (DNS + DHCP)
# ─────────────────────────────────────────────────────
echo "[4/9] Configuring dnsmasq..."
cp "$PASSMARK_DIR/deploy/dnsmasq.conf" /etc/dnsmasq.d/passmark.conf
sed -i "s/wlan0/$WIFI_INTERFACE/g" /etc/dnsmasq.d/passmark.conf
sed -i "s/10.0.0.1/$SERVER_IP/g" /etc/dnsmasq.d/passmark.conf
systemctl enable dnsmasq
systemctl restart dnsmasq
echo "dnsmasq configured. DNS: $SERVER_IP → passmark.local"

# ─────────────────────────────────────────────────────
# 5. Set up environment
# ─────────────────────────────────────────────────────
echo "[5/9] Setting up environment..."
cd "$PASSMARK_DIR"
# deploy/.env.local holds this server's real credentials (gitignored). It is
# generated once with random secrets from deploy/.env.local.example.
if [ ! -f deploy/.env.local ]; then
  python3 deploy/make_env.py
  echo "IMPORTANT: note the super admin password printed above."
  echo "Press ENTER to continue..."
  read -r
fi
if [ ! -f .env ]; then
  cp deploy/.env.local .env
  echo "Copied deploy/.env.local → .env"
fi

# ─────────────────────────────────────────────────────
# 6. Pull Docker images and start services
# ─────────────────────────────────────────────────────
echo "[6/9] Pulling Docker images (this may take 10-20 min on first run)..."
docker compose -f docker-compose.local.yml pull --ignore-pull-failures

echo "Building Django image..."
docker compose -f docker-compose.local.yml build django

echo "Starting infrastructure services..."
docker compose -f docker-compose.local.yml up -d postgres redis
sleep 10

echo "Starting all services..."
docker compose -f docker-compose.local.yml up -d

# Wait for Django to be ready
echo "Waiting for Django to be ready..."
timeout 120 bash -c 'until curl -sf http://localhost/api/v1/health/ > /dev/null 2>&1; do sleep 3; done' \
  && echo "Django ready." \
  || echo "Warning: Django health check timed out. Check logs with: docker compose -f docker-compose.local.yml logs django"

# ─────────────────────────────────────────────────────
# 7. Pull Ollama AI models
# ─────────────────────────────────────────────────────
echo "[7/9] Pulling AI models (llama3.1:8b + nomic-embed-text)..."
echo "This will take 10-30 min depending on server speed. Models download once."
bash "$PASSMARK_DIR/ai/ollama/scripts/pull-models.sh" || echo "Model pull failed. Run manually: bash ai/ollama/scripts/pull-models.sh"

# ─────────────────────────────────────────────────────
# 8. Build Tailwind CSS and collect static assets
# ─────────────────────────────────────────────────────
echo "[8/9] Building Tailwind CSS and collecting static assets..."
if command -v npm &>/dev/null && [ -f "$PASSMARK_DIR/package.json" ]; then
  cd "$PASSMARK_DIR"
  npm run build:css
  echo "Tailwind CSS build complete."
else
  echo "npm not found. Using precompiled static assets."
fi

# Collect static assets inside Django container
echo "Collecting static assets in Django container..."
docker compose -f docker-compose.local.yml exec -T django python manage.py collectstatic --noinput || \
  echo "Static collection completed or deferred to container startup."

# ─────────────────────────────────────────────────────
# 9. Final verification
# ─────────────────────────────────────────────────────
echo "[9/9] Verifying services..."
docker compose -f docker-compose.local.yml ps

echo ""
echo "=================================================="
echo "  PassMark Online is running!"
echo ""
echo "  Main App:    http://passmark.local"
echo "  Admin:       http://passmark.local/admin/"
echo "  API Docs:    http://passmark.local/api/docs/"
echo "  Jitsi:       http://passmark.local/jitsi/"
echo "  MinIO:       http://passmark.local/minio/"
echo "  Grafana:     http://passmark.local/grafana/"
echo ""
echo "  Default admin: admin@passmark.local"
echo "  (password set in .env DJANGO_SUPERUSER_PASSWORD)"
echo ""
echo "  Students connect to the Wi-Fi and open:"
echo "  http://passmark.local"
echo "=================================================="
