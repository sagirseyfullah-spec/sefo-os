"""Aşama 4 — konser: video türü, otomatik kesit sayısı, kategori, akıllı dikey kadraj, isteğe bağlı görsel puan."""

import subprocess

import numpy as np
from sqlalchemy import select, text

from app import concert
from app.db import session_scope
from app.jobs import worker
from app.models import Clip
from tests.test_clips import ffprobe, upload_video
from tests.test_media import c  # noqa: F401


def _set(**kv):
    with session_scope() as s:
        for k, v in kv.items():
            s.execute(text("UPDATE app_settings SET value = CAST(:v AS jsonb) WHERE key = :k"),
                      {"k": k.replace("__", "."), "v": __import__("json").dumps(v)})


def make_landscape(path, seconds=60, peaks=((10, 18), (40, 48)), box_x="460", box_w=120):
    """Yatay 640x360 video. Tepe anlarında ses yükselir; hareket eden kutu belirtilen yatay konumda."""
    cond = "+".join(f"between(t,{a},{b})" for a, b in peaks)
    af = f"volume='if({cond},25,1)':eval=frame"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x202020:s=640x360:r=25:d={seconds}",
                    "-f", "lavfi", "-i", f"color=c=white:s={box_w}x120:r=25:d={seconds}",
                    "-f", "lavfi", "-i", f"anoisesrc=a=0.02:d={seconds}:r=48000",
                    "-filter_complex", f"[0:v][1:v]overlay=x='{box_x}':y='100+60*sin(t*6)',format=yuv420p[v]", "-af", af,
                    "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest",
                    str(path)], check=True)
    return path


def small():
    _set(render__genislik=270, render__yukseklik=480, kesit__parti_video_sayisi=0)   # hazırlanınca hemen kes (parti yok)


def test_detect_type_and_limits():
    cfg = {"uzun_kayit_dakika": 15, "otomatik_sayi": True, "tur_uzun_kayit_azami": 10, "tur_uzun_kayit_en_kisa": 15,
           "tur_seyirci_azami": 3, "tur_seyirci_en_kisa": 8, "video_basina_azami": 5}
    assert concert.detect_type("Seyirciyle_sohbet.mp4", None, 50, False, None, cfg)["tur"] == "seyirci"
    assert concert.detect_type("a.mp4", "2024/Sahneden İniş", 50, False, None, cfg)["tur"] == "inme"
    assert concert.detect_type("izmir.mp4", None, 20 * 60, False, None, cfg)["tur"] == "uzun_kayit"
    assert concert.detect_type("izmir.mp4", None, 200, True, None, cfg)["tur"] == "tek_sarki"
    assert concert.detect_type("izmir.mp4", None, 40, False, None, cfg)["tur"] == "diger"
    # Uzun kayıt: her ~4 dakikaya en fazla 1 kesit, üst sınır ayarlardan
    assert concert.type_limits("uzun_kayit", 20 * 60, cfg) == (5, 15)
    assert concert.type_limits("uzun_kayit", 90 * 60, cfg) == (10, 15)
    assert concert.type_limits("seyirci", 60, cfg) == (3, 8)
    assert concert.type_limits("seyirci", 60, {**cfg, "otomatik_sayi": False}) == (5, 8)


def test_categorize_and_diversify():
    n = 30
    z, o = np.zeros(n), np.ones(n)
    crowd = concert.categorize({"ses": o, "hareket": z + .2, "isik": z, "ritim": z}, 0, 10)
    show = concert.categorize({"ses": z + .3, "hareket": z + .3, "isik": o, "ritim": z + .2}, 0, 10)
    perf = concert.categorize({"ses": z + .5, "hareket": z + .6, "isik": z, "ritim": o}, 0, 10)
    assert (crowd["kategori"], show["kategori"], perf["kategori"]) == ("CROWD", "SHOW", "PERFORMANCE")
    assert crowd["tahmini"] and crowd["neden"]

    class W:
        def __init__(self, sc):
            self.score = sc
    cands = [W(.9), W(.85), W(.8), W(.7)]
    # En iyi her zaman seçilir; ikinci sırada aynı kategori yerine farklı kategori tercih edilir.
    assert concert.diversify(cands, ["CROWD", "CROWD", "SHOW", "CROWD"], 2) == [0, 2]
    assert concert.diversify(cands, ["CROWD"] * 4, 3) == [0, 1, 2]


