"""Maliyet kaydı ve bütçe koruması.

Her ücretli işlemden ÖNCE `ensure_budget` çağrılır; limit dolmuşsa işlem başlamaz.
Her ücretli işlemden SONRA `record` ile gerçek tutar kaydedilir.
"""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import settings_store
from .models import CostEntry


class BudgetExceeded(Exception):
    pass


def _start_of_day() -> datetime:
    n = datetime.now(timezone.utc)
    return n.replace(hour=0, minute=0, second=0, microsecond=0)


def _start_of_month() -> datetime:
    return _start_of_day().replace(day=1)


def spent_since(s: Session, since: datetime) -> Decimal:
    return s.scalar(select(func.coalesce(func.sum(CostEntry.amount_usd), 0)).where(CostEntry.created_at >= since)) or Decimal(0)


def summary(s: Session) -> dict:
    b = settings_store.get_section(s, "butce")
    return {
        "bugun_usd": float(spent_since(s, _start_of_day())),
        "bu_ay_usd": float(spent_since(s, _start_of_month())),
        "gunluk_limit_usd": float(b.get("gunluk_limit_usd", 0)),
        "aylik_limit_usd": float(b.get("aylik_limit_usd", 0)),
        "limit_dolunca_durdur": bool(b.get("limit_dolunca_durdur", True)),
    }


def ensure_budget(s: Session, estimated_usd: float = 0.0) -> None:
    sm = summary(s)
    if not sm["limit_dolunca_durdur"]:
        return
    if sm["bugun_usd"] + estimated_usd > sm["gunluk_limit_usd"]:
        raise BudgetExceeded(f"Günlük bütçe limiti ({sm['gunluk_limit_usd']} $) aşılacağı için işlem başlatılmadı.")
    if sm["bu_ay_usd"] + estimated_usd > sm["aylik_limit_usd"]:
        raise BudgetExceeded(f"Aylık bütçe limiti ({sm['aylik_limit_usd']} $) aşılacağı için işlem başlatılmadı.")


def record(s: Session, *, provider: str, operation: str, amount_usd: float | Decimal,
           units: dict | None = None, job_id: int | None = None) -> CostEntry:
    e = CostEntry(provider=provider, operation=operation, amount_usd=Decimal(str(amount_usd)),
                  units=units or {}, job_id=job_id)
    s.add(e)
    s.flush()
    return e
