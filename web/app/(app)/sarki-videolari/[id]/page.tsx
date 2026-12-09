"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";
import { GECIS_TR, ITEM_STATUS_TR, STATUS_TR, TYPE_TR, YAZI_TR, planText, retryItem, usd, type Engine, type Idea, type Item, type JobInfo, type Project, type RunwayBudget, type RunwayPlan, type Settings } from "@/lib/songVideo";
import QualityBadge from "@/components/QualityBadge";
import { ANIM_TR, POS_TR, StylePreview, styleOptions, type Preset } from "@/components/LyricStyleEditor";

function JobBar({ j, label }: { j: JobInfo | undefined; label: string }) {
  if (!j || !["queued", "running"].includes(j.durum)) return null;
  return (
    <div className="job" style={{ margin: "8px 0" }}>
      <div className="small">{label}: {j.mesaj ?? (j.durum === "queued" ? "sırada" : "çalışıyor")}</div>
      <div className="bar"><div style={{ width: `${Math.max(3, j.ilerleme)}%` }} /></div>
    </div>
  );
}

const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

function IdeaEditor({ v, i, styles, moods, onDone }: { v: Project; i: number; styles: Preset[]; moods: Preset[]; onDone: () => void }) {
  const [c, setC] = useState<Idea>(v.fikirler[i]);
  const [kw, setKw] = useState(v.fikirler[i].arama_kelimeleri.join(", "));
  const [sc, setSc] = useState(v.fikirler[i].sahneler.join("\n"));
  const [err, setErr] = useState("");
  const t = (k: keyof Idea, label: string, area = false, max?: number) => (
    <div style={{ marginBottom: 8 }}>
      <div className="small muted">{label}</div>
      {area
        ? <textarea className="input" rows={2} value={String(c[k] ?? "")} onChange={(e) => setC({ ...c, [k]: e.target.value })} />
        : <input className="input" maxLength={max} value={String(c[k] ?? "")} onChange={(e) => setC({ ...c, [k]: e.target.value })} />}
    </div>
  );
  const save = async () => {
    try {
      await api(`/sarki-videolari/${v.id}/fikirler/${i}`, { method: "PUT", json: {
        ...c, arama_kelimeleri: kw.split(",").map((x) => x.trim()).filter(Boolean), sahneler: lines(sc) } });
      onDone();
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div style={{ marginTop: 8 }}>
      {t("baslik", "Konsept adı")}
      {t("fikir", "Kreatif fikir", true)}
      {t("kanca_yazisi", "Kanca yazısı (boş bırakılabilir)", false, 90)}
      {t("ilk_saniye", "İlk saniyelerde dikkat çekme")}
      {t("atmosfer", "Görsel atmosfer", true)}
      <div style={{ marginBottom: 8 }}><div className="small muted">Sahneler (her satıra bir tane)</div>
        <textarea className="input" rows={3} value={sc} onChange={(e) => setSc(e.target.value)} /></div>
      <div style={{ marginBottom: 8 }}><div className="small muted">Görüntü arama kelimeleri (İngilizce, virgülle)</div>
        <input className="input" value={kw} onChange={(e) => setKw(e.target.value)} placeholder="rain window night, city lights" /></div>
      {t("akis", "Hikâye / görsel akış", true)}
      {t("renk_paleti", "Renk paleti")}
      {t("hedef_kitle", "Hedef kitle")}
      {t("neden_tutar", "Neden paylaşılır", true)}
      <div className="row" style={{ marginBottom: 8 }}>
        <label className="small">Söz stili <select className="input" value={c.stil_adi} onChange={(e) => setC({ ...c, stil_adi: e.target.value })}>
          {styles.map((s) => <option key={s.id}>{s.name}</option>)}</select></label>
        <label className="small">Renk havası <select className="input" value={c.renk_havasi} onChange={(e) => setC({ ...c, renk_havasi: e.target.value })}>
          {moods.map((s) => <option key={s.id}>{s.name}</option>)}</select></label>
        <label className="small">Görüntü değişimi <select className="input" value={c.gecis_olcu} onChange={(e) => setC({ ...c, gecis_olcu: Number(e.target.value) })}>
          {[0, 2, 4, 8, 16].map((n) => <option key={n} value={n}>{n === 0 ? "hiç değişmesin" : `${n} ölçüde bir`}</option>)}</select></label>
      </div>
      {err && <div className="err small">{err}</div>}
      <div className="row"><button className="btn primary" onClick={save}>Kaydet</button><button className="btn" onClick={onDone}>Vazgeç</button></div>
    </div>
  );
}

function IdeaCard({ v, i, busy, styles, moods, refresh, on, onToggle }: { v: Project; i: number; busy: boolean; styles: Preset[]; moods: Preset[];
  refresh: () => void; on: boolean; onToggle: () => void }) {
  const f = v.fikirler[i];
  const [edit, setEdit] = useState(false);
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const working = busy && v.fikir_isi?.sira === i;
  const redo = async () => {
    try { await api(`/sarki-videolari/${v.id}/fikir`, { method: "POST", json: { mesaj: note, sira: i } }); setNote(""); refresh(); }
    catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="card" style={{ padding: 12, outline: on ? "2px solid #c0c0c0" : undefined, opacity: working ? 0.6 : 1 }}>
      <label className="row" style={{ cursor: "pointer", alignItems: "flex-start" }}>
        <input type="checkbox" checked={on} onChange={onToggle} disabled={busy} style={{ width: 20, height: 20, marginTop: 2 }} />
        <span style={{ flex: 1 }}><strong>{i + 1}. {f.baslik || "(adsız)"}</strong>
          <div className="muted small">{[f.format_adi, f.stil_adi, f.renk_havasi, f.gecis_olcu === 0 ? "görüntü değişmez" : `${f.gecis_olcu} ölçüde bir değişir`].filter(Boolean).join(" · ")}</div></span>
      </label>
      {working && <p className="small">Bu fikir yeniden yazılıyor…</p>}
      {v.benzer_fikirler?.[String(i)] !== undefined && (
        <p className="small" style={{ color: "var(--warn)", margin: "4px 0" }}>⚠ {v.benzer_fikirler[String(i)] + 1}. fikre çok benziyor; ikisini birden üretirseniz videolar birbirine benzeyebilir. Bu fikri yeniden üretebilirsiniz.</p>)}
      {!edit && (
        <div className="small" style={{ marginTop: 6 }}>
          {f.fikir && <p style={{ margin: "4px 0" }}>{f.fikir}</p>}
          {f.kanca_yazisi && <p style={{ margin: "4px 0" }}><strong>Kanca:</strong> “{f.kanca_yazisi}”</p>}
          {f.ilk_saniye && <p style={{ margin: "4px 0" }}><strong>İlk saniye:</strong> {f.ilk_saniye}</p>}
          {f.atmosfer && <p style={{ margin: "4px 0" }}><strong>Atmosfer:</strong> {f.atmosfer}{f.renk_paleti ? ` · ${f.renk_paleti}` : ""}</p>}
          {f.sahneler.length > 0 && <p style={{ margin: "4px 0" }}><strong>Sahneler:</strong> {f.sahneler.join(" → ")}</p>}
          {f.akis && <p style={{ margin: "4px 0" }}><strong>Akış:</strong> {f.akis}</p>}
          {f.hedef_kitle && <p style={{ margin: "4px 0" }}><strong>Kime:</strong> {f.hedef_kitle}</p>}
          {f.neden_tutar && <p className="muted" style={{ margin: "4px 0" }}>{f.neden_tutar}</p>}
          <p className="muted" style={{ margin: "4px 0" }}>Görüntü araması: {f.arama_kelimeleri.join(", ") || "—"}</p>
        </div>
      )}
      {edit ? <IdeaEditor v={v} i={i} styles={styles} moods={moods} onDone={() => { setEdit(false); refresh(); }} /> : (
        <>
          <div className="row" style={{ marginTop: 6 }}>
            <input className="input" style={{ flex: 1, minWidth: 160 }} placeholder="Bu fikir için yorum (ör. daha karanlık olsun)" value={note} onChange={(e) => setNote(e.target.value)} disabled={busy} />
            <button className="btn" disabled={busy} onClick={redo}>{note.trim() ? "Bu fikri düzelt" : "Bu fikri yeniden üret"}</button>
            <button className="btn" disabled={busy} onClick={() => setEdit(true)}>Elle düzenle</button>
          </div>
          {err && <div className="err small">{err}</div>}
        </>
      )}
    </div>
  );
}

// Renk seçici sürüklenirken her ara renk için kayıt göndermez: seçim durduktan kısa süre sonra tek kayıt.
function ColorField({ value, onSave }: { value: string; onSave: (x: string) => void }) {
  const [cur, setCur] = useState(value);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => { setCur(value); }, [value]);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  return <input type="color" value={cur} onChange={(e) => {
    const x = e.target.value; setCur(x);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => { if (x !== value) onSave(x); }, 600);
  }} />;
}

