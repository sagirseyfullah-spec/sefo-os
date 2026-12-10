"""Şarkı videoları (v2): içerik türü, dalga editörü ve kayıtlı kesitler, çoklu fikir, üretimler; söz stilleri; Viral Radar."""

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
from ..models import Job, LyricsSync, ProductionBatch, ProductionItem, Song, SongSection, SongSegment, SongVideo, StylePreset, ViralFormat
from .. import storage
from ..songvideo import concepts, engines, lyrics_ass, project, segment, variety, waveform
from ..songvideo.render import FONTS_DIR, _filter_path

router = APIRouter(prefix="/api", dependencies=[Depends(require_access)])
DECISIONS = {"onayla": "onaylandi", "reddet": "reddedildi", "geri_al": "hazir"}
ITEM_STATUS = ("sirada", "uretiliyor", "hazir", "onaylandi", "reddedildi", "elendi", "hata", "iptal")
DONE = ("hazir", "onaylandi", "reddedildi")
ENGINES = {"telifsiz": "Telifsiz Görüntüler", "runway": "Runway", "arsiv": "Runway arşivi", "ucretsiz_ai": "Ücretsiz AI", "karma": "Karma"}


def _job(s: Session, type_: str, key: str, val: int) -> Job | None:
    return s.scalar(select(Job).where(Job.type == type_, Job.payload[key].as_integer() == val).order_by(Job.id.desc()).limit(1))


def _job_out(j: Job | None) -> dict | None:
    if j is None:
        return None
    return {"id": j.id, "durum": j.status, "ilerleme": float(j.progress or 0), "mesaj": j.message,
            "hata": (j.error or "").split("\n")[0] or None, "sira": (j.payload or {}).get("sira")}


def _song(s: Session, sid: int, ready: bool = True) -> Song:
    song = s.get(Song, sid)
    if song is None:
        raise HTTPException(404, "Şarkı bulunamadı")
    if ready and song.status != "hazir":
        raise HTTPException(409, "Şarkı henüz hazırlanmadı")
    return song


def _sections(s: Session, song: Song) -> list[dict]:
    rows = s.scalars(select(SongSection).where(SongSection.song_id == song.id).order_by(SongSection.start)).all()
    if rows:
        return [{"tur": r.kind, "baslangic": float(r.start), "bitis": float(r.end)} for r in rows]
    return [{"tur": b["tur"], "baslangic": b["baslangic"], "bitis": b["bitis"]} for b in (song.analysis or {}).get("bolum_tahmini") or []]


def _cfg(s: Session) -> dict:
    return settings_store.get_section(s, "sarki_videosu")


def _item_out(it: ProductionItem, song_title: str | None = None, job: Job | None = None) -> dict:
    idea = concepts.normalize_idea(it.idea)
    return {
        "id": it.id, "proje_id": it.project_id, "sarki_id": it.song_id, "sarki": song_title, "baslangic": it.start, "bitis": it.end,
        "sure": round(it.end - it.start, 1), "icerik_turu": it.content_type,
        "icerik_turu_adi": project.CONTENT_TYPES.get(it.content_type, {}).get("ad", it.content_type),
        "arac": it.engine, "arac_adi": ENGINES.get(it.engine, it.engine), "model": it.model,
        "fikir_sira": it.idea_index, "fikir": idea, "ayarlar": it.settings or {}, "durum": it.status,
        "goruntuler": it.footage or [], "bilgi": it.output_info or {}, "maliyet_usd": round(float(it.cost_usd or 0), 4),
        "hata": it.error, "not": it.decision_note, "karar_veren": it.decided_by,
        "karar_tarihi": it.decided_at.isoformat() if it.decided_at else None,
        "olusturma": it.created_at.isoformat() if it.created_at else None,
        "baslama": it.started_at.isoformat() if it.started_at else None,
        "bitis_zamani": it.finished_at.isoformat() if it.finished_at else None,
        "is": _job_out(job) if job is not None else None,
        "parti_id": it.batch_id, "plan": it.plan or {}, "kalite": _qc_out(it.qc), "yeniden_uretim": int(it.regen_count or 0),
        "nedenler": it.decision_reasons or [], "ai": engines.summary(it),
    }


def _qc_out(q: dict | None) -> dict | None:
    """Kalite kontrol sonucu (kare parmak izi gibi iç veriler hariç)."""
    if not q or "gecti" not in q:
        return None
    return {"gecti": q["gecti"], "sorunlar": q.get("sorunlar") or [], "olcumler": q.get("olcumler") or {},
            "kapali": bool(q.get("kapali")), "gecmis": [{"sorunlar": h.get("sorunlar") or []} for h in q.get("gecmis") or []]}


def _out(v: SongVideo, song: Song | None, s: Session | None = None) -> dict:
    ideas = [concepts.normalize_idea(x) for x in (v.ideas or [])]
    d = {
        "id": v.id, "sarki_id": v.song_id, "sarki": song.title if song else None, "baslangic": v.start, "bitis": v.end,
        "sure": round(v.end - v.start, 1), "durum": v.status, "fikirler": ideas, "sohbet": v.chat or [],
        "secili": [i for i in (v.selected or []) if i < len(ideas)], "icerik_turu": v.content_type or "lyrics",
        "kesit_id": v.segment_id, "hata": v.error, "olusturma": v.created_at.isoformat() if v.created_at else None,
    }
    d["benzer_fikirler"] = similar_ideas(ideas)
    if s is not None:
        d["ayarlar"] = project.merged(d["icerik_turu"], v.settings, _cfg(s))
        ai = concepts.ai_settings(s)
        d["fikir_saglayici"] = {"tur": ai["saglayici"], "model": ai["yerel_model"] if ai["saglayici"] == "yerel" else ai["model"]}
        d["fikir_isi"] = _job_out(_job(s, "sarki_fikir", "video_id", v.id))
        items = s.scalars(select(ProductionItem).where(ProductionItem.project_id == v.id).order_by(ProductionItem.id.desc())).all()
        d["uretimler"] = [_item_out(it, song.title if song else None, _job(s, "uretim_ogesi", "item_id", it.id)) for it in items]
    return d


