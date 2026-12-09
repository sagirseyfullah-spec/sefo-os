# SEFO OS — Kapsamlı Revizyon: Geliştirme Planı (v2)

Tarih: 9 Aralık 2026 · Durum: **onay bekliyor**. Bu belge için hiçbir kod değiştirilmedi, ücretli servis açılmadı, sunucu kiralanmadı.

Fiyatlar internetteki güncel kaynaklardan alındı. Runway'in kendi dokümantasyon sitesine bu çalışma ortamından erişilemedi, bu yüzden Runway rakamları **geliştirmeden önce sunucudan tekrar doğrulanacak**.

---

## 1. Sistemde zaten bulunanlar

| Talep | Bugün sistemde olan |
|---|---|
| Arka planda üretim | Postgres tabanlı kalıcı iş kuyruğu. Site kapansa ya da sunucu yeniden başlasa bile işler kaybolmuyor. Takılan işler kalp atışı kontrolüyle yakalanıyor. İptal ve yeniden deneme var. |
| Kesit önerisi | Nakarat ve kıta tespiti. Sözün ortasından kesmeyen 3 öneri. |
| Lyrics video | 10 hazır söz stili; 9 Türkçe destekli yazı tipi; karaoke, kelime kelime, belirme ve büyüme animasyonları; güvenli alanlar; kanca yazısı; canlı önizleme. |
| Telifsiz görüntü | Pixabay araması. Kaynak ve lisans bilgisi saklanıyor. Görüntü vuruşa göre 1, 2, 4 veya 8 vuruşta bir değişiyor. |
| Fikir üretimi | 3 fikir. Sohbetle revize edilebiliyor. Ücretsiz yerel model (Ollama) ya da Claude seçilebiliyor. |
| Bütçe | Her ücretli çağrı kaydediliyor; günlük ve aylık bütçe sınırı var. |
| Onay Merkezi | İzle, onayla, reddet, indir. Konser ve şarkı videoları ayrı sekmelerde. |
| Google Drive | Salt okunur erişim. Klasör tarama. Tüm arşivi indirmeden listeleme. md5 ile aynı dosyayı tanıma. Tek dosyanın geçici indirilip silinmesi. Klasör yolunun saklanması. |
| Konser kesitleri | Ses, ışık ve hareket analizi. Video başına sabit en fazla 3 kesit. En az 30 sn. |
| Ayarlar | Tüm ayarlar Ayarlar sayfasından değiştirilebiliyor. Anahtarlar sadece sunucuda. |

## 2. Revize edilecekler

- **Kesit önerileri:** Nakarata ağırlık vermek yerine giriş, kıta başı, kıta içindeki çarpıcı söz, nakarat öncesi, beat drop, köprü ve nakarat türleri olacak. Her öneri türünü ve neden önerildiğini söyleyecek.
- **Görüntü değişimi:** Vuruş yerine ölçü bazlı seçenekler gelecek: hiç değişmesin, 2, 4, 8 veya 16 ölçü, yapay zekâ karar versin. "Hiç değişmesin" seçilirse tek görüntü kullanılacak; kısa kalırsa fark edilmeyecek şekilde döngüye alınacak.
- **Fikir formatı:** Fikirler içerik türüne göre ayrılacak. Konsept, atmosfer, sahneler, renk paleti, akış, ilk saniye yöntemi, hook, söz stili, hedef kitle ve "neden paylaşılır" alanları eklenecek. Tek tek yeniden üretilebilecek.
- **Fikir seçimi:** Tek seçim yerine onay kutuları gelecek (1–3 fikir).
- **Onay Merkezi:** Ek bilgiler, toplu seçim, not, revizyon isteği, "aynı fikirden yeni varyasyon" ve araç karşılaştırması eklenecek.
- **Konser kesitleri:** Sabit 3 kesit yerine otomatik sayı. Video türleri. Kategoriler. Esnek süre (en az 8 sn). Akıllı dikey kadraj.
- **Drive:** Klasör ağacı gezgini, arama, toplu seçim, durum ekranı, yeni ve değişen dosya tespiti.
- **Bütçe:** Günlük, aylık ve üretim başına sınır. Servis ve model bazında harcama geçmişi.

