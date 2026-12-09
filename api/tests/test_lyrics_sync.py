"""Söz senkronu: eşleştirme mantığı, elle senkron ve otomatik senkron işinin akışı.

Not: Konuşma tanıma modelinin kendisi bu testlerde çalıştırılmaz (geliştirme ortamı modeli indiremiyor).
İş akışı testinde tanıma çıktısı, gerçek tanımanın tipik hatalarını içeren elle yazılmış bir listeyle değiştirilir.
Gerçek modelle deneme sunucuda, gerçek şarkıyla yapılacak.
"""

import pytest

from app.db import session_scope
from app.jobs import worker
from app.lyrics import sync_job
from app.lyrics.align import RecWord, align, manual_lines, normalize, parse_lines
from app.models import Song
from tests.test_music import c, upload, wav  # noqa: F401  (fixture'lar)

LYRICS = """[Kıta 1]
Gece yarısı sokaklar ıssız
Kalbim seni arıyor hâlâ

[Nakarat]
Gel bana İstanbul'un ışıkları altında
Gel bana

[Nakarat]
Gel bana İstanbul'un ışıkları altında
Gel bana
"""


def words_at(text: str, t0: float, step: float = 0.5) -> list[RecWord]:
    out, t = [], t0
    for w in text.split():
        out.append(RecWord(w, t, t + step * 0.8))
        t += step
    return out


def test_normalize_and_parse():
    assert normalize("İstanbul'un") == "istanbulun"
    assert normalize("IŞIK,") == "isik"
    assert normalize("hâlâ") == normalize("hala")
    lines = parse_lines(LYRICS)
    assert lines[0] == "Gece yarısı sokaklar ıssız"
    assert len(lines) == 6 and not any(x.startswith("[") for x in lines)


def test_align_with_typical_recognition_errors():
    # Tanıma: yazım hataları, atlanmış kelime, uydurulmuş kelimeler, ara müzik boşluğu.
    rec = (words_at("gece yarisi sokaklar issiz", 10.0)
           + words_at("kalbim seni ariyor", 13.0)            # "hâlâ" atlandı
           + words_at("yeah yeah", 16.0)                     # uydurma kelimeler
           + words_at("gel bana istanbulun isiklari altinda gel bana", 30.0)
           + words_at("gel bana istanbul un ışıkları altında gel bana", 60.0))
    res = align(LYRICS, rec, duration=90.0)
    lines = res["satirlar"]
    assert [x["metin"] for x in lines] == parse_lines(LYRICS)  # ekranda her zaman RESMİ sözler
    assert lines[0]["baslangic"] == pytest.approx(10.0)
    assert lines[1]["baslangic"] == pytest.approx(13.0)
    # Atlanan "hâlâ" komşu kelimeden sonra, kesin değil olarak yerleşir.
    hala = lines[1]["kelimeler"][-1]
    assert hala["k"] == "hâlâ" and not hala["kesin"] and 14.0 <= hala["b"] < 16.0
    # Tekrarlanan nakaratlar doğru tekrara eşleşir.
    assert lines[2]["baslangic"] == pytest.approx(30.0)
    assert lines[4]["baslangic"] == pytest.approx(60.0)
    assert lines[5]["baslangic"] == pytest.approx(60.0 + 0.5 * 6)  # "istanbul un" iki kelime tanındı
    assert res["eslesme_orani"] > 0.85
    # Zamanlar hep ileri gider.
    flat = [w for x in lines for w in x["kelimeler"]]
    assert all(a["b"] <= b["b"] and a["b"] < a["s"] for a, b in zip(flat, flat[1:]))


def test_align_missing_line_before_long_gap_hugs_next_anchor():
    # İkinci nakaratın ilk satırı tanınamadı; arada 25 sn müzik var.
    rec = words_at("gece yarisi sokaklar issiz kalbim seni ariyor hala", 10.0) + words_at("gel bana", 64.0)
    text = "Gece yarısı sokaklar ıssız\nKalbim seni arıyor hâlâ\nGel bana İstanbul'un ışıkları altında\nGel bana"
    lines = align(text, rec, duration=90.0)["satirlar"]
    assert lines[2]["baslangic"] > 55.0  # müzik boşluğunun başına değil, bir sonraki satırın hemen önüne
    assert lines[3]["baslangic"] == pytest.approx(64.0)


def test_align_nothing_recognized_is_honest():
    res = align("bir iki\nüç dört", [], duration=20.0)
    assert res["eslesme_orani"] == 0 and res["uyarilar"]
    assert all(not w["kesin"] for x in res["satirlar"] for w in x["kelimeler"])


