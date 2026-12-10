"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";
import QualityBadge from "@/components/QualityBadge";
import { planText, retryItem, type Item } from "@/lib/songVideo";

type Clip = { id: number; medya_id: number; baslangic: number; bitis: number; sure: number; nedenler: string[]; durum: string;
              not: string | null; karar_veren: string | null; kaynak_dosya: string | null; sehir: string | null;
              tarih_konser: string | null; drive_yolu: string | null;
              kategori: string | null; kategori_adi: string | null; kategori_kaynak: string | null; kategori_neden: string | null;
              kadraj: string | null; kadraj_neden: string | null; video_turu_adi: string | null;
              gorsel: { puan?: number; neden?: string; saglayici?: string; hata?: string } | null };
type Res = { sayilar: Record<string, number>; ogeler: Clip[] };

const CATS: [string, string][] = [["PERFORMANCE", "Performans"], ["CROWD", "Seyirci"], ["SHOW", "Şov / ışık"],
  ["EMOTIONAL", "Duygusal"], ["INTERACTION", "Etkileşim"], ["VIRAL", "Viral an"]];
const FRAME: Record<string, string> = { takip: "kadraj hareketi takip ediyor", sigdir: "bulanık arka planla sığdırıldı", orta: "ortadan kırpıldı" };

const TABS: [string, string][] = [["hazir", "Bekleyen"], ["onaylandi", "Onaylanan"], ["reddedildi", "Reddedilen"]];
const SONG_TABS: [string, string][] = [...TABS, ["elendi", "Elenenler"]];
const showsLyrics = (v: Item) => ["soz", "kanca_soz"].includes(String(v.ayarlar.yazi_kullanimi ?? "kanca_soz"));