def _words(idea: dict) -> set[str]:
    txt = " ".join([idea.get("baslik", ""), idea.get("fikir", ""), idea.get("atmosfer", ""), *idea.get("sahneler", []),
                    *idea.get("arama_kelimeleri", [])]).lower()
    return {w for w in "".join(c if c.isalnum() else " " for c in txt).split() if len(w) > 3}


def similar_ideas(ideas: list[dict], threshold: float = 0.45) -> dict[str, int]:
    """Birbirine çok benzeyen fikirler (kelime örtüşmesi): {"<sonraki fikir>": <benzediği önceki fikir>}. Ücretsiz, yapay zekâ yok."""
    sets = [_words(x) for x in ideas]
    out: dict[str, int] = {}
    for j in range(len(sets)):
        for i in range(j):
            a, b = sets[i], sets[j]
            if a and b and len(a & b) / len(a | b) >= threshold:
                out[str(j)] = i
                break
    return out


def _get(s: Session, vid: int) -> SongVideo:
    v = s.get(SongVideo, vid)
    if v is None:
        raise HTTPException(404, "Video bulunamadı")
    return v


def _check_len(s: Session, a: float, b: float, duration: float | None) -> None:
    """Elle seçimde süre serbesttir (Ayarlar'daki geniş sınırlar içinde); öneriler ayrıca ideal süreye göre çıkar."""
    cfg = _cfg(s)
    mn, mx = float(cfg.get("serbest_en_kisa_saniye", 3)), float(cfg.get("serbest_en_uzun_saniye", 90))
    if a < 0 or b <= a or (duration and b > duration + 0.05):
        raise HTTPException(422, "Başlangıç/bitiş şarkının içinde olmalı")
    if not (mn - 0.05 <= b - a <= mx + 0.05) and not (duration and duration < mn and b - a >= duration - 0.1):
        raise HTTPException(422, f"Süre {mn:g}–{mx:g} saniye arasında olmalı")


def _striking(song: Song) -> list[dict]:
    return list((song.insights or {}).get("carpici") or [])


# ---- Kesit önerileri, dalga, kayıtlı kesitler ----

@router.get("/sarkilar/{sid}/video-kesitleri")
def segment_suggestions(sid: int, s: Session = Depends(get_session, scope="function")) -> dict:
    song = _song(s, sid)
    cfg = _cfg(s)
    sync = s.get(LyricsSync, sid)
    lines = sync.lines if sync else []
    an = song.analysis or {}
    bars: list[float] = []
    cache = waveform.cached(sid)
    if cache:
        bars = cache.get("olculer") or []
    sug = segment.typed(float(song.duration or 0), lines, _sections(s, song), an.get("enerji_egrisi") or [],
                        float(cfg.get("en_kisa_saniye", 15)), float(cfg.get("ideal_en_kisa_saniye", 20)),
                        float(cfg.get("ideal_en_uzun_saniye", 25)), float(cfg.get("en_uzun_saniye", 40)),
                        striking=_striking(song), bars=bars, limit=int(cfg.get("oneri_sayisi", 8)))
    for o in sug:
        o["sozler"] = [ln.get("metin", "") for ln in segment.lines_in(lines, o["baslangic"], o["bitis"])]
    ins = song.insights or {}
    return {"oneriler": sug, "senkron_var": bool(lines), "sure": float(song.duration or 0),
            "dis_servis_izni": bool(song.external_ai_allowed and not song.is_unreleased),
            "fikir_saglayici": concepts.ai_settings(s)["saglayici"],
            "carpici": _striking(song), "carpici_hazirlaniyor": bool(ins.get("carpici_hazirlaniyor")), "carpici_hata": ins.get("carpici_hata"),
            "carpici_isi": _job_out(_job(s, "akilda_kalan_sozler", "song_id", sid)),
            "icerik_turleri": [{"kod": k, **v} for k, v in project.CONTENT_TYPES.items()],
            "sinirlar": {"en_kisa": cfg.get("en_kisa_saniye"), "ideal": [cfg.get("ideal_en_kisa_saniye"), cfg.get("ideal_en_uzun_saniye")],
                         "en_uzun": cfg.get("en_uzun_saniye"), "serbest": [cfg.get("serbest_en_kisa_saniye", 3), cfg.get("serbest_en_uzun_saniye", 90)]}}


@router.get("/sarkilar/{sid}/dalga")
def song_waveform(sid: int, s: Session = Depends(get_session, scope="function")) -> dict:
    """Dalga editörü verisi: ses dalgası, vuruş/ölçü ızgarası, bölümler, senkron satırlar, kayıtlı kesitler."""
    song = _song(s, sid)
    audio = Path(song.master_path)
    if not audio.exists():
        raise HTTPException(404, "Şarkının ses dosyası bulunamadı")
    cfg = _cfg(s)
    try:
        data = waveform.get(sid, audio, float(song.bpm) if song.bpm else None, int(cfg.get("olcu_vurus", 4)))
    except subprocess.CalledProcessError as e:
        raise HTTPException(500, "Ses dalgası çıkarılamadı") from e
    sync = s.get(LyricsSync, sid)
    data = {k: v for k, v in data.items() if k != "anahtar"}
    data["bolumler"] = _sections(s, song)
    data["satirlar"] = [{"metin": ln.get("metin", ""), "baslangic": ln["baslangic"], "bitis": ln["bitis"]}
                        for ln in (sync.lines if sync else []) if ln.get("bitis", 0) > ln.get("baslangic", 0)]
    data["ton"] = song.musical_key
    data["sarki_bpm"] = float(song.bpm) if song.bpm else None
    return data


