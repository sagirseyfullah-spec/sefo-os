"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import UploadBox from "@/components/UploadBox";
import { api, fmtDate, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

type Song = {
  id: number; baslik: string; dosya_adi: string; durum: string; sure: number | null; bpm: number | null;
  ton: string | null; yayinlanmamis: boolean; yukleyen: string | null; tarih: string | null;
  soz?: { durum: "yok" | "senkron_yok" | "eski" | "kontrol" | "hazir"; yazi: string; kontrol: number[] };
};

const SOZ_RENK: Record<string, string> = { hazir: "var(--ok)", kontrol: "var(--warn)", senkron_yok: "var(--warn)", eski: "var(--warn)", yok: "var(--muted)" };

const STATUS: Record<string, string> = { hazirlaniyor: "Analiz ediliyor", hazir: "Hazır", hata: "Hata" };

export default function MusicLibrary() {
  const [q, setQ] = useState("");
  const songs = usePoll(useCallback(() => api<Song[]>(`/sarkilar${q ? `?q=${encodeURIComponent(q)}` : ""}`), [q]), 4000);
  return (
    <>
      <h1>Music Library</h1>
      <p className="sub">WAV masterlarını yükleyin; şarkı adı dosya adından alınır, tempo, ton ve bölümler otomatik çıkarılır.</p>

      <UploadBox kind="sarki" title="WAV yükle" accept=".wav,audio/wav,audio/x-wav" linkBase="/music-library"
        hint="Bağlantı koparsa yükleme kaldığı yerden devam eder. Orijinal dosya olduğu gibi saklanır." onUploaded={songs.refresh} />

      <div className="card">
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
          <h2 style={{ margin: 0 }}>Şarkılar {songs.data ? `(${songs.data.length})` : ""}</h2>
          <input className="input" style={{ maxWidth: 220 }} placeholder="Ara…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        {songs.error && <div className="err">{songs.error}</div>}
        {songs.data && !songs.data.length && <p className="muted">Henüz şarkı yok.</p>}
        {songs.data?.map((s) => (
          <Link key={s.id} href={`/music-library/${s.id}`} className="job" style={{ display: "block" }}>
            <div className="row" style={{ justifyContent: "space-between" }}>
              <strong>{s.baslik}</strong>
              <span className={`badge ${s.durum === "hazir" ? "succeeded" : s.durum === "hata" ? "failed" : "running"}`}>{STATUS[s.durum] ?? s.durum}</span>
            </div>
            <div className="muted small">
              {fmtDur(s.sure)} · {s.bpm ? `${Math.round(s.bpm)} BPM` : "BPM —"} · {s.ton ?? "ton —"}
              {s.yayinlanmamis ? " · yayınlanmamış" : ""}{s.yukleyen ? ` · ${s.yukleyen}` : ""} · {fmtDate(s.tarih)}
            </div>
            {s.soz && (
              <div className="small" style={{ color: SOZ_RENK[s.soz.durum] ?? "var(--muted)" }}>
                {s.soz.durum === "hazir" ? "● " : s.soz.durum === "yok" ? "○ " : "◐ "}{s.soz.yazi}
              </div>)}
          </Link>
        ))}
      </div>
    </>
  );
}
