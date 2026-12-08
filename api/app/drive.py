"""Google Drive bağlantısı — YALNIZCA OKUMA.

- Kimlik: Google "servis hesabı" anahtarı. Ayarlar ekranından yüklenir, sunucuda veri klasöründe
  yalnızca sahibinin okuyabileceği bir dosyada saklanır; ekrana ve kayıtlara asla yazılmaz.
- İzin kapsamı drive.readonly: sistem Drive'da hiçbir şeyi değiştiremez, silemez, yükleyemez.
- Tarama yalnızca dosya LİSTESİNİ çıkarır (indirme yok). Video ancak "hazırla" denince indirilir,
  hafif kopyası alınır ve indirilen geçici dosya silinir.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator

import requests
from sqlalchemy import select

from . import settings_store, storage
from .config import env
from .db import session_scope
from .jobs import queue
from .jobs.handlers import Context, PermanentError, handler
from .media import VIDEO_EXTS, make_proxy_and_thumb, probe
from .models import DriveFolder, Job, MediaFile

log = logging.getLogger("sefo.drive")

API = "https://www.googleapis.com/drive/v3"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
FOLDER_MIME = "application/vnd.google-apps.folder"
LIST_FIELDS = ("nextPageToken,files(id,name,mimeType,size,md5Checksum,modifiedTime,"
               "videoMediaMetadata(width,height,durationMillis),shortcutDetails)")


class DriveError(Exception):
    """Kullanıcıya gösterilecek, anlaşılır Drive hatası."""


# ---- Kimlik bilgisi ----

def credentials_path() -> Path:
    custom = env().google_service_account_file
    if custom and Path(custom).exists():
        return Path(custom)
    return Path(env().data_dir) / "secrets" / "google-service-account.json"


def load_credentials() -> dict | None:
    p = credentials_path()
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def validate_credentials(text: str) -> dict:
    try:
        info = json.loads(text)
    except ValueError as e:
        raise DriveError("Dosya geçerli bir JSON değil. Google'dan indirdiğiniz .json dosyasını seçin.") from e
    if not isinstance(info, dict) or info.get("type") != "service_account":
        raise DriveError("Bu bir servis hesabı anahtarı değil (type: service_account olmalı).")
    for k in ("client_email", "private_key", "token_uri"):
        if not info.get(k):
            raise DriveError(f"Anahtar dosyasında '{k}' eksik.")
    return info


def save_credentials(info: dict) -> None:
    p = Path(env().data_dir) / "secrets" / "google-service-account.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(p.parent, 0o700)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(info, f)
    tmp.replace(p)


def delete_credentials() -> None:
    p = Path(env().data_dir) / "secrets" / "google-service-account.json"
    p.unlink(missing_ok=True)


def _fetch_token(info: dict) -> str:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    try:
        creds = service_account.Credentials.from_service_account_info(info, scopes=[SCOPE])
        creds.refresh(Request())
    except Exception as e:  # noqa: BLE001
        raise DriveError(f"Google anahtarı kabul etmedi: {e}") from e
    return creds.token


_token_cache: dict[str, tuple[str, float]] = {}


def access_token(info: dict) -> str:
    key = info["client_email"]
    tok = _token_cache.get(key)
    if tok and tok[1] > time.time() + 60:
        return tok[0]
    t = _fetch_token(info)
    _token_cache[key] = (t, time.time() + 3000)
    return t


# ---- Drive istemcisi ----

@dataclass
class DriveClient:
    info: dict
    session: requests.Session | None = None

    def __post_init__(self) -> None:
        self.session = self.session or requests.Session()

    def _get(self, url: str, params: dict | None = None, stream: bool = False, timeout: float = 60) -> requests.Response:
        params = {"supportsAllDrives": "true", **(params or {})}
        for attempt in range(5):
            r = self.session.get(url, params=params, stream=stream, timeout=timeout,
                                 headers={"Authorization": f"Bearer {access_token(self.info)}"})
            if r.status_code in (429, 500, 502, 503, 504) or (r.status_code == 403 and "rateLimit" in r.text):
                time.sleep(min(30, 2 ** attempt))
                continue
            if r.status_code == 401:
                _token_cache.pop(self.info["client_email"], None)
                continue
            return r
        return r

    @staticmethod
    def _raise(r: requests.Response, what: str) -> None:
        if r.status_code == 404:
            raise DriveError(f"{what} bulunamadı ya da servis hesabıyla paylaşılmamış. "
                             "Klasörü servis hesabının e-posta adresiyle 'Görüntüleyen' olarak paylaşın.")
        if r.status_code == 403:
            raise DriveError(f"{what} için erişim izni yok (403). Google Drive API açık mı, klasör paylaşıldı mı?")
        if r.status_code >= 400:
            raise DriveError(f"Drive hatası ({r.status_code}): {r.text[:300]}")

    def get(self, file_id: str) -> dict:
        r = self._get(f"{API}/files/{file_id}", {"fields": "id,name,mimeType,size,md5Checksum,modifiedTime,shortcutDetails"})
        self._raise(r, "Klasör/dosya")
        return r.json()

    def children(self, folder_id: str) -> Iterator[dict]:
        token = None
        while True:
            params = {"q": f"'{folder_id}' in parents and trashed = false", "fields": LIST_FIELDS, "pageSize": "1000",
                      "includeItemsFromAllDrives": "true", "corpora": "allDrives"}
            if token:
                params["pageToken"] = token
            r = self._get(f"{API}/files", params)
            self._raise(r, "Klasör")
            data = r.json()
            yield from data.get("files", [])
            token = data.get("nextPageToken")
            if not token:
                return

    def download(self, file_id: str, dest: Path, on_progress: Callable[[int], None] | None = None,
                 chunk: int = 8 * 1024 * 1024) -> tuple[str, str]:
        """Dosyayı indirir. Döndürür: (sha256, md5). Drive'daki dosyaya dokunmaz."""
        r = self._get(f"{API}/files/{file_id}", {"alt": "media"}, stream=True, timeout=120)
        self._raise(r, "Dosya")
        sha, md5, done = hashlib.sha256(), hashlib.md5(), 0  # noqa: S324 — Drive'ın özetiyle karşılaştırma için
        tmp = dest.with_suffix(dest.suffix + ".part")
        try:
            with tmp.open("wb") as f:
                for block in r.iter_content(chunk_size=chunk):
                    if not block:
                        continue
                    f.write(block)
                    sha.update(block)
                    md5.update(block)
                    done += len(block)
                    if on_progress:
                        on_progress(done)
            tmp.replace(dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        finally:
            r.close()
        return sha.hexdigest(), md5.hexdigest()


def client() -> DriveClient:
    info = load_credentials()
    if not info:
        raise PermanentError("Google Drive bağlı değil: Ayarlar'dan servis hesabı anahtarını yükleyin.")
    return DriveClient(info)


def parse_folder_id(link: str) -> str:
    link = link.strip()
    m = re.search(r"/folders/([A-Za-z0-9_-]{10,})", link) or re.search(r"[?&]id=([A-Za-z0-9_-]{10,})", link)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{10,}", link):
        return link
    raise DriveError("Bu bir Drive klasör bağlantısı gibi görünmüyor.")


def is_video(f: dict) -> bool:
    if f.get("mimeType", "").startswith("video/"):
        return True
    return Path(f.get("name", "")).suffix.lower() in VIDEO_EXTS


def _orientation(w: int | None, h: int | None) -> str | None:
    if not w or not h:
        return None
    return "dikey" if h > w * 1.05 else "yatay" if w > h * 1.05 else "kare"


# ---- İşler ----

@handler("drive_tara", "Drive taraması")
def scan(ctx: Context) -> dict:
    """İzlenen klasörlerdeki videoları listeler (indirmeden). Yeni dosyaları 'listede' olarak ekler."""
    dc = client()
    with session_scope() as s:
        folders = [(f.id, f.folder_id, f.name) for f in s.scalars(select(DriveFolder).order_by(DriveFolder.id))]
        auto_prepare = bool(settings_store.get(s, "drive.yeni_dosyalari_otomatik_hazirla", False))
    if not folders:
        raise PermanentError("İzlenen Drive klasörü yok.")
    totals = {"yeni": 0, "mevcut": 0, "kopya": 0, "klasor": 0, "video_disi": 0}
    for n, (fid_db, folder_id, fname) in enumerate(folders):
        res = {"yeni": 0, "mevcut": 0, "kopya": 0, "klasor": 0, "video_disi": 0}
        stack: list[tuple[str, str]] = [(folder_id, "")]
        seen: set[str] = set()
        while stack:
            cur, path = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            res["klasor"] += 1
            ctx.progress(100 * n / len(folders) + min(99, res["klasor"]) / len(folders),
                         f"{fname}: {res['klasor']} klasör, {res['yeni']} yeni video")
            batch = list(dc.children(cur))
            with session_scope() as s:
                for f in batch:
                    target = f
                    if f.get("mimeType") == "application/vnd.google-apps.shortcut" and f.get("shortcutDetails"):
                        sd = f["shortcutDetails"]
                        if sd.get("targetMimeType") == FOLDER_MIME:
                            stack.append((sd["targetId"], f"{path}/{f['name']}".strip("/")))
                        continue
                    if target.get("mimeType") == FOLDER_MIME:
                        stack.append((target["id"], f"{path}/{target['name']}".strip("/")))
                        continue
                    if not is_video(target):
                        res["video_disi"] += 1
                        continue
                    existing = s.scalar(select(MediaFile).where(MediaFile.source == "drive", MediaFile.source_ref == target["id"]))
                    if existing:
                        res["mevcut"] += 1
                        existing.drive_path = path or None
                        continue
                    md5 = target.get("md5Checksum")
                    if md5 and s.scalar(select(MediaFile.id).where(MediaFile.drive_md5 == md5).limit(1)):
                        res["kopya"] += 1
                        continue
                    vm = target.get("videoMediaMetadata") or {}
                    w, h = vm.get("width"), vm.get("height")
                    m = MediaFile(source="drive", source_ref=target["id"], original_filename=target["name"][:300],
                                  size=int(target.get("size") or 0), drive_md5=md5, drive_path=path or None,
                                  duration=(int(vm["durationMillis"]) / 1000) if vm.get("durationMillis") else None,
                                  width=w, height=h, orientation=_orientation(w, h), status="listede", created_by="Drive")
                    s.add(m)
                    s.flush()
                    res["yeni"] += 1
                    if auto_prepare:
                        m.status = "hazirlaniyor"
                        queue.enqueue(s, "drive_hazirla", {"medya_id": m.id}, created_by="Drive")
        with session_scope() as s:
            row = s.get(DriveFolder, fid_db)
            if row:
                row.last_scan_at, row.last_scan_result = datetime.now(timezone.utc), res
        for k in totals:
            totals[k] += res[k]
    return totals


def _mark_failed(payload: dict) -> None:
    with session_scope() as s:
        m = s.get(MediaFile, int(payload["medya_id"]))
        if m is not None:
            m.status = "hata"


@handler("drive_hazirla", "Drive videosu hazırlama", on_final_failure=_mark_failed)
def prepare(ctx: Context) -> dict:
    """Videoyu Drive'dan geçici olarak indirir, hafif kopya + küçük resim üretir, geçici dosyayı siler."""
    mid = int(ctx.payload["medya_id"])
    with session_scope() as s:
        m = s.get(MediaFile, mid)
        if m is None or m.source != "drive" or not m.source_ref:
            raise PermanentError("Drive videosu bulunamadı")
        file_id, size, expected_md5 = m.source_ref, int(m.size or 0), m.drive_md5
        name = m.original_filename
    dc = client()
    cache = Path(env().data_dir) / "cache" / "drive"
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / f"{file_id}{Path(name).suffix.lower() or '.mp4'}"
    try:
        last = [0.0]

        def prog(done: int) -> None:
            pct = 40 * done / size if size else 20
            if pct - last[0] >= 1:
                last[0] = pct
                ctx.progress(pct, f"Drive'dan okunuyor: {done // 1_000_000} / {size // 1_000_000 or '?'} MB")

        ctx.progress(1, "Drive'dan okunuyor")
        sha, md5 = dc.download(file_id, dest, prog)
        if expected_md5 and md5 != expected_md5:
            raise RuntimeError("İndirilen dosya Drive'dakiyle aynı değil (özet tutmadı); yeniden denenecek.")
        info = probe(dest)

        with session_scope() as s:
            dup = s.scalar(select(MediaFile).where(MediaFile.sha256 == sha, MediaFile.id != mid))
            m = s.get(MediaFile, mid)
            if dup is not None:
                m.status, m.notes = "kopya", f"Arşivde zaten var (#{dup.id})"
                return {"kopya_of": dup.id}
            m.sha256, m.probe = sha, info
            m.duration, m.width, m.height, m.fps = info["duration"], info["width"], info["height"], info["fps"]
            m.video_codec, m.has_audio, m.orientation = info["video_codec"], info["has_audio"], info["orientation"]
        make_proxy_and_thumb(ctx, mid, dest, 42, 55)
    finally:
        dest.unlink(missing_ok=True)  # geçici kopya; orijinal Drive'da kalır
    return {"hazir": True}


# ---- Zamanlayıcı (işçi döngüsünden çağrılır) ----

_last_tick = [0.0]


def scheduler_tick() -> None:
    """Ayarlanan aralıkla otomatik Drive taraması kuyruğa ekler."""
    now = time.time()
    if now - _last_tick[0] < 60:
        return
    _last_tick[0] = now
    if not credentials_path().exists():
        return
    with session_scope() as s:
        minutes = float(settings_store.get(s, "drive.otomatik_tarama_dakika", 0) or 0)
        if minutes <= 0 or not s.scalar(select(DriveFolder.id).limit(1)):
            return
        last = s.scalar(select(Job).where(Job.type == "drive_tara").order_by(Job.id.desc()).limit(1))
        if last is not None:
            if last.status in queue.ACTIVE:
                return
            if last.created_at and (datetime.now(timezone.utc) - last.created_at).total_seconds() < minutes * 60:
                return
        queue.enqueue(s, "drive_tara", {}, created_by="Otomatik")
