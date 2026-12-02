"""Windows kısayolu (.lnk) yazma ve okuma: kabuğun IShellLinkW arayüzü, ctypes ile (tam Unicode).

WScript.Shell kısayol yolunu sistemin ANSI kod sayfasından geçirir: İngilizce Windows'ta "Feride Yoldaş.lnk"
sessizce "Feride Yoldas.lnk" olarak kaydediliyor, kod sayfasında olmayan harflerde hiç kaydedilmiyordu.
Bu modül PowerShell de gerektirmez.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes as W
from pathlib import Path

CLSID_SHELL_LINK = "{00021401-0000-0000-C000-000000000046}"
IID_ISHELL_LINK_W = "{000214F9-0000-0000-C000-000000000046}"
IID_IPERSIST_FILE = "{0000010b-0000-0000-C000-000000000046}"
CLSCTX_INPROC_SERVER = 0x1
COINIT_APARTMENTTHREADED = 0x2
SLGP_RAWPATH = 0x4
SW_SHOWNORMAL, SW_SHOWMINNOACTIVE = 1, 7

# Yöntem sıraları (vtable). IUnknown: 0 QueryInterface, 1 AddRef, 2 Release.
_SL_GET_PATH, _SL_GET_DESCRIPTION, _SL_SET_DESCRIPTION = 3, 6, 7
_SL_GET_WORKDIR, _SL_SET_WORKDIR, _SL_GET_ARGS, _SL_SET_ARGS = 8, 9, 10, 11
_SL_GET_SHOWCMD, _SL_SET_SHOWCMD, _SL_GET_ICON, _SL_SET_ICON, _SL_SET_PATH = 14, 15, 16, 17, 20
_PF_LOAD, _PF_SAVE = 5, 6  # IPersistFile: 3 GetClassID, 4 IsDirty, 5 Load, 6 Save


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", W.DWORD), ("Data2", W.WORD), ("Data3", W.WORD), ("Data4", ctypes.c_ubyte * 8)]


def _guid(text: str) -> _GUID:
    g = _GUID()
    ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
    return g


def _call(obj: ctypes.c_void_p, index: int, *args, argtypes=()):
    """COM yöntemi çağırır; başarısız HRESULT OSError olarak yükselir."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)(vtbl[index])
    return fn(obj, *args)


def _release(obj: ctypes.c_void_p):
    if obj:
        vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])(obj)


class _ShellLink:
    """with _ShellLink() as (link, persist): IShellLinkW ve IPersistFile (COM dairesi dahil)."""

    def __enter__(self):
        if sys.platform != "win32":
            raise OSError("Yalnızca Windows")
        hr = ctypes.windll.ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
        self._uninit = hr in (0, 1)  # S_OK / S_FALSE; RPC_E_CHANGED_MODE: iş parçacığı zaten COM'da (MTA)
        self.link, self.persist = ctypes.c_void_p(), ctypes.c_void_p()
        try:
            clsid, iid = _guid(CLSID_SHELL_LINK), _guid(IID_ISHELL_LINK_W)
            ctypes.oledll.ole32.CoCreateInstance(ctypes.byref(clsid), None, CLSCTX_INPROC_SERVER, ctypes.byref(iid),
                                                 ctypes.byref(self.link))
            _call(self.link, 0, ctypes.byref(_guid(IID_IPERSIST_FILE)), ctypes.byref(self.persist),
                  argtypes=(ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)))
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self.link, self.persist

    def __exit__(self, *exc):
        _release(self.persist)
        _release(self.link)
        self.persist = self.link = None
        if self._uninit:
            ctypes.windll.ole32.CoUninitialize()
        return False


def create(link: Path, target: str, arguments: str = "", workdir: str = "", icon: str = "", icon_index: int = 0,
           description: str = "", show_cmd: int = SW_SHOWNORMAL) -> Path:
    link = Path(link)
    with _ShellLink() as (sl, pf):
        wstr, i32 = (W.LPCWSTR,), (ctypes.c_int,)
        _call(sl, _SL_SET_PATH, target, argtypes=wstr)
        _call(sl, _SL_SET_ARGS, arguments, argtypes=wstr)
        _call(sl, _SL_SET_WORKDIR, workdir, argtypes=wstr)
        if icon:
            _call(sl, _SL_SET_ICON, icon, icon_index, argtypes=(W.LPCWSTR, ctypes.c_int))
        if description:
            _call(sl, _SL_SET_DESCRIPTION, description[:1000], argtypes=wstr)
        _call(sl, _SL_SET_SHOWCMD, show_cmd, argtypes=i32)
        _call(pf, _PF_SAVE, str(link), True, argtypes=(W.LPCWSTR, W.BOOL))
    return link


def read(link: Path) -> dict:
    """Kısayolun hedefi, argümanları, çalışma klasörü, simgesi, açıklaması ve pencere kipi."""
    with _ShellLink() as (sl, pf):
        _call(pf, _PF_LOAD, str(link), 0, argtypes=(W.LPCWSTR, W.DWORD))  # STGM_READ
        buf = ctypes.create_unicode_buffer(32768)
        n = len(buf)

        def text(index, *extra, argtypes=()):
            buf.value = ""
            _call(sl, index, buf, n, *extra, argtypes=(W.LPWSTR, ctypes.c_int) + argtypes)
            return buf.value

        idx, show = ctypes.c_int(0), ctypes.c_int(0)
        out = {
            "hedef": text(_SL_GET_PATH, None, SLGP_RAWPATH, argtypes=(ctypes.c_void_p, W.DWORD)),
            "argumanlar": text(_SL_GET_ARGS),
            "klasor": text(_SL_GET_WORKDIR),
            "aciklama": text(_SL_GET_DESCRIPTION),
            "simge": text(_SL_GET_ICON, ctypes.byref(idx), argtypes=(ctypes.POINTER(ctypes.c_int),)),
        }
        _call(sl, _SL_GET_SHOWCMD, ctypes.byref(show), argtypes=(ctypes.POINTER(ctypes.c_int),))
        out["simge_sira"] = idx.value
        out["pencere"] = show.value
        return out
