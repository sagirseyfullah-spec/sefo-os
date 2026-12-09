"""Aşama 3 — Runway motoru: maliyet tahmini, bütçe limitleri ve rezervasyon, görev numarasıyla kaldığı yerden devam,
başarısız sahnenin yeniden denenmesi, iptal, harcama kaydı, Ayarlar > Runway.

GERÇEK RUNWAY ÇAĞRILMAZ, para harcanmaz: HTTP katmanı sahte bir Runway servisiyle değiştirilir.
"""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text, update

from app.db import session_scope
from app.jobs import worker
from app.models import CostEntry, Job, ProductionItem
from app.songvideo import ai_archive, engines, runway
from tests.test_music import c, upload, wav  # noqa: F401
from tests.test_production import _project
from tests.test_song_videos import LYRICS, idea_dict, make_stock, small, use_claude  # noqa: F401


class FakeResponse:
    def __init__(self, status, body=None, raw=b""):
        self.status_code, self._body, self._raw = status, body, raw
        self.content = json.dumps(body).encode() if body is not None else b""
        self.text = self.content.decode()

    def json(self):
        return self._body

    def iter_content(self, n):
        yield self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeRunway:
    """Görevler: 1. sorguda PENDING, 2.'de RUNNING, 3.'de biter. fail_next=True ise sıradaki video görevi başarısız olur."""

    def __init__(self, clip: Path):
        self.clip = clip.read_bytes()
        self.tasks: dict[str, dict] = {}
        self.created: list[dict] = []
        self.deleted: list[str] = []
        self.fail_next = False
        self.prices = {"gen4.5": 12, "gen4_turbo": 5, "gen4_image": 5}

    def request(self, method, url, json=None, params=None, headers=None, timeout=None):
        assert headers["Authorization"] == "Bearer test-key" and headers["X-Runway-Version"] == "2024-11-06"
        path = url.split("fake.runway", 1)[1]
        if method == "POST" and path in ("/v1/text_to_video", "/v1/image_to_video", "/v1/text_to_image"):
            assert json["ratio"] == "720:1280" and len(json["promptText"]) <= 1000
            tid = f"task-{len(self.created) + 1:04d}"
            if path == "/v1/text_to_image":
                credits = self.prices["gen4_image"]
            else:
                credits = self.prices[json["model"]] * json["duration"]
            fail = self.fail_next and path != "/v1/text_to_image"
            if fail:
                self.fail_next = False
            self.tasks[tid] = {"polls": 0, "credits": credits, "fail": fail, "image": path == "/v1/text_to_image"}
            self.created.append({"path": path, **json})
            return FakeResponse(200, {"id": tid, "estimatedCost": {"credits": credits}})
        if method == "GET" and path.startswith("/v1/tasks/"):
            t = self.tasks[path.rsplit("/", 1)[1]]
            t["polls"] += 1
            if t["polls"] == 1:
                return FakeResponse(200, {"id": "x", "status": "PENDING", "estimatedCost": {"credits": t["credits"]}})
            if t["polls"] == 2:
                return FakeResponse(200, {"id": "x", "status": "RUNNING", "estimatedCost": {"credits": t["credits"]}})
            if t["fail"]:
                return FakeResponse(200, {"id": "x", "status": "FAILED", "failure": "İçerik üretilemedi",
                                          "failureCode": "INTERNAL", "cost": {"credits": 0}})
            out = "https://fake.cdn/img.png" if t["image"] else "https://fake.cdn/out.mp4"
            return FakeResponse(200, {"id": "x", "status": "SUCCEEDED", "output": [out], "cost": {"credits": t["credits"]}})
        if method == "DELETE" and path.startswith("/v1/tasks/"):
            self.deleted.append(path.rsplit("/", 1)[1])
            return FakeResponse(204)
        if method == "GET" and path == "/v1/organization":
            return FakeResponse(200, {"creditBalance": 1234, "tier": {"maxMonthlyCreditSpend": 100000, "models": {
                "gen4.5": {"maxConcurrentGenerations": 2, "maxDailyGenerations": 50}}}, "usage": {"models": {}}})
        if method == "GET" and path == "/v1/model_catalog":
            assert params == {"includePrice": "true"}
            def e(p, m, cr, unit):
                return {"path": p, "requestName": m, "state": "available", "price": {"credits": cr, "unit": unit}}
            return FakeResponse(200, {"schemaVersion": 1, "ungroupedEntries": [], "models": [
                {"id": "gen4.5", "name": "Gen-4.5", "medium": "video", "entries": [
                    e("/v1/text_to_video", "gen4.5", self.prices["gen4.5"], "credits_per_second"),
                    e("/v1/image_to_video", "gen4.5", self.prices["gen4.5"], "credits_per_second")]},
                {"id": "gen4_turbo", "name": "Gen-4 Turbo", "medium": "video", "entries": [
                    e("/v1/image_to_video", "gen4_turbo", self.prices["gen4_turbo"], "credits_per_second")]},
                {"id": "gen4_image", "name": "Gen-4 Image", "medium": "image", "entries": [
                    e("/v1/text_to_image", "gen4_image", 6, "credits_per_image")]}]})
        raise AssertionError((method, path))

    def get(self, url, stream=False, timeout=None):
        assert url.startswith("https://fake.cdn/")
        return FakeResponse(200, raw=self.clip)