## 3. Sıfırdan geliştirilecekler

1. Dalga görünümlü kesit editörü: sürükleme, yakınlaştırma, dinleme, ölçüye hizalama (isteğe bağlı) ve kayıtlı kesitler.
2. İçerik türü seçimi (Lyrics Video, AI Üretim Video). Yeni türler eklenebilecek şekilde modüler olacak.
3. Üretim motoru katmanı: Telifsiz Görüntüler, Runway, Free AI. Her biri aynı arayüzü uygulayacak.
4. Toplu üretim sihirbazı: fikir × motor × adet, toplam adet, tahmini maliyet ve tek tuşla başlatma.
5. Her video için ayrı yaratıcı plan, sabitleme kilitleri ve çeşitlendirme motoru.
6. Otomatik kalite kontrol: teknik kontrol, benzerlik kontrolü, isteğe bağlı estetik puan ve sahne bazlı düzeltme.
7. Üretim Merkezi sayfası: sayaçlar, filtreler, detay, iptal ve yeniden dene.
8. Runway entegrasyonu: ayarlar, bağlantı testi, model listesi, bakiye, limitler, harcama geçmişi.
9. Site genelinde tek medya oynatıcı kuralı.
10. İstatistik ve öğrenme: motor, model, içerik türü ve fikir bazında onay oranı, kullanılabilir video başına maliyet, red nedenleri.
11. Çok sanatçı altyapısı: her kayıt bir sanatçıya bağlanacak. Ekranları ileride yapılacak.

## 4. Veritabanı değişiklikleri

Var olan tablolar silinmeyecek. Sadece yeni tablo ve sütun eklenecek, eski kayıtlar korunacak.

- **`artists`:** Yeni tablo. Mevcut tüm kayıtlar "SEFO" sanatçısına bağlanacak. Ana tablolara `artist_id` sütunu eklenecek.
- **`song_segments`:** Kaydedilen kesitler (şarkı, başlangıç, bitiş, ad, tür, otomatik/elle).
- **`productions`:** Bir üretim partisi. Şarkı ve kesit, içerik türü, seçili fikirler, ayarlar, kilitli alanlar, istenen adetler, bütçe tavanı, durum. Ayrıca aynı partinin iki kez başlatılmasını engelleyen bir tekrar-önleme anahtarı.
- **`production_items`:** Her video için bir satır:
  - fikir, motor, model, yaratıcı plan;
  - durum: sırada → plan → üretiliyor → kalite kontrol → geçti / elendi / başarısız / iptal;
  - deneme sayısı, maliyet, kalite raporu, benzerlik izi;
  - çıktı dosyaları, süreler, hata;
  - onay, red, not, revizyon bilgileri.
