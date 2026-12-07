#!/bin/bash
# SEFO OS — sunucu kurulumu (Ubuntu 24.04, Hetzner Cloud).
#
# Kullanım: Hetzner'de sunucu oluştururken "Cloud config" kutusuna bu dosyanın tamamını yapıştırın
# ve aşağıdaki GITHUB_TOKEN satırına salt-okunur GitHub erişim anahtarını yazın.
# Kurulum sunucu açıldıktan sonra kendiliğinden çalışır (10–15 dakika sürer).
# Bitince giriş bağlantısı /root/SEFO-GIRIS-BAGLANTISI.txt dosyasına yazılır.
set -euo pipefail

GITHUB_TOKEN="BURAYA_YAZIN"
REPO="sagirseyfullah-spec/sefo-os"
DIR="/opt/sefo-os"
LOG="/var/log/sefo-kurulum.log"
exec > >(tee -a "$LOG") 2>&1
echo "== SEFO OS kurulumu başladı: $(date)"

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y ca-certificates curl git ufw openssl

# Docker (resmi depo)
if ! command -v docker >/dev/null; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

# Güvenlik duvarı: yalnızca SSH ve web
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

# Kod (anahtar yalnızca bu indirme için kullanılır, diske yazılmaz)
if [ ! -d "$DIR/.git" ]; then
  git clone --depth 1 "https://x-access-token:${GITHUB_TOKEN}@github.com/${REPO}.git" "$DIR"
  git -C "$DIR" remote set-url origin "https://github.com/${REPO}.git"
fi
cd "$DIR"

# Sunucunun genel IP adresi → ücretsiz HTTPS adresi (ör. 1-2-3-4.sslip.io)
IP=$(curl -fsS --max-time 5 http://169.254.169.254/hetzner/v1/metadata/public-ipv4 || curl -fsS --max-time 5 https://api.ipify.org)
HOST="$(echo "$IP" | tr '.' '-').sslip.io"

# .env (yalnızca ilk kurulumda oluşturulur; şifre rastgele üretilir)
if [ ! -f .env ]; then
  umask 077
  cat > .env <<ENV
POSTGRES_USER=sefo
POSTGRES_PASSWORD=$(openssl rand -hex 24)
POSTGRES_DB=sefo
SITE_ADDRESS=${HOST}
PUBLIC_URL=https://${HOST}
COOKIE_SECURE=true
ANTHROPIC_API_KEY=
ENV
fi

docker compose up -d --build

# İlk giriş bağlantısı
for i in $(seq 1 90); do
  LINK=$(docker compose logs api 2>/dev/null | grep -o "https://[^ ]*/g/[A-Za-z0-9_-]*" | tail -1 || true)
  [ -n "$LINK" ] && break
  sleep 5
done
if [ -z "${LINK:-}" ]; then
  LINK=$(docker compose exec -T api python -m app.cli baglanti-yenile | tail -1)
fi
umask 077
echo "$LINK" > /root/SEFO-GIRIS-BAGLANTISI.txt

# Günlük veritabanı yedeği (03:30), 14 gün saklanır
mkdir -p /var/backups/sefo
cat > /etc/cron.d/sefo-yedek <<'CRON'
30 3 * * * root cd /opt/sefo-os && docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > /var/backups/sefo/sefo-$(date +\%F).sql.gz && find /var/backups/sefo -name '*.sql.gz' -mtime +14 -delete
CRON

echo "== Kurulum bitti: $(date)"
echo "== Giriş bağlantısı: /root/SEFO-GIRIS-BAGLANTISI.txt"
