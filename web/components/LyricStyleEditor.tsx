"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";

export type Preset = { id: number; name: string; kind: "soz" | "kurgu" | "renk" | "efekt" | "hareket"; params: Record<string, unknown> };
type Options = { yazi_tipleri: string[]; animasyonlar: string[]; konumlar: string[]; varsayilan: Record<string, unknown> };

export const ANIM_TR: Record<string, string> = {
  yok: "Sabit", belirme: "Yumuşak beliren", buyume: "Büyüyerek gelen", karaoke: "Karaoke (söylendikçe renk dolar)",
  kelime: "Kelime kelime beliren",
};
export const POS_TR: Record<string, string> = { otomatik: "Alt (açıklama yazısının üstü)", alt: "En alt güvenli alan", orta: "Orta", ust: "Üst" };
const LABELS: Record<string, string> = {
  boyut_yuzde: "Yazı boyutu (ekran yüksekliğinin %)", kalinlik: "Kalınlık (400 normal, 700 kalın)",
  renk: "Yazı rengi", vurgu_rengi: "Vurgu rengi (karaokede dolan renk)", kontur: "Kontur kalınlığı (0 = yok)",
  kontur_rengi: "Kontur rengi", golge: "Gölge (0–1)", kutu: "Yazının arkasında kutu", kutu_rengi: "Kutu rengi",
  kutu_saydamlik: "Kutu saydamlığı (0 = opak, 1 = görünmez)", buyuk_harf: "Hepsi büyük harf", italik: "Eğik (italik)",
  satir_basina_azami_karakter: "Satır başına en fazla harf (uzunsa alt satıra geçer)", harf_araligi: "Harf aralığı",
};
let optionsCache: Promise<Options> | null = null;
export const styleOptions = () => (optionsCache ??= api<Options>("/soz-stilleri/secenekler"));

export function StylePreview({ params, kanca, metin, width = 180 }: { params: Record<string, unknown>; kanca?: string; metin?: string; width?: number }) {
  const [src, setSrc] = useState("");
  const [err, setErr] = useState("");
  const last = useRef("");
  useEffect(() => {
    const body = JSON.stringify({ params, kanca: kanca ?? "", metin: metin || undefined });
    const t = setTimeout(async () => {
      if (body === last.current) return;
      last.current = body;
      try {
        const r = await fetch("/api/soz-stilleri/onizleme", { method: "POST", headers: { "content-type": "application/json" }, body });
        if (!r.ok) throw new Error("Önizleme oluşturulamadı");
        const url = URL.createObjectURL(await r.blob());
        setSrc((old) => { if (old) URL.revokeObjectURL(old); return url; });
        setErr("");
      } catch (e) { setErr((e as Error).message); }
    }, 350);
    return () => clearTimeout(t);
  }, [params, kanca, metin]);
  return (
    <div style={{ width, flex: "none" }}>
      {src ? <img src={src} alt="Önizleme" style={{ width: "100%", aspectRatio: "9 / 16", borderRadius: 10, display: "block", background: "#222" }} />
        : <div style={{ width: "100%", aspectRatio: "9 / 16", borderRadius: 10, background: "#222" }} />}
      {err && <div className="err small">{err}</div>}
    </div>
  );
}

export default function LyricStyleEditor({ p, onChange }: { p: Preset; onChange: () => void }) {
  const [opts, setOpts] = useState<Options | null>(null);
  const [name, setName] = useState(p.name);
  const [params, setParams] = useState<Record<string, unknown>>(p.params);
  const [msg, setMsg] = useState("");
  const [open, setOpen] = useState(false);
  useEffect(() => { if (open) styleOptions().then((o) => { setOpts(o); setParams((cur) => ({ ...o.varsayilan, ...cur })); }); }, [open]);
  const set = (k: string, v: unknown) => setParams((cur) => ({ ...cur, [k]: v }));
  const save = async () => {
    try { await api(`/stiller/${p.id}`, { method: "PUT", json: { name, kind: p.kind, params } }); setMsg("✓ kaydedildi"); onChange(); }
    catch (e) { setMsg((e as Error).message); }
  };
  const copy = async () => { await api(`/stiller`, { method: "POST", json: { name: `${name} (kopya)`, kind: p.kind, params } }); onChange(); };
  const del = async () => { if (confirm(`"${p.name}" silinsin mi?`)) { await api(`/stiller/${p.id}`, { method: "DELETE" }); onChange(); } };

  const field = (k: string) => {
    const v = params[k];
    if (typeof v === "boolean") return <input type="checkbox" checked={v} onChange={(e) => set(k, e.target.checked)} />;
    if (k.endsWith("renk") || k.endsWith("_rengi")) return <input type="color" value={String(v ?? "#ffffff")} onChange={(e) => set(k, e.target.value)}
      style={{ width: 64, height: 40, padding: 2, border: "1px solid #333", borderRadius: 8, background: "transparent" }} />;
    if (typeof v === "number") return <input className="input" type="number" step="any" value={String(v)} onChange={(e) => set(k, e.target.value === "" ? 0 : Number(e.target.value))} />;
    return <input className="input" value={String(v ?? "")} onChange={(e) => set(k, e.target.value)} />;
  };
  const skip = new Set(["yazi_tipi", "animasyon", "konum"]);

  return (
    <details className="card" style={{ padding: 14 }} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary style={{ cursor: "pointer" }}><strong>{p.name}</strong> <span className="muted small">· Söz görünümü</span></summary>
      {open && opts && (
        <div className="row" style={{ marginTop: 12, alignItems: "flex-start", gap: 16 }}>
          <StylePreview params={params} kanca="Kanca yazısı burada" />
          <div style={{ flex: 1, minWidth: 240 }}>
            <div className="field"><label>Ad</label><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></div>
            <div className="field"><label>Yazı tipi</label>
              <select className="input" value={String(params.yazi_tipi)} onChange={(e) => set("yazi_tipi", e.target.value)}>
                {opts.yazi_tipleri.map((f) => <option key={f} value={f}>{f}</option>)}
                {!opts.yazi_tipleri.includes(String(params.yazi_tipi)) && <option value={String(params.yazi_tipi)}>{String(params.yazi_tipi)} (kurulu değil → {opts.yazi_tipleri[0]})</option>}
              </select></div>
            <div className="field"><label>Hareket</label>
              <select className="input" value={String(params.animasyon)} onChange={(e) => set("animasyon", e.target.value)}>
                {opts.animasyonlar.map((a) => <option key={a} value={a}>{ANIM_TR[a] ?? a}</option>)}
              </select></div>
            <div className="field"><label>Konum</label>
              <select className="input" value={String(params.konum)} onChange={(e) => set("konum", e.target.value)}>
                {opts.konumlar.map((a) => <option key={a} value={a}>{POS_TR[a] ?? a}</option>)}
              </select></div>
            {Object.keys(params).filter((k) => !skip.has(k)).map((k) => (
              <div className="field" key={k}><label>{LABELS[k] ?? k.replaceAll("_", " ")}</label>{field(k)}</div>
            ))}
            <div className="row" style={{ marginTop: 12 }}>
              <button className="btn primary" onClick={save}>Kaydet</button>
              <button className="btn" onClick={copy}>Çoğalt</button>
              <button className="btn danger" onClick={del}>Sil</button>
              <span className="muted small">{msg}</span>
            </div>
          </div>
        </div>
      )}
    </details>
  );
}
