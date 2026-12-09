"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";
import type { Item } from "@/lib/songVideo";

type Clip = { id: number; medya_id: number; baslangic: number; bitis: number; sure: number; nedenler: string[]; durum: string;
              not: string | null; karar_veren: string | null; kaynak_dosya: string | null; sehir: string | null;
              tarih_konser: string | null; drive_yolu: string | null };
type Res = { sayilar: Record<string, number>; ogeler: Clip[] };

const TABS: [string, string][] = [["hazir", "Bekleyen"], ["onaylandi", "Onaylanan"], ["reddedildi", "Reddedilen"]];

function Card({ k, onDone }: { k: Clip; onDone: () => void }) {
  const [note, setNote] = useState(k.not ?? "");
  const [err, setErr] = useState("");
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

function SongCard({ v, onDone, picked, onPick }: { v: Item; onDone: () => void; picked: boolean; onPick: (on: boolean) => void }) {
  const [note, setNote] = useState(v.not ?? "");
  const [err, setErr] = useState("");
  const [info, setInfo] = useState("");
  const decide = async (karar: string) => {
    try { await api(`/uretimler/${v.id}/karar`, { method: "POST", json: { karar, not: note || null } }); onDone(); }
    catch (e) { setErr((e as Error).message); }
  };
  const variation = async () => {
    try { await api(`/uretimler/${v.id}/tekrar`, { method: "POST" }); setInfo("✓ Aynı fikirden yeni bir video sıraya alındı"); }
    catch (e) { setErr((e as Error).message); }
  };
  const b = v.bilgi as Record<string, string | number | boolean>;
  return (
    <div className="card" style={{ scrollSnapAlign: "start", padding: 10, outline: picked ? "2px solid #c0c0c0" : undefined }}>
      <video src={`/api/uretimler/${v.id}/video`} poster={`/api/uretimler/${v.id}/kucuk-resim`} controls playsInline preload="none"
        style={{ width: "100%", maxHeight: "72vh", aspectRatio: "9 / 16", background: "#000", borderRadius: 10, display: "block" }} />
      <label className="row small" style={{ marginTop: 8, cursor: "pointer" }}>
        <input type="checkbox" checked={picked} onChange={(e) => onPick(e.target.checked)} style={{ width: 18, height: 18 }} />
        <span><span className="badge">{v.icerik_turu_adi}</span> <strong>{v.sarki}</strong> <span className="muted">· {fmtDur(v.baslangic)}–{fmtDur(v.bitis)} · {Math.round(v.sure)} sn</span></span>
      </label>
      <div className="small" style={{ marginTop: 4 }}><strong>{v.fikir.baslik}</strong>{v.fikir.kanca_yazisi ? ` · “${v.fikir.kanca_yazisi}”` : ""}</div>
      <div className="muted small">{v.arac_adi}{v.model ? ` (${v.model})` : ""} · maliyet ${v.maliyet_usd.toFixed(2)}
        {b.stil && b.soz_satiri ? ` · söz: ${b.stil}` : ""}{b.renk ? ` · ${b.renk}` : ""}{b.dongu ? " · tek görüntü" : b.plan_sayisi ? ` · ${b.plan_sayisi} plan` : ""}
        {v.goruntuler.length ? ` · görüntüler: ${v.goruntuler.map((g) => g.kaynak).filter((x, i, a) => a.indexOf(x) === i).join(", ")}` : ""}</div>
      {v.durum !== "hazir" && <div className="small" style={{ marginTop: 4 }}>{v.durum === "onaylandi" ? "Onaylandı" : "Reddedildi"}{v.karar_veren ? ` · ${v.karar_veren}` : ""}{v.not ? ` · “${v.not}”` : ""}</div>}
      {v.durum === "hazir" && (
        <input className="input" style={{ marginTop: 8 }} placeholder="Not / revizyon isteği (ör. yazı daha büyük olsun, görüntü daha karanlık)" value={note} onChange={(e) => setNote(e.target.value)} />
      )}
      {err && <div className="err small">{err}</div>}
      {info && <div className="small">{info}</div>}
      <div className="row" style={{ marginTop: 8 }}>
        {v.durum === "hazir" ? (
          <>
            <button className="btn primary" style={{ flex: 1 }} onClick={() => decide("onayla")}>Onayla</button>
            <button className="btn danger" style={{ flex: 1 }} onClick={() => decide("reddet")}>Reddet</button>
          </>
        ) : <button className="btn" onClick={() => decide("geri_al")}>Kararı geri al</button>}
        <a className="btn" href={`/api/uretimler/${v.id}/video?indir=true`}>İndir</a>
        <button className="btn" onClick={variation}>Yeni varyasyon</button>
        {v.proje_id && <Link className="btn" href={`/sarki-videolari/${v.proje_id}`}>Fikri düzenle</Link>}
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
      {kind === "konser" ? <Clips /> : <Songs />}
    </>
  );
}

function Songs() {
  const [tab, setTab] = useState("hazir");
  const [picked, setPicked] = useState<number[]>([]);
  const [bulkErr, setBulkErr] = useState("");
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
      <p className="sub">Şarkı videoları (Lyrics ve AI Üretim). İzleyin, onaylayın ya da reddedin; notunuz sonraki fikirler için örnek olarak kullanılır. Hiçbir video onayınız olmadan paylaşılmaz.</p>
      <div className="row" style={{ marginBottom: 12 }}>
        {TABS.map(([k, label]) => (
          <button key={k} className={`btn ${tab === k ? "primary" : ""}`} onClick={() => setTab(k)}>{label} ({n[k] ?? 0})</button>
        ))}
      </div>
      {working > 0 && <p className="muted small">{working} video sırada ya da hazırlanıyor…</p>}
      {items.length > 1 && (
        <div className="row small" style={{ marginBottom: 10 }}>
          <button className="btn" onClick={() => setPicked(picked.length === items.length ? [] : items.map((x) => x.id))}>{picked.length === items.length ? "Seçimi kaldır" : "Tümünü seç"}</button>
          {picked.length > 0 && tab === "hazir" && <>
            <button className="btn primary" onClick={() => bulk("onayla")}>Seçilen {picked.length} videoyu onayla</button>
            <button className="btn danger" onClick={() => bulk("reddet")}>Seçilenleri reddet</button></>}
          {picked.length > 0 && tab !== "hazir" && <button className="btn" onClick={() => bulk("geri_al")}>Seçilenlerin kararını geri al</button>}
          {bulkErr && <span className="err">{bulkErr}</span>}
        </div>
      )}
      {res.error && <div className="err">{res.error}</div>}
      {res.data && !items.length && (
        <p className="muted">{tab === "hazir" ? "Onay bekleyen şarkı videosu yok. Şarkı Videoları sayfasından yeni bir video başlatabilirsiniz." : "Bu listede video yok."}</p>
      )}
      <div style={{ scrollSnapType: "y proximity" }}>
        {items.map((v) => <SongCard key={v.id} v={v} onDone={res.refresh} picked={picked.includes(v.id)}
          onPick={(on) => setPicked(on ? [...picked, v.id] : picked.filter((x) => x !== v.id))} />)}
      </div>
    </>
  );
}

function Clips() {
  const [tab, setTab] = useState("hazir");
  const res = usePoll(useCallback(() => api<Res>(`/kesitler?durum=${tab}`), [tab]), 10000);
  const n = res.data?.sayilar ?? {};
  return (
    <>
      <p className="sub">Konser videolarından otomatik çıkarılan kesitler. Kendi sesleriyle, sözsüz. İzleyin, onaylayın ya da reddedin. Notlarınız sonraki seçimleri iyileştirmek için saklanır.</p>
      <div className="row" style={{ marginBottom: 12 }}>
        {TABS.map(([k, label]) => (
          <button key={k} className={`btn ${tab === k ? "primary" : ""}`} onClick={() => setTab(k)}>{label} ({n[k] ?? 0})</button>
        ))}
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
