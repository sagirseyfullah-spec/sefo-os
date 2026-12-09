"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import { api, fmtDate, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";
import QualityBadge from "@/components/QualityBadge";
import { ITEM_STATUS_TR, planText, type Batch, type Item } from "@/lib/songVideo";

type ListRes = {
  partiler: Batch[];
  kuyruk: { sirada: number; uretiliyor: number; su_an: { uretim_id: number; ilerleme: number; mesaj: string | null } | null; bekleyen_baska_is: number };
};

const STATE_TR: Record<string, string> = { calisiyor: "Üretiliyor", bitti: "Bitti", iptal: "İptal edildi" };
const COUNT_ORDER: [string, string][] = [
  ["sirada", "sırada"], ["uretiliyor", "üretiliyor"], ["hazir", "onay bekliyor"], ["onaylandi", "onaylandı"],
  ["reddedildi", "reddedildi"], ["elendi", "kontrolden kaldı"], ["hata", "hata"], ["iptal", "iptal"],
];

function ItemLine({ it, onChange }: { it: Item; onChange: () => void }) {
  const [err, setErr] = useState("");
  const act = async (path: string) => {
    setErr("");
    try { await api(`/uretimler/${it.id}/${path}`, { method: "POST" }); onChange(); } catch (e) { setErr((e as Error).message); }
  };
  const busy = it.durum === "sirada" || it.durum === "uretiliyor";
  const pct = it.is && it.durum === "uretiliyor" ? Math.round(it.is.ilerleme) : null;
  return (
    <div className="row" style={{ alignItems: "flex-start", gap: 10, padding: "8px 0", borderTop: "1px solid var(--line)" }}>
      {it.durum !== "sirada" && it.durum !== "uretiliyor" && it.durum !== "hata" && it.durum !== "iptal"
        ? <img src={`/api/uretimler/${it.id}/kucuk-resim`} alt="" width={54} height={96} style={{ objectFit: "cover", borderRadius: 6, background: "#000" }} />
        : <div style={{ width: 54, height: 96, borderRadius: 6, background: "var(--surface-2)" }} />}
      <div style={{ flex: 1, minWidth: 0 }}>
        <div className="small"><strong>#{it.id} · {it.fikir.baslik || "Fikir"}</strong> <span className="badge">{ITEM_STATUS_TR[it.durum] ?? it.durum}</span></div>
        <div className="muted small">{planText(it.plan, it.icerik_turu === "lyrics" || !!it.bilgi?.soz_satiri)}</div>
        {pct !== null && <><div className="bar"><div style={{ width: `${pct}%` }} /></div><div className="muted small">{it.is?.mesaj} · %{pct}</div></>}
        {it.durum === "sirada" && it.yeniden_uretim > 0 && <div className="muted small">Kalite kontrolden kaldı, farklı görüntülerle yeniden üretilecek</div>}
        {it.durum === "hata" && <div className="err small">{it.hata || it.is?.hata || "Hata"}</div>}
        {!busy && it.durum !== "hata" && it.durum !== "iptal" && <QualityBadge q={it.kalite} />}
        {err && <div className="err small">{err}</div>}
        <div className="row small" style={{ marginTop: 4 }}>
          {busy && <button className="btn" onClick={() => act("iptal")}>İptal et</button>}
          {(it.durum === "hata" || it.durum === "iptal") && <button className="btn" onClick={() => act("tekrar")}>Tekrar dene</button>}
          {it.durum === "elendi" && <button className="btn" onClick={() => act("onaya-gonder")}>Yine de onaya gönder</button>}
          {["hazir", "onaylandi", "reddedildi", "elendi"].includes(it.durum) && <a className="btn" href={`/api/uretimler/${it.id}/video?indir=true`}>İndir</a>}
        </div>
      </div>
    </div>
  );
}

