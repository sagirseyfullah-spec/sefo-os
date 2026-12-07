"use client";

import Link from "next/link";
import { useCallback, useRef, useState } from "react";
import { api, fmtDate, fmtDur } from "@/lib/api";
import { uploadFile } from "@/lib/upload";
import { usePoll } from "@/lib/usePoll";

type Song = {
  id: number; baslik: string; dosya_adi: string; durum: string; sure: number | null; bpm: number | null;
  ton: string | null; yayinlanmamis: boolean; yukleyen: string | null; tarih: string | null;
};
type Item = { name: string; pct: number; note?: string; done?: string; error?: string; songId?: number };

const STATUS: Record<string, string> = { hazirlaniyor: "Analiz ediliyor", hazir: "Hazır", hata: "Hata" };

export default function MusicLibrary() {
  const [q, setQ] = useState("");
  const songs = usePoll(useCallback(() => api<Song[]>(`/sarkilar${q ? `?q=${encodeURIComponent(q)}` : ""}`), [q]), 4000);
  const [items, setItems] = useState<Item[]>([]);
  const input = useRef<HTMLInputElement>(null);

  const onFiles = async (files: FileList | null) => {
    if (!files) return;
    const list = Array.from(files);
    setItems((prev) => [...list.map((f) => ({ name: f.name, pct: 0 })), ...prev]);
    for (const f of list) {
      const update = (patch: Partial<Item>) => setItems((prev) => prev.map((it) => (it.name === f.name ? { ...it, ...patch } : it)));
      try {
        const r = await uploadFile(f, "sarki", (pct, note) => update({ pct, note }));
        update({ pct: 100, note: undefined, done: r.tekrar ? r.mesaj : `Yüklendi: ${r.baslik}. Analiz kuyruğa alındı.`, songId: r.hedef_id });
        songs.refresh();
      } catch (e) {
        update({ error: (e as Error).message, note: undefined });
      }
    }
    if (input.current) input.current.value = "";
  };

  return (
    <>
      <h1>Music Library</h1>
      <p className="sub">WAV masterlarını yükleyin; şarkı adı dosya adından alınır, tempo, ton ve bölümler otomatik çıkarılır.</p>

      <div className="card">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>WAV yükle</h2>
          <button className="btn primary" onClick={() => input.current?.click()}>Dosya seç</button>
        </div>
        <input ref={input} type="file" accept=".wav,audio/wav,audio/x-wav" multiple hidden onChange={(e) => onFiles(e.target.files)} />
        <p className="muted small" style={{ marginBottom: 0 }}>Bağlantı koparsa yükleme kaldığı yerden devam eder. Orijinal dosya olduğu gibi saklanır.</p>
        {items.map((it) => (
          <div className="job" key={it.name}>
            <div className="row" style={{ justifyContent: "space-between" }}>
              <span className="small">{it.name}</span>
              <span className="small muted">{Math.floor(it.pct)}%</span>
            </div>
            {!it.done && !it.error && <div className="bar"><div style={{ width: `${it.pct}%` }} /></div>}
            {it.note && <div className="small muted">{it.note}</div>}
            {it.done && <div className="small" style={{ color: "var(--ok)" }}>{it.done} {it.songId && <Link href={`/music-library/${it.songId}`} style={{ textDecoration: "underline" }}>Aç</Link>}</div>}
            {it.error && <div className="err">{it.error}</div>}
          </div>
        ))}
      </div>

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
          </Link>
        ))}
      </div>
    </>
  );
}
