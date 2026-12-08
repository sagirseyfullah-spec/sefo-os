"""Tüm iş türlerini kaydeder. API ve işçi bunu içe aktarır."""

from . import handlers  # noqa: F401
from .. import drive, media, music  # noqa: F401
from ..lyrics import sync_job  # noqa: F401
