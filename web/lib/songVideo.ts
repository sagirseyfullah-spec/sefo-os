export type Idea = { baslik: string; format_adi: string; kanca_yazisi: string; neden_tutar: string; gorsel_tarif: string;
                     arama_kelimeleri: string[]; kesme_vurus: number; stil_adi: string };
export type JobInfo = { id: number; durum: string; ilerleme: number; mesaj: string | null; hata: string | null } | null;
export type SongVideo = {
  id: number; sarki_id: number; sarki: string | null; baslangic: number; bitis: number; sure: number; durum: string;
  fikirler: Idea[]; sohbet: { rol: string; metin: string; zaman: string }[]; konsept: Idea | null;
  stil_id: number | null; goruntuler: { id: number; kaynak: string; kullanici: string; sayfa: string; arama: string }[];
  bilgi: Record<string, unknown>; hata: string | null; not: string | null; karar_veren: string | null; olusturma: string | null;
  fikir_isi?: JobInfo; fikir_saglayici?: { tur: "yerel" | "claude"; model: string }; uretim_isi?: JobInfo;
};

export const STATUS_TR: Record<string, string> = {
  taslak: "Taslak", fikir_hazirlaniyor: "Yapay zekâ düşünüyor", fikir_hazir: "Fikir seçiliyor", uretiliyor: "Video hazırlanıyor",
  hazir: "Onay bekliyor", onaylandi: "Onaylandı", reddedildi: "Reddedildi", hata: "Hata",
};
