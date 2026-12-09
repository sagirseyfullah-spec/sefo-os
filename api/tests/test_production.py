"""Aşama 2 — toplu üretim: çeşitlilik planı, efektler/kamera hareketleri, kalite kontrol, adil sıra,
Üretim Merkezi partileri, red nedenleri, istatistik, çok sanatçı altyapısı.

Pixabay ve yapay zekâ ÇAĞRILMAZ: görüntüler ffmpeg ile üretilen yapay videolardır.
"""

import subprocess
from collections import Counter

import numpy as np
import pytest
from sqlalchemy import select, text

from app.db import session_scope
from app.jobs import queue, worker
from app.models import Artist, Job, ProductionItem, Song, SongVideo
from app.songvideo import concepts, fx, lyrics_ass, pixabay, qc, render, variety
from tests.test_music import c, upload, wav  # noqa: F401
from tests.test_song_videos import LYRICS, idea_dict, make_stock, small, use_claude  # noqa: F401


# ---------- çeşitlilik planı (saf) ----------

OPTS = {
    "renk": [{"id": 1, "ad": "Doğal", "params": {}}, {"id": 2, "ad": "Gece mavisi", "params": {}}, {"id": 3, "ad": "Siyah-beyaz", "params": {}}],
    "efekt": [{"id": 4, "ad": "Efektsiz", "params": {"tur": "yok"}}, {"id": 5, "ad": "Film greni", "params": {"tur": "gren"}}],
    "hareket": [{"id": 6, "ad": "Sabit kadraj", "params": {"tur": "yok"}}, {"id": 7, "ad": "Yavaş yakınlaşma", "params": {"tur": "yakinlas"}}],
    "stil": [{"id": 8, "ad": "Sade", "params": {}}, {"id": 9, "ad": "Daktilo", "params": {}}],
}
AUTO = {"renk_havasi": "otomatik", "stil_id": None, "efekt": "otomatik", "hareket": "otomatik"}
IDEA = {"renk_havasi": "Gece mavisi", "stil_adi": "Daktilo"}


def test_variety_plans():
    plans = variety.make_plans(OPTS, AUTO, IDEA, 6, [], seed=1)
    # İlk video fikrin önerisine uyar; efekt/hareket sade başlar
    assert (plans[0]["renk"], plans[0]["stil"], plans[0]["efekt"], plans[0]["hareket"]) == ("Gece mavisi", "Daktilo", "Efektsiz", "Sabit kadraj")
    assert len({variety.combo(p) for p in plans}) == 6                       # hiçbir plan aynı değil
    assert sorted(Counter(p["renk"] for p in plans).values()) == [2, 2, 2]   # seçenekler dengeli kullanılır
    assert all(p["kilitli"] == [] for p in plans)

    # Kilit: proje ayarında seçilen değer tüm videolarda aynı kalır
    locked = variety.make_plans(OPTS, {**AUTO, "renk_havasi": "Siyah-beyaz", "stil_id": 8}, IDEA, 4, [], seed=2)
    assert {p["renk"] for p in locked} == {"Siyah-beyaz"} and {p["stil"] for p in locked} == {"Sade"}
    assert all(set(p["kilitli"]) == {"renk", "stil"} for p in locked)
    assert len({variety.combo(p) for p in locked}) == 4

    # Çeşitlilik kapalı: hepsi fikrin önerisi
    same = variety.make_plans(OPTS, AUTO, IDEA, 3, [], vary=False)
    assert len({variety.combo(p) for p in same}) == 1

    # Önceki videolar sayılır: yeni video en az kullanılan rengi alır; kalite kontrolden kalan plan tekrarlanmaz
    nxt = variety.make_plans(OPTS, AUTO, IDEA, 1, plans[:2], seed=3)[0]
    assert nxt["renk"] not in {plans[0]["renk"], plans[1]["renk"]}
    again = variety.make_plans(OPTS, AUTO, IDEA, 1, [], avoid=[plans[0]], seed=4)[0]
    assert variety.combo(again) != variety.combo(plans[0])
    assert variety.params_for(OPTS, plans[0], "efekt") == {"tur": "yok"}


