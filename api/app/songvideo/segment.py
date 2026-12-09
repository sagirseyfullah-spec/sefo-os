"""Şarkıdan kısa video için ses kesiti önerisi.

Kural: sözü ortasından kesme (kesit bir satırın başında başlar, bir satırın sonunda biter),
nakarat ve enerjili bölümleri tercih et, süre ayarlardaki ideal aralığa yakın olsun.
"""

from __future__ import annotations

PRE_ROLL = 0.35   # ilk kelime kesilmesin diye satırdan biraz önce başla
POST_ROLL = 0.6   # son kelime yarıda kalmasın


def _length_score(L: float, lo: float, hi: float, mn: float, mx: float) -> float:
    if lo <= L <= hi:
        return 1.0
    if L < lo:
        return max(0.0, 1 - (lo - L) / max(lo - mn, 1e-6) * 0.6)
    return max(0.0, 1 - (L - hi) / max(mx - hi, 1e-6) * 0.6)


def _mean(curve: list[float], a: float, b: float) -> float:
    if not curve:
        return 0.5
    i, j = max(0, int(a)), min(len(curve), max(int(a) + 1, int(b)))
    seg = curve[i:j]
    return sum(seg) / len(seg) if seg else 0.5


def _overlap(a: float, b: float, sections: list[dict], kind: str) -> float:
    tot = 0.0
    for s in sections:
        if s["tur"] == kind:
            tot += max(0.0, min(b, s["bitis"]) - max(a, s["baslangic"]))
    return tot / max(b - a, 1e-6)


def suggest(duration: float, lines: list[dict], sections: list[dict], energy: list[float],
            mn: float = 15, ideal_lo: float = 20, ideal_hi: float = 25, mx: float = 40, count: int = 3) -> list[dict]:
    """En iyi birbirine binmeyen kesitler. lines: senkron satırlar [{baslangic, bitis, metin}]."""
    if duration < mn:
        return [{"baslangic": 0.0, "bitis": round(duration, 2), "neden": ["Şarkının tamamı (kısa)"], "puan": 0}]
    lines = [ln for ln in lines if ln.get("bitis", 0) > ln.get("baslangic", 0)]
    line_starts = {round(max(0.0, ln["baslangic"] - PRE_ROLL), 2) for ln in lines}
    line_ends = {round(min(duration, ln["bitis"] + POST_ROLL), 2) for ln in lines}

    def inside_line(t: float) -> bool:  # bu anda kesmek bir sözü yarıda bırakır mı?
        return any(ln["baslangic"] + 0.05 < t < ln["bitis"] - 0.05 for ln in lines)

    # Aday başlangıç/bitişler: satır sınırları (tercih edilir), bölüm sınırları ve saniye ızgarası.
    # Söz azsa ya da seyrekse ızgara devreye girer; hiçbir aday bir satırın ortasına düşmez.
    starts = sorted({*line_starts, *(float(x["baslangic"]) for x in sections), *(float(t) for t in range(0, int(duration - mn) + 1, 2))})
    ends = sorted({*line_ends, *(float(x["bitis"]) for x in sections), *(float(t) for t in range(int(mn), int(duration) + 1))})
    starts = [a for a in starts if 0 <= a <= duration - mn and not inside_line(a)]
    ends = [b for b in ends if b <= duration and not inside_line(b)]
    cands = []
    for a in starts:
        for b in ends:
            L = b - a
            if L < mn or L > mx:
                continue
            chorus = _overlap(a, b, sections, "nakarat")
            hook = _mean(energy, a, a + 3)
            # Söz videosu: kesitte söz olması şart gibi önemli (sözsüz kısım yalnız söz hiç yoksa seçilir).
            sung = sum(max(0.0, min(b, ln["bitis"]) - max(a, ln["baslangic"])) for ln in lines) / L if lines else 0.0
            score = (0.8 * min(1.0, sung * 2) + _mean(energy, a, b) + 0.35 * chorus + 0.25 * hook + 0.6 * _length_score(L, ideal_lo, ideal_hi, mn, mx)
                     + (0.12 if round(a, 2) in line_starts else 0) + (0.12 if round(b, 2) in line_ends else 0)
                     + (0.05 if any(abs(float(x["baslangic"]) - a) < 0.6 for x in sections) else 0))
            cands.append((score, a, b, chorus, hook))
    cands.sort(reverse=True)
    out: list[dict] = []
    for score, a, b, chorus, hook in cands:
        if len(out) >= count:
            break
        if any(a < o["bitis"] and b > o["baslangic"] for o in out):
            continue
        why = []
        if chorus > 0.5:
            why.append("Nakaratı içeriyor")
        if hook > 0.6:
            why.append("Güçlü başlangıç")
        if ideal_lo <= b - a <= ideal_hi:
            why.append("İdeal süre")
        if lines and any(a < ln["bitis"] and b > ln["baslangic"] for ln in lines):
            why.append("Söz ortasından kesilmiyor")
        out.append({"baslangic": round(a, 2), "bitis": round(b, 2), "neden": why, "puan": round(score, 3)})
    return out


def lines_in(lines: list[dict], a: float, b: float) -> list[dict]:
    """Kesit içine düşen satırlar (kesit başına göre değil, şarkı zamanında)."""
    return [ln for ln in lines if ln["bitis"] > a + 0.05 and ln["baslangic"] < b - 0.05]
