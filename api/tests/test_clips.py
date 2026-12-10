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
            WHEN 'kesit.tur_diger_en_kisa' THEN '30'::jsonb WHEN 'kesit.parti_video_sayisi' THEN '0'::jsonb END
            WHERE key IN ('render.genislik','render.yukseklik','kesit.video_basina_azami','kesit.otomatik_sayi',
                          'kesit.tur_diger_en_kisa','kesit.parti_video_sayisi')"""))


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


def test_clip_floor_and_reset_commands(c, monkeypatch):  # noqa: F811
    """Hiçbir kesit 17 sn'den kısa olamaz; bundan kısa videodan kesit çıkmaz. Sıfırlama/yeniden çıkarma komutları."""
    import numpy as np
    from app import cli
    from app.clips import pick_windows
    from app.models import Clip, MediaFile
    from app.db import session_scope
    from app.jobs import queue
    from sqlalchemy import select, func
    feat = {k: np.random.default_rng(1).random(40) for k in ("ses", "hareket", "isik", "ritim")}
    w = {"ses": 0.45, "hareket": 0.25, "isik": 0.2, "ritim": 0.1}
    assert pick_windows({k: v[:9] for k, v in feat.items()}, w, 9, 17, 60, 3, 4, whole_below=30, floor=17) == []
    assert pick_windows({k: v[:12] for k, v in feat.items()}, w, 12, 17, 60, 3, 4, whole_below=30, floor=17) == []
    one = pick_windows({k: v[:20] for k, v in feat.items()}, w, 20, 17, 60, 3, 4, whole_below=30, floor=17)
    assert len(one) == 1 and one[0].end - one[0].start >= 17
    many = pick_windows(feat, w, 40, 17, 60, 3, 4, whole_below=30, floor=17)
    assert many and all(x.end - x.start >= 17 for x in many)

    with session_scope() as s:
        m = MediaFile(original_filename="a.mp4", size=1, status="hazir", source="yukleme")
        s.add(m)
        s.flush()
        s.add(Clip(media_id=m.id, start=0, end=8, status="hazir"))
        queue.enqueue(s, "kesit_cikar", {"medya_id": m.id})
    clips, jobs = cli.reset_clips()
    assert clips >= 1 and jobs >= 1
    with session_scope() as s:
        assert s.scalar(select(func.count(Clip.id))) == 0
    assert cli.restart_clips() >= 1
    assert cli.restart_clips() == 0   # zaten sırada olanlar tekrar eklenmez


def test_batch_ranks_and_marks_used(c, tmp_path):  # noqa: F811
    """Parti: kullanılmamış en iyi videolar seçilir; kesilen Drive videosu 'kullanıldı' olur, kopyası silinir, kaydı kalır,
    bir daha partiye girmez. Kısa ve sessiz videolar geride kalır."""
    from app import clips
    from app.jobs import queue
    from app.models import Job, MediaFile
    from sqlalchemy import select
    proxy = tmp_path / "p.mp4"
    proxy.write_bytes(b"x")
    with session_scope() as s:
        s.execute(text("UPDATE jobs SET status='cancelled' WHERE status IN ('queued','running')"))
        s.execute(text("UPDATE media_files SET status='kopya'"))
        def mk(name, d, h, audio=True):
            m = MediaFile(original_filename=name, size=1, status="hazir", source="drive", source_ref=name, duration=d,
                          width=h * 9 // 16, height=h, has_audio=audio, proxy_path=str(proxy))
            s.add(m)
            s.flush()
            return m.id
        good, mid720, silent, short = mk("iyi.mp4", 120, 1920), mk("orta.mp4", 90, 1280), mk("sessiz.mp4", 120, 1920, False), mk("kisa.mp4", 9, 1920)
    res = clips.start_batch(2)
    assert [v["id"] for v in res["videolar"]] == [good, mid720] and res["kalan"] == 1   # kısa hiç sayılmaz
    with session_scope() as s:
        assert {int(j.payload["medya_id"]) for j in s.scalars(select(Job).where(
            Job.type == "kesit_cikar", Job.status == "queued"))} == {good, mid720}
    clips.mark_used(good)
    with session_scope() as s:
        m = s.get(MediaFile, good)
        assert m.status == "kullanildi" and m.used_at and m.proxy_path is None and m.source_ref == "iyi.mp4"
    assert not proxy.exists()
    res = clips.start_batch(5)   # yeni parti: eski sıradakiler iptal, kullanılan bir daha seçilmez
    assert good not in [v["id"] for v in res["videolar"]] and res["videolar"][-1]["id"] == silent
    with session_scope() as s:
        assert s.scalar(select(Job).where(Job.type == "kesit_cikar", Job.status == "queued",
                                          Job.payload["medya_id"].as_integer() == good)) is None
    # Kullanılan video Drive'dan yeniden hazırlanabilir
    assert c.post("/api/medya/hazirla", json={"idler": [good]}).json()["kuyruga_alinan"] == 1
    _ = queue
