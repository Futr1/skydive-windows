"""Freefall Windows desktop adapters. No credentials on disk or command lines."""
import asyncio
import base64
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import httpx
from freefall.config import Config
from authorization import for_task
from freefall.providers._http import aclose_all
from freefall.server import Hub
from websockets.asyncio.server import serve

ROOT = Path(sys.prefix)
API = "https://dashscope.aliyuncs.com/compatible-mode/v1"
CLIENT = ROOT / "Scripts/freefall-windows.exe"


def credentials():
    key = os.environ.get("DASHSCOPE_API_KEY","").strip()
    if not key:
        key = (ROOT.parent / "api-key.txt").read_text(encoding="utf-8-sig").strip()
    if not re.fullmatch(r"sk-[\w.-]+", key):
        raise ValueError("请检查 api-key.txt")
    return key


def transcribe(wav):
    data = "data:audio/wav;base64," + base64.b64encode(wav).decode()
    payload = dict(model="qwen3-asr-flash", messages=[dict(role="user", content=[
        dict(type="input_audio", input_audio={"data": data})])], stream=False)
    r = httpx.post(API + "/chat/completions", json=payload, timeout=35,
                   headers={"Authorization": "Bearer " + credentials()})
    if not r.is_success:
        raise RuntimeError(f"百炼语音识别 HTTP {r.status_code}，请检查模型权限或额度")
    text = r.json()["choices"][0]["message"]["content"].strip()
    if not text:
        raise ValueError("未听清，请重试")
    return text


def safe(value):
    return re.sub(r"sk-[\w.-]+", "[已隐藏]", str(value))[:700]


class Channel:
    """Observe protocol events without modifying any commands or acknowledgements."""
    def __init__(self, ws, emit):
        self.ws, self.emit = ws, emit
        self.frames = {}

    def __getattr__(self, name):
        return getattr(self.ws, name)

    async def __aiter__(self):
        async for raw in self.ws:
            if isinstance(raw, str):
                msg = json.loads(raw)
                if msg["type"] == "media.frame.meta":
                    meta = msg["data"]
                    self.frames[meta["seq"]] = meta
                    if len(self.frames) > 64:
                        self.frames.pop(next(iter(self.frames)))
            yield raw

    async def send(self, raw):
        if isinstance(raw, str):
            msg = json.loads(raw)
            t, d = msg["type"], msg["data"]
            if t == "say":
                self.emit("answer", safe(d["text"]))
            elif t == "computer.commands":
                for item in d["cmds"]:
                    self.emit("step", safe(item.get("line", "")))
                    from marks import decode
                    ink=decode(item.get("line",""),self.frames.get(item.get("frame_seq")))
                    if ink:
                        self.emit("ink",ink)
                    else:
                        self.point(item)
            elif t == "computer.safety.started":
                self.point(d)
            elif t == "confirm.request":
                self.emit("step", "后台客户端将拒绝需额外授权的操作")
            elif t == "error":
                self.emit("error", safe(d.get("message", d.get("code", "会话异常"))))
        await self.ws.send(raw)

    def point(self, item):
        pos = item.get("target")
        meta = self.frames.get(item.get("frame_seq"))
        if pos and meta and meta.get("scale", 0) > 0:
            left, top = (meta.get("region") or [0, 0])[:2]
            self.emit("point", (left + pos["x"]/meta["scale"], top + pos["y"]/meta["scale"]))


async def client(cfg, mode, app, text, emit, fixture=False):
    hub = Hub(cfg)
    used = False

    async def connect(ws):
        nonlocal used
        if used:
            return await ws.close(1008)
        used = True
        await hub.websocket(Channel(ws, emit))

    async with serve(connect, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
        port = server.sockets[0].getsockname()[1]
        args = [str(CLIENT), "--brain", f"ws://127.0.0.1:{port}/v1/session",
                "--mode", mode, "--seconds", "100", "--text", text]
        if app:
            args += ["--private", app]
        if fixture:
            args.append("--fake")
        env = os.environ.copy()
        env.pop("OPENAI_COMPATIBLE_API_KEY", None)
        proc = await asyncio.create_subprocess_exec(*args, env=env, creationflags=subprocess.CREATE_NO_WINDOW,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            raw, _ = await proc.communicate()
            output = raw.decode("utf-8", "replace")
            if "no visible window" in output:
                raise RuntimeError("没有找到可见窗口，请先打开或还原应用，再从列表选择。")
            if mode=="background" and "Windows.Graphics.Capture is not supported" in output:
                raise RuntimeError("当前桌面不支持后台捕获。请在普通 Windows 桌面运行，或选只读预演。")
            if proc.returncode and "Windows.Graphics.Capture is not supported" in output and not fixture and mode in ("dry-run","guide"):
                from snapshot import inspect_window
                return await inspect_window(app,text,emit)
            if proc.returncode:
                raise RuntimeError(safe(output.splitlines()[-1] if output else "任务中止"))
        finally:
            if proc.returncode is None:
                proc.terminate()
                await proc.wait()


async def run(mode, app, text, emit, confirm, stop, fixture=False, prepare=None, context="",target_window=None):
    confirm=for_task(confirm,emit)
    if mode == "background" and not app:
        raise ValueError("后台操作需要选择一个应用")
    os.environ["OPENAI_COMPATIBLE_API_KEY"] = credentials()
    os.environ["FREEFALL_OPENAI_COMPATIBLE_BASE_URL"] = API
    cfg = Config(provider="openai-compatible:qwen3.5-flash", decider="local",
                 stt_language="zh", data_dir=str(ROOT / "var/freefall"))
    if mode == "drive":
        if app or fixture or not await confirm.once("允许本次接管主屏键鼠？\n\n" + text +
                "\n\n允许本次任务内的普通点击、搜索和输入。额外敏感操作将停止。连续按两次 Esc 停止。","drive"):
            return "未获得本次任务授权，已取消"
        emit("stage","正在绑定目标窗口")
        if prepare is not None and not await prepare():
            return "目标窗口未就绪，未发送输入。请确认应用窗口可见且未以管理员身份运行。"
        if stop.is_set():
            return "已停止"
        emit("stage","正在初始化屏幕捕获")
        cfg.coordinate_space="norm1000"
        cfg.max_turns=20
        cfg.max_seconds=180
        from drive import drive
        rules=("坐标一律按截图宽高分别归一化到0至1000，单击只写 click X Y，双击只写 double X Y。"
               "每轮只做当前画面能确定的操作，界面变化后先重新观察。")
        job = drive(cfg, text, emit, confirm, instructions=rules+context,target_window=target_window)
    else:
        job = client(cfg, mode, app, text, emit, fixture)
    task = asyncio.create_task(job)
    try:
        for _ in range(1850 if mode=="drive" else 1200):
            if stop.is_set():
                return "已停止"
            if task.done():
                return task.result() or "会话结束"
            await asyncio.sleep(.1)
        return "超时已停止"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await aclose_all()



