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


def use_claude():
    with session_scope() as s:
        s.execute(text("""UPDATE app_settings SET value='"claude"' WHERE key='yapay_zeka.fikir_saglayici'"""))


def fake_ideas(*a, **k):
    calls = fake_ideas.calls
    calls.append(a)
    ideas = [concepts.Idea(baslik=f"Fikir {i}", format_adi="Gece sürüşü", kanca_yazisi="Bu şarkıyı gece dinle",
                           neden_tutar="Gece hissi", gorsel_tarif="Yağmurlu cam", arama_kelimeleri=["rain window", "city night"],
                           kesme_vurus=3, stil_adi="Kalın sarı vurgu" if i == 0 else "Olmayan stil") for i in range(3)]
    return concepts.IdeaSet(mesaj="Üç fikir hazırladım.", fikirler=ideas), 3000, 800, "claude-opus-5-5"


fake_ideas.calls = []


def test_song_video_full_flow(small, wav, tmp_path, monkeypatch):  # noqa: F811
    c = small
    sid = upload(c, wav).json()["hedef_id"]
    assert worker.run_one() is True
    c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": LYRICS})
    r = c.put(f"/api/sarkilar/{sid}/senkron", json=[{"baslangic": 4.0, "bitis": 8.0}, {"baslangic": 8.5, "bitis": 12.0},
                                                     {"baslangic": 20.0, "bitis": 25.0}, {"baslangic": 25.5, "bitis": 28.0}])
    assert r.status_code == 200, r.text

    sug = c.get(f"/api/sarkilar/{sid}/video-kesitleri").json()
    assert sug["senkron_var"] and sug["oneriler"] and sug["dis_servis_izni"]
    o = sug["oneriler"][0]
    assert 15 <= o["bitis"] - o["baslangic"] <= 40 and o["sozler"]

    assert c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 0, "bitis": 10}).status_code == 422  # <15 sn
    v = c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 3.6, "bitis": 23.6}).json()
    vid = v["id"]
    assert v["durum"] == "taslak"

    # Claude fikirleri (taklit) — ücret kaydı ve bütçe
    use_claude()
    fake_ideas.calls.clear()
    monkeypatch.setattr(concepts, "call_claude", fake_ideas)
    assert c.post(f"/api/sarki-videolari/{vid}/fikir", json={"mesaj": ""}).status_code == 200
    assert c.post(f"/api/sarki-videolari/{vid}/fikir", json={}).status_code == 409  # zaten düşünüyor
    assert worker.run_one() is True
    v = c.get(f"/api/sarki-videolari/{vid}").json()
    assert v["durum"] == "fikir_hazir" and len(v["fikirler"]) == 3, v
    assert v["fikirler"][0]["kesme_vurus"] in (2, 4) and v["fikirler"][1]["stil_adi"] == "Sade"  # bilinmeyen stil düzeltildi
    assert v["sohbet"][-1]["rol"] == "claude" and v["fikir_saglayici"]["tur"] == "claude"
    model, effort, system, user, schema = fake_ideas.calls[0]
    assert model == "claude-opus-5-5" and "Gel bana" in user or "Kalbim" in user
    assert "Kalın sarı vurgu" in user and "Gece sürüşü" in user  # stil ve format listesi gönderildi
    with session_scope() as s:
        cost = s.scalars(select(CostEntry)).all()
        assert len(cost) == 1 and float(cost[0].amount_usd) == pytest.approx(3000 / 1e6 * 4 + 800 / 1e6 * 20)

    # Yorumla düzeltme isteği konuşmaya eklenir
    c.post(f"/api/sarki-videolari/{vid}/fikir", json={"mesaj": "Daha karanlık olsun"})
    worker.run_one()
    assert "Daha karanlık olsun" in fake_ideas.calls[-1][3]

    # Fikir seç + elle düzelt
    v = c.post(f"/api/sarki-videolari/{vid}/fikir-sec", json={"sira": 0}).json()
    assert v["konsept"]["baslik"] == "Fikir 0" and v["stil_id"]
    konsept = {**v["konsept"], "kanca_yazisi": "Gece 3'te bunu dinleyen?"}
    assert c.patch(f"/api/sarki-videolari/{vid}", json={"konsept": konsept}).status_code == 200

    # Üretim (Pixabay taklit: yerel yapay videolar)
    stock = [make_stock(tmp_path / f"s{i}.mp4", col, w=w, h=h) for i, (col, w, h) in
             enumerate([("red", 360, 640), ("blue", 640, 360), ("green", 360, 640)])]
    searched = []

    def fake_search(q, **kw):
        searched.append((q, kw["allow_people"]))
        base = 100 if "rain" in q else 200
        return [{"id": base + i, "sayfa": f"https://pixabay.com/v/{base + i}", "etiketler": [], "sure": 6.0, "kullanici": "u",
                 "url": "x", "genislik": 360, "yukseklik": 640, "kucuk_resim": "", "dikey": True, "begeni": 0, "_yol": str(stock[i])}
                for i in range(2 if base == 100 else 1)]

    monkeypatch.setattr(pixabay, "search", fake_search)
    monkeypatch.setattr(pixabay, "download", lambda item, session=None: __import__("pathlib").Path(item["_yol"]))
    assert c.post(f"/api/sarki-videolari/{vid}/uret", json={}).status_code == 200
    assert worker.run_one() is True
    v = c.get(f"/api/sarki-videolari/{vid}").json()
    assert v["durum"] == "hazir", v
    assert v["uretim_isi"]["durum"] == "succeeded"
    assert {g["id"] for g in v["goruntuler"]} == {100, 101, 200} and all(g["kaynak"] == "Pixabay" for g in v["goruntuler"])
    assert v["bilgi"]["stil"] == "Kalın sarı vurgu" and v["bilgi"]["soz_satiri"] >= 2 and v["bilgi"]["plan_sayisi"] >= 3

    mp4 = c.get(f"/api/sarki-videolari/{vid}/video")
    assert mp4.status_code == 200
    f = tmp_path / "out.mp4"
    f.write_bytes(mp4.content)
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(f)],
                                     capture_output=True, text=True, check=True).stdout)
    vs = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    assert (vs["width"], vs["height"]) == (270, 480)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert float(info["format"]["duration"]) == pytest.approx(20.0, abs=0.15)
    assert c.get(f"/api/sarki-videolari/{vid}/kucuk-resim").status_code == 200

    # Onay Merkezi kararları
    assert c.post(f"/api/sarki-videolari/{vid}/karar", json={"karar": "onayla", "not": "Güzel"}).json()["durum"] == "onaylandi"
    lst = c.get("/api/sarki-videolari?durum=onaylandi").json()
    assert lst["ogeler"][0]["id"] == vid and lst["ogeler"][0]["karar_veren"] == "Menajer Şule"
    assert c.post(f"/api/sarki-videolari/{vid}/karar", json={"karar": "geri_al"}).json()["durum"] == "hazir"
    assert c.get(f"/api/sarki-videolari/{vid}/video?indir=true").headers["content-disposition"].startswith("attachment")

    # "Görüntüleri değiştir": önceki videolar kullanılmaz
    searched.clear()
    c.post(f"/api/sarki-videolari/{vid}/uret", json={"yeni_goruntu": True})
    worker.run_one()
    v = c.get(f"/api/sarki-videolari/{vid}").json()
    assert v["durum"] == "hata" or v["uretim_isi"]["durum"] in ("failed", "queued")  # hepsi kullanılmıştı → uygun görüntü yok
    assert "uygun telifsiz video bulunamadı" in (v["uretim_isi"]["hata"] or "")

    assert c.delete(f"/api/sarki-videolari/{vid}").json()["silindi"]


