"""İşçi: kuyruktan iş alır, çalıştırır, sonucu kaydeder. `python -m app.jobs.worker` ile başlar."""

import logging
import os
import signal
import threading
import traceback

from ..costs import BudgetExceeded
from ..db import session_scope
from ..models import Job
from .. import settings_store
from . import queue
from . import registry  # noqa: F401 — iş türlerini kaydeder
from .handlers import HANDLERS, ON_FINAL_FAILURE, Cancelled, Context, PermanentError

log = logging.getLogger("sefo.worker")
_stop = threading.Event()


def _heartbeat_loop(job_id: int, done: threading.Event) -> None:
    """İş uzun bir adımda (ör. render) takılı kalsa bile kalp atışı sürer."""
    while not done.wait(20):
        try:
            with session_scope() as s:
                queue.heartbeat(s, job_id)
        except Exception:  # noqa: BLE001
            log.exception("Kalp atışı gönderilemedi")


def _env_list(name: str) -> list[str] | None:
    raw = os.environ.get(name, "").strip()
    return [x.strip() for x in raw.split(",") if x.strip()] or None


def _drive_gate(s, types: list[str] | None, exclude: list[str] | None) -> list[str] | None:
    """Toplu Drive alımında: kesilmeyi bekleyen video sayısı sınıra ulaştıysa yeni video alınmaz (disk ve sıra şişmesin).
    Kesildikçe yenileri alınır."""
    if types is not None and "drive_hazirla" not in types:
        return exclude
    if exclude and "drive_hazirla" in exclude:
        return exclude
    from sqlalchemy import func, select
    limit = int(settings_store.get(s, "drive.toplu_alim_siniri", 30) or 0)
    if limit <= 0:
        return exclude
    waiting = s.scalar(select(func.count(Job.id)).where(Job.type == "kesit_cikar", Job.status.in_(queue.ACTIVE)))
    return [*(exclude or []), "drive_hazirla"] if waiting >= limit else exclude


def _only_types() -> list[str] | None:
    """WORKER_ISLER (virgülle) verilirse bu işçi yalnız o türleri alır (ör. hızlı yapay zekâ işleri).
    Ana işçi her türü alır; hafif işçi kapalıysa da işler yine yapılır."""
    raw = os.environ.get("WORKER_ISLER", "").strip()
    return [x.strip() for x in raw.split(",") if x.strip()] or None


def run_one(types: list[str] | None = None, exclude: list[str] | None = None) -> bool:
    """Bir iş çalıştırır. İş yoksa False döner."""
    with session_scope() as s:
        queue.recover_stale(s)
    with session_scope() as s:
        job = queue.claim_next(s, types, _drive_gate(s, types, exclude))
        if job is None:
            return False
        job_id, type_, payload = job.id, job.type, dict(job.payload or {})

    log.info("İş %s (%s) başladı", job_id, type_)
    done = threading.Event()
    hb = threading.Thread(target=_heartbeat_loop, args=(job_id, done), daemon=True)
    hb.start()
    try:
        fn = HANDLERS.get(type_)
        if fn is None:
            raise PermanentError(f"Bilinmeyen iş türü: {type_}")
        result = fn(Context(job_id=job_id, payload=payload))
        with session_scope() as s:
            queue.mark_succeeded(s, s.get(Job, job_id), result)
        log.info("İş %s tamamlandı", job_id)
    except Cancelled:
        with session_scope() as s:
            queue.mark_cancelled(s, s.get(Job, job_id))
        log.info("İş %s iptal edildi", job_id)
    except (PermanentError, BudgetExceeded) as e:
        with session_scope() as s:
            queue.mark_failed(s, s.get(Job, job_id), str(e), retryable=False)
        log.warning("İş %s kalıcı hata: %s", job_id, e)
        _final_failure_hook(job_id, type_, payload)
    except Exception as e:  # noqa: BLE001
        with session_scope() as s:
            queue.mark_failed(s, s.get(Job, job_id), f"{e}\n\n{traceback.format_exc()}")
        log.exception("İş %s hata verdi", job_id)
        _final_failure_hook(job_id, type_, payload)
    finally:
        done.set()
    return True


def _final_failure_hook(job_id: int, type_: str, payload: dict) -> None:
    hook = ON_FINAL_FAILURE.get(type_)
    if hook is None:
        return
    with session_scope() as s:
        if s.get(Job, job_id).status != "failed":
            return  # tekrar denenecek
    try:
        hook(payload)
    except Exception:  # noqa: BLE001
        log.exception("Başarısızlık sonrası işlem hata verdi")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from ..startup import init_db
    init_db()
    signal.signal(signal.SIGTERM, lambda *_: _stop.set())
    signal.signal(signal.SIGINT, lambda *_: _stop.set())
    types, exclude = _only_types(), _env_list("WORKER_HARIC")
    log.info("İşçi başladı%s", f" (yalnız: {', '.join(types)})" if types else "")
    while not _stop.is_set():
        if types is None:   # zamanlayıcı yalnız ana işçide
            try:
                from .. import drive
                drive.scheduler_tick()
                from .. import publish
                publish.scheduler_tick()
            except Exception:  # noqa: BLE001
                log.exception("Zamanlayıcı hatası")
        try:
            worked = run_one(types, exclude)
        except Exception:  # noqa: BLE001 — veritabanı geçici olarak kapalıysa işçi çökmesin
            log.exception("İşçi döngüsünde hata")
            worked = False
        if not worked:
            with session_scope() as s:
                idle = float(settings_store.get(s, "kuyruk.isci_bekleme_saniye", 2))
            _stop.wait(idle)
    log.info("İşçi durdu")


if __name__ == "__main__":
    main()