- **`item_scenes`:** Videonun sahneleri. Kaynak (Pixabay ID veya Runway iş ID'si), maliyet, durum. Tek bir sahneyi yeniden üretmek bu tabloyla mümkün olacak.
- **`cost_entries`:** Mevcut tabloya üretim, video, servis ve model sütunları eklenecek. Başarısız işlemler ve yeniden denemeler de kaydedilecek.
- **`media_files`:** Video türü ve türün kaynağı (otomatik/elle), Drive değişiklik tarihi, işlem durumu ve son analiz sürümü eklenecek.
- **`clips`:** Kategori, kategori puanları ve seçilme nedeni eklenecek.
- **Eski `song_videos` kayıtları:** Yerinde kalacak ve Onay Merkezi'nde görünmeye devam edecek.

## 5. Arayüz değişiklikleri

- **Şarkı Videoları — yeni akış (tek sayfada adım adım):**
  1. Şarkı
  2. İçerik türü
  3. Kesit (dalga editörü)
  4. Fikirler (onay kutulu)
  5. Motorlar ve adetler
  6. Türe özel ayarlar ve kilitler
  7. Özet (adet, süre, maliyet)
  8. **Başlat**
- **Üretim Merkezi (yeni):** Sayaçlar, ilerleme, harcama, tahmini kalan maliyet. Filtreler: şarkı, tür, motor, durum. Video detayı, iptal ve yeniden dene.
- **Onay Merkezi:** Yeni bilgiler, toplu seçim, not, revizyon, varyasyon, karşılaştırma görünümü.
- **Ayarlar:**
  - Runway bölümü: bağlantı, test, modeller, fiyatlar, bakiye, limitler, geçmiş.
  - Free AI bölümü: GPU sunucusu bağlantısı. Bağlı değilse seçenek pasif görünür.
  - Kalite kontrol eşikleri.
  - Konser kesit sayısı ayarları.
- **Konser Stüdyosu ve Medya Arşivi:** Video türü düzeltme, kategori etiketleri, Drive klasör ağacı, arama, toplu seçim, durum.
- **Music Library ve diğer tüm sayfalar:** Tek oynatıcı kuralı.
- **İstatistik:** Mevcut Analytics sayfasına üretim istatistikleri eklenecek.

## 6. Gerekli API entegrasyonları

| Servis | Durum | Ücret |
|---|---|---|
| Pixabay | Var | Ücretsiz |
| Ollama (yerel yapay zekâ) | Var. Sunucuda gerçek testi bekliyor. | Ücretsiz |
| Claude (Anthropic) | Var, seçmeli | Kullandıkça |
| Google Drive API (salt okunur) | Var. Değişiklik takibi (`changes`) eklenecek. | Ücretsiz |
| Runway Developer API | Yeni | Kullandıkça, önceden yüklenen kredi |
| Free AI GPU sunucusu (kendi API'miz) | Yeni, isteğe bağlı | GPU kirası |
| Yerel görüntü anlayan model (Ollama, ör. Qwen-VL) | Yeni, deneme | Ücretsiz ama yavaş |

## 7. Runway entegrasyonunun teknik yaklaşımı

**Fiyatlar (internetteki güncel kaynaklar; geliştirmeden önce doğrulanacak):**
- 1 kredi = 0,01 $.
- Gen-4.5: saniyede 12 kredi = **0,12 $/sn**.
- Gen-4 Turbo: saniyede 5 kredi = **0,05 $/sn**. Başlangıç görseli ister.
- Seedance 2.5: saniyede 30 kredi = 0,30 $/sn.
- Krediler önceden yükleniyor. Kaynaklara göre ilk yükleme en az 10 $.
- Dikey (9:16) format destekleniyor. Çıktı 720p; sistem 1080×1920'ye büyütüyor, bu yüzden Pixabay'den biraz daha yumuşak görünebilir.

**Akış:**
1. Yaratıcı plan sahnelere bölünür (ör. 20 sn = 4 sahne × 5 sn).
2. Her sahnenin maliyeti hesaplanır.
3. Bütçeden **önceden ayrılır**. Yetmezse o video başlamaz ve neden başlamadığı yazılır.
4. İsteğe bağlı: önce ucuz başlangıç görseli (storyboard) üretilir; beğenilmezse pahalı video hiç üretilmez.
5. Runway'e iş gönderilir ve **iş kimliği hemen veritabanına yazılır**. Sunucu yeniden başlarsa aynı iş tekrar ödenmeden takip edilir.
6. Sonuç indirilir. **Runway'in sesi her zaman atılır**; sadece şarkının orijinal sesi kullanılır.
7. Sahne kalite kontrolünden geçmezse **sadece o sahne** yeniden üretilir. Deneme sınırı ve bütçe tavanı aşılmaz.
8. Gerçek harcama kaydedilir: başarısız işler ve yeniden denemeler dahil. Mümkünse bakiye Runway'den okunur.

**Diğer kurallar:**
- Anahtar sadece sunucuda (`.env` / şifreli sistem kaydı), tarayıcıya hiç gönderilmez.
- Aynı anda gönderilen iş sayısı Runway hesap seviyesinin sınırına göre ayarlanır.
- "Modeli sisteme bırak" seçeneği: bütçe tavanına göre model seçilir. Görüntü değişmeyen sakin sahnelerde ucuz model, ilk saniye ya da kanca sahnelerinde güçlü model kullanılır.
- **Sanatçının yüzü veya kimliği yapay zekâyla üretilmez.** Planlarda sanatçıyı taklit eden sahne yasak olacak.

## 8. Free AI (kendi GPU'muzda video üretimi)

**Bugünkü sunucu bunu yapamaz:** CPX42'de ekran kartı (GPU) yok. İşlemciyle 5 saniyelik tek bir klip saatler sürer.

| Model | GPU belleği | Lisans | Not |
|---|---|---|---|
| Wan 2.2 (5B) | ~24 GB | Apache 2.0 (ticari serbest) | 720p, kalite/hız dengesi iyi |
| Wan 2.2 (14B) | 48–80 GB | Apache 2.0 | En iyi kalite, pahalı GPU |
| LTX-Video (2.x) | 20–32 GB | Topluluk lisansı (yıllık 10 M $ gelir üstü ücretli) | En hızlı |
| HunyuanVideo 1.5 | 14–24 GB | Kendi lisansı (bölge kısıtı var, incelenecek) | Orta |

**Seçenekler:**
- **(a) Saatlik kiralık GPU:** Toplu üretim başlayınca açılır, bitince kapanır.
  - RTX 4090 ~0,4–0,7 $/saat; L40S / A100 ~1–2 $/saat.
  - 5 sn'lik bir klip ~3–10 dakika sürer, yani klip başına ~0,03–0,10 $.
  - 20 sn'lik bir video ~0,2–0,5 $. Buna açılış süresi eklenir.
- **(b) Aylık sabit GPU sunucusu:** Örneğin Hetzner GEX44 tipi, aylık ~185–200 € ve kurulum ücreti. Ancak çok yüksek hacimde mantıklı.

**Dürüst not:** Açık modellerin kalitesi Runway'in gerisinde ve tutarsız; reddedilme oranı yüksek olabilir.

**Öneri:** Runway ve telifsiz akış oturduktan sonra (a) ile küçük bir deneme (~5–10 $) yapalım. Kullanılabilir oranı ölçüp sonra karar verelim. Free AI seçeneği, GPU bağlanıp test videosu üretene kadar arayüzde **pasif** görünecek.

## 9. Mevcut sunucunun yeterliliği (CPX42: 8 vCPU, 16 GB RAM, 320 GB disk, GPU yok)

- **Yeterli:**
  - Telifsiz görüntülü üretim: aynı anda 1–2 video, video başına ~1 dk.
  - Runway (asıl iş Runway'de yapılıyor; sunucu sadece bekleyip birleştiriyor).
  - Kalite kontrol, dalga görünümü, Drive taraması.
- **Sınırda:**
  - Yerel yapay zekâ (Ollama) aynı anda ses analizi ve video birleştirme ile çalışırsa 16 GB RAM zorlanır. Çözüm: iş zamanlayıcısı ağır işleri **aynı anda çalıştırmayacak** (kaynak sınıfları).
  - Yerel model fikir başına birkaç dakika sürebilir; sunucuda ölçülecek.
- **Yetersiz:**
  - Free AI video üretimi (GPU gerekiyor).
  - 4–5 TB arşivin tamamının izleme kopyaları uzun vadede 320 GB'ı aşabilir; o zaman ek disk gerekir.
- **Toplu üretim hızı (telifsiz):** Saatte ~40–60 video. 300 video yarım gün ile bir gün arası sürer.

## 10. Google Drive entegrasyonu

- **Salt okunur:** Sadece okuma izni kullanılıyor. Sistem Drive'da hiçbir şeyi değiştiremez, silemez, yükleyemez.
- **Klasör ağacı:** Tarama sonucu veritabanında tutulur. Gezinme ve arama Drive'a her seferinde sorulmadan anında çalışır.
- **Kimlik ve değişiklik tespiti:** Her dosya Drive'daki benzersiz kimliğiyle takip edilir. md5 ve değişiklik tarihi saklanır. Yeni ve değişen dosyalar Drive'ın değişiklik listesiyle bulunur. Bir dosya ancak siz isterseniz ya da dosya değiştiyse yeniden işlenir.
- **Seçim:** Klasör veya dosya seçip "Analiz sırasına ekle" denebilecek. Her dosyanın durumu: işlenmedi, sırada, işleniyor, bitti, hata.
- **Disk:** Dosyalar tek tek indirilir; aynı anda en fazla N dosya ve X GB. İşlem bitince geçici dosya silinir. Disk eşiği aşılırsa yeni indirme beklemeye alınır.
- **Süre:** 4–5 TB'ın sadece indirilmesi ~1 gün sürer. Asıl süreyi analiz belirler. İlk 50–100 videoda ölçüp kesin tahmin vereceğim; önce önemli klasörlerden başlamanızı öneririm.
- **Ön koşul:** Sizin tarafınızda kalan Drive kurulum adımları (5.1–5.5).

## 11. Toplu üretim ve kalıcı kuyruk mimarisi

- Mevcut kalıcı kuyruk kullanılacak. Her parti ve her video veritabanında; site, telefon veya sunucu kapansa da kaybolmaz.
- **Aşamalar:** 1) yaratıcı planlar → 2) her video için ayrı iş → 3) sahneler (Runway) → 4) birleştirme → 5) kalite kontrol → 6) Onay Merkezi. Her aşama ayrı yeniden denenebilir.
- **Kaynak sınıfları:** İşler hangi kaynağı kullandığına göre sınıflanacak (birleştirme, yerel yapay zekâ, Runway, ses analizi, Drive indirme) ve her sınıfın kendi eşzamanlılık sınırı olacak.
- **Tekrar önleme:** Aynı parti iki kez başlatılamaz (tekrar-önleme anahtarı). Başlat düğmesi basıldıktan sonra kilitlenir.
- **Bütçe:** Bütçe rezervasyonu yapılır. Tavana ulaşılınca parti durur ve "15 kullanılabilir video istendi, 11 tamamlandı, bütçe bitti" gibi açık bir mesaj gösterilir.
- **Adetlerin ayrı takibi:** İstenen adet ile render edilen adet ayrı tutulur.
- **İptal:** Tek video ya da tüm parti iptal edilebilir. Çalışan bir Runway işi iptal edilirse Runway'e de iptal gönderilir.
- **Çoklu şarkı:** Birden fazla şarkının partileri aynı anda sıraya girebilir; sırayla adil biçimde işlenir.