def test_manual_lines_validation():
    text = "bir iki üç\ndört beş"
    lines = manual_lines(text, [1.0, 5.0], [None, None], 10.0)
    assert lines[0]["baslangic"] == 1.0 and lines[0]["bitis"] <= 5.0
    assert lines[1]["kelimeler"][0]["b"] == 5.0
    with pytest.raises(ValueError):
        manual_lines(text, [6.0, 5.0], [None, None], 10.0)
    with pytest.raises(ValueError):
        manual_lines(text, [1.0], [None], 10.0)
    assert manual_lines(text, [1.0, 5.0], [6.0, None], 10.0)[0]["bitis"] == 5.0  # sonraki satıra kısaltılır
    with pytest.raises(ValueError):
        manual_lines(text, [1.0, 5.0], [0.5, None], 10.0)
    # Değişmeyen satır, otomatik bulunmuş kelime zamanlarını korur.
    prev = align(text, words_at("bir iki üç", 1.0) + words_at("dört beş", 5.0), 10.0)["satirlar"]
    kept = manual_lines(text, [prev[0]["baslangic"], 5.5], [prev[0]["bitis"], None], 10.0, prev)
    assert kept[0] == prev[0] and kept[0]["kelimeler"][0]["kesin"]
    assert kept[1]["baslangic"] == 5.5 and not kept[1]["kelimeler"][0]["kesin"]


def _ready_song(c, wav):  # noqa: F811
    sid = upload(c, wav).json()["hedef_id"]
    assert worker.run_one() is True
    return sid


def test_sync_flow_manual_and_auto(c, wav, monkeypatch):  # noqa: F811
    sid = _ready_song(c, wav)
    # Söz yokken otomatik senkron başlamaz.
    assert c.post(f"/api/sarkilar/{sid}/senkron/otomatik").status_code == 400
    c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": LYRICS})
    st = c.get(f"/api/sarkilar/{sid}/senkron").json()
    assert st["satir_sayisi"] == 6 and st["satirlar"] == [] and st["kaynak"] is None

    # Otomatik senkron: tanıma çıktısı yerine test listesi.
    calls = {}

    def fake(audio, cfg, prompt, duration, ctx):
        calls["prompt"], calls["model"] = prompt, cfg["model"]
        ctx.progress(50, "test")
        return (words_at("gece yarisi sokaklar issiz kalbim seni ariyor hala", 8.0)
                + words_at("gel bana istanbulun isiklari altinda gel bana", 30.0)
                + words_at("gel bana istanbulun isiklari altinda gel bana", 50.0)), "test-modeli", None

    monkeypatch.setattr(sync_job, "_transcribe", fake)
    r = c.post(f"/api/sarkilar/{sid}/senkron/otomatik")
    assert r.status_code == 200
    assert c.post(f"/api/sarkilar/{sid}/senkron/otomatik").status_code == 409  # zaten sırada
    assert worker.run_one() is True
    st = c.get(f"/api/sarkilar/{sid}/senkron").json()
    assert st["is"]["durum"] == "succeeded", st["is"]
    assert calls["model"] == "small" and "Gece yarısı" in calls["prompt"]
    assert st["kaynak"] == "yz" and st["guncel"] and st["eslesme_orani"] == 1.0
    assert st["satirlar"][2]["baslangic"] == pytest.approx(30.0)
    # Şarkı analizi durumu senkron işinden etkilenmez.
    assert c.get(f"/api/sarkilar/{sid}").json()["is"]["durum"] == "succeeded"

    # Elle düzeltme; ardından yeni otomatik senkron elle düzeltmeyi EZMEZ.
    body = [{"baslangic": x["baslangic"], "bitis": x["bitis"]} for x in st["satirlar"]]
    body[2] = {"baslangic": 29.5}
    r = c.put(f"/api/sarkilar/{sid}/senkron", json=body)
    assert r.status_code == 200, r.text
    after = c.get(f"/api/sarkilar/{sid}/senkron").json()["satirlar"]
    assert after[0] == st["satirlar"][0] and after[2]["baslangic"] == 29.5
    c.post(f"/api/sarkilar/{sid}/senkron/otomatik")
    assert worker.run_one() is True
    st = c.get(f"/api/sarkilar/{sid}/senkron").json()
    assert st["kaynak"] == "elle" and st["satirlar"][2]["baslangic"] == 29.5 and st["yz_var"]
    assert st["is"]["sonuc"]["elle_duzeltme_korundu"] is True
    # Tahmine dön.
    assert c.post(f"/api/sarkilar/{sid}/senkron/yz-ye-don").status_code == 200
    st = c.get(f"/api/sarkilar/{sid}/senkron").json()
    assert st["kaynak"] == "yz" and st["satirlar"][2]["baslangic"] == pytest.approx(30.0)

    # Geçersiz elle senkron reddedilir.
    assert c.put(f"/api/sarkilar/{sid}/senkron", json=[{"baslangic": 1}]).status_code == 422
    # Sözler değişince senkron "eski" görünür.
    c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": LYRICS + "\nYeni satır"})
    st = c.get(f"/api/sarkilar/{sid}/senkron").json()
    assert st["guncel"] is False and st["yz_var"] is False and st["satir_sayisi"] == 7


