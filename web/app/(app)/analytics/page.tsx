"use client";

import Link from "next/link";
import { useCallback } from "react";
import { api } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

type Row = { deger: string; toplam: number; onay: number; red: number; elenen: number; onay_orani: number | null };
type Stats = {
  durumlar: Record<string, number>; uretilen: number; karar_verilen: number; onay_orani: number | null; elenme_orani: number | null;
  ortalama_uretim_saniye: number | null; toplam_maliyet_usd: number; kullanilabilir_video_basina_usd: number | null;
  kirilimlar: Record<string, Row[]>; red_nedenleri: { neden: string; adet: number }[]; elenme_nedenleri: { kod: string; adet: number }[];
};

const DIM_TITLES: [string, string][] = [
  ["fikir", "Fikirler"], ["renk", "Renk havası"], ["stil", "Söz stili"], ["efekt", "Efekt"], ["hareket", "Kamera hareketi"],
  ["gecis", "Görüntü değişimi"], ["icerik_turu", "Video türü"], ["arac", "Üretim aracı"], ["sarki", "Şarkı"],
];
const QC_TR: Record<string, string> = {
  cozunurluk: "Yanlış çözünürlük", sure: "Yanlış süre", ses_yok: "Ses yok", siyah_kare: "Siyah ekran", donuk_goruntu: "Donuk görüntü",
  ses_eslesmedi: "Ses şarkıyla eşleşmedi", ses_kaymasi: "Ses kayması", dusuk_kaynak: "Düşük çözünürlüklü görüntü",
  eksik_harf: "Yazı tipinde eksik harf", yazi_tasiyor: "Yazı güvenli alandan taşıyor", cok_benzer: "Başka videoya çok benziyor",
  ayni_plan: "Aynı plan ve görüntüler",
};
const pct = (x: number | null) => (x === null ? "—" : `%${Math.round(x * 100)}`);

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="card" style={{ flex: "1 1 140px", margin: 0 }}>
      <div className="muted small">{label}</div>
      <div style={{ fontSize: 26, fontWeight: 600 }}>{value}</div>
      {note && <div className="muted small">{note}</div>}
    </div>
  );
}

/** Tek seri yatay çubuk: onay oranı. Değer yazıyla da yanında (renk tek başına bilgi taşımaz). */
function RateBars({ rows }: { rows: Row[] }) {
  const decided = rows.filter((r) => r.onay + r.red > 0);
  const waiting = rows.filter((r) => r.onay + r.red === 0);
  return (
    <div>
      {decided.map((r) => (
        <div key={r.deger} title={`${r.deger}: ${r.onay} onay, ${r.red} red, ${r.elenen} elenen, toplam ${r.toplam}`}
          style={{ display: "grid", gridTemplateColumns: "minmax(90px, 38%) 1fr 92px", gap: 8, alignItems: "center", padding: "5px 0" }}>
          <span className="small" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.deger}</span>
          <div style={{ height: 10, background: "var(--surface-2)", borderRadius: 4 }}>
            <div style={{ height: "100%", width: `${Math.max(2, (r.onay_orani ?? 0) * 100)}%`, background: "var(--silver)", borderRadius: 4 }} />
          </div>
          <span className="small">{pct(r.onay_orani)} <span className="muted">({r.onay}/{r.onay + r.red})</span></span>
        </div>
      ))}
      {waiting.length > 0 && <div className="muted small" style={{ marginTop: 4 }}>Henüz karar verilmeyen: {waiting.map((r) => `${r.deger} (${r.toplam})`).join(", ")}</div>}
    </div>
  );
}

export default function StatsPage() {
  const res = usePoll(useCallback(() => api<Stats>("/istatistik/uretim"), []), 30000);
  const st = res.data;
  return (
    <>
      <h1>İstatistik</h1>
      <p className="sub">Üretim ve onay verileriniz. Yalnızca gerçek kayıtlardan hesaplanır. Yayın performansı (izlenme, beğeni) hesaplar bağlandığında eklenecek.</p>
      {res.error && <div className="err">{res.error}</div>}
      {st && st.uretilen === 0 && <p className="muted">Henüz üretilmiş video yok. <Link href="/sarki-videolari">Şarkı Videoları</Link>&apos;ndan başlayabilirsiniz.</p>}
      {st && st.uretilen > 0 && (
        <>
          <div className="row" style={{ gap: 10, marginBottom: 14, alignItems: "stretch" }}>
            <Tile label="Üretilen video" value={String(st.uretilen)} note={`${st.durumlar.hazir ?? 0} onay bekliyor`} />
            <Tile label="Onay oranı" value={pct(st.onay_orani)} note={`${st.durumlar.onaylandi ?? 0} onay / ${st.karar_verilen} karar`} />
            <Tile label="Kalite kontrolde elenen" value={pct(st.elenme_orani)} note={`${st.durumlar.elendi ?? 0} video`} />
            <Tile label="Ortalama üretim süresi" value={st.ortalama_uretim_saniye ? `${Math.round(st.ortalama_uretim_saniye)} sn` : "—"} />
            <Tile label="Toplam maliyet" value={`$${st.toplam_maliyet_usd.toFixed(2)}`}
              note={st.kullanilabilir_video_basina_usd !== null ? `onaylanan video başına $${st.kullanilabilir_video_basina_usd.toFixed(2)}` : undefined} />
          </div>
          <p className="muted small">Aşağıdaki çubuklar onay oranını gösterir (onaylanan ÷ karar verilen). Az sayıda kararla oranlar yanıltıcı olabilir; parantez içindeki sayılara bakın.</p>
          {DIM_TITLES.filter(([k]) => (st.kirilimlar[k] ?? []).length > 0).map(([k, title]) => (
            <div className="card" key={k}><h2>{title}</h2><RateBars rows={st.kirilimlar[k]} /></div>
          ))}
          <div className="card">
            <h2>Red nedenleri</h2>
            {st.red_nedenleri.length ? st.red_nedenleri.map((r) => <div key={r.neden} className="small">{r.neden}: <strong>{r.adet}</strong></div>)
              : <p className="muted small">Henüz nedeni seçilerek reddedilen video yok.</p>}
          </div>
          <div className="card">
            <h2>Kalite kontrolde elenme nedenleri</h2>
            {st.elenme_nedenleri.length ? st.elenme_nedenleri.map((r) => <div key={r.kod} className="small">{QC_TR[r.kod] ?? r.kod}: <strong>{r.adet}</strong></div>)
              : <p className="muted small">Kalite kontrolden kalan video olmadı.</p>}
          </div>
        </>
      )}
    </>
  );
}
