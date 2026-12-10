"""Yol 1 — konser videolarından kısa video kesitleri.

Kesitler videonun KENDİ sesiyle, sözsüz hazırlanır. Seçim tamamen ölçülebilir sinyallere dayanır
(ücretsiz, sunucuda): ses yüksekliği (seyirci, nakarat), görüntüdeki hareket, ışık/efekt değişimi,
müzikal vuruş yoğunluğu. Ağırlıklar ve süreler Ayarlar'dan değiştirilebilir.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sqlalchemy import select

from . import concert, settings_store, storage
from .config import env
from .db import session_scope
from .jobs.handlers import Context, PermanentError, handler
from .media import _run_ffmpeg
from .models import Clip, MediaFile

FEATURES = ("ses", "hareket", "isik", "ritim")
REASON_TEXT = {"ses": "Ses yükseliyor (seyirci / nakarat)", "hareket": "Hareketli sahne",
               "isik": "Işık / efekt değişimi", "ritim": "Güçlü ritim"}


def _robust01(x: np.ndarray) -> np.ndarray:
    """Videonun kendi içinde göreli ölçek: ortanca ~0.4, belirgin tepeler 1'e yakın."""
    if x.size == 0:
        return x
    med = np.median(x)
    q1, q3 = np.percentile(x, [25, 75])
    z = (x - med) / (q3 - q1 + 1e-9)
    return np.clip((z + 2) / 5, 0, 1)


def features(path: Path, duration: float, has_audio: bool) -> dict[str, np.ndarray]:
    """Saniye başına ölçümler (0–1)."""
    n = max(1, int(np.ceil(duration)))
    out: dict[str, np.ndarray] = {}

    if has_audio:
        sr = 16000
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "pipe:1"],
                             capture_output=True, check=True).stdout
        y = np.frombuffer(raw, dtype=np.float32)
        y = np.pad(y, (0, max(0, n * sr - y.size)))[: n * sr].reshape(n, sr)
        rms = np.sqrt((y.astype(np.float64) ** 2).mean(axis=1)) + 1e-9
        out["ses"] = _robust01(20 * np.log10(rms))
        # Vuruş yoğunluğu: kısa pencerelerdeki enerji artışlarının toplamı
        frames = y.reshape(n, 50, sr // 50)
        e = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=2))
        flux = np.clip(np.diff(np.log(e + 1e-6), axis=1), 0, None).sum(axis=1)
        out["ritim"] = _robust01(flux)
    else:
        out["ses"] = np.zeros(n)
        out["ritim"] = np.zeros(n)

    fps, side = 4, 48
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-an", "-vf", f"fps={fps},scale={side}:{side},format=gray",
                          "-f", "rawvideo", "pipe:1"], capture_output=True, check=True).stdout
    fr = np.frombuffer(raw, dtype=np.uint8).reshape(-1, side, side).astype(np.float32)
    if len(fr) < 2:
        out["hareket"] = np.zeros(n)
        out["isik"] = np.zeros(n)
    else:
        motion = np.r_[0, np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2))]
        luma = fr.mean(axis=(1, 2))
        bright = np.r_[0, np.abs(np.diff(luma))]
        per_sec = lambda a: np.pad(a, (0, max(0, n * fps - a.size)))[: n * fps].reshape(n, fps).max(axis=1)  # noqa: E731
        out["hareket"] = _robust01(per_sec(motion))
        out["isik"] = _robust01(per_sec(bright))
    return out


@dataclass
class Window:
    start: float
    end: float
    score: float
    reasons: list[str]


