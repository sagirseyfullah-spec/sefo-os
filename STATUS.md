# SEFO OS — Proje Durumu

Son güncelleme: 2026-12-09

## Aşama
Revizyon Aşama 3 (Runway) ve Aşama 4 (konser: tür, kategori, akıllı kadraj) tamam; sunucuya kurulum ve kullanıcı onayı bekleniyor. Faz 1 (Çalışan MVP) — Adım 1, 2 ve 4 tamam; Adım 5'in söz girişi kısmı tamam. Adım 3 Drive yerine doğrudan video yükleme ile tamam. Sunucu kurulum betiği hazır (`deploy/`), satın alma onay bekliyor. Adım 5 söz senkronu: altyapı tamam (elle senkron çalışıyor; otomatik senkron sunucuda gerçek şarkıyla denenecek). Yol 1: kesit bulma + Onay Merkezi tamam. Yol 2: şarkı videoları (kesit, söz stilleri, Claude fikirleri, Pixabay, üretim, Viral Radar) tamam — gerçek servislerle ilk deneme sunucuda. Sıradaki: gerçek videolarla (Drive) deneme, ardından Instagram deneme reels bağlantısı.

## Alınan kararlar
| Tarih | Karar | Kim |
|---|---|---|
| 2026-12-07 | Mimari onaylandı: Next.js arayüz + Python/FastAPI + PostgreSQL + Redis iş kuyruğu + FFmpeg, Docker Compose ile tek sunucu | Kullanıcı |
| 2026-12-07 | **Giriş/hesap sistemi yok.** Gizli (tahmin edilemez) bağlantıyı bilen herkes kullanabilir; bağlantı Ayarlar'dan yenilenebilir. Şartnamedeki "Authentication" maddesinden kullanıcı isteğiyle sapma. | Kullanıcı |
| 2026-12-07 | Herkes yükleme yapabilir (isteğe bağlı "ad" alanı). Yüklemeler Drive'a değil uygulama deposuna gider. | Kullanıcı |
| 2026-12-07 | Konser videolarından küçültülmüş kareler analiz için Claude (Anthropic API) ile işlenebilir. Ses/şarkılar dışarı gönderilmez. | Kullanıcı |
| 2026-12-07 | Yayınlanmamış şarkı yok (özellik yine de sistemde olacak). | Kullanıcı |
| 2026-12-07 | Faz 3'te yayın düğmesi için PIN kararı o aşamada verilecek. | Açık |
| 2026-12-07 | **Google Drive bağlantısı Faz 1'den çıkarıldı** (Google Cloud kurulumu kullanıcı için zor). Konser videoları uygulamaya doğrudan yüklenecek. Drive, Faz 1 sonrası adım adım birlikte kurulacak. | Kullanıcı |
| 2026-12-07 | İş kuyruğu Redis yerine doğrudan PostgreSQL üzerinde (daha az parça, aynı kalıcılık; yeniden başlatmada iş kaybı yok). | Teknik |
| 2026-12-08 | Sunucu: Hetzner CPX42 (8 çekirdek, 16 GB, 320 GB, Helsinki), ~$70/ay. Kurulum betiğiyle açıldı, çalışıyor. | Kullanıcı |
| 2026-12-08 | **Yapay zekâ ile sanatçının yeniden üretilmesi (Artist Studio) ve sıfırdan video üretimi İSTENMİYOR.** Faz 2 yeniden tanımlanacak: şarkılar mevcut görsel/videoların üzerine konacak. Başkalarının videoları KULLANILMAYACAK (telif yok): viral videoların formatı ve kancası analiz edilip kendi arşivimiz ve telifsiz görüntülerle uyarlanacak. | Kullanıcı |
| 2026-12-08 | Konser kesitleri 30–60 sn olacak; onaydan sonra Instagram'a otomatik **deneme reels** (trial reels) olarak atılacak. Resmi API trial_params ile destekliyor (doğrulandı). | Kullanıcı |
| 2026-12-08 | Konser videoları yükleme yerine Drive'dan okunacak (salt-okunur). Drive bağlantısı adım adım birlikte kurulacak. | Kullanıcı |
| 2026-12-08 | Viral video tespiti (Viral Radar) kullanıcıyla birlikte yapılacak. | Kullanıcı |
| 2026-12-08 | **Ürün iki yol olarak sadeleştirildi.** Yol 1 (önce): Drive'daki konser videolarından farklı güzel anlar 30–60 sn kesilir, KENDİ SESLERİYLE, SÖZSÜZ; onayla Instagram'a deneme reels + TikTok için hazırlanır. Yol 2 (sonra): şarkı kesitleri + senkron söz + telifsiz hazır videolar, viral formatlardan uyarlanmış kendi fikirlerimizle (çekim yok, yapay zekâ ile video üretimi yok). | Kullanıcı |
| 2026-12-08 | Claude API kullanımı onaylandı (Yol 2 fikir üretimi; tahmini $5–15/ay, kullanıcı Anthropic'te aylık limit koyacak + sistem bütçe sınırı). Pexels (ücretsiz) telifsiz video kaynağı. | Kullanıcı |
| 2026-12-08 | Pexels yeni API anahtarı vermeyi geçici durdurdu → telifsiz video kaynağı olarak Pixabay (ücretsiz); Pexels anahtar açılınca ikinci kaynak olarak eklenebilir. | Teknik |
| 2026-12-09 | Fikir üretimi varsayılan olarak sunucudaki ücretsiz açık ağırlıklı modelle (Ollama, `qwen3:8b`); Claude, Ayarlar'dan seçilebilen ücretli seçenek. Yerel model gerçek olarak henüz denenmedi. | Kullanıcı |
| 2026-12-09 | Yol 2 kapsamı netleşti: `docs/YOL2-SARKI-VIDEOLARI.md` (15/20–25/40 sn, değişken söz stilleri kütüphanesi, Claude ile birlikte fikir, başta elle başlatma). | Kullanıcı |

| 2026-12-09 | Kapsamlı revizyon planı onaylandı (`docs/GELISTIRME_PLANI_V2.md`). Fikir/plan ücretsiz yerel modelle. Runway sınırları (ayarlardan değişebilir): günlük $10, aylık $50, parti başı $30 — kullanıcıyla teyit edilecek. Estetik puan/konser sınıflama: hem yerel görsel model hem Claude Haiku seçenek olacak, ikisi denenecek. Drive: herkese açık bağlantı içinden gezip seçim (salt-okunur). | Kullanıcı |

## Değişmez kurallar
- Stil/kurgu/yazı tipi/geçiş vb. tüm ayarlar Ayarlar ekranından değişir, koda gömülmez.
- Google Drive erişimi salt okunur (servis hesabına yalnızca Görüntüleyici yetkisi). Orijinallere asla dokunulmaz.
- API anahtarları yalnızca `.env` dosyasında; depoya girmez.
- Para harcatan her işlemden önce kullanıcı onayı.

## Bekleyenler
- [ ] Drive'da test verisi yeri: 5 şarkı (WAV) ve 50 dikey konser klibi
- [ ] Google Cloud servis hesabı (Drive adımında)
- [x] Anthropic API anahtarı (sunucuda) — kullanıcı Anthropic panelinde aylık limit koyacak
- [ ] Hetzner sunucusu (satın almadan önce paket ve fiyat onayı) + GitHub salt-okunur erişim anahtarı. Alan adı gerekmiyor: ücretsiz `sslip.io` adresi ve otomatik HTTPS kullanılıyor.

## Faz 1 adımları
- [x] 0. Hazırlık (GitHub deposu)
- [x] 1. İskelet (Docker, veritabanı, kuyruk, gizli bağlantı, ana ekran)
- [x] 2. Ayarlar ve bütçe
- [x] 3. Medya arşivi — doğrudan video yükleme (Drive yerine; Drive sonraya ertelendi)
- [x] 4. Müzik kütüphanesi
- [ ] 5. Sözler ve senkron — resmi söz girişi tamam; kelime senkronu sırada
- [ ] 6. Konser analizi
- [ ] 7. Otomatik kurgu
- [ ] 8. Render ve kalite kontrol
- [ ] 9. Onay Merkezi
- [ ] 10. Sağlamlık
- [ ] 11. Gerçek deneme (20 video) ve kabul testleri

## Doğrulananlar (2026-12-07, geliştirme ortamında)
- 10 otomatik test gerçek PostgreSQL üzerinde geçti (`api/tests/test_core.py`): gizli bağlantı, bağlantı yenileme, ayarlar, stiller, iş tamamlama, otomatik tekrar deneme, deneme hakkı bitince başarısız + elle tekrar, iptal (sıradaki ve çalışan), çökme sonrası kurtarma, bütçe koruması.
- Telefon görünümünde (iPhone 13) uçtan uca: gizli bağlantıyla giriş, ayar değiştirme, ilk denemede hata veren sistem testi → otomatik tekrar → tamamlandı. Sayfa hatası yok.
- Servisler yeniden başlatıldıktan sonra iş kaydı, ayar değişikliği ve giriş bağlantısı korunuyor.
- Gizli bağlantı olmadan hem sayfalar hem API 404 veriyor.

## Doğrulananlar — Music Library (2026-12-07)
- 24 otomatik test geçti (`api/tests/`): yapısı bilinen yapay şarkıda tempo (120 BPM) ve ton (La minör) doğru; 3 nakarattan 2'si 1 ölçü, hepsi 2 ölçü içinde bulundu; kıtalar nakarat sanılmadı.
- Parça parça yükleme: bağlantı kopunca kaldığı yerden devam; aynı dosya ikinci kez saklanmıyor; WAV olmayan dosya reddediliyor.
- Orijinal WAV: yükleme ve analiz sonrası parmak izi birebir aynı; dosya salt-okunur.
- Elle düzeltmeler (ad, BPM, ton, bölümler) yeniden analizde korunuyor; yapay zekâ tahmini ayrıca saklanıyor.
- Yayınlanmamış işaretli şarkıya dış servis izni verilemiyor.
- Telefon görünümünde uçtan uca: Türkçe adlı WAV yükleme (bilerek kesilen bağlantıyla), analiz, bölüm düzeltme, söz kaydı, sayfa yenileme sonrası kalıcılık, ses oynatma.

## Doğrulananlar — Medya Arşivi (2026-12-07)
- 27 otomatik test geçti. Video yükleme (parça parça), çift kayıt tespiti, video olmayan dosyanın reddi.
- Telefonun yatay kaydedip "döndür" bilgisi eklediği videolar doğru şekilde dikey algılanıyor; hafif kopya dikey 540×960.
- Orijinal video yükleme ve işleme sonrası birebir aynı, salt-okunur.
- Telefon görünümünde: Türkçe adlı iki videonun yüklenmesi, küçük resimler, önizleme oynatma, şehir/şarkı girme, şarkıya göre filtreleme.

## Doğrulananlar — Söz senkronu (2026-12-07)
- 34 otomatik test geçti. Eşleştirme: yazım hataları, atlanan/uydurulan kelimeler, tekrar eden nakaratlar, ara müzik boşlukları; 630 kelimelik şarkıda 0,3 sn.
- Telefonda dokunarak senkron: 1,5 / 4,0 / 6,5 sn dokunuşları aynen kaydedildi; ±0,1 sn düzeltme yenileyince korunuyor; canlı önizleme doğru satırı gösteriyor.
- Yeni otomatik sonuç elle düzeltmeyi ezmiyor ("Otomatiğe dön" ile geçilir). Sözler değişince senkron "eski" uyarısı veriyor.
- Model indirilemezse iş 3 denemeden sonra açık bir hata mesajıyla duruyor, şarkı bozulmuyor.

## Doğrulananlar — Google Drive (2026-12-08)
- 40 otomatik test geçti (Drive API'si testte taklit edildi; gerçek hesapla deneme sunucuda yapılacak).
- Servis hesabı anahtarı: yanlış/bozuk dosya anlaşılır mesajla reddediliyor; anahtar sunucuda yalnızca sahibinin okuyabileceği dosyada, API hiçbir yanıtta gizli anahtarı vermiyor.
- Tarama: alt klasörler ve sayfalama dahil yalnızca LİSTE çıkarır, dosya indirmez; aynı içerik (Drive özeti) tek kez alınır; tekrar taramada yeni kayıt açılmaz.
- Hazırlama: indir → özet doğrulama → hafif kopya + küçük resim → geçici dosya silinir. Bozuk indirme ve Drive'dan silinmiş dosya açık hata verir, tekrar denenebilir.
- Drive'a yalnızca okuma istekleri gider (drive.readonly kapsamı).
- Eski veritabanı yeni sürüme kendiliğinden güncelleniyor (mevcut kayıtlar korunarak).

## Doğrulananlar — Konser kesitleri + Onay Merkezi (Yol 1, 2026-12-08)
- 43 otomatik test geçti. Yapay konser videosunda (90 sn, 40. sn'de seyirci coşkusu) sistem anı kancalı bir kesitle buldu (kesit 40. sn'de başlıyor).
- Kesitler 1080×1920, kendi sesi, ses seviyesi -14 LUFS, birbirine binmiyor. Süre esnek: en az 30 sn; an sürüyorsa 75 sn’ye kadar uzar, an bitince (enerji düşünce) biter — testte kısa coşku ≤40 sn, uzun an ~68 sn ve anın bittiği yerde.
- Telefonda: video yükle → kesit 21 sn'de hazır → Onay Merkezi'nde izle, notla onayla, indir; yenilemede karar korunuyor.
- Yeniden kesit çıkarmada onay/red verilmiş kesitler korunuyor, yenileri onlarla çakışmıyor.
- Seçim ölçütleri (ses, hareket, ışık, ritim) ücretsiz ve sunucuda; ağırlıklar Ayarlar'da. Gerçek konser videolarıyla ilk partiden sonra kullanıcı kararlarına göre ayarlanacak.

## Doğrulananlar — Şarkı videoları (Yol 2, 2026-12-09, geliştirme ortamında)
- 56 otomatik test geçti (Yol 2 için 12 yeni test). Claude ve Pixabay testlerde ÇAĞRILMADI (ücret/ağ yok); aynı biçimde yanıt veren taklitler kullanıldı. Gerçek servislerle ilk deneme sunucuda.
- Kesit önerisi: 15–40 sn (ideal 20–25), söz yarıda kesilmiyor, sözlü + nakaratlı + enerjili kısım öne çıkıyor; söz senkronu seyrekse de öneri çıkıyor.
- Söz stilleri kütüphanesi: 10 söz stili (7 açık lisanslı yazı tipi, hepsi Türkçe harfleri içeriyor — testle doğrulandı), hareketler: sabit, beliren, büyüyerek, karaoke, kelime kelime. Ayarlar'da canlı önizlemeyle düzenlenip çoğaltılabiliyor. Yeni stiller var olan kuruluma da ekleniyor; kullanıcının değiştirdiği/sildiği stile dokunulmuyor.
- Telefonda: şarkı seç → önerilen kesit → Claude'dan 3 fikir → yorumla düzelttir → fikri seç/düzenle → üret (34 sn) → 1080×1920, 20 sn video, görüntüler vuruşla kesiliyor, sözler ve kanca yazısı güvenli alanda → Onay Merkezi "Şarkı videoları"nda onay/not/indir.
- Claude: her çağrıdan önce bütçe kontrolü, sonra gerçek tutar kaydı (Budget'ta görünür). Yayınlanmamış / dış servis izni kapalı şarkı için hiçbir şey gönderilmiyor. Claude'a yalnızca yazı gider (ses gitmez).
- Viral Radar: 8 başlangıç formatı; kullanıcı bağlantı + anlatım ekler, Claude formatı çıkarır (videoyu izleyemez, anlatımdan çıkarır). Formatlar açılıp kapatılabiliyor.
- Kullanılan her Pixabay videosunun kaynağı/sahibi kaydediliyor (videonun sayfasında görünür).

## Doğrulananlar — Revizyon Aşama 0+1 (2026-12-09, geliştirme ortamında)
- 63 otomatik test geçti. Yerel yapay zekâ ve Pixabay testlerde taklit edildi.
- Sitede aynı anda tek ses/video çalıyor; sayfa değişince çalan duruyor (telefonda denendi).
- Yeni video akışı: şarkı → tür (Lyrics Video / AI Üretim Video) → dalga editörü (tutamaç sürükleme, yakınlaştırma, ±0,1 sn, vuruşa/ölçüye hizalama, seçimi/imleçten dinleme) → 8 türde öneri (en iyi, nakarat, akılda kalan söz, nakarat öncesi, kıta başı, giriş, köprü, beat drop) → kesit kaydetme.
- Fikirler: tüm alanlar (konsept, atmosfer, sahneler, renk paleti, akış, ilk saniye, kanca, hedef kitle, neden tutar); çoklu seçim; tek fikri yorumla düzeltme / yeniden üretme; elle fikir ekleme.
- Ayarlar (proje bazında): görüntü değişimi yok/2/4/8/16 ölçü/YZ; "yok" seçilince tek görüntü kesintisiz döngü; 8 renk havası; yazı kullanımı (söz/kanca/ikisi/yok); söz stili + üzerine yazma.
- Üretim: fikir başına adet → her video ayrı kayıt (iptal, tekrar, varyasyon, indir, sil). Aynı projede aynı görüntü tekrar kullanılmıyor (yetmezse kullanılıyor).
- Onay Merkezi: tür, fikir, kanca, araç, maliyet, stil, renk bilgisi; not/revizyon; toplu seç-onayla-reddet; geri al.
- Eski şarkı videoları yeni üretim kayıtlarına kendiliğinden taşınıyor (kararlar korunarak).
- Telefonda (iPhone 13) baştan sona: kesit → otomatik 3 fikir → 2 seçim → 3 video (108 sn) → toplu onay. Sayfa hatası yok.

## Doğrulananlar — Revizyon Aşama 2 (2026-12-09, geliştirme ortamında)
- 70 otomatik test geçti (7'si yeni). Pixabay ve yapay zekâ testlerde taklit edildi.
- Üretim partileri: her "üret" bir parti açar; çift tıklama/tekrar gönderim ikinci parti açmaz (istek anahtarı). Parti iptali, hatalıları tekrar deneme, varyasyonlar ayrı küçük parti.
- Adil sıra: aynı anda sıraya giren partiler sırayla ilerler (A1, B1, A2, B2…).
- Çeşitlilik planı (ücretsiz, yapay zekâsız): renk havası, efekt, kamera hareketi, söz stili. Seçilen değer kilitli (tüm videolarda aynı); "otomatik" olanlar her videoda farklı, ilk video fikrin önerisine uyar; aynı plan tekrarlanmaz.
- Yeni ön ayarlar (Ayarlar'dan düzenlenir): 6 efekt (efektsiz, film greni, yumuşak parlama, ışık sızması, VHS renk kayması, titreme), 6 kamera hareketi (sabit, yakınlaşma, uzaklaşma, sola/sağa kayma, nefes). Hepsi gerçek ffmpeg ile çizilip sınandı.
- Bit hızı sınırı (Ayarlar, 12 Mbps): gren gibi efektlerde dosya 10 kat, süre yarı yarıya azaldı.
- Otomatik kalite kontrol (her video): çözünürlük, süre, ses var mı, siyah ekran, donuk görüntü, ses yüksekliği, ses parmak izi (şarkının o kısmıyla eşleşme ve kayma; testte aynı ses 0,93–0,99, farklı ses 0–0,14), düşük çözünürlüklü kaynak, yazının güvenli alandan taşması, yazı tipinde eksik harf, söz satırı yarıda/senkron eski (uyarı), ortak görüntü kullanan videolarda kare benzerliği, aynı plan, aynı kanca (uyarı). Kalan video bir kez farklı görüntülerle otomatik yeniden üretilir; yine kalırsa "Elenenler"e düşer, "yine de onaya gönder" ile kurtarılabilir. Eşikler Ayarlar'da.
- Kalite kontrol gerçek bir hatayı yakaladı ve düzeltildi: kutulu kanca yazısının iç boşluğu üst güvenli alana ~20 px taşıyordu.
- Onay Merkezi: Elenenler sekmesi, hazır red nedenleri (Ayarlar'dan liste), kalite sonucu ve plan bilgisi, iki videoyu yan yana karşılaştırma.
- İstatistik sayfası: üretilen, onay oranı, elenme oranı, ortalama üretim süresi, maliyet; fikir/renk/stil/efekt/hareket/geçiş/tür/şarkı kırılımlarında onay oranı; red ve elenme nedenleri. Yalnızca gerçek kayıtlar.
- Öğrenme: nedenle reddedilen videolar sonraki fikir isteğinde "bu hatalardan kaçın" olarak gider (ayar değiştirmez, harcama başlatmaz).
- Çok sanatçı altyapısı: sanatçı tablosu (SEFO, id=1); şarkı, taslak, parti ve videolar sanatçıya bağlı. Ekranda değişiklik yok.
- Telefonda (iPhone 13) baştan sona: efekt kilidi → çift tıklamayla 3 video (tek parti) → Üretim Merkezi'nde canlı izleme (159 sn) → 3'ü de kalite kontrolden geçti → red nedeniyle reddet, karşılaştır (tek medya kuralı çalışıyor), toplu onay → İstatistik → Ayarlar'da liste düzenleme. Sayfa hatası yok.
- Bilerek yapılmayanlar: işlerin kaynak sınıfına göre eşzamanlılığı (şimdilik tek işçi; Runway'de gerekecek, Aşama 3), bütçe rezervasyonu (ücretli araç gelince, Aşama 3), sahne bazında yenileme (şimdilik tüm video yenilenir), fikirlerin yapay zekâyla puanlanması (yerine ücretsiz benzer-fikir uyarısı var), görüntü yapay zekâsıyla estetik puan (Aşama 4'te yerel model ve Haiku seçenekli).

## Bilinen eksikler / sonra yapılacak
- Yol 2 Pixabay ve Claude ile GERÇEK olarak henüz denenmedi (bu ortamdan erişim yok, anahtarlar sunucuda). İlk gerçek şarkı videosu sunucuda üretilecek. Pixabay'da dikey video az olabilir; yatay olanlar ortadan kırpılıyor.
- Yol 2 otomatik başlatma (her gün kendiliğinden üretme) henüz yok; kararlaştırıldığı gibi şimdilik yalnızca kullanıcı başlatıyor.
- Viral Radar'da ekran kaydı yükleme henüz yok (yalnızca bağlantı + anlatım).
- Yatay konser videoları dikeye ortadan kırpılıyor; sahnede kişi kenardaysa kadraj dışında kalabilir (gerekirse yüz/kişi takibi eklenecek).
- Instagram deneme reels otomatik gönderimi ve TikTok taslak gönderimi: hesap bağlantısı kurulunca.
- Bölüm/nakarat tahmini yalnızca yapay şarkıyla sınandı. Gerçek şarkılarda doğruluk ilk 5 şarkıyla ölçülüp ayarlanacak.
- Otomatik söz senkronu (faster-whisper, sunucuda yerel, ücretsiz) bu geliştirme ortamında model indirilemediği için GERÇEK modelle denenmedi; eşleştirme mantığı testlerle sınandı. İlk gerçek şarkıyla sunucuda doğruluğu ölçülecek. Gürültülü miksajlarda vokal ayırma (Demucs) gerekebilir.
- "Akılda kalan söz" önerisi, gerçek senkron doğrulandıktan sonra eklenecek.
- Şarkının içerik geçmişi / kullanılan ses aralıkları, video üretimi (Adım 7) ile eklenecek.
- Docker imajları bu geliştirme ortamında (ağ kısıtı) derlenemedi; `docker compose config` geçerli. İlk gerçek sunucu kurulumunda derlenip test edilecek.
- Veritabanı şema değişiklikleri için geçiş (migration) aracı, medya tabloları eklenirken kurulacak.
- Sunucu kurulumu: `deploy/sunucu-kurulum.sh` (Hetzner "Cloud config" kutusuna yapıştırılır; Docker, güvenlik duvarı, HTTPS için Caddy, günlük veritabanı yedeği 14 gün). Güncelleme: `deploy/guncelle.sh`. Betikler sözdizimi kontrolünden geçti, gerçek sunucuda henüz denenmedi.

## Yerel çalıştırma
1. `.env.example` → `.env` kopyalayıp `POSTGRES_PASSWORD` doldurun (yerelde `COOKIE_SECURE=false`).
2. `docker compose up -d --build`
3. İlk açılışta giriş bağlantısı kayıtlarda bir kez görünür: `docker compose logs api | grep "İLK KURULUM"`
4. Yeni bağlantı: `docker compose exec api python -m app.cli baglanti-yenile`
