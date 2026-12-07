"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, fmtDur } from "@/lib/api";
import LyricsSync from "@/components/LyricsSync";

type Section = { tur: string; baslangic: number; bitis: number; enerji?: number | null; kaynak?: string };
type Detail = {
  id: number; baslik: string; dosya_adi: string; durum: string; sure: number | null; bpm: number | null; ton: string | null;
  yayinlanmamis: boolean; dis_servis_izni: boolean; yukleyen: string | null; ornekleme_hizi: number | null; kanal: number | null;
  boyut: number; duzeltilenler: string[]; bolumler: Section[]; sozler: string; ses_var: boolean;
  analiz: { ton_tr?: string; ton_guveni?: number; bpm_tahmini?: number; ton_tahmini?: string; enerji_egrisi?: number[];
            kisa_video_onerileri?: { baslangic: number; bitis: number; neden: string }[]; uyarilar?: string[] };
  is: { id: number; durum: string; ilerleme: number; mesaj: string | null; hata: string | null } | null;
};

const KINDS: Record<string, string> = { giris: "Giriş", kita: "Kıta", nakarat: "Nakarat", kopru: "Köprü", cikis: "Çıkış", bolum: "Bölüm" };
const KIND_COLOR: Record<string, string> = { giris: "#3a3a40", kita: "#5c5c66", nakarat: "#d6d6dc", kopru: "#8d8d94", cikis: "#3a3a40", bolum: "#4a4a52" };

