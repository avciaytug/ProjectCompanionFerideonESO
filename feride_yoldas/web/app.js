"use strict";
// Feride Yoldaş penceresi: durum (/api/durum) + canlı olaylar (/api/olaylar, SSE).

const ANAHTAR = document.querySelector('meta[name="feride-anahtar"]').content;
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));

let durum = null;
let ayarlar = null;
const kartlar = new Map();      // anahtar -> NPC kartı elemanı
const mesajlar = new Map();     // sohbet id -> balon elemanı
let aktifSohbet = null;

// ---------------------------------------------------------------- yardımcılar
async function api(yol, govde) {
  const r = await fetch(yol, {
    method: govde === undefined ? "GET" : "POST",
    headers: { "X-Feride-Anahtar": ANAHTAR, "Content-Type": "application/json" },
    body: govde === undefined ? undefined : JSON.stringify(govde),
  });
  const veri = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(veri.hata || `HTTP ${r.status}`);
  return veri;
}

function kacis(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function bicim(s) {
  // Basit biçim: **kalın**, *eğik*, satır başı "- " madde işareti.
  let h = kacis(s);
  h = h.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<i>$2</i>");
  h = h.replace(/^[-•] /gm, "• ");
  return h;
}

// Eklentideki FY.Hash ve feride_yoldas/hashing.py ile aynı anahtar.
const kodlayici = new TextEncoder();
function luaHash(metin) {
  let h1 = 5381, h2 = 7;
  for (const b of kodlayici.encode(metin || "")) {
    h1 = (h1 * 33 + b) % 2147483629;
    h2 = (h2 * 131 + b) % 2147483587;
  }
  return `${h1}-${h2}`;
}

function onceKac(ts) {
  if (!ts) return "";
  const d = Date.now() / 1000 - ts;
  if (d < 60) return "az önce";
  if (d < 3600) return `${Math.floor(d / 60)} dk önce`;
  if (d < 86400) return `${Math.floor(d / 3600)} sa önce`;
  return new Date(ts * 1000).toLocaleDateString("tr-TR");
}

let bildirimZaman = null;
function bildir(metin, sure = 3500) {
  const el = $("#bildirim");
  el.textContent = metin;
  el.hidden = false;
  clearTimeout(bildirimZaman);
  bildirimZaman = setTimeout(() => { el.hidden = true; }, sure);
}

function asagidaMi() {
  const a = $("#akis");
  return a.scrollHeight - a.scrollTop - a.clientHeight < 80;
}
function asagiKaydir(zorla = false) {
  const a = $("#akis");
  if (zorla || asagidaMi()) a.scrollTop = a.scrollHeight;
}

// Oyun içi panel "Feride » " önekli tek satırı Feride yanıtı olarak tanır (src/Panel.lua).
function oyunMetni(metin) {
  return "Feride » " + String(metin || "").replace(/[*_`#]+/g, "").replace(/\s*\n+\s*/g, " ").trim();
}

async function panoya(metin) {
  try {
    await navigator.clipboard.writeText(oyunMetni(metin));
    bildir("Panoya kopyalandı. Oyunda /feride → Sohbet sekmesindeki alt kutuya tıkla → Ctrl+V");
  } catch (e) {
    bildir("Panoya kopyalanamadı: " + e.message);
  }
}

async function sesliOku(metin) {
  try {
    const r = await api("/api/ses/oku", { metin });
    cal(r.url);
  } catch (e) {
    bildir("Ses: " + e.message, 6000);
  }
}
function cal(url) {
  const a = $("#ses");
  a.src = url;
  a.play().catch(() => {});
}

function araclar(metinFn, secenekler = {}) {
  const kutu = document.createElement("div");
  kutu.className = "araclar";
  const ekle = (etiket, fn, ipucu) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = etiket;
    if (ipucu) b.title = ipucu;
    b.addEventListener("click", fn);
    kutu.append(b);
  };
  ekle("Oyuna kopyala", () => panoya(metinFn()), "Oyun içi Feride paneline yapıştırmak için panoya al");
  if (durum?.ses?.acik) ekle("Sesli oku", () => sesliOku(metinFn()));
  if (secenekler.cevir) ekle("Çevir", secenekler.cevir);
  return kutu;
}

// ---------------------------------------------------------------- akış: sohbet balonları
function bosMesajiKaldir() {
  const b = $("#akis .bos");
  if (b) b.remove();
}

function oyuncuBalonu(metin, kaynak) {
  bosMesajiKaldir();
  const el = document.createElement("div");
  el.className = "mesaj oyuncu";
  el.innerHTML = `<div class="kim">${kaynak === "oyun" ? "Sen (oyundan /feride)" : "Sen"}</div><div class="govde"></div>`;
  $(".govde", el).textContent = metin;
  $("#akis").append(el);
  asagiKaydir(true);
}

function ferideBalonu(id, metin = "", bitti = false) {
  bosMesajiKaldir();
  let el = mesajlar.get(id);
  if (!el) {
    el = document.createElement("div");
    el.className = "mesaj feride";
    el.innerHTML = `<div class="kim">Feride</div><div class="govde"></div>`;
    el.dataset.metin = "";
    $("#akis").append(el);
    mesajlar.set(id, el);
  }
  el.dataset.metin = metin;
  const g = $(".govde", el);
  g.innerHTML = metin ? bicim(metin) : '<span class="bekliyor">düşünüyor…</span>';
  g.classList.toggle("yaziyor", !bitti);
  if (bitti && !$(".araclar", el) && metin) el.append(araclar(() => el.dataset.metin));
  asagiKaydir();
  return el;
}

function hataBalonu(metin) {
  const el = document.createElement("div");
  el.className = "mesaj hata";
  el.textContent = metin;
  $("#akis").append(el);
  asagiKaydir(true);
}

function mesgul(evet) {
  aktifSohbet = evet ? aktifSohbet : null;
  $("#durdur").hidden = !evet;
  $$(".hizli button").forEach(b => { b.disabled = evet; });
}

// ---------------------------------------------------------------- akış: NPC kartları
const TUR_ADI = { greeting: "selam", conversation: "konuşma", offer: "görev teklifi", complete: "görev bitişi" };

function npcKarti(d) {
  const anahtar = luaHash(d.text || "");
  if (kartlar.has(anahtar)) {
    kartiGuncelle(kartlar.get(anahtar), d);
    return;
  }
  bosMesajiKaldir();
  const el = document.createElement("div");
  el.className = "npc-kart";
  el.dataset.anahtar = anahtar;
  el.dataset.zaman = d.zaman || 0;
  el.innerHTML = `
    <div class="ust-satir"><span class="npc-adi"></span><span class="tur"></span></div>
    <div class="tr"></div>
    <details><summary>İngilizcesi</summary><div class="en"></div></details>
    <ol class="secenekler"></ol>`;
  $(".npc-adi", el).textContent = (d.npc || "NPC") + (d.quest ? " — " + d.quest : "");
  $(".tur", el).textContent = `${TUR_ADI[d.kind] || d.kind || ""} · ${onceKac(d.zaman)}`;
  $(".en", el).textContent = d.text || "";
  el.append(araclar(() => {
    const tr = $(".tr", el).dataset.tam || d.text || "";
    const secs = $$(".secenekler li", el).map((li, i) => `${i + 1}) ${li.dataset.tr || li.dataset.en}`);
    return (d.npc ? d.npc + ": " : "") + tr + (secs.length ? "\n\nSeçenekler:\n" + secs.join("\n") : "");
  }, { cevir: () => api("/api/cevir", { metin: d.text || "" }).then(r => { if (r.hazir) trYaz(el, r.metin, true); }) }));
  kartiGuncelle(el, d);
  // zamana göre yerleştir
  const akis = $("#akis");
  const sonra = Array.from(akis.children).find(c => Number(c.dataset.zaman || 0) > Number(d.zaman || 0));
  akis.insertBefore(el, sonra || null);
  kartlar.set(anahtar, el);
  asagiKaydir();
}

function trYaz(el, metin, bitti) {
  const kutu = $(".tr", el);
  kutu.dataset.tam = metin;
  kutu.innerHTML = bicim(metin);
  kutu.classList.toggle("yaziyor", !bitti);
}

function kartiGuncelle(el, d) {
  if (d.tr) trYaz(el, d.tr, true);
  else if (!$(".tr", el).dataset.tam) $(".tr", el).innerHTML = '<span class="bekliyor">Feride çeviriyor…</span>';
  const ol = $(".secenekler", el);
  const opts = d.opts || [];
  if (ol.children.length !== opts.length) {
    ol.innerHTML = "";
    for (const o of opts) {
      const li = document.createElement("li");
      li.dataset.en = o.t || "";
      ol.append(li);
    }
  }
  opts.forEach((o, i) => {
    const li = ol.children[i];
    li.dataset.tr = o.tr || "";
    li.innerHTML = o.tr ? `${kacis(o.tr)}<span class="en-kucuk">${kacis(o.t)}</span>` : kacis(o.t);
  });
}

// ---------------------------------------------------------------- durum çizimi
function isaret(el, sinif, metin, baslik) {
  el.className = "isaret " + sinif;
  el.textContent = metin;
  if (baslik) el.title = baslik;
}

function gorevAdi(q) {
  return q.tr?.name || q.name || "";
}

function simdiKarti() {
  const oyun = durum.oyun;
  const q = (oyun.gorevler || []).find(g => g.focus) || null;
  const kutu = $("#simdi");
  if (!q) {
    kutu.innerHTML = oyun.oyuncu?.name
      ? `<div class="etiket">Şimdi</div><div>Odakta görev yok. Görev günlüğünden bir görevi izlemeye al.</div>`
      : "";
    return;
  }
  const adim = q.tr?.step || q.step || "";
  kutu.innerHTML = `<div class="etiket">Şimdi · ${kacis(oyun.bolge?.sub || oyun.bolge?.zone || "")}</div>
    <div class="gorev-adi">${kacis(gorevAdi(q))}</div>
    <div>${kacis(adim)}</div>
    ${oyun.ipucu ? `<div class="ipucu">Feride: ${kacis(oyun.ipucu)}</div>` : ""}`;
}

function gorevKarti(q, odak) {
  const el = document.createElement("div");
  el.className = "gorev" + (odak ? " odak" : "");
  const hedefler = [];
  for (const s of q.steps || []) {
    for (const c of s.c || []) {
      const say = c.m > 1 && !/\d+ ?\/ ?\d+/.test(c.t || "") ? ` (${c.n}/${c.m})` : "";
      const istege = s.vis === 1 ? " (isteğe bağlı)" : "";
      hedefler.push(`<li class="${c.ok ? "tamam" : ""}">${kacis(c.tr || c.t)}${say}${istege}</li>`);
    }
  }
  el.innerHTML = `
    <div class="ad-tr">${kacis(gorevAdi(q))}</div>
    <div class="ad-en">${q.tr?.name ? kacis(q.name) + " · " : ""}${kacis(q.zone || "")}${q.done ? " · tamamlanmaya hazır" : ""}</div>
    ${q.step ? `<div class="adim">${kacis(q.tr?.step || q.step)}</div>` : ""}
    ${hedefler.length ? `<ul>${hedefler.join("")}</ul>` : ""}
    ${odak && durum.oyun.ipucu ? `<div class="ipucu">Feride: ${kacis(durum.oyun.ipucu)}</div>` : ""}
    ${odak && q.bg ? `<div class="bg">${kacis(q.tr?.bg || q.bg)}</div>` : ""}`;
  const b = document.createElement("button");
  b.type = "button";
  b.className = "devam";
  b.textContent = "Nerede kalmıştım? Devam et";
  b.addEventListener("click", () => {
    $$(".sekmeler button")[0].click();
    sor(`"${q.name}" görevinde nerede kalmıştım? Şimdiye kadar neler oldu, şimdi tam olarak ne yapmalıyım ve nereye gitmeliyim?`);
  });
  el.append(b);
  return el;
}

// ---------------------------------------------------------------- model seçimi (FerIDE modelleri)
let modelListesi = null;
async function modelleriYukle() {
  try { modelListesi = await api("/api/modeller"); } catch (e) { $("#model-durum").textContent = e.message; return; }
  const m = modelListesi;
  const sec = $("#model-sec");
  const profUrl = new Set((m.profiller || []).map(p => (p.base_url || "").replace(/\/$/, "")));
  const parca = [];
  parca.push('<optgroup label="Hazır profiller">');
  (m.profiller || []).forEach((p, i) => parca.push(`<option value="p:${i}">${kacis(p.ad || p.base_url)}</option>`));
  parca.push("</optgroup>");
  const calisan = (m.modeller || []).filter(x => x.calisiyor && !x.ide_sunucusu && !profUrl.has((x.base_url || "").replace(/\/$/, "")));
  if (calisan.length) {
    parca.push('<optgroup label="Çalışan FerIDE modelleri">');
    for (const x of calisan) parca.push(`<option value="u:${kacis(x.base_url)}">${kacis(x.ad)} · port ${x.port}</option>`);
    parca.push("</optgroup>");
  }
  const kapali = (m.modeller || []).filter(x => !x.calisiyor);
  if (kapali.length) {
    parca.push('<optgroup label="FerIDE\'de kurulu (seçince başlatılır)">');
    for (const x of kapali) parca.push(`<option value="m:${kacis(x.yol)}">${kacis(x.ad)} · ${x.boyut_gb} GB</option>`);
    parca.push("</optgroup>");
  }
  sec.innerHTML = parca.join("");
  sec.value = `p:${m.sohbet_profili}`;
  $("#model-durum").textContent = m.yukleniyor ? `${m.yukleniyor.ad} yükleniyor…` :
    (m.bos_bellek_gb != null ? `boş bellek ${m.bos_bellek_gb} GB` : "");
}

$("#model-sec").addEventListener("change", async (ev) => {
  const v = ev.target.value;
  const m = modelListesi || {};
  let govde;
  if (v.startsWith("p:")) govde = { base_url: (m.profiller || [])[Number(v.slice(2))]?.base_url };
  else if (v.startsWith("u:")) govde = { base_url: v.slice(2) };
  else govde = { yol: v.slice(2) };
  try {
    const r = await api("/api/modeller/sec", govde);
    if (r.hazir) { bildir("Sohbet modeli değişti."); modelleriYukle(); yakindaYenile(800); }
    else { $("#model-durum").textContent = `${r.ad} yükleniyor… (büyük modeller 1-2 dk sürebilir)`; }
  } catch (e) { bildir("Model seçilemedi: " + e.message, 6000); modelleriYukle(); }
});

function gorevler() {
  const liste = durum.oyun.gorevler || [];
  const odak = liste.find(g => g.focus);
  const ok = $("#odak-gorev");
  ok.innerHTML = "";
  if (odak) ok.append(gorevKarti(odak, true));
  else ok.innerHTML = `<div class="bos">${liste.length ? "Odakta görev yok." : "Henüz görev bilgisi yok."}</div>`;
  const gl = $("#gorev-listesi");
  gl.innerHTML = "";
  for (const q of liste) if (q !== odak) gl.append(gorevKarti(q, false));
}

const OLAY_ADI = { quest_added: "Görev alındı", quest_advanced: "Görev ilerledi", quest_completed: "Görev tamamlandı",
  quest_removed: "Görev kaldırıldı", zone: "Bölge" };

function gunluk() {
  const o = durum.oyun;
  const ol = $("#olaylar");
  ol.innerHTML = "";
  for (const e of (o.olaylar || []).slice().reverse()) {
    const d = document.createElement("div");
    d.className = "satir-oge";
    d.innerHTML = `<span class="zaman">${onceKac(e.zaman)}</span><b>${kacis(OLAY_ADI[e.e] || e.e)}</b>: ${kacis(e.name || e.sub || e.zone || "")}`;
    ol.append(d);
  }
  if (!ol.children.length) ol.innerHTML = '<div class="kucuk">Henüz olay yok.</div>';
  const kl = $("#kitaplar");
  kl.innerHTML = "";
  for (const b of (o.kitaplar || []).slice().reverse()) {
    const d = document.createElement("details");
    d.className = "satir-oge";
    d.innerHTML = `<summary>${kacis(b.title)}</summary><div class="en metin-blok"></div>`;
    $(".en", d).textContent = b.body || "";
    const btn = document.createElement("button");
    btn.className = "ikincil";
    btn.textContent = "Türkçeye çevir";
    btn.addEventListener("click", async () => {
      const r = await api("/api/cevir", { metin: b.body || "" });
      if (r.hazir) $(".en", d).textContent = r.metin;
      else bildir("Çeviri kuyruğa alındı; birazdan burada.");
      d.dataset.anahtar = r.anahtar || "";
    });
    d.append(btn);
    kl.append(d);
  }
  if (!kl.children.length) kl.innerHTML = '<div class="kucuk">Oyunda bir kitap açınca burada görünür.</div>';
  const nl = $("#npc");
  nl.innerHTML = "";
  for (const n of (o.npc || []).slice().reverse()) {
    const d = document.createElement("div");
    d.className = "satir-oge";
    d.innerHTML = `<span class="zaman">${onceKac(n.zaman)}</span><b>${kacis(n.from || "?")}</b>: ${kacis(n.text)}`;
    nl.append(d);
  }
  if (!nl.children.length) nl.innerHTML = '<div class="kucuk">NPC sözleri ve altyazılar burada görünür.</div>';
}

function ayarBilgileri() {
  const e = durum.eso || {};
  const k = $("#kurulum");
  k.innerHTML = `<h3>Eklenti</h3>
    <div class="kucuk">ESO klasörü: <b>${kacis(e.live || "bulunamadı")}</b></div>
    <div class="kucuk">Eklenti: <b>${e.eklenti ? "kurulu (" + kacis(e.eklenti) + ")" : "kurulu değil"}</b></div>
    ${e.eski_eklenti ? '<div class="kucuk uyari">Eski FerIDEAssistant eklentisi hâlâ kurulu; oyunda Lua hatası verebilir. Eklentiler menüsünden kapatın.</div>' : ""}
    <div class="kucuk">Kayıt dosyası: <b>${durum.kayit?.zaman ? new Date(durum.kayit.zaman * 1000).toLocaleString("tr-TR") : "henüz okunmadı"}</b></div>
    <div class="satir"><button type="button" class="ikincil" id="kur">${e.eklenti ? "Eklentiyi güncelle" : "Eklentiyi kur"}</button></div>`;
  $("#kur").addEventListener("click", async () => {
    if (!confirm("FerideYoldas eklentisi ESO AddOns klasörüne kopyalanacak. Devam edilsin mi?")) return;
    try {
      const r = await api("/api/kur", { onay: true });
      bildir(r.oyun_acik ? "Kuruldu. Oyun açık: oyunu kapatıp yeniden açın." : "Kuruldu: " + r.yol, 6000);
      yenile();
    } catch (err) { bildir("Kurulamadı: " + err.message, 6000); }
  });

  const kb = durum.kopru || {};
  $("#kopru-bilgi").innerHTML = `Durum: <b>${kacis(kb.durum || "-")}</b> · yöntem: ${kacis(kb.yontem || "-")} ·
    hücre: ${kb.hucre || "?"} px · çerçeve: ${kb.cerceve || 0} · hata: ${kb.hata || 0} · boşta: ${kb.bos || 0} · ${kb.hz || 0} Hz ·
    yakalama ${kb.yakalama_ms || 0} ms${kb.son_hata ? `<br>Son hata: ${kacis(kb.son_hata)}` : ""}`;

  const m = durum.model || {};
  const satir = (ad, h) => h ? `${ad}: <b>${kacis(h.ad || "")}</b> — ${h.ok ? "hazır (" + kacis((h.modeller || []).join(", ")) + ")" : `<span class="uyari">${kacis(h.hata || "ulaşılamıyor")}</span>`}` : "";
  $("#model-bilgi").innerHTML = [satir("Sohbet", m.sohbet), satir("Çeviri", m.ceviri)].filter(Boolean).join("<br>");

  const bi = durum.bilgi || {};
  $("#bilgi-bilgi").innerHTML = bi.is ? `Güncelleniyor: <b>${kacis(bi.is.durum)}</b>` :
    bi.hazir ? `Hazır: <b>${kacis(bi.gorev || 0)}</b> görev, <b>${kacis(bi.lore || 0)}</b> lore, <b>${kacis(bi.npc || 0)}</b> NPC, <b>${kacis(bi.yer || 0)}</b> yer · döküm ${kacis((bi.dokum || "").replace("uespwiki-", "").replace("-current.xml.bz2", ""))}` :
    "Henüz kurulmadı.";
  const s = durum.ses || {};
  $("#ses-bilgi").innerHTML = `Ahenk Cep: <b>${s.ahenk ? "var" : "yok"}</b> · Piper dfki: <b>${s.piper ? "var" : "yok"}</b> · FerIDE Python: <b>${s.python ? "var" : "yok"}</b>`;
}

function isaretler() {
  const o = durum.oyun, k = durum.kopru || {};
  if (k.canli) isaret($("#i-oyun"), "iyi", "Oyun: canlı", "Veri şeridi okunuyor");
  else if (o.oyuncu?.name) isaret($("#i-oyun"), "orta", "Oyun: kayıttan", "Son bilgiler SavedVariables kaydından; canlı bağlantı yok: " + (k.durum || ""));
  else isaret($("#i-oyun"), "kotu", "Oyun: yok", k.durum || "");
  const m = durum.model?.sohbet;
  if (m?.ok) isaret($("#i-model"), "iyi", "Model: hazır", m.ad);
  else isaret($("#i-model"), m ? "kotu" : "", "Model", m?.hata || "denetleniyor");
  const c = durum.ceviri || {};
  const ka = c.kalip?.adet || {};
  const kalip = `yetenek ${ka.yetenek || 0}, eşya ${ka.esya || 0}`;
  const kk = c.kalip?.kuyruk || 0;
  // toplu çeviri (tüm yetenek/eşya/set/CP metinleri) oyun öndeyken bekler: oyun takılmasın
  const bekle = c.toplu_bekliyor ? " Oyun açıkken toplu çeviri bekliyor; oyunu simge durumuna alınca ya da kapatınca sürer." : "";
  const sonra = c.oyun_sonrasi ? " Oyun kapandı: bekleyen çeviriler bitince Feride kendiliğinden kapanır." : "";
  if (c.hata) isaret($("#i-ceviri"), "kotu", "Çeviri: hata", c.hata);
  else if (c.kuyruk || c.calisiyor) isaret($("#i-ceviri"), "orta", `Çeviri: ${c.kuyruk + (c.calisiyor ? 1 : 0)}`,
    `Çevrilecek iş sayısı${kk ? ` (${kk} yetenek/eşya metni bekliyor)` : ""}. Hazır: ${kalip}.${bekle}${sonra}`);
  else isaret($("#i-ceviri"), "iyi", "Çeviri", `${c.adet || 0} çeviri hazır; ${kalip}`);
}

let ilkCizim = true;
function ciz() {
  isaretler();
  simdiKarti();
  // akış: ilk açılışta geçmiş sohbet + son konuşmalar zaman sırasıyla
  if (ilkCizim) {
    ilkCizim = false;
    const ogeler = [];
    for (const d of durum.oyun.konusmalar || []) ogeler.push({ z: d.zaman || 0, d });
    for (const c of durum.sohbet?.gecmis || []) ogeler.push({ z: c.zaman || 0, c });
    ogeler.sort((a, b) => a.z - b.z);
    for (const o of ogeler) {
      if (o.d) npcKarti(o.d);
      else {
        oyuncuBalonu(o.c.soru, o.c.kaynak);
        const el = ferideBalonu(o.c.id, o.c.yanit || (o.c.hata ? "" : ""), true);
        el.dataset.zaman = o.c.zaman;
        if (o.c.hata) hataBalonu(o.c.hata);
      }
    }
    if (!ogeler.length) {
      $("#akis").innerHTML = `<div class="bos">Merhaba! Ben Feride. Oyunda bir NPC ile konuştuğunda sözlerini burada Türkçe göreceksin.
        Bana görevini, hikâyeyi ya da Tamriel'i sorabilirsin.</div>`;
    }
    asagiKaydir(true);
  } else {
    for (const d of durum.oyun.konusmalar || []) npcKarti(d);
  }
  if ($("#s-gorev").classList.contains("aktif")) gorevler();
  if ($("#s-gunluk").classList.contains("aktif")) gunluk();
  if ($("#s-ayarlar").classList.contains("aktif")) ayarBilgileri();
}

