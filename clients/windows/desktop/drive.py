"""Foreground control using Freefall's Windows executor and input monitor."""
import asyncio
import os
import re
from freefall.act.backend import make_input_backend
from freefall.act.executor import Executor
from freefall.act.interrupt import UserInputMonitor
from freefall.act.mapping import Mapping
from freefall.brain import Brain, BrainConfig
from freefall.capture.backends import make_backend
from freefall.capture.capturer import Capturer
from freefall.capture.displays import pick_display, cursor_position
from freefall.capture.gate import ChangeGate
from freefall.capture.ring import FrameRing
from freefall.cli import watch_user_input
from freefall.clock import SessionClock
from freefall.decide import get_decider
from freefall.providers import get_provider
from freefall.safety import KillSwitch, SafetyGate
from freefall.tasks import TaskStore


def focused_search():
    """Resolve the live focus at dispatch, after earlier clicks have completed."""
    import uiautomation as ua
    import win32gui,win32process
    hwnd=win32gui.GetForegroundWindow()
    if not hwnd:
        return ""
    with ua.UIAutomationInitializerInThread():
        el=ua.GetFocusedControl()
        if (not el or el.ControlTypeName not in ("EditControl","ComboBoxControl")
                or el.IsPassword or el.IsOffscreen or not el.IsEnabled or not el.HasKeyboardFocus
                or el.ProcessId!=win32process.GetWindowThreadProcessId(hwnd)[1]):
            return ""
        label=" ".join([el.Name or "",el.AutomationId or "",el.HelpText or ""])[:220]
        if win32gui.GetForegroundWindow()==hwnd and re.search("搜索|搜寻|查找|search",label,re.I):
            return label
    return ""


class DesktopGate(SafetyGate):
    async def finalize(self,cmd,v):
        if (v.action=="confirm" and v.reason=="the focused element is unknown"
                and cmd.verb=="press" and list(cmd.args.get("keys",[]))==["return"]):
            try:
                label=await asyncio.wait_for(asyncio.to_thread(focused_search),timeout=1.2)
            except Exception:
                label=""
            if label:
                v=await self.assess(cmd,context="Task: "+self.user_goal,under=label,
                                    held=self.held,allow_fast=False)
        return await super().finalize(cmd,v)


class Planner:
    """Keep planner-only instructions out of the task scored by SafetyGate."""
    def __init__(self,provider,instructions):
        self.provider=provider
        self.instructions=instructions

    def __getattr__(self,name):
        return getattr(self.provider,name)

    @staticmethod
    def canonical(line):
        match=re.fullmatch(r"click (\d+) (\d+) left ([12])",line.strip())
        if match:
            verb="click" if match[3]=="1" else "double"
            return f"{verb} {match[1]} {match[2]}"
        return line

    async def stream(self,messages,**kwargs):
        from freefall.types import Message
        updated=list(messages)
        if updated and updated[0].role=="system":
            updated[0]=Message("system",updated[0].content+"\n"+self.instructions)
        else:
            updated.insert(0,Message("system",self.instructions))
        pending=""
        async for fragment in self.provider.stream(updated,**kwargs):
            pending+=fragment
            while "\n" in pending:
                line,pending=pending.split("\n",1)
                yield self.canonical(line)+"\n"
        if pending:
            yield self.canonical(pending)


def capture_geometry(display,rect):
    from dataclasses import replace
    x,y,right,bottom=rect
    left=max(x,int(display.x))
    top=max(y,int(display.y))
    width=min(right,int(display.x+display.width_pt))-left
    height=min(bottom,int(display.y+display.height_pt))-top
    if width<240 or height<140:
        raise RuntimeError("目标应用不在主屏或处于迷你窗口，请展开后重试。")
    return replace(display,x=left,y=top,width_pt=width,height_pt=height)


