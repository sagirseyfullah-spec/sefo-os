"""Ayarların veritabanından okunması ve varsayılanların ilk yüklemesi."""

from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import env
from .models import AppSetting, StylePreset, SystemSecret, ViralFormat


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
    # Stil ön ayarları sürümlüdür: yeni sürümde eklenenler var olan kurulumlara da (aynı adda yoksa) eklenir.
    # Kullanıcının sildiği ya da düzenlediği ön ayarlar geri getirilmez/üzerine yazılmaz.
    marker = s.get(SystemSecret, "stil_tohum_surumu")
    has_any = s.scalar(select(StylePreset.id).limit(1)) is not None
    done = int(marker.value) if marker else (1 if has_any else 0)
    names = set(s.scalars(select(StylePreset.name)))
    top = done
    for p in data.get("presets", []):
        v = int(p.get("surum", 1))
        top = max(top, v)
        if v > done and p["name"] not in names:
            s.add(StylePreset(name=p["name"], kind=p["kind"], params=p["params"]))
    if marker is None:
        s.add(SystemSecret(key="stil_tohum_surumu", value=str(top)))
    else:
        marker.value = str(top)
    # 2026-12-09: kullanıcı onayıyla fikir üretimi bir kez Claude Haiku'ya geçirildi. Sonradan Ayarlar'da
    # yapılan değişiklikler korunur (işaret varsa tekrar çalışmaz).
    if s.get(SystemSecret, "fikir_haiku_gecisi") is None:
        for key, val in (("yapay_zeka.fikir_saglayici", "claude"), ("yapay_zeka.model", "claude-haiku-5-5")):
            row = s.get(AppSetting, key)
            if row is not None:
                row.value = val
        s.add(SystemSecret(key="fikir_haiku_gecisi", value="1"))
    if s.scalar(select(ViralFormat.id).limit(1)) is None:
        for f in data.get("viral_formatlar", []):
            s.add(ViralFormat(name=f["name"], hook=f.get("hook", ""), visuals=f.get("visuals", ""), why=f.get("why", ""),
                              description=f.get("description", ""), origin="hazir"))
    s.flush()


def section_labels() -> dict[str, str]:
    return {k: v.get("label", k) for k, v in load_defaults().get("settings", {}).items()}


def get(s: Session, key: str, default: Any = None) -> Any:
    row = s.get(AppSetting, key)
    return row.value if row is not None else default


def get_section(s: Session, section: str) -> dict[str, Any]:
    rows = s.scalars(select(AppSetting).where(AppSetting.section == section))
    return {r.key.split(".", 1)[1]: r.value for r in rows}
