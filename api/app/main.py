"""SEFO OS API."""

import logging
from urllib.parse import unquote
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import access, costs, settings_store
from .config import env
from .db import get_session
from .jobs import queue
from .jobs import registry  # noqa: F401 — iş türlerini kaydeder
from .jobs.handlers import HANDLERS, LABELS
from .routes import clips as clip_routes, drive as drive_routes, media, production, runway as runway_routes, song_videos, songs, uploads
from .routes import publish as publish_routes
from .models import AppSetting, AuditLog, CostEntry, Job, StylePreset
from .startup import init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="SEFO OS", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

# ---------------------------------------------------------------- erişimsiz uç noktalar

@app.get("/api/saglik")
def health(s: Session = Depends(get_session, scope="function")) -> dict:
    s.execute(select(1))
    return {"durum": "ok"}


@app.get("/api/yayin-dosya/{token}")
def publish_file(token: str):
    """Instagram'ın gönderilen videoyu indirebilmesi için geçici bağlantı: tek videoya özel, gönderim sürerken ve
    en fazla Ayarlar'daki süre kadar geçerli. Erişim çerezi gerektirmez (Instagram'ın sunucusu okur)."""
    from fastapi.responses import FileResponse

    from . import publish
    path = publish.public_file(token)
    if path is None:
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type="video/mp4")


@app.get("/g/{code}")
def enter(code: str, s: Session = Depends(get_session, scope="function")):
    """Gizli bağlantı: geçerliyse erişim çerezini yazar ve ana sayfaya yönlendirir."""
    if not access.is_valid(s, code):
        raise HTTPException(status_code=404)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(access.COOKIE_NAME, code, max_age=access.COOKIE_MAX_AGE, httponly=True,
                    secure=env().cookie_secure, samesite="lax", path="/")
    return resp


# ---------------------------------------------------------------- erişim gerektiren uç noktalar

api = APIRouter(prefix="/api", dependencies=[Depends(access.require_access)])


def _actor(request: Request) -> str | None:
    """İsteğe bağlı 'ad' bilgisi (hesap yok; arayüz kullanıcının yazdığı adı başlıkta gönderir)."""
    # Türkçe karakterler başlıkta URL-kodlu gelir.
    name = unquote(request.headers.get("x-sefo-ad", "")).strip()
    return name[:120] or None


def _audit(s: Session, request: Request, action: str, detail: dict | None = None) -> None:
    s.add(AuditLog(actor=_actor(request), action=action, detail=detail or {}))


@api.get("/erisim/kontrol")
def access_check() -> dict:
    return {"ok": True}


@api.post("/erisim/yenile")
def access_rotate(request: Request, s: Session = Depends(get_session, scope="function")):
    """Yeni gizli bağlantı üretir. Eski bağlantı ve onunla açılmış tüm tarayıcılar hemen geçersiz olur.
    Yeni bağlantıyla bu tarayıcıya da yeni çerez yazılır."""
    code = access.rotate_code(s)
    _audit(s, request, "erisim_baglantisi_yenilendi")
    resp = JSONResponse({"baglanti": access.link_for(code)})
    resp.set_cookie(access.COOKIE_NAME, code, max_age=access.COOKIE_MAX_AGE, httponly=True,
                    secure=env().cookie_secure, samesite="lax", path="/")
    return resp


# ---- Ayarlar

@api.get("/ayarlar")
def settings_list(s: Session = Depends(get_session, scope="function")) -> dict:
    labels = settings_store.section_labels()
    sections: dict[str, dict] = {}
    for row in s.scalars(select(AppSetting).order_by(AppSetting.section, AppSetting.key)):
        sec = sections.setdefault(row.section, {"bolum": row.section, "baslik": labels.get(row.section, row.section), "ayarlar": []})
        sec["ayarlar"].append({"anahtar": row.key, "deger": row.value, "aciklama": row.label})
    order = list(labels)
    return {"bolumler": sorted(sections.values(), key=lambda x: order.index(x["bolum"]) if x["bolum"] in order else 999)}


class SettingUpdate(BaseModel):
    deger: Any


