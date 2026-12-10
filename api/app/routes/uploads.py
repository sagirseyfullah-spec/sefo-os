"""Kesintiye dayanıklı, parça parça yükleme.

1) POST /api/yuklemeler            {dosya_adi, boyut, tur}  → {id, alinan}
2) PUT  /api/yuklemeler/{id}?baslangic=N   (gövde: ham bayt parçası)
   'baslangic' sunucudaki alınan bayt sayısına eşit olmalı; değilse 409 ve doğru konum döner.
3) GET  /api/yuklemeler/{id}       → {alinan}  (bağlantı koptuysa buradan devam edilir)
4) POST /api/yuklemeler/{id}/tamamla → dosya türüne göre işlenir (ör. şarkı kaydı + analiz işi)
"""

import os
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import settings_store, storage
from ..access import require_access
from ..db import get_session
from ..deps import actor, audit
from ..jobs import queue
from ..media import VIDEO_EXTS, probe
from ..models import MediaFile, Song, Upload
from ..music import title_from_filename, wav_info
from ..jobs.handlers import PermanentError

router = APIRouter(prefix="/api/yuklemeler", dependencies=[Depends(require_access)])

ALLOWED = {"sarki": {".wav"}, "video": VIDEO_EXTS}
MAX_CHUNK = 64 * 1024 * 1024


class UploadIn(BaseModel):
    dosya_adi: str = Field(min_length=1, max_length=255)
    boyut: int = Field(gt=0)
    tur: str


def _out(u: Upload) -> dict:
    return {"id": u.id, "dosya_adi": u.filename, "boyut": u.size, "alinan": u.received, "durum": u.status,
            "hedef_id": u.target_id}


def _get(s: Session, uid: str, lock: bool = False) -> Upload:
    u = s.get(Upload, uid, with_for_update=lock)
    if u is None:
        raise HTTPException(404, "Yükleme bulunamadı")
    return u


@router.post("")
def start(body: UploadIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    if body.tur not in ALLOWED:
        raise HTTPException(422, "Bu tür dosya henüz yüklenemiyor")
    ext = Path(body.dosya_adi).suffix.lower()
    if ext not in ALLOWED[body.tur]:
        raise HTTPException(422, f"Yalnızca {', '.join(sorted(ALLOWED[body.tur]))} dosyaları yüklenebilir")
    max_gb = float(settings_store.get(s, "yukleme.azami_dosya_gb", 4))
    if body.boyut > max_gb * 1024 ** 3:
        raise HTTPException(413, f"Dosya en fazla {max_gb:g} GB olabilir (Ayarlar'dan değiştirilebilir)")
    u = Upload(id=uuid.uuid4().hex, filename=storage.safe_filename(body.dosya_adi), kind=body.tur,
               size=body.boyut, received=0, created_by=actor(request))
    s.add(u)
    storage.upload_part(u.id).touch()
    return _out(u) | {"parca_mb": float(settings_store.get(s, "yukleme.parca_mb", 8))}


@router.get("/{uid}")
def status(uid: str, s: Session = Depends(get_session, scope="function")) -> dict:
    return _out(_get(s, uid))


@router.put("/{uid}")
async def chunk(uid: str, baslangic: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    u = _get(s, uid, lock=True)
    if u.status != "yukleniyor":
        raise HTTPException(409, "Bu yükleme kapanmış")
    if baslangic != u.received:
        raise HTTPException(409, {"mesaj": "Konum uyuşmuyor", "alinan": u.received})
    data = await request.body()
    if not data or len(data) > MAX_CHUNK:
        raise HTTPException(422, "Geçersiz parça boyutu")
    if u.received + len(data) > u.size:
        raise HTTPException(422, "Dosya bildirilen boyuttan büyük")
    part = storage.upload_part(uid)
    with open(part, "r+b" if part.exists() else "wb") as f:
        f.truncate(u.received)   # önceki yarım kalmış yazımı at
        f.seek(u.received)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    u.received += len(data)
    return _out(u)


@router.post("/{uid}/tamamla")
def finish(uid: str, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    u = _get(s, uid, lock=True)
    if u.status == "tamam":
        return _out(u)
    if u.received != u.size:
        raise HTTPException(409, {"mesaj": "Yükleme henüz bitmedi", "alinan": u.received})
    part = storage.upload_part(uid)
    if u.kind == "sarki":
        return _finish_song(s, u, part, request)
    if u.kind == "video":
        return _finish_video(s, u, part, request)
    raise HTTPException(422, "Bilinmeyen tür")


def _finish_song(s: Session, u: Upload, part: Path, request: Request) -> dict:
    try:
        info = wav_info(part)
    except PermanentError as e:
        u.status = "iptal"
        part.unlink(missing_ok=True)
        raise HTTPException(422, str(e)) from e
    digest = storage.sha256_file(part)
    existing = s.scalar(select(Song).where(Song.master_sha256 == digest))
    if existing is not None:
        # Aynı dosya daha önce yüklenmiş: ikinci kopyayı saklamaya gerek yok.
        u.status, u.target_id = "tamam", existing.id
        part.unlink(missing_ok=True)
        return _out(u) | {"tekrar": True, "mesaj": f"Bu dosya zaten kütüphanede: {existing.title}"}

    artist = str(settings_store.get(s, "muzik.sanatci_adi", ""))
    song = Song(title=title_from_filename(u.filename, artist), original_filename=u.filename, master_path="",
                master_sha256=digest, master_size=u.size, sample_rate=info["sample_rate"],
                channels=info["channels"], duration=info["duration"], created_by=u.created_by, corrected=[])
    s.add(song)
    s.flush()
    dest = storage.store_original(part, digest, u.filename)
    song.master_path = str(dest)
    u.status, u.target_id = "tamam", song.id
    queue.enqueue(s, "sarki_hazirla", {"sarki_id": song.id}, created_by=u.created_by)
    audit(s, request, "sarki_yuklendi", {"sarki_id": song.id, "dosya": u.filename})
    return _out(u) | {"tekrar": False, "baslik": song.title}


def _finish_video(s: Session, u: Upload, part: Path, request: Request) -> dict:
    try:
        info = probe(part)
    except PermanentError as e:
        u.status = "iptal"
        part.unlink(missing_ok=True)
        raise HTTPException(422, str(e)) from e
    digest = storage.sha256_file(part)
    existing = s.scalar(select(MediaFile).where(MediaFile.sha256 == digest))
    if existing is not None:
        u.status, u.target_id = "tamam", existing.id
        part.unlink(missing_ok=True)
        return _out(u) | {"tekrar": True, "mesaj": f"Bu video zaten arşivde: {existing.original_filename}"}
    m = MediaFile(source="yukleme", original_filename=u.filename, sha256=digest, size=u.size,
                  duration=info["duration"], width=info["width"], height=info["height"], fps=info["fps"],
                  video_codec=info["video_codec"], has_audio=info["has_audio"], orientation=info["orientation"],
                  probe=info, created_by=u.created_by)
    s.add(m)
    s.flush()
    m.original_path = str(storage.store_original(part, digest, u.filename, base=storage.originals_dir(digest)))
    u.status, u.target_id = "tamam", m.id
    queue.enqueue(s, "video_hazirla", {"medya_id": m.id}, created_by=u.created_by)
    audit(s, request, "video_yuklendi", {"medya_id": m.id, "dosya": u.filename})
    return _out(u) | {"tekrar": False, "baslik": u.filename}
