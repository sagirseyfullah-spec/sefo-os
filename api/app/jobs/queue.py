"""PostgreSQL üzerinde kalıcı iş kuyruğu.

- İşler veritabanında durur; sunucu yeniden başlasa da kaybolmaz.
- Birden çok işçi aynı işi alamaz (FOR UPDATE SKIP LOCKED).
- Hata olursa iş, ayarlardaki bekleme süresiyle (her denemede katlanarak) tekrar kuyruğa girer.
- Yanıt vermeyen (kalp atışı kesilen) işler yeniden kuyruğa alınır.
- Adil sıra: toplu üretimde her videonun işi partideki sırasını taşır (payload "adil_sira"); böylece aynı anda
  sıraya giren birden çok partinin videoları sırayla (1. partinin 1.si, 2. partinin 1.si, …) üretilir.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from .. import settings_store
from ..models import Job

ACTIVE = ("queued", "running")


def now() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(s: Session, type_: str, payload: dict | None = None, *, priority: int = 100,
            created_by: str | None = None, max_attempts: int | None = None, delay_seconds: float = 0) -> Job:
    if max_attempts is None:
        max_attempts = int(settings_store.get(s, "kuyruk.azami_deneme", 3))
    job = Job(type=type_, payload=payload or {}, priority=priority, max_attempts=max_attempts,
              created_by=created_by, status="queued", run_after=now() + timedelta(seconds=max(0.0, delay_seconds)))
    s.add(job)
    s.flush()
    return job


def claim_next(s: Session, types: list[str] | None = None, exclude: list[str] | None = None) -> Job | None:
    """Sıradaki uygun işi 'running' yapar ve döndürür. types verilirse yalnız o türlerden alır, exclude'dakileri almaz.
    Çağıran işlem hemen commit etmelidir."""
    row = s.execute(text(
        """
        UPDATE jobs SET status='running', attempts=attempts+1, started_at=now(), heartbeat_at=now(),
                        error=NULL, message=NULL
        WHERE id = (
            SELECT id FROM jobs
            WHERE status='queued' AND run_after <= now()
              AND (CAST(:types AS text[]) IS NULL OR type = ANY(CAST(:types AS text[])))
              AND (CAST(:exclude AS text[]) IS NULL OR NOT (type = ANY(CAST(:exclude AS text[]))))
            ORDER BY priority, COALESCE((payload->>'adil_sira')::int, 0), id
            FOR UPDATE SKIP LOCKED
            LIMIT 1
        )
        RETURNING id
        """
    ), {"types": types, "exclude": exclude or None}).first()
    return s.get(Job, row[0]) if row else None


def heartbeat(s: Session, job_id: int, progress: float | None = None, message: str | None = None) -> bool:
    """Kalp atışı gönderir; iptal istenmişse True döner."""
    values: dict = {"heartbeat_at": now()}
    if progress is not None:
        values["progress"] = max(0, min(100, progress))
    if message is not None:
        values["message"] = message
    s.execute(update(Job).where(Job.id == job_id).values(**values))
    return bool(s.scalar(select(Job.cancel_requested).where(Job.id == job_id)))


def mark_succeeded(s: Session, job: Job, result: dict | None) -> None:
    job.status = "succeeded"
    job.progress = 100
    job.message = "Tamamlandı"
    job.result = result
    job.finished_at = now()


def mark_cancelled(s: Session, job: Job) -> None:
    job.status = "cancelled"
    job.finished_at = now()
    job.message = "İptal edildi"


def mark_failed(s: Session, job: Job, error: str, *, retryable: bool = True) -> None:
    """Deneme hakkı varsa tekrar kuyruğa alır, yoksa 'failed' yapar."""
    job.error = error[:4000]
    if retryable and job.attempts < job.max_attempts and not job.cancel_requested:
        base = int(settings_store.get(s, "kuyruk.bekleme_saniye", 30))
        delay = base * (2 ** max(0, job.attempts - 1))
        job.status = "queued"
        job.run_after = now() + timedelta(seconds=delay)
        job.message = f"Hata oluştu, {delay} sn sonra tekrar denenecek ({job.attempts}/{job.max_attempts})"
    else:
        job.status = "failed"
        job.finished_at = now()
        job.message = "Başarısız"


def recover_stale(s: Session) -> int:
    """Kalp atışı zaman aşımına uğramış 'running' işleri yeniden kuyruğa alır (ör. sunucu çöktüyse)."""
    timeout = int(settings_store.get(s, "kuyruk.kalp_atisi_zaman_asimi_saniye", 120))
    cutoff = now() - timedelta(seconds=timeout)
    stale = s.scalars(select(Job).where(Job.status == "running", Job.heartbeat_at < cutoff).with_for_update(skip_locked=True)).all()
    for job in stale:
        if job.cancel_requested:
            mark_cancelled(s, job)
        else:
            mark_failed(s, job, "İş yanıt vermeyi bıraktı (sunucu yeniden başlamış olabilir).")
    return len(stale)


def request_cancel(s: Session, job: Job) -> None:
    if job.status == "queued":
        job.cancel_requested = True
        mark_cancelled(s, job)
    elif job.status == "running":
        job.cancel_requested = True
        job.message = "İptal isteniyor…"


def retry(s: Session, job: Job) -> None:
    """Başarısız ya da iptal edilmiş bir işi baştan, tam deneme hakkıyla kuyruğa alır."""
    job.status = "queued"
    job.attempts = 0
    job.cancel_requested = False
    job.error = None
    job.message = "Elle tekrar kuyruğa alındı"
    job.progress = 0
    job.finished_at = None
    job.run_after = now()
