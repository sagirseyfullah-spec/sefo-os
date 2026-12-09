"""Senkron sözleri ve kanca yazısını ASS altyazı dosyasına çevirir (ffmpeg/libass ile videoya yakılır).

Görünüm tamamen stil ön ayarından gelir (Ayarlar > Stil ön ayarları, tür "soz"): yazı tipi, boyut, renkler,
kontur, gölge, kutu, konum, büyük harf, animasyon. Hiçbir görünüm değeri burada sabit değildir; aşağıdaki
DEFAULTS yalnızca ön ayarda eksik kalan alanlar için yedektir.
"""

from __future__ import annotations

import re

# Sunucu imajına kurulu yazı tipleri (api/fonts). Bilinmeyen ad gelirse ilk sıradaki kullanılır.
INSTALLED_FONTS = ["Poppins", "Anton", "Bebas Neue", "Archivo Black", "DM Serif Display", "Abril Fatface", "Space Mono",
                   "Unbounded Black", "Dela Gothic One", "Syne ExtraBold"]
# Tek kalınlıkta, zaten çok kalın yazı tipleri: üstüne yapay kalınlık eklenmez (harfler dolup okunmaz olmasın).
HEAVY_ONLY = {"Unbounded Black", "Dela Gothic One", "Syne ExtraBold"}
# Yazı tiplerinin ortalama harf genişliği (em oranı; Türkçe örnek metinle yazı tipi dosyalarından ölçüldü).
# Satır bölmede kullanılır: geniş yazı tiplerinde (ör. Space Mono) satır güvenli alana sığacak kadar kısa tutulur.
FONT_WIDTH = {"Poppins": 0.537, "Anton": 0.409, "Bebas Neue": 0.338, "Archivo Black": 0.589, "DM Serif Display": 0.475,
              "Abril Fatface": 0.496, "Space Mono": 0.612, "Unbounded Black": 0.675, "Dela Gothic One": 0.616,
              "Syne ExtraBold": 0.95}
# Büyük harfle yazınca genişlik kaç kat artar (yazı tipi dosyalarından ölçüldü; ör. Dela Gothic'te büyük harfler çok geniş).
FONT_UPPER = {"Poppins": 1.10, "Anton": 1.03, "Bebas Neue": 1.0, "Archivo Black": 1.23, "DM Serif Display": 1.19,
              "Abril Fatface": 1.25, "Space Mono": 1.0, "Unbounded Black": 1.19, "Dela Gothic One": 1.37, "Syne ExtraBold": 1.27}
ANIMATIONS = ["yok", "belirme", "buyume", "karaoke", "kelime"]
POSITIONS = ["alt", "orta", "ust", "otomatik"]

DEFAULTS = {
    "yazi_tipi": "Poppins", "boyut_yuzde": 4.2, "kalinlik": 700, "italik": False, "buyuk_harf": False,
    "renk": "#FFFFFF", "vurgu_rengi": "#FFD400", "kontur": 0.25, "kontur_rengi": "#000000",
    "golge": 0.6, "kutu": False, "kutu_rengi": "#000000", "kutu_saydamlik": 0.35,
    "konum": "otomatik", "animasyon": "belirme", "satir_basina_azami_karakter": 26, "harf_araligi": 0,
}
HOOK_DEFAULTS = {"boyut_yuzde": 5.0, "kutu": True, "kutu_rengi": "#FFFFFF", "renk": "#000000", "kutu_saydamlik": 0.0}


def ass_color(hex_color: str, alpha: float = 0.0) -> str:
    """#RRGGBB -> &HAABBGGRR (ASS'te alfa 00 = opak)."""
    h = (hex_color or "#FFFFFF").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        h = "FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    a = max(0, min(255, int(round(alpha * 255))))
    return f"&H{a:02X}{b}{g}{r}".upper()


def font_name(name: str | None) -> str:
    for f in INSTALLED_FONTS:
        if (name or "").strip().lower() == f.lower():
            return f
    return INSTALLED_FONTS[0]


def tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def escape(s: str) -> str:
    return s.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def _pack(words: list[str], limit: int) -> list[int]:
    """Açgözlü doldurma: satır 'limit' harfi aşacaksa alt satıra geç. Kırılma indeksleri."""
    breaks, cur = [], 0
    for i, w in enumerate(words):
        add = len(w) if cur == 0 else cur + 1 + len(w)
        if cur and add > limit:
            breaks.append(i)
            cur = len(w)
        else:
            cur = add
    return breaks


def wrap(words: list[str], max_chars: int) -> list[int]:
    """Satırı bölmek gereken kelime indeksleri (o kelimeden önce alt satıra geç).
    Hiçbir satır max_chars'ı aşmaz (tek kelime daha uzun değilse); satır sayısı en az, satırlar olabildiğince eşit."""
    text_len = len(" ".join(words))
    if text_len <= max_chars or len(words) < 2:
        return []
    n = len(_pack(words, max_chars))
    lo, hi = max(len(w) for w in words), max(max_chars, max(len(w) for w in words))
    while lo < hi:   # aynı satır sayısını veren en kısa satır sınırı = en dengeli bölme
        mid = (lo + hi) // 2
        if len(_pack(words, mid)) <= n:
            hi = mid
        else:
            lo = mid + 1
    return _pack(words, lo)