@pytest.fixture
def fake_runway(monkeypatch, tmp_path):
    clip = make_stock(tmp_path / "rw.mp4", "purple", seconds=5, w=720, h=1280)
    fake = FakeRunway(clip)
    monkeypatch.setattr(runway, "env", lambda: SimpleNamespace(runway_api_key="test-key", runway_base_url="https://fake.runway"))
    monkeypatch.setattr(runway, "_session", lambda session: fake)
    return fake


def _set(**kv):
    with session_scope() as s:
        for k, v in kv.items():
            s.execute(text("UPDATE app_settings SET value = CAST(:v AS jsonb) WHERE key = :k"), {"k": k, "v": json.dumps(v)})


def _drain():
    """Kuyruğu boşaltır; Runway'i bekleyen (ileri tarihli) işler hemen çalıştırılır."""
    n = 0
    while n < 200:
        with session_scope() as s:
            s.execute(update(Job).where(Job.status == "queued").values(run_after=text("now()")))
        if not worker.run_one():
            return n
        n += 1
    raise AssertionError("kuyruk bitmedi")


def test_estimates_prompts_and_limits(c):  # noqa: F811
    cfg = {"sahne_saniye": 5, "azami_sahne": 8, "fiyat_gen4_5": 12, "fiyat_gen4_turbo": 5, "fiyat_gen4_image": 5, "kredi_usd": 0.01}
    assert engines.scene_plan(20, False, cfg) == [5, 5, 5, 5]
    assert engines.scene_plan(22, False, cfg) == [5] * 5
    assert engines.scene_plan(20, True, cfg) == [10]          # tek görüntü: tek sahne, döngü
    assert engines.estimate("gen4.5", 20, False, cfg) == {"model": "gen4.5", "sahneler": [5] * 4, "kredi": 240, "usd": 2.4}
    assert engines.estimate("gen4_turbo", 20, False, cfg)["usd"] == pytest.approx(1.2)   # 4×(25+5) kredi
    with session_scope() as s:
        ps = engines.prompts(s, idea_dict(sahneler=["SEFO sahnede değil, boş bir sahne"], arama_kelimeleri=["stage lights"]), 2, cfg | {"insan_olmasin": True})
        assert len(ps) == 2 and all("SEFO" not in p and "stage lights" in p and "No recognizable human faces" in p for p in ps)
        # Limit kontrolü: genel günlük bütçe (5 $) de Runway'i sınırlar; Runway'in kendi günlük limiti 10 $
        assert engines.check(s, 4.0) is None
        assert "Genel günlük" in engines.check(s, 6.0)
    _set(**{"butce.gunluk_limit_usd": 100})
    with session_scope() as s:
        assert engines.check(s, 9.0) is None
        assert "Runway günlük" in engines.check(s, 10.5)
    _set(**{"butce.gunluk_limit_usd": 5})