@router.post("/sarkilar/{sid}/akilda-kalan-sozler")
def find_striking(sid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    song = _song(s, sid)
    if concepts.ai_settings(s)["saglayici"] == "claude" and (not song.external_ai_allowed or song.is_unreleased):
        raise HTTPException(409, "Bu şarkı için dış servis (Claude) izni kapalı")
    sync = s.get(LyricsSync, sid)
    if not sync or not sync.lines:
        raise HTTPException(409, "Önce şarkının sözlerini senkronlayın")
    j = _job(s, "akilda_kalan_sozler", "song_id", sid)
    if j and j.status in queue.ACTIVE:
        raise HTTPException(409, "Zaten aranıyor")
    ins = dict(song.insights or {})
    ins["carpici_hazirlaniyor"] = True
    ins.pop("carpici_hata", None)
    song.insights = ins
    job = queue.enqueue(s, "akilda_kalan_sozler", {"song_id": sid}, created_by=actor(request), max_attempts=2)
    audit(s, request, "akilda_kalan_sozler", {"sarki_id": sid})
    return {"is_id": job.id}


def _seg_out(g: SongSegment) -> dict:
    return {"id": g.id, "sarki_id": g.song_id, "baslangic": g.start, "bitis": g.end, "ad": g.name, "tur": g.kind,
            "sure": round(g.end - g.start, 2), "olusturma": g.created_at.isoformat() if g.created_at else None}


@router.get("/sarkilar/{sid}/kesitler")
def list_segments(sid: int, s: Session = Depends(get_session, scope="function")) -> list[dict]:
    _song(s, sid, ready=False)
    return [_seg_out(g) for g in s.scalars(select(SongSegment).where(SongSegment.song_id == sid).order_by(SongSegment.start))]


class SegmentIn(BaseModel):
    baslangic: float
    bitis: float
    ad: str = Field(default="", max_length=160)
    tur: str = Field(default="elle", max_length=24)


@router.post("/sarkilar/{sid}/kesitler")
def add_segment(sid: int, body: SegmentIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    song = _song(s, sid)
    _check_len(s, body.baslangic, body.bitis, float(song.duration or 0))
    kind = body.tur if body.tur in (*segment.KINDS, "elle") else "elle"
    name = body.ad.strip() or f"{segment.KINDS.get(kind, 'Kesit')} {int(body.baslangic // 60)}:{int(body.baslangic % 60):02d}"
    g = SongSegment(song_id=sid, start=round(body.baslangic, 2), end=round(body.bitis, 2), name=name, kind=kind,
                    created_by=actor(request))
    s.add(g)
    s.flush()
    audit(s, request, "kesit_kaydet", {"kesit_id": g.id, "sarki_id": sid})
    return _seg_out(g)


@router.patch("/kesitler/{gid}")
def patch_segment(gid: int, body: SegmentIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    g = s.get(SongSegment, gid)
    if g is None:
        raise HTTPException(404, "Kesit bulunamadı")
    song = _song(s, g.song_id, ready=False)
    _check_len(s, body.baslangic, body.bitis, float(song.duration or 0))
    g.start, g.end = round(body.baslangic, 2), round(body.bitis, 2)
    if body.ad.strip():
        g.name = body.ad.strip()
    audit(s, request, "kesit_duzenle", {"kesit_id": gid})
    return _seg_out(g)


@router.delete("/kesitler/{gid}")
def delete_segment(gid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    g = s.get(SongSegment, gid)
    if g is None:
        raise HTTPException(404, "Kesit bulunamadı")
    s.delete(g)
    audit(s, request, "kesit_sil", {"kesit_id": gid})
    return {"silindi": True}


# ---- Proje (taslak): içerik türü, fikirler, ayarlar ----

class CreateIn(BaseModel):
    sarki_id: int
    baslangic: float
    bitis: float
    icerik_turu: str = "lyrics"
    kesit_id: int | None = None


@router.post("/sarki-videolari")
def create(body: CreateIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    song = _song(s, body.sarki_id)
    if body.icerik_turu not in project.CONTENT_TYPES:
        raise HTTPException(422, "Bilinmeyen içerik türü")
    _check_len(s, body.baslangic, body.bitis, float(song.duration or 0))
    if body.kesit_id is not None:
        g = s.get(SongSegment, body.kesit_id)
        if g is None or g.song_id != song.id:
            raise HTTPException(404, "Kesit bulunamadı")
    v = SongVideo(song_id=song.id, start=round(body.baslangic, 2), end=round(body.bitis, 2), status="taslak", chat=[],
                  content_type=body.icerik_turu, settings={}, selected=[], segment_id=body.kesit_id, created_by=actor(request))
    s.add(v)
    s.flush()
    audit(s, request, "sarki_videosu_olustur", {"video_id": v.id, "sarki_id": song.id, "tur": body.icerik_turu})
    # Ücretsiz yerel yapay zekâ seçiliyse fikirler hemen istenir (kullanıcının beklemesine gerek kalmaz).
    if concepts.ai_settings(s)["saglayici"] == "yerel" and bool(_cfg(s).get("fikirleri_otomatik_iste", True)):
        v.status = "fikir_hazirlaniyor"
        queue.enqueue(s, "sarki_fikir", {"video_id": v.id}, created_by=actor(request), max_attempts=2)
    return _out(v, song, s)


@router.get("/sarki-videolari")
def list_videos(durum: str | None = None, sarki_id: int | None = None, s: Session = Depends(get_session, scope="function")) -> dict:
    stmt = select(SongVideo, Song).join(Song, Song.id == SongVideo.song_id)
    if durum:
        stmt = stmt.where(SongVideo.status.in_(durum.split(",")))
    if sarki_id:
        stmt = stmt.where(SongVideo.song_id == sarki_id)
    rows = s.execute(stmt.order_by(SongVideo.id.desc()).limit(300)).all()
    counts = dict(s.execute(select(SongVideo.status, func.count()).group_by(SongVideo.status)).all())
    per = dict(s.execute(select(ProductionItem.project_id, func.count()).where(ProductionItem.project_id.is_not(None))
                         .group_by(ProductionItem.project_id)).all())
    ready = dict(s.execute(select(ProductionItem.project_id, func.count()).where(ProductionItem.status == "hazir")
                           .group_by(ProductionItem.project_id)).all())
    out = []
    for v, song in rows:
        d = _out(v, song)
        d["uretim_sayisi"], d["onay_bekleyen"] = int(per.get(v.id, 0)), int(ready.get(v.id, 0))
        out.append(d)
    return {"sayilar": counts, "ogeler": out}


@router.get("/sarki-videolari/{vid}")
def get_video(vid: int, s: Session = Depends(get_session, scope="function")) -> dict:
    v = _get(s, vid)
    return _out(v, s.get(Song, v.song_id), s)


class SettingsIn(BaseModel):
    gecis: str | None = Field(default=None, pattern="^(yok|2|4|8|16|yz)$")
    renk_havasi: str | None = Field(default=None, max_length=120)
    stil_id: int | None = None
    soz_ayarlari: dict | None = None
    yazi_kullanimi: str | None = Field(default=None, pattern="^(soz|kanca|kanca_soz|yok)$")
    kanca_tum_video: bool | None = None
    kurgu_yogunlugu: str | None = Field(default=None, pattern="^(otomatik|sakin|orta|hizli)$")
    efekt: str | None = Field(default=None, max_length=120)
    hareket: str | None = Field(default=None, max_length=120)


class PatchIn(BaseModel):
    baslangic: float | None = None
    bitis: float | None = None
    icerik_turu: str | None = None
    ayarlar: SettingsIn | None = None
    secili: list[int] | None = Field(default=None, max_length=10)


BUSY = ("fikir_hazirlaniyor",)


@router.patch("/sarki-videolari/{vid}")
def patch_video(vid: int, body: PatchIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    v = _get(s, vid)
    song = s.get(Song, v.song_id)
    fields = body.model_fields_set
    if ("baslangic" in fields or "bitis" in fields or "icerik_turu" in fields) and v.status in BUSY:
        raise HTTPException(409, "Yapay zekâ düşünürken kesit ya da tür değiştirilemez")
    if "baslangic" in fields or "bitis" in fields:
        a = body.baslangic if body.baslangic is not None else v.start
        b = body.bitis if body.bitis is not None else v.end
        _check_len(s, a, b, float(song.duration or 0))
        v.start, v.end = round(a, 2), round(b, 2)
    if body.icerik_turu is not None:
        if body.icerik_turu not in project.CONTENT_TYPES:
            raise HTTPException(422, "Bilinmeyen içerik türü")
        v.content_type = body.icerik_turu
    if body.ayarlar is not None:
        new = dict(v.settings or {})
        for k, val in body.ayarlar.model_dump(exclude_unset=True).items():
            if k == "stil_id" and val is not None:
                p = s.get(StylePreset, val)
                if p is None or p.kind != "soz":
                    raise HTTPException(422, "Söz stili bulunamadı")
            if k == "renk_havasi" and val not in (None, "otomatik"):
                if s.scalar(select(StylePreset.id).where(StylePreset.kind == "renk", StylePreset.name == val)) is None:
                    raise HTTPException(422, "Renk havası bulunamadı")
            if k in ("efekt", "hareket") and val not in (None, "otomatik"):
                if s.scalar(select(StylePreset.id).where(StylePreset.kind == k, StylePreset.name == val)) is None:
                    raise HTTPException(422, f"{'Efekt' if k == 'efekt' else 'Kamera hareketi'} bulunamadı")
            if k == "soz_ayarlari" and val is not None:
                val = {kk: vv for kk, vv in val.items() if kk in project.SOZ_OVERRIDES}
            new[k] = val
        v.settings = new
    if body.secili is not None:
        n = len(v.ideas or [])
        v.selected = sorted({i for i in body.secili if 0 <= i < n})
    audit(s, request, "sarki_videosu_duzenle", {"video_id": vid, "alanlar": sorted(fields)})
    return _out(v, song, s)


class IdeaIn(BaseModel):
    baslik: str = Field(default="", max_length=200)
    fikir: str = Field(default="", max_length=2000)
    format_adi: str = Field(default="", max_length=200)
    atmosfer: str = Field(default="", max_length=2000)
    sahneler: list[str] = Field(default_factory=list, max_length=10)
    renk_paleti: str = Field(default="", max_length=500)
    akis: str = Field(default="", max_length=2000)
    ilk_saniye: str = Field(default="", max_length=1000)
    kanca_yazisi: str = Field(default="", max_length=120)
    stil_adi: str = Field(default="", max_length=120)
    renk_havasi: str = Field(default="", max_length=120)
    gecis_olcu: int = Field(default=4, ge=0, le=16)
    hedef_kitle: str = Field(default="", max_length=500)
    neden_tutar: str = Field(default="", max_length=2000)
    arama_kelimeleri: list[str] = Field(default_factory=list, max_length=8)


@router.put("/sarki-videolari/{vid}/fikirler/{sira}")
def edit_idea(vid: int, sira: int, body: IdeaIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Fikri elle düzeltir (yapay zekâ çağrılmaz, ücretsiz)."""
    v = _get(s, vid)
    if v.status in BUSY:
        raise HTTPException(409, "Yapay zekâ düşünürken fikirler değiştirilemez")
    ideas = [concepts.normalize_idea(x) for x in (v.ideas or [])]
    if not 0 <= sira < len(ideas):
        raise HTTPException(404, "Fikir bulunamadı")
    d = body.model_dump()
    d["arama_kelimeleri"] = [k.strip()[:60] for k in d["arama_kelimeleri"] if k.strip()]
    d["sahneler"] = [x.strip() for x in d["sahneler"] if x.strip()]
    d["gecis_olcu"] = min(concepts.GECIS_OLCU, key=lambda x: abs(x - d["gecis_olcu"]))
    ideas[sira] = {**ideas[sira], **d}
    v.ideas = ideas
    audit(s, request, "sarki_videosu_fikir_duzenle", {"video_id": vid, "sira": sira})
    return _out(v, s.get(Song, v.song_id), s)


@router.post("/sarki-videolari/{vid}/fikirler")
def add_manual_idea(vid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Kullanıcının kendi yazacağı boş bir fikir ekler ve seçer."""
    v = _get(s, vid)
    if v.status in BUSY:
        raise HTTPException(409, "Yapay zekâ düşünürken fikir eklenemez")
    first = s.scalar(select(StylePreset.name).where(StylePreset.kind == "soz").order_by(StylePreset.id)) or ""
    ideas = [concepts.normalize_idea(x) for x in (v.ideas or [])]
    if len(ideas) >= 10:
        raise HTTPException(409, "En fazla 10 fikir olabilir")
    ideas.append(concepts.normalize_idea({"baslik": "Kendi fikrim", "stil_adi": first}))
    v.ideas = ideas
    v.selected = sorted({*(v.selected or []), len(ideas) - 1})
    if v.status == "taslak":
        v.status = "fikir_hazir"
    audit(s, request, "sarki_videosu_fikir_ekle", {"video_id": vid})
    return _out(v, s.get(Song, v.song_id), s)


class AskIn(BaseModel):
    mesaj: str = Field(default="", max_length=2000)
    sira: int | None = Field(default=None, ge=0, le=20)   # verilirse yalnızca o fikir yenilenir/düzeltilir


@router.post("/sarki-videolari/{vid}/fikir")
def ask_ideas(vid: int, body: AskIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Yapay zekâdan fikir ister (yerel: ücretsiz; Claude: birkaç sent, bütçe limiti işten önce kontrol edilir)."""
    v = _get(s, vid)
    song = s.get(Song, v.song_id)
    if concepts.ai_settings(s)["saglayici"] == "claude" and (not song.external_ai_allowed or song.is_unreleased):
        raise HTTPException(409, "Bu şarkı için dış servis (Claude) izni kapalı; Ayarlar'dan yerel yapay zekâyı seçebilirsiniz")
    if v.status in BUSY:
        raise HTTPException(409, "Yapay zekâ zaten düşünüyor")
    j = _job(s, "sarki_fikir", "video_id", vid)
    if j and j.status in queue.ACTIVE:
        raise HTTPException(409, "Yapay zekâ zaten düşünüyor")
    if body.sira is not None and body.sira >= len(v.ideas or []):
        raise HTTPException(404, "Fikir bulunamadı")
    if body.mesaj.strip():
        v.chat = [*list(v.chat or []), {"rol": "kullanici", "metin": body.mesaj.strip(), "sira": body.sira,
                                        "zaman": datetime.now(timezone.utc).isoformat()}]
    v.status, v.error = "fikir_hazirlaniyor", None
    payload = {"video_id": vid} if body.sira is None else {"video_id": vid, "sira": body.sira}
    job = queue.enqueue(s, "sarki_fikir", payload, created_by=actor(request), max_attempts=2)
    audit(s, request, "sarki_videosu_fikir", {"video_id": vid, "sira": body.sira})
    return {"is_id": job.id}


class PickIn(BaseModel):
    sira: int = Field(ge=0, le=20)


@router.post("/sarki-videolari/{vid}/fikir-sec")
def pick_idea(vid: int, body: PickIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Eski uyumluluk: tek fikri seçer (yeni ekran PATCH secili kullanır)."""
    v = _get(s, vid)
    if body.sira >= len(v.ideas or []):
        raise HTTPException(404, "Fikir bulunamadı")
    v.selected = sorted({*(v.selected or []), body.sira})
    audit(s, request, "sarki_videosu_fikir_sec", {"video_id": vid, "sira": body.sira})
    return _out(v, s.get(Song, v.song_id), s)


class ProduceIn(BaseModel):
    adetler: dict[str, int] | None = None     # {"<fikir sırası>": adet}; verilmezse seçili her fikirden 1 (arac motoruyla)
    arac: str = Field(default="telifsiz", pattern="^(telifsiz|runway)$")
    # Motor başına fikir adetleri: {"telifsiz": {"0": 3}, "runway": {"0": 2}}. Verilirse adetler/arac yerine kullanılır.
    motor_adetleri: dict[str, dict[str, int]] | None = None
    # Runway videosu varsa kullanıcının ekranda gördüğü ve onayladığı tahmini tutar; gerçek tahmin bunu aşarsa parti açılmaz.
    onaylanan_tutar_usd: float | None = Field(default=None, ge=0)
    istek_anahtari: str | None = Field(default=None, min_length=8, max_length=64)   # aynı istek iki kez parti açmasın


class EstimateIn(BaseModel):
    motor_adetleri: dict[str, dict[str, int]]


def _engine_counts(s: Session, v: SongVideo, ideas: list[dict], sel: list[int], body_counts: dict | None,
                   fallback: dict[str, int] | None, fallback_engine: str) -> dict[str, dict[int, int]]:
    cap = int(_cfg(s).get("fikir_basina_azami_adet", 10))
    raw = body_counts if body_counts is not None else {fallback_engine: {str(i): (fallback or {}).get(str(i), 1) for i in sel}}
    out: dict[str, dict[int, int]] = {}
    for eng, m in raw.items():
        if eng not in engines.ENGINES:
            raise HTTPException(422, f"Bilinmeyen üretim motoru: {eng}")
        c = {i: max(0, min(cap, int((m or {}).get(str(i), 0)))) for i in sel}
        if sum(c.values()):
            out[eng] = c
    return out


def _runway_groups(s: Session, v: SongVideo, ideas: list[dict], counts: dict[int, int]) -> list[tuple[str, int]]:
    settings = project.merged(v.content_type or "lyrics", v.settings, _cfg(s))
    rc = engines.runway_cfg(s)
    return [(engines.shape(v.content_type, settings, ideas[i], rc), n) for i, n in counts.items() if n]


def _engine_errors(s: Session, wanted: dict[str, dict[int, int]]) -> None:
    st = {e["id"]: e for e in engines.status(s)}
    for eng in wanted:
        if not st[eng]["acik"]:
            raise HTTPException(409, f"{st[eng]['ad']} kullanılamıyor: {st[eng]['neden']}")


@router.get("/uretim-motorlari")
def engine_list(s: Session = Depends(get_session, scope="function")) -> dict:
    """Üretim motorları ve Runway bütçe durumu (anahtar gösterilmez)."""
    return {"motorlar": engines.status(s), "runway_butce": engines.budget(s)}


@router.post("/sarki-videolari/{vid}/maliyet")
def estimate_cost(vid: int, body: EstimateIn, s: Session = Depends(get_session, scope="function")) -> dict:
    """Başlatmadan önce özet: motor başına adet ve Runway'in tahmini tutarı. Hiçbir ücretli işlem yapmaz."""
    v = _get(s, vid)
    ideas = [concepts.normalize_idea(x) for x in (v.ideas or [])]
    sel = [i for i in (v.selected or []) if i < len(ideas)]
    wanted = _engine_counts(s, v, ideas, sel, body.motor_adetleri, None, "telifsiz")
    out = {"motorlar": {e: sum(c.values()) for e, c in wanted.items()}, "toplam": sum(sum(c.values()) for c in wanted.values()),
           "runway": None, "sure": round(float(v.end - v.start), 1) if v.start is not None and v.end is not None else None}
    if "runway" in wanted and v.start is not None and v.end is not None:
        out["runway"] = engines.plan_batch(s, float(v.end - v.start), _runway_groups(s, v, ideas, wanted["runway"]))
    return out


def _new_items(s: Session, batch: ProductionBatch, entries: list[tuple[int | None, dict, int]], settings: dict,
               base: dict, who: str | None, previous_by_idea: dict | None = None, k0: int = 0) -> list[int]:
    """entries: (fikir sırası, fikir, adet). Her video için çeşitlilik planı çıkarılır ve iş adil sırayla kuyruğa girer.
    Runway videosunun tahmini tutarı oluşturulurken ayrılır (rezerve)."""
    cfg = _cfg(s)
    opts = variety.options(s)
    ids, k = [], k0
    for idx, idea, n in entries:
        prev = (previous_by_idea or {}).get(idx)
        if prev is None:
            prev = variety.existing_plans(s, base.get("project_id"), idx)
        plans = variety.make_plans(opts, settings, idea, n, prev, vary=bool(cfg.get("cesitlilik_acik", True)),
                                   seed=batch.id * 1009 + (idx or 0))
        for plan in plans:
            it = ProductionItem(**base, batch_id=batch.id, idea_index=idx, idea=idea, settings=settings, plan=plan,
                                status="sirada", created_by=who)
            if base.get("engine") == "runway":
                it.ai = engines.init_ai(s, base["model"], idea, float(base["end"] - base["start"]),
                                        engines.shape(base["content_type"], settings, idea, engines.runway_cfg(s)))
            s.add(it)
            s.flush()
            queue.enqueue(s, "uretim_ogesi", {"item_id": it.id, "parti_id": batch.id, "adil_sira": k}, created_by=who)
            ids.append(it.id)
            k += 1
    batch.total = int(batch.total or 0) + len(ids)
    return ids


@router.post("/sarki-videolari/{vid}/uret")
def produce(vid: int, body: ProduceIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Seçili fikirlerin her biri için (istenen adet kadar) ayrı video üretimi başlatır: bir üretim partisi.
    Aynı istek anahtarıyla ikinci kez gelirse yeni parti açılmaz (çift tıklama). Telifsiz görüntülerle üretim ücretsizdir."""
    if body.istek_anahtari:
        old = s.scalar(select(ProductionBatch).where(ProductionBatch.request_key == body.istek_anahtari))
        if old is not None:
            ids = list(s.scalars(select(ProductionItem.id).where(ProductionItem.batch_id == old.id)))
            return {"parti_id": old.id, "uretimler": ids, "toplam": len(ids), "tahmini_maliyet_usd": 0.0, "tekrar": True}
    v = _get(s, vid)
    if v.status in BUSY:
        raise HTTPException(409, "Yapay zekâ düşünürken üretim başlatılamaz")
    ideas = [concepts.normalize_idea(x) for x in (v.ideas or [])]
    sel = [i for i in (v.selected or []) if i < len(ideas)]
    if not sel:
        raise HTTPException(409, "Önce en az bir fikir seçin")
    cfg = _cfg(s)
    wanted = _engine_counts(s, v, ideas, sel, body.motor_adetleri, body.adetler, body.arac)
    if not wanted:
        raise HTTPException(422, "Üretilecek video adedi 0")
    _engine_errors(s, wanted)
    for i in sel:
        if wanted.get("telifsiz", {}).get(i) and not ideas[i].get("arama_kelimeleri"):
            raise HTTPException(422, f"{i + 1}. fikirde en az bir görüntü arama kelimesi olmalı")
    settings = project.merged(v.content_type or "lyrics", v.settings, cfg)
    if project.shows_lyrics(settings):
        # Sözler ancak senkron (satırların zamanı) varsa yazılabilir; yoksa sessizce sözsüz video üretmek yerine durdur.
        sync = s.get(LyricsSync, v.song_id)
        if not sync or not sync.lines:
            raise HTTPException(409, "Bu şarkının sözleri senkronlanmamış, video sözsüz çıkardı. Önce Müzik Kütüphanesi'nde "
                                     "şarkının sözlerini girip senkronlayın.")
        if not segment.lines_in(sync.lines, float(v.start), float(v.end)):
            raise HTTPException(409, "Seçili kesitte söylenen söz yok (ör. müzik girişi). Sözlü bir bölüm seçin.")
    rw = None
    if "runway" in wanted:
        rw = engines.plan_batch(s, float(v.end - v.start), _runway_groups(s, v, ideas, wanted["runway"]))
        if rw["neden"]:
            raise HTTPException(409, rw["neden"])
        if body.onaylanan_tutar_usd is None or rw["toplam_usd"] > float(body.onaylanan_tutar_usd) + 0.005:
            raise HTTPException(409, f"Runway tutarı onaylanmadı ya da değişti (yaklaşık {rw['toplam_usd']:.2f} $); özeti yeniden onaylayın")
    totals: dict[int, int] = {}
    for c in wanted.values():
        for i, n in c.items():
            totals[i] = totals.get(i, 0) + n
    batch = ProductionBatch(artist_id=v.artist_id, project_id=v.id, song_id=v.song_id, request_key=body.istek_anahtari,
                            content_type=v.content_type or "lyrics", engine=next(iter(wanted)) if len(wanted) == 1 else "karma",
                            requested={str(i): n for i, n in totals.items() if n}, start=v.start, end=v.end,
                            created_by=actor(request), total=0)
    s.add(batch)
    s.flush()
    created: list[int] = []
    for eng, c in wanted.items():
        base = {"artist_id": v.artist_id, "project_id": v.id, "song_id": v.song_id, "start": v.start, "end": v.end,
                "content_type": v.content_type or "lyrics", "engine": eng, "model": rw["model"] if eng == "runway" else None}
        created += _new_items(s, batch, [(i, ideas[i], c[i]) for i in sel if c.get(i)], settings, base, actor(request), k0=len(created))
    cost = rw["toplam_usd"] if rw else 0.0
    audit(s, request, "sarki_videosu_uret", {"video_id": vid, "parti_id": batch.id, "adet": len(created),
                                             "motorlar": {e: sum(c.values()) for e, c in wanted.items()}, "tahmini_usd": cost})
    return {"parti_id": batch.id, "uretimler": created, "toplam": len(created), "tahmini_maliyet_usd": cost}


@router.delete("/sarki-videolari/{vid}")
def delete_video(vid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Taslağı siler. Üretilmiş videolar silinmez (Onay Merkezi'nde kalır)."""
    v = _get(s, vid)
    if v.status in BUSY:
        raise HTTPException(409, "Şu an bir işlem sürüyor")
    for p in (v.output_path, v.thumb_path):
        if p and not s.scalar(select(ProductionItem.id).where(ProductionItem.output_path == p)):
            Path(p).unlink(missing_ok=True)
    s.delete(v)
    audit(s, request, "sarki_videosu_sil", {"video_id": vid})
    return {"silindi": True}


def _file(path: str | None, media_type: str, download_name: str | None = None) -> FileResponse:
    if not path or not Path(path).exists():
        raise HTTPException(404, "Henüz hazır değil")
    return FileResponse(path, media_type=media_type, filename=download_name, headers={"Cache-Control": "private, max-age=60"})


# ---- Üretimler (her biri tek video) ----

def _item(s: Session, iid: int) -> ProductionItem:
    it = s.get(ProductionItem, iid)
    if it is None:
        raise HTTPException(404, "Üretim bulunamadı")
    return it


@router.get("/uretimler")
def list_items(durum: str | None = None, sarki_id: int | None = None, proje_id: int | None = None, arac: str | None = None,
               icerik_turu: str | None = None, limit: int = 200, s: Session = Depends(get_session, scope="function")) -> dict:
    stmt = select(ProductionItem, Song.title).join(Song, Song.id == ProductionItem.song_id)
    if durum:
        stmt = stmt.where(ProductionItem.status.in_(durum.split(",")))
    if sarki_id:
        stmt = stmt.where(ProductionItem.song_id == sarki_id)
    if proje_id:
        stmt = stmt.where(ProductionItem.project_id == proje_id)
    if arac:
        stmt = stmt.where(ProductionItem.engine == arac)
    if icerik_turu:
        stmt = stmt.where(ProductionItem.content_type == icerik_turu)
    rows = s.execute(stmt.order_by(ProductionItem.id.desc()).limit(max(1, min(500, limit)))).all()
    counts = dict(s.execute(select(ProductionItem.status, func.count()).group_by(ProductionItem.status)).all())
    active = {it.id for it, _ in rows if it.status in ("sirada", "uretiliyor")}
    return {"sayilar": counts,
            "ogeler": [_item_out(it, title, _job(s, "uretim_ogesi", "item_id", it.id) if it.id in active else None) for it, title in rows]}


@router.get("/uretimler/{iid}")
def get_item(iid: int, s: Session = Depends(get_session, scope="function")) -> dict:
    it = _item(s, iid)
    song = s.get(Song, it.song_id)
    return _item_out(it, song.title if song else None, _job(s, "uretim_ogesi", "item_id", iid))


class DecisionIn(BaseModel):
    karar: str = Field(pattern="^(onayla|reddet|geri_al)$")
    not_: str | None = Field(default=None, alias="not", max_length=1000)
    nedenler: list[str] | None = Field(default=None, max_length=10)


@router.post("/uretimler/{iid}/karar")
def decide_item(iid: int, body: DecisionIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    it = _item(s, iid)
    if it.status not in ("hazir", "onaylandi", "reddedildi") or not it.output_path:
        raise HTTPException(409, "Video henüz hazır değil")
    it.status = DECISIONS[body.karar]
    it.decision_note = body.not_
    it.decision_reasons = [x.strip()[:120] for x in (body.nedenler or []) if x.strip()] if body.karar != "geri_al" else None
    it.decided_by, it.decided_at = (actor(request), datetime.now(timezone.utc)) if body.karar != "geri_al" else (None, None)
    audit(s, request, f"uretim_{body.karar}", {"uretim_id": iid, "not": body.not_, "nedenler": it.decision_reasons})
    return {"durum": it.status}


@router.post("/uretimler/{iid}/onaya-gonder")
def send_to_review(iid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Kalite kontrolden kalan (Elenenler) videoyu yine de Onay Merkezi'ne gönderir."""
    it = _item(s, iid)
    if it.status != "elendi" or not it.output_path:
        raise HTTPException(409, "Yalnızca elenen videolar onaya gönderilebilir")
    it.status = "hazir"
    audit(s, request, "uretim_onaya_gonder", {"uretim_id": iid})
    return {"durum": it.status}


def cancel_production(s: Session, it: ProductionItem) -> None:
    """Videoyu iptal eder; Runway'de süren görevleri de ayrı bir işle durdurur (boşuna ücret işlemesin)."""
    j = _job(s, "uretim_ogesi", "item_id", it.id)
    if j and j.status in queue.ACTIVE:
        queue.request_cancel(s, j)
    it.status, it.finished_at = "iptal", datetime.now(timezone.utc)
    if it.engine == "runway" and any(t.get("durum") in ("PENDING", "THROTTLED", "RUNNING") for t in (it.ai or {}).get("gorevler") or []):
        queue.enqueue(s, "runway_iptal", {"item_id": it.id}, priority=10)


def retry_runway(s: Session, it: ProductionItem, approved: float | None) -> float:
    """Hata vermiş/iptal edilmiş Runway videosunu yeniden başlatmadan önce ek tutarı kontrol eder ve ayırır."""
    new, extra = engines.resume_cost(it, engines.runway_cfg(s))
    st = {e["id"]: e for e in engines.status(s)}["runway"]
    if extra > 0 and not st["acik"]:
        raise HTTPException(409, f"Runway kullanılamıyor: {st['neden']}")
    reason = engines.check(s, extra, batch_id=it.batch_id, exclude_id=it.id) if extra > 0 else None
    if reason:
        raise HTTPException(409, reason)
    if extra > 0 and (approved is None or extra > approved + 0.005):
        raise HTTPException(409, f"Bu video için yaklaşık {extra:.2f} $ daha harcanacak; onaylayın")
    it.ai = new
    return extra


@router.get("/uretimler/{iid}/tekrar-maliyet")
def retry_cost(iid: int, s: Session = Depends(get_session, scope="function")) -> dict:
    """Yeniden üretmenin tahmini Runway tutarı (ücretsiz hesap)."""
    it = _item(s, iid)
    if it.engine != "runway":
        return {"usd": 0.0}
    if it.status in ("hata", "iptal"):
        return {"usd": engines.resume_cost(it, engines.runway_cfg(s))[1], "devam": True}
    model = (it.ai or {}).get("model") or it.model or "gen4.5"
    single = (it.ai or {}).get("bicim") or engines.shape(it.content_type, project.merged(it.content_type, it.settings, _cfg(s)),
                                                         concepts.normalize_idea(it.idea), engines.runway_cfg(s))
    return {"usd": engines.estimate(model, float(it.end - it.start), single, engines.runway_cfg(s))["usd"], "devam": False}


@router.post("/uretimler/{iid}/iptal")
def cancel_item(iid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    it = _item(s, iid)
    if it.status not in ("sirada", "uretiliyor"):
        raise HTTPException(409, "Yalnızca sırada ya da üretilmekte olan videolar iptal edilebilir")
    cancel_production(s, it)
    audit(s, request, "uretim_iptal", {"uretim_id": iid})
    return {"durum": it.status}


@router.post("/uretimler/{iid}/tekrar")
def retry_item(iid: int, request: Request, onay_usd: float | None = None, s: Session = Depends(get_session, scope="function")) -> dict:
    """Başarısız ya da iptal edilen videoyu yeniden üretir; bitmiş (ör. reddedilmiş) videodan aynı fikirle yeni bir varyasyon üretir."""
    it = _item(s, iid)
    if it.status in ("sirada", "uretiliyor"):
        raise HTTPException(409, "Bu video zaten sırada")
    j = _job(s, "uretim_ogesi", "item_id", iid)
    if j and j.status in queue.ACTIVE:
        raise HTTPException(409, "Bu video zaten sırada")
    if it.status in ("hata", "iptal"):
        if it.engine == "runway":
            retry_runway(s, it, onay_usd)
        it.status, it.error, it.started_at, it.finished_at = "sirada", None, None, None
        queue.enqueue(s, "uretim_ogesi", {"item_id": iid, "parti_id": it.batch_id, "adil_sira": 0}, created_by=actor(request))
        audit(s, request, "uretim_tekrar", {"uretim_id": iid})
        return {"uretim_id": iid, "parti_id": it.batch_id}
    batch = ProductionBatch(artist_id=it.artist_id, project_id=it.project_id, song_id=it.song_id, kind="varyasyon",
                            content_type=it.content_type, engine=it.engine, requested={str(it.idea_index): 1},
                            start=it.start, end=it.end, created_by=actor(request))
    s.add(batch)
    s.flush()
    base = {"artist_id": it.artist_id, "project_id": it.project_id, "song_id": it.song_id, "start": it.start, "end": it.end,
            "content_type": it.content_type, "engine": it.engine, "model": it.model}
    if it.engine == "runway":
        need = retry_cost(iid, s)["usd"]
        st = {e["id"]: e for e in engines.status(s)}["runway"]
        if not st["acik"]:
            raise HTTPException(409, f"Runway kullanılamıyor: {st['neden']}")
        reason = engines.check(s, need)
        if reason:
            raise HTTPException(409, reason)
        if onay_usd is None or need > onay_usd + 0.005:
            raise HTTPException(409, f"Bu varyasyon yaklaşık {need:.2f} $ tutacak; onaylayın")
        base["model"] = (it.ai or {}).get("model") or it.model or "gen4.5"
    prev = variety.existing_plans(s, it.project_id, it.idea_index) if it.project_id else [it.plan or {}]
    ids = _new_items(s, batch, [(it.idea_index, it.idea, 1)], it.settings or {}, base, actor(request), {it.idea_index: prev})
    audit(s, request, "uretim_varyasyon", {"uretim_id": iid, "yeni_id": ids[0]})
    return {"uretim_id": ids[0], "parti_id": batch.id}


@router.delete("/uretimler/{iid}")
def delete_item(iid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    it = _item(s, iid)
    if it.status in ("sirada", "uretiliyor"):
        raise HTTPException(409, "Önce iptal edin")
    for p in (it.output_path, it.thumb_path):
        if p:
            Path(p).unlink(missing_ok=True)
    if it.ai:
        import shutil
        shutil.rmtree(storage.ai_scene_dir(it.id), ignore_errors=True)
    s.delete(it)
    audit(s, request, "uretim_sil", {"uretim_id": iid})
    return {"silindi": True}


@router.get("/uretimler/{iid}/video")
def item_video(iid: int, indir: bool = False, s: Session = Depends(get_session, scope="function")) -> FileResponse:
    it = _item(s, iid)
    return _file(it.output_path, "video/mp4", f"sefo_video_{iid}.mp4" if indir else None)


@router.get("/uretimler/{iid}/kucuk-resim")
def item_thumb(iid: int, s: Session = Depends(get_session, scope="function")) -> FileResponse:
    return _file(_item(s, iid).thumb_path, "image/jpeg")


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
def style_preview(body: PreviewIn, s: Session = Depends(get_session, scope="function")) -> Response:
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
def list_formats(s: Session = Depends(get_session, scope="function")) -> list[dict]:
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
def add_format(body: FormatIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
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
def patch_format(fid: int, body: FormatPatch, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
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
def delete_format(fid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    f = s.get(ViralFormat, fid)
    if f is None:
        raise HTTPException(404, "Format bulunamadı")
    s.delete(f)
    audit(s, request, "viral_format_sil", {"format_id": fid})
    return {"silindi": True}