function Card({ k, onDone }: { k: Clip; onDone: () => void }) {
  const [note, setNote] = useState(k.not ?? "");
  const [err, setErr] = useState("");
  const [cat, setCat] = useState(k.kategori ?? "");
  const decide = async (karar: string) => {
    try { await api(`/kesitler/${k.id}/karar`, { method: "POST", json: { karar, not: note || null } }); onDone(); }
    catch (e) { setErr((e as Error).message); }
  };
  const where = [k.sehir, k.tarih_konser].filter(Boolean).join(" · ") || k.drive_yolu || k.kaynak_dosya;
  return (
    <div className="card" style={{ scrollSnapAlign: "start", padding: 10 }}>
      <video src={`/api/kesitler/${k.id}/video`} poster={`/api/kesitler/${k.id}/kucuk-resim`} controls playsInline preload="none"
        style={{ width: "100%", maxHeight: "72vh", aspectRatio: "9 / 16", background: "#000", borderRadius: 10, display: "block" }} />
      <div className="small" style={{ marginTop: 8 }}>{where} <span className="muted">· {fmtDur(k.baslangic)}–{fmtDur(k.bitis)} · {Math.round(k.sure)} sn</span></div>
      <div className="muted small">{k.nedenler.join(" · ")}</div>
      <div className="row small" style={{ marginTop: 6, gap: 6, alignItems: "center" }}>
        <select className="input" style={{ width: "auto", padding: "4px 8px" }} value={cat} aria-label="Kategori"
          onChange={async (e) => { const v = e.target.value; setCat(v);
            try { await api(`/kesitler/${k.id}/kategori`, { method: "POST", json: { kategori: v } }); } catch (x) { setErr((x as Error).message); } }}>
          {!cat && <option value="">Kategori yok</option>}
          {CATS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <span className="muted">{k.kategori_kaynak === "elle" && cat === k.kategori ? "elle seçildi" : cat === k.kategori && k.kategori_neden ? `tahmin: ${k.kategori_neden}` : ""}</span>
      </div>
      <div className="muted small">{[k.video_turu_adi && `Video türü: ${k.video_turu_adi}`, k.kadraj && k.kadraj !== "orta" && FRAME[k.kadraj],
        k.gorsel?.puan ? `Görsel puan ${k.gorsel.puan}/10 (${k.gorsel.saglayici === "claude" ? "Claude" : "yerel model"}): ${k.gorsel.neden}` : k.gorsel?.hata ? `Görsel puan yok: ${k.gorsel.hata}` : ""]
        .filter(Boolean).join(" · ")}</div>
      {k.durum !== "hazir" && <div className="small" style={{ marginTop: 4 }}>{k.durum === "onaylandi" ? "Onaylandı" : "Reddedildi"}{k.karar_veren ? ` · ${k.karar_veren}` : ""}{k.not ? ` · “${k.not}”` : ""}</div>}
      {k.durum === "hazir" && (
        <input className="input" style={{ marginTop: 8 }} placeholder="Not (isteğe bağlı: neden beğendiniz / beğenmediniz)" value={note} onChange={(e) => setNote(e.target.value)} />
      )}
      {err && <div className="err small">{err}</div>}
      <div className="row" style={{ marginTop: 8 }}>
        {k.durum === "hazir" ? (
          <>
            <button className="btn primary" style={{ flex: 1 }} onClick={() => decide("onayla")}>Onayla</button>
            <button className="btn danger" style={{ flex: 1 }} onClick={() => decide("reddet")}>Reddet</button>
          </>
        ) : <button className="btn" onClick={() => decide("geri_al")}>Kararı geri al</button>}
        <a className="btn" href={`/api/kesitler/${k.id}/video?indir=true`}>İndir</a>
      </div>
    </div>
  );
}

function SongInfo({ v }: { v: Item }) {
  const b = v.bilgi as Record<string, string | number | boolean>;
  return (
    <>
      <div className="small" style={{ marginTop: 4 }}><strong>{v.fikir.baslik}</strong>{v.fikir.kanca_yazisi ? ` · “${v.fikir.kanca_yazisi}”` : ""}</div>
      <div className="muted small">{planText(v.plan, showsLyrics(v)) || [b.renk, b.stil].filter(Boolean).join(" · ")}</div>
      <div className="muted small">{v.arac_adi}{v.model ? ` (${v.model})` : ""} · maliyet ${v.maliyet_usd.toFixed(2)}
        {b.dongu ? " · tek görüntü (döngü)" : b.plan_sayisi ? ` · ${b.plan_sayisi} plan` : ""}
        {v.goruntuler.length ? ` · görüntüler: ${v.goruntuler.map((g) => g.kaynak).filter((x, i, a) => a.indexOf(x) === i).join(", ")}` : ""}</div>
    </>
  );
}

function SongCard({ v, onDone, picked, onPick, reasons }: { v: Item; onDone: () => void; picked: boolean; onPick: (on: boolean) => void; reasons: string[] }) {
  const [note, setNote] = useState(v.not ?? "");
  const [why, setWhy] = useState<string[]>([]);
  const [err, setErr] = useState("");
  const [info, setInfo] = useState("");
  const decide = async (karar: string) => {
    try {
      await api(`/uretimler/${v.id}/karar`, { method: "POST", json: { karar, not: note || null, nedenler: karar === "reddet" ? why : [] } });
      onDone();
    } catch (e) { setErr((e as Error).message); }
  };
  const post = async (path: string, ok: string) => {
    try { await api(`/uretimler/${v.id}/${path}`, { method: "POST" }); setInfo(ok); onDone(); }
    catch (e) { setErr((e as Error).message); }
  };
  const del = async () => {
    if (!confirm("Bu video silinsin mi?")) return;
    try { await api(`/uretimler/${v.id}`, { method: "DELETE" }); onDone(); } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="card" style={{ scrollSnapAlign: "start", padding: 10, outline: picked ? "2px solid #c0c0c0" : undefined }}>
      <video src={`/api/uretimler/${v.id}/video`} poster={`/api/uretimler/${v.id}/kucuk-resim`} controls playsInline preload="none"
        style={{ width: "100%", maxHeight: "72vh", aspectRatio: "9 / 16", background: "#000", borderRadius: 10, display: "block" }} />
      <label className="row small" style={{ marginTop: 8, cursor: "pointer" }}>
        <input type="checkbox" checked={picked} onChange={(e) => onPick(e.target.checked)} style={{ width: 18, height: 18 }} />
        <span><span className="badge">{v.icerik_turu_adi}</span> <strong>{v.sarki}</strong> <span className="muted">· #{v.id} · {fmtDur(v.baslangic)}–{fmtDur(v.bitis)} · {Math.round(v.sure)} sn</span></span>
      </label>
      <SongInfo v={v} />
      <QualityBadge q={v.kalite} />
      {["onaylandi", "reddedildi"].includes(v.durum) && (
        <div className="small" style={{ marginTop: 4 }}>{v.durum === "onaylandi" ? "Onaylandı" : "Reddedildi"}{v.karar_veren ? ` · ${v.karar_veren}` : ""}
          {v.nedenler.length ? ` · ${v.nedenler.join(", ")}` : ""}{v.not ? ` · “${v.not}”` : ""}</div>)}
      {v.durum === "hazir" && (
        <>
          <input className="input" style={{ marginTop: 8 }} placeholder="Not / revizyon isteği (ör. yazı daha büyük olsun, görüntü daha karanlık)" value={note} onChange={(e) => setNote(e.target.value)} />
          {reasons.length > 0 && (
            <div className="row small" style={{ marginTop: 6, gap: 6 }}>
              <span className="muted">Reddederseniz nedeni:</span>
              {reasons.map((r) => (
                <button key={r} className={`btn ${why.includes(r) ? "primary" : ""}`} style={{ padding: "4px 10px" }}
                  onClick={() => setWhy(why.includes(r) ? why.filter((x) => x !== r) : [...why, r])}>{r}</button>))}
            </div>)}
        </>
      )}
      {err && <div className="err small">{err}</div>}
      {info && <div className="small">{info}</div>}
      <div className="row" style={{ marginTop: 8 }}>
        {v.durum === "hazir" && <>
          <button className="btn primary" style={{ flex: 1 }} onClick={() => decide("onayla")}>Onayla</button>
          <button className="btn danger" style={{ flex: 1 }} onClick={() => decide("reddet")}>Reddet{why.length ? ` (${why.length})` : ""}</button></>}
        {["onaylandi", "reddedildi"].includes(v.durum) && <button className="btn" onClick={() => decide("geri_al")}>Kararı geri al</button>}
        {v.durum === "elendi" && <button className="btn primary" onClick={() => post("onaya-gonder", "✓ Onaya gönderildi")}>Yine de onaya gönder</button>}
        <a className="btn" href={`/api/uretimler/${v.id}/video?indir=true`}>İndir</a>
        <button className="btn" onClick={async () => {
          try { if (await retryItem(v)) { setInfo("✓ Aynı fikirden yeni bir video sıraya alındı (Üretim Merkezi)"); onDone(); } }
          catch (e) { setErr((e as Error).message); }
        }}>Yeni varyasyon</button>
        {v.proje_id && <Link className="btn" href={`/sarki-videolari/${v.proje_id}`}>Fikri düzenle</Link>}
        {v.durum === "elendi" && <button className="btn danger" onClick={del}>Sil</button>}
      </div>
    </div>
  );
}

function Compare({ a, b, onClose }: { a: Item; b: Item; onClose: () => void }) {
  return (
    <div role="dialog" aria-label="Karşılaştır" style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,.92)", zIndex: 50, overflowY: "auto", padding: 12 }}>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
        <strong>Karşılaştır</strong>
        <button className="btn" onClick={onClose}>Kapat</button>
      </div>
      <p className="muted small">Aynı anda yalnızca biri çalar; birini başlatınca diğeri durur.</p>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
        {[a, b].map((v) => (
          <div key={v.id} className="small">
            <video src={`/api/uretimler/${v.id}/video`} poster={`/api/uretimler/${v.id}/kucuk-resim`} controls playsInline preload="none"
              style={{ width: "100%", aspectRatio: "9 / 16", background: "#000", borderRadius: 8, display: "block" }} />
            <div style={{ marginTop: 4 }}><strong>#{v.id}</strong> · {v.sarki}</div>
            <SongInfo v={v} />
            <QualityBadge q={v.kalite} />
          </div>
        ))}
      </div>
    </div>
  );
}

