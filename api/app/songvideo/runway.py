"""Runway (geliştirici API'si) istemcisi — ücretli yapay zekâ video üretimi.

- Anahtar yalnızca sunucuda, .env dosyasında durur (RUNWAY_API_KEY); tarayıcıya hiç gönderilmez.
- Uç noktalar Runway'in resmi SDK'sından (v4.32) doğrulandı: /v1/organization (kredi bakiyesi), /v1/model_catalog
  (model listesi ve fiyatları), /v1/text_to_video, /v1/text_to_image, /v1/image_to_video, /v1/tasks/{id} (takip/iptal).
- Görev oluşturan çağrılar para harcar. Bu modül harcama kararı vermez: bütçe kontrolü (costs.reserve_ai) çağırandadır.
- Runway çıktısındaki ses hiç kullanılmaz; videoda her zaman şarkının orijinal sesi çalar.
"""

from __future__ import annotations

from pathlib import Path

import requests

from ..config import env

VERSION = "2024-11-06"
FINAL = ("SUCCEEDED", "FAILED", "CANCELLED")

# Desteklenen modeller (dikey 720:1280). gen4_turbo bir başlangıç görseli ister: önce gen4_image ile görsel üretilir.
MODELS = {
    "gen4.5": {"ad": "Gen-4.5 (yüksek kalite)", "gorsel_gerekir": False, "en_kisa": 2, "en_uzun": 10},
    "gen4_turbo": {"ad": "Gen-4 Turbo (ucuz, önce görsel üretir)", "gorsel_gerekir": True, "en_kisa": 2, "en_uzun": 10},
}
IMAGE_MODEL = "gen4_image"
RATIO_VIDEO = "720:1280"
RATIO_IMAGE = "720:1280"


class RunwayError(Exception):
    pass


class RunwayAuthError(RunwayError):
    """Anahtar yok ya da geçersiz: tekrar denemenin anlamı yok."""


class RunwayRejected(RunwayError):
    """İstek reddedildi (ör. içerik kuralı, geçersiz değer, kredi yetersiz): tekrar denemenin anlamı yok."""


def configured() -> bool:
    return bool(env().runway_api_key)


def _session(session: requests.Session | None) -> requests.Session:
    return session or requests.Session()


def _call(method: str, path: str, *, json: dict | None = None, params: dict | None = None,
          session: requests.Session | None = None, timeout: int = 60) -> dict | None:
    key = env().runway_api_key
    if not key:
        raise RunwayAuthError("Runway anahtarı eklenmemiş (sunucuda anahtar-ekle.sh ile 4. seçeneği kullanın)")
    url = env().runway_base_url.rstrip("/") + path
    headers = {"Authorization": f"Bearer {key}", "X-Runway-Version": VERSION}
    try:
        r = _session(session).request(method, url, json=json, params=params, headers=headers, timeout=timeout)
    except requests.RequestException as e:
        raise RunwayError(f"Runway'e bağlanılamadı: {type(e).__name__}") from e
    if r.status_code in (401, 403):
        raise RunwayAuthError("Runway anahtarı geçersiz ya da yetkisiz")
    if r.status_code == 429:
        raise RunwayError("Runway istek sınırı doldu; biraz sonra tekrar denenecek")
    if r.status_code >= 500:
        raise RunwayError(f"Runway geçici hata verdi ({r.status_code})")
    if r.status_code >= 400:
        try:
            detail = r.json().get("error") or r.json().get("message") or r.text
        except ValueError:
            detail = r.text
        raise RunwayRejected(f"Runway isteği reddetti ({r.status_code}): {str(detail)[:300]}")
    if r.status_code == 204 or not r.content:
        return None
    return r.json()


def organization(session: requests.Session | None = None) -> dict:
    """Kredi bakiyesi ve hesap seviyesi sınırları (ücretsiz çağrı)."""
    d = _call("GET", "/v1/organization", session=session) or {}
    tier = d.get("tier") or {}
    return {"kredi": d.get("creditBalance"), "aylik_azami_kredi": tier.get("maxMonthlyCreditSpend"),
            "model_sinirlari": {k: {"ayni_anda": v.get("maxConcurrentGenerations"), "gunluk": v.get("maxDailyGenerations")}
                                for k, v in (tier.get("models") or {}).items()}}


