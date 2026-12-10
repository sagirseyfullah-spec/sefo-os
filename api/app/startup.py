import logging
import time

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from . import access, models  # noqa: F401 — tabloların kaydı için
from .db import Base, engine, session_scope
from .settings_store import seed_defaults

log = logging.getLogger("sefo")

# Var olan veritabanlarını güncelleyen, tekrar çalıştırılması zararsız değişiklikler (sırayla).
# Yeni kurulumda tablolar zaten güncel oluşur; bunlar yalnızca eski kurulumlara eksikleri ekler.
MIGRATIONS = [
    "ALTER TABLE media_files ALTER COLUMN sha256 DROP NOT NULL",
    "ALTER TABLE media_files ADD COLUMN IF NOT EXISTS drive_md5 VARCHAR(32)",
    "ALTER TABLE media_files ADD COLUMN IF NOT EXISTS drive_path TEXT",
    "ALTER TABLE media_files ADD COLUMN IF NOT EXISTS used_at TIMESTAMPTZ",
    "CREATE INDEX IF NOT EXISTS ix_media_files_source_ref ON media_files (source_ref)",
    "CREATE INDEX IF NOT EXISTS ix_media_files_drive_md5 ON media_files (drive_md5)",
    # v2 şarkı videoları (içerik türü, ayarlar, çoklu fikir, kayıtlı kesit)
    "ALTER TABLE songs ADD COLUMN IF NOT EXISTS insights JSONB",
    "ALTER TABLE song_videos ADD COLUMN IF NOT EXISTS content_type VARCHAR(20) NOT NULL DEFAULT 'lyrics'",
    "ALTER TABLE song_videos ADD COLUMN IF NOT EXISTS settings JSONB",
    "ALTER TABLE song_videos ADD COLUMN IF NOT EXISTS selected JSONB",
    "ALTER TABLE song_videos ADD COLUMN IF NOT EXISTS segment_id INTEGER REFERENCES song_segments(id) ON DELETE SET NULL",
    # vuruş bazlı eski ayarın yerini ölçü bazlı "varsayilan_gecis" aldı
    "DELETE FROM app_settings WHERE key = 'sarki_videosu.varsayilan_kesme_vurus'",
    # Aşama 2: çok sanatçı altyapısı (şimdilik tek sanatçı: id=1), üretim partileri, plan ve kalite kontrol
    "INSERT INTO artists (id, name) VALUES (1, 'SEFO') ON CONFLICT (id) DO NOTHING",
    "SELECT setval(pg_get_serial_sequence('artists', 'id'), (SELECT MAX(id) FROM artists))",
    "ALTER TABLE songs ADD COLUMN IF NOT EXISTS artist_id INTEGER NOT NULL DEFAULT 1 REFERENCES artists(id)",
    "ALTER TABLE song_videos ADD COLUMN IF NOT EXISTS artist_id INTEGER NOT NULL DEFAULT 1 REFERENCES artists(id)",
    "ALTER TABLE production_items ADD COLUMN IF NOT EXISTS artist_id INTEGER NOT NULL DEFAULT 1 REFERENCES artists(id)",
    "ALTER TABLE production_items ADD COLUMN IF NOT EXISTS batch_id INTEGER REFERENCES production_batches(id) ON DELETE SET NULL",
    "ALTER TABLE production_items ADD COLUMN IF NOT EXISTS plan JSONB",
    "ALTER TABLE production_items ADD COLUMN IF NOT EXISTS qc JSONB",
    "ALTER TABLE production_items ADD COLUMN IF NOT EXISTS regen_count INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE production_items ADD COLUMN IF NOT EXISTS decision_reasons JSONB",
    "CREATE INDEX IF NOT EXISTS ix_songs_artist_id ON songs (artist_id)",
    "CREATE INDEX IF NOT EXISTS ix_song_videos_artist_id ON song_videos (artist_id)",
    "CREATE INDEX IF NOT EXISTS ix_production_items_artist_id ON production_items (artist_id)",
    "CREATE INDEX IF NOT EXISTS ix_production_items_batch_id ON production_items (batch_id)",
    # Aşama 3: yapay zekâ üretim görevleri (Runway görev numaraları, tahmini ve gerçek maliyet)
    "ALTER TABLE production_items ADD COLUMN IF NOT EXISTS ai JSONB",
    # Aşama 4: konser video türü, kesit kategorisi, kadraj, görsel puan
    "ALTER TABLE media_files ADD COLUMN IF NOT EXISTS video_type VARCHAR(20)",
    "ALTER TABLE media_files ADD COLUMN IF NOT EXISTS video_type_source VARCHAR(10)",
    "ALTER TABLE media_files ADD COLUMN IF NOT EXISTS video_type_info JSONB",
    "ALTER TABLE clips ADD COLUMN IF NOT EXISTS category VARCHAR(20)",
    "ALTER TABLE clips ADD COLUMN IF NOT EXISTS category_info JSONB",
    "ALTER TABLE clips ADD COLUMN IF NOT EXISTS frame JSONB",
    "ALTER TABLE clips ADD COLUMN IF NOT EXISTS vision JSONB",
]


