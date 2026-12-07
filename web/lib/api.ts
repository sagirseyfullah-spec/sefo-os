"use client";

const NAME_KEY = "sefo_ad";

export function getName(): string {
  try { return localStorage.getItem(NAME_KEY) ?? ""; } catch { return ""; }
}
export function setName(v: string) {
  try { localStorage.setItem(NAME_KEY, v); } catch { /* tarayıcı izin vermiyorsa yok say */ }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = { ...(init.headers as Record<string, string>) };
  const name = getName();
  if (name) headers["x-sefo-ad"] = encodeURIComponent(name);
  let body = init.body;
  if (init.json !== undefined) {
    headers["content-type"] = "application/json";
    body = JSON.stringify(init.json);
  }
  const res = await fetch(`/api${path}`, { ...init, headers, body, cache: "no-store" });
  if (!res.ok) {
    let msg = `Hata ${res.status}`;
    try { const j = await res.json(); if (j?.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    if (res.status === 404 && path !== "/erisim/kontrol") msg = "Bulunamadı ya da erişim bağlantısı geçersiz.";
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

export const fmtUsd = (n: number) => `$${n.toFixed(2)}`;
export const fmtDate = (s: string | null) => (s ? new Date(s).toLocaleString("tr-TR") : "—");
export const fmtDur = (s: number | null) => {
  if (s == null) return "—";
  const t = Math.round(s);
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
};