def side_margins(safe: dict) -> tuple[float, float]:
    """Sol/sağ boşluk (%). Tam ortada: ikisi de büyüğü kadar (yazı ekranın ortasında, sağ düğmelerin altına girmez)."""
    sl, sr = float(safe.get("sol_yuzde", 6)), float(safe.get("sag_yuzde", 14))
    if safe.get("yazi_tam_ortada", True):
        m = max(sl, sr)
        return m, m
    return sl, sr


def fit_chars(p: dict, w: int, h: int, safe: dict, max_chars: int) -> int:
    """Güvenli alanın genişliğine sığan en fazla harf sayısı (ayardaki sınırdan büyük olamaz)."""
    size = max(10, int(round(h * float(p["boyut_yuzde"]) / 100)))
    pad = size * 0.22 * 2 if p.get("kutu") else float(p.get("kontur", 0)) * size / 5
    sl, sr = side_margins(safe)
    avail = w * (1 - (sl + sr) / 100) - pad
    fn = font_name(p.get("yazi_tipi"))
    ratio = FONT_WIDTH.get(fn, 0.55) * (FONT_UPPER.get(fn, 1.2) if p.get("buyuk_harf") else 1.0)
    per = size * ratio + float(p.get("harf_araligi", 0))
    return max(6, min(int(max_chars), int(avail / max(1.0, per) * 0.95)))