function SettingsCard({ v, styles, moods, effects, motions, refresh }: { v: Project; styles: Preset[]; moods: Preset[]; effects: Preset[];
  motions: Preset[]; refresh: () => void }) {
  const st = v.ayarlar!;
  const [opts, setOpts] = useState<{ yazi_tipleri: string[]; animasyonlar: string[]; konumlar: string[] } | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { styleOptions().then(setOpts).catch(() => {}); }, []);
  const set = async (patch: Partial<Settings>) => {
    try { await api(`/sarki-videolari/${v.id}`, { method: "PATCH", json: { ayarlar: patch } }); refresh(); setErr(""); }
    catch (e) { setErr((e as Error).message); }
  };
  const lyrics = v.icerik_turu === "lyrics";
  const firstSel = v.secili.length ? v.fikirler[v.secili[0]] : v.fikirler[0];
  const base = styles.find((s) => s.id === st.stil_id) ?? styles.find((s) => s.name === firstSel?.stil_adi) ?? styles[0];
  const ov = st.soz_ayarlari ?? {};
  const params = { ...(base?.params ?? {}), ...ov };
  const setOv = (k: string, val: unknown) => set({ soz_ayarlari: { ...ov, [k]: val } });
  const yaziOpts = lyrics ? ["kanca_soz", "soz"] : ["kanca", "kanca_soz", "soz", "yok"];
  const showsLyrics = ["soz", "kanca_soz"].includes(st.yazi_kullanimi);
  const sel = (label: string, value: string, options: [string, string][], onChange: (x: string) => void) => (
    <div className="field"><label>{label}</label>
      <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></div>
  );
  return (
    <div className="card">
      <h2>{TYPE_TR[v.icerik_turu]} ayarları</h2>
      <p className="muted small">Burada belirli bir değer seçerseniz o değer <strong>kilitlenir</strong>: bu taslaktan üretilen tüm videolarda aynı kalır. “Otomatik” bıraktıklarınız çeşitlenir: ilk video fikrin önerisine uyar, aynı fikirden üretilen diğer videolar farklı renk, efekt, kamera hareketi ve söz stiliyle hazırlanır.</p>
      {sel("Görüntü değişimi", st.gecis, Object.entries(GECIS_TR), (x) => set({ gecis: x as Settings["gecis"] }))}
      {!lyrics && sel("Kurgu yoğunluğu (görüntü değişimi yapay zekâdaysa)", st.kurgu_yogunlugu,
        [["otomatik", "Otomatik (fikre göre)"], ["sakin", "Sakin (8 ölçü)"], ["orta", "Orta (4 ölçü)"], ["hizli", "Hızlı (2 ölçü)"]],
        (x) => set({ kurgu_yogunlugu: x as Settings["kurgu_yogunlugu"] }))}
      {sel("Renk ve atmosfer", st.renk_havasi, [["otomatik", "Otomatik (her videoda farklı)"], ...moods.map((m) => [m.name, `🔒 ${m.name}`] as [string, string])], (x) => set({ renk_havasi: x }))}
      {sel("Efekt", st.efekt ?? "otomatik", [["otomatik", "Otomatik (her videoda farklı)"], ...effects.map((m) => [m.name, `🔒 ${m.name}`] as [string, string])], (x) => set({ efekt: x }))}
      {sel("Kamera hareketi", st.hareket ?? "otomatik", [["otomatik", "Otomatik (her videoda farklı)"], ...motions.map((m) => [m.name, `🔒 ${m.name}`] as [string, string])], (x) => set({ hareket: x }))}
      {sel("Ekrandaki yazı", st.yazi_kullanimi, yaziOpts.map((k) => [k, YAZI_TR[k]] as [string, string]), (x) => set({ yazi_kullanimi: x as Settings["yazi_kullanimi"] }))}
      {!lyrics && ["kanca", "kanca_soz"].includes(st.yazi_kullanimi) && (
        <div className="field"><label>Kanca / POV yazısı videonun tamamında kalsın</label>
          <input type="checkbox" checked={st.kanca_tum_video} onChange={(e) => set({ kanca_tum_video: e.target.checked })} /></div>)}
      {showsLyrics && (
        <>
          {sel("Söz stili", st.stil_id ? String(st.stil_id) : "", [["", "Otomatik (her videoda farklı)"], ...styles.map((s) => [String(s.id), `🔒 ${s.name}`] as [string, string])],
            (x) => set({ stil_id: x ? Number(x) : null }))}
          <div className="row" style={{ alignItems: "flex-start", gap: 16, marginTop: 8 }}>
            {base && <StylePreview params={params} kanca={["kanca", "kanca_soz"].includes(st.yazi_kullanimi) ? firstSel?.kanca_yazisi : ""} width={150} />}
            <div style={{ flex: 1, minWidth: 220 }}>
              <div className="small muted">Bu videoya özel değişiklikler (stilin üzerine yazar)</div>
              {opts && (
                <>
                  {sel("Yazı tipi", String(params.yazi_tipi ?? ""), opts.yazi_tipleri.map((x) => [x, x] as [string, string]), (x) => setOv("yazi_tipi", x))}
                  <div className="field"><label>Yazı boyutu (% ekran)</label>
                    <input className="input" type="number" step="0.1" min="2" max="9" key={`b-${String(params.boyut_yuzde)}`} defaultValue={Number(params.boyut_yuzde ?? 4.4)}
                      onBlur={(e) => setOv("boyut_yuzde", Number(e.target.value))} /></div>
                  <div className="field"><label>Yazı rengi</label>
                    <ColorField value={String(params.renk ?? "#ffffff")} onSave={(x) => setOv("renk", x)} /></div>
                  <div className="field"><label>Vurgu rengi</label>
                    <ColorField value={String(params.vurgu_rengi ?? "#ffffff")} onSave={(x) => setOv("vurgu_rengi", x)} /></div>
                  {sel("Konum", String(params.konum ?? "otomatik"), opts.konumlar.map((x) => [x, POS_TR[x] ?? x] as [string, string]), (x) => setOv("konum", x))}
                  {sel("Animasyon", String(params.animasyon ?? "yok"), opts.animasyonlar.map((x) => [x, ANIM_TR[x] ?? x] as [string, string]), (x) => setOv("animasyon", x))}
                </>
              )}
              {Object.keys(ov).length > 0 && <button className="btn" style={{ marginTop: 8 }} onClick={() => set({ soz_ayarlari: {} })}>Stilin kendi ayarlarına dön</button>}
            </div>
          </div>
        </>
      )}
      {err && <div className="err small">{err}</div>}
    </div>
  );
}