export default function ApprovalCenter() {
  const [kind, setKind] = useState<"konser" | "sarki">("konser");
  useEffect(() => { if (new URLSearchParams(window.location.search).get("tur") === "sarki") setKind("sarki"); }, []);
  return (
    <>
      <h1>Onay Merkezi</h1>
      <div className="row" style={{ marginBottom: 12 }}>
        <button className={`btn ${kind === "konser" ? "primary" : ""}`} onClick={() => setKind("konser")}>Konser kesitleri</button>
        <button className={`btn ${kind === "sarki" ? "primary" : ""}`} onClick={() => setKind("sarki")}>Şarkı videoları</button>
      </div>
      {kind === "konser" && <ClipBatch />}
      {kind === "konser" ? <Clips /> : <Songs />}
    </>
  );
}

type Batch = { secilen: number; kalan: number; videolar: { id: number; ad: string; neden: string }[] };

function ClipBatch() {
  const [res, setRes] = useState<Batch | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async () => {
    if (!confirm("Kullanılmamış videolardan en iyileri sıralanıp kesilsin mi? (Adet Ayarlar → Konser kesitleri'nden; sırada bekleyen eski kesimler iptal edilir.)")) return;
    setBusy(true); setErr("");
    try { setRes(await api<Batch>("/kesitler/parti", { method: "POST", json: {} })); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <div className="card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="small muted">Kesilen videolar “kullanıldı” olur ve tekrar kesilmez; kaydı Medya Arşivi'nde kalır.</span>
        <button className="btn primary" disabled={busy} onClick={run}>Sıradaki videoları kes</button>
      </div>
      {err && <div className="err small">{err}</div>}
      {res && (
        <details style={{ marginTop: 8 }}>
          <summary className="small">{res.secilen} video kesime alındı · {res.kalan} video sırada bekliyor</summary>
          <ol className="small muted">{res.videolar.map((v) => <li key={v.id}>{v.ad} — {v.neden}</li>)}</ol>
        </details>)}
    </div>
  );
}

function Songs() {
  const [tab, setTab] = useState("hazir");
  const [picked, setPicked] = useState<number[]>([]);
  const [bulkErr, setBulkErr] = useState("");
  const [reasons, setReasons] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);
  useEffect(() => { api<{ nedenler: string[] }>("/onay/red-nedenleri").then((r) => setReasons(r.nedenler)).catch(() => {}); }, []);
  const res = usePoll(useCallback(() => api<{ sayilar: Record<string, number>; ogeler: Item[] }>(`/uretimler?durum=${tab}`), [tab]), 10000);
  const n = res.data?.sayilar ?? {};
  const working = (n.sirada ?? 0) + (n.uretiliyor ?? 0);
  useEffect(() => setPicked([]), [tab]);
  const bulk = async (karar: string) => {
    setBulkErr("");
    for (const id of picked) {
      try { await api(`/uretimler/${id}/karar`, { method: "POST", json: { karar } }); } catch (e) { setBulkErr((e as Error).message); }
    }
    setPicked([]); res.refresh();
  };
  const items = res.data?.ogeler ?? [];
  return (
    <>
      <p className="sub">Şarkı videoları (Lyrics ve AI Üretim). İzleyin, onaylayın ya da reddedin; notunuz ve red nedenleriniz sonraki fikirlerde dikkate alınır. Otomatik kalite kontrolden kalanlar “Elenenler”de durur. Hiçbir video onayınız olmadan paylaşılmaz.</p>
      <div className="row" style={{ marginBottom: 12 }}>
        {SONG_TABS.map(([k, label]) => (
          <button key={k} className={`btn ${tab === k ? "primary" : ""}`} onClick={() => setTab(k)}>{label} ({n[k] ?? 0})</button>
        ))}
      </div>
      {working > 0 && <p className="muted small">{working} video sırada ya da hazırlanıyor… <Link href="/uretim-merkezi">Üretim Merkezi</Link></p>}
      {tab === "elendi" && <p className="muted small">Bu videolar otomatik kontrolde bir sorun (ör. yazı taşması, düşük çözünürlüklü görüntü, başka videoya çok benzeme) nedeniyle elendi. İsterseniz yine de onaya gönderebilirsiniz.</p>}
      {items.length > 1 && (
        <div className="row small" style={{ marginBottom: 10 }}>
          <button className="btn" onClick={() => setPicked(picked.length === items.length ? [] : items.map((x) => x.id))}>{picked.length === items.length ? "Seçimi kaldır" : "Tümünü seç"}</button>
          {picked.length > 0 && tab === "hazir" && <>
            <button className="btn primary" onClick={() => bulk("onayla")}>Seçilen {picked.length} videoyu onayla</button>
            <button className="btn danger" onClick={() => bulk("reddet")}>Seçilenleri reddet</button></>}
          {picked.length > 0 && ["onaylandi", "reddedildi"].includes(tab) && <button className="btn" onClick={() => bulk("geri_al")}>Seçilenlerin kararını geri al</button>}
          {picked.length === 2 && <button className="btn" onClick={() => setComparing(true)}>Seçilen 2 videoyu karşılaştır</button>}
          {picked.length !== 2 && picked.length > 0 && <span className="muted">Karşılaştırmak için 2 video seçin</span>}
          {bulkErr && <span className="err">{bulkErr}</span>}
        </div>
      )}
      {res.error && <div className="err">{res.error}</div>}
      {res.data && !items.length && (
        <p className="muted">{tab === "hazir" ? "Onay bekleyen şarkı videosu yok. Şarkı Videoları sayfasından yeni bir video başlatabilirsiniz." : "Bu listede video yok."}</p>
      )}
      {comparing && picked.length === 2 && (() => {
        const [a, b] = picked.map((id) => items.find((x) => x.id === id)).filter(Boolean) as Item[];
        return a && b ? <Compare a={a} b={b} onClose={() => setComparing(false)} /> : null;
      })()}
      <div style={{ scrollSnapType: "y proximity" }}>
        {items.map((v) => <SongCard key={v.id} v={v} onDone={res.refresh} picked={picked.includes(v.id)} reasons={reasons}
          onPick={(on) => setPicked(on ? [...picked, v.id] : picked.filter((x) => x !== v.id))} />)}
      </div>
    </>
  );
}

