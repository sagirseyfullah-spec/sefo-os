"""Yol 1 — konser videolarının türü, kesitlerin kategorisi, akıllı dikey kadraj ve isteğe bağlı görsel puan.

Hepsi sunucuda ölçülebilir sinyallerle (ses, hareket, ışık, ritim) yapılır; ücretsizdir ve TAHMİNDİR.
Kullanıcı video türünü ve kesit kategorisini elle düzeltebilir. Görsel puan (yerel model ya da Claude)
varsayılan olarak kapalıdır; Claude seçilirse her kesit için birkaç küçük kare gönderilir (ücretli, bütçeyle sınırlı).
Kadraj kişi/yüz tanımaz: görüntüde hareketin yoğunlaştığı yeri takip eder.
"""

from __future__ import annotations

import base64
import subprocess
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

TYPES = {
    "tek_sarki": "Tek şarkı performansı",
    "seyirci": "Seyirci etkileşimi",
    "inme": "Sahneden inme / seyircinin arasında",
    "uzun_kayit": "Uzun konser kaydı",
    "diger": "Diğer",
}
CATEGORIES = {
    "PERFORMANCE": "Performans",
    "CROWD": "Seyirci",
    "SHOW": "Şov / ışık",
    "EMOTIONAL": "Duygusal",
    "INTERACTION": "Etkileşim",
    "VIRAL": "Viral an",
}
# Dosya adı / Drive klasöründe geçen kelimeler (küçük harf, Türkçe karakterler sadeleştirilmiş)
KEYWORDS = {
    "inme": ("sahneden in", "seyircinin aras", "seyirci aras", "kalabaligin", "stage dive", "crowd surf", "inis", "inme"),
    "seyirci": ("seyirci", "crowd", "kalabalik", "publik", "audience", "etkilesim", "sohbet", "konusma", "hayran"),
    "uzun_kayit": ("full", "tam konser", "tum konser", "tamami", "uzun kayit", "full concert", "komple"),
    "tek_sarki": ("performans", "canli", "live", "sarki"),
}
_TR = str.maketrans("çğıöşüâîû", "cgiosuaiu")


def _norm(t: str) -> str:
    return (t or "").replace("İ", "i").replace("I", "ı").lower().translate(_TR).replace("\u0307", "")


def _i(cfg: dict, key: str, default: float) -> float:
    try:
        return float(cfg.get(key, default))
    except (TypeError, ValueError):
        return float(default)


# ---------------------------------------------------------------- video türü

def detect_type(name: str, drive_path: str | None, duration: float, has_song: bool,
                feat: dict[str, np.ndarray] | None, cfg: dict) -> dict:
    """Video türünü tahmin eder. {tur, neden} döner."""
    text = _norm(f"{name} {drive_path or ''}")
    for t in ("inme", "seyirci", "uzun_kayit"):
        hit = next((k for k in KEYWORDS[t] if k in text), None)
        if hit:
            return {"tur": t, "neden": f"Dosya adında / klasörde “{hit}” geçiyor"}
    if duration >= _i(cfg, "uzun_kayit_dakika", 15) * 60:
        return {"tur": "uzun_kayit", "neden": f"Video {duration / 60:.0f} dakika (uzun kayıt sınırı {_i(cfg, 'uzun_kayit_dakika', 15):.0f} dk)"}
    if has_song:
        return {"tur": "tek_sarki", "neden": "Videoya bir şarkı eşleşmiş"}
    hit = next((k for k in KEYWORDS["tek_sarki"] if k in text), None)
    if hit and 60 <= duration <= 600:
        return {"tur": "tek_sarki", "neden": f"Dosya adında “{hit}” geçiyor ve süresi bir şarkı kadar"}
    if feat is not None and 120 <= duration <= 480 and feat["ritim"].size:
        steady = float((feat["ritim"] > 0.45).mean())
        if steady >= 0.6:
            return {"tur": "tek_sarki", "neden": f"Süresi bir şarkı kadar ve zamanın %{steady * 100:.0f}'inde düzenli ritim var"}
    return {"tur": "diger", "neden": "Belirgin bir işaret bulunamadı"}


