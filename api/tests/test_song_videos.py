"""Yol 2 — şarkı videoları: kesit önerisi, söz stilleri (ASS), Pixabay, Claude fikirleri, üretim, onay, Viral Radar.

Claude ve Pixabay bu testlerde ÇAĞRILMAZ (ücret ve ağ yok): yerlerine aynı biçimde yanıt veren test işlevleri konur.
Görüntüler ffmpeg ile üretilen yapay videolardır. Gerçek servislerle deneme sunucuda yapılacak.
"""

import json
import subprocess

import pytest
import yaml
from sqlalchemy import select, text

from app import settings_store
from app.db import session_scope
from app.jobs import worker
from app.models import CostEntry, StylePreset, SystemSecret, ViralFormat
from app.songvideo import concepts, local_llm, lyrics_ass, pixabay, render, segment
from tests.test_music import c, upload, wav  # noqa: F401

LYRICS = "Gece yarısı sokaklar ıssız\nKalbim seni arıyor hâlâ\nGel bana İstanbul'un ışıkları altında\nGel bana şimdi"


def line(t, a, b):
    words = t.split()
    step = (b - a) / len(words)
    return {"metin": t, "baslangic": a, "bitis": b,
            "kelimeler": [{"k": w, "b": a + i * step, "s": a + (i + 1) * step, "kesin": True} for i, w in enumerate(words)]}


# ---------- saf işlevler ----------

def test_segment_suggest_respects_lines_and_lengths():
    lines = [line("bir iki üç", 5, 9), line("dört beş altı", 10, 14), line("yedi sekiz", 30, 34),
             line("dokuz on", 35, 40), line("on bir on iki", 41, 47), line("on üç", 48, 52), line("son", 70, 72)]
    sections = [{"tur": "kita", "baslangic": 0, "bitis": 29.5}, {"tur": "nakarat", "baslangic": 29.5, "bitis": 53}]
    energy = [0.3] * 29 + [0.9] * 24 + [0.4] * 30
    out = segment.suggest(83, lines, sections, energy, 15, 20, 25, 40)
    best = out[0]
    assert best["baslangic"] == pytest.approx(30 - segment.PRE_ROLL)
    assert 15 <= best["bitis"] - best["baslangic"] <= 40
    assert "Nakaratı içeriyor" in best["neden"]
    for o in out:  # hiçbir başlangıç/bitiş bir satırın ortasına düşmez (söz yarıda kesilmez)
        for t in (o["baslangic"], o["bitis"]):
            assert not any(ln["baslangic"] + 0.05 < t < ln["bitis"] - 0.05 for ln in lines)
    assert abs(best["bitis"] - (52 + segment.POST_ROLL)) < 0.01  # nakarat bitince biter
    assert all(not (a["baslangic"] < b["bitis"] and a["bitis"] > b["baslangic"]) for i, a in enumerate(out) for b in out[i + 1:])


def test_segment_sparse_lyrics_still_suggests():
    """Yalnızca ilk saniyelerde birkaç satır senkronlu olsa bile öneri çıkar."""
    lines = [line("gece yarısı", 1.5, 2.85), line("kalbim seni", 4.1, 5.3), line("gel bana", 6.5, 8.35)]
    out = segment.suggest(105, lines, [], [0.5] * 105)
    assert out and all(15 <= o["bitis"] - o["baslangic"] <= 40 for o in out)


def test_segment_without_lyrics_and_short_song():
    out = segment.suggest(60, [], [{"tur": "nakarat", "baslangic": 20, "bitis": 44}], [0.5] * 60)
    assert out and 15 <= out[0]["bitis"] - out[0]["baslangic"] <= 40
    assert segment.suggest(12, [], [], [])[0]["bitis"] == 12


def test_cut_points_follow_beats():
    beats = [i * 0.5 for i in range(41)]  # 120 BPM
    cuts = render.cut_points(beats, 20.0, 4, 0.8, 120)
    assert cuts[0] == 0 and cuts[-1] == 20.0
    assert all(abs(c - round(c / 2) * 2) < 1e-6 for c in cuts[1:-1])  # her 4 vuruş = 2 sn
    assert all(b - a >= 0.8 for a, b in zip(cuts, cuts[1:]))
    # Vuruş bulunamazsa tempodan
    assert render.cut_points([], 10.0, 2, 0.8, 120)[1] == pytest.approx(1.0)


def test_ass_build_styles_and_turkish():
    lines = [line("gel bana istanbul", 10, 12), line("ışıkları altında", 12.05, 14)]
    for anim in lyrics_ass.ANIMATIONS:
        a = lyrics_ass.build(lines, 9.0, 30.0, {"animasyon": anim, "buyuk_harf": True}, 1080, 1920,
                             {"alt_yuzde": 22, "sag_yuzde": 14, "sol_yuzde": 6, "ust_yuzde": 12}, hook_text="Bunu {ona} gönder")
        assert "İSTANBUL" in a and "IŞIKLARI" in a  # Türkçe büyük harf: i→İ, ı→I
        assert "{ona}" not in a  # kullanıcı metni ASS komutu olamaz
        assert "Kanca" in a and "Dialogue: 1,0:00:00.00" in a
    k = lyrics_ass.build(lines, 9.0, 30.0, {"animasyon": "karaoke"}, 1080, 1920, {})
    assert "\\kf" in k
    # Satırlar üst üste binmez: ilk satır ikinci başlamadan biter
    ev = [l for l in lyrics_ass.build(lines, 9.0, 30.0, {"animasyon": "yok"}, 1080, 1920, {}).splitlines() if l.startswith("Dialogue: 0")]
    end1, start2 = ev[0].split(",")[2], ev[1].split(",")[1]
    assert end1 <= start2
    # Kanca, sözler ortada ya da altta olsa da üstte durur; sözler üstteyse ortaya geçer
    for pos, want in (("orta", ",8,"), ("alt", ",8,"), ("ust", ",5,")):
        kanca = [l for l in lyrics_ass.build(lines, 9, 30, {"konum": pos}, 1080, 1920, {}, hook_text="x").splitlines() if l.startswith("Style: Kanca")][0]
        assert want in kanca.split(",", 18)[-1][:4] or kanca.split(",")[18] == want.strip(","), (pos, kanca)
    assert lyrics_ass.ass_color("#FF8000") == "&H000080FF"
    assert lyrics_ass.font_name("bilinmeyen") == "Poppins"