@api.put("/ayarlar/{key}")
def settings_update(key: str, body: SettingUpdate, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    row = s.get(AppSetting, key)
    if row is None:
        raise HTTPException(404, "Böyle bir ayar yok")
    old = row.value
    # Türü koru: sayı ayarına yazı girilmesin.
    if isinstance(old, bool):
        if not isinstance(body.deger, bool):
            raise HTTPException(422, "Bu ayar açık/kapalı olmalı")
    elif isinstance(old, (int, float)):
        if isinstance(body.deger, bool) or not isinstance(body.deger, (int, float)):
            raise HTTPException(422, "Bu ayar bir sayı olmalı")
    elif isinstance(old, str) and not isinstance(body.deger, str):
        raise HTTPException(422, "Bu ayar bir metin olmalı")
    elif isinstance(old, list):
        if not isinstance(body.deger, list) or not all(isinstance(x, str) for x in body.deger):
            raise HTTPException(422, "Bu ayar bir liste olmalı")
        body.deger = [x.strip()[:120] for x in body.deger if x.strip()][:50]
    row.value = body.deger
    _audit(s, request, "ayar_degisti", {"anahtar": key, "eski": old, "yeni": body.deger})
    return {"anahtar": key, "deger": row.value}


# ---- Stil ön ayarları

class PresetIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(pattern="^(soz|kurgu|renk|efekt|hareket)$")
    params: dict


def _preset_out(p: StylePreset) -> dict:
    return {"id": p.id, "name": p.name, "kind": p.kind, "params": p.params}


@api.get("/stiller")
def presets_list(s: Session = Depends(get_session, scope="function")) -> list[dict]:
    return [_preset_out(p) for p in s.scalars(select(StylePreset).order_by(StylePreset.kind, StylePreset.id))]


@api.post("/stiller")
def presets_create(body: PresetIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    p = StylePreset(name=body.name, kind=body.kind, params=body.params)
    s.add(p)
    s.flush()
    _audit(s, request, "stil_eklendi", {"id": p.id, "ad": p.name})
    return _preset_out(p)


@api.put("/stiller/{pid}")
def presets_update(pid: int, body: PresetIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    p = s.get(StylePreset, pid)
    if p is None:
        raise HTTPException(404)
    p.name, p.kind, p.params = body.name, body.kind, body.params
    _audit(s, request, "stil_degisti", {"id": pid})
    return _preset_out(p)


@api.delete("/stiller/{pid}")
def presets_delete(pid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    p = s.get(StylePreset, pid)
    if p is None:
        raise HTTPException(404)
    s.delete(p)
    _audit(s, request, "stil_silindi", {"id": pid, "ad": p.name})
    return {"silindi": pid}


# ---- İşler

def _job_out(j: Job) -> dict:
    return {
        "id": j.id, "tur": j.type, "tur_adi": LABELS.get(j.type, j.type), "durum": j.status,
        "ilerleme": float(j.progress or 0), "mesaj": j.message, "hata": j.error,
        "deneme": j.attempts, "azami_deneme": j.max_attempts, "sonuc": j.result,
        "iptal_istendi": j.cancel_requested, "olusturan": j.created_by,
        "olusturma": j.created_at.isoformat() if j.created_at else None,
        "baslangic": j.started_at.isoformat() if j.started_at else None,
        "bitis": j.finished_at.isoformat() if j.finished_at else None,
    }


@api.get("/isler")
def jobs_list(durum: str | None = None, limit: int = 50, s: Session = Depends(get_session, scope="function")) -> dict:
    q = select(Job).order_by(Job.id.desc()).limit(min(limit, 200))
    if durum:
        q = q.where(Job.status == durum)
    counts = dict(s.execute(select(Job.status, func.count()).group_by(Job.status)).all())
    return {"isler": [_job_out(j) for j in s.scalars(q)], "sayilar": counts}


class JobIn(BaseModel):
    tur: str
    veri: dict = {}


@api.post("/isler")
def jobs_create(body: JobIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    if body.tur not in HANDLERS:
        raise HTTPException(422, "Bilinmeyen iş türü")
    j = queue.enqueue(s, body.tur, body.veri, created_by=_actor(request))
    _audit(s, request, "is_olusturuldu", {"id": j.id, "tur": j.type})
    return _job_out(j)


def _get_job(s: Session, jid: int) -> Job:
    j = s.get(Job, jid, with_for_update=True)
    if j is None:
        raise HTTPException(404)
    return j


@api.post("/isler/{jid}/iptal")
def jobs_cancel(jid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    j = _get_job(s, jid)
    if j.status not in queue.ACTIVE:
        raise HTTPException(409, "Bu iş zaten bitmiş")
    queue.request_cancel(s, j)
    _audit(s, request, "is_iptal", {"id": jid})
    return _job_out(j)


@api.post("/isler/{jid}/tekrar")
def jobs_retry(jid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    j = _get_job(s, jid)
    if j.status not in ("failed", "cancelled"):
        raise HTTPException(409, "Yalnızca başarısız ya da iptal edilmiş işler tekrar denenebilir")
    queue.retry(s, j)
    _audit(s, request, "is_tekrar", {"id": jid})
    return _job_out(j)


# ---- Bütçe

@api.get("/butce")
def budget(s: Session = Depends(get_session, scope="function")) -> dict:
    recent = s.scalars(select(CostEntry).order_by(CostEntry.id.desc()).limit(100))
    return {
        "ozet": costs.summary(s),
        "kayitlar": [{"id": c.id, "saglayici": c.provider, "islem": c.operation, "tutar_usd": float(c.amount_usd),
                      "birimler": c.units, "is_id": c.job_id, "tarih": c.created_at.isoformat()} for c in recent],
    }


# ---- İşlem günlüğü

@api.get("/gunluk")
def audit(limit: int = 100, s: Session = Depends(get_session, scope="function")) -> list[dict]:
    rows = s.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 500)))
    return [{"kim": r.actor, "islem": r.action, "detay": r.detail, "tarih": r.created_at.isoformat()} for r in rows]


app.include_router(api)
app.include_router(uploads.router)
app.include_router(songs.router)
app.include_router(media.router)
app.include_router(drive_routes.router)
app.include_router(clip_routes.router)
app.include_router(song_videos.router)
app.include_router(production.router)
app.include_router(runway_routes.router)
app.include_router(publish_routes.router)