def type_limits(vtype: str, duration: float, cfg: dict) -> tuple[int, float]:
    """(en fazla kesit, kesit en az saniye). Otomatik sayı kapalıysa genel 'en fazla' kullanılır."""
    min_len = _i(cfg, f"tur_{vtype}_en_kisa", 8)
    if not cfg.get("otomatik_sayi", True):
        return int(_i(cfg, "video_basina_azami", 3)), min_len
    count = int(_i(cfg, f"tur_{vtype}_azami", 3))
    if vtype == "uzun_kayit":
        count = min(count, max(1, int(duration // 240)))
    return max(1, count), min_len


# ---------------------------------------------------------------- kategori

def categorize(feat: dict[str, np.ndarray], start: float, end: float, hook: float = 4) -> dict:
    """Kesitin kategorisini sinyallerden tahmin eder. {kategori, puanlar, neden, tahmini} döner."""
    a, b = int(start), max(int(start) + 1, int(np.ceil(end)))
    m = {k: feat[k][a:b] for k in ("ses", "hareket", "isik", "ritim")}
    # Ölçümler videonun kendi içinde göreli (ortanca ~0.4); 'lift' = videonun tipik anının ne kadar üstünde (0–1).
    lift = lambda v: float(np.clip((v - 0.4) / 0.4, 0, 1))  # noqa: E731
    L = {k: lift(float(v.mean())) if v.size else 0.0 for k, v in m.items()}
    H = {k: lift(float(v[: max(1, int(hook))].max())) if v.size else 0.0 for k, v in m.items()}
    ses_var = float(np.std(m["ses"])) if m["ses"].size else 0.0
    sc = {
        "PERFORMANCE": 0.6 * L["ritim"] + 0.25 * L["hareket"] + 0.15 * L["ses"],
        "CROWD": 0.75 * L["ses"] + 0.25 * (1 - L["ritim"]),
        "SHOW": 0.75 * L["isik"] + 0.25 * L["hareket"],
        # Sakin an: diğerleri zayıfken kazanır
        "EMOTIONAL": 0.5 * (1 - max(L["hareket"], L["isik"], L["ritim"])) * (1.0 if L["ses"] < 0.5 else 0.6),
        "INTERACTION": 0.8 * (0.6 * min(1.0, ses_var * 3) + 0.4 * (1 - L["ritim"])),
        "VIRAL": 0.5 * max(H["ses"], H["hareket"], H["isik"]) + 0.5 * max(L["ses"], L["hareket"]),
    }
    sc = {k: round(float(np.clip(v, 0, 1)), 3) for k, v in sc.items()}
    # Viral yalnızca hem güçlü girişi hem güçlü geneli olan anlar için; aksi halde ikinci en iyiye bak.
    order = sorted(sc, key=sc.get, reverse=True)
    top = order[0]
    if top == "VIRAL" and sc["VIRAL"] < 0.75:
        top = order[1]
    reasons = {
        "PERFORMANCE": "Düzenli ritim ve sahne hareketi",
        "CROWD": "Seyirci sesi baskın, ritim geri planda",
        "SHOW": "Yoğun ışık / efekt değişimi",
        "EMOTIONAL": "Sakin görüntü, yumuşak ses",
        "INTERACTION": "Ses inip çıkıyor (karşılıklı konuşma / söyletme)",
        "VIRAL": "İlk saniyelerde çok güçlü an ve genel olarak yüksek enerji",
    }
    return {"kategori": top, "puanlar": sc, "neden": reasons[top], "tahmini": True}


def diversify(cands: list, cats: list[str], count: int) -> list[int]:
    """Puan sırasındaki adaylardan önce her kategoriden en iyisini, sonra kalanları puan sırasıyla seçer (indeks listesi)."""
    order = sorted(range(len(cands)), key=lambda i: -cands[i].score)
    picked: list[int] = []
    seen: set[str] = set()
    for i in order:
        if len(picked) < count and cats[i] not in seen:
            picked.append(i)
            seen.add(cats[i])
    for i in order:
        if len(picked) < count and i not in picked:
            picked.append(i)
    return picked


# ---------------------------------------------------------------- akıllı dikey kadraj

def _activity(path: Path, start: float, end: float, cols: int = 64) -> np.ndarray:
    """Saniye başına, sütun sütun görüntü hareketi (satırlar: saniye, sütunlar: yatay konum)."""
    fps = 4
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(path), "-t", f"{end - start:.3f}", "-an",
                          "-vf", f"fps={fps},scale={cols}:36,format=gray", "-f", "rawvideo", "pipe:1"],
                         capture_output=True, check=True).stdout
    fr = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 36, cols).astype(np.float32)
    n = max(1, int(np.ceil(end - start)))
    if len(fr) < 2:
        return np.zeros((n, cols))
    col = np.r_[np.zeros((1, cols)), np.abs(np.diff(fr, axis=0)).mean(axis=1)]
    col = np.pad(col, ((0, max(0, n * fps - len(col))), (0, 0)))[: n * fps]
    return col.reshape(n, fps, cols).mean(axis=1)


