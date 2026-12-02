"""Oyun üstü katmanlar: Türkçe altyazı + oyun içi panelin üstünde canlı sohbet.

ESO eklentileri dışarıdan canlı veri alamaz; bu yüzden Türkçe metin oyunun içine anında konamaz.
Bu katmanlar ayrı pencerelerdir (Discord katmanı gibi): oyuna dokunmaz, girdi göndermez, tıklamaları
alttaki oyuna geçirir ve odak çalmaz.
  * Altyazı: o an açık NPC konuşmasının Türkçesi ve seçenekleri (ekranın altında).
  * Sohbet: oyun içi Feride paneli açık ve "Sohbet" sekmesindeyken, panelin metin alanının tam
    üstünde Feride ile yazışma akar. Soruyu paneldeki kutuya yazarsın, yanıt burada canlı belirir.
"""
from __future__ import annotations

import logging
import signal
import sys
import time

log = logging.getLogger("feride.katman")

BG = "#16121d"
GOLD = "#e8b85a"
TEXT = "#f3eefb"
SOFT = "#cdc4e0"
PANEL_BG = "#0f0d14"

EVENT_TR = {"quest_added": "Yeni görev", "quest_advanced": "Görev ilerledi", "quest_completed": "Görev tamamlandı"}
MAX_DIALOG_OPEN = 90.0   # konuşma bitişi kaçarsa en fazla bu kadar görünür
PANEL_STALE = 3600.0     # panel bilgisi bundan eskiyse yok say


def compose(dialog: dict | None, tr, partial=None, max_opts: int = 6) -> dict | None:
    """Altyazı içeriği (saf fonksiyon; testlerde kullanılır)."""
    if not dialog:
        return None
    partial = partial or (lambda s: None)
    text = dialog.get("text") or ""
    tr_text = tr(text) if text else ""
    pending = False
    if text and not tr_text:
        tr_text = partial(text) or ""
        pending = True
    opts = []
    for i, o in enumerate((dialog.get("opts") or [])[:max_opts], 1):
        t = o.get("t") or ""
        if t:
            opts.append(f"{i}) {tr(t) or t}")
    who = dialog.get("npc") or "NPC"
    if dialog.get("quest"):
        q = dialog["quest"]
        who += f" — {tr(q) or q}"
    return {"who": who, "text": tr_text or "(Feride çeviriyor…)", "opts": opts, "pending": pending,
            "key": (dialog.get("kind"), dialog.get("npc"), text)}


def compose_event(event: dict | None, quests: dict, tr) -> dict | None:
    """Görev olayı için kısa bildirim (ör. 'Görev ilerledi: …')."""
    if not event or event.get("e") not in EVENT_TR:
        return None
    name = event.get("name") or ""
    q = quests.get(event.get("i")) if event.get("i") is not None else None
    step = (q or {}).get("step") or ""
    line = tr(step) or step if event.get("e") != "quest_completed" else ""
    return {"who": f"{EVENT_TR[event['e']]}: {tr(name) or name}", "text": line, "opts": [], "pending": False,
            "key": ("olay", event.get("e"), name, event.get("zaman"))}


def dialog_visible(dialog: dict | None, dialog_open: bool, opened_at: float, hide_after: float, now: float) -> bool:
    """Altyazı görünmeli mi? Yalnızca canlı açılan konuşma; tekrar yayınlar ve eski konuşmalar görünmez."""
    if not dialog:
        return False
    if now - float(dialog.get("zaman") or 0) > 180:
        return False
    still_open = dialog_open and now - opened_at < MAX_DIALOG_OPEN
    return still_open or now < hide_after


def chat_lines(chat_log: list[dict], limit: int = 8) -> list[tuple[str, str]]:
    """Sohbet katmanı satırları: (tür, metin) — tür: 'sen' | 'feride' | 'hata' | 'bekle'."""
    out: list[tuple[str, str]] = []
    for e in chat_log[-limit:]:
        if e.get("soru"):
            out.append(("sen", f"Sen: {e['soru']}"))
        if e.get("hata"):
            out.append(("hata", f"Feride: (hata) {e['hata']}"))
        elif e.get("yanit"):
            out.append(("feride", f"Feride: {e['yanit']}"))
        elif not e.get("bitti"):
            out.append(("bekle", "Feride düşünüyor…"))
    return out