def init_db(retries: int = 30) -> None:
    """Veritabanı hazır olana kadar bekler, tabloları oluşturur, varsayılanları yükler."""
    for i in range(retries):
        try:
            with engine.connect() as c:
                c.execute(text("SELECT 1"))
            break
        except OperationalError:
            if i == retries - 1:
                raise
            time.sleep(2)
    with engine.begin() as c:
        # Aynı anda başlayan API ve işçi tabloları iki kez oluşturmaya çalışmasın.
        c.execute(text("SELECT pg_advisory_xact_lock(424242)"))
        Base.metadata.create_all(c)
        for stmt in MIGRATIONS:
            c.execute(text(stmt))
    with session_scope() as s:
        s.execute(text("SELECT pg_advisory_xact_lock(424243)"))
        seed_defaults(s)
        migrate_song_videos_v2(s)
        if not access.has_code(s):
            code = access.rotate_code(s)
            log.warning("İLK KURULUM — gizli giriş bağlantısı (bir kez gösterilir): %s", access.link_for(code))


def migrate_song_videos_v2(s) -> None:
    """Eski (tek fikirli) şarkı videolarının çıktılarını yeni üretim kayıtlarına taşır; dosyalar yerinde kalır.
    Tekrar çalıştırılması zararsızdır (taşınan video bir daha taşınmaz)."""
    from sqlalchemy import select

    from .models import ProductionItem, SongVideo

    done = set(s.scalars(select(ProductionItem.legacy_video_id).where(ProductionItem.legacy_video_id.is_not(None))))
    for v in s.scalars(select(SongVideo).where(SongVideo.output_path.is_not(None))):
        if v.id in done:
            continue
        status = v.status if v.status in ("hazir", "onaylandi", "reddedildi") else "hazir"
        idx = None
        for i, idea in enumerate(v.ideas or []):
            if v.concept and idea.get("baslik") == v.concept.get("baslik"):
                idx = i
        if idx is None and v.concept:   # elle yazılmış fikir: fikir listesine eklenir
            v.ideas = [*(v.ideas or []), v.concept]
            idx = len(v.ideas) - 1
        s.add(ProductionItem(project_id=v.id, song_id=v.song_id, start=v.start, end=v.end, content_type=v.content_type or "lyrics",
                             engine="telifsiz", idea_index=idx, idea=v.concept or {}, settings={"stil_id": v.style_preset_id},
                             status=status, footage=v.footage, output_path=v.output_path, thumb_path=v.thumb_path,
                             output_info=v.output_info, decision_note=v.decision_note, decided_by=v.decided_by,
                             decided_at=v.decided_at, legacy_video_id=v.id, created_by=v.created_by, created_at=v.created_at,
                             finished_at=v.updated_at))
        if idx is not None:
            v.selected = sorted({*(v.selected or []), idx})
    # v2'de proje durumu yalnızca fikir aşamasını gösterir; video durumları üretim kayıtlarındadır.
    for v in s.scalars(select(SongVideo).where(SongVideo.status.in_(("uretiliyor", "hazir", "onaylandi", "reddedildi", "hata")))):
        v.status = "fikir_hazir" if v.ideas else "taslak"
    s.flush()