def test_every_preset_renders_with_its_own_font(tmp_path):
    """Her söz stili sunucudaki yazı tipiyle (Türkçe harflerle) gerçekten çizilir."""
    d = yaml.safe_load(open(settings_store.env().defaults_file, encoding="utf-8"))
    presets = [p for p in d["presets"] if p["kind"] == "soz"]
    assert len(presets) >= 8
    for p in presets:
        af = tmp_path / "t.ass"
        af.write_text(lyrics_ass.build([line("Şiir gibi ığdır çağ", 0.1, 2)], 0, 2, p["params"], 540, 960, {}), encoding="utf-8")
        proc = subprocess.run(["ffmpeg", "-y", "-v", "verbose", "-f", "lavfi", "-i", "color=c=gray:s=540x960:d=2", "-vf",
                               f"ass=filename='{af}':fontsdir='{render.FONTS_DIR}'", "-ss", "1.5", "-frames:v", "1", str(tmp_path / "o.png")],
                              capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr[-500:]
        want = lyrics_ass.font_name(p["params"].get("yazi_tipi")).replace(" ", "")
        picked = [l for l in proc.stderr.splitlines() if "fontselect" in l]
        assert picked and all(want in l.replace(" ", "") for l in picked), (p["name"], picked)


# ---------- Pixabay ----------

class FakeResp:
    def __init__(self, status, data=None, body=b""):
        self.status_code, self._data, self._body = status, data, body

    def json(self):
        return self._data

    def iter_content(self, n):
        yield self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeSession:
    def __init__(self, data):
        self.data, self.calls = data, []

    def get(self, url, params=None, **kw):
        self.calls.append((url, params))
        if url == pixabay.API:
            return FakeResp(200, self.data)
        return FakeResp(200, body=b"video")


def hit(i, tags, w, h, dur=12):
    return {"id": i, "pageURL": f"https://pixabay.com/videos/x-{i}/", "tags": tags, "duration": dur, "user": f"u{i}", "likes": i,
            "videos": {"large": {"url": f"https://cdn/{i}.mp4", "width": w, "height": h, "size": 9_000_000, "thumbnail": ""}}}


def test_pixabay_search_filters_and_caches():
    data = {"hits": [hit(1, "city, night", 1920, 1080), hit(2, "woman, rain", 1080, 1920), hit(3, "rain, window", 1080, 1920),
                     hit(4, "sea", 1920, 1080, dur=2)]}
    fs = FakeSession(data)
    res = pixabay.search("rain night", allow_people=True, session=fs, key="k")
    assert [r["id"] for r in res] == [3, 2, 1]  # dikeyler önce, çok kısa video elendi
    assert fs.calls[0][1]["key"] == "k" and fs.calls[0][1]["safesearch"] == "true"
    res2 = pixabay.search("rain night", allow_people=False, session=fs, key="k")
    assert [r["id"] for r in res2] == [3, 1] and len(fs.calls) == 1  # önbellekten; insanlı video elendi
    with pytest.raises(pixabay.PixabayError):
        pixabay.search("x", key="")
    p = pixabay.download(res[0], session=fs)
    assert p.read_bytes() == b"video"


# ---------- uçtan uca akış ----------

def make_stock(path, color, seconds=6, w=360, h=640):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r=30:d={seconds}", "-vf",
                    f"drawbox=c={color}@0.5:t=fill", "-c:v", "libx264", "-preset", "ultrafast", str(path)], check=True)
    return path


@pytest.fixture
def small(c):  # noqa: F811
    with session_scope() as s:
        s.execute(text("""UPDATE app_settings SET value = CASE key
            WHEN 'render.genislik' THEN '270'::jsonb WHEN 'render.yukseklik' THEN '480'::jsonb END
            WHERE key IN ('render.genislik','render.yukseklik')"""))
    return c


def use_local():
    with session_scope() as s:
        s.execute(text("""UPDATE app_settings SET value='"yerel"' WHERE key='yapay_zeka.fikir_saglayici'"""))


def use_claude():
    with session_scope() as s:
        s.execute(text("""UPDATE app_settings SET value='"claude"' WHERE key='yapay_zeka.fikir_saglayici'"""))


def idea_dict(**over):
    d = {"baslik": "Gece", "fikir": "Yağmurlu camdan şehir", "format_adi": "Gece sürüşü", "atmosfer": "Yağmur, neon",
         "sahneler": ["Yağmurlu cam", "Şehir ışıkları"], "renk_paleti": "Mavi, mor", "akis": "Yavaş açılış", "ilk_saniye": "Soru",
         "kanca_yazisi": "Gece 3'te bunu dinleyen?", "stil_adi": "Daktilo", "renk_havasi": "Gece mavisi", "gecis_olcu": 4,
         "hedef_kitle": "Gece dinleyenler", "neden_tutar": "His", "arama_kelimeleri": ["rain window"]}
    d.update(over)
    return d


