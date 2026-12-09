"""Pixabay telifsiz video araması ve indirme (ücretsiz; anahtar .env'de PIXABAY_API_KEY).

Pixabay kuralları: aramalar 24 saat önbelleğe alınmalı, videolar doğrudan bağlanmamalı (indirilip kullanılır).
Pixabay lisansı ticari kullanıma izin verir, kaynak göstermek zorunlu değildir; yine de kimin videosu olduğu kaydedilir.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import requests

from ..config import env

API = "https://pixabay.com/api/videos/"
# "İnsan olmasın" seçildiğinde etiketinde bunlardan biri geçen videolar elenir.
PEOPLE_TAGS = {"people", "person", "man", "woman", "girl", "boy", "child", "children", "kid", "baby", "face", "portrait",
               "couple", "family", "crowd", "human", "model", "lady", "guy", "dancer", "dancing", "people walking"}


class PixabayError(Exception):
    pass


def _cache_dir() -> Path:
    d = Path(env().data_dir) / "cache" / "pixabay"
    d.mkdir(parents=True, exist_ok=True)
    return d


def search(query: str, *, per_page: int = 20, allow_people: bool = True, min_seconds: float = 4,
           session: requests.Session | None = None, key: str | None = None) -> list[dict]:
    """Sonuçlar dikeye uygunluk ve kaliteye göre sıralanır. Her öğe: id, sayfa, etiketler, sure, kullanici, url, genislik, yukseklik."""
    key = key if key is not None else env().pixabay_api_key
    if not key:
        raise PixabayError("Pixabay anahtarı eklenmemiş (sunucuda anahtar-ekle.sh ile ekleyin)")
    q = " ".join(query.split())[:100]
    params = {"q": q, "per_page": max(3, min(200, per_page)), "safesearch": "true", "video_type": "film", "order": "popular"}
    ck = _cache_dir() / (hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:24] + ".json")
    if ck.exists() and time.time() - ck.stat().st_mtime < 24 * 3600:
        data = json.loads(ck.read_text())
    else:
        s = session or requests.Session()
        r = s.get(API, params={**params, "key": key}, timeout=30)
        if r.status_code == 429:
            raise PixabayError("Pixabay istek sınırı doldu; bir dakika sonra tekrar deneyin")
        if r.status_code != 200:
            raise PixabayError(f"Pixabay arama hatası ({r.status_code})")
        data = r.json()
        ck.write_text(json.dumps(data))
    out = []
    for hit in data.get("hits", []):
        tags = {t.strip().lower() for t in str(hit.get("tags", "")).split(",") if t.strip()}
        if not allow_people and tags & PEOPLE_TAGS:
            continue
        if float(hit.get("duration", 0)) < min_seconds:
            continue
        best = None
        for size in ("large", "medium", "small"):
            v = (hit.get("videos") or {}).get(size) or {}
            if v.get("url") and int(v.get("width", 0)) > 0:
                if best is None or (min(v["width"], v["height"]) >= 720 and v.get("size", 0) < 60_000_000):
                    best = v
                if min(v["width"], v["height"]) >= 1080:
                    break
        if not best:
            continue
        w, h = int(best["width"]), int(best["height"])
        out.append({"id": int(hit["id"]), "sayfa": hit.get("pageURL", ""), "etiketler": sorted(tags),
                    "sure": float(hit.get("duration", 0)), "kullanici": hit.get("user", ""), "url": best["url"],
                    "genislik": w, "yukseklik": h, "kucuk_resim": best.get("thumbnail", ""),
                    "dikey": h > w, "begeni": int(hit.get("likes", 0))})
    # Dikey videolar kırpılmadan kullanılır; önce onlar, sonra çözünürlük ve beğeni.
    out.sort(key=lambda x: (not x["dikey"], -min(x["genislik"], x["yukseklik"]) // 360, -x["begeni"]))
    return out


def download(item: dict, session: requests.Session | None = None) -> Path:
    """Videoyu önbelleğe indirir (aynı video bir kez indirilir)."""
    dest = _cache_dir() / f"{int(item['id'])}.mp4"
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    s = session or requests.Session()
    tmp = dest.with_suffix(".part")
    with s.get(item["url"], stream=True, timeout=60) as r:
        if r.status_code != 200:
            raise PixabayError(f"Pixabay videosu indirilemedi ({r.status_code})")
        with tmp.open("wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    tmp.replace(dest)
    return dest
