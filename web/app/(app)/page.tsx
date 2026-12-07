"use client";

import Link from "next/link";
import { useCallback } from "react";
import JobList, { Job } from "@/components/JobList";
import { api, fmtUsd } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

type Jobs = { isler: Job[]; sayilar: Record<string, number> };
type Budget = { ozet: { bugun_usd: number; bu_ay_usd: number; gunluk_limit_usd: number; aylik_limit_usd: number } };

export default function Overview() {
  const jobs = usePoll(useCallback(() => api<Jobs>("/isler?limit=20"), []));
  const budget = usePoll(useCallback(() => api<Budget>("/butce"), []), 10000);
  const n = jobs.data?.sayilar ?? {};
  const b = budget.data?.ozet;
  return (
    <>
      <h1>Genel Bakış</h1>
      <p className="sub">Gerçek üretim durumu, kuyruk ve harcamalar.</p>
      {(jobs.error || budget.error) && <div className="card err">{jobs.error || budget.error}</div>}
      <div className="grid">
        <div className="stat"><div className="k">Sırada</div><div className="v">{n.queued ?? 0}</div></div>
        <div className="stat"><div className="k">Çalışıyor</div><div className="v">{n.running ?? 0}</div></div>
        <div className="stat"><div className="k">Tamamlandı</div><div className="v">{n.succeeded ?? 0}</div></div>
        <div className="stat"><div className="k">Başarısız</div><div className="v">{n.failed ?? 0}</div></div>
        <Link href="/budget" className="stat">
          <div className="k">Bugünkü harcama</div>
          <div className="v">{b ? fmtUsd(b.bugun_usd) : "—"}</div>
          {b && <div className="muted small">limit {fmtUsd(b.gunluk_limit_usd)}</div>}
        </Link>
        <Link href="/budget" className="stat">
          <div className="k">Bu ay</div>
          <div className="v">{b ? fmtUsd(b.bu_ay_usd) : "—"}</div>
          {b && <div className="muted small">limit {fmtUsd(b.aylik_limit_usd)}</div>}
        </Link>
      </div>
      <div className="card">
        <h2>Son işler</h2>
        {jobs.data ? <JobList jobs={jobs.data.isler} onChange={jobs.refresh} /> : <p className="muted">Yükleniyor…</p>}
      </div>
    </>
  );
}
