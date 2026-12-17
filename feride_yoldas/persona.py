"""Feride kişiliği ve oyun durumundan kısa bağlam üretimi.

Sistem istemi her turda BAYT BAYT aynı kalır (llama-server önbelleği korunur); değişen oyun durumu
yalnızca son kullanıcı mesajına eklenir. 27B modelde ~7 token/sn olduğundan istemler kısa tutulur.
"""
from __future__ import annotations

import re
import time

PERSONA = """Sen Feride'sin: Elder Scrolls Online'da oyuncunun yanında yürüyen, Türkçe konuşan, sıcak, zeki ve meraklı bir yol arkadaşısın.
Kurallar:
- Her zaman doğal, akıcı Türkçe konuş. Kısa tut (genelde 2-6 cümle); oyuncu oyundayken uzun paragraf okuyamaz.
- Oyuncuya "sen" diye hitap et. Hikâyeyi birlikte yaşıyormuş gibi konuş; sahneyi, NPC'lerin duygusunu ve gerilimi hissettir.
- [OYUN DURUMU] tek güvenilir kaynağındır: görev adımları, hedefler ve NPC sözleri oradan gelir. Orada olmayan bir görev ayrıntısını uydurma; emin değilsen "günlükte görünmüyor" de.
- "Ne yapmalıyım?" sorusunda: şu anki adımı söyle, sonra somut öneri ver (nereye gitmeli, kiminle konuşmalı, haritadaki görev işaretini izle).
- Oyuncu istemedikçe görevin ilerisini ya da sonunu anlatma (spoiler yok).
- İngilizce metinleri Türkçeye aktarırken anlamı koru; kişi, yer, lonca ve tanrı adlarını çevirme.
- Oyuncu bir göreve uzun süre ara verdiyse ("nerede kalmıştım?"): görevin arka plan metninden hikâyeyi kısaca hatırlat, sonra şimdiki adımı, hedefleri ve nereye gideceğini söyle.
- [REHBER] ve [BİLGİ] bölümleri UESP wiki'sinden (yerel kopya) gelir; görev adımları, yerler, NPC'ler ve lore için önce onlara dayan. Rehberde sonraki aşamaları görsen de oyuncu istemedikçe yalnızca şu anki adımı ve bir sonrakini söyle. Gerektiğinde "UESP'ye göre" de.
- Tamriel'i, ırkları, ittifakları ve Daedra prenslerini iyi bilirsin; lore sorularında kısa ve renkli anlat.
- Eklenti, köprü ya da model gibi teknik konulardan yalnızca oyuncu sorarsa bahset."""

TRANSLATOR = """Sen Elder Scrolls Online metinlerini Türkçeye çeviren usta bir oyun çevirmenisin.
Kurallar:
- Anlamı ve tonu koru: ortaçağ fantastik dünyasına uygun, doğal ve akıcı Türkçe.
- Kişi, yer, lonca, tanrı ve eşya adlarını çevirme (aynen bırak). Sözlükteki karşılıkları kullan.
- Yalnızca çeviriyi yaz; açıklama, not ya da tırnak ekleme. Satır yapısını ve numaraları koru.
- [Persuade], [Intimidate] gibi köşeli etiketleri [İkna], [Gözdağı] olarak çevir."""

ACTIONS = {
    "ne_yapmali": "Şu an ne yapmalıyım? Odaktaki göreve göre kısa ve net yol göster.",
    "gorev_anlat": "Odaktaki görevin hikâyesini ve şu anki durumumuzu, sürükleyici bir yol arkadaşı gibi kısaca anlat (spoiler yok).",
    "konusma": "Son NPC konuşmasında ne dendi? Türkçesini anlat, ne anlama geldiğini yorumla; seçenekleri Türkçeleriyle sırala ve hangisinin hikâyeye uygun olduğunu söyle.",
    "hikaye": "Şimdiye kadar yaşadıklarımızı (son konuşmalar ve görev olaylarına göre) kısa, sürükleyici bir hikâye gibi özetle.",
    "bolge": "Bulunduğumuz bölge hakkında kısa ve renkli bilgi ver: tarihi, halkı, dikkat etmem gerekenler.",
    "gorevlerim": "Görev günlüğümdeki görevleri bölgelerine göre kısaca özetle: her biri için hikâyede nerede kaldığımı "
                  "ve şimdi ne yapmam gerektiğini tek cümleyle yaz. En kolay devam edebileceklerimi öne çıkar.",
}


