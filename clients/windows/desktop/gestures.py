"""Locally timed, short input gestures for an explicitly approved foreground window."""
import asyncio
import time
import native
from freefall.act.events import OSEvent
from freefall.act.backend import make_input_backend
from freefall.act.interrupt import UserInputMonitor
from freefall.safety import KillSwitch

KEYS=set("abcdefghijklmnopqrstuvwxyz0123456789") | {"space","left","right","up","down"}


def validate(steps):
    if not isinstance(steps,list) or not 1<=len(steps)<=12:
        raise ValueError("按键计划长度超限")
    plan=[]
    for step in steps:
        if not isinstance(step,dict):
            raise ValueError("无效按键计划")
        keys,ms=step.get("keys"),step.get("ms")
        if (not isinstance(keys,list) or len(keys)>3 or
            not all(isinstance(k,str) and k in KEYS for k in keys) or
            len(set(keys))!=len(keys) or type(ms)!=int or not 30<=ms<=3000):
            raise ValueError("按键或持续时间超出范围")
        plan.append((tuple(keys),ms))
    if sum(ms for _,ms in plan)>6000:
        raise ValueError("单次按键计划不能超过 6 秒")
    return plan


async def perform(plan,device,allowed):
    held=[]
    try:
        for keys,ms in plan:
            if not allowed():
                return False
            for key in held.copy()[::-1]:
                if key not in keys:
                    device.post(OSEvent("key_up",key=key))
                    held.remove(key)
            for key in keys:
                if key not in held:
                    if not allowed():
                        return False
                    held.append(key)
                    device.post(OSEvent("key_down",key=key))
            end=time.monotonic()+ms/1000
            while time.monotonic()<end:
                if not allowed():
                    return False
                await asyncio.sleep(min(.02,max(0,end-time.monotonic())))
        return True
    finally:
        for key in reversed(held):
            device.post(OSEvent("key_up",key=key))


async def timed(steps,pair,foreground,confirm,stop):
    if not pair or not foreground(pair):
        return "没有稳定的前台目标。"
    plan=validate(steps)
    description=" → ".join(("+".join(keys) or "等待")+f" {ms}ms" for keys,ms in plan)
    if not await confirm("仅向当前窗口发送以下按键？\n"+native.gui.GetWindowText(pair[0])[:72]+
                         "\n"+description+"\n切换窗口或手动接管将中止。"):
        return "已取消"
    await asyncio.sleep(.45)
    kill=KillSwitch()
    monitor=UserInputMonitor(kill,on_user_input=lambda *args:kill.trigger("takeover")).start()
    try:
        if monitor.error:
            return "无法启用急停，未发送按键"
        def allowed():
            return (not stop.is_set() and not kill.stopped and foreground(pair)
                    and not any(native.user.GetAsyncKeyState(k)&0x8000 for k in (16,17,18,91,92)))
        done=await perform(plan,make_input_backend(True),allowed)
        return "按键序列已发送，未验证应用内结果" if done else "操作已中止，已释放按键"
    finally:
        monitor.stop()