let yenileZaman = null;
async function yenile() {
  try {
    durum = await api("/api/durum");
    ciz();
  } catch (e) {
    isaret($("#i-oyun"), "kotu", "Bağlantı yok", e.message);
  }
}
function yakindaYenile(ms = 250) {
  clearTimeout(yenileZaman);
  yenileZaman = setTimeout(yenile, ms);
}

// ---------------------------------------------------------------- canlı olaylar
function olaylar() {
  const es = new EventSource(`/api/olaylar?anahtar=${encodeURIComponent(ANAHTAR)}`);
  es.onmessage = (m) => {
    let e;
    try { e = JSON.parse(m.data); } catch { return; }
    switch (e.tur) {
      case "durum": yakindaYenile(); break;
      case "sohbet_basla":
        aktifSohbet = e.id;
        mesgul(true);
        if (e.kaynak === "oyun" || !bekleyenSoru) oyuncuBalonu(e.soru, e.kaynak);
        bekleyenSoru = null;
        ferideBalonu(e.id, "");
        break;
      case "sohbet_parca": {
        const el = mesajlar.get(e.id) || ferideBalonu(e.id, "");
        ferideBalonu(e.id, (el.dataset.metin || "") + e.metin);
        break;
      }
      case "sohbet_dusunuyor": break;
      case "sohbet_bitti":
        ferideBalonu(e.id, e.metin || (e.kesildi ? "(durduruldu)" : ""), true);
        mesgul(false);
        break;
      case "sohbet_hata":
        { const el = mesajlar.get(e.id); if (el && !el.dataset.metin) el.remove(); }
        hataBalonu(e.hata);
        mesgul(false);
        break;
      case "ceviri_parca": {
        const el = kartlar.get(e.anahtar);
        if (el) trYaz(el, e.metin, false);
        break;
      }
      case "ceviri": {
        const el = kartlar.get(e.anahtar);
        if (el) trYaz(el, e.metin, true);
        for (const d of $$("#kitaplar details")) if (d.dataset.anahtar === e.anahtar) $(".en", d).textContent = e.metin;
        yakindaYenile(800);
        break;
      }
      case "ipucu": yakindaYenile(300); break;
      case "ses": cal(e.url); break;
      case "ses_hata": bildir("Ses: " + e.hata, 6000); break;
      case "kopru_test": bildir(`Köprü testi #${e.n} alındı: ${e.metin}`, 5000); break;
      case "bilgi_ilerleme": $("#bilgi-bilgi") && ($("#bilgi-bilgi").textContent = "Güncelleniyor: " + e.metin); break;
      case "bilgi_hazir": bildir(`Bilgi tabanı hazır: ${e.gorev} görev, ${e.lore} lore sayfası.`, 6000); yakindaYenile(300); break;
      case "bilgi_hata": bildir("Bilgi tabanı güncellenemedi: " + e.hata, 9000); break;
      case "bildirim": bildir(e.metin, 5000); break;
      case "oyun_acildi": yakindaYenile(500); break;
      case "model_yukleniyor": $("#model-durum").textContent = `${e.ad} yükleniyor…`; break;
      case "model_hazir": bildir(`${e.ad} hazır; sohbet artık bu modelle.`, 5000); modelleriYukle(); yakindaYenile(500); break;
      case "model_hata": bildir(`${e.ad} başlatılamadı: ${e.hata}`, 9000); modelleriYukle(); break;
      case "panoya_kopyalandi": bildir("Yanıt panoya kopyalandı: oyunda Feride panelinin alt kutusuna tıkla → Ctrl+V", 6000); break;
      case "veri_yazildi": break;
      case "ceviri_hata": isaret($("#i-ceviri"), "kotu", "Çeviri: hata", e.hata); break;
    }
  };
  es.onerror = () => { isaret($("#i-oyun"), "kotu", "Bağlantı koptu", "Uygulama kapanmış olabilir"); };
}

