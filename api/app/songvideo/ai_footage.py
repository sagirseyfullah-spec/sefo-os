"""Runway ile sahne üretimi: görevleri başlatır, takip eder, maliyeti kaydeder, çıktıları indirir.

İşçiyi bekletmez: görevler Runway'de sürerken iş kendini birkaç saniye sonrasına yeniden kuyruğa alır; bu sırada işçi
başka videoları (ör. telifsiz üretimleri) render edebilir.

Kayıt biçimi (ProductionItem.ai):
  {"model", "sahneler": [sn, …], "istemler": [..], "tahmin_usd", "harcanan_usd",
   "gorevler": [{"sahne", "tur": gorsel|video, "id", "durum", "tahmin_kredi", "maliyet_kredi", "kayitli", "hata", "yol", "url"}]}
"""

from __future__ import annotations

import copy
import logging
from pathlib import Path

from .. import costs, storage
from ..db import session_scope
from ..jobs.handlers import Context, PermanentError, handler
from ..models import ProductionItem
from . import ai_archive, engines, qc, runway

log = logging.getLogger("sefo.runway")
OPEN = ("PENDING", "THROTTLED", "RUNNING", None)


def _save(iid: int, ai: dict) -> None:
    with session_scope() as s:
        it = s.get(ProductionItem, iid)
        it.ai = copy.deepcopy(ai)
        it.cost_usd = float(ai.get("harcanan_usd", 0))


def _scene_tasks(ai: dict, k: int, kind: str) -> list[dict]:
    return [t for t in ai["gorevler"] if t["sahne"] == k and t["tur"] == kind]


def _record_cost(iid: int, ai: dict, t: dict, batch_id: int | None, cfg: dict, estimated: bool = False) -> None:
    """Bitmiş görevin gerçek maliyetini (yoksa tahminini) bir kez kaydeder."""
    if t.get("kayitli"):
        return
    cr = t.get("maliyet_kredi")
    if cr is None:
        cr, estimated = t.get("tahmin_kredi") or 0, True
    amount = engines.usd(float(cr), cfg)
    with session_scope() as s:
        costs.record(s, provider="runway", operation=f"{t['tur']} ({ai['model'] if t['tur'] == 'video' else runway.IMAGE_MODEL})",
                     amount_usd=amount, units={"parti_id": batch_id, "uretim_id": iid, "sahne": t["sahne"] + 1,
                                               "gorev": t["id"], "durum": t["durum"], "kredi": cr, "tahmini": estimated})
    t["kayitli"] = True
    ai["harcanan_usd"] = round(float(ai.get("harcanan_usd", 0)) + amount, 4)


def _scene_cost_usd(ai: dict, k: int, kind: str, cfg: dict) -> float:
    secs = ai["sahneler"][k]
    if kind == "gorsel":
        return engines.usd(float(cfg.get("fiyat_gen4_image", 5)), cfg)
    return engines.usd(engines.model_credits(ai["model"], [secs], cfg) -
                       (float(cfg.get("fiyat_gen4_image", 5)) if ai["model"] == "gen4_turbo" else 0), cfg)


def _start(iid: int, ai: dict, k: int, kind: str, batch_id: int | None, cfg: dict, seed: int, image: str | None = None) -> None:
    """ÜCRETLİ görev başlatır. İlk deneme parti açılırken ayrılan tutardan; yeniden deneme ancak limite sığarsa."""
    prev = _scene_tasks(ai, k, kind)
    if prev:   # yeniden deneme: ek tutar ayrılabiliyor mu?
        extra = _scene_cost_usd(ai, k, kind, cfg)
        with session_scope() as s:
            reason = engines.check(s, extra, batch_id=batch_id, exclude_id=iid)
        if reason:
            raise PermanentError(f"Sahne {k + 1} yeniden denenemedi: {reason}")
        ai["tahmin_usd"] = round(float(ai["tahmin_usd"]) + extra, 4)
    prompt = ai["istemler"][k]
    if kind == "gorsel":
        r = runway.create_image(prompt, seed=seed + len(prev))
    else:
        r = runway.create_video(ai["model"], prompt, ai["sahneler"][k], image=image, seed=seed + len(prev))
    ai["gorevler"].append({"sahne": k, "tur": kind, "id": r["id"], "durum": "PENDING", "tahmin_kredi": r.get("tahmin_kredi"),
                           "maliyet_kredi": None, "kayitli": False, "hata": None, "yol": None, "url": None})
    _save(iid, ai)   # görev numarası hemen kalıcı: işçi çökse de aynı görev ikinci kez başlatılmaz


def _archive(iid: int, ai: dict, t: dict, dest: Path) -> None:
    """Ham görüntüyü (yazısız, müziksiz) kalıcı arşive kopyalar; arşivleme hatası üretimi durdurmaz."""
    try:
        with session_scope() as s:
            it = s.get(ProductionItem, iid)
            idea = dict(it.idea or {}) if it else {}
            song_id = it.song_id if it else None
        k = t["sahne"]
        ai_archive.add(dest, t["id"], {
            "istem": (ai.get("istemler") or [""])[min(k, len(ai.get("istemler") or [""]) - 1)],
            "model": ai.get("model"), "saniye": (ai.get("sahneler") or [None])[min(k, len(ai.get("sahneler") or [None]) - 1)],
            "sarki_id": song_id, "uretim_id": iid, "fikir": idea.get("baslik", "")})
    except Exception:   # noqa: BLE001
        log.exception("Runway görüntüsü arşivlenemedi")