def crop_plan(path: Path, start: float, end: float, src_w: int, src_h: int, out_w: int, out_h: int, cfg: dict) -> dict:
    """Yatay videoyu dikeye çevirme planı.

    mod: orta (ortadan kırp) | takip (hareketi izleyen kırpma) | sigdir (bulanık arka planla tamamı)
    takip modunda 'x' = [(saniye, 0–1 konum)] ana kareler.
    """
    mode = str(cfg.get("dikey_kirpma", "akilli")).strip().lower()
    if not src_w or not src_h or src_w / src_h <= out_w / out_h + 0.01:
        return {"mod": "orta", "neden": "Video zaten dikey"}
    if mode == "sigdir":
        return {"mod": "sigdir", "neden": "Ayarlar: hep sığdır"}
    if mode != "akilli":
        return {"mod": "orta", "neden": "Ayarlar: ortadan kırp"}
    act = _activity(path, start, end)
    cols = act.shape[1]
    win = (out_w / out_h) / (src_w / src_h)          # kırpma penceresinin genişliği (kaynağın oranı olarak)
    total = act.sum(axis=0)
    if total.sum() < 1e-3:
        return {"mod": "orta", "neden": "Belirgin hareket yok"}
    # Hareket kadrajdan çok daha genişse (geniş sahne) takip yerine sığdır.
    srt = np.sort(total)[::-1]
    covered = int(np.searchsorted(np.cumsum(srt), 0.8 * srt.sum())) + 1
    if covered / cols > min(0.95, win * 2.2):
        return {"mod": "sigdir", "neden": "Hareket sahnenin geneline yayılmış; tamamı bulanık arka planla sığdırıldı"}
    xs = (np.arange(cols) + 0.5) / cols
    w = act + 1e-6
    centers = (w * xs).sum(axis=1) / w.sum(axis=1)
    # Hareket az olan saniyelerde önceki konumu koru.
    strength = act.sum(axis=1)
    weak = strength < 0.15 * (strength.max() or 1)
    for i in range(1, len(centers)):
        if weak[i]:
            centers[i] = centers[i - 1]
    k = 3
    smooth = np.convolve(np.pad(centers, (k, k), mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), mode="valid")
    speed = _i(cfg, "kirpma_takip_hizi", 0.12)   # saniyede kaynağın en fazla bu oranı kadar kayar
    pos = [float(smooth[0])]
    for c in smooth[1:]:
        pos.append(pos[-1] + float(np.clip(c - pos[-1], -speed, speed)))
    span = 1 - win
    to_x = lambda c: float(np.clip((c - win / 2) / span, 0, 1)) if span > 0 else 0.5  # noqa: E731
    step = 2
    keys = [(float(t), round(to_x(pos[min(t, len(pos) - 1)]), 3)) for t in range(0, len(pos), step)]
    if keys[-1][0] < len(pos) - 1:
        keys.append((float(len(pos) - 1), round(to_x(pos[-1]), 3)))
    if max(x for _, x in keys) - min(x for _, x in keys) < 0.03:
        x0 = keys[0][1]
        return {"mod": "takip", "x": [(0.0, x0)], "neden": "Hareketin olduğu yere sabit kadraj"}
    return {"mod": "takip", "x": keys, "neden": "Kadraj hareketi yumuşakça takip ediyor"}


def _x_expr(keys: list[tuple[float, float]]) -> str:
    """Ana karelerden doğrusal geçişli ffmpeg ifadesi (0–1 konum)."""
    if len(keys) == 1:
        return f"{keys[0][1]}"
    expr = f"{keys[-1][1]}"
    for (t0, x0), (t1, x1) in reversed(list(zip(keys, keys[1:]))):
        expr = f"if(lt(t\\,{t1})\\,{x0}+({x1}-{x0})*(t-{t0})/{t1 - t0}\\,{expr})"
    return expr


