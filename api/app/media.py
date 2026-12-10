"""Medya arşivi: video bilgisi okuma, hafif kopya (proxy) ve küçük resim üretimi.

Orijinal dosya yalnızca okunur. Tüm çıktılar ayrı klasörlere yazılır.
"""

import json
import subprocess
from pathlib import Path

from . import settings_store, storage
from .db import session_scope
from .jobs.handlers import Context, PermanentError, handler
from .models import MediaFile

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".mts", ".webm"}


def probe(path: Path) -> dict:
    """ffprobe ile video bilgisi. Video akışı yoksa kalıcı hata."""
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise PermanentError(f"Dosya okunabilir bir video değil: {proc.stderr.strip()[-500:]}")
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1), None)
    if v is None:
        raise PermanentError("Dosyada video akışı yok")
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)

    rotation = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rotation = int(float(sd["rotation"]))
    if not rotation and v.get("tags", {}).get("rotate"):
        rotation = int(v["tags"]["rotate"])
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    if abs(rotation) % 180 == 90:      # telefon videoları genelde döndürme bilgisiyle kaydedilir
        w, h = h, w

    def _fps(rate: str | None) -> float | None:
        try:
            n, d = (rate or "0/0").split("/")
            return round(float(n) / float(d), 3) if float(d) else None
        except (ValueError, ZeroDivisionError):
            return None

    duration = float(data.get("format", {}).get("duration") or v.get("duration") or 0) or None
    orientation = "dikey" if h > w * 1.05 else "yatay" if w > h * 1.05 else "kare"
    return {
        "duration": duration, "width": w, "height": h, "fps": _fps(v.get("avg_frame_rate")) or _fps(v.get("r_frame_rate")),
        "video_codec": v.get("codec_name"), "has_audio": a is not None, "orientation": orientation, "rotation": rotation,
        "audio_codec": a.get("codec_name") if a else None, "audio_channels": a.get("channels") if a else None,
        "bit_rate": int(data.get("format", {}).get("bit_rate") or 0) or None,
    }


def _run_ffmpeg(args: list[str], duration: float | None, ctx: Context, start: float, span: float, label: str) -> None:
    """ffmpeg'i çalıştırır, ilerlemeyi işe yansıtır, iptal istenirse durdurur."""
    proc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-progress", "pipe:1", "-nostats", *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    last = -1.0
    try:
        for line in proc.stdout:  # type: ignore[union-attr]
            if line.startswith("out_time_us=") and duration:
                try:
                    done = int(line.split("=")[1]) / 1e6 / duration
                except ValueError:
                    continue
                pct = start + span * min(1.0, max(0.0, done))
                if pct - last >= 2:
                    last = pct
                    ctx.progress(pct, label)
        proc.wait()
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg hatası: {proc.stderr.read()[-2000:] if proc.stderr else ''}")


def _mark_failed(payload: dict) -> None:
    with session_scope() as s:
        m = s.get(MediaFile, int(payload["medya_id"]))
        if m is not None:
            m.status = "hata"


@handler("video_hazirla", "Video hazırlama", on_final_failure=_mark_failed)
def prepare_video(ctx: Context) -> dict:
    mid = int(ctx.payload["medya_id"])
    with session_scope() as s:
        m = s.get(MediaFile, mid)
        if m is None:
            raise PermanentError("Video bulunamadı")
        src = Path(m.original_path or "")
    if not src.exists():
        raise PermanentError("Orijinal video bulunamadı")

    make_proxy_and_thumb(ctx, mid, src, 5, 85)
    with session_scope() as s:
        m = s.get(MediaFile, mid)
        proxy = Path(m.proxy_path)
    return {"proxy_mb": round(proxy.stat().st_size / 1e6, 1)}


def make_proxy_and_thumb(ctx: Context, mid: int, src: Path, start: float, span: float) -> None:
    """Kaynak videodan hafif kopya ve küçük resim üretir; medya kaydını 'hazir' yapar. Kaynağa yalnızca okur."""
    with session_scope() as s:
        m = s.get(MediaFile, mid)
        duration = float(m.duration) if m.duration else None
        portrait = m.orientation != "yatay"
        has_audio = bool(m.has_audio)
        target = int(settings_store.get(s, "medya.proxy_yukseklik", 960))
        crf = int(settings_store.get(s, "medya.proxy_kalite_crf", 28))
        thumb_at = float(settings_store.get(s, "medya.kucuk_resim_saniye", 3))

    # Hafif kopya: dikeyde yükseklik, yatayda genişlik 'target' olur; döndürme bilgisi uygulanır.
    scale = f"scale=-2:{target}" if portrait else f"scale={target}:-2"
    proxy = storage.proxy_video(mid)
    tmp = proxy.with_suffix(".tmp.mp4")
    args = ["-i", str(src), "-map", "0:v:0", "-vf", f"{scale},format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", str(crf), "-movflags", "+faststart"]
    if has_audio:
        args += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "128k", "-ac", "2"]
    _run_ffmpeg([*args, str(tmp)], duration, ctx, start, span, "Hafif kopya oluşturuluyor")
    tmp.replace(proxy)

    ctx.progress(start + span + 2, "Küçük resim alınıyor")
    th = storage.thumb(mid)
    at = min(thumb_at, max(0.0, (duration or 0) / 2))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{at}", "-i", str(proxy), "-frames:v", "1", "-vf", "scale=-2:480",
                    "-q:v", "4", str(th)], check=True, capture_output=True)

    with session_scope() as s:
        m = s.get(MediaFile, mid)
        m.proxy_path, m.thumb_path, m.status = str(proxy), str(th), "hazir"
        # Parti düzeni açıksa (parti_video_sayisi > 0) kesim partiyle başlatılır, her hazırlanan video kesilmez.
        if settings_store.get(s, "kesit.otomatik_cikar", True) and not int(settings_store.get(s, "kesit.parti_video_sayisi", 40) or 0):
            from .jobs import queue
            queue.enqueue(s, "kesit_cikar", {"medya_id": mid}, created_by="Otomatik")
