"""Small jobs asked to Windows itself: starting PowerShell for them takes ~1 s."""

from __future__ import annotations

import ctypes
import functools
import time

MUTEX = "Local\\UltronDesktop"  # the running copy of the desktop app holds it


def ultron_running() -> bool:
    """Is a copy of the desktop app open? True when this system cannot tell."""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    except AttributeError:  # not Windows
        return True
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    handle = kernel32.OpenMutexW(0x100000, False, MUTEX)  # SYNCHRONIZE
    if not handle:
        return ctypes.get_last_error() != 2  # ERROR_FILE_NOT_FOUND: nobody has it
    kernel32.CloseHandle(ctypes.c_void_p(handle))
    return True


def clipboard_text() -> str:
    """The text the user copied, "" when there is none."""
    import ctypes.wintypes as w

    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user32.OpenClipboard.argtypes = [w.HWND]
    user32.GetClipboardData.argtypes = [w.UINT]
    user32.GetClipboardData.restype = w.HANDLE
    kernel32.GlobalLock.argtypes = kernel32.GlobalUnlock.argtypes = [w.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    for _ in range(10):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.02)  # another program is using it for a moment
    else:
        return ""
    try:
        handle = user32.GetClipboardData(13)  # CF_UNICODETEXT
        at = kernel32.GlobalLock(handle) if handle else None
        if not at:
            return ""
        try:
            return ctypes.wstring_at(at).strip()
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


@functools.lru_cache(maxsize=1)
def _audio() -> tuple[type, type]:
    """The two Core Audio interfaces needed, declared for comtypes. Every method up to
    the ones used is there, in Windows' order: a COM call goes by position."""
    from ctypes import HRESULT, c_float, c_int, c_uint, c_ulong, c_void_p
    from ctypes import POINTER as P

    from comtypes import COMMETHOD, GUID, IUnknown

    def method(name: str, *args: tuple[str, type]):  # noqa: ANN202
        return COMMETHOD([], HRESULT, name, *(([way], kind) for way, kind in args))

    who = ("in", P(GUID))  # who makes the change: nobody in particular (None)

    class Volume(IUnknown):  # IAudioEndpointVolume
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = (
            method("RegisterControlChangeNotify", ("in", c_void_p)),
            method("UnregisterControlChangeNotify", ("in", c_void_p)),
            method("GetChannelCount", ("out", P(c_uint))),
            method("SetMasterVolumeLevel", ("in", c_float), who),
            method("SetMasterVolumeLevelScalar", ("in", c_float), who),
            method("GetMasterVolumeLevel", ("out", P(c_float))),
            method("GetMasterVolumeLevelScalar", ("out", P(c_float))),
            method("SetChannelVolumeLevel", ("in", c_uint), ("in", c_float), who),
            method("SetChannelVolumeLevelScalar", ("in", c_uint), ("in", c_float), who),
            method("GetChannelVolumeLevel", ("in", c_uint), ("out", P(c_float))),
            method("GetChannelVolumeLevelScalar", ("in", c_uint), ("out", P(c_float))),
            method("SetMute", ("in", c_int), who),
        )

    class Device(IUnknown):  # IMMDevice
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = (
            method(
                "Activate",
                ("in", P(GUID)),
                ("in", c_ulong),
                ("in", P(c_ulong)),
                ("out", P(P(IUnknown))),
            ),
        )

    class Devices(IUnknown):  # IMMDeviceEnumerator
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = (
            method(
                "EnumAudioEndpoints",
                ("in", c_ulong),
                ("in", c_ulong),
                ("out", P(P(IUnknown))),
            ),
            method(
                "GetDefaultAudioEndpoint",
                ("in", c_ulong),
                ("in", c_ulong),
                ("out", P(P(Device))),
            ),
        )

    return Devices, Volume


def _com() -> None:
    """Let this thread use Windows' COM objects."""
    import comtypes

    try:
        comtypes.CoInitialize()
    except OSError:
        pass  # this thread already uses COM in another way: that is fine


def store_apps() -> dict[str, str]:
    """Apps from the Microsoft Store: name -> what opens it. They have no shortcut in
    the Start Menu's folders. Windows takes ~0.7 s to tell."""
    from comtypes.client import CreateObject

    _com()
    shell = CreateObject("Shell.Application", dynamic=True)
    found = [(a.Name, a.Path) for a in shell.NameSpace("shell:AppsFolder").Items()]
    # A "!" is in the names of packaged apps only; the others have their shortcut.
    return {name: f"shell:AppsFolder\\{path}" for name, path in found if "!" in path}


def _volume():  # noqa: ANN202
    """The master volume of what plays now. Raises when Windows has none."""
    import comtypes

    _com()
    devices, volume = _audio()
    speaker = comtypes.CoCreateInstance(
        comtypes.GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"),
        devices,
        comtypes.CLSCTX_INPROC_SERVER,
    ).GetDefaultAudioEndpoint(0, 1)  # 0: output, 1: music and films
    return speaker.Activate(volume._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(
        volume
    )


def set_mute(on: bool) -> None:
    """The sound off or on again, whatever it was: the key only switches it."""
    _volume().SetMute(int(on), None)


def set_volume(level: int) -> None:
    """The master volume, 0-100, in one step (and the sound back on)."""
    volume = _volume()
    volume.SetMasterVolumeLevelScalar(level / 100, None)
    if level:
        volume.SetMute(0, None)