# ---------- efektler ve kamera hareketleri ----------

def _frames(path, w, h):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, h, w).astype(np.int16)


def test_effects_and_motions_render(tmp_path):
    w, h, fps, d = 240, 426, 30, 2.0
    for kind in fx.MOTIONS:
        out = tmp_path / f"m_{kind}.mp4"
        mv = fx.motion({"tur": kind, "miktar": 0.15}, d, w, h, fps, 0)
        assert (mv == "") == (kind == "yok")
        chain = f"[0:v]scale={w}:{h},setsar=1,format=yuv420p{',' + mv if mv else ''}[v]"
        p = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"smptebars=s=320x240:r={fps}:d={d}",
                            "-filter_complex", chain, "-map", "[v]", "-t", str(d), "-c:v", "libx264", "-preset", "ultrafast", str(out)],
                           capture_output=True, text=True)
        assert p.returncode == 0, (kind, p.stderr[-400:])
        f = _frames(out, w, h)
        assert len(f) == int(d * fps)
        moved = float(np.abs(f[-1] - f[0]).mean())
        assert (moved > 2) == (kind != "yok"), (kind, moved)   # sabit görüntüde hareket gerçekten görüntüyü değiştirir
    for kind in fx.EFFECTS:
        out = tmp_path / f"e_{kind}.mp4"
        chain = f"[0:v]scale={w}:{h},setsar=1,format=yuv420p[v];" + fx.effect({"tur": kind, "siddet": 0.8}, w, h, d, fps, "v", "o")
        p = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"smptebars=s=320x240:r={fps}:d={d}",
                            "-filter_complex", chain, "-map", "[o]", "-t", str(d), "-c:v", "libx264", "-preset", "ultrafast", str(out)],
                           capture_output=True, text=True)
        assert p.returncode == 0, (kind, p.stderr[-400:])
        assert len(_frames(out, w, h)) == int(d * fps)
    # Bilinmeyen değerler etkisiz/korumalı
    assert fx.motion({"tur": "uc"}, 2, w, h, fps) == "" and fx.effect({"tur": "x"}, w, h, 2, fps, "a", "b") == "[a]null[b]"


# ---------- kalite kontrol ölçümleri ----------