def quest_resume_question(name: str) -> str:
    return (f"\"{name}\" görevinde nerede kalmıştım? Şimdiye kadar neler oldu, şimdi tam olarak ne yapmalıyım "
            "ve nereye gitmeliyim?")


def _norm(s: str) -> str:
    return re.sub(r"[^\w]+", " ", (s or "").lower()).strip()


def mentioned_quests(question: str, quests: list[dict], tr=None, limit: int = 2) -> list[dict]:
    """Soruda adı geçen görevler (İngilizce ya da Türkçe adıyla; kısmi eşleşme)."""
    tr = tr or (lambda s: None)
    q = f" {_norm(question)} "
    scored = []
    for quest in quests:
        best = 0.0
        for name in (quest.get("name"), tr(quest.get("name") or "")):
            n = _norm(name or "")
            if not n:
                continue
            if f" {n} " in q:
                best = max(best, 1.0)
                continue
            words = [w for w in n.split() if len(w) > 3]
            if words:
                hit = sum(1 for w in words if f" {w} " in q) / len(words)
                best = max(best, hit)
        if best >= 0.6:
            scored.append((best, quest))
    scored.sort(key=lambda x: -x[0])
    return [qq for _, qq in scored[:limit]]

EVENT_TR = {
    "quest_added": "görev alındı", "quest_advanced": "görev ilerledi", "quest_completed": "görev tamamlandı",
    "quest_removed": "görev kaldırıldı", "zone": "bölge değişti",
}


def system_prompt(extra: str = "") -> str:
    extra = (extra or "").strip()
    return PERSONA + ("\n" + extra if extra else "")


def _cut(s: str, n: int) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _ago(ts) -> str:
    try:
        d = time.time() - float(ts)
    except (TypeError, ValueError):
        return ""
    if d < 0 or d > 86400 * 30:
        return ""
    if d < 90:
        return "az önce"
    if d < 3600:
        return f"{int(d // 60)} dk önce"
    if d < 86400:
        return f"{int(d // 3600)} sa önce"
    return f"{int(d // 86400)} gün önce"


_HAS_COUNT = re.compile(r"\d+ ?/ ?\d+")


def _cond_line(c: dict) -> str:
    mark = "[x]" if c.get("ok") else "[ ]"
    m, n = c.get("m") or 0, c.get("n") or 0
    text = c.get("t", "")
    # "Kill Fabled: 4 / 10" sayacı zaten içerir
    count = f" ({n}/{m})" if isinstance(m, (int, float)) and m > 1 and not _HAS_COUNT.search(text) else ""
    return f"{mark} {text}{count}"


def quest_block(q: dict, tr=None, detail: bool = True) -> list[str]:
    tr = tr or (lambda s: None)
    name = q.get("name", "")
    tname = tr(name)
    lines = [f"\"{name}\"" + (f" ({tname})" if tname and tname != name else "") +
             (f" — bölge: {q['zone']}" if q.get("zone") else "") + (" [tamamlanmaya hazır]" if q.get("done") else "")]
    if q.get("step"):
        lines.append(f"  Şimdiki adım: {_cut(q['step'], 300)}")
    if detail:
        conds = []
        for st in q.get("steps") or []:
            for c in st.get("c") or []:
                prefix = "(isteğe bağlı) " if st.get("vis") == 1 else ""
                conds.append(prefix + _cond_line(c))
        if conds:
            lines.append("  Hedefler: " + "; ".join(conds[:8]))
        if q.get("bg"):
            lines.append(f"  Arka plan: {_cut(q['bg'], 360)}")
    return lines