## 12. Otomatik kalite kontrol

**Teknik kontroller (ücretsiz, her videoda):**
- Çözünürlük ve en-boy oranı.
- Siyah ya da donmuş kare.
- Bulanık ya da bozuk kaynak.
- Ses seviyesi; şarkı sesinin kesitle birebir aynı olması (ses parmak izi).
- Sözlerin zamanlaması ve eksik söz.
- Yazının güvenli alan dışına taşması.
- Türkçe karakterlerin yazı tipinde bulunması.
- Süre.

**Benzerlik kontrolü (ücretsiz):**
- Aynı kaynak görüntü kullanımı.
- Kare benzerliği (algısal parmak izi).
- Aynı hook yazısı ya da aynı plan.

Hem aynı partideki hem önceki videolarla karşılaştırılır.

**Kalite kontrolünden kalan video:**
- Sorun tek bir sahnedeyse sadece o sahne yenilenir.
- Deneme sınırı dolarsa video "Elenenler"e düşer; Onay Merkezi'ni doldurmaz.

**Önce plan, sonra üretim:**
- Fikirler ve planlar üretimden önce puanlanır; zayıflar ve birbirine fazla benzeyenler elenir. Bu en ucuz kalite kontrolüdür.
- Runway için isteğe bağlı başlangıç görseli adımı var.

