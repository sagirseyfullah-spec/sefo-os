"""Şarkı videoları (Yol 2), söz stilleri önizlemesi ve Viral Radar."""

import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import settings_store
from ..access import require_access
from ..db import get_session
from ..deps import actor, audit
from ..jobs import queue
from ..models import Job, LyricsSync, Song, SongVideo, StylePreset, ViralFormat
from ..songvideo import concepts, lyrics_ass, segment
from ..songvideo.render import FONTS_DIR, _filter_path

router = APIRouter(prefix="/api", dependencies=[Depends(require_access)])
DECISIONS = {"onayla": "onaylandi", "reddet": "reddedildi", "geri_al": "hazir"}


def _job(s: Session, type_: str, vid: int) -> Job | None:
    return s.scalar(select(Job).where(Job.type == type_, Job.payload["video_id"].as_integer() == vid)
                    .order_by(Job.id.desc()).limit(1))


def _job_out(j: Job | None) -> dict | None:
    if j is None:
        return None
    return {"id": j.id, "durum": j.status, "ilerleme": float(j.progress or 0), "mesaj": j.message,
            "hata": (j.error or "").split("\n")[0] or None}


def _out(v: SongVideo, song: Song | None, s: Session | None = None) -> dict:
    d = {
        "id": v.id, "sarki_id": v.song_id, "sarki": song.title if song else None, "baslangic": v.start, "bitis": v.end,
        "sure": round(v.end - v.start, 1), "durum": v.status, "fikirler": v.ideas or [], "sohbet": v.chat or [],
        "konsept": v.concept, "stil_id": v.style_preset_id, "goruntuler": v.footage or [], "bilgi": v.output_info or {},
        "hata": v.error, "not": v.decision_note, "karar_veren": v.decided_by,
        "karar_tarihi": v.decided_at.isoformat() if v.decided_at else None,
        "olusturma": v.created_at.isoformat() if v.created_at else None,
        "boyut": (v.output_info or {}).get("boyut"),
    }
    if s is not None:
        ai = concepts.ai_settings(s)
        d["fikir_saglayici"] = {"tur": ai["saglayici"], "model": ai["yerel_model"] if ai["saglayici"] == "yerel" else ai["model"]}
        d["fikir_isi"] = _job_out(_job(s, "sarki_fikir", v.id))
        d["uretim_isi"] = _job_out(_job(s, "sarki_videosu_uret", v.id))
    return d


def _get(s: Session, vid: int) -> SongVideo:
    v = s.get(SongVideo, vid)
    if v is None:
        raise HTTPException(404, "Video bulunamadı")
    return v


def _check_len(s: Session, a: float, b: float, duration: float | None) -> None:
    cfg = settings_store.get_section(s, "sarki_videosu")
    mn, mx = float(cfg.get("en_kisa_saniye", 15)), float(cfg.get("en_uzun_saniye", 40))
    if a < 0 or b <= a or (duration and b > duration + 0.05):
        raise HTTPException(422, "Başlangıç/bitiş şarkının içinde olmalı")
    if not (mn - 0.05 <= b - a <= mx + 0.05) and not (duration and duration < mn and b - a >= duration - 0.1):
        raise HTTPException(422, f"Süre {mn:g}–{mx:g} saniye arasında olmalı")


@router.get("/sarkilar/{sid}/video-kesitleri")
def segment_suggestions(sid: int, s: Session = Depends(get_session)) -> dict:
    song = s.get(Song, sid)
    if song is None:
        raise HTTPException(404, "Şarkı bulunamadı")
    if song.status != "hazir":
        raise HTTPException(409, "Şarkı henüz hazırlanmadı")
    cfg = settings_store.get_section(s, "sarki_videosu")
    sync = s.get(LyricsSync, sid)
    lines = sync.lines if sync else []
    an = song.analysis or {}
    sections = an.get("bolum_tahmini") or []
    sug = segment.suggest(float(song.duration or 0), lines, sections, an.get("enerji_egrisi") or [],
                          float(cfg.get("en_kisa_saniye", 15)), float(cfg.get("ideal_en_kisa_saniye", 20)),
                          float(cfg.get("ideal_en_uzun_saniye", 25)), float(cfg.get("en_uzun_saniye", 40)))
    for o in sug:
        o["sozler"] = [ln.get("metin", "") for ln in segment.lines_in(lines, o["baslangic"], o["bitis"])]
    return {"oneriler": sug, "senkron_var": bool(lines), "sure": float(song.duration or 0),
            "dis_servis_izni": bool(song.external_ai_allowed and not song.is_unreleased),
            "fikir_saglayici": concepts.ai_settings(s)["saglayici"],
            "sinirlar": {"en_kisa": cfg.get("en_kisa_saniye"), "ideal": [cfg.get("ideal_en_kisa_saniye"), cfg.get("ideal_en_uzun_saniye")],
                         "en_uzun": cfg.get("en_uzun_saniye")}}