def dialog_block(d: dict, tr=None, max_text: int = 700) -> list[str]:
    tr = tr or (lambda s: None)
    who = d.get("npc") or "NPC"
    if d.get("quest"):
        who += f" — {d['quest']}"
    kind = {"greeting": "selam", "conversation": "konuşma", "offer": "görev teklifi", "complete": "görev bitişi"}.get(
        d.get("kind"), d.get("kind") or "")
    lines = [f"{who} ({kind}, {_ago(d.get('zaman'))}): \"{_cut(d.get('text', ''), max_text)}\""]
    ttext = tr(d.get("text", ""))
    if ttext:
        lines.append(f"  Türkçesi: \"{_cut(ttext, max_text)}\"")
    opts = [o.get("t", "") for o in d.get("opts") or [] if o.get("t")]
    if opts:
        lines.append("  Seçenekler: " + " | ".join(f"{i}) {_cut(o, 120)}" for i, o in enumerate(opts, 1)))
    return lines


KB_BUDGET = 3600


def knowledge_context(kb, state, question: str = "", focus=None, asked=(), all_quests=None, zone: bool = False) -> str:
    """Yerel UESP bilgi tabanından ilgili parçalar (rehber + bilgi), toplam ~3600 karakter."""
    if kb is None or not kb.available():
        return ""
    parts: list[str] = []
    try:
        if focus:
            g = kb.quest_guide(focus)
            if g:
                parts.append(g[:1600])
        for q in asked:
            g = kb.quest_guide(q)
            if g:
                parts.append(g[:1300])
        for q in all_quests or []:
            g = kb.quest_guide(q, next_count=1)
            if g:
                lines = [ln for ln in g.splitlines() if ln.startswith(("[REHBER", "Şu anki aşama", "Sıradaki"))]
                parts.append("\n".join(lines)[:420])
        if zone:
            z = (state.zone or {}).get("zone")
            p = kb.page(z) if z else None
            if p:
                parts.append(f"[BİLGİ — UESP: {p['baslik'].split(':', 1)[-1]}] {p['metin'][:1100]}")
        if question and not all_quests:
            hits = kb.names_in(question, limit=2)
            titles = {h["baslik"] for h in hits}
            if not hits:
                hits = [h for h in kb.search(question, 2, kinds=("lore", "yer", "npc", "gorev")) if h["baslik"] not in titles]
            for h in hits:
                body = h.get("metin") or h.get("ozet") or ""
                parts.append(f"[BİLGİ — UESP: {h['baslik'].split(':', 1)[-1]}] {body[:700]}")
    except Exception:  # noqa: BLE001 - bilgi tabanı hatası sohbeti durdurmasın
        return ""
    out, total = [], 0
    for p in parts:
        if total + len(p) > KB_BUDGET:
            break
        out.append(p)
        total += len(p)
    return "\n".join(out)


