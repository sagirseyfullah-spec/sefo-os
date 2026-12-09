"""Efektler ve kamera hareketleri → ffmpeg süzgeçleri.

Görünüm değerleri (tür, şiddet, miktar, renk) Ayarlar'daki "efekt" ve "hareket" ön ayarlarından gelir;
burada yalnızca bu değerlerin süzgece çevrilmesi vardır. Bilinmeyen tür = etkisiz.
"""

from __future__ import annotations

import re

EFFECTS = ("yok", "gren", "parlama", "isik_sizmasi", "kromatik", "titreme")
MOTIONS = ("yok", "yakinlas", "uzaklas", "sola", "saga", "nefes")


def _clamp(v, lo: float, hi: float, default: float) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def _hex(c: str | None, default: str = "FF8A3D") -> str:
    h = (c or "").lstrip("#")
    return h.upper() if re.fullmatch(r"[0-9a-fA-F]{6}", h) else default


def motion(params: dict | None, d: float, w: int, h: int, fps: int, index: int = 0) -> str:
    """Tek görüntüye uygulanacak hareket (giriş zaten w×h kırpılmış). Boş = sabit."""
    p = params or {}
    kind = p.get("tur", "yok")
    a = _clamp(p.get("miktar", 0.08), 0.0, 0.25, 0.08)
    if kind not in MOTIONS or kind == "yok" or a <= 0 or d <= 0:
        return ""
    if kind == "nefes":
        kind = "yakinlas" if index % 2 == 0 else "uzaklas"
    n = max(1, int(round(d * fps)))
    if kind in ("yakinlas", "uzaklas"):
        z = f"1+{a:.4f}*on/{n}" if kind == "yakinlas" else f"{1 + a:.4f}-{a:.4f}*on/{n}"
        # Önce 2 kat büyütülür: yakınlaşma piksel piksel titremeden, yumuşak görünür.
        return (f"scale={w * 2}:{h * 2},zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                f":d=1:s={w}x{h}:fps={fps}")
    W, H = int(round(w * (1 + a) / 2) * 2), int(round(h * (1 + a) / 2) * 2)
    x = f"(iw-ow)*t/{d:.3f}" if kind == "saga" else f"(iw-ow)*(1-t/{d:.3f})"
    return f"scale={W}:{H},crop={w}:{h}:x='{x}':y='(ih-oh)/2'"


def effect(params: dict | None, w: int, h: int, length: float, fps: int, src: str, dst: str) -> str:
    """Tüm videoya uygulanacak efekt: [src] → [dst] süzgeç zinciri. Efekt yoksa basit kopya."""
    p = params or {}
    kind = p.get("tur", "yok")
    k = _clamp(p.get("siddet", 0.5), 0.0, 1.0, 0.5)
    if kind not in EFFECTS or kind == "yok" or k <= 0:
        return f"[{src}]null[{dst}]"
    if kind == "gren":
        return f"[{src}]noise=alls={int(round(8 + 22 * k))}:allf=t+u[{dst}]"
    if kind == "kromatik":
        sh = int(round(2 + 6 * k))
        return f"[{src}]rgbashift=rh=-{sh}:bh={sh},noise=alls={int(round(4 + 8 * k))}:allf=t[{dst}]"
    if kind == "titreme":
        b = 0.05 * k
        return f"[{src}]eq=brightness='{b:.4f}*sin(2*PI*t*1.7)+{b / 2:.4f}*sin(2*PI*t*5.3)':eval=frame[{dst}]"
    if kind == "parlama":
        return (f"[{src}]format=gbrp,split[{dst}a][{dst}b];[{dst}b]gblur=sigma={10 + 20 * k:.1f}[{dst}c];"
                f"[{dst}a][{dst}c]blend=all_mode=screen:all_opacity={0.15 + 0.35 * k:.3f},format=yuv420p[{dst}]")
    if kind == "isik_sizmasi":
        c = _hex(p.get("renk"))
        return (f"gradients=s={w}x{h}:r={fps}:d={length + 0.5:.3f}:c0=0x{c}:c1=0x000000:nb_colors=2:type=radial"
                f":x0={int(w * 0.1)}:y0={int(h * 0.15)}:x1={int(w * 0.9)}:y1={int(h * 0.7)}:speed=0.015,format=gbrp[{dst}g];"
                f"[{src}]format=gbrp[{dst}a];[{dst}a][{dst}g]blend=all_mode=screen:all_opacity={0.2 + 0.4 * k:.3f}:shortest=1,"
                f"format=yuv420p[{dst}]")
    return f"[{src}]null[{dst}]"
