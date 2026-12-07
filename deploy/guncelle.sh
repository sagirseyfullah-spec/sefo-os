#!/bin/bash
# Sunucudaki SEFO OS'u GitHub'daki son sürüme günceller. Veriler korunur.
# Kullanım: GITHUB_TOKEN=... bash /opt/sefo-os/deploy/guncelle.sh
set -euo pipefail
cd /opt/sefo-os
: "${GITHUB_TOKEN:?GITHUB_TOKEN gerekli}"
git pull --ff-only "https://x-access-token:${GITHUB_TOKEN}@github.com/sagirseyfullah-spec/sefo-os.git" main
docker compose up -d --build
docker compose ps
