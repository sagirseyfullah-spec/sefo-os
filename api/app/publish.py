"""Yayın Merkezi: onaylanmış videoları Instagram'a (deneme reels ya da normal reels) ve TikTok'a (gelen kutusuna taslak)
gönderir.

Güvenlik kuralları (kullanıcı kararı, 2026-12-10):
- Otomatik gönderim YOKTUR. Gönderim yalnızca kişi Yayın Merkezi'nde "Gönder"e basınca başlar.
- Yalnız onaylanmış videolar gönderilir; aynı video aynı platforma ikinci kez gönderilemez.
- Platform başına günlük sınır ve açık/kapalı anahtarı Ayarlar'dadır (başlangıçta kapalı).
- Gönderim işi kendiliğinden tekrar denenmez (çift paylaşım riski); hata olursa kişi yeniden başlatır.
- Erişim anahtarları yalnız sunucuda (data/secrets, 0600) durur, hiçbir yanıtta gösterilmez.
"""

from __future__ import annotations

import json
import os
import secrets as pysecrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import requests
from sqlalchemy import func, select

from . import settings_store
from .config import env
from .db import session_scope
from .jobs.handlers import Context, PermanentError, handler
from .models import Clip, ProductionItem, Publication, SystemSecret

IG_BASE = "https://graph.instagram.com"
FB_BASE = "https://graph.facebook.com"
TT_BASE = "https://open.tiktokapis.com"
TT_AUTH = "https://www.tiktok.com/v2/auth/authorize/"
ACTIVE = ("sirada", "gonderiliyor", "gonderildi")
TIMEOUT = 60


class PublishError(Exception):
    pass


def now() -> datetime:
    return datetime.now(timezone.utc)


def cfg() -> dict:
    with session_scope() as s:
        return settings_store.get_section(s, "yayin")


# ---------------------------------------------------------------- gizli bilgiler (sunucuda dosya, 0600)

def _secret_path(name: str) -> Path:
    return Path(env().data_dir) / "secrets" / f"{name}.json"


def load_secret(name: str) -> dict | None:
    p = _secret_path(name)
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except (OSError, ValueError):
        return None


def save_secret(name: str, data: dict) -> None:
    p = _secret_path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(p.parent, 0o700)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    tmp.replace(p)


def delete_secret(name: str) -> None:
    _secret_path(name).unlink(missing_ok=True)


def _err_text(r: requests.Response) -> str:
    try:
        j = r.json()
    except ValueError:
        return f"HTTP {r.status_code}"
    e = j.get("error") if isinstance(j, dict) else None
    if isinstance(e, dict):
        return str(e.get("error_user_msg") or e.get("message") or e.get("code") or j)[:300]
    return str(j)[:300]


# ---------------------------------------------------------------- Instagram

def ig_version() -> str:
    return str(cfg().get("instagram_api_surumu", "v27.0")).strip() or "v27.0"


def _ig_base(info: dict | None) -> str:
    return (info or {}).get("host") or IG_BASE