function ProduceCard({ v, busy, refresh }: { v: Project; busy: boolean; refresh: () => void }) {
  // counts[motor][fikir] = adet. Varsayılan: her seçili fikirden 1 telifsiz video.
  const [counts, setCounts] = useState<Record<string, Record<number, number>>>({});
  const [engines, setEngines] = useState<Engine[]>([]);
  const [budget, setBudget] = useState<RunwayBudget | null>(null);
  const [plan, setPlan] = useState<RunwayPlan | null>(null);
  const [msg, setMsg] = useState("");
  const [sending, setSending] = useState(false);
  const [batchId, setBatchId] = useState<number | null>(null);
  // Aynı tıklama iki kez gönderilse (çift tıklama, bağlantı tekrarı) sunucu ikinci bir parti açmaz.
  const key = useRef<string>("");
  useEffect(() => {
    api<{ motorlar: Engine[]; runway_butce: RunwayBudget }>("/uretim-motorlari")
      .then((r) => { setEngines(r.motorlar); setBudget(r.runway_butce); }).catch(() => {});
  }, []);
  const n = (e: string, i: number) => counts[e]?.[i] ?? (e === "telifsiz" ? 1 : 0);
  const set = (e: string, i: number, x: number) => setCounts({ ...counts, [e]: { ...(counts[e] ?? {}), [i]: Math.max(0, Math.min(10, x || 0)) } });
  const shown = engines.length ? engines : [{ id: "telifsiz", ad: "Telifsiz (Pixabay, ücretsiz)", acik: true, neden: null, ucretli: false }];
  const active = shown.filter((e) => e.acik);
  const body = () => Object.fromEntries(active.map((e) => [e.id, Object.fromEntries(v.secili.map((i) => [String(i), n(e.id, i)]))]));
  const perEngine = Object.fromEntries(active.map((e) => [e.id, v.secili.reduce((t, i) => t + n(e.id, i), 0)]));
  const total = Object.values(perEngine).reduce((a, b) => a + b, 0);
  const rwCount = perEngine.runway ?? 0;
  const sig = JSON.stringify([body(), v.baslangic, v.bitis]);
  useEffect(() => {
    if (!rwCount) { setPlan(null); return; }
    const t = setTimeout(() => {
      api<{ runway: RunwayPlan | null }>(`/sarki-videolari/${v.id}/maliyet`, { method: "POST", json: { motor_adetleri: JSON.parse(sig)[0] } })
        .then((r) => setPlan(r.runway)).catch((e) => setPlan({ model: null, toplam_usd: 0, toplam_kredi: 0, sahne: 0, video: rwCount, neden: (e as Error).message }));
    }, 300);
    return () => clearTimeout(t);
  }, [sig, rwCount, v.id]);
  const blocked = rwCount > 0 && (!plan || !!plan.neden);
  const go = async () => {
    if (sending) return;
    if (rwCount > 0) {
      if (!plan || plan.neden) return;
      const ok = confirm(`${rwCount} Runway videosu üretilecek (${plan.model_adi ?? plan.model}, toplam ${plan.sahne} sahne).\n\n` +
        `Yaklaşık ${usd(plan.toplam_usd)} harcanacak (Runway hesabınızdaki krediden). Başarısız sahneler en fazla Ayarlar'daki sayı kadar yeniden denenir; ` +
        `limitleri aşacaksa durur.\n\nOnaylıyor musunuz?`);
      if (!ok) return;
    }
    setSending(true); setMsg(""); setBatchId(null);
    if (!key.current) key.current = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
    try {
      const r = await api<{ toplam: number; parti_id: number }>(`/sarki-videolari/${v.id}/uret`, { method: "POST",
        json: { motor_adetleri: body(), istek_anahtari: key.current, ...(rwCount > 0 && plan ? { onaylanan_tutar_usd: plan.toplam_usd } : {}) } });
      key.current = "";
      setBatchId(r.parti_id);
      setMsg(`✓ ${r.toplam} video sıraya alındı. Siteyi kapatabilirsiniz; üretim sunucuda sürer, bitenler kalite kontrolden geçip Onay Merkezi'ne düşer.`); refresh();
    } catch (e) { key.current = ""; setMsg((e as Error).message); }
    setSending(false);
  };
  return (
    <div className="card">
      <h2>Üretim</h2>
      {!v.secili.length && <p className="muted small">Üretmek için yukarıdan en az bir fikir seçin (birden fazla seçebilirsiniz).</p>}
      {v.secili.length > 0 && (
        <>
          <div className="small muted" style={{ marginBottom: 6 }}>Her fikirden hangi araçla kaç video?</div>
          <div style={{ overflowX: "auto" }}>
            <table className="small" style={{ borderCollapse: "collapse", width: "100%" }}>
              <thead><tr>
                <th style={{ textAlign: "left", padding: "4px 6px" }}>Fikir</th>
                {active.map((e) => <th key={e.id} style={{ padding: "4px 6px", fontWeight: 600 }}>{e.id === "telifsiz" ? "Telifsiz" : e.id === "runway" ? "Runway 💲" : e.id === "arsiv" ? "Runway arşivi (ücretsiz)" : e.ad}</th>)}
              </tr></thead>
              <tbody>{v.secili.map((i) => (
                <tr key={i}>
                  <td style={{ padding: "4px 6px" }}>{i + 1}. {v.fikirler[i]?.baslik}</td>
                  {active.map((e) => (
                    <td key={e.id} style={{ padding: "4px 6px", textAlign: "center" }}>
                      <input className="input" aria-label={`${v.fikirler[i]?.baslik} ${e.ad} adet`} type="number" min={0} max={10} style={{ width: 64 }}
                        value={n(e.id, i)} onChange={(ev) => set(e.id, i, Number(ev.target.value))} />
                    </td>))}
                </tr>))}</tbody>
            </table>
          </div>
          {shown.filter((e) => !e.acik).map((e) => <div key={e.id} className="muted small">• {e.ad}: {e.neden}</div>)}
          <div className="card" style={{ padding: 10, marginTop: 10, background: "transparent" }}>
            <div className="small"><strong>Özet:</strong> toplam <strong>{total}</strong> video
              {active.map((e) => perEngine[e.id] ? ` · ${e.id === "telifsiz" ? "Telifsiz" : e.id === "runway" ? "Runway" : e.id === "arsiv" ? "Runway arşivi" : e.ad}: ${perEngine[e.id]}` : "").join("")}</div>
            {rwCount === 0 && <div className="small">Tahmini maliyet <strong>$0,00</strong> (telifsiz görüntüler ücretsiz)</div>}
            {rwCount > 0 && !plan && <div className="small muted">Runway tutarı hesaplanıyor…</div>}
            {rwCount > 0 && plan && !plan.neden && (
              <div className="small">Runway: <strong>{plan.model_adi ?? plan.model}</strong> · {plan.sahne} sahne · tahmini <strong>{usd(plan.toplam_usd)}</strong>
                {budget && <span className="muted"> · bugün harcanan {usd(budget.bugun_usd)} / {usd(budget.gunluk_limit_usd)}, ayrılmış {usd(budget.ayrilan_usd)}</span>}</div>)}
            {rwCount > 0 && plan?.neden && <div className="err small">Runway ile başlatılamaz: {plan.neden}</div>}
          </div>
          <p className="muted small">Aynı fikirden birden fazla video istenirse her biri farklı görüntüler ve (kilitlemediğiniz) farklı renk, efekt, kamera hareketi ve söz stiliyle hazırlanır.
            {rwCount > 0 && " Runway videolarında sanatçı taklidi istenmez; Runway'in sesi kullanılmaz, şarkının orijinal sesi çalar."}</p>
          <button className="btn primary" disabled={busy || sending || total === 0 || blocked} onClick={go}>
            {sending ? "Gönderiliyor…" : rwCount > 0 && plan && !plan.neden ? `${total} videoyu üret (~${usd(plan.toplam_usd)})` : `${total} videoyu üret`}</button>
        </>
      )}
      {msg && <p className="small">{msg}{batchId && <> <Link href="/uretim-merkezi">Üretim Merkezi&apos;nde izle →</Link></>}</p>}
    </div>
  );
}