def pick_windows(feat: dict[str, np.ndarray], weights: dict[str, float], duration: float, min_len: float, max_len: float,
                 count: int, hook: float, taken: list[tuple[float, float]] | None = None, threshold: float = 0.75,
                 whole_below: float | None = None, floor: float = 0.0) -> list[Window]:
    """En güçlü, birbirine binmeyen kesitleri seçer. Güçlü an ilk 'hook' saniyede olmalı (kanca).
    floor: hiçbir kesit bundan kısa olamaz; video bundan kısaysa kesit çıkmaz."""
    taken = list(taken or [])
    total_w = sum(weights.values()) or 1
    score = sum(weights[k] / total_w * feat[k] for k in FEATURES)
    n = len(score)
    whole_below = min_len if whole_below is None else max(whole_below, min_len)
    if duration < max(floor, min(10.0, min_len)):
        return []
    if duration < whole_below:
        return [Window(0.0, round(duration, 2), float(score.mean()), ["Videonun tamamı (kısa video)"])]
    hook_n = max(1, int(round(hook)))
    min_n, max_n = int(min_len), int(max_len)
    csum = np.r_[0, np.cumsum(score)]
    cands = []
    for st in range(0, n - min_n + 1):
        head = score[st:st + hook_n].max()
        best_v, best_e, best_brk = -1.0, st + min_n, 0.0
        # Bitişi esnek seç: güzel an sürüyorsa uzar, an bitince (enerji düşünce, konu değişince) biter.
        for e in range(st + min_n, min(st + max_n, n) + 1):
            mean = (csum[e] - csum[st]) / (e - st)
            before = score[max(st, e - 4):e].mean()
            brk = 0.15 if e >= n else float(np.clip(before - score[e:e + 4].mean(), 0, 1))
            v = mean + 0.2 * brk + 0.02 * (e - st) / max_n  # eşit güzellikte daha uzun olanı tercih et (çok hafif)
            if v > best_v:
                best_v, best_e, best_brk = v, e, brk
        cands.append((best_v + 0.5 * head, st, best_e - st, best_brk))
    cands.sort(reverse=True)
    best = cands[0][0] if cands else 0
    chosen: list[Window] = []
    for val, s, L, brk in cands:
        if len(chosen) >= count or val < threshold * best:
            break
        a, b = float(s), float(min(s + L, duration))
        if any(a < tb and b > ta for ta, tb in taken):
            continue
        taken.append((a, b))
        sl = slice(s, s + L)
        reasons = ["Güçlü giriş (ilk saniyelerde tepe)"] + [REASON_TEXT[k] for k in FEATURES
                                                          if weights.get(k, 0) > 0 and feat[k][sl].mean() > 0.55]
        if brk > 0.2 and b < duration:
            reasons.append("An bittiği yerde bitiyor")
        chosen.append(Window(a, round(b, 2), round(float(val), 3), reasons))
    return sorted(chosen, key=lambda w: w.start)


def render(src: Path, out: Path, start: float, end: float, has_audio: bool, rc: dict, ctx: Context, p0: float, span: float,
           frame: dict | None = None) -> None:
    """Dikey MP4 (varsayılan 1080x1920). Yatay kaynak kadraj planına göre kırpılır/sığdırılır. Ses: kendi sesi, seviye ayarlı."""
    length = end - start
    w, h, fps = int(rc.get("genislik", 1080)), int(rc.get("yukseklik", 1920)), int(rc.get("fps", 30))
    crf, lufs = int(rc.get("video_kalite_crf", 18)), float(rc.get("ses_hedef_lufs", -14))
    vf = concert.video_filter(frame or {"mod": "orta"}, w, h, fps)
    args = ["-ss", f"{start:.3f}", "-i", str(src), "-t", f"{length:.3f}", "-map", "0:v:0", "-vf", vf,
            "-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-profile:v", "high", "-movflags", "+faststart"]
    if has_audio:
        af = (f"loudnorm=I={lufs}:TP=-1.5:LRA=11,afade=t=in:d=0.15,"
              f"afade=t=out:st={max(0.0, length - 0.3):.3f}:d=0.3,aresample=48000")
        args += ["-map", "0:a:0", "-af", af, "-c:a", "aac", "-b:a", "192k", "-ac", "2"]
    tmp = out.with_suffix(".tmp.mp4")
    _run_ffmpeg([*args, str(tmp)], length, ctx, p0, span, "Kesit hazırlanıyor")
    tmp.replace(out)


def _source(ctx: Context, m_source: str, original_path: str | None, file_id: str | None, name: str) -> tuple[Path, bool]:
    """Kaynak videonun tam kaliteli hali. Drive'daysa geçici olarak indirilir (dönüşte silinmeli: True)."""
    if m_source != "drive":
        p = Path(original_path or "")
        if not p.exists():
            raise PermanentError("Orijinal video bulunamadı")
        return p, False
    from . import drive  # döngüsel içe aktarmayı önle

    cache = Path(env().data_dir) / "cache" / "drive"
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / f"{file_id}{Path(name).suffix.lower() or '.mp4'}"
    ctx.progress(20, "Tam kalite için Drive'dan okunuyor")
    drive.client().download(file_id, dest)
    return dest, True


def _mark_failed(payload: dict) -> None:
    with session_scope() as s:
        for c in s.scalars(select(Clip).where(Clip.media_id == int(payload["medya_id"]), Clip.status == "hazirlaniyor")):
            c.status = "hata"