def fake_ideas(*a, **k):
    calls = fake_ideas.calls
    calls.append(a)
    ideas = [concepts.Idea(**idea_dict(baslik=f"Fikir {i}", kanca_yazisi="Bu şarkıyı gece dinle", arama_kelimeleri=["rain window", "city night"],
                                       gecis_olcu=3, stil_adi="Kalın sarı vurgu" if i == 0 else "Olmayan stil",
                                       renk_havasi="Gece mavisi" if i == 0 else "Olmayan renk")) for i in range(3)]
    return concepts.IdeaSet(mesaj="Üç fikir hazırladım.", fikirler=ideas[:1] if "YALNIZCA" in a[3] else ideas), 3000, 800, "claude-opus-5-5"


fake_ideas.calls = []


def test_song_video_full_flow(small, wav, tmp_path, monkeypatch):  # noqa: F811
    c = small
    sid = upload(c, wav).json()["hedef_id"]
    assert worker.run_one() is True
    c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": LYRICS})
    r = c.put(f"/api/sarkilar/{sid}/senkron", json=[{"baslangic": 4.0, "bitis": 8.0}, {"baslangic": 8.5, "bitis": 12.0},
                                                     {"baslangic": 20.0, "bitis": 25.0}, {"baslangic": 25.5, "bitis": 28.0}])
    assert r.status_code == 200, r.text

    # Dalga editörü verisi
    dg = c.get(f"/api/sarkilar/{sid}/dalga").json()
    assert dg["saniye_basina"] == 50 and abs(len(dg["tepeler"]) / 50 - dg["sure"]) < 0.1 and max(dg["tepeler"]) <= 1
    assert dg["olculer"] and dg["vuruslar"] and len(dg["satirlar"]) == 4 and "anahtar" not in dg

    sug = c.get(f"/api/sarkilar/{sid}/video-kesitleri").json()
    assert sug["senkron_var"] and sug["oneriler"] and sug["dis_servis_izni"]
    o = sug["oneriler"][0]
    assert o["tur"] == "en_iyi" and 15 <= o["bitis"] - o["baslangic"] <= 40 and o["sozler"]
    assert {t["kod"] for t in sug["icerik_turleri"]} == {"lyrics", "ai_uretim"}

    # Kayıtlı kesitler: serbest süre (ör. 8 sn), aynı şarkıdan birden fazla
    g1 = c.post(f"/api/sarkilar/{sid}/kesitler", json={"baslangic": 3.6, "bitis": 23.6, "ad": "Benim kesitim"}).json()
    g2 = c.post(f"/api/sarkilar/{sid}/kesitler", json={"baslangic": 19.5, "bitis": 27.5, "tur": "nakarat"}).json()
    assert g2["ad"].startswith("Nakarat") and g2["sure"] == 8.0
    assert c.post(f"/api/sarkilar/{sid}/kesitler", json={"baslangic": 1, "bitis": 2}).status_code == 422  # < 3 sn
    assert [x["id"] for x in c.get(f"/api/sarkilar/{sid}/kesitler").json()] == [g1["id"], g2["id"]]
    assert c.patch(f"/api/kesitler/{g2['id']}", json={"baslangic": 19.0, "bitis": 27.5}).json()["baslangic"] == 19.0
    assert c.delete(f"/api/kesitler/{g2['id']}").json()["silindi"]

    use_claude()   # yerelde fikirler otomatik istenirdi; bu testte Claude taklidi kullanılıyor
    assert c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 0, "bitis": 2}).status_code == 422  # < 3 sn
    assert c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 0, "bitis": 10, "icerik_turu": "x"}).status_code == 422
    v = c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 3.6, "bitis": 23.6, "kesit_id": g1["id"]}).json()
    vid = v["id"]
    assert v["durum"] == "taslak" and v["icerik_turu"] == "lyrics" and v["kesit_id"] == g1["id"]
    assert v["ayarlar"]["gecis"] == "yz" and v["ayarlar"]["yazi_kullanimi"] == "kanca_soz"

    # Claude fikirleri (taklit) — ücret kaydı ve bütçe
    fake_ideas.calls.clear()
    monkeypatch.setattr(concepts, "call_claude", fake_ideas)
    assert c.post(f"/api/sarki-videolari/{vid}/fikir", json={"mesaj": ""}).status_code == 200
    assert c.post(f"/api/sarki-videolari/{vid}/fikir", json={}).status_code == 409  # zaten düşünüyor
    assert worker.run_one() is True
    v = c.get(f"/api/sarki-videolari/{vid}").json()
    assert v["durum"] == "fikir_hazir" and len(v["fikirler"]) == 3, v
    f0, f1 = v["fikirler"][0], v["fikirler"][1]
    assert f0["gecis_olcu"] in (2, 4) and f1["stil_adi"] == "Sade" and f1["renk_havasi"] == "Doğal"  # bilinmeyenler düzeltildi
    assert f0["renk_havasi"] == "Gece mavisi" and f0["sahneler"] and f0["hedef_kitle"]
    assert v["sohbet"][-1]["rol"] == "claude" and v["fikir_saglayici"]["tur"] == "claude"
    model, effort, system, user, schema = fake_ideas.calls[0]
    assert model == "claude-haiku-5-5" and ("Gel bana" in user or "Kalbim" in user)
    assert "Kalın sarı vurgu" in user and "Gece sürüşü" in user and "Gece mavisi" in user and "LYRICS VIDEO" in user
    with session_scope() as s:
        cost = s.scalars(select(CostEntry)).all()
        assert len(cost) == 1 and float(cost[0].amount_usd) == pytest.approx(3000 / 1e6 * 4 + 800 / 1e6 * 20)

    # Yalnızca 2. fikri yorumla düzelt: diğerleri aynı kalır
    c.post(f"/api/sarki-videolari/{vid}/fikir", json={"mesaj": "Daha karanlık olsun", "sira": 1})
    worker.run_one()
    assert "Daha karanlık olsun" in fake_ideas.calls[-1][3] and "YALNIZCA 2. fikri" in fake_ideas.calls[-1][3]
    v2 = c.get(f"/api/sarki-videolari/{vid}").json()
    assert v2["fikirler"][0] == v["fikirler"][0] and v2["fikirler"][2] == v["fikirler"][2] and len(v2["fikirler"]) == 3
    assert v2["sohbet"][-2]["sira"] == 1 and v2["fikir_isi"]["sira"] == 1
    assert c.post(f"/api/sarki-videolari/{vid}/fikir", json={"sira": 7}).status_code == 404

    # Çoklu seçim + elle düzeltme
    v = c.patch(f"/api/sarki-videolari/{vid}", json={"secili": [0, 2, 9]}).json()
    assert v["secili"] == [0, 2]
    f2 = {**v["fikirler"][2], "kanca_yazisi": "Gece 3'te bunu dinleyen?", "arama_kelimeleri": ["sea"]}
    assert c.put(f"/api/sarki-videolari/{vid}/fikirler/2", json=f2).json()["fikirler"][2]["kanca_yazisi"] == "Gece 3'te bunu dinleyen?"
    assert c.put(f"/api/sarki-videolari/{vid}/fikirler/5", json=f2).status_code == 404
    assert c.patch(f"/api/sarki-videolari/{vid}", json={"ayarlar": {"gecis": "8x"}}).status_code == 422
    assert c.patch(f"/api/sarki-videolari/{vid}", json={"ayarlar": {"renk_havasi": "Yok böyle"}}).status_code == 422
    v = c.patch(f"/api/sarki-videolari/{vid}", json={"ayarlar": {"gecis": "2", "soz_ayarlari": {"renk": "#FF0000", "kotu": 1}}}).json()
    assert v["ayarlar"]["gecis"] == "2" and v["ayarlar"]["soz_ayarlari"] == {"renk": "#FF0000"}

    # Üretim (Pixabay taklit: yerel yapay videolar)
    stock = [make_stock(tmp_path / f"s{i}.mp4", col, w=w, h=h) for i, (col, w, h) in
             enumerate([("red", 360, 640), ("blue", 640, 360), ("green", 360, 640), ("yellow", 360, 640)])]
    searched = []

    def fake_search(q, **kw):
        searched.append((q, kw["allow_people"]))
        base = {"rain window": 100, "city night": 200, "sea": 300}[q]
        n = {100: 2, 200: 1, 300: 1}[base]
        return [{"id": base + i, "sayfa": f"https://pixabay.com/v/{base + i}", "etiketler": [], "sure": 6.0, "kullanici": "u",
                 "url": "x", "genislik": 360, "yukseklik": 640, "kucuk_resim": "", "dikey": True, "begeni": 0,
                 "_yol": str(stock[{100: 0, 101: 1, 200: 2, 300: 3}[base + i]])} for i in range(n)]

    monkeypatch.setattr(pixabay, "search", fake_search)
    monkeypatch.setattr(pixabay, "download", lambda item, session=None: __import__("pathlib").Path(item["_yol"]))
    assert c.post(f"/api/sarki-videolari/{vid}/uret", json={"adetler": {"0": 0, "2": 0}}).status_code == 422
    r = c.post(f"/api/sarki-videolari/{vid}/uret", json={"adetler": {"0": 2, "2": 1}}).json()
    assert r["toplam"] == 3 and r["tahmini_maliyet_usd"] == 0
    items = c.get(f"/api/uretimler?proje_id={vid}").json()["ogeler"]
    assert len(items) == 3 and all(x["durum"] == "sirada" and x["arac"] == "telifsiz" for x in items)
    first, second, third = sorted(items, key=lambda x: x["id"])
    assert first["fikir_sira"] == 0 and third["fikir_sira"] == 2

    assert worker.run_one() is True
    a = c.get(f"/api/uretimler/{first['id']}").json()
    assert a["durum"] == "hazir", a["kalite"]
    assert a["is"]["durum"] == "succeeded" and a["bilgi"]["olcu_basi"] == 2 and a["bilgi"]["renk"] == "Gece mavisi"
    assert {g["id"] for g in a["goruntuler"]} == {100, 101, 200} and all(g["kaynak"] == "Pixabay" for g in a["goruntuler"])
    assert a["bilgi"]["stil"] == "Kalın sarı vurgu" and a["bilgi"]["soz_satiri"] >= 2 and a["bilgi"]["plan_sayisi"] >= 3

    mp4 = c.get(f"/api/uretimler/{first['id']}/video")
    assert mp4.status_code == 200
    f = tmp_path / "out.mp4"
    f.write_bytes(mp4.content)
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(f)],
                                     capture_output=True, text=True, check=True).stdout)
    vs = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    assert (vs["width"], vs["height"]) == (270, 480)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert float(info["format"]["duration"]) == pytest.approx(20.0, abs=0.15)
    assert c.get(f"/api/uretimler/{first['id']}/kucuk-resim").status_code == 200

    # İkinci video (aynı fikir) iptal edilir; üçüncüsü üretilir
    assert c.post(f"/api/uretimler/{second['id']}/iptal").json()["durum"] == "iptal"
    while worker.run_one():
        pass
    assert c.get(f"/api/uretimler/{second['id']}").json()["durum"] == "iptal"
    t = c.get(f"/api/uretimler/{third['id']}").json()
    assert t["durum"] == "hazir" and {g["id"] for g in t["goruntuler"]} == {300}

    # Görüntü hiç değişmesin: tek görüntü, kısa olduğu için fark edilmeyen döngü
    c.patch(f"/api/sarki-videolari/{vid}", json={"secili": [2], "ayarlar": {"gecis": "yok", "renk_havasi": "Siyah-beyaz"}})
    r = c.post(f"/api/sarki-videolari/{vid}/uret", json={}).json()
    assert r["parti_id"] and r["toplam"] == 1
    worker.run_one()
    one = c.get(f"/api/uretimler/{r['uretimler'][0]}").json()
    # Bu fikir için başka görüntü yok: aynı görüntüyü kullanan #3'e çok benzer → kalite kontrol bir kez yeniden üretir
    codes = lambda x: {p["kod"] for p in (x["kalite"] or {}).get("sorunlar", [])}  # noqa: E731
    assert one["durum"] == "sirada" and one["yeniden_uretim"] == 1 and "cok_benzer" in codes(one), codes(one)
    assert "soz_yarida" in codes(one)   # uyarı: kesit bir söz satırının ortasından başlıyor
    worker.run_one()
    one = c.get(f"/api/uretimler/{one['id']}").json()
    assert one["durum"] == "elendi" and len(one["kalite"]["gecmis"]) == 2 and not one["kalite"]["gecti"]
    assert one["id"] in [x["id"] for x in c.get("/api/uretimler?durum=elendi").json()["ogeler"]]
    assert c.post(f"/api/uretimler/{one['id']}/karar", json={"karar": "onayla"}).status_code == 409
    assert c.post(f"/api/uretimler/{one['id']}/onaya-gonder").json()["durum"] == "hazir"
    one = c.get(f"/api/uretimler/{one['id']}").json()
    assert one["durum"] == "hazir" and one["bilgi"]["plan_sayisi"] == 1 and one["bilgi"]["dongu"] is True
    assert one["bilgi"]["renk"] == "Siyah-beyaz" and one["ayarlar"]["gecis"] == "yok"
    f.write_bytes(c.get(f"/api/uretimler/{one['id']}/video").content)
    dur = float(json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", str(f)],
                                          capture_output=True, text=True, check=True).stdout)["format"]["duration"])
    assert dur == pytest.approx(20.0, abs=0.15)

    # Onay Merkezi kararları
    assert c.post(f"/api/uretimler/{first['id']}/karar", json={"karar": "onayla", "not": "Güzel"}).json()["durum"] == "onaylandi"
    lst = c.get("/api/uretimler?durum=onaylandi").json()
    assert lst["ogeler"][0]["id"] == first["id"] and lst["ogeler"][0]["karar_veren"] == "Menajer Şule"
    assert lst["sayilar"]["onaylandi"] == 1 and lst["sayilar"]["iptal"] == 1
    assert c.post(f"/api/uretimler/{third['id']}/karar", json={"karar": "reddet"}).json()["durum"] == "reddedildi"
    assert c.get(f"/api/uretimler/{first['id']}/video?indir=true").headers["content-disposition"].startswith("attachment")
    assert c.post(f"/api/uretimler/{second['id']}/karar", json={"karar": "onayla"}).status_code == 409

    # Onaylanan fikir sonraki fikir isteğinde zevk örneği olarak gider
    c.post(f"/api/sarki-videolari/{vid}/fikir", json={})
    worker.run_one()
    assert "Güzel" in fake_ideas.calls[-1][3] and "onayladığı" in fake_ideas.calls[-1][3]

    # Aynı fikirden yeni varyasyon (reddedilen videodan) ve iptal edilenin tekrar denenmesi
    nv = c.post(f"/api/uretimler/{third['id']}/tekrar").json()["uretim_id"]
    assert nv != third["id"]
    assert c.post(f"/api/uretimler/{second['id']}/tekrar").json()["uretim_id"] == second["id"]
    assert c.get(f"/api/uretimler/{second['id']}").json()["durum"] == "sirada"
    assert c.post(f"/api/uretimler/{second['id']}/tekrar").status_code == 409

    # Proje listesi sayıları; taslak silinince videolar Onay Merkezi'nde kalır
    row = [x for x in c.get("/api/sarki-videolari").json()["ogeler"] if x["id"] == vid][0]
    assert row["uretim_sayisi"] == 5 and row["onay_bekleyen"] == 1
    assert c.delete(f"/api/sarki-videolari/{vid}").json()["silindi"]
    assert c.get(f"/api/uretimler/{first['id']}").json()["proje_id"] is None
    assert c.get(f"/api/uretimler/{first['id']}/video").status_code == 200


