"use client";

import { useCallback, useState } from "react";
import { api } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

type Fmt = { id: number; ad: string; aciklama: string; kanca: string; gorsel: string; neden: string; baglanti: string | null;
             not: string | null; kaynak: string; durum: string; aktif: boolean };
const SRC: Record<string, string> = { hazir: "Başlangıç listesi", kullanici: "Siz eklediniz", claude: "Yapay zekâ çıkardı", yz: "Yapay zekâ çıkardı" };

function FormatCard({ f, onChange }: { f: Fmt; onChange: () => void }) {
  const [edit, setEdit] = useState(false);
  const [d, setD] = useState({ ad: f.ad, kanca: f.kanca, gorsel: f.gorsel, neden: f.neden });
  const save = async () => { await api(`/viral-formatlar/${f.id}`, { method: "PATCH", json: d }); setEdit(false); onChange(); };
  const toggle = async () => { await api(`/viral-formatlar/${f.id}`, { method: "PATCH", json: { aktif: !f.aktif } }); onChange(); };
  const del = async () => { if (confirm(`"${f.ad}" silinsin mi?`)) { await api(`/viral-formatlar/${f.id}`, { method: "DELETE" }); onChange(); } };
  if (f.durum === "hazirlaniyor") return <div className="card small muted">Yapay zekâ formatı çıkarıyor… ({f.baglanti ?? "not"})</div>;
  return (
    <div className="card" style={{ padding: 12, opacity: f.aktif ? 1 : 0.55 }}>
      {edit ? (
        <>
          {(["ad", "kanca", "gorsel", "neden"] as const).map((k) => (
            <div className="field" key={k}><label>{{ ad: "Ad", kanca: "Kanca", gorsel: "Görüntü dili", neden: "Neden tutuyor" }[k]}</label>
              <input className="input" value={d[k]} onChange={(e) => setD({ ...d, [k]: e.target.value })} /></div>
          ))}
          <div className="row"><button className="btn primary" onClick={save}>Kaydet</button><button className="btn" onClick={() => setEdit(false)}>Vazgeç</button></div>
        </>
      ) : (
        <>
          <strong>{f.ad}</strong> <span className="muted small">· {SRC[f.kaynak] ?? f.kaynak}{f.aktif ? "" : " · kullanılmıyor"}</span>
          {f.durum === "hata" && <div className="err small">Yapay zekâ formatı çıkaramadı. Notu düzenleyip yeniden ekleyin.</div>}
          {f.kanca && <p className="small" style={{ margin: "6px 0" }}><strong>Kanca:</strong> {f.kanca}</p>}
          {f.gorsel && <p className="small" style={{ margin: "6px 0" }}><strong>Görüntü:</strong> {f.gorsel}</p>}
          {f.neden && <p className="muted small" style={{ margin: "6px 0" }}>{f.neden}</p>}
          {f.baglanti && <p className="small"><a href={f.baglanti} target="_blank" rel="noreferrer">Örnek video</a></p>}
          <div className="row">
            <button className="btn" onClick={toggle}>{f.aktif ? "Fikirlerde kullanma" : "Fikirlerde kullan"}</button>
            <button className="btn" onClick={() => setEdit(true)}>Düzenle</button>
            <button className="btn danger" onClick={del}>Sil</button>
          </div>
        </>
      )}
    </div>
  );
}

export default function ViralRadar() {
  const res = usePoll(useCallback(() => api<Fmt[]>("/viral-formatlar"), []), 5000);
  const [link, setLink] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const add = async (claude: boolean) => {
    setErr(""); setBusy(true);
    try {
      await api("/viral-formatlar", { method: "POST", json: claude ? { claude: true, baglanti: link || null, not: note } : { ad: note.slice(0, 80) || "Yeni format", baglanti: link || null, not: note } });
      setLink(""); setNote(""); res.refresh();
    } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  return (
    <>
      <h1>Viral Radar</h1>
      <p className="sub">Tutan video formatlarının listesi. Yapay zekâ şarkı videosu fikri önerirken buradaki “kullanılan” formatları kendimize göre uyarlar; kimsenin videosu kopyalanmaz.</p>
      <div className="card">
        <h2>Viral bir video gördünüz mü?</h2>
        <p className="muted small">Bağlantıyı yapıştırın ve videoyu birkaç cümleyle anlatın: ilk saniyede ne oluyor, ekranda ne yazıyor, neden tuttuğunu düşünüyorsunuz. Yapay zekâ videoyu izleyemez, sizin anlatımınızdan formatı çıkarır (Ayarlar'da hangisi seçiliyse: sunucudaki ücretsiz model ya da Claude).</p>
        <input className="input" placeholder="Bağlantı (isteğe bağlı) — Instagram / TikTok" value={link} onChange={(e) => setLink(e.target.value)} />
        <textarea className="input" style={{ marginTop: 8, minHeight: 90 }} placeholder="Ör. Gece arabada yağmurlu cam, ekranda 'bunu dinlerken kimi düşündün?' yazıyor, şarkı nakarattan başlıyor. Yorumlarda herkes birini etiketlemiş."
          value={note} onChange={(e) => setNote(e.target.value)} />
        {err && <div className="err small">{err}</div>}
        <div className="row" style={{ marginTop: 8 }}>
          <button className="btn primary" disabled={busy} onClick={() => add(true)}>Yapay zekâ formatı çıkarsın</button>
          <button className="btn" disabled={busy} onClick={() => add(false)}>Notu olduğu gibi format olarak kaydet</button>
        </div>
      </div>
      {res.error && <div className="err">{res.error}</div>}
      <h2 style={{ marginTop: 24 }}>Formatlar ({res.data?.filter((f) => f.aktif).length ?? 0} kullanılıyor)</h2>
      <div className="grid">{res.data?.map((f) => <FormatCard key={f.id} f={f} onChange={res.refresh} />)}</div>
    </>
  );
}
