"""Dalga editörü için şarkının ses dalgası (tepe değerleri) ve vuruş/ölçü ızgarası.

Bir kez hesaplanıp önbelleğe yazılır (dosya değişirse yeniden hesaplanır). Orijinal dosya yalnızca okunur.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

from .. import storage

VERSION = 1
PEAKS_PER_SECOND = 50      # yakınlaştırınca da yeterli ayrıntı (saniyede 50 tepe)
DECODE_SR = 8000


def peaks(audio: Path, per_second: int = PEAKS_PER_SECOND) -> list[float]:
    """Mono, 0–1 arası tepe değerleri (her biri 1/per_second saniye)."""
    proc = subprocess.run(["ffmpeg", "-v", "error", "-i", str(audio), "-ac", "1", "-ar", str(DECODE_SR), "-f", "s16le", "-"],
                          capture_output=True, check=True)
    x = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if x.size == 0:
        return []
    step = max(1, DECODE_SR // per_second)
    n = int(np.ceil(x.size / step))
    x = np.pad(np.abs(x), (0, n * step - x.size))
    p = x.reshape(n, step).max(axis=1)
    top = float(np.percentile(p, 99.5)) or 1.0
    return [round(float(v), 3) for v in np.clip(p / top, 0, 1)]


def beat_grid(audio: Path, bpm_hint: float | None, beats_per_bar: int = 4) -> dict:
    """Vuruşlar ve (tahmini) ölçü başları. Sabit tempo varsayılır; ızgara tüm şarkıya uzatılır."""
    import librosa

    y, sr = librosa.load(str(audio), sr=22050, mono=True)
    duration = len(y) / sr
    kw = {"start_bpm": float(bpm_hint)} if bpm_hint else {}
    _, beats = librosa.beat.beat_track(y=y, sr=sr, units="time", **kw)
    beats = np.atleast_1d(beats).astype(float)
    if beats.size < 8:
        period = 60.0 / float(bpm_hint or 100.0)
        anchor = 0.0
    else:
        idx = np.arange(beats.size)
        period, intercept = np.polyfit(idx, beats, 1)
        period = float(period)
        anchor = float(intercept) % period
    grid = np.arange(anchor, duration, period)
    bar_len = period * beats_per_bar
    bar_anchor = (float(beats[0]) if beats.size else anchor) % bar_len
    bars = np.arange(bar_anchor, duration, bar_len)
    return {"bpm": round(60.0 / period, 2), "vuruslar": [round(float(t), 3) for t in grid],
            "olculer": [round(float(t), 3) for t in bars], "olcu_vurus": beats_per_bar}


def get(song_id: int, audio: Path, bpm_hint: float | None, beats_per_bar: int = 4) -> dict:
    """Önbellekten (ya da hesaplayarak) {sure, tepeler, saniye_basina, bpm, vuruslar, olculer}."""
    st = audio.stat()
    key = f"{VERSION}:{st.st_size}:{int(st.st_mtime)}:{bpm_hint}:{beats_per_bar}"
    cache = storage.waveform_cache(song_id)
    if cache.exists():
        try:
            data = json.loads(cache.read_text())
            if data.get("anahtar") == key:
                return data
        except (OSError, ValueError):
            pass
    pk = peaks(audio)
    data = {"anahtar": key, "saniye_basina": PEAKS_PER_SECOND, "sure": round(len(pk) / PEAKS_PER_SECOND, 3), "tepeler": pk,
            **beat_grid(audio, bpm_hint, beats_per_bar)}
    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")))
    tmp.replace(cache)
    return data


def bars_in(bars: list[float], a: float, b: float) -> list[float]:
    return [t for t in bars if a - 0.05 <= t < b]


def cached(song_id: int) -> dict | None:
    """Önbellekte varsa veriyi döner (hesaplama yapmaz)."""
    cache = storage.waveform_cache(song_id)
    if not cache.exists():
        return None
    try:
        return json.loads(cache.read_text())
    except (OSError, ValueError):
        return None
