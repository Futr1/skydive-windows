"""Isolated Win32 test fixture. It has real buttons and no external input access."""
import asyncio
from pathlib import Path
import sys
import threading
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import win32gui as g
import win32api as win
import win32con as wc
import win32process
import navigator as nav

class Panel:
    def __init__(self):
        self.ready=threading.Event()
        self.keys=[]
        self.value=""
        threading.Thread(target=self.window,daemon=True).start()
        if not self.ready.wait(5):
            raise RuntimeError("Test panel unavailable")

    def window(self):
        cls=g.WNDCLASS()
        cls.lpszClassName="FreefallFixture"
        cls.hInstance=win.GetModuleHandle(None)
        cls.lpfnWndProc=self.message
        atom=g.RegisterClass(cls)
        self.hwnd=g.CreateWindow(atom,"Number pad",wc.WS_OVERLAPPEDWINDOW|wc.WS_VISIBLE,
                                 20,20,400,340,0,0,cls.hInstance,None)
        self.display=g.CreateWindow("Static","Result 0",wc.WS_CHILD|wc.WS_VISIBLE,15,12,320,36,
                                    self.hwnd,120,cls.hInstance,None)
        for i,label in enumerate("789+456-123=0"):
            g.CreateWindow("Button",label,wc.WS_CHILD|wc.WS_VISIBLE|wc.BS_PUSHBUTTON,
                           12+i%4*72,56+i//4*50,60,40,self.hwnd,300+i,cls.hInstance,None)
        g.UpdateWindow(self.hwnd)
        self.ready.set()
        g.PumpMessages()

    def message(self,h,msg,w,l):
        if msg==wc.WM_COMMAND and l and 300<=win.LOWORD(w)<313:
            label=g.GetWindowText(l)
            self.keys.append(label)
            if label=="=":
                for sign in "+-":
                    if sign in self.value:
                        x,y=self.value.split(sign)
                        self.value=str(int(x)+int(y) if sign=="+" else int(x)-int(y))
                        break
            else:
                self.value+=label
            g.SetWindowText(self.display,"Result "+self.value)
            return 0
        if msg==wc.WM_DESTROY:
            g.PostQuitMessage(0)
            return 0
        return g.DefWindowProc(h,msg,w,l)


async def test():
    panel=Panel()
    pair=(panel.hwnd,win32process.GetWindowThreadProcessId(panel.hwnd)[1])
    async def reject(_):
        return False
    def fixture_only(candidate):
        return candidate==pair and g.IsWindow(panel.hwnd) and g.GetWindowText(panel.hwnd)=="Number pad"
    try:
        with patch.object(nav,"available",fixture_only), patch.object(nav,"foreground",return_value=False):
            rows=await asyncio.to_thread(nav.inspect,pair)
            print("controls",rows,flush=True)
            assert len(rows)>=14
            for question,expected in [("3+2",5),("17-8",9)]:
                panel.keys.clear()
                panel.value=""
                g.SetWindowText(panel.display,"Result 0")
                result=await nav.semantic(pair,"请用当前界面计算"+question+"等于多少",print,reject,threading.Event())
                print("observed",result,"keys",panel.keys)
                assert panel.value==str(expected) and str(expected) in result and "=" in panel.keys
    finally:
        g.PostMessage(panel.hwnd,wc.WM_CLOSE,0,0)

if __name__=="__main__":
    asyncio.run(test())

