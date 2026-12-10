"""Gizli bağlantı ile erişim.

Hesap/şifre yoktur (kullanıcı kararı). Uygulamaya girmek için gizli bağlantı gerekir:
  {PUBLIC_URL}/g/{kod}
Bağlantı açılınca tarayıcıya bir erişim çerezi yazılır. Veritabanında kodun kendisi değil,
yalnızca SHA-256 özeti saklanır. Bağlantı yenilenince eski kod ve onunla verilmiş çerezler geçersiz olur.
"""

import hashlib
import hmac
import secrets

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from .config import env
from .db import session_scope
from .models import SystemSecret

COOKIE_NAME = "sefo_erisim"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365
_KEY = "erisim_kodu_ozeti"


def _digest(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def rotate_code(s: Session) -> str:
    """Yeni bir gizli kod üretir, özetini kaydeder ve kodu döndürür (kod yalnızca bu an görülebilir)."""
    code = secrets.token_urlsafe(32)
    row = s.get(SystemSecret, _KEY)
    if row is None:
        s.add(SystemSecret(key=_KEY, value=_digest(code)))
    else:
        row.value = _digest(code)
    s.flush()
    return code


def has_code(s: Session) -> bool:
    return s.get(SystemSecret, _KEY) is not None


def is_valid(s: Session, code: str | None) -> bool:
    if not code:
        return False
    row = s.get(SystemSecret, _KEY)
    return row is not None and hmac.compare_digest(row.value, _digest(code))


def link_for(code: str) -> str:
    return f"{env().public_url.rstrip('/')}/g/{code}"


def require_access(request: Request) -> None:
    """Geçerli erişim çerezi yoksa sayfa yokmuş gibi 404 döner (adresin varlığı belli olmasın).

    Kendi kısa oturumunu açıp hemen kapatır: Depends(get_session) olsaydı bağlantı yanıtın son baytı
    gidene kadar tutulurdu ve mobilde izlenen birkaç video bağlantı havuzunu doldurup tüm uygulamayı kilitlerdi."""
    with session_scope() as s:
        ok = is_valid(s, request.cookies.get(COOKIE_NAME))
    if not ok:
        raise HTTPException(status_code=404)
