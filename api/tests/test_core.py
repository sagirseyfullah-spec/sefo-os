"""Gerçek PostgreSQL üzerinde çalışan testler. TEST_DATABASE_URL ile ayrı bir test veritabanı kullanılır."""

import threading
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import access, costs  # noqa: E402
from app.db import Base, engine, session_scope  # noqa: E402
from app.jobs import queue, worker  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Job  # noqa: E402
from app.startup import init_db  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    init_db()
    with session_scope() as s:  # testlerde beklemesiz tekrar deneme
        s.execute(text("UPDATE app_settings SET value='0' WHERE key='kuyruk.bekleme_saniye'"))
    yield


@pytest.fixture
def code():
    with session_scope() as s:
        return access.rotate_code(s)


def test_no_access_without_link(code):
    c = TestClient(app)
    assert c.get("/api/ayarlar").status_code == 404
    assert c.get("/g/yanlis-kod", follow_redirects=False).status_code == 404


def test_link_grants_access_and_rotation_revokes(code):
    c = TestClient(app)
    r = c.get(f"/g/{code}", follow_redirects=False)
    assert r.status_code == 303
    assert c.get("/api/ayarlar").status_code == 200
    # Başka bir tarayıcı da eski bağlantıyla girmiş olsun
    other = TestClient(app)
    other.get(f"/g/{code}", follow_redirects=False)
    # Bağlantı yenilenir
    new_link = c.post("/api/erisim/yenile").json()["baglanti"]
    assert code not in new_link
    assert other.get("/api/ayarlar").status_code == 404          # eski çerez geçersiz
    assert TestClient(app).get(f"/g/{code}", follow_redirects=False).status_code == 404  # eski bağlantı geçersiz
    assert c.get("/api/ayarlar").status_code == 200              # yenileyen tarayıcı içeride kalır


def _client(code):
    c = TestClient(app)
    c.get(f"/g/{code}", follow_redirects=False)
    return c


def test_settings_from_defaults_and_editable(code):
    c = _client(code)
    secs = {b["bolum"]: b for b in c.get("/api/ayarlar").json()["bolumler"]}
    assert "butce" in secs and "guvenli_alan" in secs
    r = c.put("/api/ayarlar/butce.gunluk_limit_usd", json={"deger": 7.5}, headers={"x-sefo-ad": "Test"})
    assert r.status_code == 200
    assert c.put("/api/ayarlar/butce.gunluk_limit_usd", json={"deger": "çok"}).status_code == 422
    # Yeniden başlatmada (varsayılan yükleme) kullanıcının değeri korunur
    init_db()
    secs = {b["bolum"]: b for b in c.get("/api/ayarlar").json()["bolumler"]}
    val = next(a["deger"] for a in secs["butce"]["ayarlar"] if a["anahtar"] == "butce.gunluk_limit_usd")
    assert val == 7.5
    assert c.get("/api/gunluk").json()[0]["kim"] == "Test"


def test_presets_crud(code):
    c = _client(code)
    presets = c.get("/api/stiller").json()
    assert {p["kind"] for p in presets} == {"soz", "kurgu", "renk", "efekt", "hareket"}
    p = c.post("/api/stiller", json={"name": "Deneme", "kind": "soz", "params": {"boyut_yuzde": 3}}).json()
    p["params"]["boyut_yuzde"] = 5
    assert c.put(f"/api/stiller/{p['id']}", json=p).json()["params"]["boyut_yuzde"] == 5
    assert c.delete(f"/api/stiller/{p['id']}").status_code == 200


def test_job_runs_to_success(code):
    c = _client(code)
    j = c.post("/api/isler", json={"tur": "sistem_testi", "veri": {"sure_saniye": 1}}).json()
    assert worker.run_one()
    r = c.get("/api/isler").json()["isler"][0]
    assert r["id"] == j["id"] and r["durum"] == "succeeded" and r["ilerleme"] == 100


def test_job_auto_retry_then_success(code):
    c = _client(code)
    c.post("/api/isler", json={"tur": "sistem_testi", "veri": {"sure_saniye": 1, "ilk_kac_denemede_hata": 1}})
    worker.run_one()
    r = c.get("/api/isler").json()["isler"][0]
    assert r["durum"] == "queued" and "Kasıtlı" in r["hata"]
    worker.run_one()
    r = c.get("/api/isler").json()["isler"][0]
    assert r["durum"] == "succeeded" and r["deneme"] == 2


def test_job_fails_after_max_attempts_then_manual_retry(code):
    c = _client(code)
    j = c.post("/api/isler", json={"tur": "sistem_testi", "veri": {"sure_saniye": 1, "ilk_kac_denemede_hata": 3}}).json()
    for _ in range(3):
        worker.run_one()
    r = c.get("/api/isler").json()["isler"][0]
    assert r["durum"] == "failed" and r["deneme"] == 3
    assert c.post(f"/api/isler/{j['id']}/tekrar").json()["durum"] == "queued"


def test_cancel_queued_and_running(code):
    c = _client(code)
    j = c.post("/api/isler", json={"tur": "sistem_testi", "veri": {"sure_saniye": 1}}).json()
    assert c.post(f"/api/isler/{j['id']}/iptal").json()["durum"] == "cancelled"
    assert not worker.run_one()

    j = c.post("/api/isler", json={"tur": "sistem_testi", "veri": {"sure_saniye": 5}}).json()
    t = threading.Thread(target=worker.run_one)
    t.start()
    import time
    time.sleep(1.5)
    c.post(f"/api/isler/{j['id']}/iptal")
    t.join(10)
    assert c.get("/api/isler").json()["isler"][0]["durum"] == "cancelled"


