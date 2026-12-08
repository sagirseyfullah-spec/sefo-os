"use client";

import { useCallback, useState } from "react";
import { api, fmtDate } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

type Folder = { id: number; klasor_id: string; ad: string; son_tarama: string | null;
                sonuc: { yeni: number; mevcut: number; kopya: number; klasor: number; video_disi: number } | null };
type Status = { bagli: boolean; hesap_eposta: string | null; klasorler: Folder[]; sayilar: Record<string, number>;
                is: { durum: string; ilerleme: number; mesaj: string | null; hata: string | null;
                      sonuc: { yeni: number; kopya: number } | null } | null };

export default function DriveCard({ onChange }: { onChange?: () => void }) {
  const st = usePoll(useCallback(() => api<Status>("/drive"), []), 4000);
  const [link, setLink] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const d = st.data;

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setMsg("");
    try { await fn(); setMsg(ok); st.refresh(); onChange?.(); } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  };
  const uploadKey = (file: File) => run(async () => {
    const text = await file.text();
    await api("/drive/kimlik", { method: "PUT", json: { json_metin: text } });
  }, "Google anahtarı doğrulandı ve kaydedildi");

  const scanning = d?.is && ["queued", "running"].includes(d.is.durum);
  const total = d ? Object.values(d.sayilar).reduce((a, b) => a + b, 0) : 0;

  return (
    <details className="card" open={!!d && (!d.bagli || !d.klasorler.length)}>
      <summary style={{ cursor: "pointer" }}>
        <strong>Google Drive</strong>{" "}
        <span className="muted small">
          {!d ? "…" : !d.bagli ? "· bağlı değil" : `· ${d.klasorler.length} klasör izleniyor · ${total} video bulundu${d.sayilar.listede ? `, ${d.sayilar.listede} hazırlanmayı bekliyor` : ""}`}
        </span>
      </summary>
      <p className="muted small">Sistem Drive'a yalnızca <strong>okuma</strong> izniyle bağlanır: hiçbir dosyayı değiştiremez, silemez. Tarama yalnızca listeyi çıkarır; video ancak siz “Hazırla” deyince geçici olarak okunur ve hafif kopyası alınır.</p>
      {msg && <div className="small" style={{ margin: "8px 0" }}>{msg}</div>}

      {d && !d.bagli && (
        <div style={{ marginTop: 8 }}>
          <h2 style={{ fontSize: 16 }}>1. Google servis hesabı anahtarı</h2>
          <p className="small muted">Google Cloud'da oluşturduğunuz servis hesabının <strong>.json</strong> anahtar dosyasını seçin. Dosya yalnızca bu sunucuda saklanır, kimseye gösterilmez.</p>
          <input type="file" accept=".json,application/json" disabled={busy} onChange={(e) => e.target.files?.[0] && uploadKey(e.target.files[0])} />
        </div>
      )}

      {d?.bagli && (
        <>
          <div className="small" style={{ marginTop: 8 }}>
            Servis hesabı: <code style={{ userSelect: "all" }}>{d.hesap_eposta}</code>
            <div className="muted">Drive'da izlenecek klasörü bu e-posta adresiyle <strong>“Görüntüleyen”</strong> olarak paylaşın.</div>
          </div>
          <div className="row" style={{ marginTop: 12 }}>
            <input className="input" style={{ flex: "1 1 220px" }} placeholder="Drive klasör bağlantısı" value={link} onChange={(e) => setLink(e.target.value)} />
            <button className="btn primary" disabled={busy || !link.trim()}
              onClick={() => run(async () => { await api("/drive/klasorler", { method: "POST", json: { baglanti: link } }); setLink(""); }, "Klasör eklendi, tarama başladı")}>Klasör ekle</button>
          </div>
          {d.klasorler.map((f) => (
            <div key={f.id} className="row" style={{ justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid var(--line)" }}>
              <div>
                <div>{f.ad}</div>
                <div className="muted small">{f.son_tarama ? `Son tarama ${fmtDate(f.son_tarama)} · ${f.sonuc?.klasor ?? 0} klasör, ${f.sonuc?.yeni ?? 0} yeni video` : "Henüz taranmadı"}</div>
              </div>
              <button className="btn danger" disabled={busy} onClick={() => confirm(`“${f.ad}” izlenmesin mi? (Drive'daki dosyalara dokunulmaz.)`) &&
                run(() => api(`/drive/klasorler/${f.id}`, { method: "DELETE" }), "Klasör listeden çıkarıldı")}>Çıkar</button>
            </div>
          ))}
          {scanning && (
            <div style={{ marginTop: 8 }}>
              <div className="muted small">{d.is?.mesaj ?? "Tarama sırada"}</div>
              <div className="bar"><div style={{ width: `${d.is?.ilerleme ?? 0}%` }} /></div>
            </div>
          )}
          {d.is?.durum === "failed" && <div className="err small">Tarama başarısız: {d.is.hata}</div>}
          <div className="row" style={{ marginTop: 12 }}>
            <button className="btn" disabled={busy || !!scanning || !d.klasorler.length} onClick={() => run(() => api("/drive/tara", { method: "POST" }), "Tarama başladı")}>Şimdi tara</button>
            <button className="btn danger" disabled={busy} onClick={() => confirm("Drive bağlantısı kaldırılsın mı? Daha önce hazırlanan videolar arşivde kalır.") &&
              run(() => api("/drive/kimlik", { method: "DELETE" }), "Drive bağlantısı kaldırıldı")}>Bağlantıyı kaldır</button>
          </div>
        </>
      )}
    </details>
  );
}
