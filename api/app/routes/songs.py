"""Music Library uç noktaları."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..access import require_access
from ..db import get_session
from ..deps import actor, audit
from ..jobs import queue
from ..models import Job, Lyrics, Song, SongSection

router = APIRouter(prefix="/api/sarkilar", dependencies=[Depends(require_access)])

SECTION_KINDS = {"giris", "kita", "nakarat", "kopru", "cikis", "bolum"}


def _latest_job(s: Session, song_id: int) -> Job | None:
    return s.scalar(
        select(Job).where(Job.type == "sarki_hazirla", Job.payload["sarki_id"].as_integer() == song_id)
        .order_by(Job.id.desc()).limit(1)
    )


def _summary(song: Song) -> dict:
    return {
        "id": song.id, "baslik": song.title, "dosya_adi": song.original_filename, "durum": song.status,
        "sure": float(song.duration) if song.duration is not None else None,
        "bpm": float(song.bpm) if song.bpm is not None else None, "ton": song.musical_key,
        "yayinlanmamis": song.is_unreleased, "dis_servis_izni": song.external_ai_allowed,
        "yukleyen": song.created_by, "tarih": song.created_at.isoformat() if song.created_at else None,
    }


@router.get("")
def list_songs(q: str | None = None, s: Session = Depends(get_session)) -> list[dict]:
    stmt = select(Song).order_by(Song.title)
    if q:
        stmt = stmt.where(Song.title.ilike(f"%{q}%"))
    return [_summary(x) for x in s.scalars(stmt)]


def _get(s: Session, sid: int) -> Song:
    song = s.get(Song, sid)
    if song is None:
        raise HTTPException(404, "Şarkı bulunamadı")
    return song


@router.get("/{sid}")
def detail(sid: int, s: Session = Depends(get_session)) -> dict:
    song = _get(s, sid)
    sections = s.scalars(select(SongSection).where(SongSection.song_id == sid).order_by(SongSection.start))
    lyr = s.get(Lyrics, sid)
    job = _latest_job(s, sid)
    return _summary(song) | {
        "ornekleme_hizi": song.sample_rate, "kanal": song.channels, "boyut": song.master_size,
        "duzeltilenler": song.corrected or [], "analiz": song.analysis or {},
        "bolumler": [{"tur": x.kind, "baslangic": float(x.start), "bitis": float(x.end),
                      "enerji": float(x.energy) if x.energy is not None else None, "kaynak": x.source} for x in sections],
        "sozler": lyr.text if lyr else "",
        "is": ({"id": job.id, "durum": job.status, "ilerleme": float(job.progress or 0), "mesaj": job.message,
                "hata": job.error} if job else None),
        "ses_var": bool(song.working_path and Path(song.working_path).exists()),
    }


class SongUpdate(BaseModel):
    baslik: str | None = Field(default=None, min_length=1, max_length=200)
    bpm: float | None = Field(default=None, gt=20, lt=300)
    ton: str | None = Field(default=None, max_length=40)
    yayinlanmamis: bool | None = None
    dis_servis_izni: bool | None = None


@router.put("/{sid}")
def update(sid: int, body: SongUpdate, request: Request, s: Session = Depends(get_session)) -> dict:
    song = _get(s, sid)
    corrected = set(song.corrected or [])
    changes = body.model_dump(exclude_none=True)
    if "baslik" in changes:
        song.title = changes["baslik"].strip()
    if "bpm" in changes:
        song.bpm = changes["bpm"]
        corrected.add("bpm")
    if "ton" in changes:
        song.musical_key = changes["ton"].strip()
        corrected.add("musical_key")
    if "yayinlanmamis" in changes:
        song.is_unreleased = changes["yayinlanmamis"]
        if song.is_unreleased:
            song.external_ai_allowed = False  # yayınlanmamış şarkı dış servise gitmez
    if "dis_servis_izni" in changes:
        if changes["dis_servis_izni"] and song.is_unreleased:
            raise HTTPException(409, "Yayınlanmamış şarkı için dış servis izni verilemez; önce yayınlanmamış işaretini kaldırın")
        song.external_ai_allowed = changes["dis_servis_izni"]
    song.corrected = sorted(corrected)
    audit(s, request, "sarki_duzenlendi", {"sarki_id": sid, "degisiklik": changes})
    return _summary(song)


class SectionIn(BaseModel):
    tur: str
    baslangic: float = Field(ge=0)
    bitis: float = Field(gt=0)

    @model_validator(mode="after")
    def check(self):
        if self.tur not in SECTION_KINDS:
            raise ValueError("Geçersiz bölüm türü")
        if self.bitis <= self.baslangic:
            raise ValueError("Bitiş başlangıçtan sonra olmalı")
        return self


@router.put("/{sid}/bolumler")
def set_sections(sid: int, body: list[SectionIn], request: Request, s: Session = Depends(get_session)) -> dict:
    song = _get(s, sid)
    dur = float(song.duration or 0)
    items = sorted(body, key=lambda x: x.baslangic)
    for a, b in zip(items, items[1:]):
        if b.baslangic < a.bitis - 0.01:
            raise HTTPException(422, "Bölümler üst üste binemez")
    if dur and items and items[-1].bitis > dur + 0.5:
        raise HTTPException(422, "Bölüm şarkı süresini aşıyor")
    s.execute(delete(SongSection).where(SongSection.song_id == sid))
    for x in items:
        s.add(SongSection(song_id=sid, kind=x.tur, start=x.baslangic, end=x.bitis, source="elle"))
    song.corrected = sorted(set(song.corrected or []) | {"bolumler"})
    audit(s, request, "bolumler_duzenlendi", {"sarki_id": sid, "adet": len(items)})
    return {"ok": True, "adet": len(items)}


class LyricsIn(BaseModel):
    metin: str = Field(max_length=20000)


@router.put("/{sid}/sozler")
def set_lyrics(sid: int, body: LyricsIn, request: Request, s: Session = Depends(get_session)) -> dict:
    _get(s, sid)
    lyr = s.get(Lyrics, sid)
    text = body.metin.replace("\r\n", "\n").strip()
    if lyr is None:
        s.add(Lyrics(song_id=sid, text=text, updated_by=actor(request)))
    else:
        lyr.text, lyr.updated_by = text, actor(request)
    audit(s, request, "sozler_kaydedildi", {"sarki_id": sid, "satir": text.count("\n") + 1 if text else 0})
    return {"ok": True}


@router.post("/{sid}/yeniden-analiz")
def reanalyze(sid: int, request: Request, s: Session = Depends(get_session)) -> dict:
    song = _get(s, sid)
    job = _latest_job(s, sid)
    if job and job.status in queue.ACTIVE:
        raise HTTPException(409, "Bu şarkı için zaten bir analiz sürüyor")
    song.status = "hazirlaniyor"
    j = queue.enqueue(s, "sarki_hazirla", {"sarki_id": sid}, created_by=actor(request))
    audit(s, request, "yeniden_analiz", {"sarki_id": sid})
    return {"is_id": j.id}


@router.post("/{sid}/yz-bolumlerine-don")
def reset_sections(sid: int, request: Request, s: Session = Depends(get_session)) -> dict:
    """Elle düzeltilmiş bölümleri bırakıp son yapay zekâ tahminine döner."""
    song = _get(s, sid)
    guess = (song.analysis or {}).get("bolum_tahmini") or []
    s.execute(delete(SongSection).where(SongSection.song_id == sid))
    for b in guess:
        s.add(SongSection(song_id=sid, kind=b["tur"], start=b["baslangic"], end=b["bitis"], energy=b.get("enerji"), source="yz"))
    song.corrected = sorted(set(song.corrected or []) - {"bolumler"})
    audit(s, request, "bolumler_yz_tahminine_dondu", {"sarki_id": sid})
    return {"ok": True}


@router.get("/{sid}/ses")
def audio(sid: int, s: Session = Depends(get_session)):
    """Çalışma kopyası (dinleme için). Orijinal WAV hiçbir zaman bu yolla sunulmaz."""
    song = _get(s, sid)
    if not song.working_path or not Path(song.working_path).exists():
        raise HTTPException(404, "Çalışma kopyası henüz hazır değil")
    return FileResponse(song.working_path, media_type="audio/mp4")
