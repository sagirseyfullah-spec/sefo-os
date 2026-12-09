"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export type Wave = {
  saniye_basina: number; sure: number; tepeler: number[]; bpm: number; vuruslar: number[]; olculer: number[]; olcu_vurus: number;
  bolumler: { tur: string; baslangic: number; bitis: number }[];
  satirlar: { metin: string; baslangic: number; bitis: number }[];
  ton?: string | null;
};
export type Mark = { baslangic: number; bitis: number; ad: string };

const SECTION_TR: Record<string, string> = { giris: "Giriş", kita: "Kıta", nakarat: "Nakarat", kopru: "Köprü", cikis: "Çıkış", bolum: "Bölüm" };
const SECTION_COLOR: Record<string, string> = { nakarat: "#3d4f8f", kita: "#34343a", kopru: "#5b3f8f", giris: "#2a3a33", cikis: "#2a3a33", bolum: "#34343a" };
const H = 156, TOP = 16, LYR = 24, MARKS = 6;   // css piksel: bölüm şeridi, söz şeridi, öneri işaretleri

export const fmtT = (t: number) => {
  const m = Math.floor(t / 60), s = t - m * 60;
  return `${m}:${s.toFixed(1).padStart(4, "0")}`;
};

type Drag = { kind: "a" | "b" | "move" | "pan"; x0: number; a0: number; b0: number; t00: number; moved: boolean };

/**
 * Şarkının ses dalgası üzerinde kesit seçimi: tutamaçları sürükleyin, seçimi kaydırın, boş yeri sürükleyerek gezinin,
 * dokunarak dinleme imlecini taşıyın. Yakınlaştırma, ölçüye/vuruşa hizalama (isteğe bağlı) ve hassas ayar düğmeleri var.
 */
