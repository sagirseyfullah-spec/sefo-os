"""Music Library: parça parça yükleme (kesinti + devam), şarkı kaydı, analiz işi, elle düzeltme, orijinalin korunması."""

import hashlib
import os
import stat

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import access
from app.db import Base, engine, session_scope
from app.jobs import worker
from app.main import app
from app.startup import init_db
from tests.synth import make_song


@pytest.fixture(scope="module")
def wav(tmp_path_factory):
    p = tmp_path_factory.mktemp("w") / "01 - SEFO - Gece Yarısı (Master).wav"
    make_song(str(p))
    return p


@pytest.fixture
def c():
    Base.metadata.drop_all(engine)
    init_db()
    with session_scope() as s:
        s.execute(text("UPDATE app_settings SET value='0' WHERE key='kuyruk.bekleme_saniye'"))
        code = access.rotate_code(s)
    client = TestClient(app)
    client.get(f"/g/{code}", follow_redirects=False)
    client.headers["x-sefo-ad"] = "Menajer%20%C5%9Eule"   # "Menajer Şule"
    return client


def upload(c, path, chunk=1024 * 1024, interrupt_at: int | None = None):
    data = path.read_bytes()
    r = c.post("/api/yuklemeler", json={"dosya_adi": path.name, "boyut": len(data), "tur": "sarki"})
    assert r.status_code == 200, r.text
    uid = r.json()["id"]
    pos = 0
    while pos < len(data):
        if interrupt_at is not None and pos >= interrupt_at:
            # Bağlantı koptu: istemci kaldığı yeri bilmiyor, sunucuya soruyor ve oradan devam ediyor.
            interrupt_at = None
            bad = c.put(f"/api/yuklemeler/{uid}?baslangic=0", content=data[:chunk])
            assert bad.status_code == 409
            pos = c.get(f"/api/yuklemeler/{uid}").json()["alinan"]
            continue
        part = data[pos:pos + chunk]
        r = c.put(f"/api/yuklemeler/{uid}?baslangic={pos}", content=part)
        assert r.status_code == 200, r.text
        pos = r.json()["alinan"]
    return c.post(f"/api/yuklemeler/{uid}/tamamla")


def test_upload_with_interruption_then_analysis(c, wav):
    original_hash = hashlib.sha256(wav.read_bytes()).hexdigest()
    r = upload(c, wav, interrupt_at=3 * 1024 * 1024)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["baslik"] == "Gece Yarısı" and body["tekrar"] is False
    sid = body["hedef_id"]

    # Saklanan orijinal birebir aynı ve salt-okunur
    d = c.get(f"/api/sarkilar/{sid}").json()
    assert d["durum"] == "hazirlaniyor" and d["yukleyen"] == "Menajer Şule"
    from app.models import Song
    with session_scope() as s:
        master = s.get(Song, sid).master_path
    assert hashlib.sha256(open(master, "rb").read()).hexdigest() == original_hash
    assert not os.stat(master).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)

    # Analiz işi
    assert worker.run_one()
    d = c.get(f"/api/sarkilar/{sid}").json()
    assert d["is"]["durum"] == "succeeded", d["is"]
    assert d["durum"] == "hazir" and abs(d["bpm"] - 120) < 1.5 and d["ton"] == "A minör"
    assert any(b["tur"] == "nakarat" for b in d["bolumler"])
    assert d["analiz"]["kisa_video_onerileri"] and d["ses_var"]
    # Analizden sonra da orijinal değişmemiş
    assert hashlib.sha256(open(master, "rb").read()).hexdigest() == original_hash

    # Dinleme: çalışma kopyası, parça parça (telefon tarayıcıları böyle ister)
    a = c.get(f"/api/sarkilar/{sid}/ses", headers={"Range": "bytes=0-99"})
    assert a.status_code == 206 and len(a.content) == 100


def test_duplicate_and_wrong_type(c, wav, tmp_path):
    first = upload(c, wav).json()
    again = upload(c, wav).json()
    assert again["tekrar"] is True and again["hedef_id"] == first["hedef_id"]
    assert len(c.get("/api/sarkilar").json()) == 1

    r = c.post("/api/yuklemeler", json={"dosya_adi": "sarki.mp3", "boyut": 10, "tur": "sarki"})
    assert r.status_code == 422
    fake = tmp_path / "sahte.wav"
    fake.write_bytes(b"bu bir wav degil" * 100)
    assert upload(c, fake).status_code == 422


def test_manual_corrections_survive_reanalysis(c, wav):
    sid = upload(c, wav).json()["hedef_id"]
    worker.run_one()
    assert c.put(f"/api/sarkilar/{sid}", json={"baslik": "Gece Yarısı (Akustik)", "bpm": 60, "ton": "C majör"}).status_code == 200
    secs = [{"tur": "giris", "baslangic": 0, "bitis": 8}, {"tur": "nakarat", "baslangic": 24, "bitis": 40}]
    assert c.put(f"/api/sarkilar/{sid}/bolumler", json=secs).status_code == 200
    bad = [{"tur": "nakarat", "baslangic": 0, "bitis": 10}, {"tur": "kita", "baslangic": 5, "bitis": 12}]
    assert c.put(f"/api/sarkilar/{sid}/bolumler", json=bad).status_code == 422
    assert c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": "Gece yarısı\nSen yoksun"}).status_code == 200

    assert c.post(f"/api/sarkilar/{sid}/yeniden-analiz").status_code == 200
    assert c.post(f"/api/sarkilar/{sid}/yeniden-analiz").status_code == 409   # zaten sürüyor
    worker.run_one()
    d = c.get(f"/api/sarkilar/{sid}").json()
    assert d["baslik"] == "Gece Yarısı (Akustik)" and d["bpm"] == 60 and d["ton"] == "C majör"
    assert [b["kaynak"] for b in d["bolumler"]] == ["elle", "elle"]
    assert d["analiz"]["bpm_tahmini"] == pytest.approx(120, abs=1.5)   # tahmin ayrıca saklanır
    assert d["sozler"] == "Gece yarısı\nSen yoksun"

    assert c.post(f"/api/sarkilar/{sid}/yz-bolumlerine-don").status_code == 200
    d = c.get(f"/api/sarkilar/{sid}").json()
    assert d["bolumler"] and all(b["kaynak"] == "yz" for b in d["bolumler"])


def test_unreleased_blocks_external_services(c, wav):
    sid = upload(c, wav).json()["hedef_id"]
    d = c.put(f"/api/sarkilar/{sid}", json={"yayinlanmamis": True}).json()
    assert d["yayinlanmamis"] is True and d["dis_servis_izni"] is False
    assert c.put(f"/api/sarkilar/{sid}", json={"dis_servis_izni": True}).status_code == 409


def test_failed_analysis_marks_song(c, wav):
    sid = upload(c, wav).json()["hedef_id"]
    from app.models import Song
    with session_scope() as s:
        s.get(Song, sid).master_path = "/yok/olmayan.wav"
    worker.run_one()
    d = c.get(f"/api/sarkilar/{sid}").json()
    assert d["is"]["durum"] == "failed" and d["durum"] == "hata"
