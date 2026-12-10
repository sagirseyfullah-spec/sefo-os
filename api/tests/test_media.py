"""Medya Arşivi: video yükleme, bilgi okuma (döndürülmüş telefon videosu dahil), hafif kopya, orijinalin korunması."""

import hashlib
import os
import stat
import subprocess

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import access
from app.db import Base, engine, session_scope
from app.jobs import worker
from app.main import app
from app.models import MediaFile
from app.startup import init_db


def make_video(path, w=1080, h=1920, seconds=6, rotate=None, audio=True):
    args = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=30:duration={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio:
        args += ["-c:a", "aac", "-shortest"]
    if rotate is None:
        subprocess.run([*args, str(path)], check=True)
        return path
    # Döndürme bilgisi (telefonların yaptığı gibi) kopyalama sırasında eklenir; görüntü yeniden kodlanmaz.
    raw = path.with_name("ham_" + path.name)
    subprocess.run([*args, str(raw)], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-display_rotation:v:0", str(rotate), "-i", str(raw), "-c", "copy", str(path)], check=True)
    return path


@pytest.fixture
def c():
    Base.metadata.drop_all(engine)
    init_db()
    with session_scope() as s:
        s.execute(text("UPDATE app_settings SET value='0' WHERE key='kuyruk.bekleme_saniye'"))
        code = access.rotate_code(s)
    client = TestClient(app)
    client.get(f"/g/{code}", follow_redirects=False)
    return client


def upload(c, path, chunk=512 * 1024):
    data = path.read_bytes()
    r = c.post("/api/yuklemeler", json={"dosya_adi": path.name, "boyut": len(data), "tur": "video"})
    assert r.status_code == 200, r.text
    uid, pos = r.json()["id"], 0
    while pos < len(data):
        r = c.put(f"/api/yuklemeler/{uid}?baslangic={pos}", content=data[pos:pos + chunk])
        assert r.status_code == 200, r.text
        pos = r.json()["alinan"]
    return c.post(f"/api/yuklemeler/{uid}/tamamla")


def test_vertical_video_end_to_end(c, tmp_path):
    v = make_video(tmp_path / "İstanbul konser 01.mp4")
    h0 = hashlib.sha256(v.read_bytes()).hexdigest()
    r = upload(c, v)
    assert r.status_code == 200, r.text
    mid = r.json()["hedef_id"]
    d = c.get(f"/api/medya/{mid}").json()
    assert d["yon"] == "dikey" and d["genislik"] == 1080 and d["yukseklik"] == 1920 and d["ses_var"]
    assert abs(d["sure"] - 6) < 0.3 and d["durum"] == "hazirlaniyor"

    assert worker.run_one()
    d = c.get(f"/api/medya/{mid}").json()
    assert d["is"]["durum"] == "succeeded", d["is"]
    assert d["durum"] == "hazir" and d["onizleme"] and d["kucuk_resim"]

    with session_scope() as s:
        m = s.get(MediaFile, mid)
        orig, proxy = m.original_path, m.proxy_path
    assert hashlib.sha256(open(orig, "rb").read()).hexdigest() == h0           # orijinal değişmedi
    assert not os.stat(orig).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                          "-of", "csv=p=0", proxy], capture_output=True, text=True).stdout.strip()
    assert out == "540,960"                                                    # hafif kopya dikey, 960 yükseklik
    assert c.get(f"/api/medya/{mid}/onizleme", headers={"Range": "bytes=0-9"}).status_code == 206
    assert c.get(f"/api/medya/{mid}/kucuk-resim").headers["content-type"] == "image/jpeg"


def test_rotated_phone_video_is_vertical(c, tmp_path):
    # Telefonlar çoğu zaman yatay kaydedip "90° döndür" bilgisi ekler.
    v = make_video(tmp_path / "telefon.mp4", w=1920, h=1080, seconds=3, rotate=90)
    mid = upload(c, v).json()["hedef_id"]
    d = c.get(f"/api/medya/{mid}").json()
    assert d["yon"] == "dikey" and d["genislik"] == 1080 and d["yukseklik"] == 1920
    worker.run_one()
    assert c.get(f"/api/medya/{mid}").json()["durum"] == "hazir"


def test_duplicate_wrong_type_and_metadata(c, tmp_path):
    v = make_video(tmp_path / "a.mov", seconds=2, audio=False)
    first = upload(c, v).json()
    again = upload(c, v).json()
    assert again["tekrar"] is True and again["hedef_id"] == first["hedef_id"]
    assert c.post("/api/yuklemeler", json={"dosya_adi": "x.exe", "boyut": 10, "tur": "video"}).status_code == 422
    fake = tmp_path / "sahte.mp4"
    fake.write_bytes(b"0" * 5000)
    assert upload(c, fake).status_code == 422

    mid = first["hedef_id"]
    r = c.put(f"/api/medya/{mid}", json={"sehir": "İzmir", "mekan": "Açıkhava", "tarih_konser": "2026-08-30", "not": "pirotekni var"})
    assert r.status_code == 200 and r.json()["sehir"] == "İzmir"
    assert c.put(f"/api/medya/{mid}", json={"tarih_konser": "30.08.2026"}).status_code == 422
    assert c.put(f"/api/medya/{mid}", json={"sarki_id": 999}).status_code == 422
    lst = c.get("/api/medya?q=izmir").json()
    assert lst["toplam"] == 1
    assert c.get("/api/medya?yon=yatay").json()["toplam"] == 0


def test_file_responses_release_db_connection(c, tmp_path, monkeypatch):
    """Video/küçük resim gönderilirken veritabanı bağlantısı tutulmamalı. Tutulursa yavaş mobil
    bağlantıda birkaç video havuzu doldurur ve tüm uygulama "Load failed" ile kilitlenir."""
    from starlette.responses import FileResponse

    mid = upload(c, make_video(tmp_path / "akis.mp4", seconds=2)).json()["hedef_id"]
    assert worker.run_one()

    held = []
    orig = FileResponse.__call__

    async def spy(self, scope, receive, send):
        held.append(engine.pool.checkedout())
        return await orig(self, scope, receive, send)

    monkeypatch.setattr(FileResponse, "__call__", spy)
    assert c.get(f"/api/medya/{mid}/onizleme", headers={"Range": "bytes=0-9"}).status_code == 206
    assert c.get(f"/api/medya/{mid}/kucuk-resim").status_code == 200
    assert held == [0, 0]
