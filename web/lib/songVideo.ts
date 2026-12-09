import { api } from "@/lib/api";
export type Idea = {
  baslik: string; fikir: string; format_adi: string; atmosfer: string; sahneler: string[]; renk_paleti: string; akis: string;
  ilk_saniye: string; kanca_yazisi: string; stil_adi: string; renk_havasi: string; gecis_olcu: number; hedef_kitle: string;
  neden_tutar: string; arama_kelimeleri: string[];
};
export type JobInfo = { id: number; durum: string; ilerleme: number; mesaj: string | null; hata: string | null; sira?: number | null } | null;
export type Settings = {
  gecis: "yok" | "2" | "4" | "8" | "16" | "yz"; renk_havasi: string; stil_id: number | null; soz_ayarlari: Record<string, unknown>;
  yazi_kullanimi: "soz" | "kanca" | "kanca_soz" | "yok"; kanca_tum_video: boolean; kurgu_yogunlugu: "otomatik" | "sakin" | "orta" | "hizli";
  efekt: string; hareket: string;
};
export type Plan = {
  renk?: string | null; efekt?: string | null; hareket?: string | null; stil?: string | null; kilitli?: string[];
};
export type QcIssue = { kod: string; seviye: "hata" | "uyari"; mesaj: string };
export type Quality = {
  gecti: boolean; sorunlar: QcIssue[]; olcumler: Record<string, unknown>; kapali: boolean; gecmis: { sorunlar: QcIssue[] }[];
} | null;
export type Item = {
  id: number; proje_id: number | null; sarki_id: number; sarki: string | null; baslangic: number; bitis: number; sure: number;
  icerik_turu: string; icerik_turu_adi: string; arac: string; arac_adi: string; model: string | null; fikir_sira: number | null;
  fikir: Idea; ayarlar: Partial<Settings>; durum: string;
  goruntuler: { id: number | string; kaynak: string; kullanici: string; sayfa: string; arama: string }[];
  bilgi: Record<string, unknown>; maliyet_usd: number; hata: string | null; not: string | null; karar_veren: string | null;
  olusturma: string | null; baslama: string | null; bitis_zamani: string | null; is: JobInfo;
  parti_id: number | null; plan: Plan; kalite: Quality; yeniden_uretim: number; nedenler: string[]; ai: AiInfo | null;
};
export type AiInfo = {
  model: string; sahne: number; hazir_sahne: number; suren: number; tahmin_usd: number; harcanan_usd: number;
  istemler: string[]; basarisiz: { sahne: number; hata: string | null }[];
};
export type Engine = { id: string; ad: string; acik: boolean; neden: string | null; ucretli: boolean; model?: string };
export type RunwayBudget = {
  bugun_usd: number; bu_ay_usd: number; ayrilan_usd: number; gunluk_limit_usd: number; aylik_limit_usd: number;
  parti_limit_usd: number; genel_bugun_usd: number; genel_gunluk_limit_usd: number; genel_aylik_limit_usd: number;
};
export type RunwayPlan = { model: string | null; model_adi?: string; toplam_usd: number; toplam_kredi: number; sahne: number; video: number; neden: string | null };

export const usd = (x: number) => `$${x.toFixed(2).replace(".", ",")}`;

/** Videoyu yeniden üretir. Runway videosuysa önce harcanacak tutarı sorar; onay verilmezse hiçbir şey yapmaz. */
export async function retryItem(it: Pick<Item, "id" | "arac">): Promise<boolean> {
  let q = "";
  if (it.arac === "runway") {
    const c = await api<{ usd: number; devam?: boolean }>(`/uretimler/${it.id}/tekrar-maliyet`);
    if (c.usd > 0) {
      const what = c.devam ? "Eksik sahneler Runway'de yeniden üretilecek (hazır sahnelere tekrar para ödenmez)." : "Aynı fikirden yeni bir Runway videosu üretilecek.";
      if (!confirm(`${what}\n\nYaklaşık ${usd(c.usd)} harcanacak. Onaylıyor musunuz?`)) return false;
      q = `?onay_usd=${c.usd}`;
    }
  }
  await api(`/uretimler/${it.id}/tekrar${q}`, { method: "POST" });
  return true;
}
export type Batch = {
  id: number; tur: "uretim" | "varyasyon"; proje_id: number | null; sarki_id: number; sarki: string | null;
  icerik_turu: string; icerik_turu_adi: string; arac: string; arac_adi: string; baslangic: number; bitis: number;
  istenen: number; istenen_fikirler: { fikir: string; adet: number }[]; durumlar: Record<string, number>;
  hazir_olan: number; biten: number; aktif: number; durum: "calisiyor" | "bitti" | "iptal"; olusturan: string | null;
  olusturma: string | null; uretimler?: Item[]; maliyet?: { harcanan_usd: number; ayrilan_usd: number };
};
export type Project = {
  id: number; sarki_id: number; sarki: string | null; baslangic: number; bitis: number; sure: number; durum: string;
  fikirler: Idea[]; sohbet: { rol: string; metin: string; zaman: string; sira?: number | null }[]; secili: number[];
  icerik_turu: "lyrics" | "ai_uretim"; kesit_id: number | null; hata: string | null; olusturma: string | null;
  ayarlar?: Settings; fikir_isi?: JobInfo; fikir_saglayici?: { tur: "yerel" | "claude"; model: string }; uretimler?: Item[];
  uretim_sayisi?: number; onay_bekleyen?: number; benzer_fikirler?: Record<string, number>;
};

export const STATUS_TR: Record<string, string> = {
  taslak: "Taslak", fikir_hazirlaniyor: "Yapay zekâ düşünüyor", fikir_hazir: "Fikir seçiliyor",
};
export const ITEM_STATUS_TR: Record<string, string> = {
  sirada: "Sırada", uretiliyor: "Üretiliyor", hazir: "Onay bekliyor", onaylandi: "Onaylandı", reddedildi: "Reddedildi",
  elendi: "Kalite kontrolden kaldı", hata: "Hata", iptal: "İptal edildi",
};
export const DIM_TR: Record<string, string> = { renk: "Renk", efekt: "Efekt", hareket: "Hareket", stil: "Söz stili" };

/** Plan satırı: "Gece mavisi · Film greni · Yavaş yakınlaşma · Daktilo" (kilitli olanlar 🔒). */
export function planText(p: Plan | undefined, withLyrics = true): string {
  if (!p) return "";
  const dims = withLyrics ? ["renk", "efekt", "hareket", "stil"] : ["renk", "efekt", "hareket"];
  return dims.map((d) => {
    const v = (p as Record<string, unknown>)[d] as string | null | undefined;
    return v ? `${p.kilitli?.includes(d) ? "🔒 " : ""}${v}` : "";
  }).filter(Boolean).join(" · ");
}
export const TYPE_TR: Record<string, string> = { lyrics: "Lyrics Video", ai_uretim: "AI Üretim Video" };
export const GECIS_TR: Record<string, string> = {
  yok: "Görüntü hiç değişmesin", "2": "2 ölçüde bir", "4": "4 ölçüde bir", "8": "8 ölçüde bir", "16": "16 ölçüde bir",
  yz: "Yapay zekâ karar versin",
};
export const YAZI_TR: Record<string, string> = {
  kanca_soz: "Kanca yazısı + sözler", soz: "Yalnızca sözler", kanca: "Yalnızca kanca / POV yazısı", yok: "Yazısız video",
};