def ts(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _style_line(name: str, p: dict, w: int, h: int, safe: dict, primary: str, secondary: str) -> tuple[str, int, int]:
    size = max(10, int(round(h * float(p["boyut_yuzde"]) / 100)))
    bold = -1 if int(p.get("kalinlik", 700)) >= 600 and font_name(p.get("yazi_tipi")) not in HEAVY_ONLY else 0
    italic = -1 if p.get("italik") else 0
    box = bool(p.get("kutu"))
    outline = float(p.get("kontur", 0)) * size / 10
    shadow = float(p.get("golge", 0)) * size / 20
    back = ass_color(p.get("kutu_rengi", "#000000"), float(p.get("kutu_saydamlik", 0.35))) if box \
        else ass_color("#000000", 1 - min(1.0, float(p.get("golge", 0))))
    outline_col = ass_color(p.get("kutu_rengi", "#000000"), float(p.get("kutu_saydamlik", 0.35))) if box \
        else ass_color(p.get("kontur_rengi", "#000000"))
    if box:
        outline = max(outline, size * 0.22)  # BorderStyle 3'te kontur = kutu iç boşluğu
    pos = p.get("konum", "otomatik")
    # Kutunun iç boşluğu ve kontur yazının dışına taşar: güvenli alanın içinde kalsın diye kenar boşluğuna eklenir.
    pad = int(round(outline + (0 if box else shadow)))
    sl, sr = side_margins(safe)
    ml = int(w * sl / 100) + pad
    mr = int(w * sr / 100) + pad
    if pos == "ust":
        align, mv = 8, int(h * float(safe.get("ust_yuzde", 12)) / 100) + pad
    elif pos == "orta":
        align, mv = 5, 0
    elif pos == "alt":
        align, mv = 2, int(h * float(safe.get("alt_yuzde", 22)) / 100) + pad
    else:  # otomatik: alt güvenli alanın biraz üstü (altyazı/açıklama metniyle çakışmasın)
        align, mv = 2, int(h * (float(safe.get("alt_yuzde", 22)) + 8) / 100) + pad
    line = (f"Style: {name},{font_name(p.get('yazi_tipi'))},{size},{primary},{secondary},{outline_col},{back},"
            f"{bold},{italic},0,0,100,100,{float(p.get('harf_araligi', 0)):g},0,{3 if box else 1},"
            f"{outline:.1f},{0 if box else shadow:.1f},{align},{ml},{mr},{mv},1")
    return line, size, align


def _word_times(line: dict, words: list[str]) -> list[tuple[float, float]]:
    kw = line.get("kelimeler") or []
    if len(kw) == len(words) and all("b" in k and "s" in k for k in kw):
        return [(float(k["b"]), float(k["s"])) for k in kw]
    a, b = float(line["baslangic"]), float(line["bitis"])
    step = (b - a) / max(1, len(words))
    return [(a + i * step, a + (i + 1) * step) for i in range(len(words))]


def build(lines: list[dict], start: float, end: float, style: dict, w: int, h: int, safe: dict,
          hook_text: str = "", hook_seconds: float = 2.5, hook_style: dict | None = None) -> str:
    """lines: şarkı zamanında senkron satırlar. start/end: kesit sınırları. Çıktı zamanları kesitin başına göre."""
    p = {**DEFAULTS, **(style or {})}
    hp = {**p, **HOOK_DEFAULTS, **(hook_style or {})}
    anim = p.get("animasyon") if p.get("animasyon") in ANIMATIONS else "yok"
    karaoke = anim == "karaoke"
    # Karaokede \kf rengi Secondary'den Primary'ye doldurur: önce soluk renk, söylenince vurgu rengi.
    primary = ass_color(p["vurgu_rengi"] if karaoke else p["renk"])
    secondary = ass_color(p["renk"] if karaoke else p["vurgu_rengi"])
    sline, _, _ = _style_line("Soz", p, w, h, safe, primary, secondary)
    # Kanca üstte durur; sözler de üstteyse kanca ortaya geçer (çakışmasın).
    hook_pos = (hook_style or {}).get("konum") if (hook_style or {}).get("konum") in ("ust", "orta") else "ust"
    if p.get("konum") == "ust" and hook_pos == "ust":
        hook_pos = "orta"
    hp_pos = {**hp, "konum": hook_pos}
    hline, _, _ = _style_line("Kanca", hp_pos, w, h, safe, ass_color(hp["renk"]), ass_color(hp["renk"]))
    out = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 2",
        "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        "MarginV, Encoding",
        sline, hline, "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    length = end - start
    up = bool(p.get("buyuk_harf"))
    max_chars = fit_chars(p, w, h, safe, int(p.get("satir_basina_azami_karakter", 26)))

    last_end = [0.0]  # söz katmanında bir önceki olayın bitişi (satırlar üst üste binmesin)

    def ev(layer: int, a: float, b: float, sty: str, text: str) -> None:
        a, b = max(0.0, a), min(length, b)
        if layer == 0:
            a = max(a, last_end[0])
        if b - a >= 0.05:
            out.append(f"Dialogue: {layer},{ts(a)},{ts(b)},{sty},,0,0,0,,{text}")
            if layer == 0:
                last_end[0] = b

    if hook_text.strip():
        t = escape(tr_upper(hook_text) if hp.get("buyuk_harf") else hook_text)
        words = t.split()
        br = set(wrap(words, fit_chars(hp_pos, w, h, safe, max(10, int(hp.get("satir_basina_azami_karakter", 26))))))
        t = " ".join(("\\N" + wd) if i in br else wd for i, wd in enumerate(words)).replace(" \\N", "\\N")
        ev(1, 0, hook_seconds, "Kanca", "{\\fscx85\\fscy85\\t(0,160,\\fscx100\\fscy100)\\fad(80,200)}" + t)

    lines = sorted(lines, key=lambda x: float(x["baslangic"]))
    for idx, ln in enumerate(lines):
        raw = escape(ln.get("metin", ""))
        words = raw.split()
        if not words:
            continue
        if up:
            words = [tr_upper(x) for x in words]
        times = [(a - start, b - start) for a, b in _word_times(ln, words)]
        a0, b0 = float(ln["baslangic"]) - start, float(ln["bitis"]) - start
        # Satırlar üst üste binmesin: bir sonraki satır gelmeden önceki kaybolur.
        nxt_a = float(lines[idx + 1]["baslangic"]) - start if idx + 1 < len(lines) else length + 1
        tail = max(0.0, min(0.25, nxt_a - b0 - 0.17))
        br = set(wrap(words, max_chars))
        sep = lambda i: ("\\N" if i in br else (" " if i else ""))  # noqa: E731
        if anim == "karaoke":
            parts, cursor = [], a0
            for i, (wd, (wa, wb)) in enumerate(zip(words, times)):
                gap = max(0.0, wa - cursor)
                if gap > 0.02:
                    parts.append(f"{{\\k{int(round(gap * 100))}}}")
                parts.append(f"{sep(i)}{{\\kf{max(1, int(round((wb - max(wa, cursor)) * 100)))}}}{wd}")
                cursor = max(cursor, wb)
            ev(0, a0 - 0.15, b0 + tail, "Soz", "{\\fad(120,150)}" + "".join(parts))
        elif anim == "kelime":
            # Her kelime söylendiği anda belirir; yerleşim sabit kalsın diye gelecek kelimeler görünmez yazılır.
            for k in range(len(words)):
                wa = times[k][0]
                nxt = times[k + 1][0] if k + 1 < len(words) else b0 + tail
                txt = "".join(sep(i) + (wd if i <= k else "{\\alpha&HFF&}" + wd + "{\\alpha&H00&}") for i, wd in enumerate(words))
                ev(0, wa, nxt, "Soz", txt)
        else:
            text = "".join(sep(i) + wd for i, wd in enumerate(words))
            if anim == "belirme":
                text = "{\\fad(220,160)}" + text
            elif anim == "buyume":
                text = "{\\fscx80\\fscy80\\t(0,180,\\fscx100\\fscy100)\\fad(120,140)}" + text
            ev(0, a0 - 0.1, b0 + tail, "Soz", text)
    return "\n".join(out) + "\n"
