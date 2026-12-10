"""Onay Merkezi — konser kesitleri (Yol 1)."""

from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import concert
from ..access import require_access
from ..db import get_session
from ..deps import actor, audit
from ..jobs import queue
from ..models import Clip, Job, MediaFile

router = APIRouter(prefix="/api", dependencies=[Depends(require_access)])
DECISIONS = {"onayla": "onaylandi", "reddet": "reddedildi", "geri_al": "hazir"}


def _out(c: Clip, m: MediaFile | None) -> dict:
    return {
        "id": c.id, "medya_id": c.media_id, "baslangic": c.start, "bitis": c.end, "sure": round(c.end - c.start, 1),
        "puan": c.score, "nedenler": c.reasons or [], "durum": c.status, "not": c.decision_note,
        "karar_veren": c.decided_by, "karar_tarihi": c.decided_at.isoformat() if c.decided_at else None,
        "boyut": (c.output_info or {}).get("boyut"),
        "kaynak_dosya": m.original_filename if m else None, "sehir": m.city if m else None,
        "tarih_konser": m.concert_date if m else None, "drive_yolu": m.drive_path if m else None,
        "kategori": c.category, "kategori_adi": concert.CATEGORIES.get(c.category or ""),
        "kategori_kaynak": (c.category_info or {}).get("kaynak"), "kategori_neden": (c.category_info or {}).get("neden"),
        "kadraj": (c.frame or {}).get("mod"), "kadraj_neden": (c.frame or {}).get("neden"),
        "gorsel": c.vision,
        "video_turu": m.video_type if m else None, "video_turu_adi": concert.TYPES.get((m.video_type if m else None) or ""),
    }


@router.get("/kesitler")
def list_clips(durum: str | None = "hazir", medya_id: int | None = None, kategori: str | None = None, s: Session = Depends(get_session, scope="function")) -> dict:
    stmt = select(Clip, MediaFile).join(MediaFile, MediaFile.id == Clip.media_id)
    if durum:
        stmt = stmt.where(Clip.status == durum)
    if medya_id:
        stmt = stmt.where(Clip.media_id == medya_id)
    if kategori:
        stmt = stmt.where(Clip.category == kategori)
    rows = s.execute(stmt.order_by(Clip.score.desc().nulls_last(), Clip.id).limit(300)).all()
    counts = dict(s.execute(select(Clip.status, func.count()).group_by(Clip.status)).all())
    return {"sayilar": counts, "ogeler": [_out(c, m) for c, m in rows]}


class DecisionIn(BaseModel):
    karar: str = Field(pattern="^(onayla|reddet|geri_al)$")
    not_: str | None = Field(default=None, alias="not", max_length=1000)


@router.post("/kesitler/{cid}/karar")
def decide(cid: int, body: DecisionIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    c = s.get(Clip, cid)
    if c is None:
        raise HTTPException(404, "Kesit bulunamadı")
    if c.status not in ("hazir", "onaylandi", "reddedildi"):
        raise HTTPException(409, "Kesit henüz hazır değil")
    c.status = DECISIONS[body.karar]
    c.decision_note = body.not_
    c.decided_by, c.decided_at = (actor(request), datetime.now(timezone.utc)) if body.karar != "geri_al" else (None, None)
    audit(s, request, f"kesit_{body.karar}", {"kesit_id": cid, "not": body.not_})
    return {"durum": c.status}


class CategoryIn(BaseModel):
    kategori: str = Field(pattern="^(PERFORMANCE|CROWD|SHOW|EMOTIONAL|INTERACTION|VIRAL)$")


class BatchIn(BaseModel):
    adet: int | None = Field(default=None, ge=1, le=200)


@router.post("/kesitler/parti")
def clip_batch(body: BatchIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Sıradaki en iyi videoları (kullanılmamış) kesime sokar."""
    from .. import clips as clip_mod
    res = clip_mod.start_batch(body.adet, created_by=actor(request) or "Parti")
    audit(s, request, "kesit_partisi", {"secilen": res["secilen"]})
    return res


@router.get("/kesit-turleri")
def clip_types() -> dict:
    return {"video_turleri": concert.TYPES, "kategoriler": concert.CATEGORIES}


@router.post("/kesitler/{cid}/kategori")
def set_category(cid: int, body: CategoryIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    c = s.get(Clip, cid)
    if c is None:
        raise HTTPException(404, "Kesit bulunamadı")
    c.category = body.kategori
    c.category_info = {**(c.category_info or {}), "kategori": body.kategori, "kaynak": "elle", "neden": "Elle seçildi",
                       "tahmini": False}
    audit(s, request, "kesit_kategori", {"kesit_id": cid, "kategori": body.kategori})
    return {"kategori": c.category}


def _file(path: str | None, media_type: str, download_name: str | None = None) -> FileResponse:
    if not path or not Path(path).exists():
        raise HTTPException(404, "Henüz hazır değil")
    return FileResponse(path, media_type=media_type, filename=download_name,
                        headers={"Cache-Control": "private, max-age=3600"})


@router.get("/kesitler/{cid}/video")
def clip_video(cid: int, indir: bool = False, s: Session = Depends(get_session, scope="function")) -> FileResponse:
    c = s.get(Clip, cid)
    if c is None:
        raise HTTPException(404, "Kesit bulunamadı")
    return _file(c.output_path, "video/mp4", f"sefo_kesit_{cid}.mp4" if indir else None)


@router.get("/kesitler/{cid}/kucuk-resim")
def clip_thumb(cid: int, s: Session = Depends(get_session, scope="function")) -> FileResponse:
    c = s.get(Clip, cid)
    if c is None:
        raise HTTPException(404, "Kesit bulunamadı")
    return _file(c.thumb_path, "image/jpeg")


@router.post("/medya/{mid}/kesit-cikar")
def start_extract(mid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    m = s.get(MediaFile, mid)
    if m is None:
        raise HTTPException(404, "Video bulunamadı")
    if m.status != "hazir":
        raise HTTPException(409, "Önce video hazırlanmalı")
    active = s.scalar(select(Job.id).where(Job.type == "kesit_cikar", Job.payload["medya_id"].as_integer() == mid,
                                           Job.status.in_(queue.ACTIVE)))
    if active:
        raise HTTPException(409, "Bu video için kesit çıkarma zaten sürüyor")
    j = queue.enqueue(s, "kesit_cikar", {"medya_id": mid}, created_by=actor(request))
    audit(s, request, "kesit_cikar", {"medya_id": mid})
    return {"is_id": j.id}
