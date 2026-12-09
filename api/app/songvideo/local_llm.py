"""Sunucuda çalışan ücretsiz, açık ağırlıklı yapay zekâ (Ollama; ör. Qwen, Llama, Mistral, Gemma).

API ücreti yoktur; bedeli sunucunun işlemcisidir (ekran kartı yok, bu yüzden yanıt birkaç dakika sürebilir).
Veri sunucudan dışarı çıkmaz. Model ilk kullanımda bir kez indirilir (birkaç GB).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable

import requests
from pydantic import BaseModel, ValidationError

from ..config import env
from ..jobs.handlers import PermanentError

Progress = Callable[[float, str], None]


class LocalError(Exception):
    pass


def _url(path: str) -> str:
    return env().ollama_url.rstrip("/") + path


def inline_schema(schema: dict) -> dict:
    """$ref'leri açar (yerel modelin çıktı kalıbı motoru için en güvenli biçim)."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].split("/")[-1]])
            return {k: walk(v) for k, v in node.items() if k not in ("$defs", "title")}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    return walk(schema)


def ensure_model(model: str, progress: Progress, session: requests.Session | None = None) -> None:
    """Model sunucuda yoksa indirir (ilerleme gösterilir)."""
    s = session or requests.Session()
    try:
        tags = s.get(_url("/api/tags"), timeout=15)
    except requests.RequestException as e:
        raise LocalError("Yerel yapay zekâ servisine ulaşılamadı (sunucuda 'ollama' çalışıyor mu?)") from e
    names = {m.get("name") for m in tags.json().get("models", [])} | {m.get("model") for m in tags.json().get("models", [])}
    if model in names or (":" not in model and f"{model}:latest" in names):
        return
    progress(2, f"Yerel model indiriliyor: {model} (yalnızca ilk seferde, birkaç dakika)")
    with s.post(_url("/api/pull"), json={"model": model, "stream": True}, stream=True, timeout=(15, 3600)) as r:
        if r.status_code != 200:
            raise PermanentError(f"Yerel model indirilemedi: {model} (adı doğru mu? Ayarlar > Yapay zekâ)")
        last = 0.0
        for raw in r.iter_lines():
            if not raw:
                continue
            ev = json.loads(raw)
            if ev.get("error"):
                raise PermanentError(f"Yerel model indirilemedi: {ev['error'][:200]}")
            total, done = ev.get("total"), ev.get("completed")
            if total and done is not None and time.monotonic() - last > 3:
                last = time.monotonic()
                progress(2 + 6 * done / total, f"Yerel model indiriliyor: %{int(100 * done / total)} ({done / 1e9:.1f}/{total / 1e9:.1f} GB)")


def chat(model: str, system: str, user: str, schema: type[BaseModel], progress: Progress, *, temperature: float = 0.8,
         timeout_s: float = 900, session: requests.Session | None = None,
         images: list[str] | None = None) -> tuple[BaseModel, int, int]:
    """Yanıtı istenen kalıpta (JSON şeması) üretir. (çıktı, giriş token, çıkış token) döner."""
    s = session or requests.Session()
    ensure_model(model, progress, s)
    body = {
        "model": model, "stream": True, "think": False,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user + "\n\nAnswer ONLY with JSON matching the schema.",
                      **({"images": images} if images else {})}],   # görsel anlayan modeller (ör. gemma3) için base64 kareler
        "format": inline_schema(schema.model_json_schema()),
        "options": {"temperature": float(temperature), "num_ctx": 8192},
        "keep_alive": "10m",
    }
    for attempt in range(2):
        text, inp, out = _stream(s, body, progress, timeout_s)
        if text is None:  # model "think" seçeneğini tanımadı → onsuz tekrar
            body.pop("think", None)
            text, inp, out = _stream(s, body, progress, timeout_s)
        try:
            return schema.model_validate_json(text), inp, out
        except ValidationError:
            if attempt == 1:
                raise LocalError("Yerel model geçerli bir yanıt üretemedi; tekrar deneyin ya da başka bir yerel model seçin")
            progress(10, "Yanıt eksik geldi, yeniden deneniyor")
    raise AssertionError  # ulaşılmaz


def _stream(s: requests.Session, body: dict, progress: Progress, timeout_s: float) -> tuple[str | None, int, int]:
    start = time.monotonic()
    parts: list[str] = []
    inp = out = 0
    try:
        r = s.post(_url("/api/chat"), json=body, stream=True, timeout=(15, 300))
    except requests.RequestException as e:
        raise LocalError("Yerel yapay zekâ servisine ulaşılamadı") from e
    with r:
        if r.status_code != 200:
            msg = r.text[:300] if hasattr(r, "text") else ""
            if "think" in msg.lower() and "think" in body:
                return None, 0, 0
            raise LocalError(f"Yerel yapay zekâ hata verdi ({r.status_code}): {msg[:150]}")
        last = 0.0
        for raw in r.iter_lines():
            if not raw:
                continue
            ev = json.loads(raw)
            if ev.get("error"):
                raise LocalError(f"Yerel yapay zekâ hata verdi: {ev['error'][:150]}")
            parts.append((ev.get("message") or {}).get("content", ""))
            if ev.get("done"):
                inp, out = int(ev.get("prompt_eval_count", 0)), int(ev.get("eval_count", 0))
                break
            elapsed = time.monotonic() - start
            if elapsed > timeout_s:
                raise LocalError("Yerel model çok uzun sürdü; Ayarlar'dan daha küçük bir model seçebilirsiniz")
            if time.monotonic() - last > 4:
                last = time.monotonic()
                n = len("".join(parts))
                progress(min(90, 10 + n / 40), f"Sunucudaki yapay zekâ yazıyor ({int(elapsed)} sn, {n} harf)")
    return "".join(parts), inp, out