def test_crop_plan_follows_motion(tmp_path):
    cfg = {"dikey_kirpma": "akilli", "kirpma_takip_hizi": 0.12}
    right = make_landscape(tmp_path / "sag.mp4", seconds=12, peaks=((2, 4),), box_x="480")
    p = concert.crop_plan(right, 0, 12, 640, 360, 1080, 1920, cfg)
    assert p["mod"] == "takip" and all(x > 0.7 for _, x in p["x"]), p
    moving = make_landscape(tmp_path / "kayan.mp4", seconds=12, peaks=((2, 4),), box_x="20+40*t")
    p2 = concert.crop_plan(moving, 0, 12, 640, 360, 1080, 1920, cfg)
    xs = [x for _, x in p2["x"]]
    assert p2["mod"] == "takip" and xs[-1] > xs[0] + 0.3, p2
    # Yumuşak: iki ana kare arası (2 sn) en fazla hız sınırı kadar kayar (kaynağa göre → kadraj konumuna oranlanmış)
    assert all(b - a <= 0.12 * 2 / (1 - (1080 / 1920) / (640 / 360)) + 1e-6 for a, b in zip(xs, xs[1:]))
    wide = make_landscape(tmp_path / "genis.mp4", seconds=8, peaks=((2, 4),), box_x="0", box_w=640)
    assert concert.crop_plan(wide, 0, 8, 640, 360, 1080, 1920, cfg)["mod"] in ("sigdir", "orta")
    assert concert.crop_plan(right, 0, 12, 360, 640, 1080, 1920, cfg)["mod"] == "orta"   # zaten dikey
    assert concert.crop_plan(right, 0, 12, 640, 360, 1080, 1920, {"dikey_kirpma": "orta"})["mod"] == "orta"
    assert concert.crop_plan(right, 0, 12, 640, 360, 1080, 1920, {"dikey_kirpma": "sigdir"})["mod"] == "sigdir"


