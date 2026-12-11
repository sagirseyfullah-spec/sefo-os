# SEFO OS — İlerleme Özeti

Son güncelleme: 2026-12-09
Ayrıntılı teknik durum ve tüm karar listesi: `STATUS.md`. Yol 2 kapsamı: `docs/YOL2-SARKI-VIDEOLARI.md`.

## Ürün ne?
SEFO için mobil uyumlu, özel bir site: **https://5-222-67-83.sslip.io**. Siteye yalnızca gizli giriş bağlantısıyla girilir.
İki yol var:
- **Yol 1 — Konser kesitleri:** Drive'daki konser videolarından güzel anlar kendi sesiyle ve sözsüz kesilir, onaya sunulur. Onaylananlar ileride Instagram'a deneme reels ve TikTok'a gidecek.
- **Yol 2 — Şarkı videoları:** Şarkının akılda kalan kısmı, telifsiz hazır görüntüler ve ekranda senkron sözlerle videoya dönüşür. Fikirler viral formatlardan kendimize göre uyarlanır. Amaç, şarkının ses olarak yayılması.

## Yapılanlar
- **Sunucu:**
  - Hetzner CPX42 (8 çekirdek, 16 GB bellek, Helsinki), yaklaşık $70/ay. Açık, HTTPS çalışıyor, günlük yedek alınıyor.
  - Güncelleme: `bash /opt/sefo-os/deploy/guncelle.sh`.
  - Anahtar ekleme: `deploy/anahtar-ekle.sh`.
- **Temel:**
  - İş kuyruğu (yeniden denemeli).
  - Gizli bağlantıyla giriş.
  - Ayarlar: hiçbir ayar kodda sabit değil.
  - Bütçe koruması ve harcama kaydı.
- **Music Library:**
  - Şarkı yükleme ve analiz (tempo, ton, bölümler).
  - Söz girişi.
  - Söz senkronu: otomatik (sunucuda, ücretsiz) ve dokunarak elle.
- **Medya Arşivi + Google Drive:**
  - Doğrudan video yükleme.
  - Drive salt-okunur bağlantı: kod hazır, kullanıcının Google tarafı kurulumu bekliyor.
- **Yol 1:**
  - Kesit seçimi ses, hareket, ışık ve ritme bakıyor; en az 30 sn, an sürdükçe 75 sn'ye kadar uzuyor.
  - Çıktı 1080×1920.
  - Onay Merkezi: izle, onayla/reddet, not yaz, indir.
- **Yol 2 (sunucuya kuruldu, 2026-12-09):**
  - Kesit önerisi: 15–40 sn, ideal 20–25 sn. Söz yarıda kesilmez, sözlü ve nakaratlı kısım öne çıkar.
  - Söz stilleri kütüphanesi: 10 stil, 7 ücretsiz yazı tipi (hepsinde Türkçe harfler var), Ayarlar'da canlı önizleme.
  - Yapay zekâ ile 3 fikir ve yorumla düzeltme.
  - Pixabay telifsiz görüntüleri, vuruşa göre kesme, kanca yazısı ve güvenli alan.
  - Onay Merkezi'nde "Şarkı videoları" sekmesi.
  - Viral Radar: 8 hazır format; bağlantı ve anlatımdan yeni format çıkarma.
- **Testler:** 15'i Yol 2'ye ait olmak üzere tüm otomatik testler geçti. Telefon görünümünde baştan sona deneme yapıldı.

## Ücretsiz yerel yapay zekâ (Ollama) — kod tamam, GitHub'a gönderildi, sunucuda denenmedi
Kullanıcı fikir üretiminin ücretsiz olmasını istedi.
- Sunucuya Ollama servisi eklendi (`docker-compose.yml`).
- Fikir üretimi ve viral format çıkarma "yerel" (ücretsiz) ya da "claude" (ücretli) çalışabiliyor; Ayarlar > Yapay zekâ'dan seçiliyor.
- Varsayılan: yerel, model `qwen3:8b`. Model ilk kullanımda bir kez indiriliyor.
- Yerel modelde ücret yok ve bütçe sınırına takılmıyor. Veri dışarı çıkmadığı için yayınlanmamış şarkılarda da çalışıyor.
- Ekran yazıları hangi yapay zekânın kullanıldığını, ücretsiz olup olmadığını ve süresini gösteriyor.
- Testler geçti, ancak bunlar taklit Ollama ile yapıldı. Gerçek model bu geliştirme ortamında indirilemedi.
- **Sıradaki:** sunucuyu güncelleyip ilk gerçek denemeyi yapmak; hız ve Türkçe kalite ölçülecek. Tahmin: her fikir 1–3 dakika (ekran kartı yok). Yavaş ya da zayıf olursa Ayarlar'dan `qwen3:4b`, `gemma3:4b` gibi başka bir model denenebilir.

