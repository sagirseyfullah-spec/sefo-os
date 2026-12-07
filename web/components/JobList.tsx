"use client";

import { api, fmtDate } from "@/lib/api";

export type Job = {
  id: number; tur: string; tur_adi: string; durum: string; ilerleme: number; mesaj: string | null;
  hata: string | null; deneme: number; azami_deneme: number; olusturan: string | null;
  olusturma: string | null; bitis: string | null;
};

const STATUS: Record<string, string> = {
  queued: "Sırada", running: "Çalışıyor", succeeded: "Tamamlandı", failed: "Başarısız", cancelled: "İptal",
};

export default function JobList({ jobs, onChange }: { jobs: Job[]; onChange: () => void }) {
  if (!jobs.length) return <p className="muted">Henüz iş yok.</p>;
  const act = async (id: number, what: "iptal" | "tekrar") => {
    try { await api(`/isler/${id}/${what}`, { method: "POST" }); } catch (e) { alert((e as Error).message); }
    onChange();
  };
  return (
    <div>
      {jobs.map((j) => (
        <div className="job" key={j.id}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <div className="row">
              <span className={`badge ${j.durum}`}>{STATUS[j.durum] ?? j.durum}</span>
              <strong>{j.tur_adi}</strong>
              <span className="muted small">#{j.id} · deneme {j.deneme}/{j.azami_deneme}{j.olusturan ? ` · ${j.olusturan}` : ""}</span>
            </div>
            <div className="row">
              {(j.durum === "queued" || j.durum === "running") && (
                <button className="btn danger" onClick={() => act(j.id, "iptal")}>İptal</button>
              )}
              {(j.durum === "failed" || j.durum === "cancelled") && (
                <button className="btn" onClick={() => act(j.id, "tekrar")}>Tekrar dene</button>
              )}
            </div>
          </div>
          {j.mesaj && <div className="muted small" style={{ marginTop: 4 }}>{j.mesaj}</div>}
          {j.durum === "running" && <div className="bar"><div style={{ width: `${j.ilerleme}%` }} /></div>}
          {j.hata && j.durum !== "succeeded" && <details><summary className="small muted">Hata ayrıntısı</summary><div className="err">{j.hata}</div></details>}
          <div className="muted small">Oluşturma: {fmtDate(j.olusturma)}{j.bitis ? ` · Bitiş: ${fmtDate(j.bitis)}` : ""}</div>
        </div>
      ))}
    </div>
  );
}
