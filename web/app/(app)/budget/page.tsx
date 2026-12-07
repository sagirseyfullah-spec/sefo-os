"use client";

import Link from "next/link";
import { useCallback } from "react";
import { api, fmtDate, fmtUsd } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

type Entry = { id: number; saglayici: string; islem: string; tutar_usd: number; is_id: number | null; tarih: string };
type Budget = {
  ozet: { bugun_usd: number; bu_ay_usd: number; gunluk_limit_usd: number; aylik_limit_usd: number; limit_dolunca_durdur: boolean };
  kayitlar: Entry[];
};

export default function BudgetPage() {
  const { data, error } = usePoll(useCallback(() => api<Budget>("/butce"), []), 10000);
  const o = data?.ozet;
  return (
    <>
      <h1>Budget</h1>
      <p className="sub">Yalnızca gerçekleşmiş harcamalar gösterilir. Limitler <Link href="/ayarlar" style={{ textDecoration: "underline" }}>Ayarlar</Link>’dan değişir.</p>
      {error && <div className="card err">{error}</div>}
      {o && (
        <div className="grid">
          <div className="stat"><div className="k">Bugün</div><div className="v">{fmtUsd(o.bugun_usd)}</div><div className="muted small">/ {fmtUsd(o.gunluk_limit_usd)}</div></div>
          <div className="stat"><div className="k">Bu ay</div><div className="v">{fmtUsd(o.bu_ay_usd)}</div><div className="muted small">/ {fmtUsd(o.aylik_limit_usd)}</div></div>
          <div className="stat"><div className="k">Limit dolunca</div><div className="v" style={{ fontSize: 16 }}>{o.limit_dolunca_durdur ? "Durdurur" : "Uyarır"}</div></div>
        </div>
      )}
      <div className="card">
        <h2>Harcama kayıtları</h2>
        {data && !data.kayitlar.length && <p className="muted">Henüz hiçbir ücretli işlem yapılmadı.</p>}
        {data && data.kayitlar.length > 0 && (
          <div style={{ overflowX: "auto" }}>
            <table>
              <thead><tr><th>Tarih</th><th>Sağlayıcı</th><th>İşlem</th><th>İş</th><th>Tutar</th></tr></thead>
              <tbody>
                {data.kayitlar.map((e) => (
                  <tr key={e.id}><td>{fmtDate(e.tarih)}</td><td>{e.saglayici}</td><td>{e.islem}</td><td>{e.is_id ? `#${e.is_id}` : "—"}</td><td>{fmtUsd(e.tutar_usd)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}
