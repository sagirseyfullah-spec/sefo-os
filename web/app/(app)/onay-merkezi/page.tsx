"use client";

import { useCallback, useState } from "react";
import { api, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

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

export default function ApprovalCenter() {
  const [tab, setTab] = useState("hazir");
  const res = usePoll(useCallback(() => api<Res>(`/kesitler?durum=${tab}`), [tab]), 10000);
  const n = res.data?.sayilar ?? {};
  return (
    <>
      <h1>Onay Merkezi</h1>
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
