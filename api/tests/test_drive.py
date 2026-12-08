"""Google Drive: anahtar doğrulama, klasör ekleme, tarama (indirmeden), kopya tespiti, hazırlama, hatalar.

Gerçek Google hesabı bu ortamda yok; Drive API'si, gerçek API'nin yanıt biçimini taklit eden bir
test sunucusuyla değiştirilir (yalnızca testlerde). Gerçek bağlantı sunucuda kullanıcının hesabıyla denenecek.
"""

import hashlib
import json
from pathlib import Path

import pytest

from app import drive
from app.config import env
from app.db import session_scope
from app.jobs import worker
from app.models import MediaFile
from tests.test_media import c, make_video  # noqa: F401

FOLDER = "application/vnd.google-apps.folder"
CRED = {"type": "service_account", "client_email": "sefo-drive@proje.iam.gserviceaccount.com",
        "private_key": "-----BEGIN PRIVATE KEY-----\nTEST\n-----END PRIVATE KEY-----\n",
        "token_uri": "https://oauth2.googleapis.com/token"}


class Resp:
    def __init__(self, status: int, body: dict | bytes):
        self.status_code = status
        self._body = body
        self.text = body.decode("latin1") if isinstance(body, bytes) else json.dumps(body)

    def json(self):
        return self._body

    def iter_content(self, chunk_size=1):
        b = self._body
        for i in range(0, len(b), chunk_size):
            yield b[i:i + chunk_size]

    def close(self):
        pass


class FakeDrive:
    """Drive v3 'files' uç noktasının küçük bir taklidi. Yalnızca GET (okuma) destekler."""

    def __init__(self):
        self.files: dict[str, dict] = {}
        self.requests: list[tuple[str, dict]] = []

    def add(self, fid, name, parent=None, mime="video/mp4", content: bytes | None = None, meta=None):
        f = {"id": fid, "name": name, "mimeType": mime, "parents": [parent] if parent else []}
        if content is not None:
            f["size"] = str(len(content))
            f["md5Checksum"] = hashlib.md5(content).hexdigest()  # noqa: S324
            f["_content"] = content
        if meta:
            f["videoMediaMetadata"] = meta
        self.files[fid] = f

    def get(self, url, params=None, stream=False, timeout=None, headers=None):
        assert headers["Authorization"] == "Bearer test-token"
        self.requests.append((url, params or {}))
        public = lambda f: {k: v for k, v in f.items() if not k.startswith("_") and k != "parents"}  # noqa: E731
        if url.endswith("/files"):
            parent = params["q"].split("'")[1]
            items = [public(f) for f in self.files.values() if parent in f["parents"]]
            page = int(params.get("pageToken", 0))
            body = {"files": items[page * 2:(page + 1) * 2]}  # sayfalamayı da sına: sayfa başına 2
            if (page + 1) * 2 < len(items):
                body["nextPageToken"] = str(page + 1)
            return Resp(200, body)
        fid = url.rsplit("/", 1)[1]
        f = self.files.get(fid)
        if f is None:
            return Resp(404, {"error": {"code": 404}})
        if params.get("alt") == "media":
            return Resp(200, f["_content"])
        return Resp(200, public(f))


@pytest.fixture(autouse=True)
def no_credentials():
    drive.delete_credentials()
    drive._token_cache.clear()
    yield
    drive.delete_credentials()


@pytest.fixture
def fake(monkeypatch):
    fd = FakeDrive()
    monkeypatch.setattr(drive, "access_token", lambda info: "test-token")
    monkeypatch.setattr(drive.DriveClient, "__post_init__", lambda self: setattr(self, "session", fd))
    return fd


def test_parse_folder_id():
    fid = "1AbCdEfGhIjKlMnOp_qr-st"
    assert drive.parse_folder_id(f"https://drive.google.com/drive/folders/{fid}?usp=sharing") == fid
    assert drive.parse_folder_id(f"https://drive.google.com/drive/u/0/folders/{fid}") == fid
    assert drive.parse_folder_id(fid) == fid
    with pytest.raises(drive.DriveError):
        drive.parse_folder_id("https://example.com/")


def test_credentials_validation_and_storage(c, fake):  # noqa: F811
    assert c.get("/api/drive").json()["bagli"] is False
    assert c.put("/api/drive/kimlik", json={"json_metin": "bu json değil"}).status_code == 422
    assert c.put("/api/drive/kimlik", json={"json_metin": json.dumps({"type": "user"})}).status_code == 422
    r = c.put("/api/drive/kimlik", json={"json_metin": json.dumps(CRED)})
    assert r.status_code == 200 and r.json()["hesap_eposta"] == CRED["client_email"]
    st = c.get("/api/drive").json()
    assert st["bagli"] and st["hesap_eposta"] == CRED["client_email"]
    assert "private_key" not in json.dumps(st)  # gizli anahtar asla dışarı verilmez
    p = Path(env().data_dir) / "secrets" / "google-service-account.json"
    assert p.stat().st_mode & 0o077 == 0  # yalnızca sahibi okuyabilir
    assert c.delete("/api/drive/kimlik").status_code == 200 and not p.exists()


