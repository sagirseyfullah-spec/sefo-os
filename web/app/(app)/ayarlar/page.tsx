"use client";

import { useCallback, useEffect, useState } from "react";
import { api, getName, setName } from "@/lib/api";
import LyricStyleEditor from "@/components/LyricStyleEditor";

type Setting = { anahtar: string; deger: unknown; aciklama: string };
type Section = { bolum: string; baslik: string; ayarlar: Setting[] };
type Preset = { id: number; name: string; kind: "soz" | "kurgu" | "renk"; params: Record<string, unknown> };

function SettingField({ s }: { s: Setting }) {
  const [val, setVal] = useState<unknown>(s.deger);
  const [state, setState] = useState<"" | "kaydedildi" | string>("");
  const save = async (v: unknown) => {
    try { await api(`/ayarlar/${s.anahtar}`, { method: "PUT", json: { deger: v } }); setState("kaydedildi"); }
    catch (e) { setState((e as Error).message); setVal(s.deger); }
    setTimeout(() => setState(""), 2500);
  };
  let input: React.ReactNode;
  if (typeof s.deger === "boolean") {
    input = (
      <select className="input" value={String(val)} onChange={(e) => { const v = e.target.value === "true"; setVal(v); save(v); }}>
        <option value="true">Açık</option><option value="false">Kapalı</option>
      </select>
    );
  } else if (typeof s.deger === "number") {
    input = <input className="input" type="number" step="any" value={String(val)} onChange={(e) => setVal(e.target.value)}
      onBlur={() => { const n = Number(val); if (Number.isFinite(n) && n !== s.deger) save(n); }} />;
  } else {
    input = <input className="input" value={String(val ?? "")} onChange={(e) => setVal(e.target.value)}
      onBlur={() => { if (val !== s.deger) save(val); }} />;
  }
  return (
    <div className="field">
      <div>
        <label>{s.aciklama || s.anahtar}</label>
        <div className="key">{state === "kaydedildi" ? "✓ kaydedildi" : state || s.anahtar}</div>
      </div>
      {input}
    </div>
  );
}

function PresetEditor({ p, onChange }: { p: Preset; onChange: () => void }) {
  const [name, setNameV] = useState(p.name);
  const [params, setParams] = useState<Record<string, unknown>>(p.params);
  const [msg, setMsg] = useState("");
  const set = (k: string, raw: string) => {
    const old = p.params[k];
    setParams({ ...params, [k]: typeof old === "number" ? (raw === "" ? "" : Number(raw)) : raw });
  };
  const save = async () => {
    try { await api(`/stiller/${p.id}`, { method: "PUT", json: { name, kind: p.kind, params } }); setMsg("✓ kaydedildi"); onChange(); }
    catch (e) { setMsg((e as Error).message); }
  };
  const copy = async () => { await api(`/stiller`, { method: "POST", json: { name: `${name} (kopya)`, kind: p.kind, params } }); onChange(); };
  const del = async () => { if (confirm(`"${p.name}" silinsin mi?`)) { await api(`/stiller/${p.id}`, { method: "DELETE" }); onChange(); } };
  return (
    <details className="card" style={{ padding: 14 }}>
      <summary style={{ cursor: "pointer" }}><strong>{p.name}</strong> <span className="muted small">· {p.kind === "soz" ? "Söz görünümü" : p.kind === "renk" ? "Renk havası" : "Kurgu tarzı"}</span></summary>
      <div style={{ marginTop: 12 }}>
        <div className="field"><label>Ad</label><input className="input" value={name} onChange={(e) => setNameV(e.target.value)} /></div>
        {Object.entries(params).map(([k, v]) => (
          <div className="field" key={k}>
            <label>{k.replaceAll("_", " ")}</label>
            {k.includes("renk") && typeof v === "string" && v.startsWith("#")
              ? <input className="input" type="color" value={v} onChange={(e) => set(k, e.target.value)} />
              : <input className="input" type={typeof p.params[k] === "number" ? "number" : "text"} step="any" value={String(v)} onChange={(e) => set(k, e.target.value)} />}
          </div>
        ))}
        <div className="row" style={{ marginTop: 12 }}>
          <button className="btn primary" onClick={save}>Kaydet</button>
          <button className="btn" onClick={copy}>Çoğalt</button>
          <button className="btn danger" onClick={del}>Sil</button>
          <span className="muted small">{msg}</span>
        </div>
      </div>
    </details>
  );
}

