"""Resolve display names against the interactive user's Windows app catalog."""
import asyncio
from dataclasses import dataclass
from pathlib import Path
import re
import os
import time
import unicodedata
import win32gui as gui
import win32process
import native


def norm(text):
    return re.sub(r'[\s._\-·（）()]','',unicodedata.normalize("NFKC",text).casefold())


@dataclass(frozen=True)
class App:
    name:str
    identity:str
    exe:str
    path:str=""
    def names(self):
        return {norm(x) for x in (self.name,self.exe) if x}


def items():
    import pythoncom
    from win32com.client import Dispatch
    pythoncom.CoInitialize()
    try:
        folder=Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
        if not folder:
            raise RuntimeError("Windows 应用目录不可用")
        for item in folder.Items():
            try:
                name=item.Name.strip()
                path=item.Path
                target=item.ExtendedProperty("System.Link.TargetParsingPath") or ""
                if not name or not path or target and not target.lower().endswith(".exe"):
                    continue
                if re.search(r"卸载|uninstall|remove |安装程序|更新程序|修复程序|reset |cleanup",name,re.I):
                    continue
                yield App(name,path,Path(target).stem,target),item
            except Exception:
                continue
    finally:
        pythoncom.CoUninitialize()


def catalog():
    return list(dict.fromkeys(app for app,_ in items()))


def resolve(request,apps):
    key=norm(request.removesuffix(".exe"))
    if not key:
        return []
    exact=[a for a in apps if key==norm(a.name)]
    if exact:
        return exact
    exact=[a for a in apps if key in a.names()]
    if exact:
        return exact
    return [a for a in apps if len(key)>1 and any(key in k for k in a.names())]


def valid(pair):
    if not pair:
        return False
    try:
        hwnd,pid=pair
        return bool(gui.IsWindow(hwnd) and gui.IsWindowVisible(hwnd) and not gui.IsIconic(hwnd)
                    and win32process.GetWindowThreadProcessId(hwnd)[1]==pid)
    except Exception:
        return False


def selected(name):
    handles={}
    native.windows(handles)
    return handles.get(name)


def window(app):
    handles={}
    native.windows(handles)
    wins=[]
    def visit(hwnd,_):
        if not gui.IsWindowVisible(hwnd) or gui.IsIconic(hwnd):
            return
        try:
            title=gui.GetWindowText(hwnd)
            if not title:
                return
            pid=win32process.GetWindowThreadProcessId(hwnd)[1]
            same=any(v==(hwnd,pid) and norm(k) in app.names() for k,v in handles.items())
            title_match=norm(title)==norm(app.name) or title.endswith(" - "+app.name)
            packaged=not app.exe and "!" in app.identity
            if same or packaged and title_match and gui.GetClassName(hwnd) in (
                    "ApplicationFrameWindow","Windows.UI.Core.CoreWindow","WinUIDesktopWin32WindowClass") :
                wins.append((hwnd,pid))
        except Exception:
            pass
    gui.EnumWindows(visit,None)
    return wins[0] if wins else None


def shortcut(app):
    # Only choose a Start Menu shortcut matching BOTH display name and executable.
    if not app.path:
        return None
    from win32com.shell import shell,shellcon
    from win32com.client import Dispatch
    ws=Dispatch("WScript.Shell")
    for place in (shellcon.CSIDL_PROGRAMS,shellcon.CSIDL_COMMON_PROGRAMS):
        base=Path(shell.SHGetFolderPath(0,place,0,0))
        for candidate in base.rglob("*.lnk"):
            if norm(candidate.stem)!=norm(app.name):
                continue
            try:
                link=ws.CreateShortcut(str(candidate))
                if (not link.Arguments and Path(link.TargetPath)==Path(app.path)
                        and Path(link.TargetPath).is_file()):
                    return candidate
            except Exception:
                continue
    return None


def invoke(app):
    # Never run paths or arguments produced by a model.
    for entry,item in items():
        if entry==app:
            path=shortcut(entry)
            if path:
                os.startfile(str(path))
            else:
                item.InvokeVerb()
            return
    raise RuntimeError("应用目录发生变化，未启动，请重试。")


async def activate(app,stop):
    if stop.is_set():
        raise asyncio.CancelledError
    current=window(app)
    if current:
        return current
    await asyncio.to_thread(invoke,app)
    end=time.monotonic()+12
    while time.monotonic()<end:
        if stop.is_set():
            raise asyncio.CancelledError
        await asyncio.sleep(.35)
        current=window(app)
        if current:
            return current
    raise RuntimeError(f"Windows 已收到启动请求，未验证到 {app.name} 的可见窗口。请检查是否仅在托盘运行。")
