"""Google Drive bağlantı ayarları ve tarama."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import drive
from ..access import require_access
from ..db import get_session
from ..deps import actor, audit
from ..jobs import queue
from ..models import DriveFolder, Job, MediaFile

router = APIRouter(prefix="/api/drive", dependencies=[Depends(require_access)])


def _job(s: Session) -> dict | None:
    j = s.scalar(select(Job).where(Job.type == "drive_tara").order_by(Job.id.desc()).limit(1))
    if j is None:
        return None
    return {"id": j.id, "durum": j.status, "ilerleme": float(j.progress or 0), "mesaj": j.message,
            "hata": (j.error or "").split("\n")[0] or None, "sonuc": j.result}


@router.get("")
def status(s: Session = Depends(get_session, scope="function")) -> dict:
    info = drive.load_credentials()
    counts = dict(s.execute(select(MediaFile.status, func.count()).where(MediaFile.source == "drive")
                            .group_by(MediaFile.status)).all())
    return {
        "bagli": bool(info),
        "hesap_eposta": info.get("client_email") if info else None,
        "klasorler": [{"id": f.id, "klasor_id": f.folder_id, "ad": f.name, "ekleyen": f.added_by,
                       "son_tarama": f.last_scan_at.isoformat() if f.last_scan_at else None, "sonuc": f.last_scan_result}
                      for f in s.scalars(select(DriveFolder).order_by(DriveFolder.id))],
        "sayilar": counts,
        "is": _job(s),
    }


class CredIn(BaseModel):
    json_metin: str = Field(min_length=10, max_length=20000)


@router.put("/kimlik")
def set_credentials(body: CredIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    try:
        info = drive.validate_credentials(body.json_metin)
        drive._token_cache.pop(info["client_email"], None)
        drive.access_token(info)  # Google'ın anahtarı gerçekten kabul ettiğini doğrula
    except drive.DriveError as e:
        raise HTTPException(422, str(e)) from e
    drive.save_credentials(info)
    audit(s, request, "drive_baglandi", {"hesap": info["client_email"]})
    return {"hesap_eposta": info["client_email"]}


@router.delete("/kimlik")
def remove_credentials(request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    drive.delete_credentials()
    audit(s, request, "drive_baglanti_kaldirildi", {})
    return {"ok": True}


class FolderIn(BaseModel):
    baglanti: str = Field(min_length=10, max_length=500)


@router.post("/klasorler")
def add_folder(body: FolderIn, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    try:
        fid = drive.parse_folder_id(body.baglanti)
    except drive.DriveError as e:
        raise HTTPException(422, str(e)) from e
    if s.scalar(select(DriveFolder).where(DriveFolder.folder_id == fid)):
        raise HTTPException(409, "Bu klasör zaten ekli")
    info = drive.load_credentials()
    if not info:
        raise HTTPException(409, "Önce Google servis hesabı anahtarını yükleyin")
    try:
        meta = drive.DriveClient(info).get(fid)
    except drive.DriveError as e:
        raise HTTPException(422, str(e)) from e
    if meta.get("mimeType") != drive.FOLDER_MIME:
        raise HTTPException(422, "Bu bağlantı bir klasör değil")
    f = DriveFolder(folder_id=fid, name=meta.get("name") or fid, added_by=actor(request))
    s.add(f)
    s.flush()
    queue.enqueue(s, "drive_tara", {}, created_by=actor(request))
    audit(s, request, "drive_klasor_eklendi", {"klasor": f.name})
    return {"id": f.id, "ad": f.name}


@router.delete("/klasorler/{fid}")
def remove_folder(fid: int, request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    f = s.get(DriveFolder, fid)
    if f is None:
        raise HTTPException(404, "Klasör bulunamadı")
    audit(s, request, "drive_klasor_kaldirildi", {"klasor": f.name})
    s.delete(f)
    return {"ok": True}


@router.post("/tara")
def start_scan(request: Request, s: Session = Depends(get_session, scope="function")) -> dict:
    if not drive.load_credentials():
        raise HTTPException(409, "Önce Google servis hesabı anahtarını yükleyin")
    if not s.scalar(select(DriveFolder.id).limit(1)):
        raise HTTPException(409, "Önce bir Drive klasörü ekleyin")
    j = _job(s)
    if j and j["durum"] in queue.ACTIVE:
        raise HTTPException(409, "Tarama zaten sürüyor")
    job = queue.enqueue(s, "drive_tara", {}, created_by=actor(request))
    return {"is_id": job.id}