async def drive(cfg, text, emit, confirm, instructions="",target_window=None):
    for attempt in range(3):
        rect=None
        if target_window:
            rect=await stable_rect(target_window)
            if not rect:
                emit("stage","目标应用未恢复")
                return "目标应用未恢复到前台或窗口已关闭，已停止。"
        try:
            return await run_view(cfg,text,emit,confirm,instructions,target_window,rect)
        except ViewChanged as exc:
            emit("stage",str(exc))
            if attempt==2:
                return "目标窗口多次变化或被遮挡，已停止，未重复执行旧动作。"
            emit("stage","等待目标恢复并重新截图")
            instructions+=" 窗口刚发生变化。请根据最新画面从当前进度继续，先核对已完成内容，禁止重复输入或切换已经生效的状态。如果无法确定上一步是否生效，请停止并说明。"


class ViewChanged(RuntimeError):
    pass


def current_rect(pair):
    import win32gui,win32process,watch
    hwnd,pid=pair
    try:
        if not win32gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1]!=pid:
            raise ViewChanged("目标窗口已关闭")
        if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            raise ViewChanged("目标窗口不可见")
        if not watch.unlocked() or (watch.target() or (0,0))[1]!=pid:
            raise ViewChanged("前台焦点已离开目标应用")
        return win32gui.GetWindowRect(hwnd)
    except ViewChanged:
        raise
    except Exception as exc:
        raise ViewChanged("暂时无法读取目标窗口") from exc


async def stable_rect(pair):
    previous=None
    for _ in range(40):
        try:
            rect=current_rect(pair)
            if rect==previous:
                return rect
            previous=rect
        except ViewChanged:
            previous=None
        await asyncio.sleep(.2)
    return None


def point_owner(point):
    import win32gui,win32process
    try:
        hit=win32gui.WindowFromPoint(tuple(map(int,point)))
        return win32process.GetWindowThreadProcessId(hit)[1] if hit else None
    except Exception:
        return None


def check_view(pair,rect):
    if current_rect(pair)!=rect:
        raise ViewChanged("目标窗口位置或尺寸改变")


