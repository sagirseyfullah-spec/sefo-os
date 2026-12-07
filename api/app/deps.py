"""Uç noktaların ortak yardımcıları."""

from urllib.parse import unquote

from fastapi import Request
from sqlalchemy.orm import Session

from .models import AuditLog


def actor(request: Request) -> str | None:
    """İsteğe bağlı 'ad' bilgisi (hesap yok; arayüz kullanıcının yazdığı adı başlıkta gönderir).
    Türkçe karakterler başlıkta URL-kodlu gelir."""
    name = unquote(request.headers.get("x-sefo-ad", "")).strip()
    return name[:120] or None


def audit(s: Session, request: Request, action: str, detail: dict | None = None) -> None:
    s.add(AuditLog(actor=actor(request), action=action, detail=detail or {}))