def test_recovery_after_crash(code):
    """Sunucu iş ortasında çökerse: kalp atışı kesilen iş yeniden kuyruğa alınıp tamamlanır."""
    with session_scope() as s:
        j = queue.enqueue(s, "sistem_testi", {"sure_saniye": 1})
        jid = j.id
    with session_scope() as s:
        claimed = queue.claim_next(s)
        claimed.heartbeat_at = queue.now() - timedelta(hours=1)  # çökmüş işçi
    worker.run_one()  # önce kurtarır, sonra çalıştırır
    with session_scope() as s:
        assert s.get(Job, jid).status == "succeeded"


def test_budget_guard(code):
    with session_scope() as s:
        costs.record(s, provider="anthropic", operation="test", amount_usd=4.9)
    with session_scope() as s:
        costs.ensure_budget(s, 0.05)
        with pytest.raises(costs.BudgetExceeded):
            costs.ensure_budget(s, 0.2)
    c = _client(code)
    assert c.get("/api/butce").json()["ozet"]["bugun_usd"] == pytest.approx(4.9)


def test_idea_provider_switches_to_haiku_once(code):
    """Eski kurulumda (yerel/opus kayıtlı) fikir üretimi bir kez Haiku'ya geçer; sonra Ayarlar'daki seçim korunur."""
    from sqlalchemy import text
    from app.db import session_scope
    c = _client(code)
    with session_scope() as s:
        s.execute(text("""UPDATE app_settings SET value='"yerel"' WHERE key='yapay_zeka.fikir_saglayici'"""))
        s.execute(text("""UPDATE app_settings SET value='"claude-opus-5-5"' WHERE key='yapay_zeka.model'"""))
        s.execute(text("DELETE FROM system_secrets WHERE key='fikir_haiku_gecisi'"))
    init_db()
    ai = {a["anahtar"]: a["deger"] for a in next(b for b in c.get("/api/ayarlar").json()["bolumler"]
                                                 if b["bolum"] == "yapay_zeka")["ayarlar"]}
    assert ai["yapay_zeka.fikir_saglayici"] == "claude" and ai["yapay_zeka.model"] == "claude-haiku-5-5"
    assert c.put("/api/ayarlar/yapay_zeka.fikir_saglayici", json={"deger": "yerel"}).status_code == 200
    init_db()
    ai = {a["anahtar"]: a["deger"] for a in next(b for b in c.get("/api/ayarlar").json()["bolumler"]
                                                 if b["bolum"] == "yapay_zeka")["ayarlar"]}
    assert ai["yapay_zeka.fikir_saglayici"] == "yerel"


def test_light_worker_only_takes_its_types(code):
    """Hafif işçi yalnız kendi türlerini alır: uzun bir iş sıradayken fikir işi hemen başlar."""
    with session_scope() as s:
        long_job = queue.enqueue(s, "sistem_testi", {"sure_saniye": 1}).id
        idea = queue.enqueue(s, "sarki_fikir", {"video_id": 0}).id
    with session_scope() as s:
        assert queue.claim_next(s, ["sarki_fikir", "akilda_kalan_sozler"]).id == idea
    with session_scope() as s:
        assert queue.claim_next(s, ["sarki_fikir"]) is None
    with session_scope() as s:
        assert queue.claim_next(s).id == long_job


def test_drive_batch_waits_while_many_clips_pending(code):
    """Toplu Drive alımı: kesilmeyi bekleyen video sınıra ulaşınca yeni video alınmaz, kesildikçe devam eder."""
    from sqlalchemy import text
    with session_scope() as s:
        s.execute(text("UPDATE app_settings SET value='2' WHERE key='drive.toplu_alim_siniri'"))
        for _ in range(2):
            queue.enqueue(s, "kesit_cikar", {"medya_id": 0})
        d = queue.enqueue(s, "drive_hazirla", {"medya_id": 0}).id
    with session_scope() as s:
        assert queue.claim_next(s, ["drive_hazirla"], worker._drive_gate(s, ["drive_hazirla"], None)) is None
    with session_scope() as s:   # ana işçi Drive işini almaz
        assert queue.claim_next(s, None, ["drive_hazirla"]).type == "kesit_cikar"
    with session_scope() as s:   # biri kesime girdi ama hâlâ 2 aktif → bekler
        assert worker._drive_gate(s, ["drive_hazirla"], None) == ["drive_hazirla"]
        s.execute(text("UPDATE jobs SET status='succeeded' WHERE type='kesit_cikar' AND status='running'"))
    with session_scope() as s:
        assert queue.claim_next(s, ["drive_hazirla"], worker._drive_gate(s, ["drive_hazirla"], None)).id == d


def test_db_session_released_before_response_is_sent():
    """Video oynatılırken (yanıt akarken) veritabanı bağlantısı tutulmamalı; yoksa duraklatılan videolar bağlantıları
    tüketir ve site kilitlenir. Her oturum bağımlılığı yanıttan önce kapanmalı."""
    import re
    from pathlib import Path
    for p in Path("app").rglob("*.py"):
        assert not re.search(r"Depends\(get_session\)", p.read_text()), p
