"""Müzik kütüphanesi: dosya adından şarkı adı, çalışma kopyası ve analiz işi."""

import re
import subprocess
from pathlib import Path

import soundfile as sf
from sqlalchemy import delete

from . import settings_store, storage
from .audio.analysis import analyze, short_form_suggestions
from .db import session_scope
from .jobs.handlers import Context, PermanentError, handler
from .models import Song, SongSection

_NOISE = r"(final|master(ed)?|mastering|mix(ed)?|mixdown|bounce|export|edit|wav|v\d+|\d{2}bit|\d+k(hz)?|24bit|16bit|son|yeni)"


def title_from_filename(filename: str, artist: str = "SEFO") -> str:
    """'01 - SEFO - Gece Yarısı (Master) v2.wav' → 'Gece Yarısı'"""
    name = Path(filename).stem
    name = name.replace("_", " ")
    name = re.sub(r"\[[^\]]*\]", " ", name)                                   # [24bit 48k]
    name = re.sub(rf"\(\s*[^)]*\b{_NOISE}\b[^)]*\)", " ", name, flags=re.I)    # (Master), (Final Mix)
    name = re.sub(r"^\s*\d{1,3}\s*[-.)]\s*", "", name)                       # 01 - / 03.
    if artist:
        name = re.sub(rf"^\s*{re.escape(artist)}\s*[-–—:]\s*", "", name, flags=re.I)
        name = re.sub(rf"\s*[-–—]\s*{re.escape(artist)}\s*$", "", name, flags=re.I)
    words = name.split()
    while words and re.fullmatch(_NOISE, words[-1], flags=re.I):            # … FINAL MASTER v2
        words.pop()
    name = " ".join(words).strip(" -–—.")
    return name or Path(filename).stem


def wav_info(path: Path) -> dict:
    """WAV olduğunu doğrular; değilse kalıcı hata verir."""
    try:
        info = sf.info(str(path))
    except Exception as e:  # noqa: BLE001
        raise PermanentError(f"Dosya okunabilir bir WAV değil: {e}") from e
    if info.format != "WAV" and info.format != "WAVEX" and info.format != "RF64":
        raise PermanentError(f"Dosya WAV değil (biçim: {info.format})")
    return {"sample_rate": info.samplerate, "channels": info.channels, "duration": info.duration}


def _mark_failed_song(payload: dict) -> None:
    with session_scope() as s:
        song = s.get(Song, int(payload["sarki_id"]))
        if song is not None:
            song.status = "hata"


@handler("sarki_hazirla", "Şarkı analizi", on_final_failure=_mark_failed_song)
def prepare_song(ctx: Context) -> dict:
    song_id = int(ctx.payload["sarki_id"])
    with session_scope() as s:
        song = s.get(Song, song_id)
        if song is None:
            raise PermanentError("Şarkı bulunamadı")
        master = Path(song.master_path)
        kbps = int(settings_store.get(s, "muzik.calisma_kopyasi_kbps", 256))
        min_len = float(settings_store.get(s, "muzik.kisa_video_en_kisa_saniye", 12))
        max_len = float(settings_store.get(s, "muzik.kisa_video_en_uzun_saniye", 30))
    if not master.exists():
        raise PermanentError("Orijinal WAV dosyası bulunamadı")

    ctx.progress(5, "Çalışma kopyası oluşturuluyor")
    out = storage.working_song(song_id)
    tmp = out.with_suffix(".tmp.m4a")
    # Orijinal yalnızca OKUNUR; çıktı ayrı dosyaya yazılır.
    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(master), "-vn", "-c:a", "aac", "-b:a", f"{kbps}k",
         "-ar", "48000", "-movflags", "+faststart", str(tmp)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg hatası: {proc.stderr[-2000:]}")
    tmp.replace(out)

    ctx.progress(30, "Tempo, ton ve bölümler analiz ediliyor")
    result = analyze(str(master))
    result.kisa_video_onerileri = short_form_suggestions(result.bolumler, result.sure, min_len, max_len)
    ctx.progress(90, "Sonuçlar kaydediliyor")

    with session_scope() as s:
        song = s.get(Song, song_id)
        corrected = set(song.corrected or [])
        song.working_path = str(out)
        song.duration = result.sure
        if "bpm" not in corrected:
            song.bpm = result.bpm
        if "musical_key" not in corrected:
            song.musical_key = result.ton
        song.analysis = {
            "ton_tr": result.ton_tr, "ton_guveni": result.ton_guveni, "bpm_tahmini": result.bpm,
            "ton_tahmini": result.ton, "enerji_egrisi": result.enerji_egrisi,
            "kisa_video_onerileri": result.kisa_video_onerileri, "uyarilar": result.uyarilar,
            "bolum_tahmini": [vars(b) for b in result.bolumler], "surum": 1,
        }
        if "bolumler" not in corrected:
            s.execute(delete(SongSection).where(SongSection.song_id == song_id))
            for b in result.bolumler:
                s.add(SongSection(song_id=song_id, kind=b.tur, start=b.baslangic, end=b.bitis, energy=b.enerji, source="yz"))
        song.status = "hazir"
    return {"bpm": result.bpm, "ton": result.ton, "bolum_sayisi": len(result.bolumler), "uyarilar": result.uyarilar}
