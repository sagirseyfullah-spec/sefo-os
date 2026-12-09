"""Şarkı videosu fikirleri ve viral format çıkarma — iki seçenek (Ayarlar > Yapay zekâ > fikir_saglayici):

- yerel  : sunucudaki açık ağırlıklı model (Ollama). Ücretsiz, veri dışarı çıkmaz, daha yavaş.
- claude : Claude API. Ücretli (her çağrıdan önce bütçe kontrolü, sonra gerçek tutar kaydı), hızlı, daha yaratıcı.
  Claude'a yalnızca YAZI gider (ses gitmez). Şarkıda "dış servise izin" kapalıysa (ör. yayınlanmamış) Claude kullanılmaz.
"""

from __future__ import annotations

from datetime import datetime, timezone

import anthropic
from pydantic import BaseModel
from sqlalchemy import select

from .. import costs, settings_store
from ..config import env
from ..db import session_scope
from ..jobs.handlers import Context, PermanentError, handler
from ..models import Lyrics, LyricsSync, Song, SongVideo, StylePreset, ViralFormat
from . import local_llm, segment

# $ / 1M token (giriş, çıkış). Bilinmeyen model için en pahalısı varsayılır (bütçe korunur).
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50),
          "claude-fable-5-2": (8.0, 40.0)}
FALLBACK_PRICE = (10.0, 50.0)
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"}
ESTIMATE_USD = 0.15  # tek fikir çağrısı için üst tahmin (bütçe kontrolünde kullanılır)


class Idea(BaseModel):
    baslik: str
    format_adi: str
    kanca_yazisi: str
    neden_tutar: str
    gorsel_tarif: str
    arama_kelimeleri: list[str]
    kesme_vurus: int
    stil_adi: str


class IdeaSet(BaseModel):
    mesaj: str
    fikirler: list[Idea]


class FormatExtract(BaseModel):
    ad: str
    kanca: str
    gorsel_dil: str
    neden_tutuyor: str
    aciklama: str


SYSTEM = """You help a Turkish recording artist (SEFO) turn a short part of a released song into vertical short videos \
(Instagram Reels / TikTok) whose goal is to make the song spread as a sound.

Hard constraints of the production pipeline — every idea must be buildable with them:
- Visuals are ONLY royalty-free stock videos found on Pixabay by English search keywords. No filming, no AI-generated \
images or video, no footage of the artist, no other people's videos or copyrighted material.
- The song audio plays under the video and the synced lyrics appear on screen in one of the given lyric styles.
- An on-screen hook text appears in the first ~2 seconds. It must be short (max ~60 characters), in Turkish, and \
make the viewer stop scrolling. It must not claim facts about the artist or promise things that are not true.
- Cuts land on the beat every N beats (kesme_vurus: 1, 2, 4 or 8).

Adapt the given viral formats to this song in your own way; never copy a specific existing video. \
Write all text fields in natural Turkish, except arama_kelimeleri: 3–6 short English Pixabay search phrases \
(concrete visual subjects, e.g. "rain window night", "city lights traffic"). stil_adi must be exactly one of the given \
lyric style names. mesaj is a short, plain Turkish reply to the user (1–3 sentences), no technical jargon."""


def _price(model: str) -> tuple[float, float]:
    return PRICES.get(model, FALLBACK_PRICE)


def _client() -> anthropic.Anthropic:
    key = env().anthropic_api_key
    if not key:
        raise PermanentError("Claude anahtarı eklenmemiş (sunucuda anahtar-ekle.sh ile ekleyin)")
    return anthropic.Anthropic(api_key=key, max_retries=3, timeout=300)


def call_claude(model: str, effort: str, system: str, user: str, schema: type[BaseModel]):
    """Tek çağrı; (ayrıştırılmış çıktı, giriş token, çıkış token, gerçekte yanıtlayan model) döner."""
    client = _client()
    try:
        extra = {}
        if model in FALLBACK_MODELS:  # reddederse aynı istek otomatik başka modelde denenir (yalnız bu modellerde var)
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        resp = client.beta.messages.parse(
            model=model, max_tokens=16000, system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort}, output_format=schema, **extra,
        )
    except anthropic.AuthenticationError as e:
        raise PermanentError("Claude anahtarı geçersiz") from e
    except anthropic.PermissionDeniedError as e:
        raise PermanentError("Claude anahtarının bu işleme izni yok") from e
    except anthropic.BadRequestError as e:
        raise PermanentError(f"Claude isteği reddetti: {e.message[:200]}") from e
    except anthropic.RateLimitError as e:
        raise RuntimeError("Claude şu an yoğun; birazdan otomatik tekrar denenecek") from e
    except anthropic.APIConnectionError as e:
        raise RuntimeError("Claude'a bağlanılamadı; tekrar denenecek") from e
    if resp.stop_reason == "refusal":
        raise PermanentError("Claude bu isteği yanıtlamadı (içerik politikası). Yorumunuzu değiştirip tekrar deneyin.")
    if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
        raise RuntimeError("Claude yanıtı yarım kaldı; tekrar denenecek")
    u = resp.usage
    inp = int(u.input_tokens or 0) + int(getattr(u, "cache_creation_input_tokens", 0) or 0) + int(getattr(u, "cache_read_input_tokens", 0) or 0)
    return resp.parsed_output, inp, int(u.output_tokens or 0), resp.model


