"""Resmi sözleri, konuşma tanımanın bulduğu kelimelerle hizalar.

Konuşma tanıma şarkılarda kelimeleri sık sık yanlış yazar, atlar veya fazladan kelime uydurur.
Bu yüzden tanınan metni asla doğrudan kullanmayız: ekranda her zaman RESMİ sözler görünür,
tanıma yalnızca "hangi kelime ne zaman söylendi" bilgisini sağlar.

Yöntem: iki kelime dizisi arasında benzerliğe dayalı global hizalama (Needleman–Wunsch).
Eşleşen kelimeler tanımanın zamanını alır; eşleşmeyenlerin zamanı komşu eşleşmelerden tahmin edilir
ve "kesin değil" olarak işaretlenir.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache

_MARKER = re.compile(r"^\s*\[.*\]\s*$")  # [Nakarat] gibi bölüm işaretleri ekrana basılmaz
_NON_WORD = re.compile(r"[^\w]+", re.UNICODE)
_FOLD = str.maketrans("çğıöşüâîû", "cgiosuaiu")


@dataclass
class RecWord:
    word: str
    start: float
    end: float


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def normalize(word: str) -> str:
    """Karşılaştırma anahtarı: küçük harf, noktalama yok, Türkçe harfler sadeleştirilmiş."""
    w = unicodedata.normalize("NFC", tr_lower(word))
    w = _NON_WORD.sub("", w).replace("_", "")
    return w.translate(_FOLD)


def parse_lines(text: str) -> list[str]:
    """Ekranda gösterilecek söz satırları (boş satırlar ve [Bölüm] işaretleri hariç)."""
    out = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = " ".join(raw.split())
        if line and not _MARKER.match(line) and any(normalize(w) for w in line.split()):
            out.append(line)
    return out


def line_words(line: str) -> list[str]:
    return [w for w in line.split() if normalize(w)]


@lru_cache(maxsize=200_000)
def similarity(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _global_align(lyr: list[str], rec: list[str], threshold: float) -> list[int | None]:
    """Her söz kelimesi için eşleştiği tanınan kelimenin sırası (yoksa None)."""
    n, m = len(lyr), len(rec)
    GAP_LYR, GAP_REC, MISMATCH = -0.6, -0.4, -1.0
    # score[i][j]: ilk i söz kelimesi ile ilk j tanınan kelimenin en iyi hizalaması
    score = [[0.0] * (m + 1) for _ in range(n + 1)]
    move = [[0] * (m + 1) for _ in range(n + 1)]  # 1: çapraz, 2: söz boşluk, 3: tanıma boşluk
    for i in range(1, n + 1):
        score[i][0], move[i][0] = score[i - 1][0] + GAP_LYR, 2
    for j in range(1, m + 1):
        score[0][j], move[0][j] = score[0][j - 1] + GAP_REC, 3
    for i in range(1, n + 1):
        a, row, prev = lyr[i - 1], score[i], score[i - 1]
        mrow = move[i]
        for j in range(1, m + 1):
            sim = similarity(a, rec[j - 1])
            diag = prev[j - 1] + (2.0 * sim if sim >= threshold else MISMATCH)
            up = prev[j] + GAP_LYR
            left = row[j - 1] + GAP_REC
            if diag >= up and diag >= left:
                row[j], mrow[j] = diag, 1
            elif up >= left:
                row[j], mrow[j] = up, 2
            else:
                row[j], mrow[j] = left, 3
    result: list[int | None] = [None] * n
    i, j = n, m
    while i > 0 or j > 0:
        mv = move[i][j]
        if mv == 1:
            if similarity(lyr[i - 1], rec[j - 1]) >= threshold:
                result[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif mv == 2:
            i -= 1
        else:
            j -= 1
    return result


def _weights(words: list[str]) -> list[float]:
    return [max(1, len(normalize(w))) + 1.0 for w in words]


def _spread(words: list[str], start: float, end: float) -> list[tuple[float, float]]:
    """Kelimeleri [start, end] aralığına uzunluklarıyla orantılı yayar."""
    if not words:
        return []
    w = _weights(words)
    total, t, out = sum(w), start, []
    for x in w:
        d = (end - start) * x / total
        out.append((t, t + d))
        t += d
    return out


def align(text: str, recognized: list[RecWord], duration: float, threshold: float = 0.6,
          word_max: float = 1.2, word_typical: float = 0.4) -> dict:
    """Resmi sözlere kelime zamanları atar.

    Döndürür: {"satirlar": [...], "eslesme_orani": 0..1, "uyarilar": [...]}
    """
    lines = parse_lines(text)
    flat: list[tuple[int, str]] = [(li, w) for li, line in enumerate(lines) for w in line_words(line)]
    rec = [r for r in recognized if normalize(r.word)]
    warnings: list[str] = []
    if not flat:
        return {"satirlar": [], "eslesme_orani": 0.0, "uyarilar": ["Sözlerde kelime bulunamadı."]}

    match = _global_align([normalize(w) for _, w in flat], [normalize(r.word) for r in rec], threshold)

    times: list[tuple[float, float] | None] = [None] * len(flat)
    last_end = -1.0
    for k, j in enumerate(match):
        if j is None:
            continue
        s, e = max(rec[j].start, last_end), max(rec[j].end, rec[j].start)
        if e <= s:
            e = s + 0.05
        times[k] = (s, e)
        last_end = e

    matched = sum(1 for t in times if t is not None)
    ratio = matched / len(flat)

    # Eşleşmeyen kelime gruplarına zaman ver.
    k = 0
    while k < len(flat):
        if times[k] is not None:
            k += 1
            continue
        g0 = k
        while k < len(flat) and times[k] is None:
            k += 1
        g1 = k  # [g0, g1) eşleşmemiş
        words = [w for _, w in flat[g0:g1]]
        prev_end = times[g0 - 1][1] if g0 > 0 else None
        next_start = times[g1][0] if g1 < len(flat) else None
        need = sum(_weights(words)) / sum(_weights(["ortalama"])) * word_typical
        if prev_end is None and next_start is None:
            lo, hi = 0.0, duration  # hiç eşleşme yok: sözleri şarkıya eşit yay
        elif prev_end is None:
            hi = next_start
            lo = max(0.0, hi - need)
        elif next_start is None:
            lo = prev_end
            hi = min(duration, lo + need)
        else:
            lo, hi = prev_end, next_start
            if hi - lo > len(words) * word_max:
                # Uzun boşluk (ara müzik?): grup yeni satırla başlıyorsa bir sonraki eşleşmeye yasla,
                # aksi halde bir öncekinin hemen arkasına koy.
                starts_line = g0 == 0 or flat[g0][0] != flat[g0 - 1][0]
                if starts_line:
                    lo = max(lo, hi - need)
                else:
                    hi = min(hi, lo + need)
        if hi <= lo:
            hi = lo + 0.05 * len(words)
        for (s, e), idx in zip(_spread(words, lo, hi), range(g0, g1)):
            times[idx] = (round(s, 3), round(e, 3))

    satirlar = []
    for li, line in enumerate(lines):
        idxs = [k for k, (l, _) in enumerate(flat) if l == li]
        kel = [{"k": flat[k][1], "b": round(times[k][0], 3), "s": round(times[k][1], 3), "kesin": match[k] is not None}
               for k in idxs]
        satirlar.append({"metin": line, "baslangic": kel[0]["b"], "bitis": kel[-1]["s"], "kelimeler": kel})

    if not rec:
        warnings.append("Şarkıda söylenen kelime tanınamadı; zamanlar tahminidir, elle düzeltin.")
    elif ratio < 0.5:
        warnings.append(f"Sözlerin yalnızca %{round(ratio * 100)}'i sesle eşleşti. Sözler şarkıyla aynı mı, "
                        "tekrar eden nakaratlar yazılmış mı kontrol edin; zamanları elle düzeltin.")
    return {"satirlar": satirlar, "eslesme_orani": round(ratio, 3), "uyarilar": warnings}


def manual_lines(text: str, starts: list[float], ends: list[float | None], duration: float,
                 previous: list[dict] | None = None) -> list[dict]:
    """Elle verilen satır zamanlarından kelime zamanları üretir (kelimeler satıra orantılı yayılır).

    Zamanı değişmeyen satırlar (previous ile aynı) kelime zamanlarını korur.
    Bitiş bir sonraki satırın başlangıcını aşarsa oraya kısaltılır.
    """
    lines = parse_lines(text)
    if len(starts) != len(lines) or len(ends) != len(lines):
        raise ValueError(f"Satır sayısı uyuşmuyor: sözlerde {len(lines)} satır var.")
    out = []
    for i, line in enumerate(lines):
        st = float(starts[i])
        nxt = float(starts[i + 1]) if i + 1 < len(lines) else duration
        if not 0 <= st <= duration:
            raise ValueError(f"{i + 1}. satırın başlangıcı şarkının dışında.")
        if i + 1 < len(lines) and nxt < st:
            raise ValueError(f"{i + 2}. satır, {i + 1}. satırdan önce başlıyor.")
        words = line_words(line)
        en = ends[i]
        if en is None:
            en = min(nxt, st + max(1.0, sum(_weights(words)) / sum(_weights(["ortalama"])) * 0.45))
        en = min(float(en), nxt, duration)
        if en <= st:
            raise ValueError(f"{i + 1}. satırın bitişi başlangıcından sonra olmalı.")
        old = previous[i] if previous and i < len(previous) else None
        if old and old.get("metin") == line and abs(old["baslangic"] - st) < 1e-3 and abs(old["bitis"] - en) < 1e-3:
            out.append(old)
            continue
        kel = [{"k": w, "b": round(s, 3), "s": round(e, 3), "kesin": False} for w, (s, e) in zip(words, _spread(words, st, en))]
        out.append({"metin": line, "baslangic": round(st, 3), "bitis": round(en, 3), "kelimeler": kel})
    return out