def test_privacy_and_budget_block_claude(c, wav, monkeypatch):  # noqa: F811
    sid = upload(c, wav).json()["hedef_id"]
    worker.run_one()
    use_claude()
    vid = c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 0, "bitis": 20}).json()["id"]
    called = []
    monkeypatch.setattr(concepts, "call_claude", lambda *a, **k: called.append(a))

    # Bütçe dolu: Claude çağrılmaz, iş açıklamayla biter
    with session_scope() as s:
        s.execute(text("UPDATE app_settings SET value='0' WHERE key='butce.gunluk_limit_usd'"))
    c.post(f"/api/sarki-videolari/{vid}/fikir", json={})
    worker.run_one()
    v = c.get(f"/api/sarki-videolari/{vid}").json()
    assert not called and "bütçe" in (v["fikir_isi"]["hata"] or "").lower() and v["durum"] == "taslak"

    # Yayınlanmamış şarkı: dış servise hiçbir şey gitmez
    assert c.put(f"/api/sarkilar/{sid}", json={"yayinlanmamis": True}).status_code == 200
    r = c.post(f"/api/sarki-videolari/{vid}/fikir", json={})
    assert r.status_code == 409 and not called
    assert c.get(f"/api/sarkilar/{sid}/video-kesitleri").json()["dis_servis_izni"] is False


