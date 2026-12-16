"""Windows notification area controls. Tk's message loop dispatches our hidden window."""
import os
import win32api
import win32con as wc
import win32gui as gui


class Tray:
    def __init__(self,root,show,stop,close):
        self.root=root
        self.actions={1:show,2:stop,3:close}
        self.message=wc.WM_APP+8
        self.restart=gui.RegisterWindowMessage("TaskbarCreated")
        wcdef=gui.WNDCLASS()
        wcdef.hInstance=win32api.GetModuleHandle(None)
        wcdef.lpszClassName=f"FreefallTray_{os.getpid()}"
        wcdef.lpfnWndProc=self.receive
        self.cls=wcdef
        atom=gui.RegisterClass(wcdef)
        self.hwnd=gui.CreateWindow(atom,"skydive-windows版",0,0,0,0,0,0,0,wcdef.hInstance,None)
        self.icon=gui.LoadIcon(0,wc.IDI_APPLICATION)
        self.title="skydive-windows版 · 点击打开控制面板"
        self.active=False
        self.notify(gui.NIM_ADD)

    def notify(self,op):
        try:
            flags=gui.NIF_ICON|gui.NIF_MESSAGE|gui.NIF_TIP
            gui.Shell_NotifyIcon(op,(self.hwnd,1,flags,self.message,self.icon,self.title))
            self.active=True
        except Exception:
            self.active=False

    def set_status(self,status):
        self.title=("skydive-windows版 · "+status)[:60]
        if self.active:
            self.notify(gui.NIM_MODIFY)

    def receive(self,hwnd,msg,w,l):
        if msg==self.restart:
            self.notify(gui.NIM_ADD)
            return 0
        if msg!=self.message:
            return gui.DefWindowProc(hwnd,msg,w,l)
        if l==wc.WM_LBUTTONUP:
            self.root.after_idle(self.actions[1])
        elif l==wc.WM_RBUTTONUP:
            menu=gui.CreatePopupMenu()
            try:
                for i,txt in enumerate(("打开 skydive-windows版","停止当前任务或分享","退出"),1):
                    gui.AppendMenu(menu,wc.MF_STRING,i,txt)
                x,y=gui.GetCursorPos()
                gui.SetForegroundWindow(hwnd)
                sel=gui.TrackPopupMenu(menu,wc.TPM_RIGHTBUTTON|wc.TPM_RETURNCMD,x,y,0,hwnd,None)
                if sel in self.actions:
                    self.root.after_idle(self.actions[sel])
                gui.PostMessage(hwnd,wc.WM_NULL,0,0)
            finally:
                gui.DestroyMenu(menu)
        return 0

    def balloon(self,text):
        try:
            gui.Shell_NotifyIcon(gui.NIM_MODIFY,(self.hwnd,1,gui.NIF_INFO,self.message,
                self.icon,self.title,text[:200],8000,"skydive-windows版 主动提醒",gui.NIIF_INFO))
        except Exception:
            pass

    def close(self):
        try:
            if self.active:
                gui.Shell_NotifyIcon(gui.NIM_DELETE,(self.hwnd,1))
        finally:
            self.active=False
            gui.DestroyWindow(self.hwnd)
            gui.UnregisterClass(self.cls.lpszClassName,self.cls.hInstance)

