"""Üretim motorları: Telifsiz (Pixabay), Runway (ücretli yapay zekâ) ve Ücretsiz AI (kendi GPU sunucumuz).

Her motor aynı videoyu üretir (aynı ses, söz, renk, efekt, kalite kontrol); yalnızca görüntülerin nereden geldiği değişir.

Runway harcama kuralları:
- Ayarlar > Runway'de "açık" değilse hiçbir Runway işi başlamaz.
- Parti başlamadan önce tüm sahnelerin tahmini maliyeti hesaplanır ve günlük / aylık / parti limitlerine sığmazsa parti
  açılmaz. Sığarsa tutar "ayrılır" (rezerve): başka bir parti aynı parayı ikinci kez kullanamaz.
- Her görev numarası oluşturulur oluşturulmaz kaydedilir; işçi yeniden başlasa da görev ikinci kez (ikinci kez ücret
  ödenerek) başlatılmaz, kaldığı yerden takip edilir.
- Başarısız sahneler ve yeniden denemeler de maliyete sayılır; yeniden deneme yalnızca limite sığıyorsa yapılır.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import costs, settings_store
from ..models import CostEntry, ProductionItem
from . import ai_archive, runway

ENGINES = {
    "telifsiz": "Telifsiz (Pixabay, ücretsiz)",
    "runway": "Runway (ücretli yapay zekâ)",
    "ucretsiz_ai": "Ücretsiz AI (kendi GPU sunucumuz)",
    "arsiv": "Runway arşivi (daha önce üretilmiş görüntüler, ücretsiz)",
}
OPEN_ITEM = ("sirada", "uretiliyor")


def runway_cfg(s: Session) -> dict:
    return settings_store.get_section(s, "runway")


def status(s: Session) -> list[dict]:
    """Motorların kullanılabilir olup olmadığı ve nedeni (ekranda gösterilir)."""
    rc = runway_cfg(s)
    gpu = str(settings_store.get(s, "ucretsiz_ai.gpu_adresi", "") or "").strip()
    rw_reason = None
    n_arc = len(ai_archive.items())
    if not runway.configured():
        rw_reason = "Runway anahtarı sunucuya eklenmemiş"
    elif not rc.get("acik", False):
        rw_reason = "Ayarlar > Runway'de kapalı (açılmadıkça para harcanmaz)"
    return [
        {"id": "telifsiz", "ad": ENGINES["telifsiz"], "acik": True, "neden": None, "ucretli": False},
        {"id": "runway", "ad": ENGINES["runway"], "acik": rw_reason is None, "neden": rw_reason, "ucretli": True,
         "model": rc.get("model", "otomatik")},
        {"id": "arsiv", "ad": ENGINES["arsiv"], "acik": bool(n_arc), "ucretli": False, "adet": n_arc,
         "neden": None if n_arc else "Arşivde henüz Runway görüntüsü yok (Runway ile üretilen ham görüntüler buraya eklenir)"},
        {"id": "ucretsiz_ai", "ad": ENGINES["ucretsiz_ai"], "acik": False, "ucretli": False,
         "neden": "GPU sunucusu bağlı değil (bu sunucuda GPU yok)" if not gpu else
                  "GPU sunucusu bağlantısı henüz hazır değil (Aşama 6)"},
    ]


# ---- Sahne planı ve maliyet tahmini ----

def shape(content_type: str | None, settings: dict, idea: dict, cfg: dict) -> str:
    """Runway videosunun biçimi: dongu (Lyrics: tek kısa ham video, sunucuda döngüye alınır), tek (tek uzun plan) ya da cok."""
    from . import project   # döngüsel içe aktarmayı önle

    if (content_type or "lyrics") == "lyrics" and cfg.get("lyrics_dongu", True):
        return "dongu"
    return "tek" if project.bars_per_shot(settings, idea) == 0 else "cok"


def _shape(v: bool | str) -> str:
    return v if isinstance(v, str) else ("tek" if v else "cok")


def scene_plan(length: float, single_shot: bool | str, cfg: dict) -> list[int]:
    """Her sahnenin süresi (saniye). dongu: tek kısa ham video (ör. 5 sn); tek: kesit kadar tek sahne; cok: sahne sahne."""
    sec = max(2, min(10, int(cfg.get("sahne_saniye", 5))))
    mode = _shape(single_shot)
    if mode == "dongu":
        return [max(2, min(10, int(cfg.get("ham_video_saniye", 5))))]
    if mode == "tek":
        return [max(2, min(10, math.ceil(length)))]
    n = max(1, min(int(cfg.get("azami_sahne", 8)), math.ceil(length / sec)))
    return [sec] * n


def model_credits(model: str, seconds: list[int], cfg: dict) -> float:
    if model == "gen4.5":
        return sum(seconds) * float(cfg.get("fiyat_gen4_5", 12))
    if model == "gen4_turbo":
        return sum(seconds) * float(cfg.get("fiyat_gen4_turbo", 5)) + len(seconds) * float(cfg.get("fiyat_gen4_image", 5))
    raise ValueError(model)


def usd(credits: float, cfg: dict) -> float:
    return round(float(credits) * float(cfg.get("kredi_usd", 0.01)), 4)


def estimate(model: str, length: float, single_shot: bool | str, cfg: dict) -> dict:
    sc = scene_plan(length, single_shot, cfg)
    cr = model_credits(model, sc, cfg)
    return {"model": model, "sahneler": sc, "kredi": cr, "usd": usd(cr, cfg)}


# ---- Harcama ve rezervasyon ----

def _day() -> datetime:
    return datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def spent(s: Session, since: datetime, *, batch_id: int | None = None) -> float:
    q = select(func.coalesce(func.sum(CostEntry.amount_usd), 0)).where(CostEntry.provider == "runway",
                                                                      CostEntry.created_at >= since)
    if batch_id is not None:
        q = q.where(CostEntry.units["parti_id"].as_integer() == int(batch_id))
    return float(s.scalar(q) or 0)


def _remaining(it: ProductionItem) -> float:
    ai = it.ai or {}
    return max(0.0, float(ai.get("tahmin_usd", 0)) - float(ai.get("harcanan_usd", 0)))


def reserved(s: Session, *, batch_id: int | None = None, exclude_id: int | None = None) -> float:
    """Sırada ya da üretimde olan Runway videoları için ayrılmış, henüz harcanmamış tutar."""
    q = select(ProductionItem).where(ProductionItem.engine == "runway", ProductionItem.status.in_(OPEN_ITEM))
    if batch_id is not None:
        q = q.where(ProductionItem.batch_id == batch_id)
    return round(sum(_remaining(it) for it in s.scalars(q) if it.id != exclude_id), 4)


def budget(s: Session) -> dict:
    cfg = runway_cfg(s)
    month = _day().replace(day=1)
    g = costs.summary(s)
    return {"bugun_usd": round(spent(s, _day()), 4), "bu_ay_usd": round(spent(s, month), 4), "ayrilan_usd": reserved(s),
            "gunluk_limit_usd": float(cfg.get("gunluk_limit_usd", 10)), "aylik_limit_usd": float(cfg.get("aylik_limit_usd", 50)),
            "parti_limit_usd": float(cfg.get("parti_limit_usd", 30)),
            "genel_bugun_usd": g["bugun_usd"], "genel_bu_ay_usd": g["bu_ay_usd"],
            "genel_gunluk_limit_usd": g["gunluk_limit_usd"], "genel_aylik_limit_usd": g["aylik_limit_usd"],
            "limit_dolunca_durdur": g["limit_dolunca_durdur"]}


def check(s: Session, extra_usd: float, *, batch_id: int | None = None, exclude_id: int | None = None) -> str | None:
    """extra_usd daha harcanırsa bir limit aşılır mı? Aşılırsa nedenini döndürür, sığarsa None.
    Hem Runway limitleri hem de genel bütçe limitleri (Ayarlar > Bütçe) kontrol edilir."""
    b = budget(s)
    held = reserved(s, exclude_id=exclude_id)
    if b["bugun_usd"] + held + extra_usd > b["gunluk_limit_usd"] + 1e-9:
        return (f"Runway günlük limiti ({b['gunluk_limit_usd']:g} $) aşılır: bugün {b['bugun_usd']:.2f} $ harcandı, "
                f"{held:.2f} $ ayrıldı, bu iş {extra_usd:.2f} $")
    if b["bu_ay_usd"] + held + extra_usd > b["aylik_limit_usd"] + 1e-9:
        return (f"Runway aylık limiti ({b['aylik_limit_usd']:g} $) aşılır: bu ay {b['bu_ay_usd']:.2f} $ harcandı, "
                f"{held:.2f} $ ayrıldı, bu iş {extra_usd:.2f} $")
    if batch_id is not None:
        bheld = reserved(s, batch_id=batch_id, exclude_id=exclude_id)
        bspent = spent(s, datetime(2000, 1, 1, tzinfo=timezone.utc), batch_id=batch_id)
        if bspent + bheld + extra_usd > b["parti_limit_usd"] + 1e-9:
            return f"Parti limiti ({b['parti_limit_usd']:g} $) aşılır: partide {bspent + bheld:.2f} $ harcandı/ayrıldı, bu iş {extra_usd:.2f} $"
    if b["limit_dolunca_durdur"]:
        if b["genel_bugun_usd"] + held + extra_usd > b["genel_gunluk_limit_usd"] + 1e-9:
            return f"Genel günlük bütçe ({b['genel_gunluk_limit_usd']:g} $, Ayarlar > Bütçe) aşılır"
        if b["genel_bu_ay_usd"] + held + extra_usd > b["genel_aylik_limit_usd"] + 1e-9:
            return f"Genel aylık bütçe ({b['genel_aylik_limit_usd']:g} $, Ayarlar > Bütçe) aşılır"
    return None


def choose_model(s: Session, n_videos: int, length: float, single_shot: bool | str) -> tuple[str | None, dict, str | None]:
    """Ayardaki model; 'otomatik' ise limitlere sığan en kaliteli model. Dönüş: (model, video başı tahmin, sığmama nedeni)."""
    cfg = runway_cfg(s)
    want = str(cfg.get("model", "otomatik"))
    order = [want] if want in runway.MODELS else ["gen4.5", "gen4_turbo"]
    reason = None
    for m in order:
        est = estimate(m, length, single_shot, cfg)
        reason = check(s, est["usd"] * n_videos)
        if reason is None:
            return m, est, None
    return None, estimate(order[-1], length, single_shot, cfg), reason


# ---- İstem (prompt) ----

def prompts(s: Session, idea: dict, n: int, cfg: dict, loop: bool = False) -> list[str]:
    """Sahne istemleri: fikrin sahneleri + görüntü kelimeleri + atmosfer. Sanatçının adı ve taklidi asla istenmez.
    loop: kısa, sade, tek plan ve döngüye uygun istem (Lyrics videoları)."""
    scenes = [x for x in idea.get("sahneler") or [] if x.strip()] or [idea.get("atmosfer") or idea.get("fikir") or "night city lights"]
    kws = [k for k in idea.get("arama_kelimeleri") or [] if k.strip()]
    artist = str(settings_store.get(s, "muzik.sanatci_adi", "") or "").strip()
    tail = ("Cinematic vertical shot, smooth natural camera motion, realistic lighting. "
            "No on-screen text, no letters, no logos, no watermark, no musical instruments being played by a recognizable person.")
    if loop:
        tail = ("Single continuous vertical shot, static or very slow steady camera, gentle ambient motion that loops "
                "seamlessly. No cuts, no scene changes, no sudden camera moves. No text, no letters, no logos.")
    if cfg.get("insan_olmasin", True):
        tail += " No recognizable human faces; any person only as a distant silhouette or seen from behind."
    out = []
    for i in range(n):
        parts = [scenes[i % len(scenes)].strip().rstrip(".")]
        if loop:   # sade: tek sahne + atmosfer + renk
            parts = [scenes[0].strip().rstrip(".")[:200]]
            if idea.get("atmosfer"):
                parts.append(idea["atmosfer"].strip().rstrip(".")[:120])
            if idea.get("renk_paleti"):
                parts.append("Colors: " + idea["renk_paleti"].strip().rstrip(".")[:80])
            text = ". ".join(parts) + ". " + tail
            if artist:
                text = re.sub(re.escape(artist), "", text, flags=re.IGNORECASE)
            out.append(" ".join(text.split())[:600])
            continue
        if kws:
            parts.append("Visual subject: " + kws[i % len(kws)])
        if idea.get("atmosfer"):
            parts.append("Mood: " + idea["atmosfer"].strip().rstrip("."))
        if idea.get("renk_paleti"):
            parts.append("Colors: " + idea["renk_paleti"].strip().rstrip("."))
        text = ". ".join(parts) + ". " + tail
        if artist:
            text = re.sub(re.escape(artist), "", text, flags=re.IGNORECASE)
        out.append(" ".join(text.split())[:990])
    return out


def init_ai(s: Session, model: str, idea: dict, length: float, single_shot: bool | str) -> dict:
    """Yeni Runway videosunun kaydı; tahmin_usd parti açılırken ayrılan (rezerve) tutardır."""
    cfg = runway_cfg(s)
    mode = _shape(single_shot)
    est = estimate(model, length, mode, cfg)
    return {"model": model, "sahneler": est["sahneler"], "bicim": mode,
            "istemler": prompts(s, idea, len(est["sahneler"]), cfg, loop=mode == "dongu"),
            "tahmin_usd": est["usd"], "harcanan_usd": 0.0, "gorevler": []}


def plan_batch(s: Session, length: float, groups: list[tuple[bool | str, int]]) -> dict:
    """Bir partideki Runway videolarının modeli ve toplam tahmini. groups: (tek görüntü mü, adet).
    Dönüş: {"model", "toplam_usd", "toplam_kredi", "sahne", "neden"} — neden doluysa parti açılamaz."""
    cfg = runway_cfg(s)
    want = str(cfg.get("model", "otomatik"))
    order = [want] if want in runway.MODELS else ["gen4.5", "gen4_turbo"]
    best = None
    for m in order:
        ests = [(estimate(m, length, single, cfg), n) for single, n in groups]
        total = round(sum(e["usd"] * n for e, n in ests), 4)
        reason = check(s, total)
        limit = float(cfg.get("parti_limit_usd", 30))
        if reason is None and total > limit + 1e-9:
            reason = f"Parti limiti ({limit:g} $) aşılır: bu parti yaklaşık {total:.2f} $"
        best = {"model": m, "model_adi": runway.MODELS[m]["ad"], "toplam_usd": total,
                "toplam_kredi": round(sum(e["kredi"] * n for e, n in ests), 1),
                "sahne": sum(len(e["sahneler"]) * n for e, n in ests), "video": sum(n for _, n in groups), "neden": reason}
        if reason is None:
            return best
    return best or {"model": None, "toplam_usd": 0.0, "toplam_kredi": 0, "sahne": 0, "video": 0, "neden": "Runway videosu yok"}


def resume_cost(it: ProductionItem, cfg: dict) -> tuple[dict, float]:
    """Hata vermiş/iptal edilmiş Runway videosunu yeniden başlatmak: hazır sahneler (parası ödenmiş) korunur,
    yalnızca eksik sahneler yeniden üretilir. Dönüş: (yeni kayıt, ek tutar)."""
    ai = dict(it.ai or {})
    tasks = list(ai.get("gorevler") or [])
    keep = [t for t in tasks if t["tur"] == "video" and t["durum"] == "SUCCEEDED" and t.get("yol")]
    old = [t for t in tasks if t not in keep]   # başlangıç görselleri de yeniden üretilir (Runway bağlantıları 1–2 günde geçersizleşir)
    done_v = {t["sahne"] for t in keep}
    missing = [k for k in range(len(ai.get("sahneler") or [])) if k not in done_v]
    cr = model_credits(ai.get("model", "gen4.5"), [ai["sahneler"][k] for k in missing], cfg) if missing else 0.0
    extra = usd(cr, cfg)
    new = {**ai, "gorevler": keep, "onceki_gorevler": [*(ai.get("onceki_gorevler") or []), *old],
           "tahmin_usd": round(float(ai.get("harcanan_usd", 0)) + extra, 4)}
    return new, extra


def summary(it: ProductionItem) -> dict | None:
    """Ekranda gösterilecek Runway özeti (istemler dahil; anahtar ya da adres yok)."""
    ai = it.ai or None
    if not ai:
        return None
    tasks = ai.get("gorevler") or []
    ready = len({t["sahne"] for t in tasks if t["tur"] == "video" and t["durum"] == "SUCCEEDED"})
    return {"model": ai.get("model"), "sahne": len(ai.get("sahneler") or []), "hazir_sahne": ready,
            "suren": sum(1 for t in tasks if t["durum"] in ("PENDING", "THROTTLED", "RUNNING")),
            "tahmin_usd": float(ai.get("tahmin_usd", 0)), "harcanan_usd": float(ai.get("harcanan_usd", 0)),
            "istemler": ai.get("istemler") or [],
            "basarisiz": [{"sahne": t["sahne"] + 1, "hata": t.get("hata")} for t in tasks + (ai.get("onceki_gorevler") or [])
                          if t["durum"] == "FAILED"]}