def _video(path, vsrc, audio=None, a_off=0.0, length=6.0, extra_a=""):
    args = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", vsrc]
    if audio:
        args += ["-ss", f"{a_off}", "-t", f"{length}", "-i", str(audio)]
        args += ["-map", "0:v", "-map", "1:a"] + (["-af", extra_a] if extra_a else [])
    args += ["-t", f"{length}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)]
    subprocess.run(args, check=True, capture_output=True)
    return path


def test_qc_measurements(wav, tmp_path):  # noqa: F811
    L = 6.0
    good = _video(tmp_path / "good.mp4", f"testsrc2=s=180x320:r=30:d={L}", wav, 20.0, L,
                  "loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=out:st=5.4:d=0.6")
    m = qc.audio_match(good, wav, 20.0, L)
    assert m["benzerlik"] > 0.9 and abs(m["kayma_ms"]) <= 30, m
    shifted = _video(tmp_path / "shift.mp4", f"testsrc2=s=180x320:r=30:d={L}", wav, 20.25, L)
    ms = qc.audio_match(shifted, wav, 20.0, L)
    assert abs(abs(ms["kayma_ms"]) - 250) <= 40, ms
    other = tmp_path / "noise.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=180x320:r=30:d={L}", "-f", "lavfi", "-i",
                    f"anoisesrc=d={L}:c=pink", "-t", str(L), "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(other)],
                   check=True, capture_output=True)
    assert qc.audio_match(other, wav, 20.0, L)["benzerlik"] < 0.3

    info = qc.probe(good)
    assert (info["genislik"], info["yukseklik"], info["ses"]) == (180, 320, True) and info["sure"] == pytest.approx(L, abs=0.1)
    sc = qc.scan(good)
    assert sc["siyah_saniye"] == 0 and sc["en_uzun_donma_saniye"] == 0 and sc["lufs"] == pytest.approx(-14, abs=1.5)
    blk = tmp_path / "black.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=180x320:r=30:d=1.5", "-f", "lavfi", "-i",
                    "testsrc2=s=180x320:r=30:d=3", "-f", "lavfi", "-i", "color=c=gray:s=180x320:r=30:d=5", "-f", "lavfi", "-i",
                    "sine=d=9.5", "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]", "-map", "3:a",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(blk)], check=True, capture_output=True)
    sb = qc.scan(blk)
    assert sb["siyah_saniye"] == pytest.approx(1.5, abs=0.2) and sb["en_uzun_donma_saniye"] >= 4.5, sb

    # Kare parmak izi: aynı video 0 fark; farklı desen büyük fark
    h1, h2 = qc.frame_hashes(good, L), qc.frame_hashes(good, L)
    bars = _video(tmp_path / "bars.mp4", f"smptebars=s=180x320:r=30:d={L}", wav, 0, L)
    assert len(h1) == 8 and qc.distance(h1, h2) == 0 and qc.distance(h1, qc.frame_hashes(bars, L)) > 12

    # Yazı: güvenli alan taşması ve yazı tipinde olmayan harf
    safe = {"ust_yuzde": 12, "alt_yuzde": 22, "sag_yuzde": 14, "sol_yuzde": 6}
    line = {"metin": "Gece yarısı sokaklar ıssız", "baslangic": 1.0, "bitis": 3.0}
    # Uzun satırlar artık yazı tipinin genişliğine göre bölünüyor (büyük yazı da sığar); bölünemeyen tek uzun kelime taşar.
    long_word = {**line, "metin": "Çekoslovakyalılaştıramadıklarımızdanmışsınız"}
    for style, ln, out_px in (({"boyut_yuzde": 4.2}, line, False), ({"boyut_yuzde": 12, "satir_basina_azami_karakter": 60}, line, False),
                              ({"boyut_yuzde": 12}, long_word, True)):
        af = tmp_path / "t.ass"
        af.write_text(lyrics_ass.build([ln], 0, 4, style, 1080, 1920, safe, hook_text="Gece 3'te bunu dinleyen?", hook_seconds=4),
                      encoding="utf-8")
        t = qc.text_check(af, render.FONTS_DIR, 4, 1080, 1920, safe, 1, render._filter_path)
        assert (t["disari_piksel"] > 40) == out_px and t["eksik_harfler"] == [] and t["ornek"] >= 2, (style, t)
    af.write_text(lyrics_ass.build([{**line, "metin": "Şarkı 漢字"}], 0, 4, {}, 1080, 1920, safe), encoding="utf-8")
    assert "漢" in qc.text_check(af, render.FONTS_DIR, 4, 1080, 1920, safe, 1, render._filter_path)["eksik_harfler"]

    assert qc.effective_height(1920, 1080, 1080, 1920) == 1080 and qc.effective_height(640, 360, 1080, 1920) == 360
    assert qc.effective_height(1080, 1920, 1080, 1920) == 1920