def panel_chat_rect(panel: dict | None, now: float) -> tuple[int, int, int, int] | None:
    """Panelin metin alanı (oyun penceresine göre piksel) — panel açık ve Sohbet sekmesindeyse."""
    if not panel or not panel.get("vis") or panel.get("tab") != "sohbet":
        return None
    if now - float(panel.get("alindi") or 0) > PANEL_STALE:
        return None
    try:
        x, y, w, h = (int(round(float(panel[k]))) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        return None
    if w < 80 or h < 40:
        return None
    return x, y, w, h


GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80  # görev çubuğunda ve Alt+Tab'da yok
WS_EX_APPWINDOW = 0x40000  # görev çubuğu düğmesi: kaldırılır
# LAYERED | TRANSPARENT (tıklamalar oyuna geçer) | TOOLWINDOW | NOACTIVATE (odak çalmaz) | TOPMOST
OVERLAY_EX = 0x80000 | 0x20 | WS_EX_TOOLWINDOW | 0x08000000 | 0x8
_U32 = None


def _user32():
    global _U32
    if _U32 is None:
        import ctypes

        u = ctypes.WinDLL("user32")
        u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        u.GetParent.restype = ctypes.c_void_p
        u.GetParent.argtypes = [ctypes.c_void_p]
        u.IsWindowVisible.argtypes = [ctypes.c_void_p]
        u.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        _U32 = u
    return _U32


def overlay_style(widget) -> int | None:
    """Tk sarmalayıcı penceresinin genişletilmiş stili (Windows; test ve teşhis için)."""
    if sys.platform != "win32":
        return None
    u = _user32()
    hwnd = u.GetParent(widget.winfo_id()) or widget.winfo_id()
    return u.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF


def _click_through(widget):
    """Pencereyi tıklamaları geçiren, odak çalmayan, görev çubuğunda görünmeyen, en üstte duran katman yapar.

    Tk, -alpha ilk kez verildiğinde genişletilmiş stili kendi değerine sıfırlar; bu yüzden _prepare önce
    saydamlığı verir, sonra bunu çağırır. Göster/gizle sırasında da çağrılır: stil bir yerde silindiyse yeniden
    verilir; araç penceresi bayrağı görünür pencereden gittiyse gizle-göster ile görev çubuğu düğmesi kalkar."""
    if sys.platform != "win32":
        return None
    u = _user32()
    hwnd = u.GetParent(widget.winfo_id()) or widget.winfo_id()
    cur = u.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    want = (cur | OVERLAY_EX) & ~WS_EX_APPWINDOW
    if want != cur:
        cycle = bool(u.IsWindowVisible(hwnd)) and not (cur & WS_EX_TOOLWINDOW)
        if cycle:
            u.ShowWindow(hwnd, 0)  # SW_HIDE
        u.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, want)
        if cycle:
            u.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
    return hwnd


