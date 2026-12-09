"use client";

import type { Quality } from "@/lib/songVideo";

/** Otomatik kalite kontrol sonucu: geçti / kaldı ve bulunan sorunlar (hatalar ve uyarılar). */
export default function QualityBadge({ q, open = false }: { q: Quality; open?: boolean }) {
  if (!q) return null;
  if (q.kapali) return <div className="muted small">Kalite kontrol kapalı</div>;
  const errors = q.sorunlar.filter((x) => x.seviye === "hata");
  const warns = q.sorunlar.filter((x) => x.seviye === "uyari");
  const head = q.gecti
    ? <span className="badge succeeded">✓ Kalite kontrol geçti{warns.length ? ` · ${warns.length} uyarı` : ""}</span>
    : <span className="badge failed">✗ Kalite kontrolden kaldı</span>;
  const redo = q.gecmis.length > (q.gecti ? 0 : 1) ? (
    <div className="muted small">Önceki deneme kontrolden kaldığı için otomatik olarak yeniden üretildi
      ({q.gecmis.flatMap((h) => h.sorunlar.filter((x) => x.seviye === "hata").map((x) => x.mesaj)).slice(0, 2).join("; ")}).</div>
  ) : null;
  if (!q.sorunlar.length) return <div className="small" style={{ marginTop: 4 }}>{head}{redo}</div>;
  return (
    <details className="small" style={{ marginTop: 4 }} open={open || !q.gecti}>
      <summary style={{ cursor: "pointer" }}>{head}</summary>
      <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
        {errors.map((x, i) => <li key={`e${i}`} className="err">{x.mesaj}</li>)}
        {warns.map((x, i) => <li key={`w${i}`} className="muted">⚠ {x.mesaj}</li>)}
      </ul>
      {redo}
    </details>
  );
}
