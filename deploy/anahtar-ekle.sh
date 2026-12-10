#!/bin/bash
# Sunucuya bir API anahtarı ekler veya değiştirir (.env dosyasına; ekranda görünmez, kayıtlara yazılmaz).
# Kullanım: bash /opt/sefo-os/deploy/anahtar-ekle.sh
set -euo pipefail
cd /opt/sefo-os
echo "Hangi anahtar?"
echo "  1) Claude (Anthropic)"
echo "  2) Pixabay (telifsiz videolar)"
echo "  3) Pexels (telifsiz videolar)"
echo "  4) Runway (yapay zekâ video — ücretli)"
echo "  5) TikTok uygulama anahtarı (Client Key)"
echo "  6) TikTok uygulama gizli anahtarı (Client Secret)"
read -rp "Seçim (1-6): " CH
case "$CH" in
  1) NAME=ANTHROPIC_API_KEY ;;
  2) NAME=PIXABAY_API_KEY ;;
  3) NAME=PEXELS_API_KEY ;;
  4) NAME=RUNWAY_API_KEY ;;
  5) NAME=TIKTOK_CLIENT_KEY ;;
  6) NAME=TIKTOK_CLIENT_SECRET ;;
  *) echo "Geçersiz seçim"; exit 1 ;;
esac
read -rsp "Anahtarı yapıştırın (ekranda görünmez): " VAL
echo
[ -n "$VAL" ] || { echo "Boş anahtar, değişiklik yapılmadı"; exit 1; }
umask 077
grep -v "^${NAME}=" .env > .env.yeni || true
printf '%s=%s\n' "$NAME" "$VAL" >> .env.yeni
mv .env.yeni .env
chmod 600 .env
docker compose up -d api worker worker-hafif worker-drive
echo "== ${NAME} kaydedildi ve sistem yeniden başlatıldı."
