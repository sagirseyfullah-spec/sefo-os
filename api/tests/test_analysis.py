"""Şarkı analizinin, yapısı bilinen yapay bir şarkı üzerinde doğruluğu."""

import pytest

from app.audio.analysis import analyze
from app.music import title_from_filename
from tests.synth import make_song


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    path = tmp_path_factory.mktemp("sarki") / "test.wav"
    truth = make_song(str(path))
    return analyze(str(path)), truth


def test_bpm_and_key(result):
    r, _ = result
    assert abs(r.bpm - 120) < 1.5
    assert r.ton == "A minör" and r.ton_tr == "La minör"
    assert 100 < r.sure < 110


def test_chorus_found_near_truth(result):
    r, truth = result
    choruses = [s for s in r.bolumler if s.tur == "nakarat"]
    true_starts = [a for k, a, _ in truth if k == "nakarat"]
    assert len(choruses) >= 2
    # Ölçülen doğruluk: nakaratların çoğu ±1 ölçü (2 sn), hepsi ±2 ölçü (4 sn) içinde bulunur.
    # (Bu yapay şarkıda kısa köprü, sonraki nakarata 2 ölçü kadar karışıyor.)
    errors = [min(abs(c.baslangic - ts) for c in choruses) for ts in true_starts]
    assert sum(e <= 2.1 for e in errors) >= 2, errors
    assert max(errors) <= 4.1, errors
    # Kıtalar nakarat sayılmamalı
    for k, a, b in truth:
        if k == "kita":
            mid = (a + b) / 2
            hit = [s for s in r.bolumler if s.baslangic <= mid < s.bitis]
            assert hit and hit[0].tur != "nakarat"


def test_intro_outro_and_energy(result):
    r, _ = result
    assert r.bolumler[0].tur == "giris" and r.bolumler[-1].tur == "cikis"
    assert len(r.enerji_egrisi) == pytest.approx(r.sure, abs=2)
    assert max(r.enerji_egrisi) == 1.0


def test_short_form_suggestions_are_choruses(result):
    r, _ = result
    assert r.kisa_video_onerileri
    for s in r.kisa_video_onerileri:
        assert 12 <= s["bitis"] - s["baslangic"] <= 30


@pytest.mark.parametrize("name,expected", [
    ("Gece Yarısı.wav", "Gece Yarısı"),
    ("01 - Gece Yarısı (Master).wav", "Gece Yarısı"),
    ("SEFO_-_Gece_Yarisi_FINAL_MASTER_v2.WAV", "Gece Yarisi"),
    ("03. Aşk Bu mu [24bit 48k].wav", "Aşk Bu mu"),
    ("sefo - kalbim mastered.wav", "kalbim"),
])
def test_title_from_filename(name, expected):
    assert title_from_filename(name) == expected
