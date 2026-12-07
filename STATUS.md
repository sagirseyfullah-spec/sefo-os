# SEFO OS — Proje Durumu

Son güncelleme: 2026-12-07

## Aşama
Faz 1 (Çalışan MVP) — **başladı**. Adım 0: Hazırlık.

## Alınan kararlar
| Tarih | Karar | Kim |
|---|---|---|
| 2026-12-07 | Mimari onaylandı: Next.js arayüz + Python/FastAPI + PostgreSQL + Redis iş kuyruğu + FFmpeg, Docker Compose ile tek sunucu | Kullanıcı |
| 2026-12-07 | **Giriş/hesap sistemi yok.** Gizli (tahmin edilemez) bağlantıyı bilen herkes kullanabilir; bağlantı Ayarlar'dan yenilenebilir. Şartnamedeki "Authentication" maddesinden kullanıcı isteğiyle sapma. | Kullanıcı |
| 2026-12-07 | Herkes yükleme yapabilir (isteğe bağlı "ad" alanı). Yüklemeler Drive'a değil uygulama deposuna gider. | Kullanıcı |
| 2026-12-07 | Konser videolarından küçültülmüş kareler analiz için Claude (Anthropic API) ile işlenebilir. Ses/şarkılar dışarı gönderilmez. | Kullanıcı |
| 2026-12-07 | Yayınlanmamış şarkı yok (özellik yine de sistemde olacak). | Kullanıcı |
| 2026-12-07 | Faz 3'te yayın düğmesi için PIN kararı o aşamada verilecek. | Açık |

## Değişmez kurallar
- Stil/kurgu/yazı tipi/geçiş vb. tüm ayarlar Ayarlar ekranından değişir, koda gömülmez.
- Google Drive erişimi salt okunur (servis hesabına yalnızca Görüntüleyici yetkisi). Orijinallere asla dokunulmaz.
- API anahtarları yalnızca `.env` dosyasında; depoya girmez.
- Para harcatan her işlemden önce kullanıcı onayı.

## Bekleyenler
- [ ] Drive'da test verisi yeri: 5 şarkı (WAV) ve 50 dikey konser klibi
- [ ] Google Cloud servis hesabı (Drive adımında)
- [ ] Anthropic API anahtarı + harcama limiti (analiz adımında, onayla)
- [ ] Hetzner sunucusu + alan adı (yayına alma adımında, onayla)

## Faz 1 adımları
- [ ] 0. Hazırlık
- [ ] 1. İskelet (Docker, veritabanı, kuyruk, gizli bağlantı, ana ekran)
- [ ] 2. Ayarlar ve bütçe
- [ ] 3. Google Drive (salt okunur)
- [ ] 4. Müzik kütüphanesi
- [ ] 5. Sözler ve senkron
- [ ] 6. Konser analizi
- [ ] 7. Otomatik kurgu
- [ ] 8. Render ve kalite kontrol
- [ ] 9. Onay Merkezi
- [ ] 10. Sağlamlık
- [ ] 11. Gerçek deneme (20 video) ve kabul testleri
