"""Sunucu komutları.

  python -m app.cli baglanti-yenile         → yeni gizli giriş bağlantısı üretir ve gösterir
  python -m app.cli kesitleri-sifirla       → bütün konser kesitlerini (dosyalarıyla) siler, sıradaki kesim işlerini iptal eder.
                                              Konser videolarına ve şarkı videolarına dokunmaz.
  python -m app.cli kesitleri-yeniden-cikar → hazır bütün konser videoları için kesim işini sıraya alır
  python -m app.cli kesit-partisi [adet]    → kullanılmamış en iyi videolardan bir parti (varsayılan Ayarlar: 40) keser
"""

import sys

from . import access
from .db import session_scope
from .startup import init_db


def reset_clips() -> tuple[int, int]:
    from pathlib import Path

    from sqlalchemy import select

    from .jobs import queue
    from .models import Clip, Job
    with session_scope() as s:
        jobs = 0
        for j in s.scalars(select(Job).where(Job.type == "kesit_cikar", Job.status.in_(queue.ACTIVE))):
            queue.request_cancel(s, j)
            jobs += 1
        clips = 0
        for c in s.scalars(select(Clip)):
            for p in (c.output_path, c.thumb_path):
                if p:
                    Path(p).unlink(missing_ok=True)
            s.delete(c)
            clips += 1
    return clips, jobs


def restart_clips() -> int:
    from sqlalchemy import select

    from .jobs import queue
    from .models import Job, MediaFile
    with session_scope() as s:
        busy = {int(j.payload.get("medya_id", 0)) for j in s.scalars(select(Job).where(
            Job.type == "kesit_cikar", Job.status.in_(queue.ACTIVE)))}
        n = 0
        for m in s.scalars(select(MediaFile).where(MediaFile.status == "hazir").order_by(MediaFile.id)):
            if m.id not in busy:
                queue.enqueue(s, "kesit_cikar", {"medya_id": m.id}, created_by="Yeniden çıkarma")
                n += 1
    return n


def main(argv: list[str]) -> int:
    cmd = argv[:1]
    if cmd == ["kesitleri-sifirla"]:
        init_db()
        clips, jobs = reset_clips()
        print(f"{clips} kesit silindi, {jobs} kesim işi iptal edildi. Konser videoları yerinde duruyor.")
        return 0
    if cmd == ["kesitleri-yeniden-cikar"]:
        init_db()
        print(f"{restart_clips()} video için kesim sıraya alındı.")
        return 0
    if cmd == ["kesit-partisi"]:
        init_db()
        from .clips import start_batch
        res = start_batch(int(argv[1]) if len(argv) > 1 else None, created_by="Komut")
        for v in res["videolar"]:
            print(f"  #{v['id']} {v['ad']} ({v['neden']})")
        print(f"{res['secilen']} video kesime alındı, {res['kalan']} video sırada bekliyor.")
        return 0
    if cmd != ["baglanti-yenile"]:
        print(__doc__)
        return 2
    init_db()
    with session_scope() as s:
        code = access.rotate_code(s)
    print("Yeni gizli bağlantı (eskisi artık çalışmaz):")
    print(access.link_for(code))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
