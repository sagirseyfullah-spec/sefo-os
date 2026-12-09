"""Otomatik söz senkronu işi.

Konuşma tanıma (faster-whisper) SUNUCUDA yerel çalışır: şarkı hiçbir dış servise gönderilmez ve ücret çıkmaz.
Model dosyası ilk kullanımda bir kez indirilir ve veri klasöründe saklanır.
"""

from __future__ import annotations

import hashlib
import subprocess
import tempfile
from pathlib import Path

from ..config import env
from ..db import session_scope
from ..jobs.handlers import Context, PermanentError, handler
from ..models import Lyrics, LyricsSync, Song
from .. import settings_store
from .align import RecWord, align, parse_lines


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def models_dir() -> Path:
    p = Path(env().data_dir) / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _load_model(cfg: dict, ctx: Context, name: str | None = None):
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:  # pragma: no cover - imajda kurulu
        raise PermanentError("Konuşma tanıma bileşeni kurulu değil.") from e
    name = name or str(cfg.get("model", "small"))
    ctx.progress(5, f"Konuşma tanıma modeli yükleniyor ({name}); ilk seferde indirilir")
    try:
        return WhisperModel(name, device="cpu", compute_type="int8", download_root=str(models_dir()),
                            cpu_threads=int(cfg.get("islemci_cekirdek", 0) or 0)), name
    except Exception as e:
        # Ağ sorunu olabilir: kalıcı hata değil, kuyruk yeniden dener.
        raise RuntimeError(f"Konuşma tanıma modeli yüklenemedi/indirilemedi ({name}): {e}") from e


def _words(model, audio: Path, cfg: dict, prompt: str | None, vad: bool, offset: float = 0.0,
           on_segment=None) -> list[RecWord]:
    segments, _info = model.transcribe(
        str(audio), language=str(cfg.get("dil", "tr")) or None, word_timestamps=True,
        vad_filter=vad, initial_prompt=prompt, condition_on_previous_text=False, beam_size=5,
    )
    words: list[RecWord] = []
    for seg in segments:  # üretici: dinledikçe ilerler
        for w in seg.words or []:
            words.append(RecWord(w.word.strip(), float(w.start) + offset, float(w.end) + offset))
        if on_segment:
            on_segment(seg.end)
    return words


def _transcribe(audio: Path, cfg: dict, prompt: str | None, duration: float, ctx: Context):
    """Şarkıdaki söylenen kelimeleri zamanlarıyla bulur. (kelimeler, model adı, model) döner."""
    model, name = _load_model(cfg, ctx)
    words = _words(model, audio, cfg, prompt, bool(cfg.get("sessizlik_filtresi", True)),
                   on_segment=lambda e: ctx.progress(10 + 70 * min(1.0, e / max(duration, 1.0)),
                                                     f"Dinleniyor: {int(e)} / {int(duration)} sn"))
    return words, name, model


def weak_lines(satirlar: list[dict], threshold: float) -> list[int]:
    """Kelimelerinin çoğu sesle kesin eşleşmemiş (tahmini zamanlanmış) satırlar."""
    out = []
    for i, ln in enumerate(satirlar):
        kel = ln.get("kelimeler") or []
        if kel and sum(1 for k in kel if k.get("kesin")) / len(kel) < threshold:
            out.append(i)
    return out


def status(text: str, row, threshold: float = 0.5) -> dict:
    """Şarkının söz durumu (listede renkli rozet): yok | senkron_yok | eski | kontrol | hazir."""
    if not parse_lines(text):
        return {"durum": "yok", "yazi": "Söz yok", "kontrol": []}
    if row is None or not row.lines:
        return {"durum": "senkron_yok", "yazi": "Söz var · senkron yok", "kontrol": []}
    if row.text_sha256 != text_sha(text):
        return {"durum": "eski", "yazi": "Sözler değişti · senkron eski", "kontrol": []}
    weak = [] if row.source == "elle" else weak_lines(row.lines, threshold)   # elle düzeltilen senkron kontrol edilmiş sayılır
    if weak:
        return {"durum": "kontrol", "yazi": f"Senkron hazır · {len(weak)} satıra göz atın", "kontrol": [i + 1 for i in weak]}
    return {"durum": "hazir", "yazi": "Sözler hazır", "kontrol": []}


