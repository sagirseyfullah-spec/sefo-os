"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDur } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";
import { STATUS_TR, type Idea, type SongVideo } from "@/lib/songVideo";
import { StylePreview, type Preset } from "@/components/LyricStyleEditor";

const EMPTY: Idea = { baslik: "", format_adi: "", kanca_yazisi: "", neden_tutar: "", gorsel_tarif: "", arama_kelimeleri: [], kesme_vurus: 4, stil_adi: "" };

function JobBar({ j, label }: { j: SongVideo["fikir_isi"]; label: string }) {
  if (!j || !["queued", "running"].includes(j.durum)) return null;
  return (
    <div className="job" style={{ margin: "8px 0" }}>
      <div className="small">{label}: {j.mesaj ?? (j.durum === "queued" ? "sırada" : "çalışıyor")}</div>
      <div className="bar"><div style={{ width: `${Math.max(3, j.ilerleme)}%` }} /></div>
    </div>
  );
}

function ConceptEditor({ v, styles, onSaved }: { v: SongVideo; styles: Preset[]; onSaved: () => void }) {
  const [c, setC] = useState<Idea>(v.konsept ?? EMPTY);
  const [kw, setKw] = useState((v.konsept?.arama_kelimeleri ?? []).join(", "));
  const [styleId, setStyleId] = useState<number | null>(v.stil_id);
  const [msg, setMsg] = useState("");
  useEffect(() => { setC(v.konsept ?? EMPTY); setKw((v.konsept?.arama_kelimeleri ?? []).join(", ")); setStyleId(v.stil_id); }, [v.konsept, v.stil_id]);
  const style = styles.find((s) => s.id === styleId) ?? styles.find((s) => s.name === c.stil_adi) ?? styles[0];
  const save = async () => {
    const konsept = { ...c, arama_kelimeleri: kw.split(",").map((x) => x.trim()).filter(Boolean), stil_adi: style?.name ?? c.stil_adi };
    try { await api(`/sarki-videolari/${v.id}`, { method: "PATCH", json: { konsept, stil_id: style?.id ?? null } }); setMsg("✓ kaydedildi"); onSaved(); return true; }
    catch (e) { setMsg((e as Error).message); return false; }
  };
  const produce = async (yeni: boolean) => {
    if (!(await save())) return;
    try { await api(`/sarki-videolari/${v.id}/uret`, { method: "POST", json: { yeni_goruntu: yeni } }); onSaved(); }
    catch (e) { setMsg((e as Error).message); }
  };
  const busy = ["fikir_hazirlaniyor", "uretiliyor"].includes(v.durum);
  return (
    <div className="card">
      <h2>Seçilen fikir</h2>
      <p className="muted small">İstediğiniz yeri değiştirebilirsiniz. Görüntü arama kelimeleri İngilizce olmalı (Pixabay en iyi böyle buluyor).</p>
      <div className="row" style={{ alignItems: "flex-start", gap: 16 }}>
        {style && <StylePreview params={style.params} kanca={c.kanca_yazisi} width={160} />}
        <div style={{ flex: 1, minWidth: 240 }}>
          <div className="field"><label>Başlık</label><input className="input" value={c.baslik} onChange={(e) => setC({ ...c, baslik: e.target.value })} /></div>
          <div className="field"><label>Kanca yazısı (ilk saniyelerde ekranda)</label><input className="input" maxLength={90} value={c.kanca_yazisi} onChange={(e) => setC({ ...c, kanca_yazisi: e.target.value })} /></div>
          <div className="field"><label>Görüntü arama kelimeleri (virgülle)</label><input className="input" value={kw} onChange={(e) => setKw(e.target.value)} placeholder="rain window night, city lights" /></div>
          <div className="field"><label>Görüntü kaç vuruşta bir değişsin</label>
            <select className="input" value={c.kesme_vurus} onChange={(e) => setC({ ...c, kesme_vurus: Number(e.target.value) })}>
              {[1, 2, 4, 8].map((n) => <option key={n} value={n}>{n} vuruş{n === 1 ? " (çok hızlı)" : n === 8 ? " (sakin)" : ""}</option>)}
            </select></div>
          <div className="field"><label>Söz stili</label>
            <select className="input" value={style?.id ?? ""} onChange={(e) => setStyleId(Number(e.target.value))}>
              {styles.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select></div>
          {c.gorsel_tarif && <p className="muted small">Görüntü fikri: {c.gorsel_tarif}</p>}
          <div className="row" style={{ marginTop: 10 }}>
            <button className="btn" disabled={busy} onClick={save}>Kaydet</button>
            <button className="btn primary" disabled={busy} onClick={() => produce(false)}>{v.durum === "hazir" || v.durum === "reddedildi" ? "Yeniden üret" : "Videoyu üret"}</button>
            {v.goruntuler.length > 0 && <button className="btn" disabled={busy} onClick={() => produce(true)}>Başka görüntülerle üret</button>}
            <span className="muted small">{msg}</span>
          </div>
          <p className="muted small">Üretim ücretsizdir (Pixabay ücretsiz, işlem sunucuda). Birkaç dakika sürebilir.</p>
        </div>
      </div>
    </div>
  );
}

export default function SongVideoPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const res = usePoll(useCallback(() => api<SongVideo>(`/sarki-videolari/${id}`), [id]), 3000);
  const [styles, setStyles] = useState<Preset[]>([]);
  const [msg, setMsg] = useState("");
  const [askErr, setAskErr] = useState("");
  useEffect(() => { api<Preset[]>("/stiller").then((x) => setStyles(x.filter((p) => p.kind === "soz"))); }, []);
  const v = res.data;
  if (!v) return res.error ? <div className="err">{res.error}</div> : <p className="muted">Yükleniyor…</p>;
  const busy = ["fikir_hazirlaniyor", "uretiliyor"].includes(v.durum);

  const ask = async () => {
    setAskErr("");
    try { await api(`/sarki-videolari/${v.id}/fikir`, { method: "POST", json: { mesaj: msg } }); setMsg(""); res.refresh(); }
    catch (e) { setAskErr((e as Error).message); }
  };
  const pick = async (i: number) => { await api(`/sarki-videolari/${v.id}/fikir-sec`, { method: "POST", json: { sira: i } }); res.refresh(); };
  const manual = async () => {
    await api(`/sarki-videolari/${v.id}`, { method: "PATCH", json: { konsept: { ...EMPTY, baslik: "Kendi fikrim", stil_adi: styles[0]?.name ?? "" } } });
    res.refresh();
  };
  const del = async () => { if (confirm("Bu video taslağı silinsin mi?")) { await api(`/sarki-videolari/${v.id}`, { method: "DELETE" }); router.push("/sarki-videolari"); } };
  const fJobErr = v.fikir_isi?.durum === "failed" ? v.fikir_isi.hata : null;
  const uJobErr = v.uretim_isi?.durum === "failed" ? v.uretim_isi.hata : null;

  return (
    <>
      <p className="small"><Link href="/sarki-videolari">← Şarkı Videoları</Link></p>
      <h1>{v.sarki} <span className="muted small">· {fmtDur(v.baslangic)}–{fmtDur(v.bitis)} · {Math.round(v.sure)} sn</span></h1>
      <p><span className="badge">{STATUS_TR[v.durum] ?? v.durum}</span></p>

      {["hazir", "onaylandi", "reddedildi"].includes(v.durum) && (
        <div className="card">
          <h2>Video</h2>
          <video key={String(v.bilgi.boyut)} src={`/api/sarki-videolari/${v.id}/video`} poster={`/api/sarki-videolari/${v.id}/kucuk-resim`} controls playsInline
            style={{ width: "100%", maxWidth: 360, aspectRatio: "9 / 16", background: "#000", borderRadius: 10, display: "block" }} />
          <p className="small muted">{String(v.bilgi.plan_sayisi ?? "")} plan · söz stili: {String(v.bilgi.stil ?? "")}{v.not ? ` · not: “${v.not}”` : ""}</p>
          <div className="row">
            <Link className="btn primary" href="/onay-merkezi?tur=sarki">Onay Merkezi'nde karar ver</Link>
            <a className="btn" href={`/api/sarki-videolari/${v.id}/video?indir=true`}>İndir</a>
          </div>
          {v.goruntuler.length > 0 && (
            <details style={{ marginTop: 8 }}>
              <summary className="small" style={{ cursor: "pointer" }}>Kullanılan telifsiz görüntüler ({v.goruntuler.length})</summary>
              <ul className="small">{v.goruntuler.map((g) => <li key={g.id}><a href={g.sayfa} target="_blank" rel="noreferrer">Pixabay #{g.id}</a> · {g.kullanici} · “{g.arama}”</li>)}</ul>
            </details>
          )}
        </div>
      )}
      <JobBar j={v.uretim_isi} label="Video" />
      {uJobErr && <div className="card err small">Video üretilemedi: {uJobErr}</div>}

      <div className="card">
        <h2>Yapay zekâ ile fikir</h2>
        <p className="muted small">Yapay zekâ bu kesitin sözlerine, şarkının havasına ve Viral Radar'daki formatlara bakıp fikir önerir. Beğenmediğiniz yeri yazın, düzeltsin.{" "}
          {v.fikir_saglayici?.tur === "claude"
            ? "Şu an Claude kullanılıyor: hızlı, her soru birkaç sent (bütçe limitine tabi); şarkının sesi gönderilmez, yalnızca yazı."
            : `Şu an sunucudaki ücretsiz yapay zekâ kullanılıyor (${v.fikir_saglayici?.model ?? "yerel model"}): para tutmaz, veri dışarı çıkmaz; bir yanıt 1–3 dakika sürebilir, ilk seferde model bir kez indirilir.`}
          {" "}Ayarlar'dan değiştirilebilir.</p>
        {v.sohbet.map((m, i) => (
          <div key={i} className="small" style={{ margin: "6px 0", textAlign: m.rol === "kullanici" ? "right" : "left" }}>
            <span style={{ display: "inline-block", padding: "6px 10px", borderRadius: 10, background: m.rol === "kullanici" ? "#2a3550" : "#262626", maxWidth: "85%" }}>
              {m.metin}
            </span>
          </div>
        ))}
        <JobBar j={v.fikir_isi} label="Yapay zekâ" />
        {fJobErr && <div className="err small">{fJobErr}</div>}
        {(v.hata && !fJobErr) && <div className="err small">{v.hata}</div>}
        {askErr && <div className="err small">{askErr}</div>}
        <div className="row" style={{ marginTop: 8 }}>
          <input className="input" style={{ flex: 1 }} placeholder={v.fikirler.length ? "Ör. 2. fikir güzel ama daha karanlık olsun, kanca soru olsun" : "İsteğe bağlı: aklınızdaki his/fikir"}
            value={msg} onChange={(e) => setMsg(e.target.value)} disabled={busy} />
          <button className="btn primary" disabled={busy} onClick={ask}>{v.fikirler.length ? "Gönder" : "Fikir öner"}</button>
        </div>
        {!v.konsept && !v.fikirler.length && <button className="btn" style={{ marginTop: 8 }} onClick={manual}>Fikri kendim yazacağım</button>}
      </div>

      {v.fikirler.length > 0 && (
        <div className="grid">
          {v.fikirler.map((f, i) => (
            <div key={i} className="card" style={{ padding: 12, outline: v.konsept?.baslik === f.baslik && v.konsept?.kanca_yazisi === f.kanca_yazisi ? "2px solid #6b8cff" : undefined }}>
              <strong>{i + 1}. {f.baslik}</strong>
              <div className="muted small">{f.format_adi} · {f.stil_adi} · {f.kesme_vurus} vuruşta bir kesme</div>
              <p className="small" style={{ margin: "6px 0" }}><strong>Kanca:</strong> {f.kanca_yazisi}</p>
              <p className="small" style={{ margin: "6px 0" }}><strong>Görüntü:</strong> {f.gorsel_tarif}</p>
              <p className="muted small" style={{ margin: "6px 0" }}>{f.neden_tutar}</p>
              <button className="btn" disabled={busy} onClick={() => pick(i)}>Bunu seç</button>
            </div>
          ))}
        </div>
      )}

      {v.konsept && styles.length > 0 && <ConceptEditor v={v} styles={styles} onSaved={res.refresh} />}

      <button className="btn danger" style={{ marginTop: 20 }} disabled={busy} onClick={del}>Taslağı sil</button>
    </>
  );
}
