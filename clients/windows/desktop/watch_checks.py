"""Offline verification with generated frames, no device capture or input."""
import io
import sys
import time
import threading
from pathlib import Path
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parent))
from PIL import Image
import watch
import desktop


def simulated_day():
    def frame(color):
        buf=io.BytesIO()
        Image.new("RGB",(320,180),color).save(buf,"JPEG")
        return buf.getvalue()
    test=watch.Watch.__new__(watch.Watch)
    test.enabled=threading.Event()
    test.enabled.set()
    test.free=threading.Event()
    test.free.set()
    test.locked=False
    test.scope=test.bound=None
    test.epoch=test.sent=0
    test.emit=Mock()
    class Clock:
        now=0
        def wait(self,n):
            self.now+=n
            return self.is_set()
        def is_set(self):
            return self.now>=86400
    clock=Clock()
    test.closed=clock
    black,white=frame("black"),frame("white")
    def get(*args):
        if clock.now<3600:
            return white,None
        return (white if clock.now%10 else black),None
    def check(image):
        uploads.append(clock.now)
        return "注意事项"
    uploads=[]
    def open_state():
        return not 7200<=clock.now<10800
    with patch.object(watch,"snapshot",get),patch.object(watch,"target",return_value=(1,2)), \
        patch.object(watch,"unlocked",open_state),patch.object(watch,"review",check), \
        patch.object(watch.time,"monotonic",lambda:clock.now):
        test.observe()
    clock.now=0
    clock.is_set=lambda:clock.now>=100
    retry=Mock(side_effect=[watch.ssl.SSLEOFError("EOF"),""])
    test.emit.reset_mock()
    with patch.object(watch,"snapshot",get),patch.object(watch,"target",return_value=(1,2)), \
         patch.object(watch,"unlocked",open_state),patch.object(watch,"review",retry), \
         patch.object(watch.time,"monotonic",lambda:clock.now):
        test.observe()
    assert retry.call_count==2 and not test.emit.called
    print("Transient SSL failure recovered")
    assert len([x for x in uploads if x<3600])==1
    assert not [x for x in uploads if 7200<=x<10800]
    assert len(uploads)>100 and min(b-a for a,b in zip(uploads,uploads[1:]))>=60
    print("24h virtual clock OK",len(uploads),"requests, unchanged first hour = 1")


def safety():
    assert watch.filter_notice({"actionable":False,"notice":"click"})==""
    assert watch.filter_notice({"actionable":True,"notice":"无明确故障"})==""
    assert watch.classify("请帮我打开文档")[0]=="task"
    assert watch.classify("使用一个应用完成3.5+2")[1].endswith("3.5+2")
    assert watch.classify("发送这封邮件")[0]=="task"
    assert watch.classify("屏幕上有什么")[0]=="task"
    assert watch.classify("停止监控")[0]=="pause"
    assert watch.classify("不要打开计算器")[0]=="ignore"
    print("Intent and focus checks OK")


def shell():
    desktop.ensure_dpi_aware()
    r=desktop.tk.Tk()
    r.withdraw()
    with patch.object(watch,"unlocked",return_value=False):
        a=desktop.App(r)
        a.boot_watch()
        w=a.watcher
        assert w.enabled.is_set()
        a.toggle_watch()
        assert not w.enabled.is_set()
        a.toggle_watch()
        assert w.enabled.is_set()
        r.after(400,a.close)
        r.mainloop()
        assert w.closed.is_set()
    print("Autostart, pause, resume, exit OK")


if __name__=="__main__":
    safety()
    simulated_day()
    shell()

