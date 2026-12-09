"""Söz yerleşimi: yazı ekranın tam ortasında, doğru yazı tipiyle ve güvenli alanın içinde çizilir (gerçek libass çizimi)."""

import subprocess

import numpy as np
import pytest

from app.songvideo import lyrics_ass
from app.songvideo.render import FONTS_DIR, _filter_path

W, H = 540, 960
SAFE = {"ust_yuzde": 12, "alt_yuzde": 22, "sag_yuzde": 14, "sol_yuzde": 6, "yazi_tam_ortada": True}
TEXT = "Gel bana İstanbul'un ışıkları altında şimdi"


def _draw(tmp_path, font, safe, konum="orta", upper=False):
    lines = [{"baslangic": 0.0, "bitis": 3.0, "metin": TEXT}]
    ass = lyrics_ass.build(lines, 0, 3, {"yazi_tipi": font, "animasyon": "yok", "golge": 0, "kontur": 0, "konum": konum,
                                             "buyuk_harf": upper},
                           W, H, safe)
    p = tmp_path / "t.ass"
    p.write_text(ass, encoding="utf-8")
    r = subprocess.run(["ffmpeg", "-v", "verbose", "-f", "lavfi", "-i", f"color=black:s={W}x{H}:d=1", "-vf",
                        f"ass=filename='{_filter_path(p)}':fontsdir='{_filter_path(FONTS_DIR)}'", "-frames:v", "1",
                        "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"], capture_output=True, check=True)
    img = np.frombuffer(r.stdout, np.uint8).reshape(H, W)
    sel = next((ln for ln in r.stderr.decode().splitlines() if "fontselect" in ln), "")
    return img, sel


@pytest.mark.parametrize("upper", [False, True])
@pytest.mark.parametrize("font", lyrics_ass.INSTALLED_FONTS)
def test_lyrics_centered_and_font_used(tmp_path, font, upper):
    img, sel = _draw(tmp_path, font, SAFE, upper=upper)
    cols = np.where(img.max(axis=0) > 128)[0]
    assert cols.size, "yazı çizilmedi"
    # Her satır ayrı ayrı ortada (çok satırlı yazıda da)
    rows = np.where(img.max(axis=1) > 128)[0]
    bands = np.split(rows, np.where(np.diff(rows) > 3)[0] + 1)
    for b in bands:
        xs = np.where(img[b[0]:b[-1] + 1].max(axis=0) > 128)[0]
        assert abs((xs[0] + xs[-1]) / 2 - W / 2) <= 3, (font, xs[0], xs[-1])
    # Sağdaki düğmelerin (ve soldaki boşluğun) altına girmez
    assert cols[0] >= W * 0.14 - 2 and cols[-1] <= W * 0.86 + 2, (font, cols[0], cols[-1])
    # İstenen yazı tipi gerçekten kullanıldı (yedeğe düşmedi)
    want = lyrics_ass.font_name(font).replace(" ", "").lower()
    assert want in sel.split("->")[-1].replace(" ", "").lower(), sel


def test_old_mode_still_available(tmp_path):
    """'Tam ortada' kapalıysa eski davranış: güvenli alanın ortası (sağ düğmeler yüzünden biraz solda)."""
    img, _ = _draw(tmp_path, "Poppins", {**SAFE, "yazi_tam_ortada": False})
    xs = np.where(img.max(axis=0) > 128)[0]
    assert (xs[0] + xs[-1]) / 2 < W / 2 - 10
