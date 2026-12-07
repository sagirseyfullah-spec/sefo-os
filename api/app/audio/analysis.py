"""Şarkı analizi: süre, tempo (BPM), ton, enerji eğrisi, bölümler ve nakarat tahmini.

Tamamen sunucuda çalışır; ses hiçbir dış servise gönderilmez.
Sonuçlar "yapay zekâ tahmini"dir; Music Library ekranından elle düzeltilebilir.

Yöntem (kısaca):
- Tempo ve vuruşlar: librosa vuruş takibi.
- Ton: kromagram ortalaması ile Krumhansl–Schmuckler majör/minör profillerinin karşılaştırılması.
- Bölümler: ölçü (4 vuruş) bazında ses özelliklerinin öz-benzerlik matrisi → "yenilik" eğrisinin
  tepe noktaları bölüm sınırlarıdır.
- Nakarat: birbirine benzeyen bölümler gruplanır; en az iki kez tekrar eden ve ortalama enerjisi
  en yüksek grup nakarat sayılır.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import librosa
import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.signal import find_peaks

SR = 22050
HOP = 512

NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
NOTES_TR = ["Do", "Do#", "Re", "Re#", "Mi", "Fa", "Fa#", "Sol", "Sol#", "La", "La#", "Si"]
# Krumhansl–Kessler ton profilleri
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


@dataclass
class Section:
    tur: str            # giris | kita | nakarat | kopru | cikis | bolum
    baslangic: float    # saniye
    bitis: float
    grup: int           # benzer bölümler aynı grup numarasını alır
    enerji: float       # 0–1


@dataclass
class AnalysisResult:
    sure: float
    bpm: float
    ton: str            # ör. "A minör"
    ton_tr: str         # ör. "La minör"
    ton_guveni: float   # 0–1
    enerji_egrisi: list[float]          # saniye başına 0–1
    bolumler: list[Section] = field(default_factory=list)
    kisa_video_onerileri: list[dict] = field(default_factory=list)
    uyarilar: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def detect_key(y: np.ndarray, sr: int = SR) -> tuple[str, str, float]:
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=HOP)
    profile = chroma.mean(axis=1)
    scores = []
    for i in range(12):
        scores.append((np.corrcoef(profile, np.roll(MAJOR, i))[0, 1], i, "majör"))
        scores.append((np.corrcoef(profile, np.roll(MINOR, i))[0, 1], i, "minör"))
    scores.sort(reverse=True)
    best, second = scores[0], scores[1]
    confidence = float(np.clip((best[0] - second[0]) * 5 + 0.5 * max(best[0], 0), 0, 1))
    return f"{NOTES[best[1]]} {best[2]}", f"{NOTES_TR[best[1]]} {best[2]}", round(confidence, 2)


def energy_curve(y: np.ndarray, sr: int = SR) -> np.ndarray:
    """Saniye başına RMS enerji, 0–1 aralığına ölçeklenmiş."""
    rms = librosa.feature.rms(y=y, hop_length=HOP)[0]
    per_sec = sr / HOP
    n = int(np.ceil(len(rms) / per_sec))
    out = np.array([rms[int(i * per_sec):int((i + 1) * per_sec)].mean() for i in range(n)])
    peak = out.max() if out.size and out.max() > 0 else 1.0
    return out / peak


def _checkerboard(n: int) -> np.ndarray:
    sign = np.sign(np.arange(-n, n) + 0.5)
    k = np.outer(sign, sign)
    g = np.exp(-0.5 * (np.linspace(-2, 2, 2 * n) ** 2))
    return k * np.outer(g, g)


def segment(y: np.ndarray, sr: int = SR, beats_per_bar: int = 4) -> tuple[float, list[Section]]:
    tempo, beats = librosa.beat.beat_track(y=y, sr=sr, hop_length=HOP)
    bpm = float(np.atleast_1d(tempo)[0])
    if len(beats) < beats_per_bar * 8:
        return bpm, []

    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=HOP)
    mfcc = librosa.feature.mfcc(y=y, sr=sr, hop_length=HOP, n_mfcc=13)
    rms = librosa.feature.rms(y=y, hop_length=HOP)
    n_frames = chroma.shape[1]
    # Sabit tempolu ölçü ızgarası: vuruş takibi davulsuz giriş/çıkışları atlayabildiği için
    # ızgara ilk vuruştan geriye (0'a kadar) ve son vuruştan ileriye (sona kadar) uzatılır.
    beat_times = librosa.frames_to_time(beats, sr=sr, hop_length=HOP)
    # Tempo, tüm vuruşlara doğru uydurularak bulunur (kare çözünürlüğünden kaynaklanan
    # 117,5 / 123 gibi kaba değerler yerine hassas değer; uzun şarkıda ızgara kaymaz).
    idx = np.arange(len(beat_times))
    period, intercept = np.polyfit(idx, beat_times, 1)
    period = float(period)
    bpm = 60.0 / period
    bar_len = period * beats_per_bar
    anchor = float(intercept) % bar_len
    total = n_frames * HOP / sr
    grid = np.arange(anchor, total, bar_len)
    if anchor > 0.25 * bar_len:
        grid = np.concatenate([[0.0], grid])   # ilk ölçüden önce anlamlı bir parça var
    else:
        grid[0] = 0.0                           # çok küçük kaymayı yut; boş "ölçü" oluşmasın
    bounds = np.unique(np.concatenate([librosa.time_to_frames(grid, sr=sr, hop_length=HOP), [n_frames]]))
    bounds = bounds[bounds <= n_frames]

    c = librosa.util.sync(chroma, bounds, aggregate=np.median)
    m = librosa.util.sync(mfcc, bounds, aggregate=np.mean)
    e = librosa.util.sync(rms, bounds, aggregate=np.mean)[0]
    m = (m - m.mean(axis=1, keepdims=True)) / (m.std(axis=1, keepdims=True) + 1e-9)
    feat = np.vstack([c / (np.linalg.norm(c, axis=0, keepdims=True) + 1e-9) * 3, m * 0.5])
    feat = feat / (np.linalg.norm(feat, axis=0, keepdims=True) + 1e-9)
    n_bars = feat.shape[1]

    ssm = feat.T @ feat
    w = 4  # ±4 ölçü
    kern = _checkerboard(w)
    pad = np.pad(ssm, w, mode="edge")
    novelty = np.array([np.sum(pad[i:i + 2 * w, i:i + 2 * w] * kern) for i in range(n_bars)])
    novelty = np.maximum(novelty, 0)
    if novelty.max() > 0:
        novelty /= novelty.max()
    peaks, _ = find_peaks(novelty, distance=4, height=0.15)
    cuts = sorted(set([0, *peaks.tolist(), n_bars]))

    bar_times = librosa.frames_to_time(bounds, sr=sr, hop_length=HOP)
    segs = [(a, b) for a, b in zip(cuts[:-1], cuts[1:]) if b > a]
    seg_feat = np.array([feat[:, a:b].mean(axis=1) for a, b in segs])
    seg_energy = np.array([e[a:b].mean() for a, b in segs])
    seg_energy = seg_energy / (seg_energy.max() or 1)

    if len(segs) > 1:
        z = linkage(seg_feat, method="average", metric="cosine")
        groups = fcluster(z, t=0.08, criterion="distance")
    else:
        groups = np.array([1])

    sections = [
        Section("bolum", round(float(bar_times[a]), 2), round(float(bar_times[min(b, len(bar_times) - 1)]), 2),
                int(g), round(float(en), 3))
        for (a, b), g, en in zip(segs, groups, seg_energy)
    ]
    sections = _merge_repeated_pairs(sections, max_len=bar_len * 16)
    _label(sections)
    return bpm, sections


def _merge_repeated_pairs(sections: list[Section], max_len: float) -> list[Section]:
    """Art arda gelen ve şarkıda en az iki kez aynı sırayla tekrar eden bölüm çiftlerini birleştirir.
    Örn. nakaratın iki yarısı (A,B) her nakaratta birlikte geçiyorsa tek bir "AB" bölümü olur."""
    secs = list(sections)
    next_id = max((s.grup for s in secs), default=0) + 1
    while True:
        counts: dict[tuple[int, int], int] = {}
        i = 0
        while i < len(secs) - 1:
            a, b = secs[i], secs[i + 1]
            if a.grup != b.grup and b.bitis - a.baslangic <= max_len:
                counts[(a.grup, b.grup)] = counts.get((a.grup, b.grup), 0) + 1
            i += 1
        pairs = [p for p, c in counts.items() if c >= 2]
        if not pairs:
            return secs
        best = max(pairs, key=lambda p: counts[p])
        merged: list[Section] = []
        i = 0
        while i < len(secs):
            if i < len(secs) - 1 and (secs[i].grup, secs[i + 1].grup) == best:
                a, b = secs[i], secs[i + 1]
                la, lb = a.bitis - a.baslangic, b.bitis - b.baslangic
                en = (a.enerji * la + b.enerji * lb) / max(la + lb, 1e-9)
                merged.append(Section("bolum", a.baslangic, b.bitis, next_id, round(en, 3)))
                i += 2
            else:
                merged.append(secs[i])
                i += 1
        secs = merged
        next_id += 1


def _label(sections: list[Section]) -> None:
    counts: dict[int, list[Section]] = {}
    for s in sections:
        counts.setdefault(s.grup, []).append(s)
    repeated = {g: ss for g, ss in counts.items() if len(ss) >= 2}
    chorus_group = None
    if repeated:
        chorus_group = max(repeated, key=lambda g: np.mean([s.enerji for s in repeated[g]]))
        for s in repeated[chorus_group]:
            s.tur = "nakarat"
        for g, ss in repeated.items():
            if g != chorus_group:
                for s in ss:
                    s.tur = "kita"
    # Baştaki / sondaki düşük enerjili bölüm (nakarat değilse) giriş / çıkış sayılır.
    ref = max((s.enerji for s in sections if s.tur == "nakarat"), default=1.0)
    if sections and sections[0].tur != "nakarat" and (sections[0].tur == "bolum" or sections[0].enerji < 0.5 * ref):
        sections[0].tur = "giris"
    if len(sections) > 1 and sections[-1].tur != "nakarat" and (sections[-1].tur == "bolum" or sections[-1].enerji < 0.5 * ref):
        sections[-1].tur = "cikis"
    for s in sections:
        if s.tur == "bolum" and chorus_group is not None:
            s.tur = "kopru"


def short_form_suggestions(sections: list[Section], duration: float, min_len: float = 12, max_len: float = 30) -> list[dict]:
    """Kısa video için uygun ses aralıkları: nakaratlar (en enerjiliden başlayarak), gerekirse kesilmiş."""
    out = []
    for s in sorted([s for s in sections if s.tur == "nakarat"], key=lambda s: -s.enerji):
        start, end = s.baslangic, min(s.bitis, s.baslangic + max_len)
        if end - start < min_len:
            end = min(duration, start + min_len)
        out.append({"baslangic": round(start, 2), "bitis": round(end, 2), "neden": "nakarat", "enerji": s.enerji})
    return out


def analyze(path: str) -> AnalysisResult:
    y, sr = librosa.load(path, sr=SR, mono=True)
    duration = float(len(y) / sr)
    warnings: list[str] = []
    if duration < 20:
        warnings.append("Şarkı çok kısa; bölüm tahmini yapılmadı.")
    key, key_tr, key_conf = detect_key(y, sr)
    bpm, sections = segment(y, sr) if duration >= 20 else (float(np.atleast_1d(librosa.feature.tempo(y=y, sr=sr))[0]), [])
    if sections and not any(s.tur == "nakarat" for s in sections):
        warnings.append("Tekrar eden bir nakarat bulunamadı; bölümleri elle işaretleyin.")
    if key_conf < 0.3:
        warnings.append("Ton tahmini zayıf; kontrol edin.")
    return AnalysisResult(
        sure=round(duration, 2), bpm=round(bpm, 1), ton=key, ton_tr=key_tr, ton_guveni=key_conf,
        enerji_egrisi=[round(float(v), 3) for v in energy_curve(y, sr)],
        bolumler=sections, kisa_video_onerileri=short_form_suggestions(sections, duration), uyarilar=warnings,
    )
