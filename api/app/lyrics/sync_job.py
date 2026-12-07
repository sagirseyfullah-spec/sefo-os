"""Otomatik söz senkronu işi.

Konuşma tanıma (faster-whisper) SUNUCUDA yerel çalışır: şarkı hiçbir dış servise gönderilmez ve ücret çıkmaz.
Model dosyası ilk kullanımda bir kez indirilir ve veri klasöründe saklanır.
"""

from __future__ import annotations

import hashlib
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


def _transcribe(audio: Path, cfg: dict, prompt: str | None, duration: float, ctx: Context) -> tuple[list[RecWord], str]:
    """Şarkıdaki söylenen kelimeleri zamanlarıyla bulur."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:  # pragma: no cover - imajda kurulu
        raise PermanentError("Konuşma tanıma bileşeni kurulu değil.") from e

    name = str(cfg.get("model", "small"))
    ctx.progress(5, f"Konuşma tanıma modeli yükleniyor ({name}); ilk seferde indirilir")
    try:
        model = WhisperModel(name, device="cpu", compute_type="int8", download_root=str(models_dir()),
                             cpu_threads=int(cfg.get("islemci_cekirdek", 0) or 0))
    except Exception as e:
        # Ağ sorunu olabilir: kalıcı hata değil, kuyruk yeniden dener.
        raise RuntimeError(f"Konuşma tanıma modeli yüklenemedi/indirilemedi ({name}): {e}") from e

    segments, _info = model.transcribe(
        str(audio), language=str(cfg.get("dil", "tr")) or None, word_timestamps=True,
        vad_filter=bool(cfg.get("sessizlik_filtresi", True)), initial_prompt=prompt,
        condition_on_previous_text=False, beam_size=5,
    )
    words: list[RecWord] = []
    for seg in segments:  # üretici: dinledikçe ilerler
        for w in seg.words or []:
            words.append(RecWord(w.word.strip(), float(w.start), float(w.end)))
        ctx.progress(10 + 80 * min(1.0, seg.end / max(duration, 1.0)), f"Dinleniyor: {int(seg.end)} / {int(duration)} sn")
    return words, name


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
    recognized, model_name = _transcribe(audio, cfg, prompt, duration, ctx)

    ctx.progress(92, "Resmi sözlerle eşleştiriliyor")
    res = align(text, recognized, duration, threshold=float(cfg.get("benzerlik_esigi", 0.6)))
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
    return {"eslesme_orani": res["eslesme_orani"], "taninan_kelime": len(recognized), "uyarilar": res["uyarilar"],
            "elle_duzeltme_korundu": kept_manual}