## Revizyon — Aşama 0+1 tamam (2026-12-09, sunucuya henüz kurulmadı)
Plan: `docs/GELISTIRME_PLANI_V2.md`.
- Sitede tek medya oynatma kuralı.
- İçerik türleri (Lyrics Video, AI Üretim Video), dalga editörü, kayıtlı kesitler, 8 öneri türü, akılda kalan sözler.
- Ayrıntılı fikirler, çoklu seçim, fikir başına düzeltme/yeniden üretme.
- Ölçü bazlı görüntü değişimi (yok = kesintisiz döngü), 8 renk havası, yazı kullanımı seçenekleri.
- Her video ayrı üretim kaydı; Onay Merkezi'nde toplu işlem.
- 63 test geçti; telefonda baştan sona denendi. Yerel yapay zekâ hâlâ sunucuda gerçek olarak denenmedi.
- **Sıradaki (onay bekliyor):** Aşama 2 — Üretim Merkezi, kalıcı kuyruk ekranı, çeşitlilik, kalite kontrol, istatistik.

## Revizyon — Aşama 2 tamam (2026-12-09, sunucuya henüz kurulmadı)
- Üretim Merkezi: partiler, canlı ilerleme, toplu iptal, hatalıları tekrar; çift tıklama korumalı; adil sıra.
- Çeşitlilik: renk/efekt/kamera hareketi/söz stili her videoda farklı; seçilen değer kilitli. 6 efekt + 6 kamera hareketi (Ayarlar'dan düzenlenir).
- Otomatik kalite kontrol (teknik, ses parmak izi, yazı taşması, eksik harf, benzerlik); kalan video bir kez yeniden üretilir, sonra Elenenler'e düşer.
- Onay Merkezi: red nedenleri, karşılaştırma, Elenenler. İstatistik sayfası. Red nedenleri sonraki fikirlerde dikkate alınır. Çok sanatçı altyapısı.
- 70 test geçti; telefonda baştan sona denendi.
- **Sıradaki (onay bekliyor):** Aşama 3 — Runway (önce sahte servisle; gerçek deneme yalnızca onayla, 1–2 $ tavan).

## Revizyon — Aşama 3 tamam (2026-12-09, sunucuya henüz kurulmadı)
- Runway (yapay zekâ ile sahne videosu) altyapısı: varsayılan KAPALI, anahtar `.env`'de (`anahtar-ekle.sh` seçenek 4).
- Üretmeden önce ücretsiz maliyet tahmini; dolar tutarı gösterilip onay alınmadan başlamaz.
- Sınırlar Ayarlar'dan: günlük $10, aylık $50, parti başı $30 + genel günlük bütçe ($5) da sınırlar.
- Görev kimliği hemen kaydedilir (iki kez ödeme yok); iptalde açık görevler Runway'de de iptal edilir; tekrar denemede yalnızca eksik sahneler yeniden üretilir.
- Ayarlar'da Runway paneli: bağlantı testi, fiyatları güncelle, harcama geçmişi.
- Ek düzeltme: Daktilo stilinde kanca yazısı güvenli alanın dışına taşıyordu; yazı tipi genişliğine göre satır kırma eklendi.
- 72 test geçti (Runway sahte servisle; gerçek Runway çağrısı yapılmadı). Gerçek deneme yalnızca onayla, 1–2 $ tavan.

## Revizyon — Aşama 4 tamam (2026-12-09, sunucuya henüz kurulmadı)
- Video türü otomatik tahmin (tek şarkı, seyirci etkileşimi, sahneden inme, uzun kayıt, diğer); Medya Arşivi'nde elle düzeltilebilir.
- Kesit sayısı türe ve iyi an sayısına göre (iyi an azsa az kesit). Esnek süre: türe göre en az 8–20 sn. Uzun kayıtta ~4 dakikaya en fazla 1 kesit.
- 6 kategori tahmini (Performans, Seyirci, Şov, Duygusal, Etkileşim, Viral) — sinyallerden, "tahmin" olarak; Onay Merkezi'nde elle değiştirilir ve süzülür. Aynı videodan farklı kategoriler tercih edilir.
- Akıllı dikey kadraj: yatay videoda hareketin yoğun olduğu yeri yumuşakça takip eder; hareket sahneye yayılmışsa bulanık arka planla sığdırır. Yüz/kişi tanıma YOK.
- Görsel puan (isteğe bağlı, varsayılan kapalı): yerel model (ücretsiz) ya da Claude Haiku (ücretli, bütçeyle sınırlı). Gerçek olarak denenmedi.
- Testler sentetik videolarla; telefonda denendi.

## Runway Lyrics revizesi (2026-12-09, sunucuya henüz kurulmadı)
- Lyrics videolarında Runway yalnızca TEK 5 sn ham video üretir (9:16, kısa/sade/tek plan, döngüye uygun istem, yazısız). Sunucu FFmpeg ile yumuşak geçişle kesit süresince döngüye alır; süre kesitle birebir. Sonra ses + senkron söz + stil eklenir (1080×1920 MP4).
- Maliyet: 10 sn kesit için 1,20 $ → 0,60 $ (gen4.5); kesit uzasa da sabit.
- Ham görüntüler ayrıca arşivlenir (video silinse de kalır); Ayarlar > Runway > Ham görüntü arşivi. Yeni videolarda "Runway arşivi" motoruyla ücretsiz yeniden kullanılır (fikre en benzeyen, projede kullanılmamış görüntü).
- Ayarlar: lyrics_dongu, ham_video_saniye, dongu_gecis_saniye, arsivle. AI Üretim videoları eskisi gibi sahne sahne.
- Sözlü video: senkron yoksa / kesitte söz yoksa üretim başlamaz (önceden sessizce sözsüz çıkıyordu).
- 78 test geçti. Gerçek Runway ile döngü sonucu henüz görülmedi.

## Söz ortalama, yeni yazı tipleri, söz durumu, ikinci dinleme (2026-12-09, sunucuya henüz kurulmadı)
- Runway döngü hatası ("constant frame rate 1/0"): döngü zincirinde kare hızı ve zaman tabanı sabitlendi. Başarısız iş "Tekrar dene" ile indirilmiş sahneyi yeniden kullanır, yeni ücret çıkmaz.
- Sözler tam ortada: iki yan boşluk eşitlendi (Ayarlar → güvenli alan → "yazı tam ortada"). Satır kırma, sınırı aşmayacak şekilde yeniden yazıldı; büyük harfte genişleyen yazı tipleri için ayrı katsayı var. Gerçek libass çizimiyle 21 test: her satırın ortası ±3 px.
- Yeni ücretsiz yazı tipleri (OFL lisanslı): Unbounded Black, Dela Gothic One, Syne ExtraBold. Archivo Black ve Anton zaten vardı.
- Music Library'de her şarkının söz durumu görünür: yeşil "Sözler hazır", sarı "senkron yok / eski / X satıra göz atın", gri "Söz yok".
- Otomatik senkron ikinci dinleme yapar: şüpheli satırların bölgesini ve hiç söz duyulmayan uzun boşlukları, beklenen sözleri ipucu vererek yeniden dinler. Sonuç yalnız eşleşme artarsa alınır. Hâlâ şüpheli kalan satırlar senkron tablosunda sarı işaretlenir. Ayarlar: soz_senkron → ikinci geçiş.
- Fikir üretimi (kullanıcı onayıyla): varsayılan Claude Haiku 5.5 oldu (hızlı, fikir başına ~1 sent). Kurulu sunucuda bir kez otomatik geçilir; sonra Ayarlar'daki seçim korunur. Yayınlanmamış ya da dış yapay zekâya kapalı şarkılarda Claude kullanılmaz (önceki kural).
- Kullanıcı fikirleri hâlâ geç geldiğini söyledi. Olası neden: tek işçi vardı, fikir isteği uzun video üretiminin bitmesini bekliyordu. Hafif işçi (`worker-hafif`) eklendi; yalnız fikir, akılda kalan sözler ve viral format işlerini alır. Fikir kalitesi kullanıcıyla ekran görüntüsü üzerinden değerlendirilecek.

## Toplu Drive alımı (2026-12-09)
- Drive bağlandı (sunucuda, kullanıcı), 120 video sıraya alındı.
- Yeni düzen: Drive'dan alma ayrı işçide (`worker-drive`), kesim ana işçide; ikisi aynı anda çalışır. Kesilmeyi bekleyen video sayısı Ayarlar → Drive → "toplu alım sınırı"na (30) ulaşınca yeni video alınmaz, kesildikçe devam eder.

## Site kilitlenmesi düzeltildi (2026-12-10)
- Belirti: Onay Merkezi'nde videolar açılmıyor, site donuyor. API kaydı: "QueuePool limit of size 5 overflow 10 reached".
- Neden: veritabanı oturumu (FastAPI yield bağımlılığı, varsayılan kapsam) yanıt tamamen gönderilene kadar açık kalıyordu. Duraklatılan/yarım bırakılan video akışları bağlantıları tutup 15'lik havuzu tüketti.
- Çözüm: tüm `Depends(get_session)` → `scope="function"` (oturum yanıt gönderilmeden kapanır). Deneyle doğrulandı: 5 takılı akışta eski hali 5 bağlantı tuttu, yenisi 0. 104 test geçti.

## Konser kesitleri en az 17 sn (2026-12-10)
- Kullanıcı: 8–10 sn kesitler çok kısa, en az 17–18 sn olmalı.
- Neden: tür bazlı en kısa süreler 8–15 sn idi ve 30 sn'den kısa kaynak videolar "tamamı tek kesit" oluyordu (8 sn'lik video → 8 sn kesit).
- Çözüm: yeni genel alt sınır `kesit.en_az_kesit_saniye` (17, Ayarlar'dan). Hiçbir kesit bundan kısa olamaz; bundan kısa videolardan kesit çıkmaz (videoya not düşülür). Yeni kurulumlarda tür en kısaları 18.
- Sunucu komutları: `kesitleri-sifirla` (tüm kesitleri dosyalarıyla siler, kesim işlerini iptal eder; videolara dokunmaz), `kesitleri-yeniden-cikar`.

## Kesim partisi + "kullanıldı" (2026-12-10)
- Hazırlanan her video artık kendiliğinden kesilmez (Ayarlar `kesit.parti_video_sayisi`=40; 0 yapılırsa eski davranış).
- Onay Merkezi → "Sıradaki videoları kes": kullanılmamış, hazır, ≥17 sn videolar ön sıralanır (süre, çözünürlük, ses var mı, şarkısı belli mi, video türü) ve en iyi 40'ı kesime girer. Sırada bekleyen eski kesimler iptal edilir. Sunucu komutu: `kesit-partisi [adet]`.
- Kesilen video "kullanıldı" olur (`media_files.used_at`): bir daha partiye girmez. Drive videosunun sunucudaki hafif kopyası silinir; ad, Drive yolu ve konser bilgileri kalır. "Drive'dan yeniden hazırla" ile geri alınabilir. Kesim zaten tam kaliteyi Drive'daki orijinalden okuyor.
- Analizin kendisi bu adımda değişmedi; kullanıcı notlarına göre iyileştirilecek.

## Yayın Merkezi: Instagram + TikTok (2026-12-10, sunucuda denenmedi)
- Kural (kullanıcı): gereksiz/otomatik yayın YOK. Gönderim yalnız Yayın Merkezi'nde kişinin "Gönder"i + onay penceresiyle; yalnız onaylı video; aynı video aynı platforma bir kez; platform başına 24 saatlik sınır (3); Ayarlar → Yayın'da her platform ayrı açık/kapalı (başlangıçta kapalı); gönderim işi kendiliğinden tekrar denenmez. Testle korunuyor (gönderim işini sıraya alan tek yer request_publish).
- Instagram: Meta yeni uygulamalarda "Instagram girişi"ni kapatmış (kullanıcının panel ekranı, 2026-12-11); "Unified login" sistem kullanıcısı anahtarı (süresiz) ile graph.facebook.com (v27.0), hesap /me/assigned_instagram_accounts ya da sayfalar üzerinden bulunur. Eski tür (IG… anahtar, graph.instagram.com) da destekleniyor. varsayılan deneme reels (trial_params MANUAL), istenirse normal reels. Anahtar Meta panelinden alınıp Yayın Merkezi'ne yapıştırılır; sunucuda 0600 dosyada, haftada bir yenilenir. Instagram videoyu, gönderim süresince açılan tek videoya özel geçici bağlantıdan (/api/yayin-dosya/…) okur.
- TikTok: gelen kutusuna taslak (video.upload, FILE_UPLOAD, 64 MB üstü parçalı). Client key/secret anahtar-ekle.sh (5, 6). Bağlantı OAuth ile (state doğrulamalı), erişim anahtarı kendiliğinden yenilenir.
- API ayrıntıları Meta/TikTok'un kendi sayfalarından değil, üçüncü taraf anlatımlardan alındı (resmi siteler bu ortamdan açılmadı); kurulumda doğrulanacak.

## Kalan işler
1. Yerel yapay zekâyı sunucuda gerçek modelle denemek (yukarıda).
2. Kullanıcının Yol 2 denemelerinden gelen düzeltme notları. Kullanıcı notlarını topluca gönderecek; önce liste halinde geri yazılıp onay alınacak.
3. Google Drive kurulumu: TAMAM (2026-12-09, kullanıcı bağladı, 120 video listelendi).
4. Otomatik söz senkronu: av sürümü sabitlendi ve ikinci dinleme eklendi; sunucuda gerçek şarkıyla denenecek.
5. Instagram/TikTok: kod hazır (Yayın Merkezi); Meta ve TikTok geliştirici uygulamaları kullanıcıyla kurulacak, ilk gerçek gönderim denenecek.
6. TikTok: taslak ya da indirme. Onaysız uygulamalar yalnızca gizli paylaşım yapabiliyor.
7. Yol 2'yi sonra otomatiğe almak (günlük sınır ve bütçeyle). Şimdilik yalnız kullanıcı başlatıyor.
8. Hetzner'da fazladan "Primary IP" olup olmadığını kontrol etmek (her biri yaklaşık $0,60/ay).
9. Gizli giriş bağlantısı 2026-12-10'da sunucudan yenilendi.

## Önemli kararlar (özet)
- **Kullanıcı kuralları:**
  - Ayarlar kodda sabit olmaz, hepsi Ayarlar'dan değişir.
  - Orijinal dosyalara dokunulmaz; Drive salt-okunurdur.
  - Anahtarlar yalnızca sunucudaki `.env` dosyasında tutulur, sohbete yazılmaz.
  - Para harcatan işten önce kullanıcıya sorulur.
  - Kullanıcıya sade Türkçe ile anlatılır.
  - Onay olmadan yayın yapılmaz.
- **Yapay zekâ ile sanatçıyı yeniden yaratmak yok.** Sıfırdan video üretimi yok, başkasının videosu kullanılmaz. Yalnızca telifsiz hazır görüntüler ve kendi konser videoları kullanılır.
- **Yol 1:** kesitler kendi sesiyle ve sözsüz; en az 30 sn, esnek (an iyiyse 65–70 sn, an bitince 35–40 sn).
- **Yol 2:**
  - Süre 15 sn en az, 20–25 sn ideal, 40 sn en fazla.
  - Söz görünümü videodan videoya değişir (stil kütüphanesi).
  - Fikir yapay zekâyla birlikte bulunur, başlatma başta kullanıcıda.
  - Görüntülerde insan olabilir; Ayarlar'dan kapatılabilir.
- **Telifsiz görüntü kaynağı:** Pixabay (ücretsiz). Pexels yeni anahtar vermiyor.
- **Fikir üretimi (2026-12-09, güncel):** önce yerel model (Ollama) varsayılandı; yavaş ve zayıf bulunduğu için kullanıcı onayıyla Claude Haiku 5.5 varsayılan oldu. Yerel model Ayarlar'dan seçilebilir; bütçe sınırı geçerli.
- **Giriş:** hesap sistemi yok, gizli bağlantı var. İş kuyruğu PostgreSQL üzerinde.