def video_filter(plan: dict, w: int, h: int, fps: int) -> str:
    tail = f"setsar=1,fps={fps},format=yuv420p"
    if plan.get("mod") == "takip":
        return f"scale=-2:{h},crop={w}:{h}:x=(iw-ow)*({_x_expr(plan['x'])}):y=0,{tail}"
    if plan.get("mod") == "sigdir":
        return (f"split=2[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=20:2[bg];"
                f"[b]scale={w}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,{tail}")
    return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},{tail}"


# ---------------------------------------------------------------- görsel puan (isteğe bağlı)

class VisionOut(BaseModel):
    puan: int = Field(ge=1, le=10, description="Kısa video olarak görsel çekicilik, 1–10")
    kategori: Literal["PERFORMANCE", "CROWD", "SHOW", "EMOTIONAL", "INTERACTION", "VIRAL"]
    neden: str = Field(description="Türkçe, en fazla 15 kelime")


VISION_SYSTEM = (
    "You rate short vertical concert clips for social media from a few still frames. "
    "Judge only visual qualities: lighting, sharpness, composition, energy, crowd presence. "
    "Do not identify or name any person. Reply in JSON; 'neden' must be Turkish and short."
)
VISION_USER = ("Frames are from one concert clip, in time order. Give 'puan' (1–10 visual appeal as a short video), "
               "the best-fitting 'kategori' (PERFORMANCE, CROWD, SHOW, EMOTIONAL, INTERACTION, VIRAL) and a short Turkish 'neden'.")
VISION_ESTIMATE_USD = 0.003


def frames_b64(video: Path, duration: float, n: int = 3, height: int = 384) -> list[str]:
    out = []
    for i in range(n):
        t = duration * (i + 0.5) / n
        jpg = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                              "-vf", f"scale=-2:{height}", "-q:v", "5", "-f", "image2", "-c:v", "mjpeg", "pipe:1"],
                             capture_output=True, check=True).stdout
        if jpg:
            out.append(base64.b64encode(jpg).decode())
    return out


def vision_score(video: Path, duration: float, cfg: dict, job_id: int | None, progress) -> dict | None:
    """Kesiti görsel olarak puanlar. Kapalıysa None. Hata/bütçe durumunda kesiti bozmaz, nedenini döner."""
    mode = str(cfg.get("gorsel_analiz", "kapali")).strip().lower()
    if mode not in ("yerel", "claude"):
        return None
    from . import costs
    from .db import session_scope
    from .songvideo import concepts, local_llm

    try:
        imgs = frames_b64(video, duration)
    except subprocess.CalledProcessError:
        return {"hata": "Kareler alınamadı"}
    if not imgs:
        return {"hata": "Kareler alınamadı"}
    if mode == "yerel":
        model = str(cfg.get("yerel_gorsel_model", "gemma3:4b"))
        try:
            out, _, _ = local_llm.chat(model, VISION_SYSTEM, VISION_USER, VisionOut, progress, temperature=0.2,
                                       timeout_s=600, images=imgs)
        except Exception as e:  # yerel model yoksa / yanıt vermezse kesit yine hazır olur
            return {"hata": f"Yerel görsel model çalışmadı: {str(e)[:160]}", "saglayici": "yerel"}
        return {"puan": out.puan, "kategori": out.kategori, "neden": out.neden, "saglayici": "yerel", "model": model,
                "maliyet_usd": 0}
    model = str(cfg.get("claude_gorsel_model", "claude-haiku-5-5"))
    with session_scope() as s:
        try:
            costs.ensure_budget(s, VISION_ESTIMATE_USD)
        except costs.BudgetExceeded as e:
            return {"hata": str(e), "saglayici": "claude"}
    try:
        out, inp, outp, served = concepts.call_claude(model, None, VISION_SYSTEM, VISION_USER, VisionOut, images=imgs)
    except Exception as e:
        return {"hata": f"Claude görsel puanı alınamadı: {str(e)[:160]}", "saglayici": "claude"}
    with session_scope() as s:
        usd = concepts._charge(s, served, inp, outp, "kesit_gorsel_puan", job_id)
    return {"puan": out.puan, "kategori": out.kategori, "neden": out.neden, "saglayici": "claude", "model": served,
            "maliyet_usd": round(usd, 5)}
