"""Dosya yerleşimi.

  {DATA_DIR}/yuklemeler/{id}.part     — süren yüklemeler (geçici)
  {DATA_DIR}/masterlar/{sha[:2]}/{sha}/… — yüklenen orijinaller, içerik parmak izine göre (salt okunur)
  {DATA_DIR}/orijinaller/{sha[:2]}/{sha}/… — yüklenen orijinal videolar (salt okunur)
  {DATA_DIR}/calisma/sarkilar/{id}.m4a — işlemlerde kullanılan sıkıştırılmış kopya
  {DATA_DIR}/calisma/proxy/{id}.mp4    — videoların hafif kopyası (analiz ve önizleme)
  {DATA_DIR}/calisma/kucuk/{id}.jpg    — küçük resim
  {DATA_DIR}/ciktilar/kesitler/…      — hazırlanan kısa videolar (Yol 1)
  {DATA_DIR}/ciktilar/sarki_videolari/… — şarkı videoları (Yol 2)

Orijinaller yazıldıktan sonra salt-okunur yapılır ve hiçbir kod yolu onları silmez ya da değiştirmez.
"""

import hashlib
import os
import re
import shutil
import stat
from pathlib import Path

from .config import env


def root() -> Path:
    return env().data_dir


def upload_part(upload_id: str) -> Path:
    p = root() / "yuklemeler"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{upload_id}.part"


def master_dir(sha256: str) -> Path:
    return root() / "masterlar" / sha256[:2] / sha256


def originals_dir(sha256: str) -> Path:
    """Yüklenen orijinal videolar (içerik parmak izine göre, salt okunur)."""
    return root() / "orijinaller" / sha256[:2] / sha256


def proxy_video(media_id: int) -> Path:
    p = root() / "calisma" / "proxy"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{media_id}.mp4"


def thumb(media_id: int) -> Path:
    p = root() / "calisma" / "kucuk"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{media_id}.jpg"


def clip_output(clip_id: int) -> Path:
    p = root() / "ciktilar" / "kesitler"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"kesit_{clip_id}.mp4"


def clip_thumb(clip_id: int) -> Path:
    p = root() / "ciktilar" / "kesitler"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"kesit_{clip_id}.jpg"


def song_video_dir() -> Path:
    p = root() / "ciktilar" / "sarki_videolari"
    p.mkdir(parents=True, exist_ok=True)
    return p


def song_video_output(vid: int) -> Path:
    return song_video_dir() / f"sarki_video_{vid}.mp4"


def song_video_thumb(vid: int) -> Path:
    return song_video_dir() / f"sarki_video_{vid}.jpg"


def item_output(item_id: int) -> Path:
    return song_video_dir() / f"uretim_{item_id}.mp4"


def item_thumb(item_id: int) -> Path:
    return song_video_dir() / f"uretim_{item_id}.jpg"


def ai_scene_dir(item_id: int) -> Path:
    """Runway'den indirilen sahneler (bir videonun yapay zekâ görüntüleri; tekrar ödeme yapılmadan yeniden kullanılır)."""
    p = root() / "ciktilar" / "ai_sahneler" / str(int(item_id))
    p.mkdir(parents=True, exist_ok=True)
    return p


def waveform_cache(song_id: int) -> Path:
    p = root() / "cache" / "dalga"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"sarki_{song_id}.json"


def working_song(song_id: int) -> Path:
    p = root() / "calisma" / "sarkilar"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{song_id}.m4a"


def safe_filename(name: str) -> str:
    name = os.path.basename(name).strip().replace("\x00", "")
    name = re.sub(r'[\\/:*?"<>|]', "_", name)
    return name[:200] or "dosya"


def sha256_file(path: Path, chunk: int = 4 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def store_original(tmp: Path, sha256: str, filename: str, base: Path | None = None) -> Path:
    """Geçici dosyayı orijinaller klasörüne taşır ve salt-okunur yapar.
    Klasör içerik parmak izine göre seçildiği için aynı yerde ancak birebir aynı içerik olabilir;
    o durumda var olan dosya korunur, yenisi atılır. Hiçbir durumda üzerine yazılmaz."""
    dest_dir = base if base is not None else master_dir(sha256)
    dest_dir.mkdir(parents=True, exist_ok=True)
    for existing in dest_dir.iterdir():
        if sha256_file(existing) == sha256:
            tmp.unlink(missing_ok=True)
            return existing
    dest = dest_dir / safe_filename(filename)
    if dest.exists():
        raise FileExistsError(f"{dest} zaten var; orijinallerin üzerine yazılmaz")
    shutil.move(str(tmp), dest)
    os.chmod(dest, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    return dest
