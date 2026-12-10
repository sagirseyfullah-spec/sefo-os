"""Üretim Merkezi (toplu üretim partileri) ve üretim istatistikleri."""

from collections import Counter, defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import settings_store
from ..access import require_access
from ..db import get_session
from ..deps import actor, audit
from ..jobs import queue
from ..models import Job, ProductionBatch, ProductionItem, Song, SongVideo
from ..songvideo import concepts, project
from ..songvideo import engines
from .song_videos import DONE, ENGINES, _item_out, _job, cancel_production, retry_runway

router = APIRouter(prefix="/api", dependencies=[Depends(require_access)])
ACTIVE_ITEM = ("sirada", "uretiliyor")


def _counts(s: Session, batch_ids: list[int]) -> dict[int, Counter]:
    out: dict[int, Counter] = defaultdict(Counter)
    if batch_ids:
        for bid, st, n in s.execute(select(ProductionItem.batch_id, ProductionItem.status, func.count())
                                    .where(ProductionItem.batch_id.in_(batch_ids))
                                    .group_by(ProductionItem.batch_id, ProductionItem.status)):
            out[bid][st] = n
    return out


def _money(s: Session, batches: list[ProductionBatch]) -> dict[int, dict]:
    """Parti başına gerçekleşen harcama ve (sırada/üretimdeki Runway videoları için) ayrılan tutar."""
    ids = [b.id for b in batches]
    spent = dict(s.execute(select(ProductionItem.batch_id, func.coalesce(func.sum(ProductionItem.cost_usd), 0))
                           .where(ProductionItem.batch_id.in_(ids)).group_by(ProductionItem.batch_id)).all()) if ids else {}
    return {b.id: {"harcanan_usd": round(float(spent.get(b.id, 0) or 0), 4),
                   "ayrilan_usd": engines.reserved(s, batch_id=b.id) if b.engine in ("runway", "karma") else 0.0}
            for b in batches}


def _batch_out(b: ProductionBatch, c: Counter, song: str | None, ideas: list[dict] | None, money: dict | None = None) -> dict:
    done = sum(c[x] for x in DONE)
    active = c["sirada"] + c["uretiliyor"]
    finished = done + c["elendi"] + c["hata"] + c["iptal"]
    if active:
        state = "calisiyor"
    elif b.total and c["iptal"] == b.total:
        state = "iptal"
    else:
        state = "bitti"
    names = {}
    for k in (b.requested or {}):
        i = int(k) if str(k).lstrip("-").isdigit() else None
        names[k] = (ideas[i].get("baslik") if ideas and i is not None and i < len(ideas) else None) or f"Fikir {int(k) + 1}"
    return {
        "id": b.id, "tur": b.kind, "proje_id": b.project_id, "sarki_id": b.song_id, "sarki": song,
        "icerik_turu": b.content_type, "icerik_turu_adi": project.CONTENT_TYPES.get(b.content_type, {}).get("ad", b.content_type),
        "arac": b.engine, "arac_adi": ENGINES.get(b.engine, b.engine), "baslangic": b.start, "bitis": b.end,
        "istenen": b.total, "istenen_fikirler": [{"fikir": names[k], "adet": v} for k, v in (b.requested or {}).items()],
        "durumlar": dict(c), "hazir_olan": done, "biten": finished, "aktif": active, "durum": state,
        "olusturan": b.created_by, "olusturma": b.created_at.isoformat() if b.created_at else None,
        "maliyet": money or {"harcanan_usd": 0.0, "ayrilan_usd": 0.0},
    }


