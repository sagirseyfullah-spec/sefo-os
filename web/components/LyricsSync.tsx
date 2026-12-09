"use client";

import { RefObject, useCallback, useEffect, useState } from "react";
import { api, fmtDur } from "@/lib/api";

type Word = { k: string; b: number; s: number; kesin: boolean };
type Line = { metin: string; baslangic: number; bitis: number; kelimeler: Word[] };
type Job = { id: number; durum: string; ilerleme: number; mesaj: string | null; hata: string | null;
             sonuc: { eslesme_orani?: number; uyarilar?: string[]; elle_duzeltme_korundu?: boolean } | null };
type Sync = { satir_sayisi: number; satirlar: Line[]; kaynak: "yz" | "elle" | null; guncel: boolean; yz_var: boolean;
              eslesme_orani: number | null; model: string | null; guncelleyen: string | null; is: Job | null;
              durum?: { durum: string; yazi: string; kontrol: number[] } };
type Edit = { baslangic: number; bitis: number | null; degisti: boolean };

const active = (j: Job | null) => !!j && ["queued", "running"].includes(j.durum);
const r1 = (t: number) => Math.round(t * 10) / 10;

export default function LyricsSync({ songId, lyrics, lyricsDirty, audio, pos, duration }: {
  songId: string; lyrics: string; lyricsDirty: boolean; audio: RefObject<HTMLAudioElement | null>; pos: number; duration: number;
}) {
  const [st, setSt] = useState<Sync | null>(null);
  const [edits, setEdits] = useState<Edit[]>([]);
  const [tap, setTap] = useState<number[] | null>(null); // dokunarak senkron modunda kaydedilen başlangıçlar
  const [msg, setMsg] = useState("");

  const load = useCallback(async (reset = true) => {
    const x = await api<Sync>(`/sarkilar/${songId}/senkron`);
    setSt(x);
    if (reset) setEdits(x.guncel ? x.satirlar.map((l) => ({ baslangic: l.baslangic, bitis: l.bitis, degisti: false })) : []);
  }, [songId]);

  useEffect(() => { load().catch((e) => setMsg((e as Error).message)); }, [load, lyrics]);
  useEffect(() => {
    if (!active(st?.is ?? null)) return;
    const t = setInterval(async () => {
      const x = await api<Sync>(`/sarkilar/${songId}/senkron`);
      if (active(x.is)) setSt(x); else load(true);
    }, 2500);
    return () => clearInterval(t);
  }, [st?.is, songId, load]);

  const flash = (m: string) => { setMsg(m); setTimeout(() => setMsg(""), 4000); };
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); flash(ok); await load(true); } catch (e) { flash((e as Error).message); }
  };
  const play = (t: number) => { const a = audio.current; if (a) { a.currentTime = Math.max(0, t); a.play().catch(() => {}); } };

  // --- Dokunarak senkron ---
  const lineTexts = st?.guncel && st.satirlar.length ? st.satirlar.map((l) => l.metin)
    : lyrics.split("\n").map((l) => l.trim().replace(/\s+/g, " ")).filter((l) => l && !/^\[.*\]$/.test(l));
  const startTap = () => { setTap([]); play(0); };
  const doTap = useCallback(() => {
    setTap((t) => (t && t.length < lineTexts.length ? [...t, r1(audio.current?.currentTime ?? 0)] : t));
  }, [lineTexts.length, audio]);
  useEffect(() => {
    if (!tap) return;
    const h = (e: KeyboardEvent) => { if (e.code === "Space") { e.preventDefault(); doTap(); } };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [tap, doTap]);
  const saveTap = () => run(async () => {
    await api(`/sarkilar/${songId}/senkron`, { method: "PUT", json: tap!.map((b) => ({ baslangic: b })) });
    setTap(null); audio.current?.pause();
  }, "Senkron kaydedildi");

  const saveEdits = () => run(() => api(`/sarkilar/${songId}/senkron`, { method: "PUT",
    json: edits.map((e) => (e.degisti ? { baslangic: e.baslangic } : { baslangic: e.baslangic, bitis: e.bitis })) }), "Senkron kaydedildi");
  const nudge = (i: number, v: number) => {
    const x = [...edits]; x[i] = { ...x[i], baslangic: Math.max(0, r1(v)), degisti: true }; setEdits(x);
  };

  if (!st) return <div className="card"><h2>Söz senkronu</h2><p className="muted small">{msg || "Yükleniyor…"}</p></div>;
  const job = st.is;
  const busy = active(job);
  const noLyrics = st.satir_sayisi === 0;
  const lines = st.guncel ? st.satirlar : [];
  const cur = lines.findIndex((l, i) => pos >= l.baslangic && pos < (lines[i + 1]?.baslangic ?? Infinity));
  const lastWarn = job?.durum === "succeeded" ? job.sonuc?.uyarilar ?? [] : [];

  return (
    <div className="card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 style={{ margin: 0 }}>Söz senkronu</h2>
        <span className="muted small">
          {!st.kaynak ? "Henüz yapılmadı" : !st.guncel ? "Sözler değişti — yeniden senkron gerekli"
            : st.kaynak === "elle" ? `Elle düzeltildi${st.guncelleyen ? ` (${st.guncelleyen})` : ""}`
            : `Otomatik · eşleşme %${Math.round((st.eslesme_orani ?? 0) * 100)} — kontrol edin`}
        </span>
      </div>
      <p className="muted small">
        Her söz satırının şarkıda ne zaman söylendiği. Otomatik senkron şarkıyı sunucuda dinler (dışarı gönderilmez, ücretsiz);
        ekranda her zaman sizin yazdığınız resmi sözler görünür. İsterseniz şarkı çalarken her satırda dokunarak da yapabilirsiniz.
      </p>
      {msg && <div className="small" style={{ margin: "8px 0" }}>{msg}</div>}
      {lyricsDirty && <div className="small" style={{ color: "var(--warn)" }}>Önce sözlerdeki değişikliği kaydedin.</div>}
      {noLyrics && !lyricsDirty && <div className="small muted">Senkron için önce aşağıya resmi sözleri girip kaydedin.</div>}

      {busy && (
        <div style={{ margin: "8px 0" }}>
          <div className="muted small">{job?.mesaj ?? "Sırada"}</div>
          <div className="bar"><div style={{ width: `${job?.ilerleme ?? 0}%` }} /></div>
        </div>
      )}
      {job?.durum === "failed" && <div className="err small">Otomatik senkron başarısız: {job.hata?.split("\n")[0]}</div>}
      {st.durum?.durum === "kontrol" && (
        <div className="small" style={{ color: "var(--warn)" }}>{st.durum.yazi} Sarı işaretli satırları dinleyip gerekirse düzeltin.</div>)}
      {lastWarn.length > 0 && <div className="small" style={{ color: "var(--warn)" }}>{lastWarn.join(" ")}</div>}
      {job?.durum === "succeeded" && job.sonuc?.elle_duzeltme_korundu && st.kaynak === "elle" && (
        <div className="small muted">Yeni otomatik sonuç hazır; elle düzeltmeniz korundu. İsterseniz “Otomatiğe dön” ile geçebilirsiniz.</div>)}

      {!tap && (
        <div className="row" style={{ marginTop: 8 }}>
          <button className="btn primary" disabled={busy || noLyrics || lyricsDirty}
            onClick={() => run(() => api(`/sarkilar/${songId}/senkron/otomatik`, { method: "POST" }), "Otomatik senkron kuyruğa alındı")}>
            Otomatik senkronla</button>
          <button className="btn" disabled={busy || noLyrics || lyricsDirty || !audio.current} onClick={startTap}>Dokunarak senkronla</button>
          {st.kaynak === "elle" && st.yz_var && (
            <button className="btn" onClick={() => confirm("Elle yaptığınız senkron silinip otomatik sonuca dönülsün mü?") &&
              run(() => api(`/sarkilar/${songId}/senkron/yz-ye-don`, { method: "POST" }), "Otomatik sonuca dönüldü")}>Otomatiğe dön</button>)}
        </div>
      )}

      {tap && (
        <div style={{ marginTop: 12 }}>
          <p className="small muted">Şarkı baştan çalıyor. Her satırın <strong>ilk kelimesi söylendiği an</strong> büyük düğmeye dokunun (bilgisayarda boşluk tuşu).</p>
          <div style={{ padding: 12, background: "var(--surface-2)", borderRadius: 8, minHeight: 64 }}>
            <div className="muted small">{tap.length > 0 ? `${fmtDur(tap[tap.length - 1])} · ${lineTexts[tap.length - 1]}` : " "}</div>
            <div style={{ fontSize: 20, marginTop: 6 }}>{tap.length < lineTexts.length ? lineTexts[tap.length] : "Bitti — kaydedebilirsiniz"}</div>
            <div className="muted small">{lineTexts[tap.length + 1] ?? ""}</div>
          </div>
          <button className="btn primary" style={{ width: "100%", padding: "22px 0", fontSize: 18, marginTop: 10 }}
            disabled={tap.length >= lineTexts.length} onClick={doTap}>Şimdi ({tap.length + 1}/{lineTexts.length})</button>
          <div className="row" style={{ marginTop: 8 }}>
            <button className="btn" disabled={!tap.length} onClick={() => { const t = tap.slice(0, -1); setTap(t); play((t[t.length - 1] ?? 0) - 1); }}>Son dokunuşu geri al</button>
            <button className="btn primary" disabled={tap.length !== lineTexts.length} onClick={saveTap}>Kaydet</button>
            <button className="btn" onClick={() => { setTap(null); audio.current?.pause(); }}>Vazgeç</button>
          </div>
        </div>
      )}

      {!tap && lines.length > 0 && (
        <>
          <div aria-live="polite" style={{ margin: "12px 0", padding: 12, background: "var(--surface-2)", borderRadius: 8, minHeight: 56 }}>
            {cur >= 0 ? (
              <div style={{ fontSize: 20, lineHeight: 1.4 }}>
                {lines[cur].kelimeler.map((w, i) => (
                  <span key={i} style={{ color: pos >= w.b ? "var(--text)" : "var(--muted)", marginRight: 6 }}>{w.k}</span>))}
              </div>) : <div className="muted small">Önizleme: şarkıyı çalınca satırlar burada akar.</div>}
          </div>
          <div style={{ overflowX: "auto" }}>
            <table>
              <thead><tr><th>Başlangıç (sn)</th><th>Satır</th><th></th></tr></thead>
              <tbody>
                {lines.map((l, i) => {
                  const e = edits[i] ?? { baslangic: l.baslangic, bitis: l.bitis, degisti: false };
                  const unsure = l.kelimeler.filter((w) => !w.kesin).length;
                  const check = st.durum?.kontrol.includes(i + 1);
                  return (
                    <tr key={i} style={{ background: i === cur ? "var(--surface-2)" : undefined,
                                         boxShadow: check ? "inset 3px 0 0 var(--warn)" : undefined }}>
                      <td className="row" style={{ flexWrap: "nowrap" }}>
                        <button className="btn" title="0,1 sn erken" onClick={() => nudge(i, e.baslangic - 0.1)}>−</button>
                        <input className="input" type="number" step="0.1" style={{ width: 80 }} value={e.baslangic}
                          onChange={(ev) => nudge(i, Number(ev.target.value))} />
                        <button className="btn" title="0,1 sn geç" onClick={() => nudge(i, e.baslangic + 0.1)}>+</button>
                      </td>
                      <td>{l.metin}
                        {st.kaynak === "yz" && unsure > 0 && <div className="small" style={{ color: "var(--warn)" }}>{check ? "Kontrol edin — " : ""}{unsure} kelimenin zamanı tahmini</div>}
                      </td>
                      <td><button className="btn" title="Bu satırdan çal" onClick={() => play(e.baslangic - 0.5)}>▶</button></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <button className="btn primary" style={{ marginTop: 8 }} disabled={!edits.some((e) => e.degisti)} onClick={saveEdits}>Düzeltmeleri kaydet</button>
          <span className="muted small" style={{ marginLeft: 8 }}>Şarkı {fmtDur(duration)}</span>
        </>
      )}
    </div>
  );
}
