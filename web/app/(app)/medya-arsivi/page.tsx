"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import DriveCard from "@/components/DriveCard";
import UploadBox from "@/components/UploadBox";
import { api, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

type Media = {
  id: number; dosya_adi: string; durum: string; sure: number | null; yon: string | null; sehir: string | null;
  tarih_konser: string | null; sarki: string | null; kucuk_resim: boolean; yukleyen: string | null;
  kaynak: string; drive_yolu: string | null;
};
type Song = { id: number; baslik: string };

const STATUS: Record<string, string> = { listede: "Drive'da", hazirlaniyor: "Hazırlanıyor", hazir: "Hazır", hata: "Hata", kopya: "Kopya", kullanildi: "Kullanıldı" };

export default function MediaArchive() {
  const [q, setQ] = useState("");
  const [yon, setYon] = useState("");
  const [song, setSong] = useState("");
  const [durum, setDurum] = useState("");
  const [msg, setMsg] = useState("");
  const params = new URLSearchParams({ ...(q && { q }), ...(yon && { yon }), ...(song && { sarki_id: song }), ...(durum && { durum }), adet: "120" });
  const media = usePoll(useCallback(() => api<{ toplam: number; ogeler: Media[] }>(`/medya?${params}`), [params.toString()]), 4000);
  const songs = usePoll(useCallback(() => api<Song[]>("/sarkilar"), []), 30000);

  return (
    <>
      <h1>Medya Arşivi</h1>
      <p className="sub">Konser videoları Google Drive'dan okunur ya da doğrudan yüklenir. Orijinallere dokunulmaz; analiz ve önizleme için hafif kopya oluşturulur.</p>

      <DriveCard onChange={media.refresh} />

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
          <select className="input" style={{ flex: "0 1 180px" }} value={durum} onChange={(e) => setDurum(e.target.value)}>
            <option value="">Tüm durumlar</option><option value="listede">Drive'da (hazırlanmadı)</option>
            <option value="hazirlaniyor">Hazırlanıyor</option><option value="hazir">Hazır</option><option value="hata">Hata</option><option value="kullanildi">Kullanıldı</option>
          </select>
        </div>
        {(() => {
          const waiting = media.data?.ogeler.filter((m) => m.durum === "listede") ?? [];
          return waiting.length > 0 && (
            <div className="row" style={{ marginBottom: 10 }}>
              <button className="btn primary" onClick={async () => {
                if (!confirm(`Görünen ${waiting.length} video Drive'dan okunup hazırlansın mı? (Ücretsiz; yalnızca sunucuda işlem süresi.)`)) return;
                try { const r = await api<{ kuyruga_alinan: number }>("/medya/hazirla", { method: "POST", json: { idler: waiting.map((m) => m.id) } });
                  setMsg(`${r.kuyruga_alinan} video hazırlama sırasına alındı`); media.refresh(); } catch (e) { setMsg((e as Error).message); }
              }}>Görünen {waiting.length} videoyu hazırla</button>
              <span className="muted small">İpucu: arama kutusuna klasör ya da dosya adı yazarak seçimi daraltın.</span>
            </div>
          );
        })()}
        {msg && <div className="small" style={{ marginBottom: 8 }}>{msg}</div>}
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
              <div className="muted small" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{[m.sehir, m.tarih_konser].filter(Boolean).join(" · ") || m.drive_yolu || "—"}</div>
            </Link>
          ))}
        </div>
      </div>
    </>
  );
}