def _poll(iid: int, ai: dict, t: dict, batch_id: int | None, cfg: dict) -> None:
    r = runway.task(t["id"])
    t["durum"] = r["durum"]
    if r.get("tahmin_kredi") is not None:
        t["tahmin_kredi"] = r["tahmin_kredi"]
    if r["durum"] in runway.FINAL:
        t["maliyet_kredi"] = r.get("maliyet_kredi")
        if r["durum"] == "SUCCEEDED":
            if not r["cikti"]:
                t["durum"], t["hata"] = "FAILED", "Runway çıktı vermedi"
            elif t["tur"] == "gorsel":
                t["url"] = r["cikti"][0]
            else:
                dest = storage.ai_scene_dir(iid) / f"sahne_{t['sahne'] + 1}_{t['id'][:8]}.mp4"
                runway.download(r["cikti"][0], dest)
                t["yol"] = str(dest)
                if cfg.get("arsivle", True):
                    _archive(iid, ai, t, dest)
        else:
            t["hata"] = (r.get("hata") or r["durum"])[:300] + (f" [{r['hata_kodu']}]" if r.get("hata_kodu") else "")
        _record_cost(iid, ai, t, batch_id, cfg)
    _save(iid, ai)


def step(ctx: Context, iid: int, batch_id: int | None, ai: dict, cfg: dict) -> list[dict] | None:
    """Bir tur ilerletir. Tüm sahneler hazırsa sahne listesini, beklenecekse None döndürür."""
    ai = copy.deepcopy(ai)
    tries = 1 + max(0, int(cfg.get("basarisiz_sahne_tekrar", 1)))
    seed = iid * 104729 + len(ai.get("onceki_gorevler") or []) * 997   # kalite kontrol sonrası yenide farklı sonuç
    try:
        for t in ai["gorevler"]:
            if t["durum"] in OPEN:
                _poll(iid, ai, t, batch_id, cfg)
        ready = 0
        for k in range(len(ai["sahneler"])):
            vids = _scene_tasks(ai, k, "video")
            if vids and vids[-1]["durum"] == "SUCCEEDED" and vids[-1].get("yol") and Path(vids[-1]["yol"]).exists():
                ready += 1
                continue
            if vids and vids[-1]["durum"] in OPEN:
                continue
            if len(vids) >= tries:
                raise PermanentError(f"Sahne {k + 1} Runway'de {len(vids)} kez başarısız oldu: {vids[-1].get('hata') or ''}")
            image = None
            if runway.MODELS[ai["model"]]["gorsel_gerekir"]:
                imgs = _scene_tasks(ai, k, "gorsel")
                if not imgs or imgs[-1]["durum"] in ("FAILED", "CANCELLED"):
                    if len(imgs) >= tries:
                        raise PermanentError(f"Sahne {k + 1} başlangıç görseli {len(imgs)} kez başarısız oldu: {imgs[-1].get('hata') or ''}")
                    _start(iid, ai, k, "gorsel", batch_id, cfg, seed + k * 31)
                    continue
                if imgs[-1]["durum"] != "SUCCEEDED":
                    continue
                image = imgs[-1]["url"]
            _start(iid, ai, k, "video", batch_id, cfg, seed + k * 31 + 7, image=image)
    except runway.RunwayAuthError as e:
        raise PermanentError(str(e)) from e
    except runway.RunwayRejected as e:
        raise PermanentError(str(e)) from e
    n = len(ai["sahneler"])
    open_ = sum(1 for t in ai["gorevler"] if t["durum"] in OPEN)
    if ready < n:
        ctx.progress(5 + 35 * ready / n, f"Runway sahneleri üretiliyor ({ready}/{n} hazır, {open_} sürüyor)")
        return None
    clips = []
    for k in range(n):
        t = _scene_tasks(ai, k, "video")[-1]
        info = qc.probe(Path(t["yol"]))
        clips.append({"id": f"rw:{t['id']}", "yol": t["yol"], "sure": float(info["sure"] or ai["sahneler"][k]),
                      "genislik": info["genislik"], "yukseklik": info["yukseklik"], "kaynak": "Runway",
                      "kullanici": ai["model"], "sayfa": "", "arama": ai["istemler"][k][:120]})
    return clips


def cancel_open(iid: int) -> int:
    """İptal edilen videonun Runway'de süren görevlerini durdurur ve (iade edilmeyebilecek) tutarı kaydeder."""
    with session_scope() as s:
        it = s.get(ProductionItem, iid)
        if it is None or not it.ai:
            return 0
        ai, batch_id = copy.deepcopy(it.ai), it.batch_id
        cfg = engines.runway_cfg(s)
    n = 0
    for t in ai.get("gorevler", []):
        if t["durum"] in OPEN:
            last = t["durum"]
            try:
                runway.cancel(t["id"])
            except runway.RunwayError:
                log.warning("Runway görevi iptal edilemedi: %s", t["id"])
            t["durum"] = "CANCELLED"
            # Runway: görev çalışmaya başlamışsa iptalde ücret iade edilmez. Silinen görev bir daha sorgulanamadığı için
            # çalışıyor görünen görevin tahmini tutarı harcanmış sayılır; beklemedeyse iade edildiği varsayılır.
            t["maliyet_kredi"] = (t.get("tahmin_kredi") or 0) if last == "RUNNING" else 0
            _record_cost(iid, ai, t, batch_id, cfg, estimated=True)
            n += 1
    _save(iid, ai)
    return n


@handler("runway_iptal", "Runway görevlerini durdurma")
def cancel_job(ctx: Context) -> dict:
    """İptal edilen videonun Runway'de süren görevlerini durdurur (ücretsiz işlem)."""
    return {"durdurulan": cancel_open(int(ctx.payload["item_id"]))}
