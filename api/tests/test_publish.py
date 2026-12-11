"""Yayın Merkezi: Instagram (deneme reels) ve TikTok (taslak) gönderimi — dış servisler taklit edilir.

Güvenlik kuralları sınanır: kapalıyken gönderilmez, yalnız onaylı video, aynı video iki kez gitmez, günlük sınır,
tekrar deneme yok, geçici dosya bağlantısı yalnız gönderim sırasında çalışır, otomatik gönderim yoktur."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app import publish
from app.db import session_scope
from app.jobs import worker
from app.models import Clip, Job, MediaFile, Publication
from tests.test_media import c, make_video  # noqa: F401


class R:
    def __init__(self, status=200, body=None):
        self.status_code, self._b = status, body or {}
        self.content = json.dumps(self._b).encode()
        self.headers = {"content-type": "application/json"}

    def json(self):
        return self._b


@pytest.fixture
def clip(c, tmp_path):  # noqa: F811
    v = make_video(tmp_path / "k.mp4", 270, 480, 2)
    with session_scope() as s:
        m = MediaFile(original_filename="a.mp4", size=1, status="hazir")
        s.add(m)
        s.flush()
        ok = Clip(media_id=m.id, start=0, end=20, status="onaylandi", output_path=str(v))
        wait = Clip(media_id=m.id, start=20, end=40, status="hazir", output_path=str(v))
        s.add_all([ok, wait])
        s.flush()
        return ok.id, wait.id


def _tt_env(monkeypatch):
    real = publish.env()
    fake = type("E", (), {"tiktok_client_key": "ck", "tiktok_client_secret": "cs", "public_url": "https://ornek",
                          "data_dir": real.data_dir})()
    monkeypatch.setattr(publish, "env", lambda: fake)


def _on(**kv):
    with session_scope() as s:
        for k, v in kv.items():
            s.execute(text("UPDATE app_settings SET value = CAST(:v AS jsonb) WHERE key = :k"),
                      {"k": f"yayin.{k}", "v": json.dumps(v)})


def test_instagram_trial_reel_flow_and_safety(c, clip, monkeypatch):  # noqa: F811
    ok, wait = clip
    calls = []
    fetched = {}

    def fake_get(url, params=None, timeout=None, **k):
        calls.append(("GET", url, dict(params or {})))
        if url.endswith("/me"):
            return R(200, {"user_id": "1784", "username": "sefo"})
        if url.endswith("/C1"):
            n = sum(1 for x in calls if x[1].endswith("/C1"))
            # Instagram videoyu bizim geçici bağlantımızdan okur
            if n == 1:
                tok = calls_post[0][2]["video_url"].rsplit("/", 1)[1]
                fetched["kod"] = c.get(f"/api/yayin-dosya/{tok}", cookies={}).status_code
            return R(200, {"status_code": "IN_PROGRESS" if n == 1 else "FINISHED"})
        if url.endswith("/M1"):
            return R(200, {"permalink": "https://www.instagram.com/reel/abc/"})
        return R(404)

    calls_post = []

    def fake_post(url, data=None, timeout=None, **k):
        calls_post.append(("POST", url, dict(data or {})))
        if url.endswith("/1784/media"):
            return R(200, {"id": "C1"})
        if url.endswith("/1784/media_publish"):
            return R(200, {"id": "M1"})
        return R(400, {"error": {"message": "x"}})

    monkeypatch.setattr(publish.requests, "get", fake_get)
    monkeypatch.setattr(publish.requests, "post", fake_post)
    monkeypatch.setattr(publish.time, "sleep", lambda *_: None)

    body = {"tur": "kesit", "id": ok, "platform": "instagram", "aciklama": "Konser #sefo"}
    # Kapalı ve bağlı değilken gönderilmez
    assert c.post("/api/yayin/gonder", json=body).status_code == 409
    _on(instagram_acik=True)
    r = c.post("/api/yayin/gonder", json=body)
    assert r.status_code == 409 and "bağlı değil" in r.json()["detail"]
    assert c.post("/api/yayin/instagram/baglan", json={"anahtar": "IGAA" + "x" * 40}).json()["kullanici"] == "sefo"
    st = c.get("/api/yayin/durum").json()
    assert st["instagram"]["bagli"] and "access_token" not in json.dumps(st) and "IGAA" not in json.dumps(st)
    # Onaylanmamış video gönderilmez
    assert c.post("/api/yayin/gonder", json={**body, "id": wait}).status_code == 409
    r = c.post("/api/yayin/gonder", json=body)
    assert r.status_code == 200 and r.json()["mod"] == "deneme"
    # Aynı video ikinci kez gönderilemez (çift tıklama dahil)
    assert c.post("/api/yayin/gonder", json=body).status_code == 409
    with session_scope() as s:
        assert s.scalar(select(Job).where(Job.type == "instagram_gonder")).max_attempts == 1
    assert worker.run_one()
    media = calls_post[0][2]
    assert media["media_type"] == "REELS" and json.loads(media["trial_params"]) == {"graduation_strategy": "MANUAL"}
    assert "share_to_feed" not in media and media["caption"] == "Konser #sefo"
    assert media["video_url"].startswith("http") and "/api/yayin-dosya/" in media["video_url"]
    assert fetched["kod"] == 200                         # Instagram gönderim sırasında videoyu okuyabildi
    assert calls_post[1][2]["creation_id"] == "C1"
    with session_scope() as s:
        p = s.scalar(select(Publication))
        assert p.status == "gonderildi" and p.remote_id == "M1" and p.permalink.endswith("/abc/") and p.file_token is None
    tok = media["video_url"].rsplit("/", 1)[1]
    assert c.get(f"/api/yayin-dosya/{tok}").status_code == 404   # bağlantı kapandı
    assert c.get("/api/yayin-dosya/uydurma-" + "x" * 40).status_code == 404
    hist = c.get("/api/yayin/gecmis").json()
    assert hist[0]["durum"] == "gonderildi" and hist[0]["baglanti"]
    cand = {(x["tur"], x["id"]): x for x in c.get("/api/yayin/adaylar").json()}
    assert ("kesit", wait) not in cand and cand[("kesit", ok)]["gonderimler"]["instagram"]["durum"] == "gonderildi"


def test_instagram_failure_daily_limit_and_no_auto_retry(c, clip, monkeypatch, tmp_path):  # noqa: F811
    ok, _ = clip
    publish.save_secret("instagram", {"access_token": "t", "user_id": "1", "saved_at": publish.now().isoformat()})
    _on(instagram_acik=True, instagram_gunluk_sinir=1)
    monkeypatch.setattr(publish.requests, "post", lambda *a, **k: R(400, {"error": {"message": "Bad video"}}))
    assert c.post("/api/yayin/gonder", json={"tur": "kesit", "id": ok, "platform": "instagram", "mod": "normal"}).status_code == 200
    assert worker.run_one()
    assert worker.run_one() is False                      # kendiliğinden tekrar denenmez
    with session_scope() as s:
        p = s.scalar(select(Publication))
        assert p.status == "hata" and "Bad video" in p.error and p.file_token is None
    # Hatalı gönderim sınırı doldurmaz ve aynı video yeniden gönderilebilir; ikinci başarılı istek sınıra takılır
    assert c.post("/api/yayin/gonder", json={"tur": "kesit", "id": ok, "platform": "instagram"}).status_code == 200
    with session_scope() as s:
        m = MediaFile(original_filename="b.mp4", size=1, status="hazir")
        s.add(m)
        s.flush()
        other = Clip(media_id=m.id, start=0, end=20, status="onaylandi", output_path=str(make_video(tmp_path / "o.mp4", 270, 480, 1)))
        s.add(other)
        s.flush()
        oid = other.id
    r = c.post("/api/yayin/gonder", json={"tur": "kesit", "id": oid, "platform": "instagram"})
    assert r.status_code == 409 and "sınır" in r.json()["detail"]


def test_tiktok_draft_flow(c, clip, monkeypatch):  # noqa: F811
    ok, _ = clip
    _tt_env(monkeypatch)
    # Bağlantı: yetki adresi → geri dönüş (durum doğrulanır)
    url = c.get("/api/yayin/tiktok/baglan").json()["adres"]
    assert "video.upload" in url and "client_key=ck" in url and "redirect_uri=https%3A%2F%2Fornek%2Fapi%2Fyayin%2Ftiktok%2Fgeri-donus" in url
    state = url.split("state=")[1]
    posts = []

    def fake_post(url, data=None, json=None, headers=None, timeout=None, **k):
        posts.append((url, data, json))
        if url.endswith("/oauth/token/"):
            return R(200, {"access_token": "AT", "refresh_token": "RT", "open_id": "o", "expires_in": 86400,
                           "refresh_expires_in": 31536000, "scope": "video.upload"})
        if url.endswith("/inbox/video/init/"):
            return R(200, {"data": {"publish_id": "P1", "upload_url": "https://up/1"}, "error": {"code": "ok"}})
        if url.endswith("/status/fetch/"):
            return R(200, {"data": {"status": "SEND_TO_USER_INBOX"}, "error": {"code": "ok"}})
        return R(400)
    puts = []
    monkeypatch.setattr(publish.requests, "post", fake_post)
    monkeypatch.setattr(publish.requests, "put", lambda url, data=None, headers=None, timeout=None: (puts.append(headers), R(201))[1])
    monkeypatch.setattr(publish.time, "sleep", lambda *_: None)
    assert c.get("/api/yayin/tiktok/geri-donus?code=X&state=yanlis", follow_redirects=False).headers["location"].endswith("tiktok=hata")
    url = c.get("/api/yayin/tiktok/baglan").json()["adres"]
    state = url.split("state=")[1]
    assert c.get(f"/api/yayin/tiktok/geri-donus?code=X&state={state}", follow_redirects=False).headers["location"].endswith("tiktok=baglandi")
    assert publish.load_secret("tiktok")["refresh_token"] == "RT"
    body = {"tur": "kesit", "id": ok, "platform": "tiktok"}
    assert c.post("/api/yayin/gonder", json=body).status_code == 409   # kapalı
    _on(tiktok_acik=True)
    assert c.post("/api/yayin/gonder", json=body).json()["mod"] == "taslak"
    assert worker.run_one()
    init = next(p for p in posts if p[0].endswith("/init/"))[2]["source_info"]
    assert init["source"] == "FILE_UPLOAD" and init["total_chunk_count"] == 1 and init["chunk_size"] == init["video_size"]
    assert puts[0]["Content-Range"] == f"bytes 0-{init['video_size'] - 1}/{init['video_size']}"
    with session_scope() as s:
        assert s.scalar(select(Publication)).status == "gonderildi"
    assert c.post("/api/yayin/gonder", json=body).status_code == 409   # ikinci kez değil


def test_tiktok_chunks_and_token_refresh(c, monkeypatch):  # noqa: F811
    mb = 1024 * 1024
    assert publish.tt_chunks(30 * mb) == (30 * mb, 1)
    cs, n = publish.tt_chunks(105 * mb)
    assert cs == 10 * mb and n == 10 and 105 * mb - cs * (n - 1) <= 64 * mb
    _tt_env(monkeypatch)
    publish.save_secret("tiktok", {"access_token": "eski", "refresh_token": "RT", "open_id": "o",
                                   "expires_at": (publish.now() + timedelta(minutes=5)).isoformat()})
    monkeypatch.setattr(publish.requests, "post", lambda *a, **k: R(200, {"access_token": "yeni", "refresh_token": "RT2",
                                                                          "expires_in": 86400}))
    assert publish.tt_token() == "yeni" and publish.load_secret("tiktok")["refresh_token"] == "RT2"


def test_no_automatic_publishing_anywhere():
    """Kural: gönderim işi yalnız request_publish (kişinin isteği) ile sıraya girer."""
    import re
    from pathlib import Path
    import inspect
    hits = [str(p) for p in Path("app").rglob("*.py")
            if re.search(r"enqueue\([^)]*\"(instagram_gonder|tiktok_taslak)\"", p.read_text(), re.S)]
    assert hits == ["app/publish.py"], hits
    src = Path("app/publish.py").read_text()
    assert src.count("queue.enqueue(") == 1 and "queue.enqueue(" in inspect.getsource(publish.request_publish)
    # request_publish yalnızca Yayın Merkezi'nin "gönder" ucundan çağrılır
    callers = [str(p) for p in Path("app").rglob("*.py") if "request_publish(" in p.read_text()]
    assert sorted(callers) == ["app/publish.py", "app/routes/publish.py"], callers


def test_instagram_unified_login_system_user_token(c, clip, monkeypatch):  # noqa: F811
    """Yeni Meta uygulamaları: sistem kullanıcısı anahtarı (süresiz), graph.facebook.com, hesap assigned_instagram_accounts."""
    ok, _ = clip
    seen = []

    def fake_get(url, params=None, timeout=None, **k):
        seen.append(url)
        if url.endswith("/me/assigned_instagram_accounts"):
            return R(200, {"data": [{"id": "17841", "username": "sefo"}]})
        if url.endswith("/C9"):
            return R(200, {"status_code": "FINISHED"})
        if url.endswith("/M9"):
            return R(200, {"permalink": "https://www.instagram.com/reel/x/"})
        return R(400, {"error": {"message": "yok"}})
    posts = []

    def fake_post(url, data=None, timeout=None, **k):
        posts.append(url)
        return R(200, {"id": "C9" if url.endswith("/media") else "M9"})
    monkeypatch.setattr(publish.requests, "get", fake_get)
    monkeypatch.setattr(publish.requests, "post", fake_post)
    monkeypatch.setattr(publish.time, "sleep", lambda *_: None)
    st = c.post("/api/yayin/instagram/baglan", json={"anahtar": "EAAB" + "y" * 60}).json()
    assert st["kullanici"] == "sefo" and st["suresiz"] is True
    assert seen[0].startswith("https://graph.facebook.com/v27.0/")
    assert publish.ig_refresh(force=True) is False             # süresiz anahtar yenilenmez
    _on(instagram_acik=True)
    assert c.post("/api/yayin/gonder", json={"tur": "kesit", "id": ok, "platform": "instagram"}).status_code == 200
    assert worker.run_one()
    assert posts == ["https://graph.facebook.com/v27.0/17841/media", "https://graph.facebook.com/v27.0/17841/media_publish"]


def test_instagram_unified_login_page_fallback_and_many_accounts(c, monkeypatch):  # noqa: F811
    def fake_get(url, params=None, timeout=None, **k):
        if url.endswith("/assigned_instagram_accounts"):
            return R(400, {"error": {"message": "desteklenmiyor"}})
        return R(200, {"data": [{"instagram_business_account": {"id": "178411", "username": "sefo"}},
                                {"instagram_business_account": {"id": "178412", "username": "baska"}}, {"id": "sayfa"}]})
    monkeypatch.setattr(publish.requests, "get", fake_get)
    r = c.post("/api/yayin/instagram/baglan", json={"anahtar": "EAAB" + "y" * 60})
    assert r.status_code == 422 and "@sefo" in r.json()["detail"] and "@baska" in r.json()["detail"]
    assert c.post("/api/yayin/instagram/baglan", json={"anahtar": "EAAB" + "y" * 60, "hesap_id": "178411"}).json()["kullanici"] == "sefo"
