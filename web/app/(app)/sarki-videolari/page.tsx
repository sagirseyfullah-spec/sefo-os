"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";
import { STATUS_TR, TYPE_TR, type Project } from "@/lib/songVideo";
import WaveEditor, { fmtT, type Wave } from "@/components/WaveEditor";

type Song = { id: number; baslik: string; durum: string; sure: number | null };
type Sug = { tur: string; tur_adi: string; baslangic: number; bitis: number; neden: string[]; sozler: string[] };
type Seg = { id: number; baslangic: number; bitis: number; ad: string; tur: string; sure: number };
type SugRes = {
  oneriler: Sug[]; senkron_var: boolean; sure: number; dis_servis_izni: boolean; fikir_saglayici: string;
  carpici: { metin: string; neden: string }[]; carpici_hazirlaniyor: boolean; carpici_hata: string | null;
  carpici_isi: { durum: string; hata: string | null; mesaj: string | null } | null;
  icerik_turleri: { kod: "lyrics" | "ai_uretim"; ad: string; aciklama: string }[];
  sinirlar: { en_kisa: number; ideal: [number, number]; en_uzun: number; serbest: [number, number] };
};

function NewVideo({ onCreated }: { onCreated: (id: number) => void }) {
  const [songs, setSongs] = useState<Song[]>([]);
  const [sid, setSid] = useState<number | null>(null);
  const [type, setType] = useState<"lyrics" | "ai_uretim" | null>(null);
  const [sug, setSug] = useState<SugRes | null>(null);
  const [wave, setWave] = useState<Wave | null>(null);
  const [segs, setSegs] = useState<Seg[]>([]);
  const [a, setA] = useState(0);
  const [b, setB] = useState(20);
  const [focus, setFocus] = useState(0);
  const [segName, setSegName] = useState("");
  const [segId, setSegId] = useState<number | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => { api<Song[]>("/sarkilar").then((x) => setSongs(x.filter((s) => s.durum === "hazir"))).catch((e) => setErr(e.message)); }, []);
  const loadSug = useCallback(async (id: number, first = false) => {
    const r = await api<SugRes>(`/sarkilar/${id}/video-kesitleri`);
    setSug(r);
    if (first && r.oneriler[0]) { setA(r.oneriler[0].baslangic); setB(r.oneriler[0].bitis); setFocus((f) => f + 1); }
    return r;
  }, []);
  const loadSegs = useCallback((id: number) => api<Seg[]>(`/sarkilar/${id}/kesitler`).then(setSegs), []);
  useEffect(() => {
    if (!sid) return;
    setSug(null); setWave(null); setErr(""); setSegId(null);
    loadSug(sid, true).catch((e) => setErr(e.message));
    loadSegs(sid).catch(() => {});
    api<Wave>(`/sarkilar/${sid}/dalga`).then(setWave).catch((e) => setErr(e.message));
  }, [sid, loadSug, loadSegs]);
  // Akılda kalan sözler aranıyorsa sonucu bekle
  useEffect(() => {
    if (!sid || !sug?.carpici_hazirlaniyor) return;
    const t = setInterval(() => loadSug(sid).catch(() => {}), 4000);
    return () => clearInterval(t);
  }, [sid, sug?.carpici_hazirlaniyor, loadSug]);

  const pick = (x: number, y: number, seg: number | null = null) => { setA(x); setB(y); setSegId(seg); setFocus((f) => f + 1); };
  const change = (x: number, y: number) => { setA(x); setB(y); setSegId(null); };
  const findStriking = async () => {
    try { await api(`/sarkilar/${sid}/akilda-kalan-sozler`, { method: "POST" }); await loadSug(sid!); }
    catch (e) { setErr((e as Error).message); }
  };
  const saveSeg = async () => {
    try {
      const g = await api<Seg>(`/sarkilar/${sid}/kesitler`, { method: "POST", json: { baslangic: a, bitis: b, ad: segName } });
      setSegName(""); setSegId(g.id); await loadSegs(sid!);
    } catch (e) { setErr((e as Error).message); }
  };
  const delSeg = async (g: Seg) => {
    if (!confirm(`"${g.ad}" kesiti silinsin mi?`)) return;
    await api(`/kesitler/${g.id}`, { method: "DELETE" }); if (segId === g.id) setSegId(null); await loadSegs(sid!);
  };
  const create = async () => {
    setBusy(true); setErr("");
    try {
      const v = await api<Project>("/sarki-videolari", { method: "POST", json: { sarki_id: sid, baslangic: a, bitis: b, icerik_turu: type, kesit_id: segId } });
      onCreated(v.id);
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  };
  const L = b - a;

  return (
    <div className="card">
      <h2>Yeni video</h2>
      <div className="field"><label>1. Şarkı</label>
        <select className="input" value={sid ?? ""} onChange={(e) => setSid(Number(e.target.value) || null)}>
          <option value="">Seçin…</option>
          {songs.map((s) => <option key={s.id} value={s.id}>{s.baslik}</option>)}
        </select></div>
      {err && <div className="err small">{err}</div>}

      {sid && (
        <div style={{ marginTop: 8 }}>
          <div className="small" style={{ marginBottom: 6 }}>2. Ne tür bir video?</div>
          <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))" }}>
            {(sug?.icerik_turleri ?? [{ kod: "lyrics", ad: "Lyrics Video", aciklama: "" }, { kod: "ai_uretim", ad: "AI Üretim Video", aciklama: "" }]).map((t) => (
              <button key={t.kod} className="card" onClick={() => setType(t.kod)}
                style={{ textAlign: "left", cursor: "pointer", margin: 0, padding: 12, outline: type === t.kod ? "2px solid #c0c0c0" : undefined }}>
                <strong>{t.ad}</strong>
                <div className="muted small" style={{ marginTop: 4 }}>{t.aciklama}</div>
              </button>
            ))}
          </div>
        </div>
      )}

      {sid && type && (
        <div style={{ marginTop: 8 }}>
          <div className="small" style={{ marginBottom: 6 }}>3. Şarkının hangi kısmı?</div>
          {sug && !sug.senkron_var && <div className="notice small" style={{ marginBottom: 8 }}>Bu şarkının sözleri senkronlanmamış: videoda söz çıkmaz. Önce Music Library'de sözleri senkronlayın.</div>}
          {!wave && !err && <p className="muted small">Ses dalgası hazırlanıyor (ilk açılışta birkaç saniye)…</p>}
          {wave && <WaveEditor songId={sid} wave={wave} a={a} b={b} onChange={change} focus={focus}
            marks={(sug?.oneriler ?? []).map((o) => ({ baslangic: o.baslangic, bitis: o.bitis, ad: o.tur_adi }))} />}

          {sug && (
            <>
              <h3 style={{ marginTop: 16 }}>Önerilen kesitler</h3>
              <p className="muted small">Nakarat dışında giriş, kıta başı, nakarat öncesi yükseliş, ritmin patladığı yer, köprü ve akılda kalan sözler de önerilir.
                Öneriler {sug.sinirlar.en_kisa}–{sug.sinirlar.en_uzun} sn; elle seçimde süre serbest ({sug.sinirlar.serbest[0]}–{sug.sinirlar.serbest[1]} sn). Sözler yarıda kesilmez.</p>
              <div style={{ display: "grid", gap: 8 }}>
                {sug.oneriler.map((o, i) => {
                  const on = Math.abs(o.baslangic - a) < 0.01 && Math.abs(o.bitis - b) < 0.01;
                  return (
                    <button key={i} className="card" onClick={() => pick(o.baslangic, o.bitis)}
                      style={{ textAlign: "left", cursor: "pointer", margin: 0, padding: 10, outline: on ? "2px solid #c0c0c0" : undefined }}>
                      <div className="small"><span className="badge">{o.tur_adi}</span> <strong>{fmtDur(o.baslangic)}–{fmtDur(o.bitis)}</strong> · {Math.round(o.bitis - o.baslangic)} sn</div>
                      <div className="muted small" style={{ marginTop: 2 }}>{o.neden.join(" · ")}</div>
                      {o.sozler.length > 0 && <div className="muted small" style={{ whiteSpace: "pre-line", marginTop: 4 }}>{o.sozler.slice(0, 3).join("\n")}{o.sozler.length > 3 ? "\n…" : ""}</div>}
                    </button>
                  );
                })}
              </div>
              {sug.senkron_var && (
                <div className="row small" style={{ marginTop: 8 }}>
                  {sug.carpici_hazirlaniyor
                    ? <span className="muted">Yapay zekâ akılda kalan sözleri arıyor{sug.carpici_isi?.mesaj ? `: ${sug.carpici_isi.mesaj}` : "…"}</span>
                    : <button className="btn" onClick={findStriking}>{sug.carpici.length ? "Akılda kalan sözleri yeniden bul" : "Akılda kalan sözleri bul"}</button>}
                  <span className="muted">{sug.fikir_saglayici === "claude" ? "Claude ile, birkaç sent" : "Sunucudaki ücretsiz yapay zekâ ile"}</span>
                  {sug.carpici_hata && <span className="err">{sug.carpici_hata}</span>}
                  {sug.carpici_isi?.durum === "failed" && sug.carpici_isi.hata && <span className="err">{sug.carpici_isi.hata}</span>}
                </div>
              )}
              {sug.carpici.length > 0 && (
                <ul className="small muted" style={{ marginTop: 6 }}>{sug.carpici.map((c, i) => <li key={i}>“{c.metin}” — {c.neden}</li>)}</ul>
              )}
            </>
          )}

          <h3 style={{ marginTop: 16 }}>Kayıtlı kesitler</h3>
          {!segs.length && <p className="muted small">Henüz kayıtlı kesit yok. Beğendiğiniz seçimi kaydedip sonra tekrar kullanabilirsiniz.</p>}
          {segs.map((g) => (
            <div key={g.id} className="row small" style={{ padding: "6px 0", borderTop: "1px solid var(--line)" }}>
              <button className={`btn ${segId === g.id ? "primary" : ""}`} onClick={() => pick(g.baslangic, g.bitis, g.id)}>{g.ad}</button>
              <span className="muted">{fmtT(g.baslangic)}–{fmtT(g.bitis)} · {g.sure.toFixed(1)} sn</span>
              <button className="btn danger" onClick={() => delSeg(g)}>Sil</button>
            </div>
          ))}
          <div className="row" style={{ marginTop: 8 }}>
            <input className="input" style={{ flex: 1, minWidth: 160 }} placeholder="Kesit adı (isteğe bağlı)" value={segName} onChange={(e) => setSegName(e.target.value)} />
            <button className="btn" onClick={saveSeg}>Bu seçimi kaydet</button>
          </div>

          <div className="row" style={{ marginTop: 16 }}>
            <button className="btn primary" disabled={busy || L <= 0} onClick={create}>Devam: fikirleri al ({fmtT(a)}–{fmtT(b)}, {L.toFixed(1)} sn) →</button>
          </div>
          {sug?.fikir_saglayici !== "claude" && <p className="muted small">Fikirler sunucudaki ücretsiz yapay zekâyla otomatik istenir; birkaç dakika sürebilir, bu sırada siteyi kullanmaya devam edebilirsiniz.</p>}
          {sug?.fikir_saglayici === "claude" && !sug.dis_servis_izni && <div className="notice small">Bu şarkı için dış servis izni kapalı: Claude'dan fikir alınamaz (fikri kendiniz yazabilirsiniz).</div>}
        </div>
      )}
    </div>
  );
}

