"""Medya Arşivi uç noktaları."""

import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import concert
from ..access import require_access
from ..db import get_session
from ..deps import actor, audit
from ..jobs import queue
from ..models import Job, MediaFile, Song

router = APIRouter(prefix="/api/medya", dependencies=[Depends(require_access)])


def _out(m: MediaFile, song_titles: dict[int, str] | None = None) -> dict:
    return {
        "id": m.id, "dosya_adi": m.original_filename, "kaynak": m.source, "durum": m.status,
        "sure": float(m.duration) if m.duration is not None else None, "genislik": m.width, "yukseklik": m.height,
        "fps": float(m.fps) if m.fps is not None else None, "yon": m.orientation, "ses_var": m.has_audio,
        "boyut": m.size, "sehir": m.city, "mekan": m.venue, "tarih_konser": m.concert_date,
        "sarki_id": m.song_id, "sarki": (song_titles or {}).get(m.song_id) if m.song_id else None,
        "sarki_kaynak": m.song_source, "not": m.notes, "yukleyen": m.created_by,
        "drive_yolu": m.drive_path, "kucuk_resim": bool(m.thumb_path), "onizleme": bool(m.proxy_path),
        "video_turu": m.video_type, "video_turu_adi": concert.TYPES.get(m.video_type or ""),
        "video_turu_kaynak": m.video_type_source, "video_turu_neden": (m.video_type_info or {}).get("neden"),
        "tarih": m.created_at.isoformat() if m.created_at else None,
    }


def _titles(s: Session) -> dict[int, str]:
    return dict(s.execute(select(Song.id, Song.title)).all())


@router.get("")
def list_media(q: str | None = None, yon: str | None = None, sarki_id: int | None = None, durum: str | None = None,
               sayfa: int = 1, adet: int = 60, s: Session = Depends(get_session, scope="function")) -> dict:
    stmt = select(MediaFile)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(MediaFile.original_filename.ilike(like), MediaFile.city.ilike(like),
                              MediaFile.venue.ilike(like), MediaFile.notes.ilike(like), MediaFile.drive_path.ilike(like)))
    if yon:
        stmt = stmt.where(MediaFile.orientation == yon)
    if sarki_id:
        stmt = stmt.where(MediaFile.song_id == sarki_id)
    if durum:
        stmt = stmt.where(MediaFile.status == durum)
    total = s.scalar(select(func.count()).select_from(stmt.subquery()))
    adet = max(1, min(adet, 200))
    rows = s.scalars(stmt.order_by(MediaFile.id.desc()).offset((max(1, sayfa) - 1) * adet).limit(adet))
    titles = _titles(s)
    return {"toplam": total, "ogeler": [_out(m, titles) for m in rows]}


def _get(s: Session, mid: int) -> MediaFile:
    m = s.get(MediaFile, mid)
    if m is None:
        raise HTTPException(404, "Video bulunamadı")
    return m


@router.get("/{mid}")
def detail(mid: int, s: Session = Depends(get_session, scope="function")) -> dict:
    m = _get(s, mid)
    job = s.scalar(select(Job).where(Job.type.in_(("video_hazirla", "drive_hazirla")), Job.payload["medya_id"].as_integer() == mid)
                   .order_by(Job.id.desc()).limit(1))
    return _out(m, _titles(s)) | {
        "codec": m.video_codec, "teknik": m.probe or {},
        "is": ({"id": job.id, "durum": job.status, "ilerleme": float(job.progress or 0), "mesaj": job.message,
                "hata": job.error} if job else None),
    }


class MediaUpdate(BaseModel):
    sehir: str | None = Field(default=None, max_length=120)
    mekan: str | None = Field(default=None, max_length=200)
    tarih_konser: str | None = None
    sarki_id: int | None = None
    not_: str | None = Field(default=None, alias="not", max_length=2000)
    video_turu: str | None = Field(default=None, pattern="^(tek_sarki|seyirci|inme|uzun_kayit|diger|otomatik)$")

    @field_validator("tarih_konser")
    @classmethod
    def _date(cls, v: str | None) -> str | None:
        if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError("Tarih YYYY-AA-GG biçiminde olmalı")
        return v or None


@router.put("/{mid}")
def update(mid: int, body: MediaUpdate, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    m = _get(s, mid)
    data = body.model_dump(exclude_unset=True, by_alias=False)
    if "sehir" in data:
        m.city = (data["sehir"] or "").strip() or None
    if "mekan" in data:
        m.venue = (data["mekan"] or "").strip() or None
    if "tarih_konser" in data:
        m.concert_date = data["tarih_konser"]
    if "sarki_id" in data:
        if data["sarki_id"] is not None and s.get(Song, data["sarki_id"]) is None:
            raise HTTPException(422, "Şarkı bulunamadı")
        m.song_id, m.song_source, m.song_confidence = data["sarki_id"], ("elle" if data["sarki_id"] else None), None
    if "not_" in data:
        m.notes = (data["not_"] or "").strip() or None
    if "video_turu" in data:
        if data["video_turu"] in (None, "otomatik"):   # otomatiğe dön: bir sonraki kesit çıkarmada yeniden tahmin edilir
            m.video_type_source = None
        else:
            m.video_type, m.video_type_source = data["video_turu"], "elle"
            m.video_type_info = {"tur": data["video_turu"], "neden": "Elle seçildi"}
    audit(s, request, "video_duzenlendi", {"medya_id": mid, "degisiklik": {k: v for k, v in data.items()}})
    return _out(m, _titles(s))


@router.post("/{mid}/yeniden-hazirla")
def reprocess(mid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    m = _get(s, mid)
    active = s.scalar(select(Job.id).where(Job.type.in_(("video_hazirla", "drive_hazirla")),
                                           Job.payload["medya_id"].as_integer() == mid, Job.status.in_(queue.ACTIVE)))
    if active:
        raise HTTPException(409, "Bu video zaten hazırlanıyor")
    m.status = "hazirlaniyor"
    j = queue.enqueue(s, "drive_hazirla" if m.source == "drive" else "video_hazirla", {"medya_id": mid},
                      created_by=actor(request))
    return {"is_id": j.id}


def _file(path: str | None, media_type: str) -> FileResponse:
    if not path or not Path(path).exists():
        raise HTTPException(404, "Henüz hazır değil")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{mid}/onizleme")
def preview(mid: int, s: Session = Depends(get_session, scope="function")):
    """Hafif kopya. Orijinal dosya bu yolla sunulmaz."""
    return _file(_get(s, mid).proxy_path, "video/mp4")


@router.get("/{mid}/kucuk-resim")
def thumbnail(mid: int, s: Session = Depends(get_session, scope="function")):
    return _file(_get(s, mid).thumb_path, "image/jpeg")


class PrepareIn(BaseModel):
    idler: list[int] = Field(min_length=1, max_length=200)


@router.post("/hazirla")
def prepare_many(body: PrepareIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Drive'da listelenmiş (henüz indirilmemiş) videoları hazırlama kuyruğuna alır."""
    n = 0
    for m in s.scalars(select(MediaFile).where(MediaFile.id.in_(body.idler))):
        if m.source == "drive" and m.status in ("listede", "hata", "kullanildi"):
            m.status = "hazirlaniyor"
            queue.enqueue(s, "drive_hazirla", {"medya_id": m.id}, created_by=actor(request))
            n += 1
    audit(s, request, "drive_hazirla", {"adet": n})
    return {"kuyruga_alinan": n}