def test_runway_batch_end_to_end(small, wav, tmp_path, monkeypatch, fake_runway):  # noqa: F811
    c = small
    sid = upload(c, wav).json()["hedef_id"]
    assert worker.run_one() is True
    c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": LYRICS})
    assert c.put(f"/api/sarkilar/{sid}/senkron", json=[{"baslangic": 4.0, "bitis": 8.0}, {"baslangic": 8.5, "bitis": 12.0},
                 {"baslangic": 20.0, "bitis": 25.0}, {"baslangic": 25.5, "bitis": 28.0}]).status_code == 200
    use_claude()
    vid = _project(c, sid, [idea_dict(baslik="Yağmur", sahneler=["Yağmurlu cam, SEFO yok", "Neon sokak"], gecis_olcu=2)])

    # Anahtar var ama Runway Ayarlar'da kapalı: hiçbir şey başlamaz
    motors = {m["id"]: m for m in c.get("/api/uretim-motorlari").json()["motorlar"]}
    assert not motors["runway"]["acik"] and "kapalı" in motors["runway"]["neden"] and not motors["ucretsiz_ai"]["acik"]
    body = {"motor_adetleri": {"runway": {"0": 2}}, "onaylanan_tutar_usd": 5}
    assert c.post(f"/api/sarki-videolari/{vid}/uret", json=body).status_code == 409
    _set(**{"runway.acik": True, "butce.gunluk_limit_usd": 100})   # genel günlük bütçe (5 $) bu testte engel olmasın
    _set(**{"runway.lyrics_dongu": False})   # bu test sahne sahne üretimi sınar (Lyrics döngüsü ayrı testte)

    # Özet: 10 sn video = 2 sahne × 5 sn × 12 kredi = 1,20 $; 2 video = 2,40 $ (otomatik → bütçeye sığan en kaliteli)
    est = c.post(f"/api/sarki-videolari/{vid}/maliyet", json={"motor_adetleri": {"runway": {"0": 2}, "telifsiz": {"0": 0}}}).json()
    assert est["runway"]["model"] == "gen4.5" and est["runway"]["toplam_usd"] == 2.4 and est["runway"]["sahne"] == 4
    assert est["runway"]["neden"] is None and est["motorlar"] == {"runway": 2} and fake_runway.created == []
    # Onaysız ya da düşük onaylı tutarla başlamaz
    assert c.post(f"/api/sarki-videolari/{vid}/uret", json={"motor_adetleri": {"runway": {"0": 2}}}).status_code == 409
    assert c.post(f"/api/sarki-videolari/{vid}/uret", json={**body, "onaylanan_tutar_usd": 1.0}).status_code == 409
    r = c.post(f"/api/sarki-videolari/{vid}/uret", json={**body, "onaylanan_tutar_usd": 2.4, "istek_anahtari": "rw-000001"}).json()
    assert r["toplam"] == 2 and r["tahmini_maliyet_usd"] == 2.4
    pid = r["parti_id"]
    assert c.get("/api/uretim-motorlari").json()["runway_butce"]["ayrilan_usd"] == 2.4   # tutar ayrıldı

    # Ayrılan tutar sayılır: günlük limit 2,9 $ iken yeni parti açılamaz (otomatik ucuz modele de düşse: 2,40 + 0,60 > 2,9)
    _set(**{"runway.gunluk_limit_usd": 3.5})
    alt = c.post(f"/api/sarki-videolari/{vid}/maliyet", json={"motor_adetleri": {"runway": {"0": 1}}}).json()["runway"]
    assert alt["model"] == "gen4_turbo" and alt["toplam_usd"] == 0.6 and alt["neden"] is None   # gen4.5 sığmıyor → ucuz model
    _set(**{"runway.gunluk_limit_usd": 2.9})
    r2 = c.post(f"/api/sarki-videolari/{vid}/uret", json={"motor_adetleri": {"runway": {"0": 1}}, "onaylanan_tutar_usd": 2})
    assert r2.status_code == 409 and "günlük" in r2.json()["detail"]
    _set(**{"runway.gunluk_limit_usd": 10})

    # İkinci video gen4.5'in 1. sahnesi bir kez başarısız olacak → yeniden denenir (ücreti sayılır)
    fake_runway.fail_next = False
    first = {"done": False}
    orig = fake_runway.request

    def failing(method, url, **kw):
        if method == "POST" and len(fake_runway.created) == 2 and not first["done"]:
            first["done"] = True
            fake_runway.fail_next = True
        return orig(method, url, **kw)
    monkeypatch.setattr(fake_runway, "request", failing)

    # Tek tur: görevler başlar, numaraları hemen kaydedilir; iş kendini ileri tarihe kuyruğa alır (işçi boş kalır)
    assert worker.run_one() is True
    with session_scope() as s:
        it = s.scalars(select(ProductionItem).where(ProductionItem.batch_id == pid).order_by(ProductionItem.id)).first()
        assert it.status == "uretiliyor" and len(it.ai["gorevler"]) == 2 and all(t["id"] for t in it.ai["gorevler"])
        waiting = s.scalars(select(Job).where(Job.type == "uretim_ogesi", Job.status == "queued")).all()
        assert any(j.run_after > j.created_at for j in waiting)
    n_created = len(fake_runway.created)
    # İşçi yeniden başlasa (ör. sunucu çökse) bile aynı görevler ikinci kez başlatılmaz
    with session_scope() as s:
        s.execute(update(Job).where(Job.status == "queued").values(run_after=text("now()")))
    assert worker.run_one() is True
    assert len(fake_runway.created) >= n_created and len({x["promptText"] for x in fake_runway.created}) >= 1
    _drain()

    det = c.get(f"/api/uretim-partileri/{pid}").json()
    items = det["uretimler"]
    assert [x["durum"] for x in items] == ["hazir", "hazir"], [(x["durum"], x["hata"], x["kalite"]) for x in items]
    # 4 sahne + 1 yeniden deneme = 5 video görevi; hiçbiri ikinci kez başlatılmadı
    assert len(fake_runway.created) == 5 and all(x["path"] == "/v1/text_to_video" and x["model"] == "gen4.5" for x in fake_runway.created)
    assert all("SEFO" not in x["promptText"] for x in fake_runway.created)
    for x in items:
        assert x["arac"] == "runway" and x["model"] == "gen4.5" and x["bilgi"]["arac"] == "runway" and x["bilgi"]["sahne"] == 2
        assert {g["kaynak"] for g in x["goruntuler"]} == {"Runway"} and x["maliyet_usd"] == 1.2
        assert x["ai"]["hazir_sahne"] == 2 and x["kalite"]["gecti"]
    assert any(x["ai"]["basarisiz"] for x in items)
    assert det["maliyet"] == {"harcanan_usd": 2.4, "ayrilan_usd": 0.0}
    with session_scope() as s:
        rows = s.scalars(select(CostEntry).where(CostEntry.provider == "runway")).all()
        assert len(rows) == 5 and round(sum(float(e.amount_usd) for e in rows), 4) == 2.4   # başarısız görev 0 kredi
        assert {e.units["durum"] for e in rows} == {"SUCCEEDED", "FAILED"} and {e.units["parti_id"] for e in rows} == {pid}
    b = c.get("/api/uretim-motorlari").json()["runway_butce"]
    assert b["bugun_usd"] == 2.4 and b["ayrilan_usd"] == 0
    ov = c.get("/api/runway").json()
    assert ov["anahtar_var"] and ov["acik"] and len(ov["harcamalar"]) == 5 and "test-key" not in json.dumps(ov)

    # İptal: süren görevler Runway'de durdurulur; çalışmaya başlamış görevin tahmini tutarı harcanmış sayılır
    r3 = c.post(f"/api/sarki-videolari/{vid}/uret", json={"motor_adetleri": {"runway": {"0": 1}}, "onaylanan_tutar_usd": 1.2}).json()
    iid = r3["uretimler"][0]
    with session_scope() as s:
        s.execute(update(Job).where(Job.status == "queued").values(run_after=text("now()")))
    worker.run_one()          # 2 görev başlar
    with session_scope() as s:
        s.execute(update(Job).where(Job.status == "queued").values(run_after=text("now()")))
    worker.run_one()          # 1. sorgu: PENDING
    with session_scope() as s:
        s.execute(update(Job).where(Job.status == "queued").values(run_after=text("now()")))
    worker.run_one()          # 2. sorgu: RUNNING
    assert c.post(f"/api/uretimler/{iid}/iptal").json()["durum"] == "iptal"
    _drain()
    assert len(fake_runway.deleted) == 2
    got = c.get(f"/api/uretimler/{iid}").json()
    assert got["durum"] == "iptal" and got["maliyet_usd"] == 1.2 and got["ai"]["suren"] == 0

    # İptal edileni yeniden üretmek: ek tutar sorulur; onaysız başlamaz
    cost = c.get(f"/api/uretimler/{iid}/tekrar-maliyet").json()
    assert cost == {"usd": 1.2, "devam": True}
    assert c.post(f"/api/uretimler/{iid}/tekrar").status_code == 409
    before = len(fake_runway.created)
    assert c.post(f"/api/uretimler/{iid}/tekrar?onay_usd=1.2").status_code == 200
    _drain()
    got = c.get(f"/api/uretimler/{iid}").json()
    assert got["durum"] == "hazir" and len(fake_runway.created) == before + 2 and got["maliyet_usd"] == 2.4

    # Runway kapatılırsa sırada bekleyen ama henüz başlamamış video harcama yapmadan durur
    r4 = c.post(f"/api/sarki-videolari/{vid}/uret", json={"motor_adetleri": {"runway": {"0": 1}}, "onaylanan_tutar_usd": 1.2}).json()
    _set(**{"runway.acik": False})
    before = len(fake_runway.created)
    _drain()
    assert c.get(f"/api/uretimler/{r4['uretimler'][0]}").json()["durum"] == "hata" and len(fake_runway.created) == before
    _set(**{"runway.acik": True})

    # Ayarlar > Runway: bağlantı testi ve fiyat güncelleme (ücretsiz çağrılar)
    t = c.post("/api/runway/baglanti-testi").json()
    assert t["baglandi"] and t["kredi"] == 1234 and t["kredi_usd"] == 12.34
    assert any(m["ad"] == "gen4.5@/v1/text_to_video" and m["kredi"] == 12 and m["kullanilan"] for m in t["modeller"])
    p = c.post("/api/runway/fiyatlari-guncelle").json()
    assert p["degisen"] == {"fiyat_gen4_image": {"eski": 5, "yeni": 6, "birim": "credits_per_image"}}

    # gen4_turbo: önce başlangıç görseli, sonra görselden video
    _set(**{"runway.model": "gen4_turbo"})
    est = c.post(f"/api/sarki-videolari/{vid}/maliyet", json={"motor_adetleri": {"runway": {"0": 1}}}).json()["runway"]
    assert est["model"] == "gen4_turbo" and est["toplam_usd"] == pytest.approx(0.62)    # 2×(25+6) kredi
    before = len(fake_runway.created)
    r5 = c.post(f"/api/sarki-videolari/{vid}/uret", json={"motor_adetleri": {"runway": {"0": 1}}, "onaylanan_tutar_usd": 0.62}).json()
    _drain()
    new = fake_runway.created[before:]
    assert [x["path"] for x in new].count("/v1/text_to_image") == 2
    assert all(x["promptImage"] == "https://fake.cdn/img.png" for x in new if x["path"] == "/v1/image_to_video")
    got = c.get(f"/api/uretimler/{r5['uretimler'][0]}").json()
    assert got["durum"] == "hazir" and got["maliyet_usd"] == pytest.approx(0.60)   # kaydedilen: Runway'in gerçekte kestiği (görsel 5 kredi)