def test_sync_model_failure_is_reported(c, wav, monkeypatch):  # noqa: F811
    sid = _ready_song(c, wav)
    c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": "bir iki"})

    def broken(*a, **k):
        raise RuntimeError("Konuşma tanıma modeli yüklenemedi/indirilemedi (small): ağ yok")

    monkeypatch.setattr(sync_job, "_transcribe", broken)
    c.post(f"/api/sarkilar/{sid}/senkron/otomatik")
    for _ in range(3):
        worker.run_one()
    st = c.get(f"/api/sarkilar/{sid}/senkron").json()
    assert st["is"]["durum"] == "failed" and "indirilemedi" in st["is"]["hata"]
    assert st["satirlar"] == []
    with session_scope() as s:
        assert s.get(Song, sid).status == "hazir"  # şarkının kendisi bozulmaz


def test_second_pass_fixes_weak_lines_and_list_status(c, wav, monkeypatch):  # noqa: F811
    """İlk dinlemede ikinci nakarat kaçırılır → o satırlar şüpheli; bölüm yeniden dinlenip düzeltilir. Listede renkli durum."""
    sid = _ready_song(c, wav)
    assert c.get("/api/sarkilar").json()[0]["soz"]["durum"] == "yok"
    c.put(f"/api/sarkilar/{sid}/sozler", json={"metin": LYRICS})
    assert c.get("/api/sarkilar").json()[0]["soz"]["durum"] == "senkron_yok"

    def first(audio, cfg, prompt, duration, ctx):   # 2. nakarat hiç duyulmadı
        return (words_at("gece yarisi sokaklar issiz kalbim seni ariyor hala", 8.0)
                + words_at("gel bana istanbulun isiklari altinda gel bana", 30.0)), "test-modeli", None
    windows = []

    def window(model, audio, a, b, hint, cfg):
        windows.append((round(a, 1), round(b, 1), hint))
        return words_at("gel bana istanbulun isiklari altinda gel bana", 50.0) if a <= 50 <= b else []
    monkeypatch.setattr(sync_job, "_transcribe", first)
    monkeypatch.setattr(sync_job, "_transcribe_window", window)
    c.post(f"/api/sarkilar/{sid}/senkron/otomatik")
    assert worker.run_one() is True
    st = c.get(f"/api/sarkilar/{sid}/senkron").json()
    res = st["is"]["sonuc"]
    assert windows and "Gel bana" in windows[0][2]
    assert res["ilk_eslesme_orani"] < 1.0 and res["eslesme_orani"] == 1.0 and res["duzelen_satir"] == 2, res
    assert res["kontrol_edilecek_satirlar"] == [] and st["satirlar"][4]["baslangic"] == pytest.approx(50.0)
    assert st["durum"]["durum"] == "hazir" and c.get("/api/sarkilar").json()[0]["soz"]["durum"] == "hazir"

    # Yeniden dinleme de bulamazsa: ilk sonuç kalır, şüpheli satırlar işaretlenir (tekrarlanan nakaratta hangisinin duyulduğu belirsiz).
    monkeypatch.setattr(sync_job, "_transcribe_window", lambda *a, **k: [])
    c.post(f"/api/sarkilar/{sid}/senkron/otomatik")
    assert worker.run_one() is True
    st = c.get(f"/api/sarkilar/{sid}/senkron").json()
    assert st["is"]["sonuc"]["kontrol_edilecek_satirlar"] == [3, 4]
    assert st["durum"]["durum"] == "kontrol" and st["durum"]["kontrol"] == [3, 4]
    assert "2 satıra" in c.get("/api/sarkilar").json()[0]["soz"]["yazi"]
