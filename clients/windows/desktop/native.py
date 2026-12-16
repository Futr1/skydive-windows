"""Local Windows UI and audio functions."""
import ctypes as c
from pathlib import Path

import win32api
import win32con as wc
import win32gui as gui
import win32process

user = c.windll.user32


def windows(handles=None):
    found = {}

    def visit(hwnd, _):
        if not gui.IsWindowVisible(hwnd) or gui.IsIconic(hwnd) or not gui.GetWindowText(hwnd):
            return
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        if pid == win32api.GetCurrentProcessId():
            return
        try:
            handle = win32api.OpenProcess(0x1000, False, pid)
            buf = c.create_unicode_buffer(32768)
            size = c.c_ulong(len(buf))
            try:
                if not c.windll.kernel32.QueryFullProcessImageNameW(c.c_void_p(int(handle)), 0, buf, c.byref(size)):
                    return
            finally:
                handle.Close()
            name = Path(buf.value).stem
            if handles is not None:
                handles.setdefault(name, (hwnd,pid))
            title = {"notepad":"记事本", "msedge":"Edge", "chrome":"Chrome",
                     "explorer":"资源管理器", "winword":"Word", "excel":"Excel"}.get(name.lower(), name)
            found[f"{title}   ·   {name}.exe"] = name
        except Exception:
            return
    gui.EnumWindows(visit, None)
    return dict(sorted(found.items()))


def protect(window, floating=False):
    window.update_idletasks()
    hwnd = gui.GetAncestor(window.winfo_id(), 2)
    if floating:
        flags = gui.GetWindowLong(hwnd, wc.GWL_EXSTYLE)
        gui.SetWindowLong(hwnd, wc.GWL_EXSTYLE, flags | 0x80000 | 0x20 | 0x8000000 | 0x80)
    return user.SetWindowDisplayAffinity(c.c_void_p(hwnd), 0x11)


_mic = None
_chunks = []


def record():
    import sounddevice as sd
    global _mic
    def receive(data, frames, timing, status):
        if len(_chunks)<600:
            _chunks.append(bytes(data))
    discard()
    try:
        _mic=sd.RawInputStream(samplerate=16000,channels=1,dtype="int16",blocksize=800,callback=receive)
        _mic.start()
    except Exception:
        discard()
        raise RuntimeError("无法打开默认麦克风，请检查 Windows 录音权限。")


def discard():
    global _mic
    stream,_mic=_mic,None
    if stream is not None:
        stream.close()
    _chunks.clear()


def finish():
    import io,wave
    result=io.BytesIO()
    try:
        _mic.stop()
        with wave.open(result,"wb") as f:
            f.setparams((1,2,16000,0,"NONE",""))
            f.writeframes(b"".join(_chunks))
        return result.getvalue()
    finally:
        discard()


def speak(text):
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        voice=win32com.client.Dispatch("SAPI.SpVoice")
        try:
            candidates=voice.GetVoices("Language=804","")
            if candidates.Count:
                voice.Voice=candidates.Item(0)
        except Exception:
            pass
        voice.Speak(text, 16)
    finally:
        pythoncom.CoUninitialize()