def test_qc_evaluate_rules():
    exp = {"genislik": 1080, "yukseklik": 1920, "sure": 20.0, "lufs": -14}
    ok = dict(info={"genislik": 1080, "yukseklik": 1920, "sure": 20.02, "ses": True},
              scanned={"siyah_saniye": 0, "en_uzun_donma_saniye": 1.0, "lufs": -14.3, "tepe_dbfs": -1.6},
              audio={"benzerlik": 0.97, "kayma_ms": 12}, text={"disari_piksel": 0, "eksik_harfler": []},
              sources=[{"id": 1, "etkin_yukseklik": 1080}], lyrics={"beklenen": True, "satir": 3, "yarida": 0, "eski": False},
              similar=[], expected=exp, cfg={})
    r = qc.evaluate(**ok)
    assert r["gecti"] and r["sorunlar"] == []
    bad = {**ok, "info": {**ok["info"], "sure": 18.0}, "scanned": {**ok["scanned"], "siyah_saniye": 2.0, "lufs": -20.0},
           "audio": {"benzerlik": 0.4, "kayma_ms": 0}, "text": {"disari_piksel": 500, "eksik_harfler": ["ğ"]},
           "sources": [{"id": 1, "etkin_yukseklik": 360}], "lyrics": {"beklenen": True, "satir": 0, "yarida": 1, "eski": True},
           "similar": [{"id": 7, "mesafe": 3.0, "ayni_plan": False, "ayni_kanca": True}]}
    r = qc.evaluate(**bad)
    codes = {i["kod"]: i["seviye"] for i in r["sorunlar"]}
    assert not r["gecti"]
    assert {k for k, v in codes.items() if v == "hata"} == {"sure", "siyah_kare", "ses_eslesmedi", "dusuk_kaynak", "eksik_harf",
                                                            "yazi_tasiyor", "cok_benzer"}
    assert {k for k, v in codes.items() if v == "uyari"} == {"ses_yuksekligi", "soz_yok", "soz_yarida", "soz_senkron_eski", "ayni_kanca"}
    # Uyarılar tek başına eleme sebebi değildir; eşikler ayarlardan değişir
    warn_only = {**ok, "lyrics": {"beklenen": True, "satir": 0, "yarida": 2, "eski": False}}
    assert qc.evaluate(**warn_only)["gecti"]
    shift = {**ok, "audio": {"benzerlik": 0.95, "kayma_ms": 120}}
    assert [i["kod"] for i in qc.evaluate(**shift)["sorunlar"]] == ["ses_kaymasi"]
    assert qc.evaluate(**{**shift, "cfg": {"ses_kayma_en_fazla_ms": 150}})["gecti"]


# ---------- adil sıra ----------

def test_fair_queue_order(c):  # noqa: F811
    with session_scope() as s:
        for b, n in (("A", 3), ("B", 2)):
            for k in range(n):
                queue.enqueue(s, "sistem_testi", {"parti": b, "adil_sira": k})
        queue.enqueue(s, "sistem_testi", {"parti": "analiz"})
    order = []
    while True:
        with session_scope() as s:
            j = queue.claim_next(s)
            if j is None:
                break
            order.append((j.payload["parti"], j.payload.get("adil_sira")))
    # Partiler sırayla ilerler (A1'den önce B0); sırası olmayan iş (ör. analiz) partilerin ilk videolarıyla birlikte gelir
    assert order == [("A", 0), ("B", 0), ("analiz", None), ("A", 1), ("B", 1), ("A", 2)]


# ---------- Üretim Merkezi, kararlar, istatistik ----------

