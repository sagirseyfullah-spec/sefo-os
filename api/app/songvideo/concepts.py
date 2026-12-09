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
from . import local_llm, project, segment

# $ / 1M token (giriş, çıkış). Bilinmeyen model için en pahalısı varsayılır (bütçe korunur).
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50),
          "claude-fable-5-2": (8.0, 40.0)}
FALLBACK_PRICE = (10.0, 50.0)
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"}
ESTIMATE_USD = 0.15  # tek fikir çağrısı için üst tahmin (bütçe kontrolünde kullanılır)


class Idea(BaseModel):
    baslik: str                  # konsept adı
    fikir: str                   # kreatif fikir (1–3 cümle)
    format_adi: str
    atmosfer: str                # görsel atmosfer
    sahneler: list[str]          # kullanılacak görüntüler / sahneler (sırayla)
    renk_paleti: str
    akis: str                    # hikâye ya da görsel akış
    ilk_saniye: str              # ilk saniyelerde dikkat çekme yöntemi
    kanca_yazisi: str            # boş olabilir
    stil_adi: str                # söz stili (listeden)
    renk_havasi: str             # renk havası (listeden)
    gecis_olcu: int              # görüntü kaç ölçüde bir değişsin: 0 (hiç), 2, 4, 8, 16
    hedef_kitle: str
    neden_tutar: str             # neden paylaşılır
    arama_kelimeleri: list[str]  # İngilizce görüntü arama kelimeleri


class IdeaSet(BaseModel):
    mesaj: str
    fikirler: list[Idea]


class StrikingLine(BaseModel):
    no: int
    neden: str


class StrikingSet(BaseModel):
    satirlar: list[StrikingLine]


GECIS_OLCU = (0, 2, 4, 8, 16)
IDEA_DEFAULTS = {"baslik": "", "fikir": "", "format_adi": "", "atmosfer": "", "sahneler": [], "renk_paleti": "", "akis": "",
                 "ilk_saniye": "", "kanca_yazisi": "", "stil_adi": "", "renk_havasi": "", "gecis_olcu": 4, "hedef_kitle": "",
                 "neden_tutar": "", "arama_kelimeleri": []}


def normalize_idea(d: dict | None) -> dict:
    """Eski (v1) fikirleri yeni biçime tamamlar; eksik alanlara boş değer koyar."""
    d = dict(d or {})
    if "gecis_olcu" not in d and d.get("kesme_vurus"):
        d["gecis_olcu"] = min(GECIS_OLCU[1:], key=lambda x: abs(x - max(1, int(d["kesme_vurus"])) / 4))
    if not d.get("atmosfer") and d.get("gorsel_tarif"):
        d["atmosfer"] = d["gorsel_tarif"]
    return {**IDEA_DEFAULTS, **d}


class FormatExtract(BaseModel):
    ad: str
    kanca: str
    gorsel_dil: str
    neden_tutuyor: str
    aciklama: str


SYSTEM = """You help a Turkish recording artist (SEFO) turn a short part of a released song into vertical short videos \
(Instagram Reels / TikTok) whose goal is to make the song spread as a sound.

Hard constraints of the production pipeline — every idea must be buildable with them:
- Visuals are royalty-free stock videos found on Pixabay by English search keywords (arama_kelimeleri). No filming, no \
footage of the artist, never imitate or generate the artist's face or identity, no other people's videos or copyrighted material.
- The original song audio always plays under the video, unchanged.
- On-screen hook text (kanca_yazisi) must be in Turkish, short (max ~60 characters), make the viewer stop scrolling, \
and must not claim facts about the artist or promise things that are not true. It may be empty if the idea needs no text.
- Visual changes land on bar lines: gecis_olcu is how many bars each shot lasts: 0 (one single shot for the whole video), \
2, 4, 8 or 16. Calm, hypnotic or single-image ideas use 0 or 8–16; energetic ideas 2–4.

Adapt the given viral formats to this song in your own way; never copy a specific existing video. The ideas must be \
clearly different from each other (different concept, visuals, opening and colours). \
Write all text fields in natural Turkish, except arama_kelimeleri: 3–6 short English Pixabay search phrases \
(concrete visual subjects, e.g. "rain window night", "city lights traffic"). sahneler: 2–6 short Turkish scene descriptions \
in order. stil_adi and renk_havasi must be exactly one of the given names. mesaj is a short, plain Turkish reply to the \
user (1–3 sentences), no technical jargon."""

