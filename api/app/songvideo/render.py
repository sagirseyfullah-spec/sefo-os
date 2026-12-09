"""Şarkı videosunu üretir: Pixabay görüntüleri vuruşlara göre kesilir, stüdyo sesi ve senkron sözler eklenir.

Ücretsizdir (Pixabay ücretsiz, işlem sunucuda). Orijinal şarkı dosyası yalnızca okunur.
"""

from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sqlalchemy import select

from .. import settings_store, storage
from ..db import session_scope
from ..jobs.handlers import Context, PermanentError, handler
from ..media import _run_ffmpeg
from ..models import LyricsSync, ProductionItem, Song, StylePreset
from . import concepts, lyrics_ass, pixabay, project, segment, waveform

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


def cut_points_bars(bars: list[float], length: float, n: int, min_shot: float, bar_len: float) -> list[float]:
    """Ölçüye göre görüntü değişim anları (kesit başına göre). n = kaç ölçüde bir; 0 = hiç değişmez.

    bars: kesit içindeki ölçü başları. Kesit bir ölçünün ortasında başlıyorsa ilk görüntü o yarım ölçüyü de kapsar."""
    if n <= 0:
        return [0.0, length]
    if len(bars) < 2:
        first = 0.0
        bars = list(np.arange(first, length, bar_len))
    pts = [b for b in bars[n::n] if 0 < b < length]
    out = [0.0]
    for p in pts:
        if p - out[-1] >= min_shot:
            out.append(p)
    if length - out[-1] < min_shot and len(out) > 1:
        out.pop()
    return out + [length]


def grade_filter(params: dict | None) -> str:
    """Renk havası (Ayarlar'daki 'renk' ön ayarı) → ffmpeg süzgeci. Boş = dokunma."""
    if not params:
        return ""
    f = []
    br, ct, sat = float(params.get("parlaklik", 0)), float(params.get("kontrast", 1)), float(params.get("doygunluk", 1))
    if (br, ct, sat) != (0.0, 1.0, 1.0):
        f.append(f"eq=brightness={max(-0.3, min(0.3, br)):.3f}:contrast={max(0.5, min(1.8, ct)):.3f}:saturation={max(0.0, min(2.0, sat)):.3f}")
    w = max(-1.0, min(1.0, float(params.get("sicaklik", 0))))
    if w:
        k = 0.12 * w
        f.append(f"colorbalance=rs={k:.3f}:gs={k / 3:.3f}:bs={-k:.3f}:rm={k / 2:.3f}:bm={-k / 2:.3f}")
    g = max(0.0, min(1.0, float(params.get("gren", 0))))
    if g:
        f.append(f"noise=alls={int(round(g * 24))}:allf=t+u")
    if float(params.get("vinyet", 0)) > 0:
        f.append("vignette=angle=PI/5")
    return ",".join(f)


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


def loop_plan(clip_len: float, need: float, xf_max: float = 1.0) -> tuple[float, float, int]:
    """Kısa görüntüyü fark edilmeyecek şekilde döngüye almak için (kullanılacak süre, geçiş süresi, kopya sayısı)."""
    d = max(0.5, clip_len - 0.2)
    if d >= need:
        return d, 0.0, 1
    xf = min(xf_max, d * 0.25)
    k = int(np.ceil((need - xf) / (d - xf)))
    return d, xf, max(2, k)