def test_style_preview_and_options(c):  # noqa: F811
    opts = c.get("/api/soz-stilleri/secenekler").json()
    assert "Anton" in opts["yazi_tipleri"] and "karaoke" in opts["animasyonlar"]
    r = c.post("/api/soz-stilleri/onizleme", json={"params": {"yazi_tipi": "Anton", "buyuk_harf": True}, "kanca": "POV: gece"})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content[:2] == b"\xff\xd8"


def test_viral_radar(c, monkeypatch):  # noqa: F811
    use_claude()
    fm = c.get("/api/viral-formatlar").json()
    assert len(fm) == 8 and all(f["kaynak"] == "hazir" for f in fm)
    r = c.post("/api/viral-formatlar", json={"ad": "Benim formatım", "kanca": "Soru ile başla"})
    assert r.status_code == 200 and r.json()["durum"] == "hazir"
    assert c.post("/api/viral-formatlar", json={"claude": True, "not": "kısa"}).status_code == 422

    monkeypatch.setattr(concepts, "call_claude", lambda *a, **k: (concepts.FormatExtract(
        ad="Ters köşe", kanca="Beklenmedik ilk cümle", gorsel_dil="Hızlı kesme", neden_tutuyor="Merak", aciklama="Kısa"),
        500, 200, "claude-opus-5-5"))
    f = c.post("/api/viral-formatlar", json={"claude": True, "baglanti": "https://www.tiktok.com/@x/video/1",
                                             "not": "Adam yürüyor, ekranda ters köşe bir cümle çıkıyor, sonra şarkı giriyor"}).json()
    assert f["durum"] == "hazirlaniyor"
    worker.run_one()
    got = [x for x in c.get("/api/viral-formatlar").json() if x["id"] == f["id"]][0]
    assert got["ad"] == "Ters köşe" and got["kaynak"] == "yz" and got["durum"] == "hazir"
    c.patch(f"/api/viral-formatlar/{f['id']}", json={"aktif": False})
    assert [x for x in c.get("/api/viral-formatlar").json() if x["id"] == f["id"]][0]["aktif"] is False


