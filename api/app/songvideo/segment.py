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


def _candidates(duration: float, lines: list[dict], sections: list[dict], energy: list[float],
                mn: float, ideal_lo: float, ideal_hi: float, mx: float) -> list[tuple]:
    """Tüm uygun (başlangıç, bitiş) adayları ve puanları: [(puan, a, b, nakarat_orani, giris_enerjisi)]."""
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
    return cands


def _why(a: float, b: float, chorus: float, hook: float, lines: list[dict], ideal_lo: float, ideal_hi: float) -> list[str]:
    why = []
    if chorus > 0.5:
        why.append("Nakaratı içeriyor")
    if hook > 0.6:
        why.append("Güçlü başlangıç")
    if ideal_lo <= b - a <= ideal_hi:
        why.append("İdeal süre")
    if lines and any(a < ln["bitis"] and b > ln["baslangic"] for ln in lines):
        why.append("Söz ortasından kesilmiyor")
    return why


def suggest(duration: float, lines: list[dict], sections: list[dict], energy: list[float],
            mn: float = 15, ideal_lo: float = 20, ideal_hi: float = 25, mx: float = 40, count: int = 3) -> list[dict]:
    """En iyi birbirine binmeyen kesitler. lines: senkron satırlar [{baslangic, bitis, metin}]."""
    if duration < mn:
        return [{"baslangic": 0.0, "bitis": round(duration, 2), "neden": ["Şarkının tamamı (kısa)"], "puan": 0}]
    lines = [ln for ln in lines if ln.get("bitis", 0) > ln.get("baslangic", 0)]
    out: list[dict] = []
    for score, a, b, chorus, hook in _candidates(duration, lines, sections, energy, mn, ideal_lo, ideal_hi, mx):
        if len(out) >= count:
            break
        if any(a < o["bitis"] and b > o["baslangic"] for o in out):
            continue
        out.append({"baslangic": round(a, 2), "bitis": round(b, 2), "neden": _why(a, b, chorus, hook, lines, ideal_lo, ideal_hi),
                    "puan": round(score, 3)})
    return out


KINDS = {
    "en_iyi": "En güçlü kesit", "nakarat": "Nakarat", "kita_basi": "Kıta başı", "giris": "Giriş (intro)",
    "nakarat_oncesi": "Nakarat öncesi (yükseliş)", "beat_drop": "Ritmin patladığı yer", "kopru": "Köprü",
    "carpici_soz": "Akılda kalan söz",
}


def drops(energy: list[float], count: int = 2, min_jump: float = 0.12, gap: float = 15) -> list[float]:
    """Enerjinin aniden yükseldiği anlar (beat drop adayı), saniye cinsinden, güçlüden zayıfa."""
    e = list(energy)
    found = []
    for t in range(3, len(e) - 3):
        jump = sum(e[t:t + 3]) / 3 - sum(e[t - 3:t]) / 3
        if jump >= min_jump:
            found.append((jump, float(t)))
    found.sort(reverse=True)
    out: list[float] = []
    for _, t in found:
        if all(abs(t - o) >= gap for o in out):
            out.append(t)
        if len(out) >= count:
            break
    return out


def _snap(t: float, grid: list[float], tol: float = 1.0) -> float:
    if not grid:
        return t
    g = min(grid, key=lambda x: abs(x - t))
    return g if abs(g - t) <= tol else t