def ig_connect(token: str, account_id: str | None = None) -> dict:
    """Meta panelinde üretilen erişim anahtarıyla bağlanır; Instagram hesabını bulur ve kaydeder.

    İki anahtar türü desteklenir:
    - Unified login / Facebook Login for Business (yeni uygulamalar): sistem kullanıcısı anahtarı, süresiz.
      graph.facebook.com; hesap /me/assigned_instagram_accounts (ya da sayfalar üzerinden) bulunur.
    - Instagram girişi (eski uygulamalar, "IG" ile başlar): graph.instagram.com, 60 gün, yenilenir.
    """
    token = "".join(token.split())   # yapıştırırken araya giren boşluk / satır sonu
    if len(token) < 20:
        raise PublishError("Bu bir Meta erişim anahtarına benzemiyor.")
    ver = ig_version()
    try:
        if token.startswith("IG"):
            r = requests.get(f"{IG_BASE}/{ver}/me", params={"fields": "user_id,username", "access_token": token},
                             timeout=TIMEOUT)
            if r.status_code != 200:
                raise PublishError(f"Instagram anahtarı kabul etmedi: {_err_text(r)}")
            me = r.json()
            uid, name, host, kind = str(me.get("user_id") or me.get("id") or ""), me.get("username"), IG_BASE, "instagram"
        else:
            host, kind = FB_BASE, "facebook"
            accounts: list[dict] = []
            r = requests.get(f"{FB_BASE}/{ver}/me/assigned_instagram_accounts", params={
                "fields": "id,username", "access_token": token}, timeout=TIMEOUT)
            if r.status_code == 200:
                accounts = [{"id": str(a.get("id")), "username": a.get("username")} for a in r.json().get("data", [])]
            if not accounts:
                r2 = requests.get(f"{FB_BASE}/{ver}/me/accounts", params={
                    "fields": "instagram_business_account{id,username}", "access_token": token}, timeout=TIMEOUT)
                if r2.status_code != 200 and r.status_code != 200:
                    raise PublishError(f"Meta anahtarı kabul etmedi: {_err_text(r2)}")
                if r2.status_code == 200:
                    accounts = [{"id": str(p["instagram_business_account"]["id"]),
                                 "username": p["instagram_business_account"].get("username")}
                                for p in r2.json().get("data", []) if p.get("instagram_business_account")]
            if account_id:
                accounts = [a for a in accounts if a["id"] == account_id] or [{"id": account_id, "username": None}]
            if not accounts:
                raise PublishError("Bu anahtarla erişilebilen bir Instagram hesabı bulunamadı. Meta'daki yapılandırmada "
                                   "Instagram hesabını seçtiğinizden emin olun.")
            if len(accounts) > 1:
                names = ", ".join(f"@{a['username'] or a['id']}" for a in accounts)
                raise PublishError(f"Birden fazla Instagram hesabı bulundu ({names}); yalnız SEFO hesabını seçerek "
                                   "yeni anahtar oluşturun.")
            uid, name = accounts[0]["id"], accounts[0]["username"]
    except requests.RequestException as e:
        raise PublishError("Meta'ya bağlanılamadı; biraz sonra tekrar deneyin.") from e
    if not uid:
        raise PublishError("Instagram hesap kimliği alınamadı.")
    info = {"access_token": token, "user_id": uid, "username": name, "host": host, "tur": kind,
            "saved_at": now().isoformat(),
            "expires_at": (now() + timedelta(days=60)).isoformat() if kind == "instagram" else None}
    save_secret("instagram", info)
    return ig_status()


def ig_status() -> dict:
    info = load_secret("instagram")
    if not info:
        return {"bagli": False}
    return {"bagli": True, "kullanici": info.get("username"), "bitis": info.get("expires_at"),
            "suresiz": not info.get("expires_at")}


def ig_refresh(force: bool = False) -> bool:
    """Uzun ömürlü anahtarı yeniler (60 gün). Haftada bir yeterli; anahtar en az 24 saatlik olmalı."""
    info = load_secret("instagram")
    if not info or info.get("tur") == "facebook":   # sistem kullanıcısı anahtarı süresizdir
        return False
    last = datetime.fromisoformat(info.get("refreshed_at") or info.get("saved_at"))
    if not force and now() - last < timedelta(days=7):
        return False
    r = requests.get(f"{IG_BASE}/refresh_access_token",
                     params={"grant_type": "ig_refresh_token", "access_token": info["access_token"]}, timeout=TIMEOUT)
    if r.status_code != 200:
        return False
    j = r.json()
    info.update(access_token=j["access_token"], refreshed_at=now().isoformat(),
                expires_at=(now() + timedelta(seconds=int(j.get("expires_in", 5184000)))).isoformat())
    save_secret("instagram", info)
    return True


# ---------------------------------------------------------------- TikTok

def tt_redirect_uri() -> str:
    return f"{env().public_url.rstrip('/')}/api/yayin/tiktok/geri-donus"


def tt_keys() -> tuple[str, str]:
    e = env()
    if not e.tiktok_client_key or not e.tiktok_client_secret:
        raise PublishError("TikTok uygulama anahtarları sunucuda yok (anahtar-ekle.sh ile ekleyin).")
    return e.tiktok_client_key, e.tiktok_client_secret


def tt_auth_url() -> str:
    key, _ = tt_keys()
    state = pysecrets.token_urlsafe(24)
    with session_scope() as s:
        row = s.get(SystemSecret, "tiktok_state")
        if row:
            row.value = state
        else:
            s.add(SystemSecret(key="tiktok_state", value=state))
    q = {"client_key": key, "scope": "user.info.basic,video.upload", "response_type": "code",
         "redirect_uri": tt_redirect_uri(), "state": state}
    return f"{TT_AUTH}?{urlencode(q)}"


def _tt_save(j: dict, prev: dict | None = None) -> None:
    info = dict(prev or {})
    info.update(access_token=j["access_token"], refresh_token=j.get("refresh_token", info.get("refresh_token")),
                open_id=j.get("open_id", info.get("open_id")), scope=j.get("scope", info.get("scope")),
                expires_at=(now() + timedelta(seconds=int(j.get("expires_in", 86400)))).isoformat(),
                refresh_expires_at=(now() + timedelta(seconds=int(j.get("refresh_expires_in", 31536000)))).isoformat())
    save_secret("tiktok", info)