def _charge(s, model: str, inp: int, out: int, operation: str, job_id: int) -> float:
    pi, po = _price(model)
    usd = inp / 1e6 * pi + out / 1e6 * po
    costs.record(s, provider="anthropic", operation=operation, amount_usd=round(usd, 6),
                 units={"model": model, "giris_token": inp, "cikis_token": out}, job_id=job_id)
    return usd


def _guard() -> None:
    with session_scope() as s:
        try:
            costs.ensure_budget(s, ESTIMATE_USD)
        except costs.BudgetExceeded as e:
            raise PermanentError(str(e)) from e


def ai_settings(s) -> dict:
    g = lambda k, d: settings_store.get(s, f"yapay_zeka.{k}", d)  # noqa: E731
    provider = str(g("fikir_saglayici", "yerel")).strip().lower()
    return {"saglayici": "claude" if provider == "claude" else "yerel", "model": str(g("model", "claude-opus-5-5")),
            "yerel_model": str(g("yerel_model", "qwen3:8b")), "zaman_asimi": float(g("yerel_zaman_asimi_dakika", 15)) * 60,
            "yaraticilik": float(g("yerel_yaraticilik", 0.8))}


def ask(ctx: Context, ai: dict, system: str, user: str, schema: type[BaseModel], effort: str, operation: str):
    """Seçili sağlayıcıya sorar. (çıktı, maliyet $) döner."""
    if ai["saglayici"] == "claude":
        _guard()
        ctx.progress(10, "Claude düşünüyor")
        parsed, inp, out, served = call_claude(ai["model"], effort, system, user, schema)
        with session_scope() as s:
            usd = _charge(s, served, inp, out, operation, ctx.job_id)
        return parsed, usd
    ctx.progress(5, f"Sunucudaki yapay zekâ ({ai['yerel_model']}) hazırlanıyor")
    try:
        parsed, _, _ = local_llm.chat(ai["yerel_model"], system, user, schema, ctx.progress,
                                      temperature=ai["yaraticilik"], timeout_s=ai["zaman_asimi"])
    except local_llm.LocalError as e:
        raise RuntimeError(str(e)) from e
    return parsed, 0.0


def _mark_failed(payload: dict) -> None:
    with session_scope() as s:
        v = s.get(SongVideo, int(payload["video_id"]))
        if v and v.status == "fikir_hazirlaniyor":
            v.status = "fikir_hazir" if v.ideas else "taslak"
            v.error = "Fikir alınamadı; tekrar deneyin."


