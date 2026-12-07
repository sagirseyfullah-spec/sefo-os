"""Sunucu komutları.

  python -m app.cli baglanti-yenile   → yeni gizli giriş bağlantısı üretir ve gösterir
"""

import sys

from . import access
from .db import session_scope
from .startup import init_db


def main(argv: list[str]) -> int:
    if argv[:1] != ["baglanti-yenile"]:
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
