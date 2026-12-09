"""Şarkı videosunu üretir: Pixabay görüntüleri vuruşlara göre kesilir, stüdyo sesi ve senkron sözler eklenir.

Ücretsizdir (Pixabay ücretsiz, işlem sunucuda). Orijinal şarkı dosyası yalnızca okunur.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from sqlalchemy import select

from .. import settings_store, storage
from ..db import session_scope
from ..jobs.handlers import Context, PermanentError, handler
from ..media import _run_ffmpeg
from ..models import LyricsSync, Song, SongVideo, StylePreset
from . import lyrics_ass, pixabay, segment

FONTS_DIR = Path(__file__).resolve().parents[2] / "fonts"


def beat_times(audio: Path, start: float, length: float, bpm_hint: float | None) -> list[float]:
    """Kesit içindeki vuruş zamanları (kesit başına göre)."""
    import librosa

    y, sr = librosa.load(str(audio), sr=22050, mono=True, offset=start, duration=length)
    if y.size < sr:
        return []
    kw = {"start_bpm": float(bpm_hint)} if bpm_hint else {}
    _, beats = librosa.beat.beat_track(y=y, sr=sr, units="time", **kw)
    return [float(b) for b in np.atleast_1d(beats)]


def cut_points(beats: list[float], length: float, every: int, min_shot: float, fallback_bpm: float | None) -> list[float]:
    """Görüntü değişim anları: 0, her N vuruş, sonu. Çok kısa planlar birleştirilir."""
    if len(beats) < 2:
        period = 60.0 / (fallback_bpm or 100.0)
        beats = list(np.arange(0.0, length, period))
    pts = [0.0] + [b for b in beats[every::every] if 0 < b < length]
    out = [0.0]
    for p in pts[1:]:
        if p - out[-1] >= min_shot:
            out.append(p)
    if length - out[-1] < min_shot and len(out) > 1:
        out.pop()
    return out + [length]


def plan_shots(cuts: list[float], clips: list[dict]) -> list[dict]:
    """Her plana bir hazır video ve başlangıç noktası atar (aynı video arka arkaya gelmez, farklı yerlerinden alınır)."""
    shots, uses = [], {}
    for i in range(len(cuts) - 1):
        d = cuts[i + 1] - cuts[i]
        c = clips[i % len(clips)]
        k = uses.get(c["id"], 0)
        uses[c["id"]] = k + 1
        room = max(0.0, c["sure"] - d - 0.6)
        offset = 0.3 + (room * ((k * 0.37) % 1.0) if room > 0 else 0.0)
        shots.append({"klip": c, "baslangic": round(offset, 3), "sure": round(d, 3)})
    return shots


def _filter_path(p: Path) -> str:
    return str(p).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def assemble(shots: list[dict], audio: Path, a_start: float, length: float, ass_file: Path, out: Path, rc: dict,
             fade_in: float, fade_out: float, ctx: Context, p0: float, span: float) -> None:
    w, h, fps = int(rc.get("genislik", 1080)), int(rc.get("yukseklik", 1920)), int(rc.get("fps", 30))
    crf, lufs = int(rc.get("video_kalite_crf", 18)), float(rc.get("ses_hedef_lufs", -14))
    args: list[str] = []
    parts = []
    for i, sh in enumerate(shots):
        # Görüntü yetmezse döngüye girer (kısa hazır videolar için)
        args += ["-stream_loop", "-1", "-ss", f"{sh['baslangic']:.3f}", "-t", f"{sh['sure'] + 0.1:.3f}", "-i", str(sh["klip"]["yol"])]
        parts.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={fps},"
                     f"format=yuv420p,trim=duration={sh['sure']:.3f},setpts=PTS-STARTPTS[v{i}]")
    ai = len(shots)
    args += ["-ss", f"{a_start:.3f}", "-t", f"{length:.3f}", "-i", str(audio)]
    concat = "".join(f"[v{i}]" for i in range(len(shots))) + f"concat=n={len(shots)}:v=1:a=0[vc]"
    subs = f"[vc]ass=filename='{_filter_path(ass_file)}':fontsdir='{_filter_path(FONTS_DIR)}'[vo]"
    af = (f"[{ai}:a]loudnorm=I={lufs}:TP=-1.5:LRA=11,afade=t=in:d={fade_in:.3f},"
          f"afade=t=out:st={max(0.0, length - fade_out):.3f}:d={fade_out:.3f},aresample=48000[ao]")
    fc = ";".join([*parts, concat, subs, af])
    args += ["-filter_complex", fc, "-map", "[vo]", "-map", "[ao]", "-t", f"{length:.3f}",
             "-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-profile:v", "high", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-movflags", "+faststart"]
    tmp = out.with_suffix(".tmp.mp4")
    _run_ffmpeg([*args, str(tmp)], length, ctx, p0, span, "Video birleştiriliyor")
    tmp.replace(out)


def gather_footage(keywords: list[str], allow_people: bool, per_query: int, max_clips: int, ctx: Context,
                   exclude: set[int] | None = None) -> list[dict]:
    """Arama kelimelerinden sırayla birer video alarak çeşitli bir set toplar ve indirir."""
    exclude = set(exclude or [])
    pools = []
    for kw in keywords:
        try:
            pools.append(pixabay.search(kw, per_page=per_query, allow_people=allow_people))
        except pixabay.PixabayError as e:
            if "anahtar" in str(e):
                raise PermanentError(str(e)) from e
            raise
    chosen, seen = [], set(exclude)
    depth = 0
    while len(chosen) < max_clips and any(depth < len(p) for p in pools):
        for p, kw in zip(pools, keywords):
            if depth < len(p) and p[depth]["id"] not in seen and len(chosen) < max_clips:
                seen.add(p[depth]["id"])
                chosen.append({**p[depth], "arama": kw})
        depth += 1
    if not chosen:
        raise PermanentError("Bu arama kelimeleriyle uygun telifsiz video bulunamadı; fikirdeki kelimeleri değiştirin")
    for i, c in enumerate(chosen):
        ctx.progress(12 + 30 * i / len(chosen), f"Telifsiz görüntüler indiriliyor ({i + 1}/{len(chosen)})")
        c["yol"] = str(pixabay.download(c))
    return chosen


def _mark_failed(payload: dict) -> None:
    with session_scope() as s:
        v = s.get(SongVideo, int(payload["video_id"]))
        if v and v.status == "uretiliyor":
            v.status = "hata"


@handler("sarki_videosu_uret", "Şarkı videosu üretimi", on_final_failure=_mark_failed)
def produce(ctx: Context) -> dict:
    vid = int(ctx.payload["video_id"])
    with session_scope() as s:
        v = s.get(SongVideo, vid)
        if v is None:
            raise PermanentError("Video taslağı bulunamadı")
        if not v.concept:
            raise PermanentError("Önce bir fikir seçin")
        song = s.get(Song, v.song_id)
        audio = Path(song.master_path)
        bpm = float(song.bpm) if song.bpm else None
        sync = s.get(LyricsSync, song.id)
        lines = segment.lines_in(sync.lines if sync else [], v.start, v.end)
        preset = s.get(StylePreset, v.style_preset_id) if v.style_preset_id else None
        if preset is None:
            name = (v.concept or {}).get("stil_adi")
            preset = s.scalar(select(StylePreset).where(StylePreset.kind == "soz", StylePreset.name == name)) or \
                s.scalar(select(StylePreset).where(StylePreset.kind == "soz").order_by(StylePreset.id))
        style = dict(preset.params) if preset else {}
        style_name = preset.name if preset else "(varsayılan)"
        cfg = settings_store.get_section(s, "sarki_videosu")
        rc = settings_store.get_section(s, "render")
        safe = settings_store.get_section(s, "guvenli_alan")
        concept = dict(v.concept)
        start, end = float(v.start), float(v.end)
        old = [p for p in (v.output_path, v.thumb_path) if p]
        prev_ids = {int(f["id"]) for f in (v.footage or []) if f.get("id")} if ctx.payload.get("yeni_goruntu") else set()
    if not audio.exists():
        raise PermanentError("Şarkının orijinal dosyası bulunamadı")
    length = end - start
    w, h = int(rc.get("genislik", 1080)), int(rc.get("yukseklik", 1920))

    ctx.progress(3, "Vuruşlar bulunuyor")
    beats = beat_times(audio, start, length, bpm)
    every = int(concept.get("kesme_vurus") or cfg.get("varsayilan_kesme_vurus", 4))
    cuts = cut_points(beats, length, max(1, every), float(cfg.get("en_kisa_plan_saniye", 0.8)), bpm)

    keywords = [k for k in concept.get("arama_kelimeleri", []) if k.strip()] or ["city lights night"]
    clips = gather_footage(keywords, bool(cfg.get("insan_olabilir", True)), int(cfg.get("arama_basina_sonuc", 20)),
                           max(1, min(int(cfg.get("azami_farkli_video", 8)), len(cuts) - 1)), ctx, prev_ids)
    shots = plan_shots(cuts, clips)

    ctx.progress(45, "Sözler hazırlanıyor")
    ass = lyrics_ass.build(lines, start, end, style, w, h, safe, hook_text=concept.get("kanca_yazisi", ""),
                           hook_seconds=float(cfg.get("kanca_yazisi_saniye", 2.5)))
    ass_file = storage.song_video_dir() / f"sarki_video_{vid}.ass"
    ass_file.write_text(ass, encoding="utf-8")

    out = storage.song_video_output(vid)
    try:
        assemble(shots, audio, start, length, ass_file, out, rc, float(cfg.get("ses_giris_yumusatma_saniye", 0.05)),
                 float(cfg.get("ses_cikis_yumusatma_saniye", 0.6)), ctx, 48, 48)
    finally:
        ass_file.unlink(missing_ok=True)
    th = storage.song_video_thumb(vid)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(min(3.0, length / 2)), "-i", str(out), "-frames:v", "1",
                    "-vf", "scale=-2:640", "-q:v", "4", str(th)], check=True, capture_output=True)
    for p in old:
        if p not in (str(out), str(th)):
            Path(p).unlink(missing_ok=True)
    credits = [{"id": c["id"], "kaynak": "Pixabay", "kullanici": c["kullanici"], "sayfa": c["sayfa"], "arama": c["arama"]}
               for c in clips]
    with session_scope() as s:
        v = s.get(SongVideo, vid)
        v.output_path, v.thumb_path, v.footage, v.status, v.error = str(out), str(th), credits, "hazir", None
        v.output_info = {"boyut": out.stat().st_size, "sure": round(length, 2), "plan_sayisi": len(shots),
                         "vurus_sayisi": len(beats), "stil": style_name, "soz_satiri": len(lines)}
        v.decision_note, v.decided_by, v.decided_at = None, None, None
    return {"plan": len(shots), "goruntu": len(clips)}
