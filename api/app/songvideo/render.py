"""Şarkı videosunu üretir: Pixabay görüntüleri vuruşlara göre kesilir, stüdyo sesi ve senkron sözler eklenir.

Ücretsizdir (Pixabay ücretsiz, işlem sunucuda). Orijinal şarkı dosyası yalnızca okunur.
"""

from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sqlalchemy import select

from .. import costs, settings_store, storage
from ..db import session_scope
from ..jobs.handlers import Context, PermanentError, handler
from ..media import _run_ffmpeg
from ..jobs import queue
from ..lyrics.sync_job import text_sha
from ..models import Lyrics, LyricsSync, ProductionItem, Song, StylePreset
from . import ai_archive, ai_footage, concepts, engines, fx, lyrics_ass, pixabay, project, qc, segment, variety, waveform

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
             fade_in: float, fade_out: float, ctx: Context, p0: float, span: float, grade: str = "",
             move: dict | None = None, effect: dict | None = None) -> None:
    w, h, fps = int(rc.get("genislik", 1080)), int(rc.get("yukseklik", 1920)), int(rc.get("fps", 30))
    crf, lufs = int(rc.get("video_kalite_crf", 18)), float(rc.get("ses_hedef_lufs", -14))
    maxrate = float(rc.get("azami_bit_hizi_mbps", 12) or 0)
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
            # fps yeniden: bazı FFmpeg sürümleri setpts sonrası kare hızını "bilinmiyor" (1/0) yapar; xfade sabit hız ister.
            chain = [f"[{i}:v]{base},trim=duration={d:.3f},setpts=PTS-STARTPTS,fps={fps},settb=1/{fps},split={k}{labels}"]
            prev = f"c{i}_0"
            for j in range(1, k):
                nxt = f"x{i}_{j}"
                chain.append(f"[{prev}][c{i}_{j}]xfade=transition=fade:duration={xf:.3f}:offset={j * (d - xf):.3f},fps={fps}[{nxt}]")
                prev = nxt
            mv = fx.motion(move, sh["sure"], w, h, fps, i)
            chain.append(f"[{prev}]trim=duration={sh['sure']:.3f},setpts=PTS-STARTPTS{',' + mv if mv else ''}[v{i}]")
            parts.extend(chain)
            continue
        # Görüntü yetmezse döngüye girer (kısa hazır videolar için)
        args += ["-stream_loop", "-1", "-ss", f"{sh['baslangic']:.3f}", "-t", f"{sh['sure'] + 0.1:.3f}", "-i", str(sh["klip"]["yol"])]
        mv = fx.motion(move, sh["sure"], w, h, fps, i)
        parts.append(f"[{i}:v]{base},trim=duration={sh['sure']:.3f},setpts=PTS-STARTPTS{',' + mv if mv else ''}[v{i}]")
    ai = len(shots)
    args += ["-ss", f"{a_start:.3f}", "-t", f"{length:.3f}", "-i", str(audio)]
    concat = "".join(f"[v{i}]" for i in range(len(shots))) + f"concat=n={len(shots)}:v=1:a=0[vc]"
    if grade:
        concat += f";[vc]{grade}[vg]"
    concat += ";" + fx.effect(effect, w, h, length, fps, "vg" if grade else "vc", "ve")
    subs = f"[ve]ass=filename='{_filter_path(ass_file)}':fontsdir='{_filter_path(FONTS_DIR)}'[vo]"
    af = (f"[{ai}:a]loudnorm=I={lufs}:TP=-1.5:LRA=11,afade=t=in:d={fade_in:.3f},"
          f"afade=t=out:st={max(0.0, length - fade_out):.3f}:d={fade_out:.3f},aresample=48000[ao]")
    fc = ";".join([*parts, concat, subs, af])
    args += ["-filter_complex", fc, "-map", "[vo]", "-map", "[ao]", "-t", f"{length:.3f}",
             "-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-profile:v", "high", "-pix_fmt", "yuv420p",
             *(["-maxrate", f"{maxrate:g}M", "-bufsize", f"{2 * maxrate:g}M"] if maxrate > 0 else []),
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
        runway_item = bool(it and it.engine == "runway")
    if runway_item:   # Runway'de süren görev kalmasın (boşuna ücret işlemesin)
        ai_footage.cancel_open(int(payload["item_id"]))


def _ids(footage: list | None) -> set[str]:
    return {str(x["id"]) for x in (footage or []) if x.get("id")}


def _ids_all(s, it, iid: int) -> set[str]:
    """Bu projedeki diğer videoların ve bu videonun önceki denemelerinin görüntü kimlikleri."""
    out = {str(x) for x in (it.qc or {}).get("onceki_goruntuler") or []}
    if it.project_id:
        for f in s.scalars(select(ProductionItem.footage).where(ProductionItem.project_id == it.project_id, ProductionItem.id != iid)):
            out |= _ids(f)
    return out


def _pixabay_ids(ids) -> set[int]:
    return {int(x) for x in ids if str(x).isdigit()}


def ai_cuts(bars: list[float], length: float, clips: list[dict]) -> list[float]:
    """Yapay zekâ sahneleri sırayla bir kez kullanılır: geçişler sahne sınırlarına en yakın ölçü başına konur;
    ölçüye oturtmak bir sahneyi kendi süresinden uzun gösterecekse tam bölmeye dönülür (görüntü sıçramasın)."""
    n = len(clips)
    even = [length * k / n for k in range(n + 1)]
    if n == 1:
        return [0.0, length]
    snapped = [0.0]
    for k in range(1, n):
        near = min(bars, key=lambda b: abs(b - even[k])) if bars else even[k]
        snapped.append(near if abs(near - even[k]) < 0.5 * length / n else even[k])
    snapped.append(length)
    ok = all(snapped[i + 1] - snapped[i] >= 0.8 and snapped[i + 1] - snapped[i] <= float(clips[i]["sure"]) - 0.2
             for i in range(n))
    return snapped if ok else even


def resolve_style(s, settings: dict, idea: dict, plan: dict | None = None) -> tuple[dict, str]:
    preset = None
    if plan and plan.get("stil_id"):
        preset = s.get(StylePreset, int(plan["stil_id"]))
    if (preset is None or preset.kind != "soz") and settings.get("stil_id"):
        preset = s.get(StylePreset, int(settings["stil_id"]))
    if preset is None or preset.kind != "soz":
        preset = s.scalar(select(StylePreset).where(StylePreset.kind == "soz", StylePreset.name == idea.get("stil_adi"))) or \
            s.scalar(select(StylePreset).where(StylePreset.kind == "soz").order_by(StylePreset.id))
    style = dict(preset.params) if preset else {}
    style.update(settings.get("soz_ayarlari") or {})
    return style, (preset.name if preset else "(varsayılan)")


def resolve_mood(s, settings: dict, idea: dict, plan: dict | None = None) -> tuple[dict | None, str]:
    name = (plan or {}).get("renk") or settings.get("renk_havasi") or "otomatik"
    if name == "otomatik":
        name = idea.get("renk_havasi") or ""
    p = s.scalar(select(StylePreset).where(StylePreset.kind == "renk", StylePreset.name == name)) if name else None
    return (dict(p.params) if p else None), (p.name if p else "Doğal")


def _preset(s, kind: str, name: str | None, pid: int | None) -> tuple[dict | None, str | None]:
    p = s.get(StylePreset, int(pid)) if pid else None
    if p is None or p.kind != kind:
        p = s.scalar(select(StylePreset).where(StylePreset.kind == kind, StylePreset.name == name)) if name else None
    return (dict(p.params) if p else None), (p.name if p else None)


def ensure_plan(s, it: ProductionItem, settings: dict, idea: dict, avoid: list[dict] | None = None) -> dict:
    """Videonun çeşitlilik planı yoksa (ör. eski kayıt) şimdi çıkarır."""
    cfg = settings_store.get_section(s, "sarki_videosu")
    prev = variety.existing_plans(s, it.project_id, it.idea_index, exclude_id=it.id)
    plan = variety.make_plans(variety.options(s), settings, idea, 1, prev, vary=bool(cfg.get("cesitlilik_acik", True)),
                              seed=it.id * 7919 + int(it.regen_count or 0), avoid=avoid)[0]
    it.plan = plan
    return plan


def _lyric_facts(all_lines: list[dict], start: float, end: float, shown: list[dict], expected: bool, stale: bool) -> dict:
    cut = sum(1 for ln in shown if float(ln["baslangic"]) < start - 0.05 or float(ln["bitis"]) > end + 0.05)
    return {"beklenen": expected and bool(all_lines), "satir": len(shown), "yarida": cut, "eski": stale and expected}


def run_qc(s_factory, iid: int, out: Path, ass_file: Path, audio: Path, start: float, length: float, rc: dict, safe: dict,
           clips: list[dict], lyric_facts: dict, plan: dict, hook: str) -> dict:
    """Kalite kontrolü çalıştırır; ölçüm hatası olursa videoyu engellemez, uyarı yazar."""
    w, h = int(rc.get("genislik", 1080)), int(rc.get("yukseklik", 1920))
    with s_factory() as s:
        cfg = settings_store.get_section(s, "kalite_kontrol")
        it = s.get(ProductionItem, iid)
        song_id, project_id, idea_index = it.song_id, it.project_id, it.idea_index
        others = [(o.id, o.qc, o.plan, o.footage, o.idea, o.idea_index, o.project_id) for o in s.scalars(
            select(ProductionItem).where(ProductionItem.song_id == song_id, ProductionItem.id != iid,
                                         ProductionItem.status.in_(("hazir", "onaylandi", "reddedildi"))))]
    if not cfg.get("acik", True):
        return {"surum": qc.VERSION, "gecti": True, "kapali": True, "sorunlar": []}
    try:
        info = qc.probe(out)
        scanned = qc.scan(out, freeze_min=min(2.0, float(cfg.get("donma_en_fazla_saniye", 4))))
        am = qc.audio_match(out, audio, start, length)
        text = qc.text_check(ass_file, FONTS_DIR, length, w, h, safe, float(cfg.get("guvenli_alan_toleransi_yuzde", 1)), _filter_path)
        hashes = qc.frame_hashes(out, length)
        sources = [{"id": c["id"], "etkin_yukseklik": qc.effective_height(int(c.get("genislik", 0)), int(c.get("yukseklik", 0)), w, h)}
                   for c in clips]
        my_ids = sorted(str(c["id"]) for c in clips)
        similar = []
        for oid, oqc, oplan, ofoot, oidea, oidx, oproj in others:
            o_ids = _ids(ofoot)
            # Kare benzerliği yalnızca ortak hazır görüntü varsa (ya da kaynak bilinmiyorsa) anlamlı:
            # düz renkli/karanlık farklı görüntüler kare özetinde yanlışlıkla "aynı" görünebilir.
            d = qc.distance(hashes, (oqc or {}).get("parmak_izi") or []) if (not o_ids or not my_ids or o_ids & set(my_ids)) else None
            same_plan = bool(oplan) and variety.combo(oplan) == variety.combo(plan) and \
                sorted(_ids(ofoot)) == my_ids
            ohook = (oidea or {}).get("kanca_yazisi", "").strip().lower()
            same_hook = bool(hook.strip()) and ohook == hook.strip().lower() and (oproj, oidx) != (project_id, idea_index)
            if same_plan or same_hook or (d is not None and d <= float(cfg.get("benzerlik_esigi", 8))):
                similar.append({"id": oid, "mesafe": d, "ayni_plan": same_plan, "ayni_kanca": same_hook})
        res = qc.evaluate(info=info, scanned=scanned, audio=am, text=text, sources=sources, lyrics=lyric_facts, similar=similar,
                          expected={"genislik": w, "yukseklik": h, "sure": length, "lufs": float(rc.get("ses_hedef_lufs", -14))},
                          cfg=cfg)
        res["olcumler"] = {**info, **scanned, "ses_benzerlik": am["benzerlik"], "ses_kayma_ms": am["kayma_ms"],
                           "yazi_disari_piksel": text["disari_piksel"], "kaynak_yukseklik": [x["etkin_yukseklik"] for x in sources]}
        res["parmak_izi"] = hashes
        return res
    except Exception as e:  # noqa: BLE001 — kontrol aracı hata verirse video engellenmez
        return {"surum": qc.VERSION, "gecti": True, "sorunlar": [qc.issue("kontrol_calismadi", f"Kalite kontrol çalışmadı: {e}"[:300], "uyari")]}


@handler("uretim_ogesi", "Video üretimi", on_final_failure=_item_failed)
def produce_item(ctx: Context) -> dict:
    iid = int(ctx.payload["item_id"])
    with session_scope() as s:
        it = s.get(ProductionItem, iid)
        if it is None:
            raise PermanentError("Üretim kaydı bulunamadı")
        cancelled, is_ai = it.status == "iptal", it.engine == "runway"
    if cancelled:
        if is_ai:
            ai_footage.cancel_open(iid)
        return {"iptal": True}
    with session_scope() as s:
        it = s.get(ProductionItem, iid)
        if it.status != "uretiliyor" or it.started_at is None:   # Runway beklerken iş kendini yeniden kuyruğa alır
            it.started_at = datetime.now(timezone.utc)
        it.status, it.error = "uretiliyor", None
        song = s.get(Song, it.song_id)
        audio = Path(song.master_path)
        bpm = float(song.bpm) if song.bpm else None
        sync = s.get(LyricsSync, song.id)
        lyr = s.get(Lyrics, song.id)
        stale = bool(sync and lyr and sync.text_sha256 != text_sha(lyr.text))
        idea = concepts.normalize_idea(it.idea)
        cfg = settings_store.get_section(s, "sarki_videosu")
        settings = project.merged(it.content_type, it.settings, cfg)
        start, end = float(it.start), float(it.end)
        all_lines = segment.lines_in(sync.lines if sync else [], start, end)
        lines = all_lines if project.shows_lyrics(settings) else []
        if project.shows_lyrics(settings) and not lines:
            raise PermanentError("Sözlü video istendi ama bu kesit için senkronlu söz yok; sözsüz video üretilmedi. "
                                 "Şarkının sözlerini senkronlayın ya da sözlü bir bölüm seçin.")
        plan = dict(it.plan) if it.plan else ensure_plan(s, it, settings, idea)
        style, style_name = resolve_style(s, settings, idea, plan)
        mood, mood_name = resolve_mood(s, settings, idea, plan)
        effect, effect_name = _preset(s, "efekt", plan.get("efekt"), plan.get("efekt_id"))
        move, move_name = _preset(s, "hareket", plan.get("hareket"), plan.get("hareket_id"))
        rc = settings_store.get_section(s, "render")
        safe = settings_store.get_section(s, "guvenli_alan")
        # Aynı projedeki diğer videoların görüntüleri mümkünse tekrar kullanılmaz (çeşitlilik);
        # kalite kontrolden kalıp yeniden üretilen video kendi eski görüntülerini de kullanmaz.
        used = _pixabay_ids((it.qc or {}).get("onceki_goruntuler") or [])
        if it.project_id:
            for f in s.scalars(select(ProductionItem.footage).where(ProductionItem.project_id == it.project_id, ProductionItem.id != iid)):
                used |= _pixabay_ids(_ids(f))
        engine, batch_id, ai = it.engine or "telifsiz", it.batch_id, (dict(it.ai) if it.ai else None)
        used_rw = {x[3:] for x in _ids_all(s, it, iid) if x.startswith("rw:")}
        rwcfg = engines.runway_cfg(s)
        if engine == "runway":
            if not ai:
                raise PermanentError("Runway kaydı eksik; videoyu yeniden üretin")
            if not ai.get("gorevler"):
                # Henüz hiç görev başlamadı: Runway hâlâ açık mı ve ayrılan tutar limitlere hâlâ sığıyor mu?
                if not rwcfg.get("acik", False):
                    raise costs.BudgetExceeded("Runway Ayarlar'da kapatılmış; harcama yapılmadı")
                reason = engines.check(s, max(0.0, float(ai["tahmin_usd"]) - float(ai.get("harcanan_usd", 0))),
                                       batch_id=batch_id, exclude_id=iid)
                if reason:
                    raise costs.BudgetExceeded(reason + " — harcama yapılmadı")
        elif engine not in ("telifsiz", "arsiv"):
            raise PermanentError(f"{engines.ENGINES.get(engine, engine)} şu an kullanılamıyor")
    if not audio.exists():
        raise PermanentError("Şarkının orijinal dosyası bulunamadı")
    length = end - start
    w, h = int(rc.get("genislik", 1080)), int(rc.get("yukseklik", 1920))

    ctx.progress(3, "Ölçüler bulunuyor")
    grid = waveform.get(song.id, audio, bpm, int(cfg.get("olcu_vurus", 4)))
    bars = [t - start for t in waveform.bars_in(grid["olculer"], start, end)]
    bar_len = 60.0 / float(grid.get("bpm") or bpm or 100.0) * int(cfg.get("olcu_vurus", 4))
    n_bars = project.bars_per_shot(settings, idea)
    looped = (engine == "runway" and (ai or {}).get("bicim") == "dongu") or engine == "arsiv"
    if looped:
        n_bars = 0   # Lyrics + Runway: tek kısa ham video kesit boyunca döngüye alınır (Runway'de ek üretim yok)
    cuts = cut_points_bars(bars, length, n_bars, float(cfg.get("en_kisa_plan_saniye", 0.8)), bar_len)

    if engine == "runway":
        clips = ai_footage.step(ctx, iid, batch_id, ai, rwcfg)
        if clips is None:   # Runway'de sürüyor: işçiyi bekletmeden birazdan tekrar bakılır
            with session_scope() as s:
                queue.enqueue(s, "uretim_ogesi", {"item_id": iid, "parti_id": batch_id, "adil_sira": 0},
                              delay_seconds=max(3.0, float(rwcfg.get("sorgu_saniye", 10))))
            return {"bekliyor": "runway"}
        cc = ai_cuts(bars, length, clips)
        shots = [{"klip": c, "baslangic": 0.0, "sure": round(b - a, 3)} for c, a, b in zip(clips, cc, cc[1:])]
    elif engine == "arsiv":
        pick = ai_archive.pick(idea, used_rw, iid)
        if pick is None:
            raise PermanentError("Runway arşivinde görüntü yok")
        info = qc.probe(ai_archive.path(pick["id"]))
        clips = [{"id": f"rw:{pick['id']}", "yol": str(ai_archive.path(pick["id"])), "sure": float(info["sure"] or 5),
                  "genislik": info.get("genislik"), "yukseklik": info.get("yukseklik"), "kaynak": "Runway arşivi",
                  "kullanici": pick.get("model") or "", "sayfa": "", "arama": (pick.get("istem") or "")[:120]}]
        shots = [{"klip": clips[0], "baslangic": 0.0, "sure": round(length, 3)}]
    else:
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
        lp = loop_plan(float(clips[0]["sure"]) - shots[0]["baslangic"], length,
                       float((rwcfg if engine != "telifsiz" else {}).get("dongu_gecis_saniye", 1.0)))
        if lp[2] > 1:
            shots[0]["dongu"] = lp

    ctx.progress(45, "Yazılar hazırlanıyor")
    hook = idea.get("kanca_yazisi", "") if project.shows_hook(settings) else ""
    hook_s = length if settings.get("kanca_tum_video") else float(cfg.get("kanca_yazisi_saniye", 2.5))
    ass = lyrics_ass.build(lines, start, end, style, w, h, safe, hook_text=hook, hook_seconds=hook_s)
    ass_file = storage.song_video_dir() / f"uretim_{iid}.ass"
    ass_file.write_text(ass, encoding="utf-8")

    out = storage.item_output(iid)
    th = storage.item_thumb(iid)
    try:
        assemble(shots, audio, start, length, ass_file, out, rc, float(cfg.get("ses_giris_yumusatma_saniye", 0.05)),
                 float(cfg.get("ses_cikis_yumusatma_saniye", 0.6)), ctx, 48, 44, grade=grade_filter(mood),
                 move=move, effect=effect)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(min(3.0, length / 2)), "-i", str(out), "-frames:v", "1",
                        "-vf", "scale=-2:640", "-q:v", "4", str(th)], check=True, capture_output=True)
        ctx.progress(93, "Kalite kontrol")
        result = run_qc(session_scope, iid, out, ass_file, audio, start, length, rc, safe, clips,
                        _lyric_facts(all_lines, start, end, lines, project.shows_lyrics(settings), stale), plan, hook)
    finally:
        ass_file.unlink(missing_ok=True)
    credits = [{"id": c["id"], "kaynak": c.get("kaynak", "Pixabay"), "kullanici": c["kullanici"], "sayfa": c["sayfa"], "arama": c["arama"],
                "genislik": c.get("genislik"), "yukseklik": c.get("yukseklik")} for c in clips]
    with session_scope() as s:
        it = s.get(ProductionItem, iid)
        if it.status == "iptal":   # üretim sürerken iptal edildi: sonuç kullanılmaz
            out.unlink(missing_ok=True)
            th.unlink(missing_ok=True)
            return {"iptal": True}
        info = {"boyut": out.stat().st_size, "sure": round(length, 2), "plan_sayisi": len(shots),
                "olcu_basi": n_bars, "dongu": bool(shots[0].get("dongu")) if shots else False,
                "stil": style_name, "renk": mood_name, "efekt": effect_name, "hareket": move_name,
                "soz_satiri": len(lines), "kanca": bool(hook), "arac": engine,
                **({"model": ai.get("model"), "sahne": len(clips), "ham_dongu": looped} if engine == "runway" else {})}
        history = list((it.qc or {}).get("gecmis") or [])
        if not result["gecti"]:
            qcfg = settings_store.get_section(s, "kalite_kontrol")
            history.append({"sorunlar": result["sorunlar"], "plan": plan, "goruntuler": [c["id"] for c in clips]})
            regen = int(it.regen_count or 0) < int(qcfg.get("azami_otomatik_yenileme", 1))
            if regen and engine == "runway":
                # Yapay zekâ videosunu yeniden üretmek yeniden ücret demek: yalnızca ayarda açıksa ve limite sığıyorsa.
                cur = dict(it.ai or {})
                extra = engines.estimate(cur["model"], length, cur.get("bicim") or n_bars == 0, rwcfg)["usd"]
                regen = bool(rwcfg.get("kalite_kontrol_yenilesin", False)) and \
                    engines.check(s, extra, batch_id=batch_id, exclude_id=iid) is None
                if regen:
                    it.ai = {**cur, "onceki_gorevler": [*(cur.get("onceki_gorevler") or []), *cur.get("gorevler", [])],
                             "gorevler": [], "tahmin_usd": round(float(cur.get("harcanan_usd", 0)) + extra, 4)}
            if regen:
                # Bir kez daha, farklı plan ve farklı görüntülerle denenir.
                out.unlink(missing_ok=True)
                th.unlink(missing_ok=True)
                it.regen_count = int(it.regen_count or 0) + 1
                prev_ids = sorted({*((it.qc or {}).get("onceki_goruntuler") or []), *(c["id"] for c in clips)})
                it.qc = {**result, "gecmis": history, "onceki_goruntuler": prev_ids}
                ensure_plan(s, it, settings, idea, avoid=[plan])
                it.status, it.started_at = "sirada", None
                queue.enqueue(s, "uretim_ogesi", {"item_id": iid, "adil_sira": 0})
                return {"kalite_kontrol": "kaldi", "yeniden": True}
            it.status = "elendi"
        else:
            it.status = "hazir"
        it.output_path, it.thumb_path, it.footage, it.error = str(out), str(th), credits, None
        it.finished_at = datetime.now(timezone.utc)
        it.output_info = info
        it.qc = {**result, "gecmis": history, "onceki_goruntuler": (it.qc or {}).get("onceki_goruntuler") or []}
        it.decision_note, it.decided_by, it.decided_at, it.decision_reasons = None, None, None, None
    return {"plan": len(shots), "goruntu": len(clips), "kalite_kontrol": "gecti" if result["gecti"] else "elendi"}
