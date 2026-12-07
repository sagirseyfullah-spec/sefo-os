"""Testler için yapay şarkı üretir: 120 BPM, La minör, bilinen bölüm yapısıyla.

Yapı (ölçü = 2 sn): giriş 4 | kıta 8 | nakarat 8 | kıta 8 | nakarat 8 | köprü 4 | nakarat 8 | çıkış 4
"""

import numpy as np
import soundfile as sf

SR = 44100
BPM = 120
BEAT = 60 / BPM
BAR = 4 * BEAT

A3 = 220.0


def note(semitones_from_a3: float) -> float:
    return A3 * 2 ** (semitones_from_a3 / 12)


# Akorlar (La'ya göre yarım ses): Am, F, C, G, Dm, E
CHORDS = {
    "Am": [0, 3, 7], "F": [-4, 0, 3], "C": [3, 7, 10], "G": [-2, 2, 5], "Dm": [5, 8, 12], "E": [-5, -1, 2],
}
VERSE = ["Am", "Am", "F", "F", "C", "C", "G", "G"]
CHORUS = ["F", "G", "Am", "Am", "F", "G", "E", "E"]
PLAN = [("giris", ["Am"] * 4, 0.25), ("kita", VERSE, 0.45), ("nakarat", CHORUS, 1.0), ("kita", VERSE, 0.45),
        ("nakarat", CHORUS, 1.0), ("kopru", ["Dm", "Dm", "E", "E"], 0.6), ("nakarat", CHORUS, 1.0), ("cikis", ["Am"] * 4, 0.25)]


def _tone(freq: float, dur: float, kind: str = "saw") -> np.ndarray:
    t = np.arange(int(dur * SR)) / SR
    if kind == "sine":
        w = np.sin(2 * np.pi * freq * t)
    else:
        w = sum(np.sin(2 * np.pi * freq * k * t) / k for k in range(1, 6))
    env = np.minimum(1, t / 0.01) * np.exp(-t * 1.5)
    return w * env


def _kick() -> np.ndarray:
    t = np.arange(int(0.25 * SR)) / SR
    return np.sin(2 * np.pi * (50 + 80 * np.exp(-t * 30)) * t) * np.exp(-t * 12)


def _hat() -> np.ndarray:
    rng = np.random.default_rng(0)
    t = np.arange(int(0.05 * SR)) / SR
    return rng.standard_normal(len(t)) * np.exp(-t * 80) * 0.3


def make_song(path: str) -> list[tuple[str, float, float]]:
    """Şarkıyı yazar ve gerçek bölüm sınırlarını (tür, başlangıç, bitiş) döndürür."""
    total_bars = sum(len(c) for _, c, _ in PLAN)
    out = np.zeros(int(total_bars * BAR * SR) + SR)
    truth = []
    bar_i = 0
    for kind, chords, loud in PLAN:
        start = bar_i * BAR
        for ch in chords:
            t0 = int(bar_i * BAR * SR)
            for st in CHORDS[ch]:
                seg = _tone(note(st), BAR, "saw") * 0.12 * loud
                out[t0:t0 + len(seg)] += seg
            bass = _tone(note(CHORDS[ch][0] - 12), BAR, "sine") * 0.35 * loud
            out[t0:t0 + len(bass)] += bass
            if kind != "giris" and kind != "cikis":
                for b in range(4):
                    k = _kick() * 0.6 * loud
                    s = t0 + int(b * BEAT * SR)
                    out[s:s + len(k)] += k
            if kind == "nakarat":
                # nakaratta melodi ve hi-hat: belirgin, tekrar eden bir motif
                for b in range(8):
                    h = _hat()
                    s = t0 + int(b * BEAT / 2 * SR)
                    out[s:s + len(h)] += h
                for j, st in enumerate([12, 10, 7, 12]):
                    seg = _tone(note(st + CHORDS[ch][0] % 12), BEAT, "sine") * 0.2
                    s = t0 + int(j * BEAT * SR)
                    out[s:s + len(seg)] += seg
            bar_i += 1
        truth.append((kind, start, bar_i * BAR))
    out /= np.abs(out).max() * 1.05
    sf.write(path, np.stack([out, out], axis=1), SR, subtype="PCM_24")
    return truth