class CreateIn(BaseModel):
    sarki_id: int
    baslangic: float
    bitis: float


@router.post("/sarki-videolari")
def create(body: CreateIn, request: Request, s: Session = Depends(get_session)) -> dict:
    song = s.get(Song, body.sarki_id)
    if song is None:
        raise HTTPException(404, "Şarkı bulunamadı")
    if song.status != "hazir":
        raise HTTPException(409, "Şarkı henüz hazırlanmadı")
    _check_len(s, body.baslangic, body.bitis, float(song.duration or 0))
    v = SongVideo(song_id=song.id, start=round(body.baslangic, 2), end=round(body.bitis, 2), status="taslak",
                  chat=[], created_by=actor(request))
    s.add(v)
    s.flush()
    audit(s, request, "sarki_videosu_olustur", {"video_id": v.id, "sarki_id": song.id})
    return _out(v, song, s)


@router.get("/sarki-videolari")
def list_videos(durum: str | None = None, sarki_id: int | None = None, s: Session = Depends(get_session)) -> dict:
    stmt = select(SongVideo, Song).join(Song, Song.id == SongVideo.song_id)
    if durum:
        stmt = stmt.where(SongVideo.status.in_(durum.split(",")))
    if sarki_id:
        stmt = stmt.where(SongVideo.song_id == sarki_id)
    rows = s.execute(stmt.order_by(SongVideo.id.desc()).limit(300)).all()
    counts = dict(s.execute(select(SongVideo.status, func.count()).group_by(SongVideo.status)).all())
    return {"sayilar": counts, "ogeler": [_out(v, song) for v, song in rows]}


@router.get("/sarki-videolari/{vid}")
def get_video(vid: int, s: Session = Depends(get_session)) -> dict:
    v = _get(s, vid)
    return _out(v, s.get(Song, v.song_id), s)


class ConceptIn(BaseModel):
    baslik: str = Field(default="", max_length=200)
    format_adi: str = Field(default="", max_length=200)
    kanca_yazisi: str = Field(default="", max_length=120)
    neden_tutar: str = Field(default="", max_length=2000)
    gorsel_tarif: str = Field(default="", max_length=2000)
    arama_kelimeleri: list[str] = Field(default_factory=list, max_length=8)
    kesme_vurus: int = Field(default=4, ge=1, le=16)
    stil_adi: str = Field(default="", max_length=120)


class PatchIn(BaseModel):
    baslangic: float | None = None
    bitis: float | None = None
    konsept: ConceptIn | None = None
    stil_id: int | None = None


EDITABLE = ("taslak", "fikir_hazir", "hazir", "hata", "reddedildi")


@router.patch("/sarki-videolari/{vid}")
def patch_video(vid: int, body: PatchIn, request: Request, s: Session = Depends(get_session)) -> dict:
    v = _get(s, vid)
    if v.status not in EDITABLE:
        raise HTTPException(409, "Şu an bir işlem sürüyor; bitince değiştirin")
    song = s.get(Song, v.song_id)
    fields = body.model_fields_set
    if "baslangic" in fields or "bitis" in fields:
        a = body.baslangic if body.baslangic is not None else v.start
        b = body.bitis if body.bitis is not None else v.end
        _check_len(s, a, b, float(song.duration or 0))
        v.start, v.end = round(a, 2), round(b, 2)
    if body.konsept is not None:
        c = body.konsept.model_dump()
        c["arama_kelimeleri"] = [k.strip()[:60] for k in c["arama_kelimeleri"] if k.strip()]
        v.concept = c
    if "stil_id" in fields:
        if body.stil_id is not None:
            p = s.get(StylePreset, body.stil_id)
            if p is None or p.kind != "soz":
                raise HTTPException(422, "Söz stili bulunamadı")
        v.style_preset_id = body.stil_id
    audit(s, request, "sarki_videosu_duzenle", {"video_id": vid})
    return _out(v, song, s)