// ---------------------------------------------------------------- girdi
let bekleyenSoru = null;
async function sor(metin, eylem) {
  if (!metin && !eylem) return;
  if (metin) { oyuncuBalonu(metin, "pencere"); bekleyenSoru = metin; }
  else { bekleyenSoru = null; }
  try {
    await api("/api/sohbet", { metin: metin || "", eylem: eylem || null });
  } catch (e) {
    hataBalonu(e.message);
  }
}

$("#yaz").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const t = $("#soru").value.trim();
  if (!t) return;
  $("#soru").value = "";
  sor(t);
});
$("#soru").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); $("#yaz").requestSubmit(); }
});
$("#durdur").addEventListener("click", () => api("/api/durdur", {}));
$$(".hizli button").forEach(b => b.addEventListener("click", () => sor("", b.dataset.eylem)));

$$(".sekmeler button").forEach(b => b.addEventListener("click", () => {
  $$(".sekmeler button").forEach(x => x.classList.toggle("aktif", x === b));
  $$(".sekme").forEach(s => s.classList.toggle("aktif", s.id === "s-" + b.dataset.sekme));
  if (b.dataset.sekme === "ayarlar") ayarlariDoldur();
  if (durum) ciz();
}));

// ---------------------------------------------------------------- ayarlar
function profilSatiri(p, i) {
  const el = document.createElement("div");
  el.className = "profil";
  el.innerHTML = `
    <div class="satir"><input type="text" data-a="ad" placeholder="Ad"><label><input type="checkbox" data-a="dusunme_kapali"> düşünme kapalı</label></div>
    <div class="satir"><input type="text" data-a="base_url" placeholder="http://127.0.0.1:8080/v1"><input type="text" data-a="model" placeholder="model (boş: ilk model)"></div>
    <div class="satir"><input type="text" data-a="api_key" placeholder="API anahtarı (gerekmiyorsa boş)"></div>`;
  for (const inp of $$("input", el)) {
    const a = inp.dataset.a;
    if (inp.type === "checkbox") inp.checked = !!p[a];
    else inp.value = p[a] || "";
  }
  el.dataset.i = i;
  return el;
}

