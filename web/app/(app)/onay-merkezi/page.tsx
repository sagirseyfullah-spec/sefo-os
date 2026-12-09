"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";
import type { SongVideo } from "@/lib/songVideo";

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

function SongCard({ v, onDone }: { v: SongVideo; onDone: () => void }) {
  const [note, setNote] = useState(v.not ?? "");
  const [err, setErr] = useState("");
  const decide = async (karar: string) => {
    try { await api(`/sarki-videolari/${v.id}/karar`, { method: "POST", json: { karar, not: note || null } }); onDone(); }
    catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="card" style={{ scrollSnapAlign: "start", padding: 10 }}>
      <video src={`/api/sarki-videolari/${v.id}/video`} poster={`/api/sarki-videolari/${v.id}/kucuk-resim`} controls playsInline preload="none"
        style={{ width: "100%", maxHeight: "72vh", aspectRatio: "9 / 16", background: "#000", borderRadius: 10, display: "block" }} />
      <div className="small" style={{ marginTop: 8 }}><span className="badge">Şarkı videosu</span> {v.sarki} <span className="muted">· {fmtDur(v.baslangic)}–{fmtDur(v.bitis)} · {Math.round(v.sure)} sn</span></div>
      <div className="muted small">{v.konsept?.baslik}{v.konsept?.kanca_yazisi ? ` · “${v.konsept.kanca_yazisi}”` : ""}</div>
      {v.durum !== "hazir" && <div className="small" style={{ marginTop: 4 }}>{v.durum === "onaylandi" ? "Onaylandı" : "Reddedildi"}{v.karar_veren ? ` · ${v.karar_veren}` : ""}{v.not ? ` · “${v.not}”` : ""}</div>}
      {v.durum === "hazir" && (
        <input className="input" style={{ marginTop: 8 }} placeholder="Not (isteğe bağlı: neden beğendiniz / beğenmediniz)" value={note} onChange={(e) => setNote(e.target.value)} />
      )}
      {err && <div className="err small">{err}</div>}
      <div className="row" style={{ marginTop: 8 }}>
        {v.durum === "hazir" ? (
          <>
            <button className="btn primary" style={{ flex: 1 }} onClick={() => decide("onayla")}>Onayla</button>
            <button className="btn danger" style={{ flex: 1 }} onClick={() => decide("reddet")}>Reddet</button>
          </>
        ) : <button className="btn" onClick={() => decide("geri_al")}>Kararı geri al</button>}
        <a className="btn" href={`/api/sarki-videolari/${v.id}/video?indir=true`}>İndir</a>
        <Link className="btn" href={`/sarki-videolari/${v.id}`}>Düzenle</Link>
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
  const res = usePoll(useCallback(() => api<{ sayilar: Record<string, number>; ogeler: SongVideo[] }>(`/sarki-videolari?durum=${tab}`), [tab]), 10000);
  const n = res.data?.sayilar ?? {};
  return (
    <>
      <p className="sub">Şarkı + telifsiz görüntü + senkron sözlerle hazırlanan videolar. Beğenmediğinizi “Düzenle” ile yapay zekâyla düzeltip yeniden üretebilirsiniz.</p>
      <div className="row" style={{ marginBottom: 12 }}>
        {TABS.map(([k, label]) => (
          <button key={k} className={`btn ${tab === k ? "primary" : ""}`} onClick={() => setTab(k)}>{label} ({n[k] ?? 0})</button>
        ))}
      </div>
      {(n.uretiliyor ?? 0) > 0 && <p className="muted small">{n.uretiliyor} video hazırlanıyor…</p>}
      {res.error && <div className="err">{res.error}</div>}
      {res.data && !res.data.ogeler.length && (
        <p className="muted">{tab === "hazir" ? "Onay bekleyen şarkı videosu yok. Şarkı Videoları sayfasından yeni bir video başlatabilirsiniz." : "Bu listede video yok."}</p>
      )}
      <div style={{ scrollSnapType: "y proximity" }}>
        {res.data?.ogeler.map((v) => <SongCard key={v.id} v={v} onDone={res.refresh} />)}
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
