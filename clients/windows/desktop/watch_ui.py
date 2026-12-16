"""Tk integration for automatic monitoring. No implicit desktop control from model output."""
import asyncio
import threading
import time
import tkinter as tk
import native
import watch
import engine
from applications import selected as watch_target


class MonitorPanel:
    def setup_watch(self,frame):
        self.watcher=None
        self.watch_text=tk.Label(frame,text="值守未启动",bg="#f1f4fa",fg="#085642",anchor="w",
                                 font=("Microsoft YaHei UI",9))
        self.watch_text.pack(side="left",fill="x",expand=True)
        self.toggle=self.btn(frame,"暂停值守",self.toggle_watch,"#dce7fc","#21488a")
        self.toggle.pack(side="right")
        self.combo.bind("<<ComboboxSelected>>",self.scope_changed)
        self.last_error={}
        self.last_state=None
        self.watch_job=False
        self.voice_lock=threading.Lock()

    def boot_watch(self):
        self.watcher=watch.Watch(self.emit)
        self.voice.set(True)
        self.toggle_watch()
        self.update_watch()

    def scope_changed(self,*args):
        w=self.watcher
        if w and w.enabled.is_set():
            if self.scope.get() not in self.mapping:
                self.toggle_watch()
            else:
                w.set(True,self.mapping[self.scope.get()])

    def toggle_watch(self):
        w=self.watcher
        if not w:
            return
        if w.enabled.is_set():
            w.set(False)
            self.toggle.configure(text="恢复值守")
            self.write("step","值守已暂停，停止自动识别语音和检查画面。")
        elif self.scope.get() in self.mapping:
            w.set(True,self.mapping[self.scope.get()])
            self.toggle.configure(text="暂停值守")
            self.write("step","自动值守 · 本地听取中文指令，变化画面定期发送百炼。")
        else:
            self.write("error","请重新选择分享范围。")

    def update_watch(self):
        w=self.watcher
        if self.closing:
            return
        if not w.enabled.is_set():
            state="值守已暂停"
        elif w.locked is None:
            state="正在检查桌面状态"
        elif w.locked:
            state="已暂停 · 锁屏或无交互桌面"
        elif not w.free.is_set():
            state="任务中 · 自动值守暂挂"
        else:
            state=f"● 值守中 · {w.mic} · {w.screen} · 已请求 {w.sent} 次"
        if state!=self.last_state:
            self.last_state=state
            self.watch_text.configure(text=state)
            if self.tray and not self.busy:
                self.tray.set_status(state)
        self.r.after(800,self.update_watch)

    def watch_pause(self):
        if self.watcher:
            self.watcher.pause_job()

    def watch_resume(self):
        if self.watcher and not self.closing:
            self.watcher.resume_job()

    def read_aloud(self,text):
        if not self.voice.get():
            return
        def run():
            with self.voice_lock:
                if self.closing or self.is_live or self.recording:
                    return
                w=self.watcher
                if w:
                    w.quiet.set()
                try:
                    native.speak(text)
                except Exception:
                    self.emit("watcherr","系统朗读不可用，请检查 Windows 语音包。")
                finally:
                    if w:
                        w.mute_until=time.monotonic()+.8
                        w.quiet.clear()
        threading.Thread(target=run,daemon=True).start()

    def alert(self,text):
        self.write("answer","主动提醒  /  "+text)
        self.read_aloud(text)
        if self.tray and self.tray.active:
            self.tray.balloon(text)

    def watch_event(self,kind,data):
        w=self.watcher
        if kind=="watcherr":
            now=time.monotonic()
            if now-self.last_error.get(data,-1000)>180:
                self.write("error",data)
                if len(self.last_error)>80:
                    self.last_error.clear()
                self.last_error[data]=now
            return
        if not w or not w.ready() or w.epoch!=data[0] or self.busy or self.recording or self.closing:
            return
        if kind=="notice":
            self.alert(data[1])
            return
        _,action,text,focus,at=data
        if time.monotonic()-at>3:
            return
        self.write("user","语音  /  "+text)
        if action=="pause":
            self.toggle_watch()
            return
        if action in ("task","review"):
            if w.scope and (not w.bound or watch_target(w.scope)!=w.bound):
                self.write("error","目标窗口变化，请重新选择。")
                return
            self.run_task(text,voice=True,uncertain=action=="review",scope=w.scope)

    def run_task(self,text,voice=False,uncertain=False,scope=None):
        if self.busy or self.recording or self.closing:
            return
        from navigator import navigate
        self.stop.clear()
        self.watch_pause()
        self.busy=True
        self.watch_job=voice
        self.status.configure(text="正在规划任务…")
        self.marks.clear()
        self.beacon.hide()
        self.showpill("正在分析任务")
        async def process():
            try:
                await asyncio.sleep(.35)
                async with asyncio.timeout(270):
                    result=await navigate(text,self.emit,self.confirm,self.stop,voice,uncertain,scope,self.focus_window)
                if not self.stop.is_set():
                    self.emit("answer",engine.safe(result))
            except asyncio.CancelledError:
                self.emit("step","已停止")
            except TimeoutError:
                self.emit("error","任务超时，已停止。")
        self.worker(lambda:asyncio.run(process()))
