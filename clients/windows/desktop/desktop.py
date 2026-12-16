"""Interactive desktop shell. All Tk operations stay on the UI thread."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import asyncio
import queue
import re
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from freefall._win32 import ensure_dpi_aware
import engine
import native
from marks import Marks

BG, INK, ACC, MUTED = "#f1f4fa", "#152039", "#2756d7", "#53627e"
FONT = "Microsoft YaHei UI"
SCREEN = "整个主屏"
MODES = {"智能操作":"smart", "只读预演":"dry-run", "屏幕指引":"guide", "后台操作":"background", "前台控制":"drive"}
TIPS = ["自动定位应用、操作控件并复查结果。高风险动作需确认。", "只查看、回答或预演，不会操作鼠标键盘。", "用屏幕标记指示位置，不会点击或输入。",
        "仅操作选中的应用，指针留在原处。需额外授权的动作会被拒绝。", "允许切换窗口、点击和输入。仅限主屏，每次任务需授权。"]


class Beacon:
    def __init__(self, root):
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True, "-transparentcolor", "#010203")
        self.canvas = tk.Canvas(self.win, bg="#010203", width=66, height=66, highlightthickness=0)
        self.canvas.pack()
        for r, color, width in [(27, "#ffffff", 6), (27, ACC, 3), (19, "#41ddc6", 2)]:
            self.canvas.create_oval(33-r,33-r,33+r,33+r,outline=color,width=width)
        self.canvas.create_oval(28,28,38,38,fill=ACC,outline="white")
        self.pos = (root.winfo_screenwidth()/2, 64)
        self.serial = 0

    def go(self, target):
        start = self.pos
        self.serial += 1
        ticket = self.serial
        def move(i):
            if ticket != self.serial:
                return
            v = 1-(1-i/14)**3
            self.pos = tuple(a+(b-a)*v for a,b in zip(start,target))
            x,y = self.pos
            native.user.SetWindowPos(native.gui.GetAncestor(self.win.winfo_id(),2),-1,
                                     int(x-33),int(y-33),66,66,0x10)
            if i < 14:
                self.win.after(16, move, i+1)
            else:
                self.win.after(1400,lambda: self.hide() if ticket==self.serial else None)
        native.protect(self.win, True)
        self.win.deiconify()
        move(0)

    def hide(self):
        self.serial += 1
        self.win.withdraw()


from watch_ui import MonitorPanel

class App(MonitorPanel):
    def __init__(self, root):
        self.r = root
        root.title("skydive-windows版  ·  12.16E")
        root.configure(bg=BG)
        root.geometry("612x585")
        root.minsize(580,550)
        root.option_add("*Font", (FONT,10))
        self.q = queue.Queue()
        self.stop = threading.Event()
        self.busy = self.closing = self.recording = self.f8 = self.esc = False
        self.lastesc = 0
        self.prompt_window=None
        self.stage_at=0
        self.stage_text=""
        self.voice = tk.BooleanVar()
        self.hotkey = tk.BooleanVar()
        self.beacon = Beacon(root)
        self.marks = Marks(root)
        self.pill=tk.Toplevel(root)
        self.pill.withdraw()
        self.pill.overrideredirect(True)
        self.pill.attributes("-topmost",True)
        self.pill.configure(bg=INK)
        self.progress=tk.Label(self.pill,text="正在处理",bg=INK,fg="white",padx=12,pady=7)
        self.progress.pack(side="left")
        self.btn(self.pill,"停止  Esc × 2",self.cancel,"#a83839","white").pack(side="right")
        self.pill.geometry(f"330x42+{(root.winfo_screenwidth()-330)//2}+8")
        self.convert=self.btn(self.pill,"转为任务",self.handoff,ACC,"white")
        self.is_live=False
        self.transfer=None
        self.last_heard=""
        self.auto=tk.BooleanVar(value=True)
        self.scope = tk.StringVar(value=SCREEN)
        self.mode = "dry-run"
        self.buttons = []
        self.mapping = {SCREEN:None}
        main = tk.Frame(root,bg=BG)
        main.pack(fill="both",expand=True,padx=24,pady=17)
        def row(parent=main):
            f=tk.Frame(parent,bg=BG)
            f.pack(fill="x",pady=4)
            return f
        def label(f, text, size=10, color=MUTED):
            return tk.Label(f,text=text,fg=color,bg=BG,font=(FONT,size,"bold" if size>10 else "normal"))
        self.label = label
        head = row()
        label(head,"◉  skydive-windows版",14,INK).pack(side="left")
        self.livebtn=self.btn(head,"●  实时对话",self.start_live,"#c4f3e2","#085642")
        self.livebtn.pack(side="right",padx=(12,0))
        label(head,"百炼   /   Qwen3.5-Flash",10,ACC).pack(side="right")
        watchrow=row()
        summary=row()
        self.summary=label(summary,"")
        self.summary.pack(side="left")
        self.settings_btn=self.btn(summary,"高级设置 ▾",self.toggle_settings)
        self.settings_btn.pack(side="right")
        self.settings=tk.Frame(main,bg=BG)
        scope=row(self.settings)
        self.combo = ttk.Combobox(scope,textvariable=self.scope,state="readonly",font=(FONT,11),postcommand=self.refresh)
        self.setup_watch(watchrow)
        self.combo.pack(side="left",expand=True,fill="x",ipady=5)
        self.btn(scope,"刷新应用",self.refresh).pack(side="right",padx=(8,0))
        modes = row(self.settings)
        for name,value in MODES.items():
            b=self.btn(modes,name,lambda v=value:self.choose(v))
            b.pack(side="left",fill="x",expand=True,padx=2)
            self.buttons.append(b)
        self.tip=label(row(self.settings),"")
        self.tip.pack(anchor="w")
        self.scope.trace_add("write",lambda *_:self.refresh_summary())
        self.choose("smart")
        self.input=tk.Text(main,height=3,wrap="word",font=(FONT,12),padx=12,pady=10,
                           bg="white",fg=INK,insertbackground=ACC,relief="flat",undo=True)
        self.input.pack(fill="x",pady=4)
        self.input.bind("<Control-Return>",lambda e:self.submit())
        actions=row()
        self.mic=self.btn(actions,"按住说话",lambda:None)
        self.mic.pack(side="left")
        self.mic.bind("<ButtonPress-1>",lambda e:self.begin("mouse"))
        root.bind_all("<ButtonRelease-1>",lambda e:self.release("mouse"))
        self.btn(actions,"停止",self.cancel,"#fee8e6","#952e27").pack(side="right")
        self.send=self.btn(actions,"发送   Ctrl ↵",self.submit,ACC,"white")
        self.send.pack(side="right",padx=8)
        prefs=row(self.settings)
        for txt,var in [("全局按住 F8 说话",self.hotkey),("朗读回答",self.voice),("转写后直接发送",self.auto)]:
            tk.Checkbutton(prefs,text=txt,variable=var,bg=BG,activebackground=BG,fg=INK).pack(side="left")
        label(row(),"值守语音本地识别  ·  按住说话使用百炼转写  ·  双击 Esc 停止",9).pack(anchor="w")
        activity=row()
        self.status=label(activity,"就绪",11,ACC)
        self.status.pack(side="left")
        self.btn(activity,"清空记录",lambda:self.log.delete("1.0","end")).pack(side="right")
        self.log=tk.Text(main,height=6,wrap="word",relief="flat",padx=14,pady=10,spacing3=5,
                         bg="white",fg=INK,font=(FONT,10))
        self.log.pack(expand=True,fill="both",pady=4)
        self.log.tag_config("step",foreground=MUTED)
        self.log.tag_config("error",foreground="#ac332b")
        self.log.tag_config("user",foreground=ACC)
        self.log.bind("<Key>",lambda e: None if e.state&4 and e.keysym=="c" else "break")
        self.write("step","直接说或输入要完成的任务，例如「用 QQ 音乐播放青花瓷」。")
        self.tray=None
        try:
            from tray import Tray
            self.tray=Tray(root,self.restore,self.cancel,self.close)
        except Exception:
            self.tray=None
        if self.tray and self.tray.active:
            self.btn(activity,"收至托盘",self.hide_panel).pack(side="right",padx=6)
        self.refresh()
        root.protocol("WM_DELETE_WINDOW",self.close)
        self.input.focus_set()
        native.protect(root)
        self.tick()

    def restore(self):
        if not self.closing:
            self.r.deiconify()
            self.r.lift()
            self.input.focus_set()

    def hide_panel(self):
        if self.tray and self.tray.active and not self.busy and not self.recording:
            self.r.withdraw()
        else:
            self.r.iconify()

    def destroy(self):
        if self.tray:
            try:
                self.tray.close()
            except Exception:
                pass
        self.r.destroy()

    def btn(self,parent,text,fn,bg="white",fg=INK):
        return tk.Button(parent,text=text,command=fn,fg=fg,bg=bg,relief="flat",cursor="hand2",
                         activebackground="#d6e2ff",activeforeground=INK,padx=11,pady=7,bd=0)

    def refresh(self):
        self.mapping={SCREEN:None,**native.windows()}
        self.combo.configure(values=list(self.mapping))

    def refresh_summary(self):
        label=next((k for k,v in MODES.items() if v==self.mode),"智能操作")
        scope=self.scope.get().split("   ·")[0][:10]
        self.summary.configure(text=f"{label}   ·   {scope}   ·   画面与控件信息发往百炼")

    def toggle_settings(self):
        if self.settings.winfo_manager():
            self.settings.pack_forget()
            self.settings_btn.configure(text="高级设置 ▾")
            self.r.geometry(f"{self.r.winfo_width()}x{max(550,self.r.winfo_height()-210)}")
        else:
            self.settings.pack(fill="x",before=self.input)
            self.settings_btn.configure(text="收起设置 ▴")
            self.r.geometry(f"{self.r.winfo_width()}x{min(self.r.winfo_screenheight()-74,self.r.winfo_height()+210)}")

    def choose(self,mode):
        if self.busy or self.recording:
            return
        self.mode=mode
        self.refresh_summary()
        for i,(value,b) in enumerate(zip(MODES.values(),self.buttons)):
            b.configure(bg=INK if mode==value else "white",fg="white" if mode==value else INK)
            if mode==value:
                self.tip.configure(text=TIPS[i])

    def write(self,kind,text):
        if int(self.log.index("end-1c").split(".")[0])>500:
            self.log.delete("1.0","101.0")
        self.log.insert("end",text+"\n",kind)
        self.log.see("end")

    def emit(self,kind,data):
        self.q.put((kind,data))

    def prompt_task(self,prompt,reply):
        if self.stop.is_set() or self.prompt_window:
            reply.put(False)
            return
        popup=self.prompt_window=tk.Toplevel(self.r)
        popup.title("skydive-windows版 · 本次任务授权")
        popup.configure(bg="white",padx=20,pady=18)
        popup.attributes("-topmost",True)
        popup.resizable(False,False)
        tk.Label(popup,text=prompt,wraplength=430,bg="white",fg=INK,
                 justify="left",font=(FONT,11)).pack(fill="x")
        buttons=tk.Frame(popup,bg="white")
        buttons.pack(fill="x",pady=(16,0))
        def finish(ok):
            if self.prompt_window is not popup:
                return
            self.prompt_window=None
            popup.destroy()
            reply.put(bool(ok and not self.stop.is_set()))
        self.btn(buttons,"允许本次任务",lambda:finish(True),ACC,"white").pack(side="right")
        cancel=self.btn(buttons,"取消",lambda:finish(False),BG,INK)
        cancel.pack(side="right",padx=8)
        popup.protocol("WM_DELETE_WINDOW",lambda:finish(False))
        popup.bind("<Escape>",lambda _:finish(False))
        popup.update_idletasks()
        x=(self.r.winfo_screenwidth()-popup.winfo_reqwidth())//2
        y=(self.r.winfo_screenheight()-popup.winfo_reqheight())//2
        popup.geometry(f"+{max(0,x)}+{max(0,y)}")
        popup.lift()
        native.protect(popup)
        cancel.focus_set()
        start=time.monotonic()
        def countdown():
            if self.prompt_window is not popup:
                return
            left=45-int(time.monotonic()-start)
            if left<=0 or self.stop.is_set() or self.closing:
                finish(False)
                return
            cancel.configure(text=f"取消 ({left}s)")
            popup.after(150,countdown)
        countdown()

    async def confirm(self,text):
        request=queue.Queue()
        self.emit("stage","等待本次授权")
        self.emit("ask",(text,request))
        for _ in range(480):
            if self.stop.is_set():
                return False
            if not request.empty():
                return request.get()
            await asyncio.sleep(.1)
        return False

    async def focus_window(self,pair):
        reply=queue.Queue()
        self.emit("focus",(pair,reply))
        for _ in range(50):
            if self.stop.is_set():
                return False
            if not reply.empty():
                ok=reply.get()
                await asyncio.sleep(.4)
                return ok
            await asyncio.sleep(.05)
        return False

    def worker(self,fn):
        def work():
            try:
                fn()
            except Exception as exc:
                self.emit("stage","异常中止 "+type(exc).__name__)
                self.emit("error",engine.safe(exc) or type(exc).__name__)
            finally:
                self.emit("idle",None)
        threading.Thread(target=work,daemon=True).start()

    def start_live(self):
        if self.busy or self.recording or self.closing:
            return
        scope=self.scope.get()
        if scope not in self.mapping:
            self.write("error","请重新选择要分享的窗口。")
            return
        if not messagebox.askokcancel("开启实时语音与屏幕分享？",
            f"分享范围：{scope}\n麦克风和画面将持续发往百炼 Qwen3.5-Omni-Flash-Realtime，一次最多 10 分钟，按量计费。建议使用耳机。\n\n仅语音问答，不自动操作。说“转为任务”带回上一句。点停止、说“停止分享”或连按两次 Esc 结束。",default="cancel"):
            return
        self.live_scope=scope
        self.live_start=time.monotonic()
        self.phase="正在连接"
        target=self.mapping[scope]
        self.last_heard=""
        self.transfer=None
        self.watch_pause()
        self.is_live=self.busy=True
        self.marks.clear()
        self.beacon.hide()
        self.stop.clear()
        self.combo.configure(state="disabled")
        self.livebtn.configure(text="■  结束对话",command=self.cancel,bg="#fee8e6",fg="#962627")
        self.convert.configure(state="disabled")
        self.convert.pack(side="right")
        self.pill.geometry(f"490x46+{(self.r.winfo_screenwidth()-490)//2}+8")
        self.status.configure(text="实时对话中")
        if self.tray:
            self.tray.set_status("正在分享麦克风和画面 · "+scope)
        self.write("step","实时对话  /  "+scope+"  ·  麦克风与画面分享中")
        self.r.iconify()
        self.showpill("正在连接百炼")
        def work():
            from realtime import live
            asyncio.run(live(target,self.emit,self.stop))
        self.worker(work)

    def handoff(self):
        if self.is_live and self.last_heard and not self.stop.is_set():
            self.transfer=(self.live_scope,self.last_heard)
            self.stop.set()
            self.progress.configure(text="正在结束分享…")
            self.convert.configure(state="disabled")

    def end_live(self):
        self.is_live=False
        self.convert.pack_forget()
        self.pill.geometry(f"330x42+{(self.r.winfo_screenwidth()-330)//2}+8")
        self.livebtn.configure(text="●  实时对话",command=self.start_live,bg="#c4f3e2",fg="#085642")
        self.combo.configure(state="readonly")
        self.write("step","实时分享已结束")
        if self.transfer and not self.closing:
            scope,text=self.transfer
            self.scope.set(scope)
            self.transfer=None
            draft=self.input.get("1.0","end").strip()
            if draft:
                self.write("step","先前草稿："+draft)
            self.input.delete("1.0","end")
            self.input.insert("end",text)
            self.choose("dry-run")
            self.write("step","已填入最后一句。请核对文字、选择模式并点击发送。")

    def submit(self):
        if self.busy or self.recording or self.closing:
            return "break"
        text=self.input.get("1.0","end").strip()
        scope=self.scope.get()
        mode=self.mode
        if not text:
            self.input.focus_set()
            return "break"
        if scope not in self.mapping:
            self.write("error","窗口列表已变化，请重新选择。")
            return "break"
        app=self.mapping[scope]
        if mode=="smart":
            self.write("user","你  /  "+text)
            self.input.delete("1.0","end")
            self.run_task(text,scope=app)
            return "break"
        if mode=="background" and not app or mode=="drive" and app:
            self.write("error","后台操作需选择应用，前台控制需选择整个主屏。")
            return "break"
        if mode=="background" and not messagebox.askokcancel("允许后台操作？",scope+"\n"+text,default="cancel"):
            return "break"
        self.marks.clear()
        self.beacon.hide()
        self.stop.clear()
        self.busy=True
        self.watch_pause()
        self.input.delete("1.0","end")
        self.write("user",f"你  /  {scope}    {text}")
        self.status.configure(text="正在处理…")
        if self.tray:
            self.tray.set_status("任务处理中 · "+scope)
        self.r.iconify()
        if mode!="drive":
            self.showpill("正在查看  ·  "+scope[:12])
        def run():
            time.sleep(.45)
            if not self.stop.is_set():
                result=asyncio.run(engine.run(mode,app,text,self.emit,self.confirm,self.stop))
                self.emit("step",engine.safe(result))
        self.worker(run)
        return "break"

    def clear_point(self,point):
        self.beacon.hide()
        if not self.pill.winfo_ismapped():
            return
        x,y=point
        left,top=self.pill.winfo_rootx(),self.pill.winfo_rooty()
        width,height=self.pill.winfo_width(),self.pill.winfo_height()
        if left-20<=x<left+width+20 and top-20<=y<top+height+20:
            screen=self.r.winfo_screenwidth()
            new_left=8 if x>=screen/2 else max(8,screen-width-8)
            self.pill.geometry(f"+{new_left}+8")
            self.pill.update_idletasks()

    def showpill(self,text):
        if not self.is_live:
            self.pill.geometry(f"330x42+{max(0,(self.r.winfo_screenwidth()-330)//2)}+8")
        self.progress.configure(text="◉   "+text[:16])
        self.pill.update_idletasks()
        hwnd=native.gui.GetAncestor(self.pill.winfo_id(),2)
        index=native.wc.GWL_EXSTYLE
        native.gui.SetWindowLong(hwnd,index,native.gui.GetWindowLong(hwnd,index)|0x08000000)
        self.pill.deiconify()
        self.pill.update_idletasks()
        native.protect(self.pill)
        self.pill.lift()

    def begin(self,source):
        if self.busy or self.recording or self.closing:
            return
        self.watch_pause()
        try:
            native.record()
            self.recording=source
            self.send_speech=self.auto.get() and not self.input.get("1.0","end").strip()
            if source=="key":
                self.showpill("录音中  ·  松开 F8 结束")
            self.started=time.monotonic()
            self.status.configure(text="录音中 · 松开结束")
            self.mic.configure(text="正在录音",bg="#fee8e6")
        except Exception as exc:
            self.watch_resume()
            self.write("error",engine.safe(exc))

    def release(self,source):
        if not self.recording or source!=self.recording:
            return
        self.recording=False
        self.mic.configure(text="按住说话",bg="white")
        try:
            wav=native.finish()
            if len(wav)<8000:
                raise ValueError("录音太短，请按住再说话。")
        except Exception as exc:
            self.watch_resume()
            self.write("error",engine.safe(exc))
            self.status.configure(text="就绪")
            return
        self.status.configure(text="正在转写…")
        self.progress.configure(text="◉   正在转写…")
        self.busy=True
        self.marks.clear()
        self.beacon.hide()
        self.stop.clear()
        self.worker(lambda:self.emit("speech",engine.transcribe(wav)))

    def cancel(self):
        if self.watcher and self.watcher.enabled.is_set() and (not self.busy or self.watch_job):
            self.toggle_watch()
        self.transfer=None
        self.stop.set()
        self.beacon.hide()
        self.marks.clear()
        if not self.is_live:
            self.pill.withdraw()
        else:
            self.progress.configure(text="正在关闭麦克风…")
        if self.recording:
            native.discard()
            self.watch_resume()
            self.recording=False
            self.mic.configure(text="按住说话",bg="white")
        self.status.configure(text="正在停止…" if self.busy else "已停止")

    def close(self):
        self.closing=True
        if self.watcher:
            self.watcher.closed.set()
        self.cancel()
        if not self.busy:
            self.destroy()

    def trace_stage(self,stage):
        try:
            log=Path(sys.prefix)/"var"/"freefall"/"last-task.log"
            log.parent.mkdir(parents=True,exist_ok=True)
            mode="w" if not self.stage_text or (log.exists() and log.stat().st_size>16384) else "a"
            with log.open(mode,encoding="utf-8") as stream:
                print(time.strftime("%Y-%m-%d %H:%M:%S"),stage,file=stream)
        except OSError:
            pass

    def tick(self):
        now=time.monotonic()
        down=lambda vk: bool(native.user.GetAsyncKeyState(vk)&0x8000)
        f8,esc=down(0x77),down(27)
        if esc and not self.esc:
            if now-self.lastesc<1:
                self.cancel()
            self.lastesc=now
        if f8 and not self.f8 and self.hotkey.get():
            self.begin("key")
        if not f8 and self.f8:
            self.release("key")
        self.f8,self.esc=f8,esc
        if self.recording and now-self.started>29:
            self.release(self.recording)
        if self.is_live and not self.stop.is_set():
            elapsed=int(now-self.live_start)
            self.progress.configure(text=f"● {elapsed//60:02}:{elapsed%60:02} {self.phase} · {self.live_scope.split('   ·')[0][:7]}")
        if self.busy and self.stage_text and not self.is_live and not self.stop.is_set():
            seconds=int(now-self.stage_at)
            msg=f"{self.stage_text[:12]} · {seconds}s"
            self.status.configure(text=msg)
            self.progress.configure(text=msg)
        while not self.q.empty():
            kind,data=self.q.get()
            if kind=="clear_point":
                self.clear_point(data)
            elif kind=="focus":
                pair,reply=data
                try:
                    if self.stop.is_set():
                        reply.put(False)
                    else:
                        if pair and native.gui.IsWindow(pair[0]):
                            if native.gui.IsIconic(pair[0]):
                                native.gui.ShowWindow(pair[0],native.wc.SW_RESTORE)
                            if native.gui.GetForegroundWindow()!=pair[0]:
                                native.gui.SetForegroundWindow(pair[0])
                        self.r.iconify()
                        reply.put(True)
                except Exception:
                    reply.put(False)
            elif kind in ("intent","notice","watcherr"):
                self.watch_event(kind,data)
            elif kind=="ask":
                prompt,reply=data
                self.prompt_task(prompt,reply)
            elif kind=="stage":
                self.trace_stage(data)
                self.stage_at=time.monotonic()
                self.stage_text=data
                self.status.configure(text=data[:17])
                self.progress.configure(text=data[:15])
                self.write("step",data)
            elif kind=="phase" and not self.stop.is_set():
                self.phase=data
            elif kind=="heard" and not self.stop.is_set():
                self.write("user","你  /  "+data)
                phrase=re.sub(r"[，。！？、,.!?\s]","",data).lower()
                if phrase in ("停止分享","结束实时对话","停止实时对话","stopsharing"):
                    self.cancel()
                elif phrase in ("转为任务","转成任务","转为操作") and self.last_heard:
                    self.handoff()
                else:
                    self.last_heard=data
                    self.convert.configure(state="normal")
            elif kind=="reply" and not self.stop.is_set():
                self.write("answer","千问  /  "+data)
            elif kind=="idle":
                if self.stage_text:
                    self.trace_stage("已停止" if self.stop.is_set() else "任务结束")
                self.stage_text=""
                self.pill.withdraw()
                if self.tray:
                    self.tray.set_status("点击打开控制面板")
                self.busy=False
                if self.is_live:
                    self.end_live()
                if self.closing:
                    self.destroy()
                    return
                self.status.configure(text="已停止" if self.stop.is_set() else "就绪")
                self.watch_resume()
                if not self.watch_job or self.r.state()=="iconic":
                    self.r.deiconify()
                    self.r.lift()
                self.watch_job=False
            elif kind=="ink" and not self.stop.is_set():
                self.marks.show(data)
            elif kind=="point" and not self.stop.is_set():
                self.progress.configure(text="◉   正在定位目标")
                self.beacon.go(data)
            elif kind=="speech" and not self.stop.is_set():
                if self.send_speech and not self.input.get("1.0","end").strip():
                    self.r.after(160,lambda: self.submit() if not self.stop.is_set() and not self.busy and not self.closing else None)
                self.input.insert("end",data)
                self.input.focus_set()
            elif kind=="answer":
                if self.watch_job and self.tray and self.tray.active:
                    self.tray.balloon(data)
                self.progress.configure(text="◉   "+data[:13])
                self.write(kind,"千问  /  "+data)
                if not self.stop.is_set():
                    self.read_aloud(data)
            elif kind in ("step","error"):
                self.write(kind,data)
                if self.busy and not self.is_live:
                    self.progress.configure(text=data[:14])
                if kind=="error" and self.watch_job and not self.closing:
                    self.restore()
        self.r.after(35,self.tick)


def single_instance():
    import win32event,win32api
    event=win32event.CreateEvent(None,False,False,r"Local\FreefallDesktopWatch_v1")
    if win32api.GetLastError()==183:
        win32event.SetEvent(event)
        sys.exit(0)
    return event


if __name__=="__main__":
    ensure_dpi_aware()
    if "--smoke" not in sys.argv:
        signal=single_instance()
    root=tk.Tk()
    app=App(root)
    if "--smoke" in sys.argv:
        root.after(400,app.close)
    else:
        import win32event
        def check_restore():
            if win32event.WaitForSingleObject(signal,0)==0:
                app.restore()
            root.after(400,check_restore)
        check_restore()
        app.boot_watch()
    root.mainloop()