function BatchCard({ b, onChange }: { b: Batch; onChange: () => void }) {
  const [open, setOpen] = useState(b.durum === "calisiyor");
  const [err, setErr] = useState("");
  const detail = usePoll(useCallback(() => (open ? api<Batch>(`/uretim-partileri/${b.id}`) : Promise.resolve(null)), [open, b.id]),
    b.durum === "calisiyor" ? 3000 : 30000);
  const act = async (path: string, ask?: string) => {
    if (ask && !confirm(ask)) return;
    setErr("");
    try { await api(`/uretim-partileri/${b.id}/${path}`, { method: "POST" }); onChange(); detail.refresh(); }
    catch (e) { setErr((e as Error).message); }
  };
  const pct = b.istenen ? Math.round((100 * b.biten) / b.istenen) : 0;
  return (
    <div className="card">
      <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
        <div>
          <div><strong>{b.sarki}</strong> <span className="badge">{b.icerik_turu_adi}</span> {b.tur === "varyasyon" && <span className="badge">Varyasyon</span>}</div>
          <div className="muted small">{fmtDur(b.baslangic)}–{fmtDur(b.bitis)} · {b.arac_adi} · {fmtDate(b.olusturma)}{b.olusturan ? ` · ${b.olusturan}` : ""}</div>
          <div className="small">{b.istenen_fikirler.map((x) => `${x.fikir} × ${x.adet}`).join(" · ")}</div>
        </div>
        <span className={`badge ${b.durum === "calisiyor" ? "running" : b.durum === "bitti" ? "succeeded" : "cancelled"}`}>{STATE_TR[b.durum]}</span>
      </div>
      <div className="bar"><div style={{ width: `${pct}%` }} /></div>
      <div className="small" style={{ marginTop: 6 }}>
        <strong>{b.hazir_olan} / {b.istenen}</strong> video hazır
        <span className="muted"> · {COUNT_ORDER.filter(([k]) => b.durumlar[k]).map(([k, l]) => `${b.durumlar[k]} ${l}`).join(" · ")}</span>
      </div>
      {err && <div className="err small">{err}</div>}
      <div className="row small" style={{ marginTop: 8 }}>
        <button className="btn" onClick={() => setOpen(!open)}>{open ? "Videoları gizle" : "Videoları göster"}</button>
        {b.aktif > 0 && <button className="btn danger" onClick={() => act("iptal", `Bu partide bekleyen ve üretilen ${b.aktif} video iptal edilsin mi? Bitmiş videolar kalır.`)}>Tümünü iptal et</button>}
        {(b.durumlar.hata ?? 0) > 0 && <button className="btn" onClick={() => act("hatalilari-tekrar")}>Hatalıları tekrar dene</button>}
        {b.hazir_olan > 0 && <Link className="btn" href="/onay-merkezi?tur=sarki">Onay Merkezi</Link>}
        {b.proje_id && <Link className="btn" href={`/sarki-videolari/${b.proje_id}`}>Projeye git</Link>}
      </div>
      {open && detail.data?.uretimler?.map((it) => <ItemLine key={it.id} it={it} onChange={() => { onChange(); detail.refresh(); }} />)}
    </div>
  );
}

export default function ProductionCenter() {
  const res = usePoll(useCallback(() => api<ListRes>("/uretim-partileri"), []), 4000);
  const q = res.data?.kuyruk;
  return (
    <>
      <h1>Üretim Merkezi</h1>
      <p className="sub">Başlattığınız tüm video üretimleri. Üretim sunucuda sürer: sayfayı kapatsanız, telefon kapansa ya da sunucu yeniden başlasa da kaldığı yerden devam eder. Hazır olan videolar kalite kontrolden geçip Onay Merkezi&apos;ne düşer.</p>
      {q && (
        <div className="card small">
          {q.uretiliyor + q.sirada === 0 ? <span className="muted">Şu an üretilen video yok.</span> : <>
            <strong>{q.uretiliyor}</strong> video üretiliyor, <strong>{q.sirada}</strong> video sırada.
            {q.su_an && <span className="muted"> Şu an #{q.su_an.uretim_id}: {q.su_an.mesaj} (%{Math.round(q.su_an.ilerleme)})</span>}
          </>}
          {q.bekleyen_baska_is > 0 && <div className="muted">Ayrıca {q.bekleyen_baska_is} başka iş (ör. şarkı analizi, fikir üretimi) sırada; videolarla aynı sırayı paylaşır.</div>}
        </div>
      )}
      {res.error && <div className="err">{res.error}</div>}
      {res.data && !res.data.partiler.length && <p className="muted">Henüz üretim yok. <Link href="/sarki-videolari">Şarkı Videoları</Link> sayfasından başlatabilirsiniz.</p>}
      {res.data?.partiler.map((b) => <BatchCard key={b.id} b={b} onChange={res.refresh} />)}
    </>
  );
}
