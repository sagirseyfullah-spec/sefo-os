"""Yol 1 — konser kesitleri: güçlü anı bulma, kesme, onay/red, indirme.

Yapay konser videosu: 90 sn, loş ve sakin; 40–48. saniyeler arası seyirci coşkusu
(ses ~28 dB yükselir, sahne aydınlanır, görüntü hareketlenir). Sistemin bu anı kancalı bir kesitle yakalaması beklenir.
"""

import json
import subprocess

import pytest
from sqlalchemy import text

from app.db import session_scope
from app.jobs import worker
from app.models import Clip
from tests.test_media import c  # noqa: F401
from tests.test_music import upload  # noqa: F401


def make_concert(path, seconds=90, peak=(40, 48)):
    a, b = peak
    vf = (f"[0:v][1:v]overlay=enable='between(t,{a},{b})',format=yuv420p[v]")
    af = f"volume='if(between(t,{a},{b}),25,1)':eval=frame"
    subprocess.run([
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c=0x202020:s=360x640:r=30:d={seconds}",
        "-f", "lavfi", "-i", f"testsrc2=s=360x640:r=30:d={seconds}",
        "-f", "lavfi", "-i", f"anoisesrc=a=0.02:d={seconds}:r=48000",
        "-filter_complex", vf, "-map", "[v]", "-map", "2:a", "-af", af,
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(path)], check=True)
    return path


def upload_video(c, path):  # noqa: F811
    data = path.read_bytes()
    r = c.post("/api/yuklemeler", json={"dosya_adi": path.name, "boyut": len(data), "tur": "video"})
    uid = r.json()["id"]
    c.put(f"/api/yuklemeler/{uid}?baslangic=0", content=data)
    return c.post(f"/api/yuklemeler/{uid}/tamamla").json()["hedef_id"]


def ffprobe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.fixture
def small_render():
    with session_scope() as s:  # testte hız için küçük çıktı (ayarlardan değiştirilebilir olduğunu da gösterir)
        s.execute(text("""UPDATE app_settings SET value = CASE key
            WHEN 'render.genislik' THEN '270'::jsonb WHEN 'render.yukseklik' THEN '480'::jsonb
            WHEN 'kesit.video_basina_azami' THEN '2'::jsonb WHEN 'kesit.otomatik_sayi' THEN 'false'::jsonb
            WHEN 'kesit.tur_diger_en_kisa' THEN '30'::jsonb END
            WHERE key IN ('render.genislik','render.yukseklik','kesit.video_basina_azami','kesit.otomatik_sayi',
                          'kesit.tur_diger_en_kisa')"""))


def test_finds_crowd_moment_and_renders(c, tmp_path, small_render):  # noqa: F811
    mid = upload_video(c, make_concert(tmp_path / "konser.mp4"))
    assert worker.run_one() is True   # video hazırla → kesit işini otomatik kuyruğa alır
    assert worker.run_one() is True   # kesit çıkar
    res = c.get("/api/kesitler").json()
    clips = res["ogeler"]
    assert 1 <= len(clips) <= 2 and res["sayilar"] == {"hazir": len(clips)}
    best = clips[0]  # en yüksek puanlı önce
    assert 30 <= best["sure"] <= 40  # kısa coşku: uzatılmaz, an bitince biter
    # Kanca: coşkunun başladığı an (40. sn) kesitin ilk 4 saniyesinde.
    assert best["baslangic"] <= 40 <= best["baslangic"] + 4, best
    assert any("Ses yükseliyor" in r for r in best["nedenler"])
    assert all(x["medya_id"] == mid for x in clips)
    # Kesitler birbirine binmiyor.
    spans = sorted((x["baslangic"], x["bitis"]) for x in clips)
    assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))

    # Çıktı: dikey, ayarlardaki boyut, kendi sesi var, süre doğru, oynatılabilir/indirilebilir.
    with session_scope() as s:
        path = s.get(Clip, best["id"]).output_path
    info = ffprobe(path)
    v = next(x for x in info["streams"] if x["codec_type"] == "video")
    assert (v["width"], v["height"]) == (270, 480)
    assert any(x["codec_type"] == "audio" for x in info["streams"])
    assert abs(float(info["format"]["duration"]) - best["sure"]) < 0.6
    r = c.get(f"/api/kesitler/{best['id']}/video?indir=true")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert c.get(f"/api/kesitler/{best['id']}/kucuk-resim").status_code == 200


def test_decisions_persist_and_rerun_keeps_them(c, tmp_path, small_render):  # noqa: F811
    c.headers["x-sefo-ad"] = "Sefo"
    mid = upload_video(c, make_concert(tmp_path / "konser.mp4"))
    worker.run_one(); worker.run_one()
    clips = c.get("/api/kesitler").json()["ogeler"]
    a = clips[0]["id"]
    assert c.post(f"/api/kesitler/{a}/karar", json={"karar": "onayla", "not": "harika"}).json()["durum"] == "onaylandi"
    if len(clips) > 1:
        c.post(f"/api/kesitler/{clips[1]['id']}/karar", json={"karar": "reddet", "not": "karanlık"})
    assert c.post(f"/api/kesitler/{a}/karar", json={"karar": "yok"}).status_code == 422
    st = c.get("/api/kesitler?durum=onaylandi").json()["ogeler"]
    assert st[0]["id"] == a and st[0]["not"] == "harika" and st[0]["karar_veren"] == "Sefo"

    # Yeniden kesit çıkar: verilmiş kararlar korunur, yeni kesitler onlarla çakışmaz.
    assert c.post(f"/api/medya/{mid}/kesit-cikar").status_code == 200
    assert c.post(f"/api/medya/{mid}/kesit-cikar").status_code == 409
    worker.run_one()
    all_ = c.get(f"/api/kesitler?durum=&medya_id={mid}").json()["ogeler"]
    assert any(x["id"] == a and x["durum"] == "onaylandi" for x in all_)
    decided = [(x["baslangic"], x["bitis"]) for x in all_ if x["durum"] in ("onaylandi", "reddedildi")]
    for x in all_:
        if x["durum"] == "hazir":
            assert not any(x["baslangic"] < b and x["bitis"] > s_ for s_, b in decided)


def test_short_video(c, tmp_path, small_render):  # noqa: F811
    upload_video(c, make_concert(tmp_path / "kisa.mp4", seconds=20, peak=(5, 9)))
    worker.run_one(); worker.run_one()
    clips = c.get("/api/kesitler").json()["ogeler"]
    assert len(clips) == 1 and clips[0]["baslangic"] == 0 and 19 <= clips[0]["sure"] <= 20.5


def test_long_strong_moment_extends_beyond_60(c, tmp_path, small_render):  # noqa: F811
    # 100 sn video, 20–88 arası uzun ve güçlü bir an: kesit 60 sn'yi aşıp anın bittiği yerde bitmeli.
    upload_video(c, make_concert(tmp_path / "uzun.mp4", seconds=100, peak=(20, 88)))
    worker.run_one(); worker.run_one()
    best = c.get("/api/kesitler").json()["ogeler"][0]
    assert best["baslangic"] <= 20 <= best["baslangic"] + 4, best
    assert 62 <= best["sure"] <= 75 and abs(best["bitis"] - 88) <= 3, best