export default function SongVideos() {
  const router = useRouter();
  const res = usePoll(useCallback(() => api<{ ogeler: Project[] }>("/sarki-videolari"), []), 8000);
  return (
    <>
      <h1>Şarkı Videoları</h1>
      <p className="sub">Şarkıyı ve video türünü seçin, kesiti belirleyin; yapay zekâ fikir önersin. Beğendiğiniz fikirlerden istediğiniz kadar video üretin. Hazır olanlar Onay Merkezi'ne düşer.</p>
      <NewVideo onCreated={(id) => router.push(`/sarki-videolari/${id}`)} />
      <h2 style={{ marginTop: 24 }}>Taslaklar</h2>
      {res.error && <div className="err">{res.error}</div>}
      {res.data && !res.data.ogeler.length && <p className="muted">Henüz taslak yok.</p>}
      {res.data?.ogeler.map((v) => (
        <Link key={v.id} href={`/sarki-videolari/${v.id}`} className="card" style={{ display: "block", padding: 10, textDecoration: "none", color: "inherit" }}>
          <div><strong>{v.sarki}</strong> <span className="muted small">· {fmtDur(v.baslangic)}–{fmtDur(v.bitis)} · {TYPE_TR[v.icerik_turu] ?? v.icerik_turu}</span></div>
          <div className="small">{v.secili.length ? v.secili.map((i) => v.fikirler[i]?.baslik).filter(Boolean).join(" · ") : `${v.fikirler.length} fikir`}</div>
          <div className="row small" style={{ marginTop: 4 }}>
            <span className="badge">{STATUS_TR[v.durum] ?? v.durum}</span>
            {!!v.uretim_sayisi && <span className="muted">{v.uretim_sayisi} video{v.onay_bekleyen ? ` · ${v.onay_bekleyen} onay bekliyor` : ""}</span>}
          </div>
        </Link>
      ))}
    </>
  );
}
