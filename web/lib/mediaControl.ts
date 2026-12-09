"use client";

// Site genelinde tek medya kuralı: bir video ya da ses başladığında çalan diğer her şey durur;
// sayfa değişince de hiçbir şey arka planda çalmaya devam etmez.
// Sayfadaki <video>/<audio> öğeleri belge düzeyinde yakalanır. Sayfada olmayan öğeler
// (ör. dalga editörünün kendi ses öğesi) registerMedia ile eklenir.

const playing = new Set<HTMLMediaElement>();
let installed = false;

function started(el: HTMLMediaElement) {
  for (const m of [...playing]) if (m !== el) { m.pause(); playing.delete(m); }
  document.querySelectorAll<HTMLMediaElement>("video, audio").forEach((m) => { if (m !== el && !m.paused) m.pause(); });
  playing.add(el);
}

function stopped(el: HTMLMediaElement) { playing.delete(el); }

export function installMediaControl() {
  if (installed || typeof document === "undefined") return;
  installed = true;
  // Medya olayları kabarcıklanmaz; yakalama aşamasında belge düzeyinde dinlenir.
  document.addEventListener("play", (e) => { if (e.target instanceof HTMLMediaElement) started(e.target); }, true);
  document.addEventListener("pause", (e) => { if (e.target instanceof HTMLMediaElement) stopped(e.target); }, true);
  document.addEventListener("ended", (e) => { if (e.target instanceof HTMLMediaElement) stopped(e.target); }, true);
}

export function registerMedia(el: HTMLMediaElement): () => void {
  const p = () => started(el);
  const s = () => stopped(el);
  el.addEventListener("play", p);
  el.addEventListener("pause", s);
  el.addEventListener("ended", s);
  return () => {
    el.removeEventListener("play", p); el.removeEventListener("pause", s); el.removeEventListener("ended", s);
    if (!el.paused) el.pause();
    playing.delete(el);
  };
}

// Sayfadan kaldırılmış ama hâlâ çalan öğeler de dahil hepsini durdurur.
export function pauseAll() {
  for (const m of [...playing]) m.pause();
  playing.clear();
  if (typeof document !== "undefined")
    document.querySelectorAll<HTMLMediaElement>("video, audio").forEach((m) => { if (!m.paused) m.pause(); });
}