def test_new_presets_reach_existing_installs(c):  # noqa: F811
    with session_scope() as s:
        # Eski kurulumu taklit et: yalnızca ilk 4 ön ayar ve sürüm işareti yok
        for p in s.scalars(select(StylePreset).order_by(StylePreset.id)).all()[4:]:
            s.delete(p)
        s.delete(s.get(SystemSecret, "stil_tohum_surumu"))
        kept = s.get(StylePreset, s.scalar(select(StylePreset.id).order_by(StylePreset.id)))
        kept_id = kept.id
        kept.params = {**kept.params, "renk": "#123456"}
    with session_scope() as s:
        settings_store.seed_defaults(s)
    with session_scope() as s:
        names = [p.name for p in s.scalars(select(StylePreset))]
        assert len(names) == 32 and "Poster (Bebas)" in names and "Gece mavisi" in names and "Işık sızması" in names and "Sola kayma" in names
        assert s.get(StylePreset, kept_id).params["renk"] == "#123456"  # kullanıcı değişikliği korunur
        # Kullanıcı bir stili silerse geri gelmez
        s.delete(s.scalar(select(StylePreset).where(StylePreset.name == "Daktilo")))
    with session_scope() as s:
        settings_store.seed_defaults(s)
        assert s.scalar(select(StylePreset).where(StylePreset.name == "Daktilo")) is None
        assert s.scalar(select(ViralFormat.id).limit(1)) is not None


# ---------- yerel (ücretsiz) yapay zekâ: Ollama taklidi ----------

class OllamaResp:
    def __init__(self, status, lines=None, data=None):
        self.status_code, self._lines, self._data = status, lines or [], data
        self.text = "" if status == 200 else json.dumps(data or {})

    def json(self):
        return self._data

    def iter_lines(self):
        for ln in self._lines:
            yield json.dumps(ln).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOllama:
    """Ollama'nın HTTP arayüzünü taklit eder: model listesi, model indirme (akış), sohbet (akış)."""

    def __init__(self, answer: str, installed=(), reject_think=False):
        self.answer, self.installed, self.reject_think = answer, set(installed), reject_think
        self.posts = []

    def __call__(self):  # requests.Session() yerine
        return self

    def get(self, url, **kw):
        return OllamaResp(200, data={"models": [{"name": m, "model": m} for m in self.installed]})

    def post(self, url, json=None, **kw):
        self.posts.append((url.rsplit("/", 1)[-1], json))
        if url.endswith("/api/pull"):
            self.installed.add(json["model"])
            return OllamaResp(200, [{"status": "pulling", "total": 100, "completed": 50},
                                    {"status": "pulling", "total": 100, "completed": 100}, {"status": "success"}])
        if self.reject_think and "think" in json:
            return OllamaResp(400, data={"error": "model does not support thinking"})
        half = len(self.answer) // 2
        return OllamaResp(200, [{"message": {"content": self.answer[:half]}, "done": False},
                                {"message": {"content": self.answer[half:]}, "done": False},
                                {"message": {"content": ""}, "done": True, "prompt_eval_count": 900, "eval_count": 400}])