def _windows(satirlar: list[dict], idx: list[int], pad: float, duration: float,
             max_len: float = 90.0) -> list[tuple[float, float, list[int]]]:
    """Şüpheli satırların yeniden dinlenecek aralıkları: önceki emin satırın bitişinden sonraki emin satırın başına kadar
    (şüpheli satırın tahmini yeri yanlış olabilir; gerçek yeri bu aralıktadır). Bitişik şüpheli satırlar tek aralıkta."""
    weak = set(idx)
    groups: list[list[int]] = []
    for i in sorted(weak):
        if groups and i == groups[-1][-1] + 1:
            groups[-1].append(i)
        else:
            groups.append([i])
    wins = []
    for g in groups:
        before = [j for j in range(g[0] - 1, -1, -1) if j not in weak]
        after = [j for j in range(g[-1] + 1, len(satirlar)) if j not in weak]
        a = float(satirlar[before[0]]["bitis"]) if before else 0.0
        b = float(satirlar[after[0]]["baslangic"]) if after else duration
        a, b = max(0.0, a - pad), min(duration, b + pad)
        if b - a > max_len:   # çok uzun aralık: satırların tahmini yerinin çevresiyle sınırla
            mid = (float(satirlar[g[0]]["baslangic"]) + float(satirlar[g[-1]]["bitis"])) / 2
            a, b = max(a, mid - max_len / 2), min(b, mid + max_len / 2)
        wins.append((a, b, g))
    return wins


def _gaps(rec: list[RecWord], duration: float, min_gap: float, max_len: float) -> list[tuple[float, float]]:
    """Hiç kelime tanınmamış, min_gap saniyeden uzun aralıklar (uzunsa max_len parçalara bölünür)."""
    out = []
    times = sorted(rec, key=lambda r: r.start)
    cur = 0.0
    spans = []
    for r in times:
        if r.start - cur >= min_gap:
            spans.append((cur, r.start))
        cur = max(cur, r.end)
    if duration - cur >= min_gap:
        spans.append((cur, duration))
    for a, b in spans:
        while b - a > max_len:
            out.append((a, a + max_len))
            a += max_len
        out.append((a, b))
    return out


def _merge(wins: list[tuple[float, float, list[int]]]) -> list[tuple[float, float, list[int]]]:
    out: list[tuple[float, float, list[int]]] = []
    for a, b, idx in sorted(wins, key=lambda w: w[0]):
        if out and a <= out[-1][1] and b - out[-1][0] <= 120:
            out[-1] = (out[-1][0], max(b, out[-1][1]), sorted({*out[-1][2], *idx}))
        else:
            out.append((a, b, list(idx)))
    return out


def second_pass(audio: Path, text: str, recognized: list[RecWord], res: dict, cfg: dict, duration: float,
                ctx: Context, transcribe_window) -> tuple[dict, list[RecWord], int]:
    """Zayıf satırları, o bölüm kesilip satırın sözleri ipucu verilerek yeniden dinler.
    Eşleşme artarsa yeni sonuç kullanılır. Dönüş: (sonuç, tanınan kelimeler, düzelen satır sayısı)."""
    thr = float(cfg.get("satir_kontrol_esigi", 0.5))
    weak = weak_lines(res["satirlar"], thr)
    if not weak or not cfg.get("ikinci_gecis", True):
        return res, recognized, 0
    max_len = float(cfg.get("ikinci_gecis_azami_saniye", 90))
    wins = _windows(res["satirlar"], weak, float(cfg.get("ikinci_gecis_pay_saniye", 1.5)), duration, max_len)
    # İlk dinlemenin hiç kelime duymadığı uzun boşluklar (yüksek müzik altında kalan vokal) da yeniden dinlenir.
    gaps = _gaps(recognized, duration, float(cfg.get("ikinci_gecis_bosluk_saniye", 6)), max_len)
    wins = _merge([*wins, *((a, b, weak) for a, b in gaps)])[: int(cfg.get("ikinci_gecis_azami_bolum", 12))]
    lines = parse_lines(text)
    rec = list(recognized)
    for n, (a, b, idxs) in enumerate(wins):
        ctx.progress(82 + 10 * n / max(1, len(wins)), f"Şüpheli satırlar yeniden dinleniyor ({n + 1}/{len(wins)})")
        hint = " ".join(lines[i] for i in idxs)[:400]
        new = transcribe_window(audio, a, b, hint)
        if new:
            # Önceki dinlemede bu aralıkta duyulanlar yeni (daha dikkatli) dinlemeyle değiştirilir.
            rec = [r for r in rec if not (a <= r.start < b)] + [r for r in new if a <= r.start < b]
            rec.sort(key=lambda r: r.start)
    cand = align(text, rec, duration, threshold=float(cfg.get("benzerlik_esigi", 0.6)))
    if cand["eslesme_orani"] <= res["eslesme_orani"]:
        return res, recognized, 0
    fixed = len(set(weak) - set(weak_lines(cand["satirlar"], thr)))
    return cand, rec, fixed