**Kreatif ve estetik puan (isteğe bağlı):** Biten videodan birkaç kare ve plan bir görüntü anlayan yapay zekâya gösterilir. Şu ölçütlere puan verir: ilk saniye etkisi, şarkıyla uyum, estetik, konsepte uygunluk, sanatçı imajına uygunluk.
- **Ücretsiz deneme:** Sunucuda yerel görüntü modeli. Yavaş ve kalitesi test edilecek.
- **Ücretli:** Claude Haiku ile video başına ~0,2 sent.

**Öğrenme:**
- Onay ve red nedenleriniz kaydedilir.
- Onayladığınız fikirler yeni fikir üretiminde örnek olarak kullanılır.
- Sistem ayarlarınızı **kendi kendine değiştirmez**, yeni harcama başlatmaz.

**Sınır:** Otomatik kontrol sizin onayınızın yerine geçmez. "Güzel mi" kararını kusursuz veremez; sizin notlarınızla iyileşir.

## 13. Ek maliyetler

**Tek seferlik:**
- Zorunlu bir tek seferlik maliyet yok.
- Runway denemesi için ilk kredi yüklemesi en az ~10 $ (sizin onayınızla).
- Free AI denemesi ~5–10 $ GPU kirası (sizin onayınızla).

**Aylık:**
- Mevcut sunucu aynı kalıyor (~70 $).
- Gerekirse ek disk: 100 GB başına ~4–5 €/ay.
- Free AI için sürekli GPU sunucusu: ~185–200 €/ay. Şimdilik önermiyorum.
- Diğer harcamalar sadece kullandıkça: Runway, isteğe bağlı Claude.