def test_inline_schema_has_no_refs():
    sch = local_llm.inline_schema(concepts.IdeaSet.model_json_schema())
    assert "$ref" not in json.dumps(sch) and "$defs" not in sch
    assert sch["properties"]["fikirler"]["items"]["properties"]["kanca_yazisi"]["type"] == "string"


def test_local_ideas_are_free_private_and_pull_model(c, wav, monkeypatch):  # noqa: F811
    """Yerel sağlayıcı (Ayarlar'dan seçilir): ücret yok, bütçe dolu olsa da çalışır, yayınlanmamış şarkıda da çalışır (veri dışarı çıkmaz).
    Kesit seçilip taslak açılınca fikirler kendiliğinden istenir."""
    sid = upload(c, wav).json()["hedef_id"]
    worker.run_one()
    c.put(f"/api/sarkilar/{sid}", json={"yayinlanmamis": True})
    with session_scope() as s:
        s.execute(text("UPDATE app_settings SET value='0' WHERE key='butce.gunluk_limit_usd'"))
        s.execute(text("""UPDATE app_settings SET value='"yerel"' WHERE key='yapay_zeka.fikir_saglayici'"""))
    answer = json.dumps({"mesaj": "İki fikir hazırladım.", "fikirler": [idea_dict(), idea_dict(baslik="POV", gecis_olcu=0)]},
                        ensure_ascii=False)
    fake = FakeOllama(answer, reject_think=True)
    monkeypatch.setattr(local_llm.requests, "Session", fake)
    monkeypatch.setattr(concepts, "call_claude", lambda *a, **k: pytest.fail("Claude çağrılmamalı"))
    v = c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 0, "bitis": 20, "icerik_turu": "ai_uretim"}).json()
    vid = v["id"]
    assert v["durum"] == "fikir_hazirlaniyor" and v["fikir_isi"]["durum"] == "queued"   # otomatik istendi
    assert v["fikir_saglayici"] == {"tur": "yerel", "model": "qwen3:8b"}
    assert v["ayarlar"]["yazi_kullanimi"] == "kanca" and v["ayarlar"]["kanca_tum_video"] is True
    assert c.post(f"/api/sarki-videolari/{vid}/fikir", json={"mesaj": "x"}).status_code == 409
    assert worker.run_one() is True
    v = c.get(f"/api/sarki-videolari/{vid}").json()
    assert v["durum"] == "fikir_hazir", v
    assert v["fikirler"][0]["kanca_yazisi"] == "Gece 3'te bunu dinleyen?" and v["fikirler"][0]["stil_adi"] == "Daktilo"
    assert v["fikirler"][1]["gecis_olcu"] == 0
    assert v["sohbet"][-1] == {**v["sohbet"][-1], "rol": "yerel", "metin": "İki fikir hazırladım."}
    kinds = [k for k, _ in fake.posts]
    assert kinds[0] == "pull" and kinds.count("chat") == 2  # model indirildi; "think" reddedilince onsuz tekrar
    chat_body = [b for k, b in fake.posts if k == "chat"][-1]
    assert chat_body["model"] == "qwen3:8b" and "VIRAL CONCEPT VIDEO" in chat_body["messages"][1]["content"]
    assert chat_body["format"]["type"] == "object" and "sahneler" in chat_body["format"]["properties"]["fikirler"]["items"]["required"]
    with session_scope() as s:
        assert s.scalars(select(CostEntry)).all() == []  # ücret yok

    # Yazısız video: kanca boşaltılır, yapay zekâya da söylenir. İkinci istekte model yeniden indirilmez.
    c.patch(f"/api/sarki-videolari/{vid}", json={"ayarlar": {"yazi_kullanimi": "yok", "gecis": "yok"}})
    fake.posts.clear()
    c.post(f"/api/sarki-videolari/{vid}/fikir", json={"mesaj": "hüzünlü olsun"})
    worker.run_one()
    assert [k for k, _ in fake.posts] == ["chat", "chat"]
    prompt = [b for k, b in fake.posts if k == "chat"][-1]["messages"][1]["content"]
    assert "hüzünlü olsun" in prompt and "No text at all" in prompt and "must NOT change" in prompt
    v = c.get(f"/api/sarki-videolari/{vid}").json()
    assert all(f["kanca_yazisi"] == "" and f["gecis_olcu"] == 0 for f in v["fikirler"])


def test_striking_lines_and_typed_suggestions(c, wav, monkeypatch):  # noqa: F811
    use_local()
    sid = upload(c, wav).json()["hedef_id"]
    worker.run_one()
    assert c.post(f"/api/sarkilar/{sid}/akilda-kalan-sozler").status_code == 409   # senkron söz yok
    c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": LYRICS})
    c.put(f"/api/sarkilar/{sid}/senkron", json=[{"baslangic": 4.0, "bitis": 8.0}, {"baslangic": 8.5, "bitis": 12.0},
                                                {"baslangic": 20.0, "bitis": 25.0}, {"baslangic": 25.5, "bitis": 28.0}])
    monkeypatch.setattr(local_llm.requests, "Session", FakeOllama(json.dumps(
        {"satirlar": [{"no": 3, "neden": "Şehir imgesi"}, {"no": 3, "neden": "tekrar"}, {"no": 99, "neden": "yok"}]}), installed={"qwen3:8b"}))
    assert c.post(f"/api/sarkilar/{sid}/akilda-kalan-sozler").status_code == 200
    assert c.get(f"/api/sarkilar/{sid}/video-kesitleri").json()["carpici_hazirlaniyor"] is True
    assert worker.run_one() is True
    sug = c.get(f"/api/sarkilar/{sid}/video-kesitleri").json()
    assert [x["metin"] for x in sug["carpici"]] == ["Gel bana İstanbul'un ışıkları altında"] and not sug["carpici_hazirlaniyor"]
    kinds = {o["tur"] for o in sug["oneriler"]}
    assert "en_iyi" in kinds and all(o["tur_adi"] for o in sug["oneriler"])