def test_scan_prepare_and_duplicates(c, fake, tmp_path):  # noqa: F811
    vid = make_video(tmp_path / "a.mp4", w=720, h=1280, seconds=4).read_bytes()
    other = make_video(tmp_path / "b.mp4", w=1280, h=720, seconds=3).read_bytes()
    fake.add("ROOTFOLDER0001", "Konserler", mime=FOLDER)
    fake.add("SUBFOLDER0001", "2024 İzmir", parent="ROOTFOLDER0001", mime=FOLDER)
    fake.add("v1", "izmir_nakarat.mp4", parent="ROOTFOLDER0001", content=vid, meta={"width": 720, "height": 1280, "durationMillis": "4000"})
    fake.add("v2", "izmir_kopya.mov", parent="SUBFOLDER0001", mime="video/quicktime", content=vid)   # aynı içerik
    fake.add("v3", "yatay.mp4", parent="SUBFOLDER0001", content=other)
    fake.add("d1", "notlar.pdf", parent="ROOTFOLDER0001", mime="application/pdf", content=b"pdf")

    c.put("/api/drive/kimlik", json={"json_metin": json.dumps(CRED)})
    assert c.post("/api/drive/klasorler", json={"baglanti": "https://drive.google.com/drive/folders/YOKBOYLEKLASOR"}).status_code == 422
    assert c.post("/api/drive/klasorler", json={"baglanti": "v1aaaaaaaaaa"}).status_code == 422  # klasör değil / yok
    r = c.post("/api/drive/klasorler", json={"baglanti": "https://drive.google.com/drive/folders/ROOTFOLDER0001"})
    assert r.status_code == 200 and r.json()["ad"] == "Konserler"
    assert c.post("/api/drive/klasorler", json={"baglanti": "ROOTFOLDER0001"}).status_code == 409

    assert worker.run_one() is True  # tarama
    st = c.get("/api/drive").json()
    assert st["is"]["durum"] == "succeeded", st["is"]
    assert st["is"]["sonuc"] == {"yeni": 2, "mevcut": 0, "kopya": 1, "klasor": 2, "video_disi": 1}
    assert st["sayilar"] == {"listede": 2}
    # Tarama hiçbir dosyayı İNDİRMEDİ.
    assert not any(p.get("alt") == "media" for _, p in fake.requests)

    items = c.get("/api/medya").json()["ogeler"]
    v1 = next(x for x in items if x["dosya_adi"] == "izmir_nakarat.mp4")
    assert v1["durum"] == "listede" and v1["drive_yolu"] is None and v1["yon"] == "dikey" and not v1["kucuk_resim"]
    assert next(x for x in items if x["dosya_adi"] == "yatay.mp4")["drive_yolu"] == "2024 İzmir"

    # İkinci tarama: yeni bir şey yok.
    c.post("/api/drive/tara")
    worker.run_one()
    assert c.get("/api/drive").json()["is"]["sonuc"]["mevcut"] == 2

    # Hazırla: indir → hafif kopya → küçük resim → geçici dosyayı sil.
    assert c.post("/api/medya/hazirla", json={"idler": [x["id"] for x in items]}).json()["kuyruga_alinan"] == 2
    assert worker.run_one() and worker.run_one()
    d = c.get(f"/api/medya/{v1['id']}").json()
    assert d["durum"] == "hazir", d["is"]
    assert d["onizleme"] and d["kucuk_resim"] and d["genislik"] == 720 and d["yukseklik"] == 1280
    assert c.get(f"/api/medya/{v1['id']}/onizleme").status_code == 200
    with session_scope() as s:
        m = s.get(MediaFile, v1["id"])
        assert m.sha256 == hashlib.sha256(vid).hexdigest() and m.original_path is None
    assert not list((Path(env().data_dir) / "cache" / "drive").glob("*"))  # geçici kopya silindi
    # Drive'a yalnızca okuma istekleri gitti.
    assert all(url.startswith(drive.API) for url, _ in fake.requests)


def test_prepare_md5_mismatch_and_missing_file(c, fake, tmp_path):  # noqa: F811
    vid = make_video(tmp_path / "a.mp4", seconds=2).read_bytes()
    fake.add("ROOTFOLDER0002", "K", mime=FOLDER)
    fake.add("v1", "a.mp4", parent="ROOTFOLDER0002", content=vid)
    fake.add("v2", "b.mp4", parent="ROOTFOLDER0002", content=vid + b"x")
    c.put("/api/drive/kimlik", json={"json_metin": json.dumps(CRED)})
    c.post("/api/drive/klasorler", json={"baglanti": "ROOTFOLDER0002"})
    worker.run_one()
    items = {x["dosya_adi"]: x for x in c.get("/api/medya").json()["ogeler"]}
    fake.files["v1"]["_content"] = vid[:-10]  # indirme bozuk geldi
    del fake.files["v2"]                      # Drive'dan silinmiş
    c.post("/api/medya/hazirla", json={"idler": [items["a.mp4"]["id"], items["b.mp4"]["id"]]})
    for _ in range(8):
        worker.run_one()
    a = c.get(f"/api/medya/{items['a.mp4']['id']}").json()
    b = c.get(f"/api/medya/{items['b.mp4']['id']}").json()
    assert a["durum"] == "hata" and "özet tutmadı" in a["is"]["hata"]
    assert b["durum"] == "hata" and "paylaşılmamış" in b["is"]["hata"]
    # Hata sonrası tekrar denenebilir.
    fake.files["v1"]["_content"] = vid
    assert c.post(f"/api/medya/{items['a.mp4']['id']}/yeniden-hazirla").status_code == 200
    worker.run_one()
    assert c.get(f"/api/medya/{items['a.mp4']['id']}").json()["durum"] == "hazir"


def test_scan_requires_setup(c):  # noqa: F811
    assert c.post("/api/drive/tara").status_code == 409
    assert c.post("/api/drive/klasorler", json={"baglanti": "ROOTFOLDER0003"}).status_code == 409


def test_broken_key_gives_clear_error(c):  # noqa: F811
    r = c.put("/api/drive/kimlik", json={"json_metin": json.dumps(CRED)})  # gerçek Google'a gitmeden önce anahtar okunamaz
    assert r.status_code == 422 and "Google anahtarı kabul etmedi" in r.json()["detail"]
    assert c.get("/api/drive").json()["bagli"] is False
