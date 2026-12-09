"""Otomatik kalite kontrol (ücretsiz, sunucuda; yapay zekâ kullanılmaz).

Her video Onay Merkezi'ne düşmeden önce ölçülür:
- teknik: çözünürlük, süre, ses var mı, siyah ekran, donuk görüntü, ses yüksekliği
- ses parmak izi: videodaki ses, şarkının seçilen kısmıyla aynı mı ve kayma var mı
- kaynak: kullanılan hazır görüntü dikey kırpıldıktan sonra yeterince keskin mi (çözünürlük)
- yazı: güvenli alan dışına taşıyor mu, yazı tipinde eksik (ör. Türkçe) harf var mı
- sözler: kesitte senkron söz var mı, satır yarıda kesiliyor mu
- benzerlik: aynı şarkının diğer videolarına kare kare ne kadar benziyor, aynı plan/görüntü/kanca

Eşikler Ayarlar > Otomatik kalite kontrol bölümündedir. "Güzel mi" kararını vermez; bu sizin kararınızdır.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import numpy as np

VERSION = 1


def issue(kod: str, mesaj: str, seviye: str = "hata") -> dict:
    return {"kod": kod, "seviye": seviye, "mesaj": mesaj}


# ---- teknik ----

def probe(path: Path) -> dict:
    p = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
                       capture_output=True, text=True, check=True)
    d = json.loads(p.stdout)
    v = next((x for x in d.get("streams", []) if x.get("codec_type") == "video"), {})
    a = next((x for x in d.get("streams", []) if x.get("codec_type") == "audio"), None)
    return {"genislik": int(v.get("width", 0)), "yukseklik": int(v.get("height", 0)),
            "sure": float(d.get("format", {}).get("duration", 0) or 0), "ses": a is not None}


def scan(path: Path, black_px: float = 0.06, freeze_noise_db: float = -50, freeze_min: float = 2.0) -> dict:
    """Tek geçişte siyah ekran, donuk görüntü ve ses yüksekliği ölçer."""
    fc = (f"[0:v]blackdetect=d=0.1:pix_th={black_px},freezedetect=n={freeze_noise_db}dB:d={freeze_min}[v];"
          f"[0:a]ebur128=peak=true[a]")
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
                       "-f", "null", "-"], capture_output=True, text=True)
    err = p.stderr
    black = sum(float(x) for x in re.findall(r"black_duration:\s*([\d.]+)", err))
    freezes = [float(x) for x in re.findall(r"freeze_duration:\s*([\d.]+)", err)]
    # freezedetect video sonuna kadar donuksa süre yazmayabilir: başlangıç var, bitiş yoksa sona kadar sayılır
    starts = [float(x) for x in re.findall(r"freeze_start:\s*([\d.]+)", err)]
    ends = re.findall(r"freeze_end:\s*([\d.]+)", err)
    if len(starts) > len(ends):
        dur = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
        total = int(dur[1]) * 3600 + int(dur[2]) * 60 + float(dur[3]) if dur else 0
        freezes.append(max(0.0, total - starts[-1]))
    summ = err[err.rfind("Summary:"):] if "Summary:" in err else ""
    lufs = re.search(r"I:\s*(-?[\d.]+)\s*LUFS", summ)
    peak = re.search(r"Peak:\s*(-?[\d.]+|-inf)\s*dBFS", summ)
    return {"siyah_saniye": round(black, 2), "en_uzun_donma_saniye": round(max(freezes, default=0.0), 2),
            "lufs": float(lufs[1]) if lufs else None,
            "tepe_dbfs": (float(peak[1]) if peak and peak[1] != "-inf" else None)}


# ---- kare parmak izi (benzerlik) ----

def frame_hashes(path: Path, length: float, n: int = 8) -> list[str]:
    """Videonun n eşit aralıklı karesinin algısal özeti (dHash, 64 bit, onaltılık)."""
    rate = max(0.05, n / max(0.5, length))
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={rate:.5f},scale=9:8:flags=area,format=gray",
                        "-frames:v", str(n), "-f", "rawvideo", "-"], capture_output=True, check=True)
    buf = np.frombuffer(p.stdout, dtype=np.uint8)
    out = []
    for k in range(len(buf) // 72):
        f = buf[k * 72:(k + 1) * 72].reshape(8, 9).astype(np.int16)
        bits = (f[:, 1:] > f[:, :-1]).flatten()
        out.append(f"{int(''.join('1' if b else '0' for b in bits), 2):016x}")
    return out


def distance(a: list[str], b: list[str]) -> float | None:
    """İki videonun ortalama kare farkı (0 = aynı, 64 = tamamen farklı)."""
    k = min(len(a), len(b))
    if k == 0:
        return None
    return float(np.mean([bin(int(a[i], 16) ^ int(b[i], 16)).count("1") for i in range(k)]))


# ---- ses parmak izi ----

def _pcm(path: Path, offset: float, dur: float, sr: int) -> np.ndarray:
    p = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{offset:.3f}", "-t", f"{dur:.3f}", "-i", str(path), "-ac", "1",
                        "-ar", str(sr), "-f", "f32le", "-"], capture_output=True, check=True)
    return np.frombuffer(p.stdout, dtype=np.float32)


def audio_match(video: Path, master: Path, start: float, length: float, head: float = 0.3, tail: float = 1.0) -> dict:
    """Videodaki ses ile şarkının [start, start+length] kısmı: benzerlik (0–1) ve kayma (ms)."""
    import librosa

    sr, hop = 11025, 256
    a, b = _pcm(video, 0, length, sr), _pcm(master, start, length, sr)
    m = min(len(a), len(b))
    if m < sr:
        return {"benzerlik": 0.0, "kayma_ms": None}
    a, b = a[:m], b[:m]
    A = librosa.power_to_db(librosa.feature.melspectrogram(y=a, sr=sr, n_fft=1024, hop_length=hop, n_mels=40), ref=1.0)
    B = librosa.power_to_db(librosa.feature.melspectrogram(y=b, sr=sr, n_fft=1024, hop_length=hop, n_mels=40), ref=1.0)
    # kayma: başlangıç kuvveti eğrilerinin çapraz ilişkisi (±0,5 sn)
    oa = librosa.onset.onset_strength(S=A, sr=sr, hop_length=hop)
    ob = librosa.onset.onset_strength(S=B, sr=sr, hop_length=hop)
    oa, ob = (oa - oa.mean()) / (oa.std() + 1e-9), (ob - ob.mean()) / (ob.std() + 1e-9)
    maxlag = int(0.5 * sr / hop)
    best, lag = -1e9, 0
    for L in range(-maxlag, maxlag + 1):
        x, y = (oa[L:], ob[:len(ob) - L]) if L >= 0 else (oa[:L], ob[-L:])
        if len(x) > 10:
            c = float(np.dot(x, y) / len(x))
            if c > best:
                best, lag = c, L
    # benzerlik: kayma düzeltilip, yumuşatılmış giriş/çıkış hariç, kare başına ortalaması çıkarılmış spektrumların ilişkisi
    if lag >= 0:
        A2, B2 = A[:, lag:], B[:, :B.shape[1] - lag]
    else:
        A2, B2 = A[:, :lag], B[:, -lag:]
    i0, i1 = int(head * sr / hop), A2.shape[1] - int(tail * sr / hop)
    if i1 - i0 < 10:
        i0, i1 = 0, A2.shape[1]
    A2, B2 = A2[:, i0:i1], B2[:, i0:i1]
    # Hem kare başına (ses yüksekliği) hem bant başına (genel tını eğimi) ortalama çıkarılır: yalnızca zamanla
    # değişen müzikal desen karşılaştırılır; aksi halde her müzik/gürültü "benzer" görünür.
    A2 = A2 - A2.mean(axis=0, keepdims=True)
    B2 = B2 - B2.mean(axis=0, keepdims=True)
    A2 = A2 - A2.mean(axis=1, keepdims=True)
    B2 = B2 - B2.mean(axis=1, keepdims=True)
    score = float((A2 * B2).sum() / (np.sqrt((A2 ** 2).sum() * (B2 ** 2).sum()) + 1e-9))
    return {"benzerlik": round(max(0.0, score), 3), "kayma_ms": round(lag * hop / sr * 1000)}


# ---- yazı: güvenli alan ve eksik harf ----

def _events(ass_text: str) -> list[tuple[float, float]]:
    def t(x: str) -> float:
        h, m, s = x.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    out = []
    for line in ass_text.splitlines():
        if line.startswith("Dialogue:"):
            parts = line.split(",", 9)
            out.append((t(parts[1]), t(parts[2])))
    return out


def text_check(ass_file: Path, fonts_dir: Path, length: float, w: int, h: int, safe: dict, tol_pct: float,
               filter_path) -> dict:
    """Yazıyı mor zemine çizer; güvenli alan dışına düşen yazı pikselini ve yazı tipinde bulunmayan harfleri bulur."""
    ev = _events(ass_file.read_text(encoding="utf-8"))
    if not ev:
        return {"disari_piksel": 0, "eksik_harfler": [], "ornek": 0}
    times = sorted({round(min(length - 0.05, max(0.0, (a + b) / 2)), 1) for a, b in ev})
    if len(times) > 12:
        times = [times[int(i * len(times) / 12)] for i in range(12)]
    rate = 10
    W = 540   # ölçüm sabit boyutta yapılır (yazı oranları çıktı boyutundan bağımsız)
    H = int(round(W * h / w / 2) * 2)
    sel = "+".join(f"eq(n\\,{int(round(t * rate))})" for t in times)
    vf = f"ass=filename='{filter_path(ass_file)}':fontsdir='{filter_path(fonts_dir)}',select='{sel}'"
    p = subprocess.run(["ffmpeg", "-v", "verbose", "-f", "lavfi", "-i", f"color=c=0xFF00FF:s={W}x{H}:r={rate}:d={length:.3f}",
                        "-vf", vf, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True)
    err = p.stderr.decode("utf-8", "replace")
    missing = sorted({chr(int(x, 16)) for x in re.findall(r"Glyph 0x([0-9A-Fa-f]+) not found", err)})
    frames = np.frombuffer(p.stdout, dtype=np.uint8)
    n = len(frames) // (W * H * 3)
    if n == 0:
        return {"disari_piksel": 0, "eksik_harfler": missing, "ornek": 0}
    fr = frames[:n * W * H * 3].reshape(n, H, W, 3).astype(np.int16)
    ink = (np.abs(fr - np.array([255, 0, 255], dtype=np.int16)).max(axis=3) > 48)
    tol = tol_pct / 100
    x0 = int(W * max(0.0, float(safe.get("sol_yuzde", 6)) / 100 - tol))
    x1 = int(W * min(1.0, 1 - float(safe.get("sag_yuzde", 14)) / 100 + tol))
    y0 = int(H * max(0.0, float(safe.get("ust_yuzde", 12)) / 100 - tol))
    y1 = int(H * min(1.0, 1 - float(safe.get("alt_yuzde", 22)) / 100 + tol))
    inside = np.zeros((H, W), dtype=bool)
    inside[y0:y1, x0:x1] = True
    outside = int((ink & ~inside).sum())
    return {"disari_piksel": outside, "eksik_harfler": missing, "ornek": n}


# ---- kaynak çözünürlüğü ----

def effective_height(src_w: int, src_h: int, w: int, h: int) -> int:
    """Kaynak w×h dikey kadraja kırpıldığında kullanılan yüksekliği (piksel)."""
    if src_w <= 0 or src_h <= 0:
        return 0
    return int(min(src_h, src_w * h / w))


# ---- karar ----

def evaluate(*, info: dict, scanned: dict, audio: dict | None, text: dict | None, sources: list[dict], lyrics: dict,
             similar: list[dict], expected: dict, cfg: dict) -> dict:
    """Ölçümlerden sorun listesi ve geçti/kaldı kararı üretir (saf işlev; testlenebilir)."""
    out = []
    W, H, L = expected["genislik"], expected["yukseklik"], expected["sure"]
    if (info["genislik"], info["yukseklik"]) != (W, H):
        out.append(issue("cozunurluk", f"Çözünürlük {info['genislik']}×{info['yukseklik']} (beklenen {W}×{H})"))
    if abs(info["sure"] - L) > float(cfg.get("sure_toleransi_saniye", 0.25)):
        out.append(issue("sure", f"Süre {info['sure']:.2f} sn (beklenen {L:.2f} sn)"))
    if not info["ses"]:
        out.append(issue("ses_yok", "Videoda ses yok"))
    if scanned["siyah_saniye"] > float(cfg.get("siyah_kare_en_fazla_saniye", 0.6)):
        out.append(issue("siyah_kare", f"{scanned['siyah_saniye']:.1f} sn siyah ekran var"))
    if scanned["en_uzun_donma_saniye"] > float(cfg.get("donma_en_fazla_saniye", 4)):
        out.append(issue("donuk_goruntu", f"Görüntü {scanned['en_uzun_donma_saniye']:.1f} sn donuk kalıyor"))
    target = expected.get("lufs")
    if scanned["lufs"] is not None and target is not None and abs(scanned["lufs"] - target) > float(cfg.get("ses_lufs_toleransi", 2)):
        out.append(issue("ses_yuksekligi", f"Ses yüksekliği {scanned['lufs']:.1f} LUFS (hedef {target:g})", "uyari"))
    if audio is not None:
        if audio["benzerlik"] < float(cfg.get("ses_eslesme_esigi", 0.7)):
            out.append(issue("ses_eslesmedi", f"Videodaki ses şarkının bu kısmıyla eşleşmiyor (benzerlik {audio['benzerlik']:.2f})"))
        elif audio["kayma_ms"] is not None and abs(audio["kayma_ms"]) > float(cfg.get("ses_kayma_en_fazla_ms", 80)):
            out.append(issue("ses_kaymasi", f"Ses {audio['kayma_ms']} ms kaymış"))
    min_h = int(H * float(cfg.get("kaynak_en_dusuk_yuzde", 37.5)) / 100)
    low = [x for x in sources if 0 < x["etkin_yukseklik"] < min_h]
    if low:
        out.append(issue("dusuk_kaynak", f"{len(low)} hazır görüntü düşük çözünürlüklü (en düşük {min(x['etkin_yukseklik'] for x in low)} px); "
                                         "video bulanık görünebilir"))
    if text is not None:
        if text["eksik_harfler"]:
            out.append(issue("eksik_harf", "Yazı tipinde olmayan harfler: " + " ".join(text["eksik_harfler"])))
        if text["disari_piksel"] > 40:
            out.append(issue("yazi_tasiyor", "Yazı güvenli alanın dışına taşıyor (Instagram/TikTok düğmeleri ya da açıklama altında kalabilir)"))
    if lyrics.get("beklenen") and not lyrics.get("satir"):
        out.append(issue("soz_yok", "Bu kesitte senkron söz bulunamadı; videoda söz görünmüyor", "uyari"))
    if lyrics.get("yarida"):
        out.append(issue("soz_yarida", f"{lyrics['yarida']} söz satırı kesit sınırında yarıda kesiliyor", "uyari"))
    if lyrics.get("eski"):
        out.append(issue("soz_senkron_eski", "Sözler değişmiş, senkron eski olabilir", "uyari"))
    thr = float(cfg.get("benzerlik_esigi", 8))
    for o in similar:
        if o.get("ayni_plan"):
            out.append(issue("ayni_plan", f"#{o['id']} ile aynı plan ve aynı görüntüler"))
        elif o.get("mesafe") is not None and o["mesafe"] <= thr:
            out.append(issue("cok_benzer", f"#{o['id']} numaralı videoya çok benziyor (fark {o['mesafe']:.1f}/64)"))
        if o.get("ayni_kanca"):
            out.append(issue("ayni_kanca", f"#{o['id']} ile aynı kanca yazısı (başka fikir)", "uyari"))
    return {"surum": VERSION, "gecti": not any(i["seviye"] == "hata" for i in out), "sorunlar": out}