def test_privacy_and_budget_block_claude(c, wav, monkeypatch):  # noqa: F811
    sid = upload(c, wav).json()["hedef_id"]
    worker.run_one()
    vid = c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 0, "bitis": 20}).json()["id"]
    use_claude()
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
        assert len(names) == 12 and "Poster (Bebas)" in names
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
    """Varsayılan sağlayıcı yerel: ücret yok, bütçe dolu olsa da çalışır, yayınlanmamış şarkıda da çalışır (veri dışarı çıkmaz)."""
    sid = upload(c, wav).json()["hedef_id"]
    worker.run_one()
    c.put(f"/api/sarkilar/{sid}", json={"yayinlanmamis": True})
    with session_scope() as s:
        s.execute(text("UPDATE app_settings SET value='0' WHERE key='butce.gunluk_limit_usd'"))
    vid = c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 0, "bitis": 20}).json()["id"]
    answer = json.dumps({"mesaj": "İki fikir hazırladım.", "fikirler": [
        {"baslik": "Gece", "format_adi": "Gece sürüşü", "kanca_yazisi": "Gece 3'te bunu dinleyen?", "neden_tutar": "His",
         "gorsel_tarif": "Yağmur", "arama_kelimeleri": ["rain window"], "kesme_vurus": 4, "stil_adi": "Daktilo"}]}, ensure_ascii=False)
    fake = FakeOllama(answer, reject_think=True)
    monkeypatch.setattr(local_llm.requests, "Session", fake)
    monkeypatch.setattr(concepts, "call_claude", lambda *a, **k: pytest.fail("Claude çağrılmamalı"))
    v = c.get(f"/api/sarki-videolari/{vid}").json()
    assert v["fikir_saglayici"] == {"tur": "yerel", "model": "qwen3:8b"}
    assert c.post(f"/api/sarki-videolari/{vid}/fikir", json={"mesaj": "hüzünlü olsun"}).status_code == 200
    assert worker.run_one() is True
    v = c.get(f"/api/sarki-videolari/{vid}").json()
    assert v["durum"] == "fikir_hazir", v
    assert v["fikirler"][0]["kanca_yazisi"] == "Gece 3'te bunu dinleyen?" and v["fikirler"][0]["stil_adi"] == "Daktilo"
    assert v["sohbet"][-1] == {**v["sohbet"][-1], "rol": "yerel", "metin": "İki fikir hazırladım."}
    kinds = [k for k, _ in fake.posts]
    assert kinds[0] == "pull" and kinds.count("chat") == 2  # model indirildi; "think" reddedilince onsuz tekrar
    chat_body = [b for k, b in fake.posts if k == "chat"][-1]
    assert chat_body["model"] == "qwen3:8b" and "hüzünlü olsun" in chat_body["messages"][1]["content"]
    assert chat_body["format"]["type"] == "object"
    with session_scope() as s:
        assert s.scalars(select(CostEntry)).all() == []  # ücret yok

    # İkinci istekte model zaten var: yeniden indirilmez
    fake.posts.clear()
    c.post(f"/api/sarki-videolari/{vid}/fikir", json={})
    worker.run_one()
    assert [k for k, _ in fake.posts] == ["chat", "chat"]


def test_local_bad_answer_is_reported(c, wav, monkeypatch):  # noqa: F811
    sid = upload(c, wav).json()["hedef_id"]
    worker.run_one()
    vid = c.post("/api/sarki-videolari", json={"sarki_id": sid, "baslangic": 0, "bitis": 20}).json()["id"]
    monkeypatch.setattr(local_llm.requests, "Session", FakeOllama("bu json değil", installed={"qwen3:8b"}))
    c.post(f"/api/sarki-videolari/{vid}/fikir", json={})
    while worker.run_one():
        pass
    v = c.get(f"/api/sarki-videolari/{vid}").json()
    assert v["fikir_isi"]["durum"] == "failed" and "geçerli bir yanıt" in v["fikir_isi"]["hata"]
    assert v["durum"] == "taslak"