@handler("kesit_cikar", "Konser kesitleri", on_final_failure=_mark_failed)
def extract(ctx: Context) -> dict:
    res = _extract(ctx)
    mark_used(int(ctx.payload["medya_id"]))
    return res


def mark_used(mid: int) -> None:
    """Kesitleri çıkarılan video "kullanıldı" olur: tekrar partiye girmez, sunucudaki hafif kopyası silinir.
    Kaydı (ad, Drive yolu, konser bilgisi) kalır; gerekirse Drive'dan yeniden hazırlanabilir. Kendi yüklenen videonun
    orijinali sunucudadır; ona dokunulmaz."""
    from datetime import datetime, timezone
    with session_scope() as s:
        m = s.get(MediaFile, mid)
        if m is None:
            return
        m.used_at = datetime.now(timezone.utc)
        if m.source == "drive":
            if m.proxy_path:
                Path(m.proxy_path).unlink(missing_ok=True)
            m.proxy_path, m.status = None, "kullanildi"


def rank(m: MediaFile, floor: float) -> tuple[float, list[str]]:
    """Kesilmeden önce videoların ön sıralaması (yalnız ölçülebilir bilgilerle; asıl seçim kesimde analizle yapılır)."""
    d = float(m.duration or 0)
    why = []
    score = 1.0 if 30 <= d <= 600 else 0.9 if d > 600 else 0.5
    why.append(f"{d:.0f} sn")
    short = min(int(m.width or 0), int(m.height or 0))
    score += 0.6 if short >= 1080 else 0.45 if short >= 720 else 0.2
    if short:
        why.append(f"{short}p")
    if not m.has_audio:
        score -= 1.5
        why.append("sessiz")
    if m.song_id:
        score += 0.2
        why.append("şarkısı belli")
    score += {"tek_sarki": 0.15, "seyirci": 0.1, "inme": 0.1}.get(m.video_type or "", 0)
    if m.orientation == "dikey":
        score += 0.05
    return round(score, 3), why


def start_batch(n: int | None = None, created_by: str = "Parti") -> dict:
    """Sıradaki (kullanılmamış, hazır) en iyi n videoyu kesime sokar. Sırada bekleyen eski kesim işleri iptal edilir."""
    from .jobs import queue
    from .models import Job
    with session_scope() as s:
        cfg = settings_store.get_section(s, "kesit")
        n = int(n or cfg.get("parti_video_sayisi", 40) or 40)
        floor = float(cfg.get("en_az_kesit_saniye", 17))
        running = set()
        for j in s.scalars(select(Job).where(Job.type == "kesit_cikar", Job.status.in_(queue.ACTIVE))):
            if j.status == "queued":
                queue.request_cancel(s, j)
            else:
                running.add(int(j.payload.get("medya_id", 0)))
        cands = []
        for m in s.scalars(select(MediaFile).where(MediaFile.status == "hazir", MediaFile.used_at.is_(None))):
            if m.id in running or float(m.duration or 0) < floor or not m.proxy_path:
                continue
            sc, why = rank(m, floor)
            cands.append((sc, m.id, m.original_filename, why))
        cands.sort(key=lambda x: (-x[0], x[1]))
        picked = cands[:n]
        for _, mid, _, _ in picked:
            queue.enqueue(s, "kesit_cikar", {"medya_id": mid}, created_by=created_by)
        return {"secilen": len(picked), "kalan": len(cands) - len(picked),
                "videolar": [{"id": mid, "ad": name, "puan": sc, "neden": ", ".join(why)} for sc, mid, name, why in picked]}