def tt_callback(code: str, state: str) -> None:
    with session_scope() as s:
        row = s.get(SystemSecret, "tiktok_state")
        ok = bool(row and state and pysecrets.compare_digest(row.value, state))
        if row:
            s.delete(row)
    if not ok:
        raise PublishError("TikTok bağlantısı doğrulanamadı (süresi geçmiş ya da başka bir istek). Tekrar deneyin.")
    key, secret = tt_keys()
    r = requests.post(f"{TT_BASE}/v2/oauth/token/", data={
        "client_key": key, "client_secret": secret, "code": code, "grant_type": "authorization_code",
        "redirect_uri": tt_redirect_uri()}, timeout=TIMEOUT)
    j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or "access_token" not in j:
        raise PublishError(f"TikTok bağlantısı başarısız: {j.get('error_description') or _err_text(r)}")
    _tt_save(j)


def tt_status() -> dict:
    e = env()
    info = load_secret("tiktok")
    return {"anahtar_var": bool(e.tiktok_client_key and e.tiktok_client_secret), "bagli": bool(info),
            "yonlendirme": tt_redirect_uri(), "bitis": info.get("refresh_expires_at") if info else None}


def tt_token() -> str:
    """Geçerli erişim anahtarı; süresi dolmak üzereyse yenilenir (erişim 24 saat, yenileme 1 yıl)."""
    info = load_secret("tiktok")
    if not info:
        raise PermanentError("TikTok bağlı değil")
    if datetime.fromisoformat(info["expires_at"]) - now() > timedelta(minutes=30):
        return info["access_token"]
    key, secret = tt_keys()
    r = requests.post(f"{TT_BASE}/v2/oauth/token/", data={"client_key": key, "client_secret": secret,
                      "grant_type": "refresh_token", "refresh_token": info["refresh_token"]}, timeout=TIMEOUT)
    j = r.json() if r.status_code == 200 else {}
    if "access_token" not in j:
        raise PermanentError("TikTok oturumu yenilenemedi; Yayın Merkezi'nden yeniden bağlanın.")
    _tt_save(j, info)
    return j["access_token"]


def tt_chunks(size: int) -> tuple[int, int]:
    """(parça boyutu, parça sayısı). 64 MB'a kadar tek parça; üstünde 10 MB'lık parçalar, kalan son parçaya eklenir."""
    if size <= 64 * 1024 * 1024:
        return size, 1
    cs = 10 * 1024 * 1024
    return cs, size // cs


# ---------------------------------------------------------------- gönderilecek video

def item_file(s, kind: str, ref_id: int) -> tuple[Path, str]:
    """(dosya, başlık). Yalnız onaylanmış videolar."""
    if kind == "kesit":
        c = s.get(Clip, ref_id)
        if c is None or c.status != "onaylandi" or not c.output_path:
            raise PublishError("Yalnızca onaylanmış konser kesitleri gönderilebilir.")
        return Path(c.output_path), f"Konser kesiti #{c.id}"
    if kind == "uretim":
        it = s.get(ProductionItem, ref_id)
        if it is None or it.status != "onaylandi" or not it.output_path:
            raise PublishError("Yalnızca onaylanmış şarkı videoları gönderilebilir.")
        return Path(it.output_path), f"Şarkı videosu #{it.id}"
    raise PublishError("Bilinmeyen video türü")


def used_today(s, platform: str) -> int:
    return int(s.scalar(select(func.count(Publication.id)).where(
        Publication.platform == platform, Publication.status.in_(ACTIVE),
        Publication.created_at >= now() - timedelta(hours=24))) or 0)


