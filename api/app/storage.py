"""Dosya yerleşimi.

  {DATA_DIR}/yuklemeler/{id}.part     — süren yüklemeler (geçici)
  {DATA_DIR}/masterlar/{sha[:2]}/{sha}/… — yüklenen orijinaller, içerik parmak izine göre (salt okunur)
  {DATA_DIR}/calisma/sarkilar/{id}.m4a — işlemlerde kullanılan sıkıştırılmış kopya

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


def store_original(tmp: Path, sha256: str, filename: str) -> Path:
    """Geçici dosyayı orijinaller klasörüne taşır ve salt-okunur yapar.
    Klasör içerik parmak izine göre seçildiği için aynı yerde ancak birebir aynı içerik olabilir;
    o durumda var olan dosya korunur, yenisi atılır. Hiçbir durumda üzerine yazılmaz."""
    dest_dir = master_dir(sha256)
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
