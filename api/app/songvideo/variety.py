"""Çeşitlilik planı: aynı fikirden birden çok video istendiğinde her videonun renk havası, efekti,
kamera hareketi ve söz stili farklı seçilir.

Kural (kilit): proje ayarında belirli bir değer seçildiyse o değer KİLİTLİDİR ve tüm videolarda aynıdır.
"Otomatik" bırakılan boyutlarda sistem, bu projede o fikirle en az kullanılmış seçeneği seçer
(ilk video fikrin önerisine uyar). Seçenekler Ayarlar'daki ön ayarlardan gelir; kodda sabit liste yoktur.
Yapay zekâ kullanılmaz, ücretsizdir.
"""

from __future__ import annotations

import random
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ProductionItem, StylePreset

# boyut -> (proje ayarındaki anahtar, ön ayar türü)
DIMENSIONS = {"renk": ("renk_havasi", "renk"), "efekt": ("efekt", "efekt"), "hareket": ("hareket", "hareket"), "stil": ("stil_id", "soz")}
NEUTRAL = {"efekt": "yok", "hareket": "yok"}


def options(s: Session) -> dict[str, list[dict]]:
    """Her boyut için seçenekler: [{id, ad, params}] (Ayarlar'daki sırayla)."""
    out: dict[str, list[dict]] = {k: [] for k in DIMENSIONS}
    kind_to_dim = {v[1]: k for k, v in DIMENSIONS.items()}
    for p in s.scalars(select(StylePreset).where(StylePreset.kind.in_(list(kind_to_dim))).order_by(StylePreset.id)):
        out[kind_to_dim[p.kind]].append({"id": p.id, "ad": p.name, "params": dict(p.params or {})})
    return out


def _locked(dim: str, settings: dict, opts: list[dict]) -> dict | None:
    key = DIMENSIONS[dim][0]
    val = settings.get(key)
    if dim == "stil":
        return next((o for o in opts if val is not None and o["id"] == int(val)), None)
    if val and val != "otomatik":
        return next((o for o in opts if o["ad"] == val), None)
    return None


def _preferred(dim: str, idea: dict, opts: list[dict]) -> dict | None:
    """Fikrin önerdiği seçenek; efekt/harekette fikir öneri yapmaz, sade olan tercih edilir."""
    if dim == "renk":
        name = idea.get("renk_havasi")
    elif dim == "stil":
        name = idea.get("stil_adi")
    else:
        return next((o for o in opts if o["params"].get("tur") == NEUTRAL[dim]), None)
    return next((o for o in opts if o["ad"] == name), None)


def existing_plans(s: Session, project_id: int | None, idea_index: int | None, exclude_id: int | None = None) -> list[dict]:
    if project_id is None:
        return []
    q = select(ProductionItem.plan).where(ProductionItem.project_id == project_id, ProductionItem.idea_index == idea_index,
                                          ProductionItem.status.not_in(("iptal",)))
    if exclude_id:
        q = q.where(ProductionItem.id != exclude_id)
    return [p for p in s.scalars(q) if p]


def combo(plan: dict) -> tuple:
    return tuple(plan.get(d) for d in DIMENSIONS)


def make_plans(opts: dict[str, list[dict]], settings: dict, idea: dict, n: int, previous: list[dict], *,
               vary: bool = True, seed: int = 0, avoid: list[dict] | None = None) -> list[dict]:
    """n video için plan üretir. previous: aynı fikrin daha önceki planları (kullanım sayımı için).
    avoid: tekrarlanmaması gereken planlar (ör. kalite kontrolden kalan)."""
    rnd = random.Random(seed)
    used = {d: Counter(p.get(d) for p in previous) for d in DIMENSIONS}
    seen = {combo(p) for p in [*previous, *(avoid or [])]}
    plans = []
    for _ in range(n):
        plan: dict = {"kilitli": []}
        for dim, opts_d in opts.items():
            lock = _locked(dim, settings, opts_d)
            if lock:
                plan[dim], plan[f"{dim}_id"] = lock["ad"], lock["id"]
                plan["kilitli"].append(dim)
                continue
            if not opts_d:
                plan[dim], plan[f"{dim}_id"] = None, None
                continue
            pref = _preferred(dim, idea, opts_d)
            if not vary:
                pick = pref or opts_d[0]
            else:
                low = min(used[dim][o["ad"]] for o in opts_d)
                ties = [o for o in opts_d if used[dim][o["ad"]] == low]
                pick = pref if pref in ties else rnd.choice(ties)
            plan[dim], plan[f"{dim}_id"] = pick["ad"], pick["id"]
        # Tamamen aynı plan tekrarlanmasın: kilitsiz bir boyutu bir sonraki az kullanılan seçeneğe kaydır.
        if vary and combo(plan) in seen:
            free = sorted((d for d in opts if d not in plan["kilitli"] and len(opts[d]) > 1), key=lambda d: -len(opts[d]))
            for dim in free:
                for o in sorted(opts[dim], key=lambda o: (used[dim][o["ad"]], rnd.random())):
                    trial = {**plan, dim: o["ad"], f"{dim}_id": o["id"]}
                    if combo(trial) not in seen:
                        plan = trial
                        break
                if combo(plan) not in seen:
                    break
        for dim in opts:
            used[dim][plan.get(dim)] += 1
        seen.add(combo(plan))
        plans.append(plan)
    return plans


def params_for(opts: dict[str, list[dict]], plan: dict | None, dim: str) -> dict | None:
    if not plan:
        return None
    pid = plan.get(f"{dim}_id")
    o = next((o for o in opts.get(dim, []) if o["id"] == pid), None) or \
        next((o for o in opts.get(dim, []) if o["ad"] == plan.get(dim)), None)
    return dict(o["params"]) if o else None
