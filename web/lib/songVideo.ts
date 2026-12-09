export type Idea = {
  baslik: string; fikir: string; format_adi: string; atmosfer: string; sahneler: string[]; renk_paleti: string; akis: string;
  ilk_saniye: string; kanca_yazisi: string; stil_adi: string; renk_havasi: string; gecis_olcu: number; hedef_kitle: string;
  neden_tutar: string; arama_kelimeleri: string[];
};
export type JobInfo = { id: number; durum: string; ilerleme: number; mesaj: string | null; hata: string | null; sira?: number | null } | null;
export type Settings = {
  gecis: "yok" | "2" | "4" | "8" | "16" | "yz"; renk_havasi: string; stil_id: number | null; soz_ayarlari: Record<string, unknown>;
  yazi_kullanimi: "soz" | "kanca" | "kanca_soz" | "yok"; kanca_tum_video: boolean; kurgu_yogunlugu: "otomatik" | "sakin" | "orta" | "hizli";
};
export type Item = {
  id: number; proje_id: number | null; sarki_id: number; sarki: string | null; baslangic: number; bitis: number; sure: number;
  icerik_turu: string; icerik_turu_adi: string; arac: string; arac_adi: string; model: string | null; fikir_sira: number | null;
  fikir: Idea; ayarlar: Partial<Settings>; durum: string;
  goruntuler: { id: number; kaynak: string; kullanici: string; sayfa: string; arama: string }[];
  bilgi: Record<string, unknown>; maliyet_usd: number; hata: string | null; not: string | null; karar_veren: string | null;
  olusturma: string | null; baslama: string | null; bitis_zamani: string | null; is: JobInfo;
};
export type Project = {
  id: number; sarki_id: number; sarki: string | null; baslangic: number; bitis: number; sure: number; durum: string;
  fikirler: Idea[]; sohbet: { rol: string; metin: string; zaman: string; sira?: number | null }[]; secili: number[];
  icerik_turu: "lyrics" | "ai_uretim"; kesit_id: number | null; hata: string | null; olusturma: string | null;
  ayarlar?: Settings; fikir_isi?: JobInfo; fikir_saglayici?: { tur: "yerel" | "claude"; model: string }; uretimler?: Item[];
  uretim_sayisi?: number; onay_bekleyen?: number;
};

export const STATUS_TR: Record<string, string> = {
  taslak: "Taslak", fikir_hazirlaniyor: "Yapay zekâ düşünüyor", fikir_hazir: "Fikir seçiliyor",
};
export const ITEM_STATUS_TR: Record<string, string> = {
  sirada: "Sırada", uretiliyor: "Üretiliyor", hazir: "Onay bekliyor", onaylandi: "Onaylandı", reddedildi: "Reddedildi",
  hata: "Hata", iptal: "İptal edildi",
};
export const TYPE_TR: Record<string, string> = { lyrics: "Lyrics Video", ai_uretim: "AI Üretim Video" };
export const GECIS_TR: Record<string, string> = {
  yok: "Görüntü hiç değişmesin", "2": "2 ölçüde bir", "4": "4 ölçüde bir", "8": "8 ölçüde bir", "16": "16 ölçüde bir",
  yz: "Yapay zekâ karar versin",
};
export const YAZI_TR: Record<string, string> = {
  kanca_soz: "Kanca yazısı + sözler", soz: "Yalnızca sözler", kanca: "Yalnızca kanca / POV yazısı", yok: "Yazısız video",
};