def test_lyrics_video_needs_sync(small, wav):  # noqa: F811
    """Sözlü video istenip şarkının senkronu yoksa (ya da kesitte söz yoksa) sessizce sözsüz video üretilmez."""
    c = small
    sid = upload(c, wav).json()["hedef_id"]
    assert worker.run_one() is True
    c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": LYRICS})
    vid = _project(c, sid, [idea_dict(baslik="Yağmur")])
    r = c.post(f"/api/sarki-videolari/{vid}/uret", json={"motor_adetleri": {"telifsiz": {"0": 1}}})
    assert r.status_code == 409 and "senkron" in r.json()["detail"]
    assert c.put(f"/api/sarkilar/{sid}/senkron", json=[{"baslangic": 20.0, "bitis": 22.0}, {"baslangic": 22.5, "bitis": 24.0},
                 {"baslangic": 24.5, "bitis": 26.0}, {"baslangic": 26.5, "bitis": 28.0}]).status_code == 200
    r = c.post(f"/api/sarki-videolari/{vid}/uret", json={"motor_adetleri": {"telifsiz": {"0": 1}}})   # kesit 4–14 sn: söz yok
    assert r.status_code == 409 and "söz yok" in r.json()["detail"]


def test_runway_lyrics_loop_and_archive(small, wav, fake_runway):  # noqa: F811
    """Lyrics + Runway: tek 5 sn ham video → sunucuda kesit boyunca döngü + söz; ham video arşivlenir ve
    'Runway arşivi' motoruyla ücretsiz yeniden kullanılır."""
    c = small
    sid = upload(c, wav).json()["hedef_id"]
    assert worker.run_one() is True
    c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": LYRICS})
    assert c.put(f"/api/sarkilar/{sid}/senkron", json=[{"baslangic": 4.0, "bitis": 8.0}, {"baslangic": 8.5, "bitis": 12.0},
                 {"baslangic": 20.0, "bitis": 25.0}, {"baslangic": 25.5, "bitis": 28.0}]).status_code == 200
    vid = _project(c, sid, [idea_dict(baslik="Yağmur", sahneler=["Yağmurlu cam", "Neon sokak"], gecis_olcu=2)])
    _set(**{"runway.acik": True, "butce.gunluk_limit_usd": 100})
    shutil.rmtree(ai_archive.folder())   # önceki testlerin arşivi
    motors = {m["id"]: m for m in c.get("/api/uretim-motorlari").json()["motorlar"]}
    assert not motors["arsiv"]["acik"] and "yok" in motors["arsiv"]["neden"]

    # 10 sn kesit ama yalnızca 5 sn × 12 kredi = 0,60 $ (eskiden 2 sahne = 1,20 $)
    est = c.post(f"/api/sarki-videolari/{vid}/maliyet", json={"motor_adetleri": {"runway": {"0": 1}}}).json()["runway"]
    assert est["toplam_usd"] == 0.6 and est["sahne"] == 1 and est["neden"] is None
    r = c.post(f"/api/sarki-videolari/{vid}/uret", json={"motor_adetleri": {"runway": {"0": 1}}, "onaylanan_tutar_usd": 0.6}).json()
    _drain()
    assert len(fake_runway.created) == 1
    task = fake_runway.created[0]
    assert task["duration"] == 5 and task["ratio"] == "720:1280" and "loops seamlessly" in task["promptText"]
    assert "No text" in task["promptText"] and len(task["promptText"]) <= 600
    item = c.get(f"/api/uretim-partileri/{r['parti_id']}").json()["uretimler"][0]
    assert item["durum"] == "hazir" and item["maliyet_usd"] == 0.6 and item["bilgi"]["dongu"] and item["bilgi"]["ham_dongu"]
    assert item["bilgi"]["soz_satiri"] >= 1
    with session_scope() as s:
        out = s.get(ProductionItem, item["id"]).output_path
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out],
                               capture_output=True, text=True, check=True).stdout)
    assert abs(dur - 10.0) < 0.15, dur   # süre kesitle birebir

    # Arşiv: ham video (yazısız, müziksiz) ayrı duruyor; video silinse de kalıyor
    arc = c.get("/api/runway/arsiv").json()
    assert arc["adet"] == 1 and arc["ogeler"][0]["fikir"] == "Yağmur" and arc["ogeler"][0]["saniye"] == 5
    aid = arc["ogeler"][0]["id"]
    assert c.get(f"/api/runway/arsiv/{aid}/video").status_code == 200
    assert c.get("/api/runway/arsiv/..%2Fetc/video").status_code == 404
    assert c.delete(f"/api/uretimler/{item['id']}").status_code == 200
    assert c.get("/api/runway/arsiv").json()["adet"] == 1

    # Arşivden ücretsiz yeniden kullanım: Runway'de yeni görev yok, maliyet 0
    assert c.get("/api/uretim-motorlari").json()["motorlar"][2]["acik"] is True
    r2 = c.post(f"/api/sarki-videolari/{vid}/uret", json={"motor_adetleri": {"arsiv": {"0": 1}}}).json()
    _drain()
    it2 = c.get(f"/api/uretim-partileri/{r2['parti_id']}").json()["uretimler"][0]
    assert it2["durum"] == "hazir" and it2["maliyet_usd"] == 0 and len(fake_runway.created) == 1
    assert {g["kaynak"] for g in it2["goruntuler"]} == {"Runway arşivi"} and it2["bilgi"]["dongu"]