function Timeline({ d, sections, onSeek, pos }: { d: Detail; sections: Section[]; onSeek: (t: number) => void; pos: number }) {
  const dur = d.sure || 1;
  const curve = d.analiz.enerji_egrisi ?? [];
  const w = 1000, h = 70;
  const pts = curve.map((v, i) => `${(i / Math.max(1, curve.length - 1)) * w},${h - v * (h - 6)}`).join(" ");
  return (
    <div style={{ position: "relative", cursor: "pointer" }}
      onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); onSeek(((e.clientX - r.left) / r.width) * dur); }}>
      <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" style={{ width: "100%", height: 70, display: "block" }} aria-label="Enerji eğrisi">
        {pts && <polyline points={pts} fill="none" stroke="#8d8d94" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />}
        <line x1={(pos / dur) * w} x2={(pos / dur) * w} y1={0} y2={h} stroke="#ececee" strokeWidth="1" vectorEffect="non-scaling-stroke" />
      </svg>
      <div style={{ display: "flex", height: 22, borderRadius: 6, overflow: "hidden", marginTop: 4, background: "var(--surface-2)" }}>
        {sections.map((s, i) => {
          const left = (s.baslangic / dur) * 100, width = ((s.bitis - s.baslangic) / dur) * 100;
          return (
            <div key={i} title={`${KINDS[s.tur] ?? s.tur} ${fmtDur(s.baslangic)}–${fmtDur(s.bitis)}`}
              style={{ position: "absolute", left: `${left}%`, width: `${width}%`, height: 22, bottom: 0, background: KIND_COLOR[s.tur] ?? "#444",
                       borderRight: "1px solid var(--bg)", color: s.tur === "nakarat" ? "#0a0a0b" : "var(--text)", fontSize: 10, padding: "3px 4px", overflow: "hidden", whiteSpace: "nowrap" }}>
              {KINDS[s.tur] ?? s.tur}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function SongPage() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<Detail | null>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [form, setForm] = useState({ baslik: "", bpm: "", ton: "" });
  const [sections, setSections] = useState<Section[]>([]);
  const [lyrics, setLyrics] = useState("");
  const [dirty, setDirty] = useState({ meta: false, sections: false, lyrics: false });
  const [pos, setPos] = useState(0);
  const audio = useRef<HTMLAudioElement>(null);

  const load = useCallback(async (resetForms: boolean) => {
    try {
      const x = await api<Detail>(`/sarkilar/${id}`);
      setD(x);
      if (resetForms) {
        setForm({ baslik: x.baslik, bpm: x.bpm ? String(x.bpm) : "", ton: x.ton ?? "" });
        setSections(x.bolumler);
        setLyrics(x.sozler);
        setDirty({ meta: false, sections: false, lyrics: false });
      }
    } catch (e) { setErr((e as Error).message); }
  }, [id]);

  useEffect(() => { load(true); }, [load]);
  // Analiz sürerken durumu yenile; bitince formları güncelle.
  useEffect(() => {
    if (!d?.is || !["queued", "running"].includes(d.is.durum)) return;
    const t = setInterval(async () => {
      const x = await api<Detail>(`/sarkilar/${id}`);
      if (x.is && !["queued", "running"].includes(x.is.durum)) load(true); else setD(x);
    }, 2500);
    return () => clearInterval(t);
  }, [d?.is, id, load]);

  const flash = (m: string) => { setMsg(m); setTimeout(() => setMsg(""), 3000); };
  const run = async (fn: () => Promise<unknown>, ok: string, reload = true) => {
    try { await fn(); flash(ok); if (reload) await load(true); } catch (e) { flash((e as Error).message); }
  };
  const seek = (t: number) => { if (audio.current) { audio.current.currentTime = t; audio.current.play().catch(() => {}); } };

  if (err) return <div className="card err">{err}</div>;
  if (!d) return <p className="muted">Yükleniyor…</p>;
  const busy = d.is && ["queued", "running"].includes(d.is.durum);
  const a = d.analiz;

  return (
    <>
      <Link href="/music-library" className="muted small">← Music Library</Link>
      <h1 style={{ marginTop: 8 }}>{d.baslik}</h1>
      <p className="sub">{d.dosya_adi} · {fmtDur(d.sure)} · {d.ornekleme_hizi ? `${d.ornekleme_hizi / 1000} kHz` : ""} {d.kanal === 2 ? "stereo" : d.kanal === 1 ? "mono" : ""}{d.yukleyen ? ` · yükleyen: ${d.yukleyen}` : ""}</p>
      {msg && <div className="card small">{msg}</div>}

      {busy && (
        <div className="card">
          <strong>Analiz sürüyor</strong>
          <div className="muted small">{d.is?.mesaj ?? "Sırada"}</div>
          <div className="bar"><div style={{ width: `${d.is?.ilerleme ?? 0}%` }} /></div>
        </div>
      )}
      {d.durum === "hata" && d.is?.hata && (
        <div className="card"><strong style={{ color: "var(--err)" }}>Analiz başarısız</strong><div className="err">{d.is.hata.split("\n")[0]}</div>
          <button className="btn" style={{ marginTop: 8 }} onClick={() => run(() => api(`/sarkilar/${id}/yeniden-analiz`, { method: "POST" }), "Yeniden analiz kuyruğa alındı")}>Tekrar dene</button></div>
      )}

      {d.ses_var && (
        <div className="card">
          <audio ref={audio} src={`/api/sarkilar/${id}/ses`} controls preload="metadata" style={{ width: "100%" }}
            onTimeUpdate={(e) => setPos(e.currentTarget.currentTime)} />
          <div style={{ marginTop: 12 }}><Timeline d={d} sections={sections} onSeek={seek} pos={pos} /></div>
          <p className="muted small" style={{ marginBottom: 0 }}>Grafik: enerji. Şeritler: bölümler. Dokunduğunuz yerden çalar.</p>
        </div>
      )}

      {(a.uyarilar?.length ?? 0) > 0 && <div className="card small" style={{ color: "var(--warn)" }}>{a.uyarilar!.join(" ")}</div>}

      <div className="card">
        <h2>Bilgiler</h2>
        <div className="field"><label>Şarkı adı</label>
          <input className="input" value={form.baslik} onChange={(e) => { setForm({ ...form, baslik: e.target.value }); setDirty({ ...dirty, meta: true }); }} /></div>
        <div className="field"><div><label>Tempo (BPM)</label><div className="key">{a.bpm_tahmini ? `tahmin: ${a.bpm_tahmini}` : ""}{d.duzeltilenler.includes("bpm") ? " · elle düzeltildi" : ""}</div></div>
          <input className="input" type="number" step="0.1" value={form.bpm} onChange={(e) => { setForm({ ...form, bpm: e.target.value }); setDirty({ ...dirty, meta: true }); }} /></div>
        <div className="field"><div><label>Ton</label><div className="key">{a.ton_tahmini ? `tahmin: ${a.ton_tahmini} (${a.ton_tr}), güven %${Math.round((a.ton_guveni ?? 0) * 100)}` : ""}{d.duzeltilenler.includes("musical_key") ? " · elle düzeltildi" : ""}</div></div>
          <input className="input" value={form.ton} onChange={(e) => { setForm({ ...form, ton: e.target.value }); setDirty({ ...dirty, meta: true }); }} /></div>
        <div className="field"><div><label>Yayınlanmamış şarkı</label><div className="key">Açıkken şarkı hiçbir dış servise gönderilmez ve yayınlanamaz</div></div>
          <select className="input" value={String(d.yayinlanmamis)} onChange={(e) => run(() => api(`/sarkilar/${id}`, { method: "PUT", json: { yayinlanmamis: e.target.value === "true" } }), "Kaydedildi")}>
            <option value="false">Hayır</option><option value="true">Evet</option></select></div>
        <div className="row" style={{ marginTop: 12 }}>
          <button className="btn primary" disabled={!dirty.meta} onClick={() => run(() => api(`/sarkilar/${id}`, { method: "PUT", json: {
            baslik: form.baslik, ...(form.bpm ? { bpm: Number(form.bpm) } : {}), ...(form.ton ? { ton: form.ton } : {}) } }), "Bilgiler kaydedildi")}>Kaydet</button>
          <button className="btn" disabled={!!busy} onClick={() => run(() => api(`/sarkilar/${id}/yeniden-analiz`, { method: "POST" }), "Yeniden analiz kuyruğa alındı")}>Yeniden analiz et</button>
        </div>
      </div>

      <div className="card">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>Bölümler</h2>
          <span className="muted small">{d.duzeltilenler.includes("bolumler") ? "Elle düzeltildi" : "Yapay zekâ tahmini — kontrol edin"}</span>
        </div>
        <div style={{ overflowX: "auto", marginTop: 8 }}>
          <table>
            <thead><tr><th>Tür</th><th>Başlangıç (sn)</th><th>Bitiş (sn)</th><th></th></tr></thead>
            <tbody>
              {sections.map((s, i) => (
                <tr key={i}>
                  <td><select className="input" value={s.tur} onChange={(e) => { const x = [...sections]; x[i] = { ...s, tur: e.target.value }; setSections(x); setDirty({ ...dirty, sections: true }); }}>
                    {Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></td>
                  {(["baslangic", "bitis"] as const).map((f) => (
                    <td key={f}><input className="input" type="number" step="0.1" style={{ minWidth: 80 }} value={s[f]}
                      onChange={(e) => { const x = [...sections]; x[i] = { ...s, [f]: Number(e.target.value) }; setSections(x); setDirty({ ...dirty, sections: true }); }} /></td>
                  ))}
                  <td className="row" style={{ flexWrap: "nowrap" }}>
                    <button className="btn" title="Buradan çal" onClick={() => seek(s.baslangic)}>▶</button>
                    <button className="btn danger" title="Sil" onClick={() => { setSections(sections.filter((_, j) => j !== i)); setDirty({ ...dirty, sections: true }); }}>✕</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="row" style={{ marginTop: 12 }}>
          <button className="btn" onClick={() => { const last = sections[sections.length - 1]; const st = last ? last.bitis : 0;
            setSections([...sections, { tur: "bolum", baslangic: st, bitis: Math.min(d.sure ?? st + 10, st + 10) }]); setDirty({ ...dirty, sections: true }); }}>+ Bölüm ekle</button>
          <button className="btn primary" disabled={!dirty.sections} onClick={() => run(() => api(`/sarkilar/${id}/bolumler`, { method: "PUT",
            json: sections.map(({ tur, baslangic, bitis }) => ({ tur, baslangic, bitis })) }), "Bölümler kaydedildi")}>Bölümleri kaydet</button>
          {d.duzeltilenler.includes("bolumler") && (
            <button className="btn" onClick={() => confirm("Elle yaptığınız bölüm düzeltmeleri silinip yapay zekâ tahminine dönülsün mü?") &&
              run(() => api(`/sarkilar/${id}/yz-bolumlerine-don`, { method: "POST" }), "Tahmine dönüldü")}>Tahmine dön</button>)}
        </div>
      </div>

      {(a.kisa_video_onerileri?.length ?? 0) > 0 && (
        <div className="card">
          <h2>Kısa video için önerilen ses aralıkları</h2>
          {a.kisa_video_onerileri!.map((o, i) => (
            <div key={i} className="row" style={{ justifyContent: "space-between", padding: "6px 0" }}>
              <span>{fmtDur(o.baslangic)} – {fmtDur(o.bitis)} <span className="muted small">· {KINDS[o.neden] ?? o.neden} · {Math.round(o.bitis - o.baslangic)} sn</span></span>
              <button className="btn" onClick={() => seek(o.baslangic)}>▶ Dinle</button>
            </div>
          ))}
        </div>
      )}

      {d.ses_var && <LyricsSync songId={id} lyrics={d.sozler} lyricsDirty={dirty.lyrics} audio={audio} pos={pos} duration={d.sure ?? 0} />}

      <div className="card">
        <h2>Resmi sözler</h2>
        <p className="muted small">Bir kez girilir. Her satır ekranda ayrı bir satır olur. [Nakarat] gibi köşeli parantezli satırlar yalnızca not olarak kalır, ekrana basılmaz. Tekrar eden nakaratları her seferinde yazın.</p>
        <textarea className="input" rows={12} value={lyrics} onChange={(e) => { setLyrics(e.target.value); setDirty({ ...dirty, lyrics: true }); }}
          placeholder="Sözleri buraya yapıştırın…" style={{ resize: "vertical", fontFamily: "inherit" }} />
        <button className="btn primary" style={{ marginTop: 8 }} disabled={!dirty.lyrics}
          onClick={() => run(() => api(`/sarkilar/${id}/sozler`, { method: "PUT", json: { metin: lyrics } }), "Sözler kaydedildi")}>Sözleri kaydet</button>
      </div>
    </>
  );
}