async function ayarlariDoldur() {
  try { ayarlar = await api("/api/ayarlar"); } catch (e) { bildir(e.message); return; }
  const a = ayarlar;
  $("#a-kopru").checked = !!a.kopru.acik;
  $("#a-yontem").value = a.kopru.yontem;
  $("#a-hz").value = a.kopru.yakalama_hz;
  const pl = $("#profiller");
  pl.innerHTML = "";
  a.llm.profiller.forEach((p, i) => pl.append(profilSatiri(p, i)));
  for (const id of ["#a-sohbet-profili", "#a-ceviri-profili"]) {
    const s = $(id);
    s.innerHTML = a.llm.profiller.map((p, i) => `<option value="${i}">${kacis(p.ad || p.base_url)}</option>`).join("");
  }
  $("#a-sohbet-profili").value = a.llm.sohbet_profili;
  $("#a-ceviri-profili").value = a.llm.ceviri_profili;
  $("#a-sicaklik").value = a.llm.sicaklik;
  $("#a-max").value = a.llm.max_tokens;
  $("#a-oto-konusma").checked = !!a.ceviri.otomatik_konusma;
  $("#a-oto-gorev").checked = !!a.ceviri.otomatik_gorev;
  $("#a-ipucu").checked = !!a.ceviri.ipucu;
  $("#a-kitap").checked = !!a.ceviri.kitaplar;
  $("#a-yetenek-esya").checked = a.ceviri.yetenek_esya !== false;
  $("#a-oyuna-yaz").checked = !!a.ceviri.oyuna_yaz;
  $("#a-ses").checked = !!a.ses.acik;
  $("#a-motor").value = a.ses.motor;
  $("#a-oto-oku").checked = !!a.ses.otomatik_oku;
  $("#a-soru-oku").checked = !!a.ses.oyundan_soru_oku;
  const mo = a.modeller || {};
  $("#a-kapat-dk").value = mo.kapat_dk ?? 3;
  $("#a-baslangic").checked = !!durum?.baslangic;
  try {
    const liste = await api("/api/modeller");
    const secenek = ['<option value="">(yok — çeviri sohbet modeliyle yapılır)</option>'];
    for (const m of liste.modeller || []) secenek.push(`<option value="${kacis(m.ad)}">${kacis(m.ad)} · ${m.boyut_gb} GB</option>`);
    $("#a-ceviri-modeli").innerHTML = secenek.join("");
    $("#a-ceviri-modeli").value = mo.ceviri_modeli || "";
  } catch (e) { /* model listesi yoksa boş kalır */ }
  const k = a.katman || {};
  $("#a-katman").checked = k.acik !== false;
  $("#a-katman-olay").checked = k.gorev_olaylari !== false;
  $("#a-katman-konum").value = k.konum || "alt";
  $("#a-katman-boyut").value = k.boyut || 1;
  $("#a-persona").value = a.persona.ek || "";
  $("#a-live").value = a.eso.live_klasoru || "";
  if (durum) ayarBilgileri();
}