def request_publish(s, kind: str, ref_id: int, platform: str, caption: str, mode: str | None, actor: str | None) -> Publication:
    """Kişinin "Gönder" isteği. Tüm güvenlik kontrolleri burada; geçerse tek bir gönderim işi sıraya alınır."""
    from .jobs import queue
    c = settings_store.get_section(s, "yayin")
    if platform == "instagram":
        if not c.get("instagram_acik", False):
            raise PublishError("Instagram gönderimi Ayarlar'da kapalı.")
        if not load_secret("instagram"):
            raise PublishError("Instagram bağlı değil.")
        mode = mode or str(c.get("instagram_mod", "deneme"))
        if mode not in ("deneme", "normal"):
            raise PublishError("Instagram için mod: deneme ya da normal")
        limit = int(c.get("instagram_gunluk_sinir", 3))
    elif platform == "tiktok":
        if not c.get("tiktok_acik", False):
            raise PublishError("TikTok gönderimi Ayarlar'da kapalı.")
        if not load_secret("tiktok"):
            raise PublishError("TikTok bağlı değil.")
        mode, limit = "taslak", int(c.get("tiktok_gunluk_sinir", 3))
    else:
        raise PublishError("Bilinmeyen platform")
    path, _ = item_file(s, kind, ref_id)
    if not path.exists():
        raise PublishError("Video dosyası bulunamadı.")
    dup = s.scalar(select(Publication).where(Publication.kind == kind, Publication.ref_id == ref_id,
                                             Publication.platform == platform, Publication.status.in_(ACTIVE)))
    if dup is not None:
        raise PublishError("Bu video bu platforma zaten gönderildi ya da gönderiliyor.")
    if used_today(s, platform) >= limit:
        raise PublishError(f"Son 24 saatteki gönderim sınırına ulaşıldı ({limit}). Sınır Ayarlar → Yayın'dan değişir.")
    if len(caption) > 2200:
        raise PublishError("Açıklama en fazla 2200 karakter olabilir.")
    pub = Publication(kind=kind, ref_id=ref_id, platform=platform, mode=mode, caption=caption, created_by=actor)
    s.add(pub)
    s.flush()
    job = queue.enqueue(s, "instagram_gonder" if platform == "instagram" else "tiktok_taslak",
                        {"yayin_id": pub.id}, created_by=actor, max_attempts=1)
    pub.job_id = job.id
    return pub


def _load(pid: int) -> tuple[Publication, Path]:
    with session_scope() as s:
        pub = s.get(Publication, pid)
        if pub is None:
            raise PermanentError("Gönderim kaydı bulunamadı")
        path, _ = item_file(s, pub.kind, pub.ref_id)
        s.expunge(pub)
        return pub, path


def _set(pid: int, **kv) -> None:
    with session_scope() as s:
        pub = s.get(Publication, pid)
        for k, v in kv.items():
            setattr(pub, k, v)


def _fail(payload: dict) -> None:
    with session_scope() as s:
        pub = s.get(Publication, int(payload["yayin_id"]))
        if pub and pub.status != "gonderildi":
            pub.status, pub.file_token = "hata", None
            from .models import Job
            j = s.get(Job, pub.job_id) if pub.job_id else None
            pub.error = (j.error or "").split("\n")[0][:500] if j else pub.error


@handler("instagram_gonder", "Instagram'a gönderim", on_final_failure=_fail)
def instagram_send(ctx: Context) -> dict:
    pid = int(ctx.payload["yayin_id"])
    pub, path = _load(pid)
    if pub.remote_id:
        return {"zaten": pub.remote_id}   # bir daha yayınlama
    info = load_secret("instagram")
    if not info:
        raise PermanentError("Instagram bağlı değil")
    c = cfg()
    ver, token, uid, base = ig_version(), info["access_token"], info["user_id"], _ig_base(info)
    ft = pysecrets.token_urlsafe(32)
    _set(pid, status="gonderiliyor", file_token=ft,
         file_token_until=now() + timedelta(minutes=float(c.get("dosya_baglantisi_dakika", 120))))
    video_url = f"{env().public_url.rstrip('/')}/api/yayin-dosya/{ft}"
    data = {"media_type": "REELS", "video_url": video_url, "caption": pub.caption, "access_token": token}
    if pub.mode == "deneme":
        data["trial_params"] = json.dumps({"graduation_strategy": "MANUAL"})
    else:
        data["share_to_feed"] = "true"
    ctx.progress(10, "Instagram'a bildiriliyor")
    r = requests.post(f"{base}/{ver}/{uid}/media", data=data, timeout=TIMEOUT)
    if r.status_code != 200 or "id" not in r.json():
        raise PermanentError(f"Instagram kabul etmedi: {_err_text(r)}")
    cid = str(r.json()["id"])
    _set(pid, container_id=cid)
    wait = float(c.get("instagram_bekleme_dakika", 15)) * 60
    t0 = time.time()
    while True:
        ctx.progress(min(85, 15 + 70 * (time.time() - t0) / wait), "Instagram videoyu işliyor")
        st = requests.get(f"{base}/{ver}/{cid}", params={"fields": "status_code,status", "access_token": token},
                          timeout=TIMEOUT)
        code = st.json().get("status_code") if st.status_code == 200 else None
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise PermanentError(f"Instagram videoyu işleyemedi: {st.json().get('status') or code}")
        if time.time() - t0 > wait:
            raise PermanentError("Instagram videoyu zamanında işlemedi; gönderilmedi.")
        time.sleep(float(c.get("instagram_kontrol_saniye", 10)))
    ctx.progress(90, "Yayınlanıyor")
    r = requests.post(f"{base}/{ver}/{uid}/media_publish", data={"creation_id": cid, "access_token": token},
                      timeout=TIMEOUT)
    if r.status_code != 200 or "id" not in r.json():
        raise PermanentError(f"Instagram yayınlamadı: {_err_text(r)}")
    mid = str(r.json()["id"])
    _set(pid, remote_id=mid, status="gonderildi", done_at=now(), file_token=None, error=None)
    link = None
    try:
        p = requests.get(f"{base}/{ver}/{mid}", params={"fields": "permalink", "access_token": token}, timeout=TIMEOUT)
        link = p.json().get("permalink") if p.status_code == 200 else None
    except requests.RequestException:
        pass
    _set(pid, permalink=link)
    return {"medya_id": mid, "baglanti": link, "mod": pub.mode}


