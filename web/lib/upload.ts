"use client";

import { api, ApiError } from "./api";

type Started = { id: string; alinan: number; parca_mb?: number };
export type UploadDone = { id: string; hedef_id: number; tekrar?: boolean; mesaj?: string; baslik?: string };

const key = (f: File, kind: string) => `yukleme:${kind}:${f.name}:${f.size}:${f.lastModified}`;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/**
 * Dosyayı parça parça yükler. Bağlantı koparsa bekleyip sunucuya kaldığı yeri sorar ve oradan devam eder.
 * Sayfa kapanıp aynı dosya yeniden seçilirse de kaldığı yerden devam eder.
 */
export async function uploadFile(
  file: File, kind: "sarki" | "video", onProgress: (pct: number, note?: string) => void, signal?: AbortSignal,
): Promise<UploadDone> {
  let id: string | null = null;
  let received = 0;
  let chunkMb = 8;
  try { id = localStorage.getItem(key(file, kind)); } catch {}
  if (id) {
    try {
      const st = await api<{ alinan: number; durum: string }>(`/yuklemeler/${id}`);
      if (st.durum !== "yukleniyor") id = null; else received = st.alinan;
    } catch { id = null; }
  }
  if (!id) {
    const st = await api<Started>("/yuklemeler", { method: "POST", json: { dosya_adi: file.name, boyut: file.size, tur: kind } });
    id = st.id; received = 0; chunkMb = st.parca_mb ?? 8;
    try { localStorage.setItem(key(file, kind), id); } catch {}
  }
  const chunk = Math.max(1, chunkMb) * 1024 * 1024;
  let failures = 0;
  while (received < file.size) {
    if (signal?.aborted) throw new Error("Yükleme durduruldu");
    onProgress((100 * received) / file.size);
    try {
      const res = await fetch(`/api/yuklemeler/${id}?baslangic=${received}`, {
        method: "PUT", body: file.slice(received, received + chunk), signal,
      });
      if (res.status === 409) {
        received = (await api<{ alinan: number }>(`/yuklemeler/${id}`)).alinan;
        continue;
      }
      if (!res.ok) throw new ApiError(res.status, (await res.json().catch(() => ({}))).detail ?? `Hata ${res.status}`);
      received = (await res.json()).alinan;
      failures = 0;
    } catch (e) {
      if (e instanceof ApiError && e.status < 500) throw e;
      if (signal?.aborted) throw new Error("Yükleme durduruldu");
      failures += 1;
      const wait = Math.min(30000, 1000 * 2 ** Math.min(failures, 5));
      onProgress((100 * received) / file.size, `Bağlantı sorunu, ${Math.round(wait / 1000)} sn sonra kaldığı yerden devam edilecek…`);
      await sleep(wait);
      try { received = (await api<{ alinan: number }>(`/yuklemeler/${id}`)).alinan; } catch {}
    }
  }
  onProgress(100, "Kontrol ediliyor…");
  const done = await api<UploadDone>(`/yuklemeler/${id}/tamamla`, { method: "POST" });
  try { localStorage.removeItem(key(file, kind)); } catch {}
  return done;
}