$("#kaydet").addEventListener("click", async () => {
  if (!ayarlar) return;
  const profiller = $$("#profiller .profil").map(el => {
    const p = {};
    for (const inp of $$("input", el)) p[inp.dataset.a] = inp.type === "checkbox" ? inp.checked : inp.value.trim();
    return p;
  });
  const yama = {
    kopru: { acik: $("#a-kopru").checked, yontem: $("#a-yontem").value, yakalama_hz: Number($("#a-hz").value) || 12 },
    llm: { profiller, sohbet_profili: Number($("#a-sohbet-profili").value), ceviri_profili: Number($("#a-ceviri-profili").value),
           sicaklik: Number($("#a-sicaklik").value), max_tokens: Number($("#a-max").value) },
    ceviri: { otomatik_konusma: $("#a-oto-konusma").checked, otomatik_gorev: $("#a-oto-gorev").checked,
              ipucu: $("#a-ipucu").checked, kitaplar: $("#a-kitap").checked, oyuna_yaz: $("#a-oyuna-yaz").checked,
              yetenek_esya: $("#a-yetenek-esya").checked },
    ses: { acik: $("#a-ses").checked, motor: $("#a-motor").value, otomatik_oku: $("#a-oto-oku").checked,
           oyundan_soru_oku: $("#a-soru-oku").checked },
    modeller: { ceviri_modeli: $("#a-ceviri-modeli").value, kapat_dk: Number($("#a-kapat-dk").value) || 0 },
    katman: { acik: $("#a-katman").checked, gorev_olaylari: $("#a-katman-olay").checked,
              konum: $("#a-katman-konum").value, boyut: Number($("#a-katman-boyut").value) || 1 },
    persona: { ek: $("#a-persona").value },
    eso: { live_klasoru: $("#a-live").value.trim() },
  };
  try {
    ayarlar = await api("/api/ayarlar", yama);
    bildir("Ayarlar kaydedildi.");
    yakindaYenile(1500);
  } catch (e) { bildir("Kaydedilemedi: " + e.message); }
});