def assemble(shots: list[dict], audio: Path, a_start: float, length: float, ass_file: Path, out: Path, rc: dict,
             fade_in: float, fade_out: float, ctx: Context, p0: float, span: float, grade: str = "") -> None:
    w, h, fps = int(rc.get("genislik", 1080)), int(rc.get("yukseklik", 1920)), int(rc.get("fps", 30))
    crf, lufs = int(rc.get("video_kalite_crf", 18)), float(rc.get("ses_hedef_lufs", -14))
    args: list[str] = []
    parts = []
    base = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={fps},format=yuv420p"
    for i, sh in enumerate(shots):
        loop = sh.get("dongu")
        if loop:
            # Görüntü hiç değişmesin + görüntü kısa: aynı görüntü yumuşak geçişle kendine bağlanır (sıçrama olmaz).
            d, xf, k = loop
            args += ["-ss", f"{sh['baslangic']:.3f}", "-t", f"{d + 0.1:.3f}", "-i", str(sh["klip"]["yol"])]
            labels = "".join(f"[c{i}_{j}]" for j in range(k))
            chain = [f"[{i}:v]{base},trim=duration={d:.3f},setpts=PTS-STARTPTS,split={k}{labels}"]
            prev = f"c{i}_0"
            for j in range(1, k):
                nxt = f"x{i}_{j}"
                chain.append(f"[{prev}][c{i}_{j}]xfade=transition=fade:duration={xf:.3f}:offset={j * (d - xf):.3f}[{nxt}]")
                prev = nxt
            chain.append(f"[{prev}]trim=duration={sh['sure']:.3f},setpts=PTS-STARTPTS[v{i}]")
            parts.extend(chain)
            continue
        # Görüntü yetmezse döngüye girer (kısa hazır videolar için)
        args += ["-stream_loop", "-1", "-ss", f"{sh['baslangic']:.3f}", "-t", f"{sh['sure'] + 0.1:.3f}", "-i", str(sh["klip"]["yol"])]
        parts.append(f"[{i}:v]{base},trim=duration={sh['sure']:.3f},setpts=PTS-STARTPTS[v{i}]")
    ai = len(shots)
    args += ["-ss", f"{a_start:.3f}", "-t", f"{length:.3f}", "-i", str(audio)]
    concat = "".join(f"[v{i}]" for i in range(len(shots))) + f"concat=n={len(shots)}:v=1:a=0[vc]"
    if grade:
        concat += f";[vc]{grade}[vg]"
    subs = f"[{'vg' if grade else 'vc'}]ass=filename='{_filter_path(ass_file)}':fontsdir='{_filter_path(FONTS_DIR)}'[vo]"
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
                   exclude: set[int] | None = None, min_seconds: float = 0.0) -> list[dict]:
    """Arama kelimelerinden sırayla birer video alarak çeşitli bir set toplar ve indirir.

    min_seconds > 0 ise (görüntü hiç değişmesin) tek ve olabildiğince uzun bir görüntü seçilir."""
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
    if min_seconds > 0:
        allc = [{**c, "arama": kw} for p, kw in zip(pools, keywords) for c in p if c["id"] not in seen]
        if allc:
            # Önce yeterince uzun olanlar (döngü gerekmez), içlerinden ilk aramanın sırasına sadık kalınır.
            long_enough = [c for c in allc if c["sure"] >= min_seconds + 0.3]
            chosen = [long_enough[0] if long_enough else max(allc, key=lambda c: c["sure"])]
    else:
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


@handler("sarki_videosu_uret", "Şarkı videosu üretimi (eski)")
def produce_legacy(ctx: Context) -> dict:
    raise PermanentError("Bu eski üretim isteği artık kullanılmıyor; videoyu yeni ekrandan üretin")


def _item_failed(payload: dict) -> None:
    with session_scope() as s:
        it = s.get(ProductionItem, int(payload["item_id"]))
        if it and it.status in ("sirada", "uretiliyor"):
            it.status = "hata"
            it.finished_at = datetime.now(timezone.utc)


def resolve_style(s, settings: dict, idea: dict) -> tuple[dict, str]:
    preset = s.get(StylePreset, int(settings["stil_id"])) if settings.get("stil_id") else None
    if preset is None or preset.kind != "soz":
        preset = s.scalar(select(StylePreset).where(StylePreset.kind == "soz", StylePreset.name == idea.get("stil_adi"))) or \
            s.scalar(select(StylePreset).where(StylePreset.kind == "soz").order_by(StylePreset.id))
    style = dict(preset.params) if preset else {}
    style.update(settings.get("soz_ayarlari") or {})
    return style, (preset.name if preset else "(varsayılan)")


def resolve_mood(s, settings: dict, idea: dict) -> tuple[dict | None, str]:
    name = settings.get("renk_havasi") or "otomatik"
    if name == "otomatik":
        name = idea.get("renk_havasi") or ""
    p = s.scalar(select(StylePreset).where(StylePreset.kind == "renk", StylePreset.name == name)) if name else None
    return (dict(p.params) if p else None), (p.name if p else "Doğal")


