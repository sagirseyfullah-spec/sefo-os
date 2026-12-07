"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import UploadBox from "@/components/UploadBox";
import { api, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

type Media = {
  id: number; dosya_adi: string; durum: string; sure: number | null; yon: string | null; sehir: string | null;
  tarih_konser: string | null; sarki: string | null; kucuk_resim: boolean; yukleyen: string | null;
};
type Song = { id: number; baslik: string };

const STATUS: Record<string, string> = { hazirlaniyor: "Hazırlanıyor", hazir: "Hazır", hata: "Hata" };

export default function MediaArchive() {
  const [q, setQ] = useState("");
  const [yon, setYon] = useState("");
  const [song, setSong] = useState("");
  const params = new URLSearchParams({ ...(q && { q }), ...(yon && { yon }), ...(song && { sarki_id: song }), adet: "120" });
  const media = usePoll(useCallback(() => api<{ toplam: number; ogeler: Media[] }>(`/medya?${params}`), [params.toString()]), 4000);
  const songs = usePoll(useCallback(() => api<Song[]>("/sarkilar"), []), 30000);

  return (
    <>
      <h1>Medya Arşivi</h1>
      <p className="sub">Konser videolarını yükleyin. Orijinaller olduğu gibi saklanır; analiz ve önizleme için hafif kopya oluşturulur.</p>

      <UploadBox kind="video" title="Video yükle" accept="video/*,.mp4,.mov,.m4v,.mkv" linkBase="/medya-arsivi"
        hint="Birden çok video seçebilirsiniz. Bağlantı koparsa yükleme kaldığı yerden devam eder." onUploaded={media.refresh} />

      <div className="card">
        <div className="row" style={{ marginBottom: 12 }}>
          <input className="input" style={{ flex: "1 1 180px" }} placeholder="Dosya adı, şehir, mekân, not…" value={q} onChange={(e) => setQ(e.target.value)} />
          <select className="input" style={{ flex: "0 1 140px" }} value={yon} onChange={(e) => setYon(e.target.value)}>
            <option value="">Tüm yönler</option><option value="dikey">Dikey</option><option value="yatay">Yatay</option><option value="kare">Kare</option>
          </select>
          <select className="input" style={{ flex: "0 1 180px" }} value={song} onChange={(e) => setSong(e.target.value)}>
            <option value="">Tüm şarkılar</option>
            {songs.data?.map((s) => <option key={s.id} value={s.id}>{s.baslik}</option>)}
          </select>
        </div>
        {media.error && <div className="err">{media.error}</div>}
        <div className="muted small" style={{ marginBottom: 8 }}>{media.data ? `${media.data.toplam} video` : "Yükleniyor…"}</div>
        {media.data && !media.data.ogeler.length && <p className="muted">Henüz video yok.</p>}
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(110px, 1fr))", gap: 10 }}>
          {media.data?.ogeler.map((m) => (
            <Link key={m.id} href={`/medya-arsivi/${m.id}`} style={{ display: "block" }}>
              <div style={{ aspectRatio: "9 / 16", background: "var(--surface-2)", borderRadius: 10, overflow: "hidden", position: "relative", border: "1px solid var(--line)" }}>
                {m.kucuk_resim
                  ? <img src={`/api/medya/${m.id}/kucuk-resim`} alt="" loading="lazy" style={{ width: "100%", height: "100%", objectFit: "cover" }} />
                  : <div className="muted small" style={{ padding: 8 }}>{STATUS[m.durum] ?? m.durum}…</div>}
                <span className="small" style={{ position: "absolute", right: 6, bottom: 6, background: "rgba(0,0,0,.65)", padding: "1px 6px", borderRadius: 6 }}>{fmtDur(m.sure)}</span>
                {m.durum === "hata" && <span className="badge failed" style={{ position: "absolute", left: 6, top: 6, background: "var(--bg)" }}>Hata</span>}
              </div>
              <div className="small" style={{ marginTop: 4, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{m.sarki ?? m.dosya_adi}</div>
              <div className="muted small" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{[m.sehir, m.tarih_konser].filter(Boolean).join(" · ") || "—"}</div>
            </Link>
          ))}
        </div>
      </div>
    </>
  );
}