export default function SettingsPage() {
  const [sections, setSections] = useState<Section[]>([]);
  const [presets, setPresets] = useState<Preset[]>([]);
  const [error, setError] = useState("");
  const [name, setNameState] = useState("");
  const [newLink, setNewLink] = useState("");
  const [testMsg, setTestMsg] = useState("");

  const load = useCallback(async () => {
    try {
      setSections((await api<{ bolumler: Section[] }>("/ayarlar")).bolumler);
      setPresets(await api<Preset[]>("/stiller"));
    } catch (e) { setError((e as Error).message); }
  }, []);
  useEffect(() => { load(); setNameState(getName()); }, [load]);

  const rotate = async () => {
    if (!confirm("Yeni bağlantı oluşturulsun mu? Eski bağlantı ve onu kullanan herkes hemen erişimi kaybeder.")) return;
    try { setNewLink((await api<{ baglanti: string }>("/erisim/yenile", { method: "POST" })).baglanti); }
    catch (e) { alert((e as Error).message); }
  };
  const runTest = async (fail: number) => {
    const j = await api<{ id: number }>("/isler", { method: "POST", json: { tur: "sistem_testi", veri: { sure_saniye: 8, ilk_kac_denemede_hata: fail } } });
    setTestMsg(`Sistem testi #${j.id} kuyruğa alındı. Durumunu Genel Bakış'ta izleyebilirsiniz.`);
  };

  return (
    <>
      <h1>Ayarlar</h1>
      <p className="sub">Tüm değerler buradan değişir; kodda sabit ayar yoktur.</p>
      {error && <div className="card err">{error}</div>}

      <div className="card">
        <h2>Adınız (isteğe bağlı)</h2>
        <p className="muted small">Yüklediğiniz dosyalarda ve kararlarda kimin yaptığı görünsün diye. Sadece bu tarayıcıda saklanır.</p>
        <input className="input" placeholder="ör. SEFO" value={name} maxLength={60}
          onChange={(e) => { setNameState(e.target.value); setName(e.target.value); }} />
      </div>

      <div className="card">
        <h2>Erişim bağlantısı</h2>
        <p className="muted small">Bağlantıyı bilen herkes uygulamayı kullanabilir. Yanlış kişiye gittiyse yenileyin.</p>
        <button className="btn danger" onClick={rotate}>Bağlantıyı yenile</button>
        {newLink && (
          <div style={{ marginTop: 12 }}>
            <p className="small">Yeni bağlantı — <strong>şimdi kopyalayın</strong>, bir daha gösterilmez:</p>
            <div className="link-box">{newLink}</div>
            <button className="btn" style={{ marginTop: 8 }} onClick={() => navigator.clipboard.writeText(newLink)}>Kopyala</button>
          </div>
        )}
      </div>

      {sections.map((sec) => (
        <div className="card" key={sec.bolum}>
          <h2>{sec.baslik}</h2>
          {sec.ayarlar.map((s) => <SettingField key={s.anahtar} s={s} />)}
        </div>
      ))}

      <h2 style={{ marginTop: 28 }}>Stil ön ayarları</h2>
      <p className="muted small" style={{ marginTop: -6 }}>Söz görünümleri (şarkı videolarında kullanılır; her videoya fikre uyan biri seçilir) ve kurgu tarzları. Beğendiğiniz bir stili çoğaltıp değiştirerek kütüphaneyi büyütebilirsiniz.</p>
      {presets.filter((p) => p.kind === "soz").map((p) => <LyricStyleEditor key={`${p.id}-${p.name}`} p={p} onChange={load} />)}
      {presets.filter((p) => p.kind !== "soz").map((p) => <PresetEditor key={`${p.id}-${p.name}`} p={p} onChange={load} />)}

      <div className="card" style={{ marginTop: 28 }}>
        <h2>Sistem testi</h2>
        <p className="muted small">Kuyruğun, iptalin ve otomatik tekrar denemenin çalıştığını sınar. Ücret yoktur.</p>
        <div className="row">
          <button className="btn" onClick={() => runTest(0)}>Normal test</button>
          <button className="btn" onClick={() => runTest(1)}>İlk denemede hata veren test</button>
        </div>
        {testMsg && <p className="small muted">{testMsg}</p>}
      </div>
    </>
  );
}