@router.get("/uretim-partileri")
def list_batches(limit: int = 30, sarki_id: int | None = None, s: Session = Depends(get_session, scope="function")) -> dict:
    q = select(ProductionBatch, Song.title).join(Song, Song.id == ProductionBatch.song_id)
    if sarki_id:
        q = q.where(ProductionBatch.song_id == sarki_id)
    rows = s.execute(q.order_by(ProductionBatch.id.desc()).limit(max(1, min(200, limit)))).all()
    counts = _counts(s, [b.id for b, _ in rows])
    projects = {v.id: v for v in s.scalars(select(SongVideo).where(SongVideo.id.in_({b.project_id for b, _ in rows if b.project_id})))}
    ideas = {pid: [concepts.normalize_idea(x) for x in (v.ideas or [])] for pid, v in projects.items()}
    totals = dict(s.execute(select(ProductionItem.status, func.count()).where(ProductionItem.status.in_(ACTIVE_ITEM))
                            .group_by(ProductionItem.status)).all())
    running = s.scalar(select(Job).where(Job.type == "uretim_ogesi", Job.status == "running").order_by(Job.started_at).limit(1))
    money = _money(s, [b for b, _ in rows])
    return {"partiler": [_batch_out(b, counts[b.id], title, ideas.get(b.project_id), money[b.id]) for b, title in rows],
            "runway_butce": engines.budget(s),
            "kuyruk": {"sirada": totals.get("sirada", 0), "uretiliyor": totals.get("uretiliyor", 0),
                       "su_an": {"uretim_id": (running.payload or {}).get("item_id"), "ilerleme": float(running.progress or 0),
                                 "mesaj": running.message} if running else None,
                       "bekleyen_baska_is": s.scalar(select(func.count()).select_from(Job).where(
                           Job.status.in_(queue.ACTIVE), Job.type != "uretim_ogesi")) or 0}}


def _batch(s: Session, bid: int) -> ProductionBatch:
    b = s.get(ProductionBatch, bid)
    if b is None:
        raise HTTPException(404, "Üretim partisi bulunamadı")
    return b


@router.get("/uretim-partileri/{bid}")
def get_batch(bid: int, s: Session = Depends(get_session, scope="function")) -> dict:
    b = _batch(s, bid)
    song = s.get(Song, b.song_id)
    v = s.get(SongVideo, b.project_id) if b.project_id else None
    ideas = [concepts.normalize_idea(x) for x in (v.ideas or [])] if v else None
    items = s.scalars(select(ProductionItem).where(ProductionItem.batch_id == bid).order_by(ProductionItem.id)).all()
    d = _batch_out(b, _counts(s, [bid])[bid], song.title if song else None, ideas, _money(s, [b])[b.id])
    d["uretimler"] = [_item_out(it, song.title if song else None,
                                _job(s, "uretim_ogesi", "item_id", it.id) if it.status in ACTIVE_ITEM else None) for it in items]
    return d


