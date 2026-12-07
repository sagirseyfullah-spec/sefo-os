"use client";

import { useCallback, useEffect, useState } from "react";

// Veriyi belirli aralıklarla yeniler (ör. iş durumları canlı görünsün).
export function usePoll<T>(load: () => Promise<T>, ms = 3000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = useCallback(async () => {
    try { setData(await load()); setError(null); } catch (e) { setError((e as Error).message); }
  }, [load]);
  useEffect(() => {
    refresh();
    const t = setInterval(refresh, ms);
    return () => clearInterval(t);
  }, [refresh, ms]);
  return { data, error, refresh };
}