def _extract(ctx: Context) -> dict:
    mid = int(ctx.payload["medya_id"])
    with session_scope() as s:
        m = s.get(MediaFile, mid)
        if m is None:
            raise PermanentError("Video bulunamadı")
        if m.status != "hazir" or not m.proxy_path or not Path(m.proxy_path).exists():
            raise PermanentError("Video henüz hazırlanmadı")
        proxy, duration, has_audio = Path(m.proxy_path), float(m.duration or 0), bool(m.has_audio)
        src_w, src_h = int(m.width or 0), int(m.height or 0)
        src_info = (m.source, m.original_path, m.source_ref, m.original_filename)
        cfg = settings_store.get_section(s, "kesit")
        render_cfg = settings_store.get_section(s, "render")
        # Onay/red verilmiş kesitler korunur; bekleyenler yeniden hesaplanır.
        kept = [(float(c.start), float(c.end)) for c in s.scalars(select(Clip).where(
            Clip.media_id == mid, Clip.status.in_(("onaylandi", "reddedildi"))))]
        for c in s.scalars(select(Clip).where(Clip.media_id == mid, Clip.status.in_(("hazirlaniyor", "hazir", "hata")))):
            for p in (c.output_path, c.thumb_path):
                if p:
                    Path(p).unlink(missing_ok=True)
            s.delete(c)

    ctx.progress(3, "Video analiz ediliyor (ses, hareket, ışık)")
    feat = features(proxy, duration, has_audio)
    with session_scope() as s:
        m = s.get(MediaFile, mid)
        if m.video_type_source != "elle" or m.video_type not in concert.TYPES:
            info = concert.detect_type(m.original_filename, m.drive_path, duration, m.song_id is not None, feat, cfg)
            m.video_type, m.video_type_source, m.video_type_info = info["tur"], "oto", info
        vtype = m.video_type
    count, min_len = concert.type_limits(vtype, duration, cfg)
    floor = float(cfg.get("en_az_kesit_saniye", 17))
    min_len = max(min_len, floor)
    max_len = max(min_len, float(cfg.get("en_uzun_saniye", 60)))
    if duration < floor:
        with session_scope() as s:
            s.get(MediaFile, mid).notes = f"Video {duration:.0f} sn; {floor:.0f} sn'den kısa olduğu için kesit çıkarılmadı"
        return {"kesit": 0, "tur": vtype, "neden": f"Video {floor:.0f} sn'den kısa; kesit çıkarılmadı"}
    weights = {"ses": float(cfg.get("agirlik_ses", 0.45)), "hareket": float(cfg.get("agirlik_hareket", 0.25)),
               "isik": float(cfg.get("agirlik_isik", 0.2)), "ritim": float(cfg.get("agirlik_ritim", 0.1))}
    hook = float(cfg.get("kanca_saniye", 4))
    diverse = bool(cfg.get("cesitli_kategori", True))
    cands = pick_windows(feat, weights, duration, min_len, max_len, count * 2 if diverse else count, hook, kept,
                         threshold=float(cfg.get("kalite_esigi", 0.75)), whole_below=float(cfg.get("en_kisa_saniye", 30)),
                         floor=floor)
    if not cands:
        return {"kesit": 0, "tur": vtype, "neden": "Video çok kısa ya da uygun yeni an bulunamadı"}
    cats = [concert.categorize(feat, w.start, w.end, hook) for w in cands]
    idx = concert.diversify(cands, [c["kategori"] for c in cats], count) if diverse else list(range(min(count, len(cands))))
    wins = [cands[i] for i in sorted(idx, key=lambda i: cands[i].start)]
    cats = [cats[i] for i in sorted(idx, key=lambda i: cands[i].start)]

    with session_scope() as s:
        ids = []
        for w, cat in zip(wins, cats):
            c = Clip(media_id=mid, start=w.start, end=w.end, score=w.score, reasons=w.reasons, status="hazirlaniyor",
                     category=cat["kategori"], category_info={**cat, "kaynak": "oto"})
            s.add(c)
            s.flush()
            ids.append(c.id)

    src, temp = _source(ctx, *src_info)
    try:
        span = 75 / len(ids)
        for i, (cid, w) in enumerate(zip(ids, wins)):
            out = storage.clip_output(cid)
            frame = concert.crop_plan(proxy, w.start, w.end, src_w, src_h, int(render_cfg.get("genislik", 1080)),
                                      int(render_cfg.get("yukseklik", 1920)), cfg)
            render(src, out, w.start, w.end, has_audio, render_cfg, ctx, 22 + i * span, span, frame)
            th = storage.clip_thumb(cid)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1", "-i", str(out), "-frames:v", "1", "-vf", "scale=-2:640",
                            "-q:v", "4", str(th)], check=True, capture_output=True)
            with session_scope() as s:
                c = s.get(Clip, cid)
                c.output_path, c.thumb_path, c.status = str(out), str(th), "hazir"
                c.output_info = {"boyut": out.stat().st_size, "sure": round(w.end - w.start, 2)}
                c.frame = frame
            vis = concert.vision_score(out, w.end - w.start, cfg, ctx.job_id, ctx.progress)
            if vis is not None:
                with session_scope() as s:
                    s.get(Clip, cid).vision = vis
    finally:
        if temp:
            src.unlink(missing_ok=True)
    return {"kesit": len(ids), "tur": vtype}