CONTENT_BRIEF = {
    "lyrics": """Content type: LYRICS VIDEO. The synced lyrics on screen are the star: accuracy, timing, readability and \
beautiful placement come first. Visuals create a mood behind the words (minimal, cinematic, nostalgic, night/city, \
luxury/fashion, single image, moving typography, rhythmic/hypnotic). The hook text is optional and short.""",
    "ai_uretim": """Content type: VIRAL CONCEPT VIDEO. A creative idea that helps the song go viral: POV, humour/meme, \
relationship themes, a tiny story, surreal, cinematic short, dance, nostalgia, hypnotic/satisfying, current trends. \
Lyrics are optional. The on-screen text is often a POV/meme caption that carries the idea.""",
}


def _price(model: str) -> tuple[float, float]:
    return PRICES.get(model, FALLBACK_PRICE)


def _client() -> anthropic.Anthropic:
    key = env().anthropic_api_key
    if not key:
        raise PermanentError("Claude anahtarı eklenmemiş (sunucuda anahtar-ekle.sh ile ekleyin)")
    return anthropic.Anthropic(api_key=key, max_retries=3, timeout=300)


def call_claude(model: str, effort: str | None, system: str, user: str, schema: type[BaseModel], images: list[str] | None = None):
    """Tek çağrı; (ayrıştırılmış çıktı, giriş token, çıkış token, gerçekte yanıtlayan model) döner."""
    client = _client()
    try:
        extra = {}
        if model in FALLBACK_MODELS:  # reddederse aynı istek otomatik başka modelde denenir (yalnız bu modellerde var)
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        resp = client.beta.messages.parse(
            model=model, max_tokens=16000, system=system,
            messages=[{"role": "user", "content": [
                *({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}} for b in images or []),
                {"type": "text", "text": user}] if images else user}],
            output_format=schema, **({"output_config": {"effort": effort}} if effort else {}), **extra,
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
    provider = str(g("fikir_saglayici", "claude")).strip().lower()
    return {"saglayici": "claude" if provider == "claude" else "yerel", "model": str(g("model", "claude-haiku-5-5")),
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
    """Tüm fikirleri (ya da payload'da 'sira' varsa yalnızca o fikri) üretir/revize eder."""
    vid = int(ctx.payload["video_id"])
    only = ctx.payload.get("sira")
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
        moods = [p.name for p in s.scalars(select(StylePreset).where(StylePreset.kind == "renk").order_by(StylePreset.id))]
        formats = [f for f in s.scalars(select(ViralFormat).where(ViralFormat.active.is_(True), ViralFormat.status == "hazir"))]
        fmt_text = "\n".join(f"- {f.name}: kanca: {f.hook} | görüntü: {f.visuals} | neden: {f.why}" for f in formats) or "(liste boş)"
        chat = list(v.chat or [])
        prev = [normalize_idea(x) for x in (v.ideas or [])]
        ctype = v.content_type or "lyrics"
        settings = project.merged(ctype, v.settings, cfg)
        approved = _approved_examples(s, song.id)
        rejected = _rejected_examples(s, song.id)
        title, bpm, key = song.title, song.bpm, song.musical_key
        full_lyrics = (lyr.text if lyr else "")[:4000]
        length = round(v.end - v.start, 1)

    if not styles:
        raise PermanentError("Ayarlar'da hiç söz stili yok; önce bir stil ekleyin")
    moods = moods or ["Doğal"]
    if only is not None and not (0 <= int(only) < len(prev)):
        raise PermanentError("Yenilenecek fikir bulunamadı")
    seg_text = "\n".join(ln.get("metin", "") for ln in seg_lines) or "(bu kesitte senkron söz yok)"
    convo = "\n".join(f"{'Kullanıcı' if m['rol'] == 'kullanici' else 'Sen'}"
                      f"{' (' + str(int(m['sira']) + 1) + '. fikir hakkında)' if m.get('sira') is not None else ''}: {m['metin']}"
                      for m in chat[-12:])
    prev_text = "\n".join(f"{i + 1}. {p['baslik']} — {p['fikir'] or p['atmosfer']} — kanca: {p['kanca_yazisi']}" for i, p in enumerate(prev))
    locked = project.locked_notes(settings)
    if only is None:
        task = f"{n} fikir öner. Kullanıcının son yorumu varsa ona göre düzelt; beğendiği şeyleri koru."
    else:
        k = int(only) + 1
        task = (f"YALNIZCA {k}. fikri yeniden yaz ve tam olarak 1 fikir döndür. Kullanıcının {k}. fikir hakkındaki son yorumu "
                f"varsa ona göre düzelt; yoksa diğer fikirlerden açıkça farklı, yepyeni bir fikir üret.")
    user = f"""{CONTENT_BRIEF.get(ctype, CONTENT_BRIEF['lyrics'])}

Şarkı: {title} (tempo ~{bpm or '?'} BPM, ton: {key or '?'})
Kullanılacak kesit: {length} saniye. Bu kesitte söylenen sözler:
{seg_text}

Şarkının tüm sözleri (bağlam için):
{full_lyrics or '(girilmemiş)'}

Viral format listesi:
{fmt_text}

Söz stilleri (stil_adi bunlardan biri olmalı): {', '.join(styles)}
Renk havaları (renk_havasi bunlardan biri olmalı): {', '.join(moods)}
Görüntülerde insan: {'olabilir' if allow_people else 'OLMAMALI (arama kelimelerinde insan geçmesin)'}
{('Kullanıcının sabitlediği ayarlar (bunlara uy):' + chr(10) + chr(10).join('- ' + x for x in locked)) if locked else ''}
{('Kullanıcının daha önce onayladığı videoların fikirleri (zevkine örnek; kopyalama):' + chr(10) + approved) if approved else ''}
{('Kullanıcının REDDETTİĞİ videolar ve nedenleri (bu hatalardan kaçın):' + chr(10) + rejected) if rejected else ''}

{('Mevcut fikirler:' + chr(10) + prev_text) if prev_text else ''}
{('Konuşma:' + chr(10) + convo) if convo else ''}

{task}"""

    parsed, usd = ask(ctx, ai, SYSTEM, user, IdeaSet, effort, "sarki_video_fikri")
    ideas = [_clean(it.model_dump(), styles, moods, settings) for it in parsed.fikirler[: max(1, n if only is None else 1)]]
    if not ideas:
        raise RuntimeError("Yapay zekâ fikir üretmedi; tekrar denenecek")
    with session_scope() as s:
        v = s.get(SongVideo, vid)
        if only is None:
            v.ideas = ideas
            v.selected = [i for i in (v.selected or []) if i < len(ideas)]
        else:
            cur = [normalize_idea(x) for x in (v.ideas or [])]
            cur[int(only)] = ideas[0]
            v.ideas = cur
        v.chat = [*list(v.chat or []), {"rol": ai["saglayici"], "metin": parsed.mesaj.strip(), "sira": only,
                                        "zaman": datetime.now(timezone.utc).isoformat()}]
        v.status = "fikir_hazir"
        v.error = None
    return {"fikir": len(ideas), "maliyet_usd": round(usd, 4), "saglayici": ai["saglayici"], "sira": only}


def _clean(d: dict, styles: list[str], moods: list[str], settings: dict) -> dict:
    d = normalize_idea(d)
    d["gecis_olcu"] = min(GECIS_OLCU, key=lambda x: abs(x - int(d.get("gecis_olcu") or 0)))
    if settings.get("gecis") == "yok":
        d["gecis_olcu"] = 0
    if d["stil_adi"] not in styles:
        d["stil_adi"] = styles[0]
    if d["renk_havasi"] not in moods:
        d["renk_havasi"] = moods[0]
    d["arama_kelimeleri"] = [k.strip()[:60] for k in d["arama_kelimeleri"] if k.strip()][:6]
    d["sahneler"] = [x.strip()[:200] for x in d["sahneler"] if x.strip()][:8]
    d["kanca_yazisi"] = "" if not project.shows_hook(settings) else d["kanca_yazisi"].strip()[:90]
    return d


def _approved_examples(s, song_id: int, limit: int = 4) -> str:
    """Onaylanan videoların fikirleri: yeni öneriler kullanıcının zevkine yaklaşsın (ayarları değiştirmez)."""
    from ..models import ProductionItem

    rows = s.scalars(select(ProductionItem).where(ProductionItem.status == "onaylandi")
                     .order_by((ProductionItem.song_id == song_id).desc(), ProductionItem.decided_at.desc()).limit(limit))
    out = []
    for it in rows:
        d = normalize_idea(it.idea)
        note = f" (not: {it.decision_note})" if it.decision_note else ""
        out.append(f"- {d['baslik']}: {d['fikir'] or d['atmosfer']} | kanca: {d['kanca_yazisi']}{note}")
    return "\n".join(out)


def _rejected_examples(s, song_id: int, limit: int = 4) -> str:
    """Nedeni ya da notu yazılarak reddedilen videolar: aynı hatalar tekrarlanmasın (ayarları değiştirmez)."""
    from ..models import ProductionItem

    rows = s.scalars(select(ProductionItem).where(ProductionItem.status == "reddedildi")
                     .order_by((ProductionItem.song_id == song_id).desc(), ProductionItem.decided_at.desc()).limit(limit * 3))
    out = []
    for it in rows:
        why = ", ".join(it.decision_reasons or [])
        if it.decision_note:
            why = f"{why}; {it.decision_note}" if why else it.decision_note
        if not why:
            continue
        d = normalize_idea(it.idea)
        out.append(f"- {d['baslik']}: {d['fikir'] or d['atmosfer']} → neden: {why}")
        if len(out) >= limit:
            break
    return "\n".join(out)


def _striking_failed(payload: dict) -> None:
    with session_scope() as s:
        song = s.get(Song, int(payload["song_id"]))
        if song:
            ins = dict(song.insights or {})
            ins.pop("carpici_hazirlaniyor", None)
            ins["carpici_hata"] = "Akılda kalan sözler bulunamadı; tekrar deneyin."
            song.insights = ins


@handler("akilda_kalan_sozler", "Akılda kalan sözleri bul (yapay zekâ)", on_final_failure=_striking_failed)
def striking_job(ctx: Context) -> dict:
    sid = int(ctx.payload["song_id"])
    with session_scope() as s:
        song = s.get(Song, sid)
        if song is None:
            raise PermanentError("Şarkı bulunamadı")
        ai = ai_settings(s)
        if ai["saglayici"] == "claude" and (not song.external_ai_allowed or song.is_unreleased):
            raise PermanentError("Bu şarkı için dış servis (Claude) izni kapalı")
        sync = s.get(LyricsSync, sid)
        lines = [ln for ln in (sync.lines if sync else []) if ln.get("metin", "").strip()]
        title = song.title
    if not lines:
        raise PermanentError("Şarkının senkron sözleri yok")
    numbered = "\n".join(f"{i + 1}. {ln['metin']}" for i, ln in enumerate(lines))
    user = f"""Şarkı: {title}. Numaralı söz satırları:
{numbered}

Sosyal medyada (Reels/TikTok) en akılda kalan, en çarpıcı, alıntılanmaya ve videoya en uygun en fazla 5 satırı seç.
Nakarat dışındaki güçlü satırları da değerlendir. no: satır numarası. neden: kısa Türkçe açıklama."""
    parsed, usd = ask(ctx, ai, "You are a music marketing expert for Turkish pop songs.", user, StrikingSet, "low",
                      "akilda_kalan_sozler")
    picked, seen = [], set()
    for x in parsed.satirlar:
        i = int(x.no) - 1
        if 0 <= i < len(lines) and i not in seen:
            seen.add(i)
            ln = lines[i]
            picked.append({"metin": ln["metin"], "baslangic": ln["baslangic"], "bitis": ln["bitis"], "neden": x.neden.strip()[:200]})
    with session_scope() as s:
        song = s.get(Song, sid)
        ins = dict(song.insights or {})
        ins.pop("carpici_hazirlaniyor", None)
        ins.pop("carpici_hata", None)
        ins["carpici"] = picked[:5]
        ins["carpici_zaman"] = datetime.now(timezone.utc).isoformat()
        song.insights = ins
    return {"satir": len(picked), "maliyet_usd": round(usd, 4)}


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