@handler("tiktok_taslak", "TikTok'a taslak gönderim", on_final_failure=_fail)
def tiktok_send(ctx: Context) -> dict:
    pid = int(ctx.payload["yayin_id"])
    pub, path = _load(pid)
    if pub.remote_id:
        return {"zaten": pub.remote_id}
    token = tt_token()
    size = path.stat().st_size
    cs, n = tt_chunks(size)
    _set(pid, status="gonderiliyor")
    ctx.progress(5, "TikTok'a bildiriliyor")
    h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
    r = requests.post(f"{TT_BASE}/v2/post/publish/inbox/video/init/", headers=h, timeout=TIMEOUT, json={
        "source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": cs, "total_chunk_count": n}})
    j = r.json() if r.content else {}
    if r.status_code != 200 or (j.get("error") or {}).get("code", "ok") != "ok":
        raise PermanentError(f"TikTok kabul etmedi: {_err_text(r)}")
    publish_id, upload_url = j["data"]["publish_id"], j["data"]["upload_url"]
    _set(pid, container_id=publish_id)
    with open(path, "rb") as f:
        for i in range(n):
            a = i * cs
            b = size - 1 if i == n - 1 else a + cs - 1
            f.seek(a)
            chunk = f.read(b - a + 1)
            ctx.progress(10 + 60 * i / n, f"Yükleniyor ({i + 1}/{n})")
            u = requests.put(upload_url, data=chunk, timeout=300, headers={
                "Content-Type": "video/mp4", "Content-Length": str(len(chunk)), "Content-Range": f"bytes {a}-{b}/{size}"})
            if u.status_code not in (200, 201, 206):
                raise PermanentError(f"TikTok yüklemesi kesildi (HTTP {u.status_code})")
    t0 = time.time()
    while True:
        ctx.progress(min(95, 75 + (time.time() - t0) / 20), "TikTok işliyor")
        st = requests.post(f"{TT_BASE}/v2/post/publish/status/fetch/", headers=h, json={"publish_id": publish_id},
                           timeout=TIMEOUT)
        d = (st.json() or {}).get("data") or {}
        if d.get("status") in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            break
        if d.get("status") == "FAILED":
            raise PermanentError(f"TikTok videoyu işleyemedi: {d.get('fail_reason') or 'bilinmeyen neden'}")
        if time.time() - t0 > 600:
            raise PermanentError("TikTok videoyu zamanında işlemedi.")
        time.sleep(5)
    _set(pid, remote_id=publish_id, status="gonderildi", done_at=now(), error=None)
    return {"publish_id": publish_id, "not": "TikTok uygulamasındaki bildirimden taslağı açıp siz paylaşırsınız"}


def public_file(token: str) -> Path | None:
    """Instagram'ın videoyu okuması için geçici, tek videoya özel bağlantı (gönderim bitince kapanır)."""
    if not token or len(token) < 30:
        return None
    with session_scope() as s:
        pub = s.scalar(select(Publication).where(Publication.file_token == token))
        if pub is None or pub.status != "gonderiliyor" or not pub.file_token_until or pub.file_token_until < now():
            return None
        path, _ = item_file(s, pub.kind, pub.ref_id)
    return path if path.exists() else None


_last_tick = [0.0]


def scheduler_tick() -> None:
    """Saatte bir: Instagram anahtarını (haftada bir) yeniler. Gönderim başlatmaz."""
    if time.time() - _last_tick[0] < 3600:
        return
    _last_tick[0] = time.time()
    try:
        ig_refresh()
    except (requests.RequestException, KeyError, ValueError):
        pass
