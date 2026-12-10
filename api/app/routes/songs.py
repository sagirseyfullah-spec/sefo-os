"""Music Library uç noktaları."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import settings_store
from ..access import require_access
from ..db import get_session
from ..deps import actor, audit
from ..jobs import queue
from ..lyrics.align import manual_lines, parse_lines
from ..lyrics.sync_job import status as sync_status, text_sha
from ..models import Job, Lyrics, LyricsSync, Song, SongSection

router = APIRouter(prefix="/api/sarkilar", dependencies=[Depends(require_access)])

SECTION_KINDS = {"giris", "kita", "nakarat", "kopru", "cikis", "bolum"}


def _latest_job(s: Session, song_id: int, job_type: str = "sarki_hazirla") -> Job | None:
    return s.scalar(
        select(Job).where(Job.type == job_type, Job.payload["sarki_id"].as_integer() == song_id)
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
def list_songs(q: str | None = None, s: Session = Depends(get_session, scope="function")) -> list[dict]:
    stmt = select(Song).order_by(Song.title)
    if q:
        stmt = stmt.where(Song.title.ilike(f"%{q}%"))
    songs = list(s.scalars(stmt))
    ids = [x.id for x in songs]
    texts = dict(s.execute(select(Lyrics.song_id, Lyrics.text).where(Lyrics.song_id.in_(ids))).all()) if ids else {}
    syncs = {r.song_id: r for r in s.scalars(select(LyricsSync).where(LyricsSync.song_id.in_(ids)))} if ids else {}
    thr = float(settings_store.get(s, "soz_senkron.satir_kontrol_esigi", 0.5))
    return [_summary(x) | {"soz": sync_status(texts.get(x.id, ""), syncs.get(x.id), thr)} for x in songs]


def _get(s: Session, sid: int) -> Song:
    song = s.get(Song, sid)
    if song is None:
        raise HTTPException(404, "Şarkı bulunamadı")
    return song


@router.get("/{sid}")
def detail(sid: int, s: Session = Depends(get_session, scope="function")) -> dict:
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
def update(sid: int, body: SongUpdate, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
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
def set_sections(sid: int, body: list[SectionIn], request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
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
def set_lyrics(sid: int, body: LyricsIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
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
def reanalyze(sid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    song = _get(s, sid)
    job = _latest_job(s, sid)
    if job and job.status in queue.ACTIVE:
        raise HTTPException(409, "Bu şarkı için zaten bir analiz sürüyor")
    song.status = "hazirlaniyor"
    j = queue.enqueue(s, "sarki_hazirla", {"sarki_id": sid}, created_by=actor(request))
    audit(s, request, "yeniden_analiz", {"sarki_id": sid})
    return {"is_id": j.id}


@router.post("/{sid}/yz-bolumlerine-don")
def reset_sections(sid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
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
def audio(sid: int, s: Session = Depends(get_session, scope="function")):
    """Çalışma kopyası (dinleme için). Orijinal WAV hiçbir zaman bu yolla sunulmaz."""
    song = _get(s, sid)
    if not song.working_path or not Path(song.working_path).exists():
        raise HTTPException(404, "Çalışma kopyası henüz hazır değil")
    return FileResponse(song.working_path, media_type="audio/mp4")


# ---- Söz senkronu ----

def _job_dict(job: Job | None) -> dict | None:
    if job is None:
        return None
    return {"id": job.id, "durum": job.status, "ilerleme": float(job.progress or 0), "mesaj": job.message,
            "hata": job.error, "sonuc": job.result}


@router.get("/{sid}/senkron")
def get_sync(sid: int, s: Session = Depends(get_session, scope="function")) -> dict:
    _get(s, sid)
    lyr = s.get(Lyrics, sid)
    text = lyr.text if lyr else ""
    row = s.get(LyricsSync, sid)
    sha = text_sha(text)
    return {
        "satir_sayisi": len(parse_lines(text)),
        "satirlar": row.lines if row else [],
        "kaynak": row.source if row else None,
        "guncel": bool(row and row.text_sha256 == sha),
        "yz_var": bool(row and row.ai_lines and row.ai_text_sha256 == sha),
        "eslesme_orani": row.match_ratio if row else None,
        "model": row.model if row else None,
        "guncelleyen": row.updated_by if row else None,
        "durum": sync_status(text, row, float(settings_store.get(s, "soz_senkron.satir_kontrol_esigi", 0.5))),
        "is": _job_dict(_latest_job(s, sid, "soz_senkron")),
    }


@router.post("/{sid}/senkron/otomatik")
def start_sync(sid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    song = _get(s, sid)
    lyr = s.get(Lyrics, sid)
    if not lyr or not parse_lines(lyr.text):
        raise HTTPException(400, "Önce resmi sözleri girip kaydedin")
    if not song.working_path or not Path(song.working_path).exists():
        raise HTTPException(409, "Şarkının analizi bitmeden senkron yapılamaz")
    job = _latest_job(s, sid, "soz_senkron")
    if job and job.status in queue.ACTIVE:
        raise HTTPException(409, "Bu şarkı için zaten bir senkron sürüyor")
    j = queue.enqueue(s, "soz_senkron", {"sarki_id": sid}, created_by=actor(request))
    audit(s, request, "soz_senkron_baslatildi", {"sarki_id": sid})
    return {"is_id": j.id}


class SyncLine(BaseModel):
    baslangic: float = Field(ge=0)
    bitis: float | None = Field(default=None, ge=0)


@router.put("/{sid}/senkron")
def save_sync(sid: int, body: list[SyncLine], request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    song = _get(s, sid)
    lyr = s.get(Lyrics, sid)
    text = lyr.text if lyr else ""
    duration = float(song.duration or 0)
    if not parse_lines(text):
        raise HTTPException(400, "Önce resmi sözleri girip kaydedin")
    row = s.get(LyricsSync, sid)
    previous = row.lines if row and row.text_sha256 == text_sha(text) else None
    try:
        lines = manual_lines(text, [x.baslangic for x in body], [x.bitis for x in body], duration, previous)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if row is None:
        row = LyricsSync(song_id=sid, text_sha256=text_sha(text), lines=lines, source="elle")
        s.add(row)
    else:
        row.lines, row.source, row.text_sha256 = lines, "elle", text_sha(text)
    row.updated_by = actor(request)
    audit(s, request, "soz_senkron_elle", {"sarki_id": sid, "satir": len(lines)})
    return {"ok": True}


@router.post("/{sid}/senkron/yz-ye-don")
def reset_sync(sid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    _get(s, sid)
    row = s.get(LyricsSync, sid)
    lyr = s.get(Lyrics, sid)
    if not row or not row.ai_lines or not lyr or row.ai_text_sha256 != text_sha(lyr.text):
        raise HTTPException(409, "Bu sözler için otomatik senkron sonucu yok")
    row.lines, row.source, row.text_sha256, row.updated_by = row.ai_lines, "yz", row.ai_text_sha256, actor(request)
    audit(s, request, "soz_senkron_yz_ye_don", {"sarki_id": sid})
    return {"ok": True}