def test_typed_suggestions_pure():
    lines = [line("bir iki üç", 5, 9), line("dört beş altı", 10, 14), line("yedi sekiz", 30, 34),
             line("dokuz on", 35, 40), line("on bir on iki", 41, 47), line("on üç", 48, 52), line("son", 70, 72),
             line("köprü satırı", 90, 95)]
    sections = [{"tur": "giris", "baslangic": 0, "bitis": 5}, {"tur": "kita", "baslangic": 5, "bitis": 29.5},
                {"tur": "nakarat", "baslangic": 29.5, "bitis": 53}, {"tur": "kita", "baslangic": 53, "bitis": 85},
                {"tur": "kopru", "baslangic": 85, "bitis": 100}, {"tur": "nakarat", "baslangic": 100, "bitis": 124}]
    energy = [0.3] * 29 + [0.9] * 24 + [0.4] * 32 + [0.5] * 15 + [0.9] * 24 + [0.3] * 6
    out = segment.typed(130, lines, sections, energy, 15, 20, 25, 40, striking=[lines[6]])
    by = {o["tur"]: o for o in out}
    assert {"en_iyi", "nakarat_oncesi", "kita_basi", "giris", "beat_drop", "kopru", "carpici_soz"} <= set(by), list(by)
    assert by["giris"]["baslangic"] <= 1.5 and by["kopru"]["baslangic"] >= 80
    assert by["carpici_soz"]["baslangic"] <= 70 - segment.PRE_ROLL + 0.01 and by["carpici_soz"]["bitis"] >= 72
    for o in out:   # söz yarıda kesilmez, süre sınırları korunur, tekrar eden öneri yok
        assert 15 <= o["bitis"] - o["baslangic"] <= 40
        for t in (o["baslangic"], o["bitis"]):
            assert not any(ln["baslangic"] + 0.05 < t < ln["bitis"] - 0.05 for ln in lines)
    assert segment.drops([0.2] * 10 + [0.9] * 10) == [10.0]


def test_bar_cuts_loop_and_grade():
    bars = [0.4 + 2 * i for i in range(10)]   # 120 BPM, kesit ölçünün ortasında başlıyor
    assert render.cut_points_bars(bars, 20.0, 0, 0.8, 2.0) == [0.0, 20.0]
    cuts = render.cut_points_bars(bars, 20.0, 2, 0.8, 2.0)
    assert cuts == [0.0, 4.4, 8.4, 12.4, 16.4, 20.0]
    assert render.cut_points_bars([], 16.0, 4, 0.8, 2.0) == [0.0, 8.0, 16.0]
    d, xf, k = render.loop_plan(6.0, 20.0)
    assert k * d - (k - 1) * xf >= 20.0 and 0 < xf <= 1.0
    assert render.loop_plan(30.0, 20.0)[2] == 1
    assert render.grade_filter({"parlaklik": 0, "kontrast": 1, "doygunluk": 1, "sicaklik": 0, "gren": 0, "vinyet": 0}) == ""
    g = render.grade_filter({"doygunluk": 0, "sicaklik": 0.5, "gren": 0.5, "vinyet": 1})
    assert "saturation=0.000" in g and "colorbalance" in g and "noise" in g and "vignette" in g


def test_legacy_videos_move_to_production_items(c, wav):  # noqa: F811
    from app.models import ProductionItem, SongVideo
    from app.startup import migrate_song_videos_v2

    sid = upload(c, wav).json()["hedef_id"]
    worker.run_one()
    with session_scope() as s:
        s.add(SongVideo(song_id=sid, start=0, end=20, status="onaylandi", chat=[], ideas=[{"baslik": "A", "kesme_vurus": 8}],
                        concept={"baslik": "A", "kesme_vurus": 8, "kanca_yazisi": "k"}, output_path="/x/a.mp4", thumb_path="/x/a.jpg",
                        decision_note="iyi", decided_by="Şule"))
        s.add(SongVideo(song_id=sid, start=0, end=20, status="hata", chat=[], ideas=None))
    with session_scope() as s:
        migrate_song_videos_v2(s)
        migrate_song_videos_v2(s)   # ikinci kez çalışması zararsız
    with session_scope() as s:
        items = s.scalars(select(ProductionItem)).all()
        assert len(items) == 1 and items[0].status == "onaylandi" and items[0].decision_note == "iyi" and items[0].idea_index == 0
        vs = s.scalars(select(SongVideo).order_by(SongVideo.id)).all()
        assert [v.status for v in vs] == ["fikir_hazir", "taslak"] and vs[0].selected == [0]
    lst = c.get("/api/uretimler?durum=onaylandi").json()["ogeler"]
    assert lst[0]["fikir"]["gecis_olcu"] == 2 and lst[0]["fikir"]["kanca_yazisi"] == "k"


def test_local_bad_answer_is_reported(c, wav, monkeypatch):  # noqa: F811
    use_local()
    sid = upload(c, wav).json()["hedef_id"]
    worker.run_one()
    monkeypatch.setattr(local_llm.requests, "Session", FakeOllama("bu json değil", installed={"qwen3:8b"}))
    vid = c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 0, "bitis": 20}).json()["id"]   # otomatik istenir
    while worker.run_one():
        pass
    v = c.get(f"/api/sarki-videolari/{vid}").json()
    assert v["fikir_isi"]["durum"] == "failed" and "geçerli bir yanıt" in v["fikir_isi"]["hata"]
    assert v["durum"] == "taslak"