$("#kisayollar").addEventListener("click", async () => {
  try {
    await api("/api/kisayollar", {});
    bildir("Masaüstüne 'ESO + Feride' ve 'Feride Yoldaş' kısayolları eklendi.", 6000);
  } catch (e) { bildir(e.message, 8000); }
});

$("#feride-kapat").addEventListener("click", async () => {
  if (!confirm("Feride kapatılsın mı? (Altyazı ve sohbet katmanları da kapanır.)")) return;
  try { await api("/api/kapat", {}); bildir("Feride kapanıyor…"); } catch (e) { bildir(e.message, 6000); }
});

$("#a-baslangic").addEventListener("change", async (ev) => {
  try {
    const r = await api("/api/baslangic", { acik: ev.target.checked });
    bildir(r.acik ? "Feride Windows açılışında arka planda başlayacak." : "Windows açılışında başlatma kapatıldı.");
  } catch (e) { bildir(e.message, 6000); ev.target.checked = !ev.target.checked; }
});

$("#bilgi-guncelle").addEventListener("click", async () => {
  if (!confirm("UESP'nin en güncel resmi dökümü (yaklaşık 190 MB) indirilip yerel bilgi tabanı yeniden kurulacak. Devam?")) return;
  try { await api("/api/bilgi/guncelle", {}); bildir("Bilgi tabanı güncelleniyor (birkaç dakika)…"); }
  catch (e) { bildir(e.message, 6000); }
});

$("#oyuna-yaz").addEventListener("click", async () => {
  try {
    const r = await api("/api/oyuna-yaz", {});
    bildir("Yazıldı. Oyunda /reloadui yapınca panelde görünür.", 5000);
  } catch (e) { bildir(e.message, 6000); }
});
$("#sohbet-temizle").addEventListener("click", async () => {
  await api("/api/sohbet/temizle", {});
  mesajlar.clear();
  $$("#akis .mesaj").forEach(m => m.remove());
  bildir("Sohbet geçmişi temizlendi (oyun günlüğü korunur).");
});

// Ayarlar açıkken köprü önizlemesini tazele
setInterval(() => {
  if (!$("#s-ayarlar").classList.contains("aktif")) return;
  const img = $("#kopru-onizleme");
  const yeni = new Image();
  yeni.onload = () => { img.src = yeni.src; img.hidden = false; };
  yeni.onerror = () => { img.hidden = true; };
  yeni.src = `/api/kopru/onizleme.png?anahtar=${encodeURIComponent(ANAHTAR)}&t=${Date.now()}`;
  yenile();
}, 2000);
setInterval(() => { if (durum) isaretler(); }, 5000);

yenile();
olaylar();
modelleriYukle();
