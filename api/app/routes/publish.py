"""Yayın Merkezi uç noktaları. Gönderim yalnızca kişinin isteğiyle (POST /gonder) başlar."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import publish, settings_store
from ..access import require_access
from ..db import get_session
from ..deps import actor, audit
from ..models import Clip, MediaFile, ProductionItem, Publication, Song

router = APIRouter(prefix="/api/yayin", dependencies=[Depends(require_access)])
S = Depends(get_session, scope="function")


def _pub(p: Publication) -> dict:
    return {"id": p.id, "tur": p.kind, "video_id": p.ref_id, "platform": p.platform, "mod": p.mode, "durum": p.status,
            "aciklama": p.caption, "baglanti": p.permalink, "hata": p.error, "kim": p.created_by,
            "tarih": p.created_at.isoformat() if p.created_at else None,
            "bitis": p.done_at.isoformat() if p.done_at else None}


@router.get("/durum")
def status(s: Session = S) -> dict:
    c = settings_store.get_section(s, "yayin")
    return {"instagram": {**publish.ig_status(), "acik": bool(c.get("instagram_acik", False)),
                          "mod": c.get("instagram_mod", "deneme"), "sinir": int(c.get("instagram_gunluk_sinir", 3)),
                          "kullanilan": publish.used_today(s, "instagram")},
            "tiktok": {**publish.tt_status(), "acik": bool(c.get("tiktok_acik", False)),
                       "sinir": int(c.get("tiktok_gunluk_sinir", 3)), "kullanilan": publish.used_today(s, "tiktok")},
            "varsayilan_aciklama": c.get("varsayilan_aciklama", "")}


@router.get("/adaylar")
def candidates(s: Session = S) -> list[dict]:
    """Onaylanmış videolar ve her platformdaki son gönderim durumu."""
    pubs: dict[tuple[str, int], dict[str, dict]] = {}
    for p in s.scalars(select(Publication).order_by(Publication.id)):
        pubs.setdefault((p.kind, p.ref_id), {})[p.platform] = _pub(p)
    out = []
    for c in s.scalars(select(Clip).where(Clip.status == "onaylandi").order_by(Clip.decided_at.desc().nullslast())):
        m = s.get(MediaFile, c.media_id)
        where = " · ".join(x for x in (m.city, m.concert_date) if x) if m else ""
        out.append({"tur": "kesit", "id": c.id, "baslik": f"Konser kesiti{' — ' + where if where else ''}",
                    "sure": round(c.end - c.start), "video": f"/api/kesitler/{c.id}/video",
                    "kucuk_resim": f"/api/kesitler/{c.id}/kucuk-resim", "gonderimler": pubs.get(("kesit", c.id), {})})
    for it in s.scalars(select(ProductionItem).where(ProductionItem.status == "onaylandi").order_by(ProductionItem.id.desc())):
        song = s.get(Song, it.song_id)
        out.append({"tur": "uretim", "id": it.id, "baslik": f"Şarkı videosu — {song.title if song else ''}",
                    "sure": round(it.end - it.start), "video": f"/api/uretimler/{it.id}/video",
                    "kucuk_resim": f"/api/uretimler/{it.id}/kucuk-resim", "gonderimler": pubs.get(("uretim", it.id), {})})
    return out


class SendIn(BaseModel):
    tur: str = Field(pattern="^(kesit|uretim)$")
    id: int
    platform: str = Field(pattern="^(instagram|tiktok)$")
    aciklama: str = Field(default="", max_length=2200)
    mod: str | None = Field(default=None, pattern="^(deneme|normal)$")


@router.post("/gonder")
def send(body: SendIn, request: Request, s: Session = S) -> dict:
    try:
        p = publish.request_publish(s, body.tur, body.id, body.platform, body.aciklama, body.mod, actor(request))
    except publish.PublishError as e:
        raise HTTPException(409, str(e)) from e
    audit(s, request, f"yayin_{body.platform}", {"tur": body.tur, "id": body.id, "mod": p.mode})
    return _pub(p)


@router.get("/gecmis")
def history(s: Session = S) -> list[dict]:
    return [_pub(p) for p in s.scalars(select(Publication).order_by(Publication.id.desc()).limit(100))]


class TokenIn(BaseModel):
    anahtar: str = Field(min_length=20, max_length=4000)
    hesap_id: str | None = Field(default=None, pattern=r"^[0-9]{5,30}$")


@router.post("/instagram/baglan")
def ig_connect(body: TokenIn, request: Request, s: Session = S) -> dict:
    try:
        st = publish.ig_connect(body.anahtar, body.hesap_id)
    except publish.PublishError as e:
        raise HTTPException(422, str(e)) from e
    audit(s, request, "instagram_baglandi", {"kullanici": st.get("kullanici")})
    return st


@router.delete("/instagram")
def ig_disconnect(request: Request, s: Session = S) -> dict:
    publish.delete_secret("instagram")
    audit(s, request, "instagram_baglanti_kaldirildi", {})
    return {"bagli": False}


@router.get("/tiktok/baglan")
def tt_connect() -> dict:
    try:
        return {"adres": publish.tt_auth_url()}
    except publish.PublishError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/tiktok/geri-donus")
def tt_callback(request: Request, code: str = "", state: str = "", error: str = "", s: Session = S):
    if error or not code:
        return RedirectResponse("/yayin-merkezi?tiktok=iptal", status_code=303)
    try:
        publish.tt_callback(code, state)
    except publish.PublishError:
        return RedirectResponse("/yayin-merkezi?tiktok=hata", status_code=303)
    audit(s, request, "tiktok_baglandi", {})
    return RedirectResponse("/yayin-merkezi?tiktok=baglandi", status_code=303)


@router.delete("/tiktok")
def tt_disconnect(request: Request, s: Session = S) -> dict:
    publish.delete_secret("tiktok")
    audit(s, request, "tiktok_baglanti_kaldirildi", {})
    return {"bagli": False}