export default function WaveEditor({ songId, wave, a, b, onChange, marks = [], focus = 0 }: {
  songId: number; wave: Wave; a: number; b: number; onChange: (a: number, b: number) => void; marks?: Mark[];
  focus?: number;   // değişince görünüm seçime odaklanır (ör. bir öneri seçildiğinde)
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const [width, setWidth] = useState(600);
  const [view, setView] = useState({ t0: 0, span: wave.sure });
  const [snap, setSnap] = useState<"serbest" | "vurus" | "olcu">("serbest");
  const [play, setPlay] = useState<{ on: boolean; t: number; until: number }>({ on: false, t: a, until: b });
  const drag = useRef<Drag | null>(null);
  const ab = useRef({ a, b });
  ab.current = { a, b };
  const dur = wave.sure;
  const minLen = 0.5;

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(Math.max(240, el.clientWidth)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const tx = useCallback((t: number) => ((t - view.t0) / view.span) * width, [view, width]);
  const xt = useCallback((x: number) => view.t0 + (x / width) * view.span, [view, width]);
  const clampView = (t0: number, span: number) => {
    span = Math.max(2, Math.min(dur, span));
    t0 = Math.max(0, Math.min(dur - span, t0));
    return { t0, span };
  };
  const snapT = (t: number) => {
    const grid = snap === "olcu" ? wave.olculer : snap === "vurus" ? wave.vuruslar : null;
    if (!grid || !grid.length) return Math.round(t * 20) / 20;
    let best = grid[0];
    for (const g of grid) if (Math.abs(g - t) < Math.abs(best - t)) best = g;
    return best;
  };

  // ---- çizim ----
  useEffect(() => {
    const cv = canvas.current;
    if (!cv) return;
    const dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(width * dpr);
    cv.height = Math.round(H * dpr);
    const g = cv.getContext("2d")!;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, width, H);
    const waveTop = TOP + MARKS, waveH = H - TOP - MARKS - LYR, mid = waveTop + waveH / 2;

    // bölümler
    for (const s of wave.bolumler) {
      const x0 = tx(s.baslangic), x1 = tx(s.bitis);
      if (x1 < 0 || x0 > width) continue;
      g.fillStyle = SECTION_COLOR[s.tur] ?? "#34343a";
      g.fillRect(x0, 0, x1 - x0 - 1, TOP - 2);
      if (x1 - x0 > 40) {
        g.fillStyle = "#d8d8dc"; g.font = "10px system-ui"; g.textBaseline = "middle";
        g.fillText(SECTION_TR[s.tur] ?? s.tur, Math.max(2, x0 + 4), TOP / 2 - 1);
      }
    }
    // öneri işaretleri
    g.fillStyle = "#e0b84a";
    for (const m of marks) {
      const x0 = tx(m.baslangic), x1 = tx(m.bitis);
      if (x1 < 0 || x0 > width) continue;
      g.fillRect(x0, TOP + 1, Math.max(2, x1 - x0), 3);
    }
    // ölçü / vuruş çizgileri (yeterince yakınken)
    const pxPerBar = (width / view.span) * (60 / (wave.bpm || 100)) * (wave.olcu_vurus || 4);
    if (pxPerBar > 14) {
      g.strokeStyle = "rgba(255,255,255,0.07)"; g.lineWidth = 1;
      for (const t of wave.olculer) {
        const x = tx(t);
        if (x < 0 || x > width) continue;
        g.beginPath(); g.moveTo(x + 0.5, waveTop); g.lineTo(x + 0.5, waveTop + waveH); g.stroke();
      }
    }
    // seçim alanı
    const sa = tx(a), sb = tx(b);
    g.fillStyle = "rgba(192,192,192,0.13)";
    g.fillRect(sa, waveTop, sb - sa, waveH);
    // dalga: her piksel sütunu için o aralıktaki en büyük tepe
    const pps = wave.saniye_basina, pk = wave.tepeler;
    for (let x = 0; x < width; x++) {
      const t0 = xt(x), t1 = xt(x + 1);
      let i0 = Math.floor(t0 * pps), i1 = Math.max(i0 + 1, Math.ceil(t1 * pps));
      i0 = Math.max(0, i0); i1 = Math.min(pk.length, i1);
      let m = 0;
      for (let i = i0; i < i1; i++) if (pk[i] > m) m = pk[i];
      const hgt = Math.max(1, m * (waveH / 2 - 2));
      g.fillStyle = x >= sa && x <= sb ? "#d4d4d8" : "#5a5a62";
      g.fillRect(x, mid - hgt, 1, hgt * 2);
    }
    // söz satırları
    g.font = "10px system-ui"; g.textBaseline = "middle";
    for (const l of wave.satirlar) {
      const x0 = tx(l.baslangic), x1 = tx(l.bitis);
      if (x1 < 0 || x0 > width) continue;
      g.fillStyle = "#26262b";
      g.fillRect(x0, H - LYR + 3, Math.max(2, x1 - x0 - 1), LYR - 6);
      if (x1 - x0 > 30) {
        g.save(); g.beginPath(); g.rect(x0, H - LYR, x1 - x0 - 2, LYR); g.clip();
        g.fillStyle = "#b8b8c0"; g.fillText(l.metin, x0 + 3, H - LYR / 2); g.restore();
      }
    }
    // tutamaçlar
    for (const x of [sa, sb]) {
      g.fillStyle = "#f2f2f4";
      g.fillRect(x - 1.5, waveTop - 2, 3, waveH + 4);
      g.beginPath(); g.arc(x, waveTop + waveH, 7, 0, Math.PI * 2); g.fill();
    }
    // dinleme imleci
    const px = tx(play.t);
    if (px >= 0 && px <= width) { g.fillStyle = "#ff5a5a"; g.fillRect(px - 1, waveTop, 2, waveH); }
  }, [wave, view, width, a, b, play.t, marks, tx, xt]);

  // ---- dinleme ----
  useEffect(() => {
    if (!play.on) return;
    let raf = 0;
    const tick = () => {
      const el = audio.current;
      if (!el) return;
      if (el.currentTime >= play.until || el.paused) {
        if (!el.paused) el.pause();
        setPlay((p) => ({ ...p, on: false, t: Math.min(el.currentTime, p.until) }));
        return;
      }
      setPlay((p) => ({ ...p, t: el.currentTime }));
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [play.on, play.until]);

  const startPlay = (from: number, until: number) => {
    const el = audio.current!;
    el.currentTime = from;
    el.play().then(() => setPlay({ on: true, t: from, until })).catch(() => setPlay((p) => ({ ...p, on: false })));
  };
  const stop = () => { audio.current?.pause(); setPlay((p) => ({ ...p, on: false })); };

  // ---- dokunma / fare ----
  const onDown = (e: React.PointerEvent) => {
    const r = canvas.current!.getBoundingClientRect();
    const x = e.clientX - r.left;
    const sa = tx(a), sb = tx(b);
    const near = 18;
    let kind: Drag["kind"] = "pan";
    if (Math.abs(x - sa) <= near && Math.abs(x - sa) <= Math.abs(x - sb)) kind = "a";
    else if (Math.abs(x - sb) <= near) kind = "b";
    else if (x > sa && x < sb) kind = "move";
    drag.current = { kind, x0: x, a0: a, b0: b, t00: view.t0, moved: false };
    canvas.current!.setPointerCapture(e.pointerId);
  };
  const onMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const r = canvas.current!.getBoundingClientRect();
    const x = e.clientX - r.left;
    if (Math.abs(x - d.x0) > 4) d.moved = true;
    if (!d.moved) return;
    const dt = ((x - d.x0) / width) * view.span;
    if (d.kind === "pan") { setView(clampView(d.t00 - dt, view.span)); return; }
    if (d.kind === "a") onChange(Math.max(0, Math.min(snapT(d.a0 + dt), ab.current.b - minLen)), ab.current.b);
    else if (d.kind === "b") onChange(ab.current.a, Math.min(dur, Math.max(snapT(d.b0 + dt), ab.current.a + minLen)));
    else {
      const L = d.b0 - d.a0;
      let na = snapT(d.a0 + dt);
      na = Math.max(0, Math.min(dur - L, na));
      onChange(na, na + L);
    }
  };
  const onUp = (e: React.PointerEvent) => {
    const d = drag.current;
    drag.current = null;
    if (d && !d.moved) {   // dokunuş: dinleme imlecini oraya taşı (çalıyorsa oradan devam)
      const r = canvas.current!.getBoundingClientRect();
      const t = Math.max(0, Math.min(dur, xt(e.clientX - r.left)));
      if (play.on) startPlay(t, Math.max(t + 0.5, play.until > t ? play.until : dur));
      else setPlay((p) => ({ ...p, t }));
    }
  };

  const zoom = (f: number, center?: number) => {
    const c = center ?? view.t0 + view.span / 2;
    const span = Math.max(2, Math.min(dur, view.span * f));
    setView(clampView(c - span / 2, span));
  };
  const fitSel = () => {
    const L = b - a, pad = Math.max(1, L * 0.25);
    setView(clampView(a - pad, L + 2 * pad));
  };
  useEffect(() => { if (focus) fitSel(); }, [focus]);  // eslint-disable-line react-hooks/exhaustive-deps

  const nudge = (which: "a" | "b", d: number) => {
    if (which === "a") onChange(Math.max(0, Math.min(+(a + d).toFixed(2), b - minLen)), b);
    else onChange(a, Math.min(dur, Math.max(+(b + d).toFixed(2), a + minLen)));
  };

  return (
    <div>
      <audio ref={audio} src={`/api/sarkilar/${songId}/ses`} preload="metadata" onPause={() => setPlay((p) => ({ ...p, on: false }))} />
      <div ref={wrap} style={{ width: "100%", userSelect: "none" }}>
        <canvas ref={canvas} style={{ width: "100%", height: H, display: "block", touchAction: "none", cursor: "grab", borderRadius: 8, background: "#141416" }}
          onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={() => (drag.current = null)} />
      </div>
      <div className="row small muted" style={{ justifyContent: "space-between", marginTop: 4 }}>
        <span>{fmtT(view.t0)}</span>
        <span>{wave.bpm ? `~${Math.round(wave.bpm)} BPM` : ""}{wave.ton ? ` · ${wave.ton}` : ""} · {wave.olcu_vurus}/4</span>
        <span>{fmtT(view.t0 + view.span)}</span>
      </div>
      <div className="row" style={{ marginTop: 8 }}>
        {play.on
          ? <button className="btn primary" onClick={stop}>■ Durdur</button>
          : <button className="btn primary" onClick={() => startPlay(a, b)}>▶ Seçimi dinle</button>}
        <button className="btn" onClick={() => startPlay(play.t, dur)} disabled={play.on}>▶ İmleçten dinle</button>
        <button className="btn" onClick={() => zoom(0.5, (a + b) / 2)} aria-label="Yakınlaştır">＋</button>
        <button className="btn" onClick={() => zoom(2)} aria-label="Uzaklaştır">－</button>
        <button className="btn" onClick={fitSel}>Seçime odaklan</button>
        <button className="btn" onClick={() => setView({ t0: 0, span: dur })}>Tümü</button>
      </div>
      <div className="row" style={{ marginTop: 8 }}>
        <span className="small">Başlangıç <strong>{fmtT(a)}</strong></span>
        <button className="btn" onClick={() => nudge("a", -0.1)}>−0,1</button>
        <button className="btn" onClick={() => nudge("a", 0.1)}>+0,1</button>
        <span className="small" style={{ marginLeft: 8 }}>Bitiş <strong>{fmtT(b)}</strong></span>
        <button className="btn" onClick={() => nudge("b", -0.1)}>−0,1</button>
        <button className="btn" onClick={() => nudge("b", 0.1)}>+0,1</button>
        <span className="small muted">Süre {(b - a).toFixed(1)} sn</span>
      </div>
      <div className="row small" style={{ marginTop: 8 }}>
        <span className="muted">Hizalama:</span>
        {([["serbest", "Serbest"], ["vurus", "Vuruşa"], ["olcu", "Ölçüye"]] as const).map(([k, l]) => (
          <button key={k} className={`btn ${snap === k ? "primary" : ""}`} onClick={() => setSnap(k)}>{l}</button>
        ))}
      </div>
      <p className="muted small" style={{ marginTop: 6 }}>
        Beyaz tutamaçları sürükleyerek başlangıç ve bitişi ayarlayın, seçili alanı sürükleyerek kaydırın, boş yeri sürükleyerek gezinin.
        Dalgaya dokunmak dinleme imlecini (kırmızı) taşır. Sarı çizgiler otomatik önerileri, alttaki şerit sözleri gösterir.
      </p>
    </div>
  );
}