@handler("uretim_ogesi", "Video üretimi", on_final_failure=_item_failed)
def produce_item(ctx: Context) -> dict:
    iid = int(ctx.payload["item_id"])
    with session_scope() as s:
        it = s.get(ProductionItem, iid)
        if it is None:
            raise PermanentError("Üretim kaydı bulunamadı")
        if it.status == "iptal":
            return {"iptal": True}
        it.status, it.error, it.started_at = "uretiliyor", None, datetime.now(timezone.utc)
        song = s.get(Song, it.song_id)
        audio = Path(song.master_path)
        bpm = float(song.bpm) if song.bpm else None
        sync = s.get(LyricsSync, song.id)
        idea = concepts.normalize_idea(it.idea)
        cfg = settings_store.get_section(s, "sarki_videosu")
        settings = project.merged(it.content_type, it.settings, cfg)
        start, end = float(it.start), float(it.end)
        lines = segment.lines_in(sync.lines if sync else [], start, end) if project.shows_lyrics(settings) else []
        style, style_name = resolve_style(s, settings, idea)
        mood, mood_name = resolve_mood(s, settings, idea)
        rc = settings_store.get_section(s, "render")
        safe = settings_store.get_section(s, "guvenli_alan")
        # Aynı projedeki diğer videoların görüntüleri mümkünse tekrar kullanılmaz (çeşitlilik)
        used = set()
        if it.project_id:
            for f in s.scalars(select(ProductionItem.footage).where(ProductionItem.project_id == it.project_id, ProductionItem.id != iid)):
                used |= {int(x["id"]) for x in (f or []) if x.get("id")}
    if not audio.exists():
        raise PermanentError("Şarkının orijinal dosyası bulunamadı")
    length = end - start
    w, h = int(rc.get("genislik", 1080)), int(rc.get("yukseklik", 1920))

    ctx.progress(3, "Ölçüler bulunuyor")
    grid = waveform.get(song.id, audio, bpm, int(cfg.get("olcu_vurus", 4)))
    bars = [t - start for t in waveform.bars_in(grid["olculer"], start, end)]
    bar_len = 60.0 / float(grid.get("bpm") or bpm or 100.0) * int(cfg.get("olcu_vurus", 4))
    n_bars = project.bars_per_shot(settings, idea)
    cuts = cut_points_bars(bars, length, n_bars, float(cfg.get("en_kisa_plan_saniye", 0.8)), bar_len)

    keywords = [k for k in idea.get("arama_kelimeleri", []) if k.strip()] or ["city lights night"]
    args = (keywords, bool(cfg.get("insan_olabilir", True)), int(cfg.get("arama_basina_sonuc", 20)),
            max(1, min(int(cfg.get("azami_farkli_video", 8)), len(cuts) - 1)), ctx)
    single = length if n_bars == 0 else 0.0
    try:
        clips = gather_footage(*args, exclude=used, min_seconds=single)
    except PermanentError:
        if not used:
            raise
        clips = gather_footage(*args, exclude=set(), min_seconds=single)   # yeni görüntü kalmadıysa tekrar kullanılabilir
    shots = plan_shots(cuts, clips)
    if n_bars == 0:
        shots = [{"klip": clips[0], "baslangic": 0.3 if clips[0]["sure"] >= length + 0.6 else 0.0, "sure": round(length, 3)}]
        lp = loop_plan(float(clips[0]["sure"]) - shots[0]["baslangic"], length)
        if lp[2] > 1:
            shots[0]["dongu"] = lp

    ctx.progress(45, "Yazılar hazırlanıyor")
    hook = idea.get("kanca_yazisi", "") if project.shows_hook(settings) else ""
    hook_s = length if settings.get("kanca_tum_video") else float(cfg.get("kanca_yazisi_saniye", 2.5))
    ass = lyrics_ass.build(lines, start, end, style, w, h, safe, hook_text=hook, hook_seconds=hook_s)
    ass_file = storage.song_video_dir() / f"uretim_{iid}.ass"
    ass_file.write_text(ass, encoding="utf-8")

    out = storage.item_output(iid)
    try:
        assemble(shots, audio, start, length, ass_file, out, rc, float(cfg.get("ses_giris_yumusatma_saniye", 0.05)),
                 float(cfg.get("ses_cikis_yumusatma_saniye", 0.6)), ctx, 48, 48, grade=grade_filter(mood))
    finally:
        ass_file.unlink(missing_ok=True)
    th = storage.item_thumb(iid)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(min(3.0, length / 2)), "-i", str(out), "-frames:v", "1",
                    "-vf", "scale=-2:640", "-q:v", "4", str(th)], check=True, capture_output=True)
    credits = [{"id": c["id"], "kaynak": "Pixabay", "kullanici": c["kullanici"], "sayfa": c["sayfa"], "arama": c["arama"]}
               for c in clips]
    with session_scope() as s:
        it = s.get(ProductionItem, iid)
        if it.status == "iptal":   # üretim sürerken iptal edildi: sonuç kullanılmaz
            out.unlink(missing_ok=True)
            th.unlink(missing_ok=True)
            return {"iptal": True}
        it.output_path, it.thumb_path, it.footage, it.error = str(out), str(th), credits, None
        it.status = "hazir"
        it.finished_at = datetime.now(timezone.utc)
        it.output_info = {"boyut": out.stat().st_size, "sure": round(length, 2), "plan_sayisi": len(shots),
                          "olcu_basi": n_bars, "dongu": bool(shots[0].get("dongu")) if shots else False,
                          "stil": style_name, "renk": mood_name, "soz_satiri": len(lines), "kanca": bool(hook)}
        it.decision_note, it.decided_by, it.decided_at = None, None, None
    return {"plan": len(shots), "goruntu": len(clips)}
