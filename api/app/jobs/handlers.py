"""İş türleri. Her adımda yeni iş türleri (Drive tarama, analiz, render…) buraya eklenecek."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from ..db import session_scope
from . import queue


class Cancelled(Exception):
    pass


class PermanentError(Exception):
    """Tekrar denemenin anlamı olmayan hata (ör. dosya bozuk)."""


@dataclass
class Context:
    job_id: int
    payload: dict

    def progress(self, pct: float, message: str | None = None) -> None:
        """İlerlemeyi kaydeder; iptal istenmişse işi durdurur."""
        with session_scope() as s:
            if queue.heartbeat(s, self.job_id, pct, message):
                raise Cancelled()


Handler = Callable[[Context], dict | None]
HANDLERS: dict[str, Handler] = {}
LABELS: dict[str, str] = {}
# İş tüm denemelerden sonra kesin olarak başarısız olunca çağrılır (ör. şarkının durumunu "hata" yapmak).
ON_FINAL_FAILURE: dict[str, Callable[[dict], None]] = {}


def handler(name: str, label: str, on_final_failure: Callable[[dict], None] | None = None):
    def deco(fn: Handler) -> Handler:
        HANDLERS[name] = fn
        LABELS[name] = label
        if on_final_failure:
            ON_FINAL_FAILURE[name] = on_final_failure
        return fn
    return deco


@handler("sistem_testi", "Sistem testi")
def system_test(ctx: Context) -> dict:
    """Kuyruğun, ilerlemenin, iptalin ve tekrar denemenin gerçekten çalıştığını sınamak için tanı işi.
    payload: {"sure_saniye": 10, "ilk_kac_denemede_hata": 0}
    Hiçbir ücretli servis kullanmaz.
    """
    seconds = max(1, min(600, int(ctx.payload.get("sure_saniye", 10))))
    fail_first = int(ctx.payload.get("ilk_kac_denemede_hata", 0))
    with session_scope() as s:
        attempt = s.get(queue.Job, ctx.job_id).attempts
    for i in range(seconds):
        ctx.progress(100 * i / seconds, f"Sistem testi çalışıyor ({i}/{seconds} sn)")
        time.sleep(1)
    if attempt <= fail_first:
        raise RuntimeError(f"Kasıtlı test hatası (deneme {attempt})")
    return {"deneme": attempt, "sure_saniye": seconds}
