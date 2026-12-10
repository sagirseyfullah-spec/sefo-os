"""Veritabanı tabloları (Faz 1 iskeleti).

Medya, şarkı, söz, an, video ve onay tabloları ilgili adımlarda eklenecek.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

Json = JSON().with_variant(JSONB(), "postgresql")


class AppSetting(Base):
    """Ayarlar ekranından değiştirilebilen her değer. Anahtar biçimi: 'bolum.ad'."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    section: Mapped[str] = mapped_column(String(60), index=True)
    value: Mapped[object] = mapped_column(Json)
    label: Mapped[str] = mapped_column(String(300), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SystemSecret(Base):
    """Sistemin kendi ürettiği gizli değerler (ör. erişim bağlantısının özeti). Ayarlar ekranında gösterilmez."""

    __tablename__ = "system_secrets"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class StylePreset(Base):
    """Söz görünümü ('soz') veya kurgu tarzı ('kurgu') ön ayarları."""

    __tablename__ = "style_presets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(30), index=True)
    params: Mapped[dict] = mapped_column(Json)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Job(Base):
    """Kalıcı iş kuyruğu. Sunucu yeniden başlasa da işler burada durur."""

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String(60), index=True)
    payload: Mapped[dict] = mapped_column(Json, default=dict)
    # queued | running | succeeded | failed | cancelled
    status: Mapped[str] = mapped_column(String(20), index=True, default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=100)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    progress: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    message: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(Json)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CostEntry(Base):
    """Gerçekleşen her ücretli işlemin kaydı (ör. bir Claude çağrısı)."""

    __tablename__ = "cost_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), index=True)
    provider: Mapped[str] = mapped_column(String(60))
    operation: Mapped[str] = mapped_column(String(120))
    units: Mapped[dict] = mapped_column(Json, default=dict)
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class AuditLog(Base):
    """Kim (isteğe bağlı ad), neyi, ne zaman yaptı."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str | None] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(120))
    detail: Mapped[dict] = mapped_column(Json, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class Upload(Base):
    """Parça parça, kesintiye dayanıklı yükleme. Bağlantı koparsa 'received' baytından devam edilir."""

    __tablename__ = "uploads"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(20))          # sarki | video | referans
    size: Mapped[int] = mapped_column(BigInteger)
    received: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(20), default="yukleniyor")  # yukleniyor | tamam | iptal
    target_id: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Artist(Base):
    """Sanatçı. Şimdilik tek sanatçı (SEFO, id=1); ileride birden çok sanatçı için kayıtlar sanatçıya bağlanır."""

    __tablename__ = "artists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def _artist_fk() -> Mapped[int]:
    return mapped_column(ForeignKey("artists.id"), default=1, server_default="1", index=True)


class Song(Base):
    __tablename__ = "songs"

    artist_id: Mapped[int] = _artist_fk()

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200), index=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    master_path: Mapped[str] = mapped_column(Text)
    master_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    master_size: Mapped[int] = mapped_column(BigInteger)
    working_path: Mapped[str | None] = mapped_column(Text)
    sample_rate: Mapped[int | None] = mapped_column(Integer)
    channels: Mapped[int | None] = mapped_column(Integer)
    duration: Mapped[float | None] = mapped_column(Numeric(10, 3))
    bpm: Mapped[float | None] = mapped_column(Numeric(6, 2))
    musical_key: Mapped[str | None] = mapped_column(String(40))
    analysis: Mapped[dict | None] = mapped_column(Json)       # enerji eğrisi, öneriler, uyarılar, ham tahminler
    # durum: hazirlaniyor | hazir | hata
    status: Mapped[str] = mapped_column(String(20), default="hazirlaniyor")
    # Elle düzeltilen alanlar yeniden analizde ezilmez (ör. ["bpm", "musical_key", "bolumler"])
    corrected: Mapped[list] = mapped_column(Json, default=list)
    insights: Mapped[dict | None] = mapped_column(Json)       # ör. yapay zekânın işaretlediği akılda kalan söz satırları
    is_unreleased: Mapped[bool] = mapped_column(Boolean, default=False)
    external_ai_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SongSection(Base):
    __tablename__ = "song_sections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    song_id: Mapped[int] = mapped_column(ForeignKey("songs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))          # giris | kita | nakarat | kopru | cikis | bolum
    start: Mapped[float] = mapped_column(Numeric(10, 3))
    end: Mapped[float] = mapped_column(Numeric(10, 3))
    energy: Mapped[float | None] = mapped_column(Numeric(5, 3))
    source: Mapped[str] = mapped_column(String(10), default="yz")   # yz | elle


class Lyrics(Base):
    """Resmi sözler (şarkı başına bir kez girilir). Zamanlamalar LyricsSync tablosunda."""

    __tablename__ = "lyrics"

    song_id: Mapped[int] = mapped_column(ForeignKey("songs.id", ondelete="CASCADE"), primary_key=True)
    text: Mapped[str] = mapped_column(Text, default="")
    language: Mapped[str] = mapped_column(String(10), default="tr")
    updated_by: Mapped[str | None] = mapped_column(String(120))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class LyricsSync(Base):
    """Sözlerin şarkıdaki zamanlaması (satır ve kelime düzeyinde).

    lines: etkin zamanlama (videolarda kullanılan). ai_lines: son otomatik sonuç.
    Elle düzeltme yapıldıysa (source="elle") yeni otomatik sonuç etkin zamanlamanın üzerine yazılmaz.
    text_sha256: zamanlamanın hangi söz metni için yapıldığı; sözler değişirse senkron "eski" sayılır.
    """

    __tablename__ = "lyrics_sync"

    song_id: Mapped[int] = mapped_column(ForeignKey("songs.id", ondelete="CASCADE"), primary_key=True)
    text_sha256: Mapped[str] = mapped_column(String(64))
    lines: Mapped[list] = mapped_column(Json, default=list)
    source: Mapped[str] = mapped_column(String(10))  # yz | elle
    ai_lines: Mapped[list | None] = mapped_column(Json)
    ai_text_sha256: Mapped[str | None] = mapped_column(String(64))
    match_ratio: Mapped[float | None] = mapped_column(Float)
    model: Mapped[str | None] = mapped_column(String(60))
    updated_by: Mapped[str | None] = mapped_column(String(120))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DriveFolder(Base):
    """İzlenen Google Drive klasörleri (salt-okunur)."""

    __tablename__ = "drive_folders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    folder_id: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(300))
    added_by: Mapped[str | None] = mapped_column(String(120))
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_scan_result: Mapped[dict | None] = mapped_column(Json)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MediaFile(Base):
    """Konser videosu ve diğer görsel kaynaklar. Orijinal asla değiştirilmez; analiz hafif kopya (proxy) üzerinde yapılır."""

    __tablename__ = "media_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(20), default="yukleme")     # yukleme | drive
    source_ref: Mapped[str | None] = mapped_column(String(200), index=True)  # Drive dosya kimliği
    drive_md5: Mapped[str | None] = mapped_column(String(32), index=True)   # Drive'ın verdiği özet (indirmeden kopya tespiti)
    drive_path: Mapped[str | None] = mapped_column(Text)                    # Drive'daki klasör yolu (ör. "2024/İzmir")
    original_filename: Mapped[str] = mapped_column(String(255))
    original_path: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(String(64), unique=True)  # Drive'da henüz indirilmemişse boş
    size: Mapped[int] = mapped_column(BigInteger)
    duration: Mapped[float | None] = mapped_column(Numeric(10, 3))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[float | None] = mapped_column(Numeric(7, 3))
    video_codec: Mapped[str | None] = mapped_column(String(40))
    has_audio: Mapped[bool | None] = mapped_column(Boolean)
    orientation: Mapped[str | None] = mapped_column(String(10))             # dikey | yatay | kare
    proxy_path: Mapped[str | None] = mapped_column(Text)
    thumb_path: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="hazirlaniyor")  # listede | hazirlaniyor | hazir | hata | kopya
    # Konser bilgisi (elle girilir; sonraki adımlarda otomatik önerilecek)
    city: Mapped[str | None] = mapped_column(String(120))
    venue: Mapped[str | None] = mapped_column(String(200))
    concert_date: Mapped[str | None] = mapped_column(String(10))            # YYYY-AA-GG
    song_id: Mapped[int | None] = mapped_column(ForeignKey("songs.id", ondelete="SET NULL"), index=True)
    song_source: Mapped[str | None] = mapped_column(String(10))             # yz | elle
    song_confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))
    notes: Mapped[str | None] = mapped_column(Text)
    probe: Mapped[dict | None] = mapped_column(Json)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # kesitleri çıkarıldı ("kullanıldı")
    video_type: Mapped[str | None] = mapped_column(String(20))              # tek_sarki | seyirci | inme | uzun_kayit | diger
    video_type_source: Mapped[str | None] = mapped_column(String(10))       # oto | elle
    video_type_info: Mapped[dict | None] = mapped_column(Json)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Clip(Base):
    """Konser videosundan çıkarılan kısa video (Yol 1). Kendi sesiyle, sözsüz.

    status: hazirlaniyor | hazir (onay bekliyor) | onaylandi | reddedildi | hata
    """

    __tablename__ = "clips"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    media_id: Mapped[int] = mapped_column(ForeignKey("media_files.id", ondelete="CASCADE"), index=True)
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    score: Mapped[float | None] = mapped_column(Float)
    reasons: Mapped[list | None] = mapped_column(Json)
    status: Mapped[str] = mapped_column(String(20), default="hazirlaniyor", index=True)
    output_path: Mapped[str | None] = mapped_column(Text)
    thumb_path: Mapped[str | None] = mapped_column(Text)
    output_info: Mapped[dict | None] = mapped_column(Json)
    category: Mapped[str | None] = mapped_column(String(20))                # PERFORMANCE | CROWD | SHOW | EMOTIONAL | INTERACTION | VIRAL
    category_info: Mapped[dict | None] = mapped_column(Json)                # puanlar, neden, kaynak (oto/elle/gorsel)
    frame: Mapped[dict | None] = mapped_column(Json)                        # dikey kadraj planı
    vision: Mapped[dict | None] = mapped_column(Json)                       # isteğe bağlı görsel puan
    decision_note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(120))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SongVideo(Base):
    """Şarkı videosu (Yol 2): şarkı kesiti + telifsiz hazır görüntüler + senkron sözler.

    status: taslak | fikir_hazirlaniyor | fikir_hazir | uretiliyor | hazir (onay bekliyor) | onaylandi | reddedildi | hata
    """

    __tablename__ = "song_videos"

    artist_id: Mapped[int] = _artist_fk()

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    song_id: Mapped[int] = mapped_column(ForeignKey("songs.id", ondelete="CASCADE"), index=True)
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(24), default="taslak", index=True)
    ideas: Mapped[list | None] = mapped_column(Json)          # Claude'un önerdiği fikirler
    chat: Mapped[list] = mapped_column(Json, default=list)     # [{rol: kullanici|claude, metin, zaman}]
    concept: Mapped[dict | None] = mapped_column(Json)         # seçilen (ve elle düzeltilebilen) fikir
    style_preset_id: Mapped[int | None] = mapped_column(ForeignKey("style_presets.id", ondelete="SET NULL"))
    footage: Mapped[list | None] = mapped_column(Json)         # kullanılan telifsiz videolar (kaynak, kişi, bağlantı)
    output_path: Mapped[str | None] = mapped_column(Text)
    thumb_path: Mapped[str | None] = mapped_column(Text)
    output_info: Mapped[dict | None] = mapped_column(Json)
    error: Mapped[str | None] = mapped_column(Text)
    decision_note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(120))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # v2: içerik türü (lyrics | ai_uretim), türe özel ayarlar, seçili fikirler (sıra numaraları), kayıtlı kesit
    content_type: Mapped[str] = mapped_column(String(20), default="lyrics", server_default="lyrics")
    settings: Mapped[dict | None] = mapped_column(Json)
    selected: Mapped[list | None] = mapped_column(Json)
    segment_id: Mapped[int | None] = mapped_column(ForeignKey("song_segments.id", ondelete="SET NULL"))
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SongSegment(Base):
    """Şarkıdan kaydedilmiş kesit (dalga editöründe elle ya da öneriden). Aynı şarkıdan istenildiği kadar olabilir."""

    __tablename__ = "song_segments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    song_id: Mapped[int] = mapped_column(ForeignKey("songs.id", ondelete="CASCADE"), index=True)
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(24), default="elle")   # elle | nakarat | kita_basi | giris | ...
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProductionBatch(Base):
    """Tek seferde başlatılan üretim partisi (bir projenin seçili fikirleri × adetler)."""

    __tablename__ = "production_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    artist_id: Mapped[int] = _artist_fk()
    project_id: Mapped[int | None] = mapped_column(ForeignKey("song_videos.id", ondelete="SET NULL"), index=True)
    song_id: Mapped[int] = mapped_column(ForeignKey("songs.id", ondelete="CASCADE"), index=True)
    request_key: Mapped[str | None] = mapped_column(String(64), unique=True)   # aynı istek iki kez parti açmasın
    kind: Mapped[str] = mapped_column(String(16), default="uretim")             # uretim | varyasyon
    content_type: Mapped[str] = mapped_column(String(20), default="lyrics")
    engine: Mapped[str] = mapped_column(String(20), default="telifsiz")
    requested: Mapped[dict | None] = mapped_column(Json)    # {"<fikir sırası>": adet}
    total: Mapped[int] = mapped_column(Integer, default=0)
    start: Mapped[float] = mapped_column(Float, default=0.0)
    end: Mapped[float] = mapped_column(Float, default=0.0)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class ProductionItem(Base):
    """Üretilen tek bir video (bir fikir × bir üretim aracı). Toplu üretimin ve Onay Merkezi'nin birimi.

    status: sirada | uretiliyor | hazir (onay bekliyor) | onaylandi | reddedildi | elendi (kalite kontrolden kaldı) | hata | iptal
    """

    __tablename__ = "production_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    artist_id: Mapped[int] = _artist_fk()
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("production_batches.id", ondelete="SET NULL"), index=True)
    plan: Mapped[dict | None] = mapped_column(Json)       # çeşitlilik planı: renk, efekt, hareket, stil
    qc: Mapped[dict | None] = mapped_column(Json)         # otomatik kalite kontrol sonucu
    regen_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")   # kalite kontrol sonrası yeniden üretim sayısı
    decision_reasons: Mapped[list | None] = mapped_column(Json)   # red/onay nedenleri (hazır listeden)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("song_videos.id", ondelete="SET NULL"), index=True)
    song_id: Mapped[int] = mapped_column(ForeignKey("songs.id", ondelete="CASCADE"), index=True)
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    content_type: Mapped[str] = mapped_column(String(20), default="lyrics")
    engine: Mapped[str] = mapped_column(String(20), default="telifsiz")     # telifsiz | runway | free_ai
    model: Mapped[str | None] = mapped_column(String(80))
    idea_index: Mapped[int | None] = mapped_column(Integer)
    idea: Mapped[dict] = mapped_column(Json)              # üretim anındaki fikrin kopyası
    settings: Mapped[dict | None] = mapped_column(Json)   # üretim anındaki ayarların kopyası
    status: Mapped[str] = mapped_column(String(16), default="sirada", index=True)
    footage: Mapped[list | None] = mapped_column(Json)
    output_path: Mapped[str | None] = mapped_column(Text)
    thumb_path: Mapped[str | None] = mapped_column(Text)
    output_info: Mapped[dict | None] = mapped_column(Json)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    # Yapay zekâ motoru (Runway) kayıtları: {"tahmin_usd", "harcanan_usd", "gorevler": [...]}. Görev numarası oluşturulur
    # oluşturulmaz buraya yazılır; işçi yeniden başlasa da aynı görev tekrar (ikinci kez ücret ödenerek) başlatılmaz.
    ai: Mapped[dict | None] = mapped_column(Json)
    error: Mapped[str | None] = mapped_column(Text)
    decision_note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(120))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    legacy_video_id: Mapped[int | None] = mapped_column(Integer, unique=True)   # eski (v1) videodan taşındıysa
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ViralFormat(Base):
    """Viral video formatı (Viral Radar). Kaynak: hazir (başlangıç listesi) | kullanici | claude."""

    __tablename__ = "viral_formats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    hook: Mapped[str] = mapped_column(Text, default="")        # kanca kalıbı (ilk 1–2 saniye)
    visuals: Mapped[str] = mapped_column(Text, default="")     # görüntü dili
    why: Mapped[str] = mapped_column(Text, default="")         # neden tutuyor
    source_url: Mapped[str | None] = mapped_column(Text)
    user_note: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(20), default="kullanici")
    status: Mapped[str] = mapped_column(String(20), default="hazir")   # hazirlaniyor | hazir | hata
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Publication(Base):
    """Sosyal medyaya gönderim (Yayın Merkezi). Yalnızca kişi "Gönder"e basınca oluşur; otomatik gönderim yoktur.

    kind: kesit | uretim · platform: instagram | tiktok · mode: deneme | normal (Instagram), taslak (TikTok)
    status: sirada | gonderiliyor | gonderildi | hata
    """

    __tablename__ = "publications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))
    ref_id: Mapped[int] = mapped_column(Integer, index=True)
    platform: Mapped[str] = mapped_column(String(12), index=True)
    mode: Mapped[str] = mapped_column(String(12))
    caption: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="sirada", index=True)
    container_id: Mapped[str | None] = mapped_column(String(120))     # Instagram kapsayıcı / TikTok publish_id
    remote_id: Mapped[str | None] = mapped_column(String(120))        # yayınlanan gönderinin kimliği
    permalink: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    file_token: Mapped[str | None] = mapped_column(String(80), index=True)   # Instagram'ın videoyu okuması için geçici bağlantı
    file_token_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    job_id: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