function AiLine({ ai }: { ai: NonNullable<Item["ai"]> }) {
  return (
    <div className="muted small">
      Runway {ai.model} · sahne {ai.hazir_sahne}/{ai.sahne}{ai.suren ? ` (${ai.suren} sürüyor)` : ""} · harcanan {usd(ai.harcanan_usd)}
      {ai.harcanan_usd < ai.tahmin_usd ? ` / ayrılan ${usd(ai.tahmin_usd)}` : ""}
      {ai.basarisiz.length > 0 && ` · ${ai.basarisiz.length} başarısız deneme`}
      <details><summary>Sahne istemleri</summary>{ai.istemler.map((p, k) => <div key={k}>{k + 1}. {p}</div>)}</details>
    </div>
  );
}

function ItemRow({ it, refresh }: { it: Item; refresh: () => void }) {
  const [err, setErr] = useState("");
  const act = async (path: string, method = "POST") => {
    try { await api(`/uretimler/${it.id}${path}`, { method }); refresh(); } catch (e) { setErr((e as Error).message); }
  };
  const retry = async () => {
    try { if (await retryItem(it)) refresh(); } catch (e) { setErr((e as Error).message); }
  };
  const done = ["hazir", "onaylandi", "reddedildi"].includes(it.durum);
  return (
    <div className="card" style={{ padding: 10 }}>
      <div className="row" style={{ alignItems: "flex-start" }}>
        {done || it.durum === "elendi"
          ? <video src={`/api/uretimler/${it.id}/video`} poster={`/api/uretimler/${it.id}/kucuk-resim`} controls playsInline preload="none"
              style={{ width: 140, aspectRatio: "9 / 16", background: "#000", borderRadius: 8 }} />
          : <div style={{ width: 140, aspectRatio: "9 / 16", background: "#1b1b1e", borderRadius: 8 }} />}
        <div style={{ flex: 1, minWidth: 160 }}>
          <div className="small"><span className="badge">{ITEM_STATUS_TR[it.durum] ?? it.durum}</span> <strong>{it.fikir.baslik}</strong></div>
          <div className="muted small">{it.arac_adi} · {GECIS_TR[String(it.ayarlar.gecis ?? "yz")] ?? ""}{it.bilgi.dongu ? " · döngülü tek görüntü" : ""}</div>
          <div className="muted small">{planText(it.plan, ["soz", "kanca_soz"].includes(String(it.ayarlar.yazi_kullanimi ?? "kanca_soz")))}</div>
          {it.ai && <AiLine ai={it.ai} />}
          {it.durum === "sirada" && it.yeniden_uretim > 0 && <div className="muted small">Kalite kontrolden kaldı; farklı görüntülerle yeniden üretilecek.</div>}
          {(done || it.durum === "elendi") && <QualityBadge q={it.kalite} />}
          {it.is && ["queued", "running"].includes(it.is.durum) && (
            <div className="job"><div className="small">{it.is.mesaj ?? (it.is.durum === "queued" ? "sırada" : "çalışıyor")}</div>
              <div className="bar"><div style={{ width: `${Math.max(3, it.is.ilerleme)}%` }} /></div></div>)}
          {it.durum === "hata" && <div className="err small">{it.is?.hata ?? it.hata ?? "Üretilemedi"}</div>}
          {err && <div className="err small">{err}</div>}
          <div className="row" style={{ marginTop: 6 }}>
            {["sirada", "uretiliyor"].includes(it.durum) && <button className="btn" onClick={() => act("/iptal")}>İptal</button>}
            {["hata", "iptal"].includes(it.durum) && <button className="btn" onClick={() => retry()}>Tekrar dene</button>}
            {done && <button className="btn" onClick={() => retry()}>Aynı fikirden yeni varyasyon</button>}
            {it.durum === "elendi" && <button className="btn" onClick={() => act("/onaya-gonder")}>Yine de onaya gönder</button>}
            {(done || it.durum === "elendi") && <a className="btn" href={`/api/uretimler/${it.id}/video?indir=true`}>İndir</a>}
            {!["sirada", "uretiliyor"].includes(it.durum) && <button className="btn danger" onClick={() => confirm("Bu video silinsin mi?") && act("", "DELETE")}>Sil</button>}
          </div>
        </div>
      </div>
    </div>
  );
}

