"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";
import { STATUS_TR, type SongVideo } from "@/lib/songVideo";

type Song = { id: number; baslik: string; durum: string; sure: number | null };
type Sug = { baslangic: number; bitis: number; neden: string[]; sozler: string[] };
type SugRes = { oneriler: Sug[]; senkron_var: boolean; sure: number; dis_servis_izni: boolean; fikir_saglayici: string;
                sinirlar: { en_kisa: number; ideal: [number, number]; en_uzun: number } };

function Player({ sid, a, b }: { sid: number; a: number; b: number }) {
  const ref = useRef<HTMLAudioElement>(null);
  const [on, setOn] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const tick = () => { if (el.currentTime >= b) { el.pause(); setOn(false); } };
    el.addEventListener("timeupdate", tick);
    return () => el.removeEventListener("timeupdate", tick);
  }, [b]);
  const toggle = () => {
    const el = ref.current!;
    if (on) { el.pause(); setOn(false); return; }
    el.currentTime = a; el.play(); setOn(true);
  };
  return (<><audio ref={ref} src={`/api/sarkilar/${sid}/ses`} preload="none" />
    <button className="btn" onClick={toggle}>{on ? "Durdur" : "Dinle"}</button></>);
}

function NewVideo({ onCreated }: { onCreated: (id: number) => void }) {
  const [songs, setSongs] = useState<Song[]>([]);
  const [sid, setSid] = useState<number | null>(null);
  const [sug, setSug] = useState<SugRes | null>(null);
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => { api<Song[]>("/sarkilar").then((x) => setSongs(x.filter((s) => s.durum === "hazir"))).catch((e) => setErr(e.message)); }, []);
  useEffect(() => {
    if (!sid) return;
    setSug(null); setErr("");
    api<SugRes>(`/sarkilar/${sid}/video-kesitleri`).then((r) => {
      setSug(r);
      if (r.oneriler[0]) { setA(String(r.oneriler[0].baslangic)); setB(String(r.oneriler[0].bitis)); }
    }).catch((e) => setErr(e.message));
  }, [sid]);
  const create = async (start: number, end: number) => {
    try { const v = await api<SongVideo>("/sarki-videolari", { method: "POST", json: { sarki_id: sid, baslangic: start, bitis: end } }); onCreated(v.id); }
    catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="card">
      <h2>Yeni şarkı videosu</h2>
      <div className="field"><label>Şarkı</label>
        <select className="input" value={sid ?? ""} onChange={(e) => setSid(Number(e.target.value) || null)}>
          <option value="">Seçin…</option>
          {songs.map((s) => <option key={s.id} value={s.id}>{s.baslik}</option>)}
        </select></div>
      {err && <div className="err small">{err}</div>}
      {sid && !sug && !err && <p className="muted small">Kesitler hesaplanıyor…</p>}
      {sug && (
        <>
          {!sug.senkron_var && <div className="notice small">Bu şarkının sözleri senkronlanmamış: videoda söz çıkmaz. Önce Music Library'de sözleri senkronlayın.</div>}
          {!sug.dis_servis_izni && sug.fikir_saglayici === "claude" && <div className="notice small">Bu şarkı için dış servis izni kapalı: Claude'dan fikir alınamaz (fikri kendiniz yazabilirsiniz).</div>}
          <p className="muted small">Önerilen kesitler ({sug.sinirlar.en_kisa}–{sug.sinirlar.en_uzun} sn, ideal {sug.sinirlar.ideal[0]}–{sug.sinirlar.ideal[1]} sn). Sözler yarıda kesilmez.</p>
          {sug.oneriler.map((o, i) => (
            <div key={i} className="card" style={{ padding: 10, marginBottom: 8 }}>
              <div className="small"><strong>{fmtDur(o.baslangic)}–{fmtDur(o.bitis)}</strong> · {Math.round(o.bitis - o.baslangic)} sn <span className="muted">· {o.neden.join(" · ")}</span></div>
              {o.sozler.length > 0 && <div className="muted small" style={{ whiteSpace: "pre-line", marginTop: 4 }}>{o.sozler.join("\n")}</div>}
              <div className="row" style={{ marginTop: 6 }}>
                <Player sid={sid!} a={o.baslangic} b={o.bitis} />
                <button className="btn primary" onClick={() => create(o.baslangic, o.bitis)}>Bu kesitle başla</button>
              </div>
            </div>
          ))}
          <details>
            <summary className="small" style={{ cursor: "pointer" }}>Kesiti kendim seçeyim</summary>
            <div className="row" style={{ marginTop: 8 }}>
              <input className="input" style={{ width: 110 }} type="number" step="0.1" value={a} onChange={(e) => setA(e.target.value)} placeholder="Başlangıç sn" />
              <input className="input" style={{ width: 110 }} type="number" step="0.1" value={b} onChange={(e) => setB(e.target.value)} placeholder="Bitiş sn" />
              <Player sid={sid!} a={Number(a)} b={Number(b)} />
              <button className="btn primary" onClick={() => create(Number(a), Number(b))}>Başla</button>
            </div>
          </details>
        </>
      )}
    </div>
  );
}

export default function SongVideos() {
  const router = useRouter();
  const res = usePoll(useCallback(() => api<{ ogeler: SongVideo[] }>("/sarki-videolari"), []), 8000);
  return (
    <>
      <h1>Şarkı Videoları</h1>
      <p className="sub">Şarkının akılda kalan kısmı + telifsiz hazır görüntüler + ekranda senkron sözler. Fikri yapay zekâyla birlikte bulursunuz, üretimi siz başlatırsınız; hazır olan video Onay Merkezi'ne düşer.</p>
      <NewVideo onCreated={(id) => router.push(`/sarki-videolari/${id}`)} />
      <h2 style={{ marginTop: 24 }}>Videolar</h2>
      {res.error && <div className="err">{res.error}</div>}
      {res.data && !res.data.ogeler.length && <p className="muted">Henüz video yok.</p>}
      {res.data?.ogeler.map((v) => (
        <Link key={v.id} href={`/sarki-videolari/${v.id}`} className="card" style={{ display: "flex", gap: 12, padding: 10, textDecoration: "none", color: "inherit" }}>
          {["hazir", "onaylandi", "reddedildi"].includes(v.durum)
            ? <img src={`/api/sarki-videolari/${v.id}/kucuk-resim`} alt="" style={{ width: 54, aspectRatio: "9 / 16", objectFit: "cover", borderRadius: 6 }} />
            : <div style={{ width: 54, aspectRatio: "9 / 16", borderRadius: 6, background: "#222" }} />}
          <div>
            <div><strong>{v.sarki}</strong> <span className="muted small">· {fmtDur(v.baslangic)}–{fmtDur(v.bitis)}</span></div>
            <div className="small">{v.konsept?.baslik ?? "Fikir seçilmedi"}</div>
            <span className="badge">{STATUS_TR[v.durum] ?? v.durum}</span>
          </div>
        </Link>
      ))}
    </>
  );
}
