"""Şarkı videosu projesi: içerik türleri ve türe özel ayarlar.

Yeni içerik türü eklemek için CONTENT_TYPES'a bir kayıt eklemek yeterli (ör. ileride animasyon, klip edit, fotoğraf edit).
Varsayılanlar Ayarlar > Şarkı videoları bölümünden gelir; kullanıcı her projede değiştirebilir.
"""

from __future__ import annotations

CONTENT_TYPES = {
    "lyrics": {"ad": "Lyrics Video", "aciklama": "Sözler müzikle senkron, estetik görüntüler üzerinde."},
    "ai_uretim": {"ad": "AI Üretim Video", "aciklama": "Şarkının yayılmasını destekleyen viral kreatif fikir; söz şart değil."},
}

GECIS = ("yok", "2", "4", "8", "16", "yz")
YAZI = ("soz", "kanca", "kanca_soz", "yok")
YOGUNLUK = {"sakin": 8, "orta": 4, "hizli": 2}
SOZ_OVERRIDES = ("yazi_tipi", "boyut_yuzde", "renk", "vurgu_rengi", "konum", "animasyon")


def defaults(content_type: str, cfg: dict) -> dict:
    g = str(cfg.get("varsayilan_gecis", "yz"))
    return {
        "gecis": g if g in GECIS else "yz",
        "renk_havasi": "otomatik",
        "stil_id": None,                 # None = fikre göre (otomatik stil seçimi)
        "soz_ayarlari": {},              # seçilen stilin üzerine yazılan alanlar
        "yazi_kullanimi": "kanca_soz" if content_type == "lyrics" else str(cfg.get("ai_varsayilan_yazi", "kanca")),
        "kanca_tum_video": content_type != "lyrics" and bool(cfg.get("ai_kanca_tum_video", True)),
        "kurgu_yogunlugu": "otomatik",
        "efekt": "otomatik",             # "otomatik" = her videoda farklı; ad verilirse o efekt kilitli
        "hareket": "otomatik",           # kamera hareketi; aynı kural
    }


def merged(content_type: str, stored: dict | None, cfg: dict) -> dict:
    out = defaults(content_type, cfg)
    for k, v in (stored or {}).items():
        if k in out:
            out[k] = v
    if out["gecis"] not in GECIS:
        out["gecis"] = "yz"
    if out["yazi_kullanimi"] not in YAZI:
        out["yazi_kullanimi"] = "kanca_soz"
    out["soz_ayarlari"] = {k: v for k, v in dict(out.get("soz_ayarlari") or {}).items() if k in SOZ_OVERRIDES}
    return out


def bars_per_shot(settings: dict, idea: dict) -> int:
    """Her görüntü kaç ölçü sürsün (0 = görüntü hiç değişmez)."""
    g = settings.get("gecis", "yz")
    if g == "yok":
        return 0
    if g != "yz":
        return int(g)
    y = settings.get("kurgu_yogunlugu")
    if y in YOGUNLUK:
        return YOGUNLUK[y]
    v = idea.get("gecis_olcu")
    return int(v) if v in (0, 2, 4, 8, 16) else 4


def shows_lyrics(settings: dict) -> bool:
    return settings.get("yazi_kullanimi") in ("soz", "kanca_soz")


def shows_hook(settings: dict) -> bool:
    return settings.get("yazi_kullanimi") in ("kanca", "kanca_soz")


def locked_notes(settings: dict) -> list[str]:
    """Yapay zekâya söylenecek, kullanıcının sabitlediği ayarlar (fikirler bunlarla çelişmesin)."""
    notes = []
    if settings.get("gecis") == "yok":
        notes.append("The image must NOT change: one single continuous shot for the whole video (gecis_olcu = 0).")
    elif settings.get("gecis") in ("2", "4", "8", "16"):
        notes.append(f"Shot length is fixed by the user: gecis_olcu = {settings['gecis']}.")
    yz = settings.get("yazi_kullanimi")
    if yz == "yok":
        notes.append("No text at all on screen: kanca_yazisi must be empty and lyrics are not shown.")
    elif yz == "soz":
        notes.append("Only lyrics on screen, no hook text: kanca_yazisi must be empty.")
    elif yz == "kanca":
        notes.append("No lyrics on screen; the hook/caption text carries the idea.")
    return notes
