"""Runway ham görüntü arşivi.

Runway'den indirilen her ham video (yazısız, müziksiz) ayrıca arşivlenir; arşiv, video silinse de kalır.
Arşivdeki görüntüler başka şarkılarda ve stillerde ücretsiz olarak yeniden kullanılabilir ("Runway arşivi" motoru).
Her görüntünün yanında küçük bir bilgi dosyası (.json) tutulur: istem, model, süre, hangi şarkı/fikir için üretildiği.
"""

from __future__ import annotations

import json
import re
import shutil
import zlib
from datetime import datetime, timezone
from pathlib import Path

from .. import storage

_SAFE = re.compile(r"^[A-Za-z0-9_-]{4,80}$")
_STOP = {"the", "and", "with", "no", "of", "in", "on", "a", "an", "at", "to", "or", "any", "only", "very", "from",
         "colors", "shot", "camera", "vertical", "single", "continuous", "slow", "static", "steady", "motion", "text",
         "letters", "logos", "cuts", "scene", "changes", "sudden", "moves", "gentle", "ambient", "loops", "seamlessly",
         "that", "recognizable", "human", "faces", "person", "distant", "silhouette", "seen", "behind"}


def folder() -> Path:
    p = storage.root() / "arsiv" / "runway"
    p.mkdir(parents=True, exist_ok=True)
    return p


def path(aid: str) -> Path | None:
    if not _SAFE.match(aid or ""):
        return None
    p = folder() / f"{aid}.mp4"
    return p if p.exists() else None


def add(src: Path, task_id: str, meta: dict) -> dict | None:
    """Ham videoyu arşive kopyalar (aynı görev ikinci kez eklenmez)."""
    aid = re.sub(r"[^A-Za-z0-9_-]", "", task_id)[:80]
    if not _SAFE.match(aid) or not src.exists():
        return None
    dest = folder() / f"{aid}.mp4"
    info = folder() / f"{aid}.json"
    if not dest.exists():
        tmp = dest.with_suffix(".tmp")
        shutil.copyfile(src, tmp)
        tmp.replace(dest)
    if not info.exists():
        data = {"id": aid, "tarih": datetime.now(timezone.utc).isoformat(timespec="seconds"), **meta,
                "boyut": dest.stat().st_size}
        info.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return json.loads(info.read_text(encoding="utf-8"))


def items() -> list[dict]:
    out = []
    for j in folder().glob("*.json"):
        try:
            d = json.loads(j.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (folder() / f"{d.get('id')}.mp4").exists():
            out.append(d)
    return sorted(out, key=lambda d: d.get("tarih", ""), reverse=True)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-zçğıöşü]{3,}", (text or "").lower()) if w not in _STOP}


def pick(idea: dict, exclude: set[str], seed: int) -> dict | None:
    """Fikre en çok benzeyen (istemindeki kelimeler), bu projede henüz kullanılmamış arşiv görüntüsü."""
    allx = items()
    if not allx:
        return None
    want = _words(" ".join([*(idea.get("sahneler") or []), *(idea.get("arama_kelimeleri") or []),
                            idea.get("atmosfer") or "", idea.get("renk_paleti") or "", idea.get("baslik") or ""]))
    fresh = [d for d in allx if d["id"] not in exclude] or allx
    return max(fresh, key=lambda d: (len(want & _words(d.get("istem", "") + " " + d.get("fikir", ""))),
                                     (zlib.crc32(d["id"].encode()) ^ seed) & 0xFFFF))
