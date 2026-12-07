import logging
import time

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from . import access, models  # noqa: F401 — tabloların kaydı için
from .db import Base, engine, session_scope
from .settings_store import seed_defaults

log = logging.getLogger("sefo")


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
    with session_scope() as s:
        s.execute(text("SELECT pg_advisory_xact_lock(424243)"))
        seed_defaults(s)
        if not access.has_code(s):
            code = access.rotate_code(s)
            log.warning("İLK KURULUM — gizli giriş bağlantısı (bir kez gösterilir): %s", access.link_for(code))