## 14. Video başına tahmini üretim maliyeti (20 sn'lik video)

| Motor | Ham maliyet | Yeniden denemeler dahil tahmini | Not |
|---|---|---|---|
| Telifsiz Görüntüler | 0 $ | 0 $ | Görüntü havuzu sınırlı |
| Runway Gen-4 Turbo (4 sahne) | ~1,00 $ + başlangıç görselleri | ~1,3–1,8 $ | "Görüntü değişmesin" seçilirse tek 10 sn sahne ve döngü: ~0,5 $ |
| Runway Gen-4.5 (4 sahne) | ~2,40 $ | ~3–4 $ | En iyi kalite |
| Free AI (saatlik GPU) | ~0,2–0,5 $ | ~0,4–1 $ | Reddedilme oranı yüksek olabilir |
| + Fikir ve plan (Claude Haiku / Opus) | ~0,05 sent / ~1 sent | | Yerel model: 0 $ |
| + Estetik puan (Haiku) | ~0,2 sent | | İsteğe bağlı |

**Örnek parti (sizin örneğiniz, 3 fikir × [Free AI 3, Runway 2, Telifsiz 5] = 30 video):**
- Telifsiz 15 video: 0 $.
- Runway 6 video: Turbo ile ~8–11 $, Gen-4.5 ile ~18–24 $.
- Free AI 9 video: ~4–9 $ + GPU açılış süresi.

Kullanılabilir video başına gerçek maliyet, üretim sonrasında ölçülüp İstatistik sayfasında gösterilecek.

## 15. Öncelik ve uygulama sırası

Her aşama sonunda durup onayınızı alacağım.

