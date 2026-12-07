"""Ayarların veritabanından okunması ve varsayılanların ilk yüklemesi."""

from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import env
from .models import AppSetting, StylePreset


def load_defaults() -> dict:
    with open(env().defaults_file, encoding="utf-8") as f:
        return yaml.safe_load(f)


def seed_defaults(s: Session) -> None:
    """Veritabanında olmayan ayarları ekler; var olanların üzerine yazmaz."""
    data = load_defaults()
    existing = set(s.scalars(select(AppSetting.key)))
    for section, spec in data.get("settings", {}).items():
        for name, item in spec["values"].items():
            key = f"{section}.{name}"
            if key not in existing:
                s.add(AppSetting(key=key, section=section, value=item["value"], label=item.get("label", "")))
    if s.scalar(select(StylePreset.id).limit(1)) is None:
        for p in data.get("presets", []):
            s.add(StylePreset(name=p["name"], kind=p["kind"], params=p["params"]))
    s.flush()


def section_labels() -> dict[str, str]:
    return {k: v.get("label", k) for k, v in load_defaults().get("settings", {}).items()}


def get(s: Session, key: str, default: Any = None) -> Any:
    row = s.get(AppSetting, key)
    return row.value if row is not None else default


def get_section(s: Session, section: str) -> dict[str, Any]:
    rows = s.scalars(select(AppSetting).where(AppSetting.section == section))
    return {r.key.split(".", 1)[1]: r.value for r in rows}