def _transcribe_window(model, audio: Path, a: float, b: float, hint: str, cfg: dict) -> list[RecWord]:
    with tempfile.TemporaryDirectory() as d:
        part = Path(d) / "bolum.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(audio),
                        "-ac", "1", "-ar", "16000", str(part)], check=True, capture_output=True)
        # Kısa bölümde sessizlik filtresi kapalı: bölümün tamamı dinlenir.
        return _words(model, part, cfg, hint, False, offset=a)


@handler("soz_senkron", "Söz senkronu")
def sync_lyrics(ctx: Context) -> dict:
    song_id = int(ctx.payload["sarki_id"])
    with session_scope() as s:
        song = s.get(Song, song_id)
        if song is None:
            raise PermanentError("Şarkı bulunamadı")
        lyr = s.get(Lyrics, song_id)
        text = lyr.text if lyr else ""
        if not parse_lines(text):
            raise PermanentError("Önce resmi sözleri girin.")
        if not song.working_path or not Path(song.working_path).exists():
            raise PermanentError("Şarkının analizi bitmeden senkron yapılamaz.")
        audio, duration = Path(song.working_path), float(song.duration or 0)
        cfg = settings_store.get_section(s, "soz_senkron")

    prompt = None
    if cfg.get("sozleri_ipucu_olarak_ver", True):
        prompt = " ".join(parse_lines(text))[:400]
    recognized, model_name, model = _transcribe(audio, cfg, prompt, duration, ctx)

    ctx.progress(80, "Resmi sözlerle eşleştiriliyor")
    res = align(text, recognized, duration, threshold=float(cfg.get("benzerlik_esigi", 0.6)))
    first_ratio = res["eslesme_orani"]
    res, recognized, fixed = second_pass(audio, text, recognized, res, cfg, duration, ctx,
                                         lambda au, a, b, hint: _transcribe_window(model, au, a, b, hint, cfg))
    still = weak_lines(res["satirlar"], float(cfg.get("satir_kontrol_esigi", 0.5)))
    sha = text_sha(text)

    with session_scope() as s:
        row = s.get(LyricsSync, song_id)
        lyr = s.get(Lyrics, song_id)
        if lyr is None or text_sha(lyr.text) != sha:
            raise PermanentError("Senkron sürerken sözler değişti; yeniden başlatın.")
        if row is None:
            row = LyricsSync(song_id=song_id, text_sha256=sha, lines=res["satirlar"], source="yz")
            s.add(row)
        elif row.source != "elle" or row.text_sha256 != sha:
            row.lines, row.source, row.text_sha256 = res["satirlar"], "yz", sha
        row.ai_lines, row.ai_text_sha256 = res["satirlar"], sha
        row.match_ratio, row.model, row.updated_by = res["eslesme_orani"], model_name, "otomatik"
        kept_manual = row.source == "elle"
    return {"eslesme_orani": res["eslesme_orani"], "ilk_eslesme_orani": first_ratio, "duzelen_satir": fixed,
            "kontrol_edilecek_satirlar": [i + 1 for i in still], "taninan_kelime": len(recognized),
            "uyarilar": res["uyarilar"], "elle_duzeltme_korundu": kept_manual}