export default function SongVideoPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const res = usePoll(useCallback(() => api<Project>(`/sarki-videolari/${id}`), [id]), 3000);
  const [styles, setStyles] = useState<Preset[]>([]);
  const [moods, setMoods] = useState<Preset[]>([]);
  const [effects, setEffects] = useState<Preset[]>([]);
  const [motions, setMotions] = useState<Preset[]>([]);
  const [msg, setMsg] = useState("");
  const [askErr, setAskErr] = useState("");
  // Seçim anında görünsün; sunucu aynı seçimi döndürünce yerel kopya bırakılır (hızlı art arda tıklamalar kaybolmaz).
  const [pending, setPending] = useState<number[] | null>(null);
  const serverSel = JSON.stringify(res.data?.secili ?? []);
  useEffect(() => { if (pending && JSON.stringify([...pending].sort((a, b) => a - b)) === serverSel) setPending(null); }, [serverSel, pending]);
  useEffect(() => {
    api<Preset[]>("/stiller").then((x) => {
      setStyles(x.filter((p) => p.kind === "soz")); setMoods(x.filter((p) => p.kind === "renk"));
      setEffects(x.filter((p) => p.kind === "efekt")); setMotions(x.filter((p) => p.kind === "hareket"));
    });
  }, []);
  const v = res.data;
  if (!v) return res.error ? <div className="err">{res.error}</div> : <p className="muted">Yükleniyor…</p>;
  const busy = v.durum === "fikir_hazirlaniyor";
  const secili = pending ?? v.secili;
  const toggle = async (i: number) => {
    const next = secili.includes(i) ? secili.filter((x) => x !== i) : [...secili, i];
    setPending(next);
    try { await api(`/sarki-videolari/${v.id}`, { method: "PATCH", json: { secili: next } }); res.refresh(); }
    catch (e) { setPending(null); setAskErr((e as Error).message); }
  };
  const view = { ...v, secili };

  const ask = async () => {
    setAskErr("");
    try { await api(`/sarki-videolari/${v.id}/fikir`, { method: "POST", json: { mesaj: msg } }); setMsg(""); res.refresh(); }
    catch (e) { setAskErr((e as Error).message); }
  };
  const manual = async () => { try { await api(`/sarki-videolari/${v.id}/fikirler`, { method: "POST" }); res.refresh(); } catch (e) { setAskErr((e as Error).message); } };
  const setType = async (t: string) => {
    if (t === v.icerik_turu) return;
    try { await api(`/sarki-videolari/${v.id}`, { method: "PATCH", json: { icerik_turu: t } }); res.refresh(); } catch (e) { setAskErr((e as Error).message); }
  };
  const del = async () => { if (confirm("Bu taslak silinsin mi? Üretilmiş videolar Onay Merkezi'nde kalır.")) { await api(`/sarki-videolari/${v.id}`, { method: "DELETE" }); router.push("/sarki-videolari"); } };
  const fJobErr = v.fikir_isi?.durum === "failed" ? v.fikir_isi.hata : null;
  const items = v.uretimler ?? [];

  return (
    <>
      <p className="small"><Link href="/sarki-videolari">← Şarkı Videoları</Link></p>
      <h1>{v.sarki} <span className="muted small">· {fmtDur(v.baslangic)}–{fmtDur(v.bitis)} · {v.sure.toFixed(1)} sn</span></h1>
      <div className="row" style={{ marginBottom: 12 }}>
        <span className="badge">{STATUS_TR[v.durum] ?? v.durum}</span>
        {(["lyrics", "ai_uretim"] as const).map((t) => (
          <button key={t} className={`btn ${v.icerik_turu === t ? "primary" : ""}`} disabled={busy} onClick={() => setType(t)}>{TYPE_TR[t]}</button>
        ))}
      </div>

      <div className="card">
        <h2>Yapay zekâ ile fikir</h2>
        <p className="muted small">Yapay zekâ kesitin sözlerine, şarkının havasına, video türüne ve Viral Radar'daki formatlara bakıp fikir önerir. Tümü için yorum yazabilir ya da her fikri kendi kartından ayrı ayrı düzelttirebilirsiniz.{" "}
          {v.fikir_saglayici?.tur === "claude"
            ? "Şu an Claude kullanılıyor: hızlı, her soru birkaç sent (bütçe limitine tabi); şarkının sesi gönderilmez, yalnızca yazı."
            : `Şu an sunucudaki ücretsiz yapay zekâ kullanılıyor (${v.fikir_saglayici?.model ?? "yerel model"}): para tutmaz, veri dışarı çıkmaz; bir yanıt birkaç dakika sürebilir.`}</p>
        {v.sohbet.map((m, i) => (
          <div key={i} className="small" style={{ margin: "6px 0", textAlign: m.rol === "kullanici" ? "right" : "left" }}>
            <span style={{ display: "inline-block", padding: "6px 10px", borderRadius: 10, background: m.rol === "kullanici" ? "#2a3550" : "#262626", maxWidth: "85%" }}>
              {m.sira != null ? <span className="muted">{m.sira + 1}. fikir: </span> : null}{m.metin}
            </span>
          </div>
        ))}
        <JobBar j={v.fikir_isi} label="Yapay zekâ" />
        {fJobErr && <div className="err small">{fJobErr}</div>}
        {(v.hata && !fJobErr) && <div className="err small">{v.hata}</div>}
        {askErr && <div className="err small">{askErr}</div>}
        <div className="row" style={{ marginTop: 8 }}>
          <input className="input" style={{ flex: 1 }} placeholder={v.fikirler.length ? "Tüm fikirler için yorum (ör. daha karanlık, kanca soru olsun)" : "İsteğe bağlı: aklınızdaki his/fikir"}
            value={msg} onChange={(e) => setMsg(e.target.value)} disabled={busy} />
          <button className="btn primary" disabled={busy} onClick={ask}>{v.fikirler.length ? "Tümünü yeniden öner" : "Fikir öner"}</button>
        </div>
        <button className="btn" style={{ marginTop: 8 }} disabled={busy} onClick={manual}>Kendi fikrimi yazacağım</button>
      </div>

      {v.fikirler.length > 0 && (
        <>
          <h2>Fikirler <span className="muted small">· üretmek istediklerinizi işaretleyin ({secili.length} seçili)</span></h2>
          {v.fikirler.map((_, i) => <IdeaCard key={`${i}-${v.fikirler[i].baslik}`} v={view} i={i} busy={busy} styles={styles} moods={moods} refresh={res.refresh}
            on={secili.includes(i)} onToggle={() => toggle(i)} />)}
        </>
      )}

      {v.ayarlar && styles.length > 0 && <SettingsCard v={view} styles={styles} moods={moods} effects={effects} motions={motions} refresh={res.refresh} />}
      <ProduceCard v={view} busy={busy || pending !== null} refresh={res.refresh} />

      {items.length > 0 && (
        <>
          <h2>Bu taslaktan üretilen videolar ({items.length})</h2>
          <p className="muted small">Hazır olanlar <Link href="/onay-merkezi?tur=sarki">Onay Merkezi</Link>'nde de görünür.</p>
          {items.map((it) => <ItemRow key={it.id} it={it} refresh={res.refresh} />)}
        </>
      )}

      <button className="btn danger" style={{ marginTop: 20 }} disabled={busy} onClick={del}>Taslağı sil</button>
    </>
  );
}