def typed(duration: float, lines: list[dict], sections: list[dict], energy: list[float],
          mn: float = 15, ideal_lo: float = 20, ideal_hi: float = 25, mx: float = 40,
          striking: list[dict] | None = None, bars: list[float] | None = None, limit: int = 8) -> list[dict]:
    """Türlerine göre kesit önerileri: en güçlü kesit, nakarat, kıta başı, giriş, nakarat öncesi, beat drop, köprü,
    akılda kalan söz. Aynı yere düşen türler tekrar önerilmez. Hiçbir öneri sözü ortasından kesmez."""
    if duration < mn:
        return [{"tur": "en_iyi", "tur_adi": KINDS["en_iyi"], "baslangic": 0.0, "bitis": round(duration, 2),
                 "neden": ["Şarkının tamamı (kısa)"], "puan": 0}]
    lines = [ln for ln in lines if ln.get("bitis", 0) > ln.get("baslangic", 0)]
    cands = _candidates(duration, lines, sections, energy, mn, ideal_lo, ideal_hi, mx)
    out: list[dict] = []

    def similar(a: float, b: float) -> bool:
        for o in out:
            inter = max(0.0, min(b, o["bitis"]) - max(a, o["baslangic"]))
            if inter / max(1e-6, min(b - a, o["bitis"] - o["baslangic"])) > 0.8:
                return True
        return False

    def add(kind: str, pred, bonus=None, extra: str | None = None) -> None:
        best = None
        for score, a, b, chorus, hook in cands:
            if not pred(a, b) or similar(a, b):
                continue
            sc = score + (bonus(a, b) if bonus else 0.0)
            if best is None or sc > best[0]:
                best = (sc, a, b, chorus, hook)
        if best is None:
            return
        sc, a, b, chorus, hook = best
        why = _why(a, b, chorus, hook, lines, ideal_lo, ideal_hi)
        if extra:
            why.insert(0, extra)
        out.append({"tur": kind, "tur_adi": KINDS[kind], "baslangic": round(a, 2), "bitis": round(b, 2), "neden": why,
                    "puan": round(sc, 3)})

    by = lambda kind: [x for x in sections if x.get("tur") == kind]  # noqa: E731
    choruses, verses, bridges = by("nakarat"), by("kita"), by("kopru")

    add("en_iyi", lambda a, b: True)
    cs = [float(x["baslangic"]) for x in choruses]
    if choruses:
        add("nakarat", lambda a, b: _overlap(a, b, sections, "nakarat") >= 0.6,
            bonus=lambda a, b: 0.3 if any(abs(a - (c - PRE_ROLL)) < 1.5 for c in cs) else 0.0)
    for ln in (striking or [])[:3]:
        if ln.get("bitis", 0) > ln.get("baslangic", 0):
            s0, e0 = ln["baslangic"] - PRE_ROLL, ln["bitis"] + POST_ROLL
            add("carpici_soz", lambda a, b, s0=s0, e0=e0: s0 - 8 <= a <= s0 + 0.01 and b >= e0 - 0.01,
                bonus=lambda a, b, s0=s0: 0.25 if abs(a - s0) < 0.05 else 0.0, extra=f"“{ln.get('metin', '')[:60]}”")
    if choruses:
        pre = [c for c in cs if c >= mn * 0.5]
        if pre:
            add("nakarat_oncesi", lambda a, b: any(a <= c - 6 and c + 2 <= b <= c + 10 for c in pre),
                bonus=lambda a, b: 0.2 * max((1 - abs(b - c - 6) / 6) for c in pre if a <= c - 6 and c + 2 <= b <= c + 10),
                extra="Yükselişten nakarata giriyor")
    if verses:
        vs = [float(x["baslangic"]) for x in verses]
        add("kita_basi", lambda a, b: any(v - 1.5 <= a <= v + 2.5 for v in vs), extra="Kıtanın başından başlıyor")
    first = min((float(x["baslangic"]) for x in sections if x.get("tur") == "giris"), default=0.0)
    add("giris", lambda a, b: a <= first + 1.5, extra="Şarkının girişi")
    if bridges:
        add("kopru", lambda a, b: _overlap(a, b, sections, "kopru") >= 0.5)
    for t in drops(energy, count=2):
        t = _snap(t, bars or [])
        add("beat_drop", lambda a, b, t=t: t - 10 <= a <= t - 2.5 and b >= t + 6, extra=f"{int(t // 60)}:{int(t % 60):02d} civarında ritim patlıyor")
    return out[:limit]


def lines_in(lines: list[dict], a: float, b: float) -> list[dict]:
    """Kesit içine düşen satırlar (kesit başına göre değil, şarkı zamanında)."""
    return [ln for ln in lines if ln["bitis"] > a + 0.05 and ln["baslangic"] < b - 0.05]