async def run_view(cfg,text,emit,confirm,instructions,target_window,rect):
    changed=[]
    loop = asyncio.get_running_loop()
    clock, kill, ring = SessionClock(), KillSwitch(), FrameRing(cfg.ring_size)

    display=pick_display(1)
    if target_window:
        _,pid=target_window
        display=capture_geometry(display,rect)
        emit("stage","已定位目标应用画面")

    class VisualExecutor(Executor):
        async def execute(self, cmd, frame):
            if target_window and cmd.verb not in ("say","done","wait","release"):
                try:
                    check_view(target_window,rect)
                except ViewChanged as exc:
                    changed.append(exc)
                    kill.trigger("view changed")
                    raise
            a = cmd.args
            if frame and "x" in a and "y" in a:
                point=Mapping.for_frame(frame).to_global(a["x"], a["y"])
                if target_window:
                    owner=point_owner(point)
                    if owner!=pid:
                        own=owner==os.getpid()
                        reason="skydive-windows版 浮窗已请求移开" if own else "其他窗口遮挡目标位置"
                        emit("stage",reason)
                        if own:
                            emit("clear_point",point)
                        # Discard this plan even if the obstruction clears quickly.
                        for _ in range(20):
                            if kill.stopped or point_owner(point)==pid:
                                break
                            await asyncio.sleep(.1)
                        exc=ViewChanged("遮挡后重新核对画面")
                        changed.append(exc)
                        kill.trigger("view changed")
                        raise exc
            emit("stage","执行动作 "+cmd.verb)
            emit("step",cmd.raw)
            try:
                outcome=await super().execute(cmd, frame)
            except OSError as exc:
                if "SendInput failed" in str(exc):
                    emit("stage","Windows 拒绝键鼠输入")
                raise
            emit("stage","动作已返回 "+cmd.verb)
            return outcome

    executor = VisualExecutor(make_input_backend(True), clock, kill, live=True)

    def lost():
        kill.trigger("capture lost")
        loop.call_soon_threadsafe(executor.release_all)

    blocked=[]
    async def approve(cmd, verdict):
        if getattr(confirm,"asked",False):
            if verdict.reason=="the focused element is unknown":
                blocked.append("未能确认输入焦点，已停止，未发送按键。")
            else:
                blocked.append(f"操作 {cmd.verb} 超出任务授权范围，已停止。")
            kill.trigger("outside task approval")
            emit("step",blocked[-1])
            return False
        return await confirm(f"此动作需要确认：{cmd.raw}\n{verdict.reason}")

    def report(line):
        line = line.strip()
        if line.startswith("provider error: ViewChanged:"):
            return
        if line.startswith("turn ") and "frame #" in line:
            emit("stage","分析画面 · 第"+line.split(":")[0].split()[-1]+"轮")
        elif line.startswith("say:"):
            emit("answer", line[4:].strip(' "'))
        elif "DENIED" in line or "error" in line or "REFUSED" in line or "rejected:" in line:
            emit("step", line[:300])

    decider = get_decider("local", cfg)
    gate = DesktopGate(decider, threshold=cfg.risk_threshold, timeout_s=cfg.risk_timeout_s,
                      mode=cfg.risk_check, confirm=approve, live=True, confirmations=True,
                      fast_path=cfg.risk_fast_path)
    gate.user_goal=text
    backend=make_backend("mss", [])
    if target_window:
        original_grab=backend.grab
        def guarded_grab(*args):
            try:
                check_view(target_window,rect)
                image=original_grab(*args)
                check_view(target_window,rect)
                return image
            except ViewChanged as exc:
                if not changed:
                    changed.append(exc)
                raise
        backend.grab=guarded_grab
    capturer = Capturer(backend, display, clock, ring, fps=cfg.fps,
                        max_edge=cfg.max_edge, jpeg_quality=cfg.jpeg_quality,
                        gate=ChangeGate(cfg.change_threshold, cfg.heartbeat_s), on_capture_lost=lost)
    tasks = TaskStore()
    provider=get_provider(cfg.provider,cfg)
    if instructions:
        provider=Planner(provider,instructions)
    brain = Brain(provider=provider, decider=decider, ring=ring,
                  executor=executor, gate=gate, clock=clock, tasks=tasks, killswitch=kill,
                  printer=report, cursor=cursor_position, ax_chain=None,
                  config=BrainConfig(max_turns=cfg.turns_for("drive"), max_seconds=cfg.max_seconds,
                    max_tokens=cfg.max_tokens, frames_per_turn=cfg.frames_per_turn,
                    app_response_timeout_s=cfg.app_response_timeout_s, coordinate_space=cfg.coordinate_space,
                    language="zh", dry_run=False, platform="windows"))
    monitor = UserInputMonitor(kill, on_user_input=watch_user_input(brain, executor, loop),
                               on_kill=lambda: emit("step", "已触发紧急停止"))
    try:
        monitor.start()
        if monitor.error:
            raise RuntimeError("键鼠急停不可用，已拒绝前台控制")
        brain.user_idle = monitor.idle_for
        emit("stage","正在获取第一帧")
        capturer.start()
        for _ in range(80):
            if changed:
                raise changed[0]
            if ring.newest():
                break
            if kill.stopped:
                break
            await asyncio.sleep(.05)
        if not ring.newest():
            raise RuntimeError("无法获取主屏画面，未操作："+str(capturer.last_error or "截图超时"))
        brain.note_task_id = tasks.add(text, activate=True).id
        result = await brain.run(text)
        if blocked:
            return blocked[0]
        if changed and kill.reason in (None,"capture lost","view changed"):
            raise changed[0]
        return f"{result.status} · {result.error or result.summary or '任务结束'}"
    finally:
        kill.trigger("session ended")
        executor.release_all()
        capturer.stop()
        monitor.stop()
        tasks.close()