class AskIn(BaseModel):
    mesaj: str = Field(default="", max_length=2000)


@router.post("/sarki-videolari/{vid}/fikir")
def ask_ideas(vid: int, body: AskIn, request: Request, s: Session = Depends(get_session)) -> dict:
    """Yapay zekâdan fikir ister (yerel: ücretsiz; Claude: birkaç sent, bütçe limiti işten önce kontrol edilir)."""
    v = _get(s, vid)
    song = s.get(Song, v.song_id)
    if concepts.ai_settings(s)["saglayici"] == "claude" and (not song.external_ai_allowed or song.is_unreleased):
        raise HTTPException(409, "Bu şarkı için dış servis (Claude) izni kapalı; Ayarlar'dan yerel yapay zekâyı seçebilirsiniz")
    if v.status not in ("taslak", "fikir_hazir", "hazir", "hata", "reddedildi"):
        raise HTTPException(409, "Şu an bir işlem sürüyor")
    j = _job(s, "sarki_fikir", vid)
    if j and j.status in queue.ACTIVE:
        raise HTTPException(409, "Yapay zekâ zaten düşünüyor")
    if body.mesaj.strip():
        v.chat = [*list(v.chat or []), {"rol": "kullanici", "metin": body.mesaj.strip(), "zaman": datetime.now(timezone.utc).isoformat()}]
    v.status, v.error = "fikir_hazirlaniyor", None
    job = queue.enqueue(s, "sarki_fikir", {"video_id": vid}, created_by=actor(request), max_attempts=2)
    audit(s, request, "sarki_videosu_fikir", {"video_id": vid})
    return {"is_id": job.id}


class PickIn(BaseModel):
    sira: int = Field(ge=0, le=20)


@router.post("/sarki-videolari/{vid}/fikir-sec")
def pick_idea(vid: int, body: PickIn, request: Request, s: Session = Depends(get_session)) -> dict:
    v = _get(s, vid)
    ideas = v.ideas or []
    if body.sira >= len(ideas):
        raise HTTPException(404, "Fikir bulunamadı")
    if v.status not in EDITABLE:
        raise HTTPException(409, "Şu an bir işlem sürüyor")
    c = dict(ideas[body.sira])
    v.concept = c
    p = s.scalar(select(StylePreset).where(StylePreset.kind == "soz", StylePreset.name == c.get("stil_adi")))
    v.style_preset_id = p.id if p else v.style_preset_id
    if v.status == "taslak":
        v.status = "fikir_hazir"
    audit(s, request, "sarki_videosu_fikir_sec", {"video_id": vid, "sira": body.sira})
    return _out(v, s.get(Song, v.song_id), s)


class ProduceIn(BaseModel):
    yeni_goruntu: bool = False


@router.post("/sarki-videolari/{vid}/uret")
def produce(vid: int, body: ProduceIn, request: Request, s: Session = Depends(get_session)) -> dict:
    v = _get(s, vid)
    if not v.concept:
        raise HTTPException(409, "Önce bir fikir seçin ya da yazın")
    if not (v.concept.get("arama_kelimeleri") or []):
        raise HTTPException(422, "Fikirde en az bir görüntü arama kelimesi olmalı")
    if v.status not in EDITABLE:
        raise HTTPException(409, "Şu an bir işlem sürüyor")
    v.status, v.error = "uretiliyor", None
    job = queue.enqueue(s, "sarki_videosu_uret", {"video_id": vid, "yeni_goruntu": body.yeni_goruntu}, created_by=actor(request))
    audit(s, request, "sarki_videosu_uret", {"video_id": vid})
    return {"is_id": job.id}