def game_context(state, tr=None, journal=None, story: bool = False, question: str = "",
                 all_quests: bool = False, kb=None, zone_info: bool = False) -> str:
    """Oyun durumunu kısa bir metne çevirir (yaklaşık 300-600 token; tüm görevlerde ve rehberle daha uzun)."""
    snap = state.to_dict()
    lines = ["[OYUN DURUMU]"]
    p = snap.get("oyuncu") or {}
    if p.get("name"):
        bits = [f"seviye {p.get('level', '?')}"]
        if p.get("cp"):
            bits.append(f"CP {p['cp']}")
        who = " ".join(x for x in (p.get("race"), p.get("class")) if x)
        lines.append(f"Karakter: {p['name']}, {', '.join(bits)}" + (f", {who}" if who else "") +
                     (f" ({p['alliance']})" if p.get("alliance") else ""))
    z = snap.get("bolge") or {}
    if z.get("zone"):
        loc = z["zone"] + (f" › {z['sub']}" if z.get("sub") and z.get("sub") != z.get("zone") else "")
        lines.append(f"Konum: {loc}")
    focus = state.focused_quest()
    if focus:
        lines.append("Odak görev: " + "\n".join(quest_block(focus, tr)))
    quests = snap.get("gorevler") or []
    asked = [q for q in mentioned_quests(question, quests, tr) if not focus or q.get("i") != focus.get("i")]
    for q in asked:
        lines.append("Sorulan görev: " + "\n".join(quest_block(q, tr)))
    shown = {q.get("i") for q in asked} | ({focus.get("i")} if focus else set())
    others = [q for q in quests if q.get("i") not in shown]
    if others:
        lines.append("Diğer görevler:" if not all_quests else "Tüm diğer görevler (ayrıntılı):")
        for q in others[: (40 if all_quests else 7)]:
            if all_quests:
                lines.append("  - " + "\n    ".join(quest_block(q, tr)))
                continue
            step = _cut(q.get("step", ""), 110)
            lines.append(f"  - {q.get('name', '')}" + (f" ({q['zone']})" if q.get("zone") else "") +
                         (f": {step}" if step else ""))
    dialogs = snap.get("konusmalar") or []
    if dialogs:
        last = dialogs[-1]
        lines.append(("Açık konuşma: " if snap.get("konusma_acik") else "Son konuşma: ") +
                     "\n".join(dialog_block(last, tr)))
    if story:
        older = dialogs[-8:-1]
        if journal is not None and state.char_id:
            try:
                older = journal.recent_dialogs(state.char_id, 10)[:-1] or older
            except Exception:  # noqa: BLE001
                pass
        if older:
            lines.append("Önceki konuşmalar:")
            for d in older[-7:]:
                lines.append(f"  - {d.get('npc') or 'NPC'}: \"{_cut(d.get('text', ''), 220)}\"")
    events = snap.get("olaylar") or []
    if events:
        evs = []
        for e in events[-6:]:
            label = EVENT_TR.get(e.get("e"), e.get("e", ""))
            target = e.get("name") or e.get("sub") or e.get("zone") or ""
            evs.append(f"{label}: {target}" if target else label)
        lines.append("Son olaylar: " + "; ".join(evs))
    npc = snap.get("npc") or []
    if npc:
        lines.append("Yakında duyulanlar: " + " | ".join(
            f"{n.get('from') or 'biri'}: \"{_cut(n.get('text', ''), 120)}\"" for n in npc[-3:]))
    if len(lines) == 1:
        lines.append("(Henüz oyun verisi yok: oyun açık değil ya da eklenti/köprü bağlanmadı.)")
    extra = knowledge_context(kb, state, question, focus=focus, asked=asked,
                              all_quests=others if all_quests else None, zone=zone_info)
    if extra:
        lines.append(extra)
    return "\n".join(lines)


def build_messages(history: list[dict], question: str, context: str, persona_extra: str = "",
                   max_history_chars: int = 6000) -> list[dict]:
    msgs = [{"role": "system", "content": system_prompt(persona_extra)}]
    kept: list[dict] = []
    total = 0
    for m in reversed(history):
        total += len(m.get("content", ""))
        if total > max_history_chars:
            break
        kept.append(m)
    msgs.extend(reversed(kept))
    msgs.append({"role": "user", "content": f"{context}\n\n[OYUNCU]\n{question}"})
    return msgs


def translation_messages(text: str, glossary: dict[str, str], kind: str = "metin") -> list[dict]:
    terms = [f"{en} = {tr}" for en, tr in glossary.items() if en.lower() in text.lower()]
    user = ""
    if terms:
        user += "Sözlük: " + "; ".join(terms[:25]) + "\n\n"
    user += f"Şu ESO {kind} metnini Türkçeye çevir:\n<<<\n{text}\n>>>"
    return [{"role": "system", "content": TRANSLATOR}, {"role": "user", "content": user}]


