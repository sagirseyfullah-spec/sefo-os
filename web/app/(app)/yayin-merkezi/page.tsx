"use client";

import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

type Pub = { id: number; tur: string; video_id: number; platform: "instagram" | "tiktok"; mod: string; durum: string;
             aciklama: string; baglanti: string | null; hata: string | null; kim: string | null; tarih: string | null };
type Cand = { tur: "kesit" | "uretim"; id: number; baslik: string; sure: number; video: string; kucuk_resim: string;
              gonderimler: Partial<Record<"instagram" | "tiktok", Pub>> };
type Status = {
  instagram: { bagli: boolean; kullanici?: string; bitis?: string; suresiz?: boolean; acik: boolean; mod: string; sinir: number; kullanilan: number };
  tiktok: { bagli: boolean; anahtar_var: boolean; yonlendirme: string; acik: boolean; sinir: number; kullanilan: number };
  varsayilan_aciklama: string;
};

const DURUM: Record<string, string> = { sirada: "Sırada", gonderiliyor: "Gönderiliyor…", gonderildi: "Gönderildi", hata: "Hata" };
const MOD: Record<string, string> = { deneme: "deneme reels", normal: "normal reels", taslak: "taslak" };

export default function PublishCenter() {
  const st = usePoll(useCallback(() => api<Status>("/yayin/durum"), []), 10000);
  const cands = usePoll(useCallback(() => api<Cand[]>("/yayin/adaylar"), []), 5000);
  const hist = usePoll(useCallback(() => api<Pub[]>("/yayin/gecmis"), []), 10000);
  const [msg, setMsg] = useState("");
  useEffect(() => {
    const t = new URLSearchParams(window.location.search).get("tiktok");
    if (t) setMsg(t === "baglandi" ? "TikTok bağlandı." : t === "hata" ? "TikTok bağlantısı başarısız oldu, tekrar deneyin." : "TikTok bağlantısı iptal edildi.");
  }, []);
  const refresh = () => { st.refresh(); cands.refresh(); hist.refresh(); };

  return (
    <>
      <h1>Yayın Merkezi</h1>
      <p className="sub">Onaylanmış videoları Instagram'a ve TikTok'a gönderin. <strong>Otomatik gönderim yoktur</strong>: her video yalnızca siz “Gönder”e basınca gider.</p>
      {msg && <div className="notice">{msg}</div>}
      {st.error && <div className="err">{st.error}</div>}
      {st.data && <Connections st={st.data} onChange={refresh} />}

      <div className="card">
        <h2>Onaylanmış videolar {cands.data ? `(${cands.data.length})` : ""}</h2>
        {cands.data && !cands.data.length && <p className="muted">Henüz onaylanmış video yok. Onay Merkezi'nde onayladıklarınız burada görünür.</p>}
        {st.data && cands.data?.map((c) => <CandCard key={`${c.tur}-${c.id}`} c={c} st={st.data!} onSent={refresh} />)}
      </div>

      <div className="card">
        <h2>Gönderim geçmişi</h2>
        {hist.data && !hist.data.length && <p className="muted">Henüz gönderim yok.</p>}
        {hist.data?.map((p) => (
          <div key={p.id} className="job">
            <div className="row" style={{ justifyContent: "space-between" }}>
              <span><strong>{p.platform === "instagram" ? "Instagram" : "TikTok"}</strong> · {MOD[p.mod] ?? p.mod} · {p.tur === "kesit" ? "Kesit" : "Şarkı videosu"} #{p.video_id}</span>
              <span className={`badge ${p.durum === "gonderildi" ? "succeeded" : p.durum === "hata" ? "failed" : "running"}`}>{DURUM[p.durum] ?? p.durum}</span>
            </div>
            <div className="muted small">{fmtDate(p.tarih)}{p.kim ? ` · ${p.kim}` : ""}{p.aciklama ? ` · “${p.aciklama.slice(0, 80)}”` : ""}</div>
            {p.baglanti && <a className="small" href={p.baglanti} target="_blank" rel="noreferrer">Instagram'da aç</a>}
            {p.hata && <div className="err small">{p.hata}</div>}
          </div>
        ))}
      </div>
    </>
  );
}

function Connections({ st, onChange }: { st: Status; onChange: () => void }) {
  const [token, setToken] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setErr("");
    try { await fn(); onChange(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const ig = st.instagram, tt = st.tiktok;
  return (
    <div className="card">
      <h2>Hesap bağlantıları</h2>
      {err && <div className="err small">{err}</div>}

      <h3 style={{ fontSize: 15, marginBottom: 4 }}>Instagram</h3>
      {ig.bagli ? (
        <div className="small">
          Bağlı: <strong>@{ig.kullanici}</strong> · {ig.suresiz ? "anahtar süresiz" : `anahtar ${fmtDate(ig.bitis ?? null)} tarihine kadar geçerli (sistem kendisi yeniler)`}
          <div className="muted">Gönderim {ig.acik ? "açık" : <strong>kapalı</strong>} · varsayılan: {MOD[ig.mod] ?? ig.mod} · son 24 saat: {ig.kullanilan}/{ig.sinir}
            {!ig.acik && " — Ayarlar → Yayın'dan açın"}</div>
          <button className="btn danger" style={{ marginTop: 6 }} disabled={busy}
            onClick={() => confirm("Instagram bağlantısı kaldırılsın mı?") && run(() => api("/yayin/instagram", { method: "DELETE" }))}>Bağlantıyı kaldır</button>
        </div>
      ) : (
        <div className="row" style={{ gap: 6 }}>
          <textarea className="input" style={{ flex: "1 1 240px", fontFamily: "monospace", fontSize: 12 }} rows={2}
            placeholder="Meta'dan aldığınız erişim anahtarını (token) buraya yapıştırın"
            value={token} onChange={(e) => setToken(e.target.value.replace(/\s+/g, ""))}
            autoComplete="off" autoCorrect="off" autoCapitalize="off" spellCheck={false} />
          <button className="btn primary" disabled={busy || token.length < 20}
            onClick={() => run(async () => { await api("/yayin/instagram/baglan", { method: "POST", json: { anahtar: token } }); setToken(""); })}>Bağla</button>
          {token && <span className="muted small">{token.length} karakter</span>}
        </div>
      )}

      <h3 style={{ fontSize: 15, margin: "14px 0 4px" }}>TikTok</h3>
      {tt.bagli ? (
        <div className="small">
          Bağlı · videolar TikTok gelen kutunuza <strong>taslak</strong> olarak düşer, paylaşmayı uygulamada siz yaparsınız.
          <div className="muted">Gönderim {tt.acik ? "açık" : <strong>kapalı</strong>} · son 24 saat: {tt.kullanilan}/{tt.sinir}{!tt.acik && " — Ayarlar → Yayın'dan açın"}</div>
          <button className="btn danger" style={{ marginTop: 6 }} disabled={busy}
            onClick={() => confirm("TikTok bağlantısı kaldırılsın mı?") && run(() => api("/yayin/tiktok", { method: "DELETE" }))}>Bağlantıyı kaldır</button>
        </div>
      ) : tt.anahtar_var ? (
        <button className="btn primary" disabled={busy}
          onClick={() => run(async () => { window.location.href = (await api<{ adres: string }>("/yayin/tiktok/baglan")).adres; })}>TikTok'a bağlan</button>
      ) : (
        <div className="muted small">TikTok uygulama anahtarları sunucuda yok. Terminalde <code>bash /opt/sefo-os/deploy/anahtar-ekle.sh</code> ile 5 ve 6'yı ekleyin.
          TikTok geliştirici panelinde yönlendirme adresi olarak şunu yazın: <code>{tt.yonlendirme}</code></div>
      )}
    </div>
  );
}

function CandCard({ c, st, onSent }: { c: Cand; st: Status; onSent: () => void }) {
  const [caption, setCaption] = useState(st.varsayilan_aciklama ?? "");
  const [mode, setMode] = useState(st.instagram.mod === "normal" ? "normal" : "deneme");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async (platform: "instagram" | "tiktok") => {
    const what = platform === "instagram"
      ? (mode === "deneme" ? "Instagram'a DENEME REELS olarak (yalnız takip etmeyenlere gösterilir)" : "Instagram'a NORMAL REELS olarak (profilinizde ve takipçilerinize görünür)")
      : "TikTok gelen kutunuza TASLAK olarak (paylaşmayı uygulamada siz yaparsınız)";
    if (!confirm(`${c.baslik}\n\n${what} gönderilsin mi?\n\nAçıklama: ${caption || "(boş)"}`)) return;
    setBusy(true); setErr("");
    try { await api("/yayin/gonder", { method: "POST", json: { tur: c.tur, id: c.id, platform, aciklama: caption, mod: platform === "instagram" ? mode : null } }); onSent(); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  const line = (platform: "instagram" | "tiktok") => {
    const p = c.gonderimler[platform];
    if (!p) return null;
    return (
      <span className={`badge ${p.durum === "gonderildi" ? "succeeded" : p.durum === "hata" ? "failed" : "running"}`}>
        {DURUM[p.durum] ?? p.durum}{p.durum === "hata" && p.hata ? `: ${p.hata.slice(0, 80)}` : ""}
      </span>);
  };
  const blocked = (platform: "instagram" | "tiktok") => {
    const p = c.gonderimler[platform];
    const s = st[platform];
    return busy || !s.bagli || !s.acik || (!!p && p.durum !== "hata") || s.kullanilan >= s.sinir;
  };
  return (
    <div className="job" style={{ display: "grid", gridTemplateColumns: "minmax(120px, 180px) 1fr", gap: 12, alignItems: "start" }}>
      <video src={c.video} poster={c.kucuk_resim} controls playsInline preload="none"
        style={{ width: "100%", aspectRatio: "9 / 16", background: "#000", borderRadius: 8 }} />
      <div>
        <strong>{c.baslik}</strong> <span className="muted small">· {c.sure} sn</span>
        <textarea className="input" rows={3} style={{ marginTop: 6 }} placeholder="Açıklama (etiketler dahil)" maxLength={2200}
          value={caption} onChange={(e) => setCaption(e.target.value)} />
        <div className="row" style={{ marginTop: 6, gap: 6, alignItems: "center" }}>
          <select className="input" style={{ width: "auto" }} value={mode} onChange={(e) => setMode(e.target.value)} aria-label="Instagram gönderim şekli">
            <option value="deneme">Deneme reels</option><option value="normal">Normal reels</option>
          </select>
          <button className="btn primary" disabled={blocked("instagram")} onClick={() => send("instagram")}>Instagram'a gönder</button>
          {line("instagram")}
        </div>
        <div className="row" style={{ marginTop: 6, gap: 6, alignItems: "center" }}>
          <button className="btn" disabled={blocked("tiktok")} onClick={() => send("tiktok")}>TikTok'a taslak gönder</button>
          {line("tiktok")}
        </div>
        {err && <div className="err small">{err}</div>}
      </div>
    </div>
  );
}
