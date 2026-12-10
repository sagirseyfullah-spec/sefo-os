"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate, fmtDur } from "@/lib/api";

type Detail = {
  id: number; dosya_adi: string; durum: string; sure: number | null; genislik: number | null; yukseklik: number | null;
  fps: number | null; yon: string | null; ses_var: boolean | null; boyut: number; sehir: string | null; mekan: string | null;
  tarih_konser: string | null; sarki_id: number | null; sarki_kaynak: string | null; not: string | null; yukleyen: string | null; drive_yolu: string | null;
  video_turu: string | null; video_turu_adi: string | null; video_turu_kaynak: string | null; video_turu_neden: string | null;
  onizleme: boolean; codec: string | null; tarih: string | null;
  is: { durum: string; ilerleme: number; mesaj: string | null; hata: string | null } | null;
};
type Song = { id: number; baslik: string };
const TYPES: [string, string][] = [["tek_sarki", "Tek şarkı performansı"], ["seyirci", "Seyirci etkileşimi"],
  ["inme", "Sahneden inme / seyircinin arasında"], ["uzun_kayit", "Uzun konser kaydı"], ["diger", "Diğer"]];

export default function MediaDetail() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<Detail | null>(null);
  const [songs, setSongs] = useState<Song[]>([]);
  const [form, setForm] = useState({ sehir: "", mekan: "", tarih_konser: "", sarki_id: "", not: "" });
  const [dirty, setDirty] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = useCallback(async (reset: boolean) => {
    try {
      const x = await api<Detail>(`/medya/${id}`);
      setD(x);
      if (reset) {
        setForm({ sehir: x.sehir ?? "", mekan: x.mekan ?? "", tarih_konser: x.tarih_konser ?? "", sarki_id: x.sarki_id ? String(x.sarki_id) : "", not: x.not ?? "" });
        setDirty(false);
      }
    } catch (e) { setErr((e as Error).message); }
  }, [id]);

  useEffect(() => { load(true); api<Song[]>("/sarkilar").then(setSongs).catch(() => {}); }, [load]);
  useEffect(() => {
    if (!d?.is || !["queued", "running"].includes(d.is.durum)) return;
    const t = setInterval(() => load(false), 2500);
    return () => clearInterval(t);
  }, [d?.is, load]);

  const set = (k: keyof typeof form, v: string) => { setForm({ ...form, [k]: v }); setDirty(true); };
  const save = async () => {
    try {
      await api(`/medya/${id}`, { method: "PUT", json: { sehir: form.sehir, mekan: form.mekan, tarih_konser: form.tarih_konser || null,
        sarki_id: form.sarki_id ? Number(form.sarki_id) : null, not: form.not } });
      setMsg("Kaydedildi"); await load(true);
    } catch (e) { setMsg((e as Error).message); }
    setTimeout(() => setMsg(""), 3000);
  };

  if (err) return <div className="card err">{err}</div>;
  if (!d) return <p className="muted">Yükleniyor…</p>;
  const busy = d.is && ["queued", "running"].includes(d.is.durum);

  return (
    <>
      <Link href="/medya-arsivi" className="muted small">← Medya Arşivi</Link>
      <h1 style={{ marginTop: 8, wordBreak: "break-word" }}>{d.dosya_adi}</h1>
      <p className="sub">
        {fmtDur(d.sure)} · {d.genislik}×{d.yukseklik} · {d.yon} · {d.fps ? `${Math.round(d.fps)} fps` : ""} · {d.ses_var ? "sesli" : "sessiz"} ·
        {" "}{(d.boyut / 1e6).toFixed(0)} MB{d.yukleyen ? ` · ${d.yukleyen}` : ""} · {fmtDate(d.tarih)}
      </p>
      {msg && <div className="card small">{msg}</div>}

      {busy && (
        <div className="card"><strong>Hazırlanıyor</strong><div className="muted small">{d.is?.mesaj ?? "Sırada"}</div>
          <div className="bar"><div style={{ width: `${d.is?.ilerleme ?? 0}%` }} /></div></div>
      )}
      {d.durum === "listede" && (
        <div className="card"><strong>Drive'da — henüz hazırlanmadı</strong>
          <div className="muted small">Bu video Google Drive'da duruyor{d.drive_yolu ? ` (${d.drive_yolu})` : ""}. Hazırlayınca sunucu videoyu geçici olarak okur, önizleme için hafif kopyasını alır. Drive'daki dosyaya dokunulmaz.</div>
          <button className="btn primary" style={{ marginTop: 8 }} onClick={async () => { await api(`/medya/${id}/yeniden-hazirla`, { method: "POST" }); load(false); }}>Hazırla</button></div>
      )}
      {d.durum === "kullanildi" && (
        <div className="card"><strong>Kullanıldı — kesitleri çıkarıldı</strong>
          <div className="muted small">Bu videonun kesitleri çıkarıldı; sunucudaki hafif kopyası yer açmak için silindi. Orijinali Drive'da{d.drive_yolu ? ` (${d.drive_yolu})` : ""} duruyor. Yeniden kesmek isterseniz önce hazırlayın.</div>
          <button className="btn" style={{ marginTop: 8 }} onClick={async () => { await api(`/medya/${id}/yeniden-hazirla`, { method: "POST" }); load(false); }}>Drive'dan yeniden hazırla</button></div>
      )}
      {d.durum === "hazir" && (
        <div className="card row" style={{ justifyContent: "space-between" }}>
          <span className="small">Bu videodan kısa kesitler <a href="/onay-merkezi" style={{ textDecoration: "underline" }}>Onay Merkezi</a>'nde.</span>
          <button className="btn" onClick={async () => { try { await api(`/medya/${id}/kesit-cikar`, { method: "POST" }); alert("Kesitler yeniden çıkarılıyor; onay/red verdikleriniz korunur."); } catch (e) { alert((e as Error).message); } }}>Kesitleri yeniden çıkar</button>
        </div>
      )}
      {d.durum === "hazir" && (
        <div className="card">
          <div className="field"><label>Video türü (kesit sayısı ve süresi buna göre belirlenir)</label>
            <select className="input" value={d.video_turu_kaynak === "elle" ? d.video_turu ?? "" : "otomatik"}
              onChange={async (e) => { try { await api(`/medya/${id}`, { method: "PUT", json: { video_turu: e.target.value } }); await load(false);
                setMsg("Video türü kaydedildi. Kesitleri yeniden çıkarınca uygulanır."); setTimeout(() => setMsg(""), 4000); } catch (x) { setMsg((x as Error).message); } }}>
              <option value="otomatik">Otomatik{d.video_turu_kaynak !== "elle" && d.video_turu_adi ? ` (tahmin: ${d.video_turu_adi})` : ""}</option>
              {TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select></div>
          {d.video_turu_kaynak === "oto" && d.video_turu_neden && <div className="muted small">Tahmin nedeni: {d.video_turu_neden}</div>}
          {!d.video_turu && <div className="muted small">Tür, kesitler çıkarılırken otomatik tahmin edilir.</div>}
        </div>
      )}
      {d.durum === "kopya" && <div className="card small muted">{d.not ?? "Bu video arşivde zaten var."}</div>}
      {d.durum === "hata" && (
        <div className="card"><strong style={{ color: "var(--err)" }}>Hazırlama başarısız</strong>{d.is?.hata && <div className="err">{d.is.hata.split("\n")[0]}</div>}
          <button className="btn" style={{ marginTop: 8 }} onClick={async () => { await api(`/medya/${id}/yeniden-hazirla`, { method: "POST" }); load(false); }}>Tekrar dene</button></div>
      )}

      {d.onizleme && (
        <div className="card" style={{ display: "flex", justifyContent: "center", padding: 12 }}>
          <video src={`/api/medya/${id}/onizleme`} controls playsInline preload="metadata" poster={`/api/medya/${id}/kucuk-resim`}
            style={{ maxHeight: "70vh", maxWidth: "100%", borderRadius: 10, background: "#000" }} />
        </div>
      )}
      <p className="muted small">Önizleme hafif kopyadır; videolar üretilirken orijinal kalite kullanılır.</p>

      <div className="card">
        <h2>Konser bilgisi</h2>
        <div className="field"><label>Şarkı</label>
          <select className="input" value={form.sarki_id} onChange={(e) => set("sarki_id", e.target.value)}>
            <option value="">— Seçilmedi —</option>
            {songs.map((s) => <option key={s.id} value={s.id}>{s.baslik}</option>)}
          </select></div>
        <div className="field"><label>Şehir</label><input className="input" value={form.sehir} onChange={(e) => set("sehir", e.target.value)} /></div>
        <div className="field"><label>Mekân</label><input className="input" value={form.mekan} onChange={(e) => set("mekan", e.target.value)} /></div>
        <div className="field"><label>Konser tarihi</label><input className="input" type="date" value={form.tarih_konser} onChange={(e) => set("tarih_konser", e.target.value)} /></div>
        <div className="field"><label>Not</label><input className="input" value={form.not} placeholder="ör. pirotekni, seyirci söylüyor" onChange={(e) => set("not", e.target.value)} /></div>
        <button className="btn primary" style={{ marginTop: 12 }} disabled={!dirty} onClick={save}>Kaydet</button>
        <p className="muted small" style={{ marginBottom: 0 }}>Şarkı tanıma ve an analizi bir sonraki adımda otomatik yapılacak; şimdilik elle seçebilirsiniz.</p>
      </div>
    </>
  );
}