class DecisionIn(BaseModel):
    karar: str = Field(pattern="^(onayla|reddet|geri_al)$")
    not_: str | None = Field(default=None, alias="not", max_length=1000)


@router.post("/sarki-videolari/{vid}/karar")
def decide(vid: int, body: DecisionIn, request: Request, s: Session = Depends(get_session)) -> dict:
    v = _get(s, vid)
    if v.status not in ("hazir", "onaylandi", "reddedildi") or not v.output_path:
        raise HTTPException(409, "Video henüz hazır değil")
    v.status = DECISIONS[body.karar]
    v.decision_note = body.not_
    v.decided_by, v.decided_at = (actor(request), datetime.now(timezone.utc)) if body.karar != "geri_al" else (None, None)
    audit(s, request, f"sarki_videosu_{body.karar}", {"video_id": vid, "not": body.not_})
    return {"durum": v.status}


@router.delete("/sarki-videolari/{vid}")
def delete_video(vid: int, request: Request, s: Session = Depends(get_session)) -> dict:
    v = _get(s, vid)
    if v.status in ("fikir_hazirlaniyor", "uretiliyor"):
        raise HTTPException(409, "Şu an bir işlem sürüyor")
    for p in (v.output_path, v.thumb_path):
        if p:
            Path(p).unlink(missing_ok=True)
    s.delete(v)
    audit(s, request, "sarki_videosu_sil", {"video_id": vid})
    return {"silindi": True}


def _file(path: str | None, media_type: str, download_name: str | None = None) -> FileResponse:
    if not path or not Path(path).exists():
        raise HTTPException(404, "Henüz hazır değil")
    return FileResponse(path, media_type=media_type, filename=download_name, headers={"Cache-Control": "private, max-age=60"})


@router.get("/sarki-videolari/{vid}/video")
def video_file(vid: int, indir: bool = False, s: Session = Depends(get_session)) -> FileResponse:
    v = _get(s, vid)
    return _file(v.output_path, "video/mp4", f"sefo_sarki_video_{vid}.mp4" if indir else None)


@router.get("/sarki-videolari/{vid}/kucuk-resim")
def video_thumb(vid: int, s: Session = Depends(get_session)) -> FileResponse:
    v = _get(s, vid)
    return _file(v.thumb_path, "image/jpeg")


# ---- Söz stilleri ----

@router.get("/soz-stilleri/secenekler")
def style_options() -> dict:
    return {"yazi_tipleri": lyrics_ass.INSTALLED_FONTS, "animasyonlar": lyrics_ass.ANIMATIONS,
            "konumlar": lyrics_ass.POSITIONS, "varsayilan": lyrics_ass.DEFAULTS}


class PreviewIn(BaseModel):
    params: dict
    metin: str = Field(default="Bu gece yine aklımdasın", max_length=120)
    kanca: str = Field(default="", max_length=120)


