"""Ayarlar > Runway: bağlantı testi, kredi bakiyesi, model listesi ve fiyatlar, harcama geçmişi.

Buradaki çağrıların hiçbiri ücretli değildir (Runway'de görev başlatmaz). Anahtar hiçbir yanıtta gösterilmez.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..access import require_access
from ..db import get_session
from ..deps import audit
from ..models import AppSetting, CostEntry
from ..songvideo import ai_archive, engines, runway

router = APIRouter(prefix="/api/runway", dependencies=[Depends(require_access)])

# Ayar anahtarı → (uç nokta, model) — fiyatlar Runway'in model kataloğundan okunur.
PRICE_KEYS = {
    "fiyat_gen4_5": ("/v1/text_to_video", "gen4.5"),
    "fiyat_gen4_turbo": ("/v1/image_to_video", "gen4_turbo"),
    "fiyat_gen4_image": ("/v1/text_to_image", "gen4_image"),
}


def _spend(s: Session, limit: int = 100) -> list[dict]:
    rows = s.scalars(select(CostEntry).where(CostEntry.provider == "runway").order_by(CostEntry.id.desc()).limit(limit))
    return [{"id": e.id, "tarih": e.created_at.isoformat() if e.created_at else None, "islem": e.operation,
             "usd": round(float(e.amount_usd), 4), "parti_id": (e.units or {}).get("parti_id"),
             "uretim_id": (e.units or {}).get("uretim_id"), "sahne": (e.units or {}).get("sahne"),
             "durum": (e.units or {}).get("durum"), "kredi": (e.units or {}).get("kredi"),
             "tahmini": bool((e.units or {}).get("tahmini"))} for e in rows]


@router.get("")
def overview(s: Session = Depends(get_session, scope="function")) -> dict:
    cfg = engines.runway_cfg(s)
    return {"anahtar_var": runway.configured(), "acik": bool(cfg.get("acik", False)), "butce": engines.budget(s),
            "modeller": [{"id": k, **v} for k, v in runway.MODELS.items()], "harcamalar": _spend(s)}


@router.post("/baglanti-testi")
def connection_test(request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Anahtarın çalıştığını, kredi bakiyesini ve hesabın kullanabildiği modelleri gösterir (ücretsiz)."""
    try:
        org = runway.organization()
        cat = runway.catalog()
    except runway.RunwayError as e:
        raise HTTPException(502 if not isinstance(e, runway.RunwayAuthError) else 400, str(e)) from e
    audit(s, request, "runway_baglanti_testi", {})
    ours = {f"{m}@{p}": key for key, (p, m) in PRICE_KEYS.items()}
    return {"baglandi": True, "kredi": org["kredi"], "kredi_usd": engines.usd(org["kredi"] or 0, engines.runway_cfg(s)),
            "aylik_azami_kredi": org["aylik_azami_kredi"],
            "modeller": [{"ad": k, **v, "kullanilan": k in ours} for k, v in sorted(cat.items()) if v.get("durum")]}


@router.post("/fiyatlari-guncelle")
def refresh_prices(request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    """Kullandığımız modellerin fiyatlarını Runway'in model kataloğundan okuyup ayarlara yazar (ücretsiz)."""
    try:
        cat = runway.catalog()
    except runway.RunwayError as e:
        raise HTTPException(502, str(e)) from e
    changed, missing = {}, []
    for key, (path, model) in PRICE_KEYS.items():
        e = cat.get(f"{model}@{path}")
        if not e or e.get("kredi") is None:
            missing.append(model)
            continue
        row = s.get(AppSetting, f"runway.{key}")
        if row is not None and float(row.value) != float(e["kredi"]):
            changed[key] = {"eski": row.value, "yeni": e["kredi"], "birim": e.get("birim")}
            row.value = e["kredi"]
    audit(s, request, "runway_fiyat_guncelle", {"degisen": list(changed)})
    return {"degisen": changed, "bulunamayan": missing}


@router.get("/arsiv")
def archive_list() -> dict:
    """Runway'den gelen ham görüntüler (yazısız, müziksiz). Yeni üretimde 'Runway arşivi' motoruyla ücretsiz kullanılır."""
    xs = ai_archive.items()
    return {"adet": len(xs), "toplam_mb": round(sum(x.get("boyut", 0) for x in xs) / 1e6, 1),
            "ogeler": [{k: x.get(k) for k in ("id", "tarih", "istem", "model", "saniye", "sarki_id", "fikir", "uretim_id")}
                       for x in xs[:300]]}


@router.get("/arsiv/{aid}/video")
def archive_video(aid: str, indir: bool = False) -> FileResponse:
    p = ai_archive.path(aid)
    if p is None:
        raise HTTPException(404, "Görüntü bulunamadı")
    return FileResponse(p, media_type="video/mp4", filename=f"runway_ham_{aid[:8]}.mp4" if indir else None,
                        headers={"Cache-Control": "private, max-age=86400"})
