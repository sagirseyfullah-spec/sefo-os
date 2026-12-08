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
    "CREATE INDEX IF NOT EXISTS ix_media_files_source_ref ON media_files (source_ref)",
    "CREATE INDEX IF NOT EXISTS ix_media_files_drive_md5 ON media_files (drive_md5)",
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
        if not access.has_code(s):
            code = access.rotate_code(s)
            log.warning("İLK KURULUM — gizli giriş bağlantısı (bir kez gösterilir): %s", access.link_for(code))