def _fake_pixabay(monkeypatch, tmp_path):
    colors = ["red", "blue", "green", "yellow", "purple", "orange", "white", "cyan", "magenta", "pink", "brown", "gray"]
    pools = {"rain window": 100, "city night": 200, "sea": 300}
    stock = {}
    for kw, base in pools.items():
        for i in range(4):
            stock[base + i] = make_stock(tmp_path / f"st{base + i}.mp4", colors[(base // 100 - 1) * 4 + i], w=480, h=854)

    def fake_search(q, per_page=20, allow_people=True, **k):
        base = pools.get(q, 300)
        return [{"id": base + i, "sayfa": f"https://pixabay.com/v/{base + i}", "etiketler": [], "sure": 6.0, "kullanici": "u",
                 "url": "x", "genislik": 480, "yukseklik": 854, "kucuk_resim": "", "dikey": True, "begeni": 0,
                 "_yol": str(stock[base + i])} for i in range(4)]
    monkeypatch.setattr(pixabay, "search", fake_search)
    monkeypatch.setattr(pixabay, "download", lambda item, session=None: __import__("pathlib").Path(item["_yol"]))


def _project(c, sid, ideas):
    v = c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 4.0, "bitis": 14.0}).json()
    with session_scope() as s:
        p = s.get(SongVideo, v["id"])
        p.ideas, p.selected, p.status = ideas, list(range(len(ideas))), "fikir_hazir"
    return v["id"]


def test_batches_center_decisions_and_stats(small, wav, tmp_path, monkeypatch):  # noqa: F811
    c = small
    sid = upload(c, wav).json()["hedef_id"]
    assert worker.run_one() is True
    c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": LYRICS})
    c.put(f"/api/sarkilar/{sid}/senkron", json=[{"baslangic": 4.0, "bitis": 8.0}, {"baslangic": 8.5, "bitis": 12.0},
                                                 {"baslangic": 20.0, "bitis": 25.0}, {"baslangic": 25.5, "bitis": 28.0}])
    use_claude()
    _fake_pixabay(monkeypatch, tmp_path)
    vid = _project(c, sid, [idea_dict(baslik="Yağmur", arama_kelimeleri=["rain window"], gecis_olcu=2),
                            idea_dict(baslik="Şehir", kanca_yazisi="Bu gece kimi düşündün?", arama_kelimeleri=["city night"],
                                      renk_havasi="Neon gece", stil_adi="Sade")])
    # Efekt kilidi: geçersiz ad reddedilir; geçerli ad tüm videolarda aynı kalır
    assert c.patch(f"/api/sarki-videolari/{vid}", json={"ayarlar": {"efekt": "Yok böyle"}}).status_code == 422
    assert c.patch(f"/api/sarki-videolari/{vid}", json={"ayarlar": {"efekt": "Işık sızması"}}).json()["ayarlar"]["efekt"] == "Işık sızması"

    # Parti: çift tıklama aynı partiyi döndürür
    body = {"adetler": {"0": 2, "1": 1}, "istek_anahtari": "istek-0001"}
    r = c.post(f"/api/sarki-videolari/{vid}/uret", json=body).json()
    r2 = c.post(f"/api/sarki-videolari/{vid}/uret", json=body).json()
    assert r["toplam"] == 3 and r2["tekrar"] and r2["parti_id"] == r["parti_id"] and sorted(r2["uretimler"]) == sorted(r["uretimler"])
    pid = r["parti_id"]
    with session_scope() as s:
        assert s.scalar(select(text("count(*)")).select_from(ProductionItem)) == 3
        jobs = s.scalars(select(Job).where(Job.type == "uretim_ogesi").order_by(Job.id)).all()
        assert [j.payload["adil_sira"] for j in jobs] == [0, 1, 2] and {j.payload["parti_id"] for j in jobs} == {pid}
    lst = c.get("/api/uretim-partileri").json()
    b = lst["partiler"][0]
    assert b["id"] == pid and b["istenen"] == 3 and b["durum"] == "calisiyor" and lst["kuyruk"]["sirada"] == 3
    assert {x["fikir"]: x["adet"] for x in b["istenen_fikirler"]} == {"Yağmur": 2, "Şehir": 1}
    det = c.get(f"/api/uretim-partileri/{pid}").json()
    plans = [x["plan"] for x in det["uretimler"]]
    assert all(p["efekt"] == "Işık sızması" and "efekt" in p["kilitli"] for p in plans)
    assert variety.combo(plans[0]) != variety.combo(plans[1])            # aynı fikrin iki videosu farklı
    assert plans[0]["renk"] == "Gece mavisi" and plans[2]["renk"] == "Neon gece"   # ilk video fikrin rengine uyar

    while worker.run_one():
        pass
    det = c.get(f"/api/uretim-partileri/{pid}").json()
    assert det["durum"] == "bitti" and det["hazir_olan"] == 3, [(x["durum"], x["kalite"], x["hata"]) for x in det["uretimler"]]
    for it in det["uretimler"]:
        k = it["kalite"]
        assert k["gecti"] and k["olcumler"]["ses_benzerlik"] > 0.8 and k["olcumler"]["yazi_disari_piksel"] <= 40, k
        assert it["bilgi"]["efekt"] == "Işık sızması" and it["bilgi"]["hareket"] == it["plan"]["hareket"]
    with session_scope() as s:
        assert all(len((x.qc or {}).get("parmak_izi") or []) == 8 for x in s.scalars(select(ProductionItem)))

    # İkinci parti iptal edilir (bitmiş videolara dokunulmaz)
    r3 = c.post(f"/api/sarki-videolari/{vid}/uret", json={"adetler": {"0": 1, "1": 1}}).json()
    assert c.post(f"/api/uretim-partileri/{r3['parti_id']}/iptal").json()["iptal_edilen"] == 2
    assert c.get(f"/api/uretim-partileri/{r3['parti_id']}").json()["durum"] == "iptal"
    assert c.get(f"/api/uretim-partileri/{pid}").json()["hazir_olan"] == 3

    # Kararlar: hazır red nedenleriyle
    nedenler = c.get("/api/onay/red-nedenleri").json()["nedenler"]
    assert "Renk/atmosfer kötü" in nedenler
    a, b2, c3 = det["uretimler"]
    assert c.post(f"/api/uretimler/{a['id']}/karar", json={"karar": "onayla"}).json()["durum"] == "onaylandi"
    c.post(f"/api/uretimler/{b2['id']}/karar", json={"karar": "reddet", "nedenler": ["Renk/atmosfer kötü", " "], "not": "çok soluk"})
    got = c.get(f"/api/uretimler/{b2['id']}").json()
    assert got["durum"] == "reddedildi" and got["nedenler"] == ["Renk/atmosfer kötü"]
    with session_scope() as s:
        txt = concepts._rejected_examples(s, sid)
        assert "Renk/atmosfer kötü" in txt and "çok soluk" in txt   # sonraki fikirler bu hatadan kaçınsın

    # Varyasyon: yeni küçük parti; plan o fikrin önceki videolarından farklı
    v2 = c.post(f"/api/uretimler/{a['id']}/tekrar").json()
    vb = c.get(f"/api/uretim-partileri/{v2['parti_id']}").json()
    assert vb["tur"] == "varyasyon" and vb["istenen"] == 1
    assert variety.combo(vb["uretimler"][0]["plan"]) not in {variety.combo(a["plan"]), variety.combo(b2["plan"])}

    # İstatistik
    st = c.get("/api/istatistik/uretim").json()
    assert st["durumlar"]["onaylandi"] == 1 and st["durumlar"]["reddedildi"] == 1 and st["onay_orani"] == 0.5
    assert st["red_nedenleri"] == [{"neden": "Renk/atmosfer kötü", "adet": 1}] and st["uretilen"] == 3
    renk = {x["deger"]: x for x in st["kirilimlar"]["renk"]}
    assert renk[a["plan"]["renk"]]["onay"] >= 1 and st["kirilimlar"]["efekt"][0]["deger"] == "Işık sızması"
    assert st["ortalama_uretim_saniye"] is not None and st["toplam_maliyet_usd"] == 0
    assert st["kullanilabilir_video_basina_usd"] == 0

    # Liste ayarı (red nedenleri) Ayarlar'dan değişir
    assert c.put("/api/ayarlar/onay.red_nedenleri", json={"deger": ["A", " ", "B"]}).json()["deger"] == ["A", "B"]
    assert c.put("/api/ayarlar/onay.red_nedenleri", json={"deger": "x"}).status_code == 422

    # Çok sanatçı altyapısı: tek sanatçı (SEFO, id=1); kayıtlar ona bağlı
    with session_scope() as s:
        assert [x.name for x in s.scalars(select(Artist))] == ["SEFO"]
        assert s.get(Song, sid).artist_id == 1 and {x.artist_id for x in s.scalars(select(ProductionItem))} == {1}


def test_similar_ideas_flag():
    from app.routes.song_videos import similar_ideas

    a = idea_dict(baslik="Yağmurlu gece", fikir="Yağmurlu camdan şehir ışıkları izleniyor", arama_kelimeleri=["rain window"])
    b = idea_dict(baslik="Yağmurlu gece 2", fikir="Yağmurlu camdan şehir ışıkları izleniyor yavaşça", arama_kelimeleri=["rain window"])
    d = idea_dict(baslik="Deniz", fikir="Gün doğumunda sakin dalgalar", atmosfer="Huzur", sahneler=["Kumsal"], arama_kelimeleri=["sea waves"])
    assert similar_ideas([a, d, b]) == {"2": 0}