| Aşama | İçerik | Ücret |
|---|---|---|
| **0** | Bekleyen sunucu güncellemesi ve yerel yapay zekâ testi. Tek medya oynatıcı kuralı (hızlı kazanç). | Yok |
| **1** | Yeni üretim akışının iskeleti: içerik türü, dalga editörü ve kayıtlı kesitler, yeni öneri türleri, genişletilmiş fikir formatı, çoklu fikir seçimi, ölçü bazlı görüntü değişimi, türe özel ayarlar. Motor olarak sadece Telifsiz. | Yok |
| **2** | Toplu üretim ve Üretim Merkezi, yaratıcı planlar, kilitler, çeşitlendirme (renk havaları, efektler, kadraj hareketleri, tipografi), teknik ve benzerlik kontrolü, Onay Merkezi genişletmesi, temel istatistikler, çok sanatçı altyapısı. | Yok |
| **3** | Runway: önce sahte servisle tam test, sonra sizin onayınızla 1–2 $ tavanla gerçek deneme. | Onayınızla |
| **4** | Konser tarafı: video türleri, otomatik kesit sayısı, 6 kategori, esnek süre, akıllı dikey kadraj (yüz/kişi takibi). | Yok (görüntü yapay zekâsı seçmeli) |
| **5** | Drive arşiv gezgini, arama, toplu sıra, durum, değişiklik tespiti. | Yok |
| **6** | Free AI: saatlik GPU ile deneme, ölçüm, karar. | Onayınızla |
| **7** | Öğrenme ve istatistiklerin derinleşmesi; yayın performansı (veriler erişilebilir olduğunda). | Yok |

## 16. Olası problemler ve çözümler

| Problem | Çözüm |
|---|---|
| Pixabay'de aynı konuda yeterince farklı dikey video olmayabilir | Arama kelimesi çeşitlendirme, aynı videonun farklı bölümleri, kadraj hareketleri. İleride ek lisanslı kaynak (Pexels anahtar verirse, Mixkit/Coverr lisans incelemesiyle) ve kendi foto/klip arşiviniz. |
| Runway sonuçları tutarsız, bazen içerik filtresine takılır | Ucuz başlangıç görseli adımı, sahne bazlı yeniden üretim, deneme sınırı, başarısızlıkların maliyet kaydı. |
| Runway 720p çıktısı | 1080p'ye kaliteli büyütme. Gerekirse daha yüksek çözünürlüklü model seçeneği. |
| Sunucu yeniden başlarken Runway işi yarıda kalır | İş kimliği önceden kaydedilir; tekrar ödenmeden takip edilir. |
| 16 GB RAM'de ağır işler çakışır | Kaynak sınıfları; yerel yapay zekâ ile ses analizi aynı anda çalışmaz. |
| Yerel modelin Türkçe yaratıcılığı zayıf kalabilir | Fikir ve plan için Claude seçeneği hazır. Sunucudaki testten sonra karar verilir. |
| Disk dolması | Geçici dosya temizliği, disk eşiği, önbellek sınırı, gerekirse ek disk. |
| Drive indirme kotası | Yavaşlatma ve yeniden deneme. Her dosya bir kez işlenir. |
| Sanatçı imajı | Sanatçının yapay zekâyla taklidi yasak. Planlarda sanatçı imajı kuralları. Son karar sizin onayınız. |
| Mevcut özelliklerin bozulması | Bkz. madde 17. |

## 17. Test ve mevcut sistemi koruma planı

- Her değişiklikten önce ve sonra mevcut otomatik testlerin tamamı çalıştırılır; hepsi geçmeden yayına alınmaz.
- Her yeni modüle kendi testleri yazılır. Runway ve Free AI için **sahte servis** kullanılır, böylece testler para harcamaz.
- Gerçek telefon boyutunda (iPhone 13) uçtan uca tarayıcı testi: eski akış ve yeni akış.
- Veritabanı değişiklikleri sadece ekleme şeklindedir. Önce mevcut verinin bir kopyası üzerinde denenir.
- Sunucu güncellemesinden önce otomatik veritabanı yedeği alınır.
- Yeni akış hazır olana kadar eski Şarkı Videoları akışı çalışmaya devam eder.
- Her aşama sonunda STATUS.md ve PROGRESS.md güncellenir ve size neyin test edildiği açıkça raporlanır.
- Ücretli servislerle gerçek test, sadece onayınızla ve küçük bir harcama tavanıyla yapılır.
