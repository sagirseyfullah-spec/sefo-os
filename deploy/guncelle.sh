#!/bin/bash
# Sunucudaki SEFO OS'u GitHub'daki son sürüme günceller. Veriler (veritabanı, videolar, ayarlar) korunur.
# Kullanım: bash /opt/sefo-os/deploy/guncelle.sh   (GitHub anahtarını sorar; ekranda görünmez, diske yazılmaz)
set -euo pipefail
cd /opt/sefo-os
if [ -z "${GITHUB_TOKEN:-}" ]; then
  read -rsp "GitHub anahtarı (salt-okunur): " GITHUB_TOKEN
  echo
fi
git pull --ff-only "https://x-access-token:${GITHUB_TOKEN}@github.com/sagirseyfullah-spec/sefo-os.git" main
docker compose up -d --build
docker compose ps
echo "== Güncelleme tamam: $(git log -1 --format='%h %s')"