@handler("sarki_fikir", "Video fikri (yapay zekâ)", on_final_failure=_mark_failed)
def ideas_job(ctx: Context) -> dict:
    vid = int(ctx.payload["video_id"])
    with session_scope() as s:
        v = s.get(SongVideo, vid)
        if v is None:
            raise PermanentError("Video taslağı bulunamadı")
        song = s.get(Song, v.song_id)
        ai = ai_settings(s)
        if ai["saglayici"] == "claude" and (not song.external_ai_allowed or song.is_unreleased):
            raise PermanentError("Bu şarkı için dış servis (Claude) izni kapalı; Ayarlar'dan yerel yapay zekâyı seçin")
        sync = s.get(LyricsSync, song.id)
        lyr = s.get(Lyrics, song.id)
        seg_lines = segment.lines_in(sync.lines if sync else [], v.start, v.end)
        cfg = settings_store.get_section(s, "sarki_videosu")
        effort = str(cfg.get("fikir_dusunme_seviyesi", "medium"))
        n = int(cfg.get("fikir_sayisi", 3))
        allow_people = bool(cfg.get("insan_olabilir", True))
        styles = [p.name for p in s.scalars(select(StylePreset).where(StylePreset.kind == "soz").order_by(StylePreset.id))]
        formats = [f for f in s.scalars(select(ViralFormat).where(ViralFormat.active.is_(True), ViralFormat.status == "hazir"))]
        fmt_text = "\n".join(f"- {f.name}: kanca: {f.hook} | görüntü: {f.visuals} | neden: {f.why}" for f in formats) or "(liste boş)"
        chat = list(v.chat or [])
        prev = v.ideas or []
        title, bpm, key = song.title, song.bpm, song.musical_key
        full_lyrics = (lyr.text if lyr else "")[:4000]
        length = round(v.end - v.start, 1)

    if not styles:
        raise PermanentError("Ayarlar'da hiç söz stili yok; önce bir stil ekleyin")
    seg_text = "\n".join(ln.get("metin", "") for ln in seg_lines) or "(bu kesitte senkron söz yok)"
    convo = "\n".join(f"{'Kullanıcı' if m['rol'] == 'kullanici' else 'Sen'}: {m['metin']}" for m in chat[-12:])
    prev_text = "\n".join(f"{i + 1}. {p['baslik']} — kanca: {p['kanca_yazisi']} — stil: {p['stil_adi']}" for i, p in enumerate(prev))
    user = f"""Şarkı: {title} (tempo ~{bpm or '?'} BPM, ton: {key or '?'})
Kullanılacak kesit: {length} saniye. Bu kesitte söylenen sözler:
{seg_text}

Şarkının tüm sözleri (bağlam için):
{full_lyrics or '(girilmemiş)'}

Viral format listesi:
{fmt_text}

Söz stilleri (stil_adi bunlardan biri olmalı): {', '.join(styles)}
Görüntülerde insan: {'olabilir' if allow_people else 'OLMAMALI (arama kelimelerinde insan geçmesin)'}

{('Önceki fikirlerin:' + chr(10) + prev_text) if prev_text else ''}
{('Konuşma:' + chr(10) + convo) if convo else ''}

{n} fikir öner. Kullanıcının son yorumu varsa ona göre düzelt; beğendiği şeyleri koru."""

    parsed, usd = ask(ctx, ai, SYSTEM, user, IdeaSet, effort, "sarki_video_fikri")
    ideas = []
    for it in parsed.fikirler[: max(1, n)]:
        d = it.model_dump()
        d["kesme_vurus"] = min((1, 2, 4, 8), key=lambda x: abs(x - int(d.get("kesme_vurus") or 4)))
        if d["stil_adi"] not in styles:
            d["stil_adi"] = styles[0]
        d["arama_kelimeleri"] = [k.strip()[:60] for k in d["arama_kelimeleri"] if k.strip()][:6]
        d["kanca_yazisi"] = d["kanca_yazisi"].strip()[:90]
        ideas.append(d)
    if not ideas:
        raise RuntimeError("Yapay zekâ fikir üretmedi; tekrar denenecek")
    with session_scope() as s:
        v = s.get(SongVideo, vid)
        v.ideas = ideas
        v.chat = [*list(v.chat or []), {"rol": ai["saglayici"], "metin": parsed.mesaj.strip(),
                                        "zaman": datetime.now(timezone.utc).isoformat()}]
        v.status = "fikir_hazir"
        v.error = None
    return {"fikir": len(ideas), "maliyet_usd": round(usd, 4), "saglayici": ai["saglayici"]}


def _format_failed(payload: dict) -> None:
    with session_scope() as s:
        f = s.get(ViralFormat, int(payload["format_id"]))
        if f and f.status == "hazirlaniyor":
            f.status = "hata"


@handler("viral_format_cikar", "Viral formatı çıkar (yapay zekâ)", on_final_failure=_format_failed)
def format_job(ctx: Context) -> dict:
    fid = int(ctx.payload["format_id"])
    with session_scope() as s:
        f = s.get(ViralFormat, fid)
        if f is None:
            raise PermanentError("Format kaydı bulunamadı")
        ai = ai_settings(s)
        url, note = f.source_url or "", f.user_note or ""
    user = f"""A user saved a video they think went viral. You cannot watch the video; use only the user's description.
Link (for reference only, not opened): {url or '(yok)'}
User's description and why they think it worked:
{note}

Extract the reusable FORMAT (not the specific content) so it can be adapted to a song video built from stock footage \
and on-screen lyrics. All fields in Turkish. ad: short name. kanca: the hook pattern of the first 1–2 seconds. \
gorsel_dil: what the visuals look like and how they are cut. neden_tutuyor: why it works. aciklama: one sentence."""
    parsed, _ = ask(ctx, ai, "You analyze short-form video formats for a music artist.", user, FormatExtract, "low", "viral_format")
    with session_scope() as s:
        f = s.get(ViralFormat, fid)
        f.name = parsed.ad.strip()[:160] or f.name
        f.hook, f.visuals, f.why, f.description = parsed.kanca, parsed.gorsel_dil, parsed.neden_tutuyor, parsed.aciklama
        f.status, f.origin = "hazir", "yz"
    return {"format": parsed.ad}
