"use client";

import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "@/lib/api";
import { usd, type RunwayBudget } from "@/lib/songVideo";

type Spend = { id: number; tarih: string | null; islem: string; usd: number; parti_id: number | null; uretim_id: number | null;
  sahne: number | null; durum: string | null; kredi: number | null; tahmini: boolean };
type Overview = { anahtar_var: boolean; acik: boolean; butce: RunwayBudget; harcamalar: Spend[];
  modeller: { id: string; ad: string }[] };
type Test = { kredi: number | null; kredi_usd: number; aylik_azami_kredi: number | null;
  modeller: { ad: string; durum: string; kredi: number | null; birim: string | null; kullanilan: boolean; neden: string | null }[] };

const DURUM_TR: Record<string, string> = { SUCCEEDED: "tamamlandı", FAILED: "başarısız", CANCELLED: "iptal" };

/** Ayarlar > Runway: bağlantı testi, kredi bakiyesi, fiyatlar, harcama geçmişi. Buradaki düğmeler ücretsizdir. */
export default function RunwayPanel({ onPricesChanged }: { onPricesChanged: () => void }) {
  const [o, setO] = useState<Overview | null>(null);
  const [test, setTest] = useState<Test | null>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => { api<Overview>("/runway").then(setO).catch((e) => setMsg((e as Error).message)); }, []);
  useEffect(load, [load]);
  const run = async (fn: () => Promise<void>) => { setBusy(true); setMsg(""); try { await fn(); } catch (e) { setMsg((e as Error).message); } setBusy(false); };
  if (!o) return null;
  const b = o.butce;
  return (
    <div className="card">
      <h2>Runway bağlantısı ve harcamalar</h2>
      <p className="small">
        Anahtar: {o.anahtar_var ? <strong>sunucuda kayıtlı</strong> : <span className="err">eklenmemiş</span>} ·
        Runway ile üretim: {o.acik ? <strong>açık</strong> : <strong>kapalı</strong>} (yukarıdaki &quot;Runway&quot; bölümünden)
      </p>
      {!o.anahtar_var && <p className="muted small">Anahtarı sunucuda <code>bash /opt/sefo-os/deploy/anahtar-ekle.sh</code> ile ekleyin (4. seçenek). Anahtar hiçbir zaman bu ekranda görünmez.</p>}
      <p className="small">
        Bugün {usd(b.bugun_usd)} / {usd(b.gunluk_limit_usd)} · Bu ay {usd(b.bu_ay_usd)} / {usd(b.aylik_limit_usd)} ·
        Süren üretimler için ayrılmış {usd(b.ayrilan_usd)} · Parti başına en fazla {usd(b.parti_limit_usd)}
      </p>
      <p className="muted small">Genel bütçe (Ayarlar &gt; Bütçe) de geçerlidir: bugün tüm ücretli işlerde {usd(b.genel_bugun_usd)} / {usd(b.genel_gunluk_limit_usd)}. Hangisi önce dolarsa Runway durur.</p>
      <div className="row">
        <button className="btn" disabled={busy || !o.anahtar_var} onClick={() => run(async () => { setTest(await api<Test>("/runway/baglanti-testi", { method: "POST" })); })}>Bağlantıyı test et ve bakiyeyi göster</button>
        <button className="btn" disabled={busy || !o.anahtar_var} onClick={() => run(async () => {
          const r = await api<{ degisen: Record<string, { eski: number; yeni: number }>; bulunamayan: string[] }>("/runway/fiyatlari-guncelle", { method: "POST" });
          const ch = Object.entries(r.degisen).map(([k, v]) => `${k}: ${v.eski} → ${v.yeni} kredi`);
          setMsg(ch.length ? `Fiyatlar güncellendi: ${ch.join(", ")}` : "Fiyatlar zaten güncel."); onPricesChanged();
        })}>Fiyatları Runway&apos;den güncelle</button>
      </div>
      <p className="muted small">Bu iki düğme Runway&apos;de video üretmez, para harcamaz.</p>
      {msg && <p className="small">{msg}</p>}
      {test && (
        <div className="small" style={{ marginTop: 8 }}>
          <div>✓ Bağlantı çalışıyor. Kalan kredi: <strong>{test.kredi ?? "?"}</strong> (≈ {usd(test.kredi_usd)}){test.aylik_azami_kredi ? ` · hesabın aylık sınırı ${test.aylik_azami_kredi} kredi` : ""}</div>
          <details><summary>Hesabın kullanabildiği modeller ve Runway&apos;in ilan ettiği fiyatlar</summary>
            {test.modeller.map((m) => (
              <div key={m.ad} className={m.kullanilan ? "" : "muted"}>{m.kullanilan ? "• " : ""}{m.ad} — {m.durum === "available" ? "kullanılabilir" : `kapalı (${m.neden ?? ""})`}
                {m.kredi !== null ? ` · ${m.kredi} kredi (${m.birim ?? ""})` : ""}</div>))}
          </details>
        </div>
      )}
      <h3 style={{ marginTop: 12 }}>Harcama geçmişi</h3>
      {!o.harcamalar.length && <p className="muted small">Henüz Runway harcaması yok.</p>}
      {o.harcamalar.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table className="small" style={{ borderCollapse: "collapse", width: "100%" }}>
            <thead><tr><th style={{ textAlign: "left" }}>Tarih</th><th>İşlem</th><th>Video</th><th>Sahne</th><th>Durum</th><th style={{ textAlign: "right" }}>Tutar</th></tr></thead>
            <tbody>{o.harcamalar.map((h) => (
              <tr key={h.id} style={{ borderTop: "1px solid var(--line)" }}>
                <td>{fmtDate(h.tarih)}</td><td>{h.islem}</td><td>{h.uretim_id ? `#${h.uretim_id}` : "—"}</td><td>{h.sahne ?? "—"}</td>
                <td>{DURUM_TR[h.durum ?? ""] ?? h.durum}{h.tahmini ? " (tahmini)" : ""}</td><td style={{ textAlign: "right" }}>{usd(h.usd)}</td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      <RunwayArchive />
    </div>
  );
}

type ArcItem = { id: string; tarih: string | null; istem: string | null; model: string | null; saniye: number | null; fikir: string | null };

function RunwayArchive() {
  const [a, setA] = useState<{ adet: number; toplam_mb: number; ogeler: ArcItem[] } | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => { if (open && !a) api<{ adet: number; toplam_mb: number; ogeler: ArcItem[] }>("/runway/arsiv").then(setA).catch(() => {}); }, [open, a]);
  return (
    <details style={{ marginTop: 12 }} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary style={{ cursor: "pointer" }}><strong>Ham görüntü arşivi</strong> <span className="muted small">— Runway&apos;den gelen yazısız, müziksiz videolar</span></summary>
      <p className="muted small">Bu görüntüler yeni videolarda “Runway arşivi” seçeneğiyle ücretsiz tekrar kullanılabilir. Videolar silinse de arşiv kalır.</p>
      {!a && open && <p className="muted small">Yükleniyor…</p>}
      {a && !a.adet && <p className="muted small">Arşiv henüz boş.</p>}
      {a && a.adet > 0 && <p className="small">{a.adet} görüntü · {a.toplam_mb} MB</p>}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(110px, 1fr))", gap: 8 }}>
        {a?.ogeler.map((x) => (
          <div key={x.id} className="small">
            <video src={`/api/runway/arsiv/${x.id}/video`} controls playsInline preload="none" loop muted
              style={{ width: "100%", aspectRatio: "9 / 16", background: "#000", borderRadius: 8, display: "block" }} />
            <div className="muted" title={x.istem ?? ""}>{x.fikir || "—"} · {x.saniye ?? "?"} sn · {fmtDate(x.tarih)}</div>
            <a className="muted" style={{ textDecoration: "underline" }} href={`/api/runway/arsiv/${x.id}/video?indir=true`}>İndir</a>
          </div>))}
      </div>
    </details>
  );
}