@router.post("/soz-stilleri/onizleme")
def style_preview(body: PreviewIn, s: Session = Depends(get_session)) -> Response:
    """Stilin telefonda nasıl görüneceğini gösteren tek kare (ücretsiz, sunucuda)."""
    rc = settings_store.get_section(s, "render")
    safe = settings_store.get_section(s, "guvenli_alan")
    w, h = int(rc.get("genislik", 1080)), int(rc.get("yukseklik", 1920))
    words = body.metin.split() or ["Söz"]
    line = {"metin": " ".join(words), "baslangic": 0.2, "bitis": 3.0,
            "kelimeler": [{"k": wd, "b": 0.2 + i * 0.25, "s": 0.2 + (i + 1) * 0.25} for i, wd in enumerate(words)]}
    ass = lyrics_ass.build([line], 0.0, 3.0, body.params, w, h, safe, hook_text=body.kanca, hook_seconds=3.0)
    with tempfile.TemporaryDirectory() as d:
        af, out = Path(d) / "o.ass", Path(d) / "o.jpg"
        af.write_text(ass, encoding="utf-8")
        t = min(2.9, 0.25 + len(words) * 0.25 * 0.6)
        vf = (f"ass=filename='{_filter_path(af)}':fontsdir='{_filter_path(FONTS_DIR)}',scale={w // 3}:{h // 3}")
        proc = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                               f"gradients=s={w}x{h}:c0=0x2b3a55:c1=0x6b4f3a:d=3:speed=0.01", "-ss", f"{t:.2f}",
                               "-vf", vf, "-frames:v", "1", "-q:v", "4", str(out)], capture_output=True, text=True)
        if proc.returncode != 0 or not out.exists():
            raise HTTPException(500, "Önizleme oluşturulamadı")
        return Response(out.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# ---- Viral Radar ----

def _fmt(f: ViralFormat) -> dict:
    return {"id": f.id, "ad": f.name, "aciklama": f.description, "kanca": f.hook, "gorsel": f.visuals, "neden": f.why,
            "baglanti": f.source_url, "not": f.user_note, "kaynak": f.origin, "durum": f.status, "aktif": f.active,
            "olusturma": f.created_at.isoformat() if f.created_at else None}


@router.get("/viral-formatlar")
def list_formats(s: Session = Depends(get_session)) -> list[dict]:
    return [_fmt(f) for f in s.scalars(select(ViralFormat).order_by(ViralFormat.id.desc()))]


class FormatIn(BaseModel):
    baglanti: str | None = Field(default=None, max_length=500)
    not_: str = Field(default="", alias="not", max_length=3000)
    ad: str = Field(default="", max_length=160)
    kanca: str = Field(default="", max_length=1000)
    gorsel: str = Field(default="", max_length=1000)
    neden: str = Field(default="", max_length=1000)
    claude: bool = False


@router.post("/viral-formatlar")
def add_format(body: FormatIn, request: Request, s: Session = Depends(get_session)) -> dict:
    if body.claude and len(body.not_.strip()) < 10:
        raise HTTPException(422, "Yapay zekânın formatı çıkarabilmesi için videoyu birkaç cümleyle anlatın")
    if not body.claude and not body.ad.strip():
        raise HTTPException(422, "Format adı gerekli")
    f = ViralFormat(name=body.ad.strip() or "Yeni format", source_url=(body.baglanti or "").strip() or None,
                    user_note=body.not_.strip() or None, hook=body.kanca, visuals=body.gorsel, why=body.neden,
                    origin="kullanici", status="hazirlaniyor" if body.claude else "hazir", created_by=actor(request))
    s.add(f)
    s.flush()
    if body.claude:
        queue.enqueue(s, "viral_format_cikar", {"format_id": f.id}, created_by=actor(request), max_attempts=2)
    audit(s, request, "viral_format_ekle", {"format_id": f.id, "claude": body.claude})
    return _fmt(f)


class FormatPatch(BaseModel):
    ad: str | None = Field(default=None, max_length=160)
    kanca: str | None = Field(default=None, max_length=1000)
    gorsel: str | None = Field(default=None, max_length=1000)
    neden: str | None = Field(default=None, max_length=1000)
    aktif: bool | None = None


@router.patch("/viral-formatlar/{fid}")
def patch_format(fid: int, body: FormatPatch, request: Request, s: Session = Depends(get_session)) -> dict:
    f = s.get(ViralFormat, fid)
    if f is None:
        raise HTTPException(404, "Format bulunamadı")
    for src, dst in (("ad", "name"), ("kanca", "hook"), ("gorsel", "visuals"), ("neden", "why"), ("aktif", "active")):
        val = getattr(body, src)
        if val is not None:
            setattr(f, dst, val)
    audit(s, request, "viral_format_duzenle", {"format_id": fid})
    return _fmt(f)


@router.delete("/viral-formatlar/{fid}")
def delete_format(fid: int, request: Request, s: Session = Depends(get_session)) -> dict:
    f = s.get(ViralFormat, fid)
    if f is None:
        raise HTTPException(404, "Format bulunamadı")
    s.delete(f)
    audit(s, request, "viral_format_sil", {"format_id": fid})
    return {"silindi": True}