function Clips() {
  const [tab, setTab] = useState("hazir");
  const [cat, setCat] = useState("");
  const res = usePoll(useCallback(() => api<Res>(`/kesitler?durum=${tab}${cat ? `&kategori=${cat}` : ""}`), [tab, cat]), 10000);
  const n = res.data?.sayilar ?? {};
  return (
    <>
      <p className="sub">Konser videolarından otomatik çıkarılan kesitler. Kendi sesleriyle, sözsüz. İzleyin, onaylayın ya da reddedin. Notlarınız sonraki seçimleri iyileştirmek için saklanır.</p>
      <div className="row" style={{ marginBottom: 12 }}>
        {TABS.map(([k, label]) => (
          <button key={k} className={`btn ${tab === k ? "primary" : ""}`} onClick={() => setTab(k)}>{label} ({n[k] ?? 0})</button>
        ))}
        <select className="input" style={{ width: "auto" }} value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Kategori süzgeci">
          <option value="">Tüm kategoriler</option>
          {CATS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </div>
      {(n.hazirlaniyor ?? 0) > 0 && <p className="muted small">{n.hazirlaniyor} kesit hazırlanıyor…</p>}
      {res.error && <div className="err">{res.error}</div>}
      {res.data && !res.data.ogeler.length && (
        <p className="muted">{tab === "hazir" ? "Onay bekleyen kesit yok. Medya Arşivi'nde videolar hazırlandıkça kesitler burada belirir." : "Bu listede kesit yok."}</p>
      )}
      <div style={{ scrollSnapType: "y proximity" }}>
        {res.data?.ogeler.map((k) => <Card key={k.id} k={k} onDone={res.refresh} />)}
      </div>
    </>
  );
}