@router.post("/uretim-partileri/{bid}/iptal")
def cancel_batch(bid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Partideki sırada bekleyen ve üretilmekte olan tüm videoları iptal eder. Bitmiş videolara dokunmaz."""
    _batch(s, bid)
    n = 0
    for it in s.scalars(select(ProductionItem).where(ProductionItem.batch_id == bid, ProductionItem.status.in_(ACTIVE_ITEM))):
        cancel_production(s, it)
        n += 1
    audit(s, request, "parti_iptal", {"parti_id": bid, "adet": n})
    return {"iptal_edilen": n}


@router.post("/uretim-partileri/{bid}/hatalilari-tekrar")
def retry_failed(bid: int, request: Request, onay_usd: float | None = None, s: Session = Depends(get_session, scope="function")) -> dict:
    """Partide hata veren videoları yeniden sıraya alır. Runway videolarında yalnızca eksik sahneler yeniden üretilir;
    ek tutar varsa önce onay istenir (onay_usd)."""
    _batch(s, bid)
    n = 0
    items = list(s.scalars(select(ProductionItem).where(ProductionItem.batch_id == bid, ProductionItem.status == "hata")))
    rw = [it for it in items if it.engine == "runway"]
    if rw:
        cfg = engines.runway_cfg(s)
        total = round(sum(engines.resume_cost(it, cfg)[1] for it in rw), 4)
        if total > 0 and (onay_usd is None or total > onay_usd + 0.005):
            raise HTTPException(409, f"Hatalı Runway videolarını yeniden denemek yaklaşık {total:.2f} $ tutacak; onaylayın")
        left = onay_usd
        for it in rw:
            left = (left or 0) - retry_runway(s, it, left)
            it.status = "sirada"   # ayrılan tutar bir sonraki videonun kontrolünde hesaba girsin
            s.flush()
    for it in items:
        it.status, it.error, it.started_at, it.finished_at = "sirada", None, None, None
        queue.enqueue(s, "uretim_ogesi", {"item_id": it.id, "parti_id": bid, "adil_sira": n}, created_by=actor(request))
        n += 1
    audit(s, request, "parti_tekrar", {"parti_id": bid, "adet": n})
    return {"tekrar": n}


# ---- İstatistik ----

def _rate(c: Counter) -> dict:
    decided = c["onaylandi"] + c["reddedildi"]
    return {"toplam": sum(c.values()), "onay": c["onaylandi"], "red": c["reddedildi"], "elenen": c["elendi"],
            "onay_orani": round(c["onaylandi"] / decided, 3) if decided else None}


@router.get("/istatistik/uretim")
def production_stats(sarki_id: int | None = None, s: Session = Depends(get_session, scope="function")) -> dict:
    """Üretim ve onay istatistikleri. Yalnızca gerçek kayıtlardan hesaplanır (yayın performansı burada yok)."""
    q = select(ProductionItem, Song.title).join(Song, Song.id == ProductionItem.song_id)
    if sarki_id:
        q = q.where(ProductionItem.song_id == sarki_id)
    rows = s.execute(q).all()
    status = Counter(it.status for it, _ in rows)
    dims: dict[str, dict[str, Counter]] = {k: defaultdict(Counter) for k in
                                           ("renk", "efekt", "hareket", "stil", "icerik_turu", "gecis", "arac", "fikir", "sarki")}
    reasons, qc_codes = Counter(), Counter()
    durations, cost = [], 0.0
    for it, title in rows:
        plan, info = it.plan or {}, it.output_info or {}
        st = it.status
        vals = {"renk": plan.get("renk") or info.get("renk"), "efekt": plan.get("efekt") or info.get("efekt"),
                "hareket": plan.get("hareket") or info.get("hareket"), "stil": plan.get("stil") or info.get("stil"),
                "icerik_turu": project.CONTENT_TYPES.get(it.content_type, {}).get("ad", it.content_type),
                "gecis": ("Değişmiyor" if info.get("olcu_basi") == 0 else f"{info['olcu_basi']} ölçüde bir") if "olcu_basi" in info else None,
                "arac": ENGINES.get(it.engine, it.engine), "fikir": (it.idea or {}).get("baslik"), "sarki": title}
        for k, v in vals.items():
            if v:
                dims[k][v][st] += 1
        if st == "reddedildi":
            reasons.update(it.decision_reasons or [])
        for h in [*((it.qc or {}).get("gecmis") or []), *([it.qc] if st == "elendi" and it.qc else [])]:
            qc_codes.update({p["kod"] for p in h.get("sorunlar") or [] if p.get("seviye") == "hata"})
        if it.started_at and it.finished_at and st in (*DONE, "elendi"):
            durations.append((it.finished_at - it.started_at).total_seconds())
        cost += float(it.cost_usd or 0)
    decided = status["onaylandi"] + status["reddedildi"]
    produced = sum(status[x] for x in (*DONE, "elendi"))
    order = lambda d: sorted(({"deger": k, **_rate(c)} for k, c in d.items()), key=lambda x: (-(x["onay"]), -x["toplam"]))  # noqa: E731
    return {
        "durumlar": dict(status), "uretilen": produced, "karar_verilen": decided,
        "onay_orani": round(status["onaylandi"] / decided, 3) if decided else None,
        "elenme_orani": round(status["elendi"] / produced, 3) if produced else None,
        "ortalama_uretim_saniye": round(sum(durations) / len(durations)) if durations else None,
        "toplam_maliyet_usd": round(cost, 2),
        "kullanilabilir_video_basina_usd": round(cost / status["onaylandi"], 2) if status["onaylandi"] else None,
        "kirilimlar": {k: order(v) for k, v in dims.items()},
        "red_nedenleri": [{"neden": k, "adet": n} for k, n in reasons.most_common()],
        "elenme_nedenleri": [{"kod": k, "adet": n} for k, n in qc_codes.most_common()],
        "red_nedeni_secenekleri": settings_store.get(s, "onay.red_nedenleri", []),
    }


@router.get("/onay/red-nedenleri")
def reject_reasons(s: Session = Depends(get_session, scope="function")) -> dict:
    return {"nedenler": settings_store.get(s, "onay.red_nedenleri", [])}
