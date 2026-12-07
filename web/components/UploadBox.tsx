"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { uploadFile } from "@/lib/upload";

type Item = { key: string; name: string; pct: number; note?: string; done?: string; error?: string; targetId?: number };

/** Birden çok dosyayı sırayla, parça parça yükler. Bağlantı koparsa kaldığı yerden devam eder. */
export default function UploadBox({ kind, title, accept, hint, linkBase, onUploaded }: {
  kind: "sarki" | "video"; title: string; accept: string; hint: string; linkBase: string; onUploaded: () => void;
}) {
  const [items, setItems] = useState<Item[]>([]);
  const input = useRef<HTMLInputElement>(null);

  const onFiles = async (files: FileList | null) => {
    if (!files?.length) return;
    const list = Array.from(files).map((f) => ({ f, key: `${f.name}:${f.size}:${f.lastModified}` }));
    setItems((prev) => [...list.map(({ f, key }) => ({ key, name: f.name, pct: 0 })), ...prev.filter((p) => !list.some((l) => l.key === p.key))]);
    if (input.current) input.current.value = "";
    for (const { f, key } of list) {
      const update = (patch: Partial<Item>) => setItems((prev) => prev.map((it) => (it.key === key ? { ...it, ...patch } : it)));
      try {
        const r = await uploadFile(f, kind, (pct, note) => update({ pct, note }));
        update({ pct: 100, note: undefined, targetId: r.hedef_id, done: r.tekrar ? r.mesaj : "Yüklendi, hazırlanıyor." });
        onUploaded();
      } catch (e) {
        update({ error: (e as Error).message, note: undefined });
      }
    }
  };

  const active = items.filter((i) => !i.done && !i.error).length;
  return (
    <div className="card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 style={{ margin: 0 }}>{title}</h2>
        <button className="btn primary" onClick={() => input.current?.click()}>Dosya seç</button>
      </div>
      <input ref={input} type="file" accept={accept} multiple hidden onChange={(e) => onFiles(e.target.files)} />
      <p className="muted small" style={{ marginBottom: 0 }}>{hint}</p>
      {active > 0 && <p className="small" style={{ color: "var(--warn)" }}>Yükleme sürerken bu sayfayı kapatmayın. Kapanırsa aynı dosyaları yeniden seçin; kaldığı yerden devam eder.</p>}
      {items.map((it) => (
        <div className="job" key={it.key}>
          <div className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}>
            <span className="small" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{it.name}</span>
            <span className="small muted">{Math.floor(it.pct)}%</span>
          </div>
          {!it.done && !it.error && <div className="bar"><div style={{ width: `${it.pct}%` }} /></div>}
          {it.note && <div className="small muted">{it.note}</div>}
          {it.done && <div className="small" style={{ color: "var(--ok)" }}>{it.done} {it.targetId && <Link href={`${linkBase}/${it.targetId}`} style={{ textDecoration: "underline" }}>Aç</Link>}</div>}
          {it.error && <div className="err">{it.error}</div>}
        </div>
      ))}
    </div>
  );
}