class SubtitleOverlay:
    def __init__(self, app):
        import tkinter as tk

        self.tk = tk
        self.app = app
        self.settings = app.settings
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Feride altyazı")
        self._style_window(self.root, BG)
        self.frame = tk.Frame(self.root, bg=BG, padx=20, pady=12, highlightthickness=2, highlightbackground="#8a5e27")
        self.frame.pack(fill="both", expand=True)
        self.who = tk.Label(self.frame, bg=BG, fg=GOLD, anchor="w", justify="left")
        self.text = tk.Label(self.frame, bg=BG, fg=TEXT, anchor="w", justify="left")
        self.opts = tk.Label(self.frame, bg=BG, fg=SOFT, anchor="w", justify="left")
        self.who.pack(fill="x")
        self.text.pack(fill="x", pady=(4, 0))
        self.opts.pack(fill="x", pady=(6, 0))
        # oyun içi panelin üstündeki sohbet penceresi (görev çubuğunda hiç görünmesin diye önce gizli kurulur)
        self.chat = tk.Toplevel(self.root)
        self.chat.withdraw()
        self.chat.title("Feride sohbet")
        self._style_window(self.chat, PANEL_BG)
        self.chat_text = tk.Text(self.chat, bg=PANEL_BG, fg=TEXT, bd=0, highlightthickness=0, wrap="word",
                                 padx=10, pady=8, cursor="arrow")
        self.chat_text.pack(fill="both", expand=True)
        self.chat_text.tag_configure("sen", foreground=GOLD)
        self.chat_text.tag_configure("feride", foreground=TEXT)
        self.chat_text.tag_configure("bekle", foreground=SOFT)
        self.chat_text.tag_configure("hata", foreground="#ff9c9c")
        self.chat_text.tag_configure("bos", spacing1=6)
        self.shown = False
        self.chat_shown = False
        self.chat_sig = None
        self.hide_after = 0.0
        self.event_seen = None
        self.event_until = 0.0
        self.stop_flag = False
        self.font_px = 0
        for win in (self.root, self.chat):
            self._prepare(win)

    # ------------------------------------------------------------ pencere
    def _style_window(self, win, bg):
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=bg)

    def _prepare(self, win):
        # Pencere gizliyken kurulur, ilk kez ancak stil verildikten sonra gösterilir: araç penceresi (görev
        # çubuğunda ve Alt+Tab'da yok), tıklamaları geçirir, odak çalmaz. Sıra önemli: önce saydamlık
        # (Tk ilk -alpha'da stili sıfırlar), sonra stil. Gizlemek = saydamlık 0 + ekran dışı.
        win.withdraw()
        win.attributes("-alpha", 0.0)
        win.geometry("10x10+-3000+-3000")
        win.update_idletasks()
        _click_through(win)
        win.deiconify()

    def _game_rect(self):
        from . import capture

        hwnd = capture.find_eso_window()
        if not hwnd:
            return None, None
        return hwnd, capture.client_rect(hwnd)

    def _game_in_front(self, game_hwnd) -> bool:
        if not self.settings.get("katman.sadece_oyunda", True):
            return True
        from . import capture

        return game_hwnd is not None and capture.is_foreground(game_hwnd)

    def _apply_fonts(self, gh: int):
        scale = max(0.7, min(2.2, gh / 1080)) * float(self.settings.get("katman.boyut", 1.0) or 1.0)
        px = int(round(19 * scale))
        if px == self.font_px:
            return
        self.font_px = px
        self.who.configure(font=("Segoe UI Semibold", -int(px * 0.85)))
        self.text.configure(font=("Segoe UI", -px))
        self.opts.configure(font=("Segoe UI", -int(px * 0.85)))
        self.chat_text.configure(font=("Segoe UI", -int(px * 0.85)))

    def _place(self, rect):
        gx, gy, gw, gh = rect
        width = int(min(1250, max(520, gw * 0.42)))
        wrap = width - 48
        for lbl in (self.who, self.text, self.opts):
            lbl.configure(wraplength=wrap)
        self.root.update_idletasks()
        h = self.root.winfo_reqheight()
        x = gx + (gw - width) // 2
        if self.settings.get("katman.konum", "alt") == "ust":
            y = gy + int(gh * 0.07)
        else:
            y = gy + int(gh * 0.84) - h
        self.root.geometry(f"{width}x{h}+{x}+{y}")

    def _show(self, content, rect):
        self.who.configure(text=content["who"])
        self.text.configure(text=content["text"], fg=SOFT if content["pending"] else TEXT)
        self.opts.configure(text="\n".join(content["opts"]))
        if content["opts"]:
            self.opts.pack(fill="x", pady=(6, 0))
        else:
            self.opts.pack_forget()
        self._place(rect)
        if not self.shown:
            self.root.attributes("-alpha", float(self.settings.get("katman.saydamlik", 0.9) or 0.9))
            self.root.attributes("-topmost", True)
            _click_through(self.root)  # stil sağlam mı (tıklama geçirme, görev çubuğunda yok)
            self.shown = True

    def _hide(self):
        if self.shown:
            self.root.attributes("-alpha", 0.0)
            self.root.geometry("10x10+-3000+-3000")
            self.shown = False

    def _show_chat(self, rect_game, panel_rect):
        gx, gy, _, _ = rect_game
        x, y, w, h = panel_rect
        lines = chat_lines(self.app.chat_log)
        if not lines:
            lines = [("bekle", "Feride ile konuş: alttaki kutuya yaz ve Enter'a bas. Yanıt burada belirir.")]
        sig = (tuple(lines), panel_rect, self.font_px)
        if sig != self.chat_sig:
            self.chat_sig = sig
            t = self.chat_text
            t.configure(state="normal")
            t.delete("1.0", "end")
            for i, (kind, line) in enumerate(lines):
                if i:
                    t.insert("end", "\n", ("bos",))
                t.insert("end", line, (kind,))
            t.configure(state="disabled")
            t.see("end")
            self.chat.geometry(f"{w}x{h}+{gx + x}+{gy + y}")
        if not self.chat_shown:
            self.chat.attributes("-alpha", 0.96)
            self.chat.attributes("-topmost", True)
            _click_through(self.chat)
            self.chat_shown = True

    def _hide_chat(self):
        if self.chat_shown:
            self.chat.attributes("-alpha", 0.0)
            self.chat.geometry("10x10+-3000+-3000")
            self.chat_shown = False
            self.chat_sig = None

    # ------------------------------------------------------------ döngü
    def tick(self):
        if self.stop_flag:
            self.root.quit()
            return
        try:
            self._update()
        except Exception:  # noqa: BLE001 - katman hatası uygulamayı durdurmasın
            log.exception("katman güncellenemedi")
        self.root.after(150, self.tick)

    def _update(self):
        game_hwnd, rect = self._game_rect()
        if not rect or not self._game_in_front(game_hwnd):
            self._hide()
            self._hide_chat()
            return
        self._apply_fonts(rect[3])
        state = self.app.state
        now = time.time()
        with state.lock:
            dialog = state.dialogs[-1] if state.dialogs else None
            dialog_open = state.dialog_open
            opened_at = state.dialog_opened_at
            last_event = state.events[-1] if state.events else None
            quests = dict(state.quests)
            panel = dict(state.panel) if state.panel else None
        # oyun içi panelin üstündeki sohbet
        panel_rect = panel_chat_rect(panel, now) if self.settings.get("katman.sohbet", True) else None
        if panel_rect:
            self._show_chat(rect, panel_rect)
        else:
            self._hide_chat()
        # altyazı
        if not self.settings.get("katman.acik", True):
            self._hide()
            return
        content = None
        if dialog_visible(dialog, dialog_open, opened_at, self.hide_after, now):
            content = compose(dialog, self.app.cache.get, self.app.partial)
            if dialog_open and now - opened_at < MAX_DIALOG_OPEN:
                self.hide_after = now + 1.5  # konuşma kapanınca kısa süre daha görünsün
        if content is None and last_event is not None and self.settings.get("katman.gorev_olaylari", True):
            key = (last_event.get("e"), last_event.get("name"), last_event.get("zaman"))
            if key != self.event_seen:
                self.event_seen = key
                if now - float(last_event.get("zaman") or 0) < 20:
                    self.event_until = now + 7
            if now < self.event_until:
                content = compose_event(last_event, quests, self.app.cache.get)
        notice = getattr(self.app, "notice", None)
        if content is None and notice and now < float(notice.get("bitis") or 0):
            content = {"who": "Feride", "text": notice.get("metin", ""), "opts": [], "pending": False, "key": None}
        if content is None:
            self._hide()
            return
        self._show(content, rect)

    def run(self):
        def on_sigint(*_):
            self.stop_flag = True

        try:
            signal.signal(signal.SIGINT, on_sigint)
        except ValueError:
            pass
        self.root.after(200, self.tick)
        self.root.mainloop()

    def stop(self):
        self.stop_flag = True