def catalog(session: requests.Session | None = None) -> dict:
    """Hesabın kullanabildiği modeller ve Runway'in ilan ettiği fiyatlar (ücretsiz çağrı).
    Dönüş: {"<istek adı>@<uç nokta>": {"durum", "kredi", "birim", "neden"}}"""
    d = _call("GET", "/v1/model_catalog", params={"includePrice": "true"}, session=session) or {}
    out = {}
    entries = [e for m in d.get("models") or [] for e in m.get("entries") or []] + list(d.get("ungroupedEntries") or [])
    for e in entries:
        price = e.get("price") or {}
        out[f"{e.get('requestName')}@{e.get('path')}"] = {
            "durum": e.get("state"), "kredi": price.get("credits"), "birim": price.get("unit"), "neden": e.get("reason")}
    return out


def create_video(model: str, prompt: str, seconds: int, *, image: str | None = None, seed: int | None = None,
                 session: requests.Session | None = None) -> dict:
    """ÜCRETLİ: video görevi başlatır. Dönüş: {"id", "tahmin_kredi"}."""
    if model not in MODELS:
        raise RunwayRejected(f"Desteklenmeyen Runway modeli: {model}")
    spec = MODELS[model]
    seconds = max(spec["en_kisa"], min(spec["en_uzun"], int(seconds)))
    body: dict = {"model": model, "promptText": prompt[:1000], "ratio": RATIO_VIDEO, "duration": seconds}
    if seed is not None:
        body["seed"] = int(seed) % 4294967295
    if image:
        body["promptImage"] = image
        path = "/v1/image_to_video"
    elif spec["gorsel_gerekir"]:
        raise RunwayRejected(f"{model} bir başlangıç görseli ister")
    else:
        path = "/v1/text_to_video"
    d = _call("POST", path, json=body, session=session) or {}
    if not d.get("id"):
        raise RunwayError("Runway görev numarası döndürmedi")
    return {"id": d["id"], "tahmin_kredi": (d.get("estimatedCost") or {}).get("credits")}


def create_image(prompt: str, *, seed: int | None = None, session: requests.Session | None = None) -> dict:
    """ÜCRETLİ: başlangıç görseli görevi başlatır (gen4_image, 720p)."""
    body: dict = {"model": IMAGE_MODEL, "promptText": prompt[:1000], "ratio": RATIO_IMAGE}
    if seed is not None:
        body["seed"] = int(seed) % 4294967295
    d = _call("POST", "/v1/text_to_image", json=body, session=session) or {}
    if not d.get("id"):
        raise RunwayError("Runway görev numarası döndürmedi")
    return {"id": d["id"], "tahmin_kredi": (d.get("estimatedCost") or {}).get("credits")}


def task(task_id: str, session: requests.Session | None = None) -> dict:
    """Görev durumu (ücretsiz). Dönüş: {"durum", "cikti": [url], "maliyet_kredi", "hata", "hata_kodu"}."""
    d = _call("GET", f"/v1/tasks/{task_id}", session=session) or {}
    return {"durum": d.get("status"), "cikti": d.get("output") or [], "maliyet_kredi": (d.get("cost") or {}).get("credits"),
            "tahmin_kredi": (d.get("estimatedCost") or {}).get("credits"), "hata": d.get("failure"),
            "hata_kodu": d.get("failureCode"), "ilerleme": d.get("progress")}


def cancel(task_id: str, session: requests.Session | None = None) -> None:
    """Bekleyen görevi iptal eder (Runway: henüz çalışmaya başlamadıysa ücret iade edilir)."""
    try:
        _call("DELETE", f"/v1/tasks/{task_id}", session=session)
    except RunwayRejected:
        pass


def download(url: str, dest: Path, session: requests.Session | None = None) -> Path:
    """Çıktıyı indirir (Runway bağlantıları 24–48 saatte geçersizleşir; kalıcı kopya bizde durur)."""
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with _session(session).get(url, stream=True, timeout=120) as r:
            if r.status_code != 200:
                raise RunwayError(f"Runway çıktısı indirilemedi ({r.status_code})")
            with tmp.open("wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
    except requests.RequestException as e:
        raise RunwayError(f"Runway çıktısı indirilemedi: {type(e).__name__}") from e
    tmp.replace(dest)
    return dest