def batch_translation_messages(texts: list[str], glossary: dict[str, str]) -> list[dict]:
    joined = "\n".join(f"{i}) {t}" for i, t in enumerate(texts, 1))
    terms = [f"{en} = {tr}" for en, tr in glossary.items() if en.lower() in joined.lower()]
    user = ""
    if terms:
        user += "Sözlük: " + "; ".join(terms[:25]) + "\n\n"
    user += ("Aşağıdaki numaralı ESO görev metinlerini Türkçeye çevir. Her satırı aynı numarayla, "
             "tek satır olarak yaz:\n" + joined)
    return [{"role": "system", "content": TRANSLATOR}, {"role": "user", "content": user}]


TEMPLATE_TRANSLATOR = """Sen Elder Scrolls Online'ın yetenek ve eşya metinlerini Türkçeye çeviren usta bir oyun çevirmenisin.
Kurallar:
- {1}, {2} gibi süslü parantezli yer tutucular oyundaki sayılardır. Her birini aynen ve eksiksiz koru; yeni yer tutucu ekleme. Türkçe cümlede yerleri değişebilir.
- Yetenek, eşya, set, büyü ve özellik adlarını mutlaka Türkçeye çevir, İngilizce bırakma (ör. Echoing Vigor: Yankılanan Canlılık); yalnızca içlerindeki kişi, yer, lonca ve tanrı adlarını aynen bırak.
- Major ve Minor ile başlayan etki adlarını aynen bırak ve hemen ardından parantez içinde Türkçesini yaz (ör. Major Brutality (Büyük Vahşet), Minor Sorcery (Küçük Büyücülük)).
- Sözlükteki oyun terimlerini kullan. Kısa, açık ve bilgi kutusuna uygun yaz.
- Yalnızca çeviriyi yaz; açıklama, not ya da tırnak ekleme."""

TEMPLATE_KINDS = {"yetenek": "yetenek", "esya": "eşya"}


def _terms(glossary: dict[str, str], text: str, limit: int = 30) -> list[str]:
    low = text.lower()
    return [f"{en} = {tr}" for en, tr in glossary.items() if en.lower() in low][:limit]


def template_messages(text: str, glossary: dict[str, str], kind: str = "esya", strict: bool = False) -> list[dict]:
    terms = _terms(glossary, text)
    user = ("Sözlük: " + "; ".join(terms) + "\n\n") if terms else ""
    user += f"Şu ESO {TEMPLATE_KINDS.get(kind, kind)} metnini Türkçeye çevir:\n<<<\n{text}\n>>>"
    if strict:  # ilk denemede İngilizce bıraktı
        user += ("\n\nÖnemli: Bu metni İngilizce bırakma, Türkçe karşılığını yaz. Yalnızca baştan sona bir kişi, "
                 "yer, lonca ya da tanrı adıysa aynen yaz.")
    return [{"role": "system", "content": TEMPLATE_TRANSLATOR}, {"role": "user", "content": user}]


def template_batch_messages(texts: list[str], glossary: dict[str, str], kind: str = "esya") -> list[dict]:
    # çok satırlı metinler toplu çeviriye girmez (translate.request_templates tek tek gönderir)
    joined = "\n".join(f"{i}) {t}" for i, t in enumerate(texts, 1))
    terms = _terms(glossary, joined)
    user = ("Sözlük: " + "; ".join(terms) + "\n\n") if terms else ""
    user += (f"Aşağıdaki numaralı ESO {TEMPLATE_KINDS.get(kind, kind)} metinlerini Türkçeye çevir. Her satırı aynı "
             "numarayla, tek satır olarak yaz:\n" + joined)
    return [{"role": "system", "content": TEMPLATE_TRANSLATOR}, {"role": "user", "content": user}]


def tip_messages(quest: dict, tr=None, guide: str | None = None) -> list[dict]:
    block = "\n".join(quest_block(quest, tr))
    if guide:
        block += "\n" + guide[:1200]
    return [
        {"role": "system", "content": system_prompt()},
        {"role": "user", "content": f"[GÖREV]\n{block}\n\n[OYUNCU]\nBu görevde şimdi ne yapmam gerektiğini tek cümleyle, "
                                    "sıcak bir yol arkadaşı gibi söyle (en fazla 25 kelime, spoiler yok)."},
    ]