def test_concert_end_to_end(c, tmp_path, monkeypatch):  # noqa: F811
    small()
    # Bu test iki ayrı kısa anın bulunmasını sınar; genel 17 sn alt sınırı ayrı testte (test_clip_floor...) sınanır.
    _set(kesit__en_az_kesit_saniye=8, kesit__tur_seyirci_en_kisa=8, kesit__tur_uzun_kayit_en_kisa=8)
    mid = upload_video(c, make_landscape(tmp_path / "seyirciyle_etkilesim.mp4"))
    assert worker.run_one() and worker.run_one()
    m = c.get(f"/api/medya/{mid}").json()
    assert m["video_turu"] == "seyirci" and m["video_turu_kaynak"] == "oto" and "seyirci" in m["video_turu_neden"]
    clips = c.get(f"/api/kesitler?medya_id={mid}").json()["ogeler"]
    # İki güçlü an → iki kesit (seyirci türü en fazla 3; zayıf anla doldurulmaz), en az 8 sn, kategori ve kadraj var.
    assert 1 <= len(clips) <= 3, clips
    assert all(x["sure"] >= 8 and x["kategori"] in concert.CATEGORIES and x["kadraj"] for x in clips)
    loud = [x for x in clips if x["baslangic"] - 1 <= 10 <= x["baslangic"] + 4 or x["baslangic"] - 1 <= 40 <= x["baslangic"] + 4]
    assert all(x["kategori"] == "CROWD" for x in loud), clips
    assert any(x["baslangic"] <= 10 <= x["baslangic"] + 4 for x in clips) and any(x["baslangic"] - 1 <= 40 <= x["baslangic"] + 4 for x in clips), [(x["baslangic"], x["bitis"], x["kategori"]) for x in clips]
    with session_scope() as s:
        cl = s.scalars(select(Clip).where(Clip.media_id == mid)).first()
        v = next(x for x in ffprobe(cl.output_path)["streams"] if x["codec_type"] == "video")
        assert (v["width"], v["height"]) == (270, 480) and cl.frame["mod"] == "takip" and cl.vision is None

    # Elle düzeltmeler
    assert c.put(f"/api/medya/{mid}", json={"video_turu": "uzun_kayit"}).json()["video_turu_kaynak"] == "elle"
    assert c.put(f"/api/medya/{mid}", json={"video_turu": "yok"}).status_code == 422
    cid = clips[0]["id"]
    assert c.post(f"/api/kesitler/{cid}/kategori", json={"kategori": "VIRAL"}).json()["kategori"] == "VIRAL"
    got = c.get(f"/api/kesitler?medya_id={mid}&kategori=VIRAL").json()["ogeler"]
    assert [x["id"] for x in got] == [cid] and got[0]["kategori_kaynak"] == "elle"
    assert c.post(f"/api/kesitler/{cid}/kategori", json={"kategori": "X"}).status_code == 422
    assert "SHOW" in c.get("/api/kesit-turleri").json()["kategoriler"]

    # Görsel puan (Claude) — gerçek çağrı yok: sahte yanıt; maliyet kaydedilir, elle tür korunur.
    calls = []

    def fake_call(model, effort, system, user, schema, images=None):
        calls.append((model, effort, len(images or [])))
        return schema(puan=8, kategori="SHOW", neden="Işıklar güçlü"), 3000, 40, model
    monkeypatch.setattr("app.songvideo.concepts.call_claude", fake_call)
    _set(kesit__gorsel_analiz="claude")
    assert c.post(f"/api/medya/{mid}/kesit-cikar").status_code == 200
    assert worker.run_one()
    clips = c.get(f"/api/kesitler?medya_id={mid}").json()["ogeler"]
    assert c.get(f"/api/medya/{mid}").json()["video_turu"] == "uzun_kayit"
    assert clips and all(x["gorsel"]["puan"] == 8 and x["gorsel"]["saglayici"] == "claude" for x in clips)
    assert calls and all(cl == ("claude-haiku-5-5", None, 3) for cl in calls)
    with session_scope() as s:
        n = s.scalar(text("SELECT count(*) FROM cost_entries WHERE operation = 'kesit_gorsel_puan'"))
    assert n == len(calls)

    # Bütçe yetmezse görsel puan atlanır, kesitler yine hazırlanır (harcama yok).
    _set(butce__gunluk_limit_usd=0)
    calls.clear()
    c.post(f"/api/medya/{mid}/kesit-cikar")
    assert worker.run_one()
    clips = c.get(f"/api/kesitler?medya_id={mid}").json()["ogeler"]
    assert clips and not calls and all("bütçe" in x["gorsel"]["hata"].lower() for x in clips)

    # Yerel model yoksa (Ollama kapalı) kesit yine hazır, neden yazılı.
    _set(kesit__gorsel_analiz="yerel", butce__gunluk_limit_usd=5)
    from app.songvideo import local_llm

    def no_ollama(*a, **k):
        raise local_llm.LocalError("Sunucudaki yapay zekâ servisine ulaşılamadı")
    monkeypatch.setattr(local_llm, "chat", no_ollama)
    c.post(f"/api/medya/{mid}/kesit-cikar")
    assert worker.run_one()
    clips = c.get(f"/api/kesitler?medya_id={mid}").json()["ogeler"]
    assert clips and all(x["durum"] == "hazir" and "Yerel" in x["gorsel"]["hata"] for x in clips)
