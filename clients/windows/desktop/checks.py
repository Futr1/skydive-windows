"""Offline shell tests. Optional --cloud uses ONLY fixture pixels and synthetic speech."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import asyncio
import threading
from unittest.mock import patch, Mock
import desktop as ui
import engine
import drive
from PIL import Image
from freefall.types import DisplayGeometry


async def reject(_):
    return False


async def check():
    cfg = engine.Config(provider="fake:demo", decider="local")
    stop = threading.Event()
    log = []
    def emit(*args):
        log.append(args)
    assert "已取消" in await engine.run("drive", None, "sample", emit, reject, stop)
    await engine.client(cfg, "dry-run", None, "demo", emit, True)
    assert any(t == "answer" for t, _ in log), log
    fixture = Path(__file__).resolve().parents[2] / "core/fixtures/frame.jpg"
    picture = Image.open(fixture).convert("RGB")
    display = DisplayGeometry(1, 0, 0, *picture.size, 1)
    capture = Mock()
    capture.name = "fixture"
    capture.grab.side_effect = lambda *_: picture.copy()
    monitor = Mock(error=None)
    monitor.idle_for.return_value = 10
    backend=drive.make_input_backend(False)
    with patch.object(drive,"make_input_backend",return_value=backend), \
         patch.object(drive,"pick_display",return_value=display), \
         patch.object(drive,"make_backend",return_value=capture), \
         patch.object(drive,"cursor_position",return_value=(100,100)), \
         patch.object(drive,"UserInputMonitor",return_value=monitor):
        monitor.error = "no hooks"
        try:
            await drive.drive(cfg, "demo", emit, reject)
        except RuntimeError as e:
            assert "急停" in str(e)
        else:
            raise AssertionError("Must fail closed")
        monitor.error = None
        result = await asyncio.wait_for(drive.drive(cfg,"demo",emit,reject),25)
        print("Drive simulation:", result)
        assert "type denied" in result
        assert any(e.kind=="mouse_down" for e in backend.posted)
        assert not any(e.kind=="unicode" for e in backend.posted)
        async def fixture_confirm(cmd):
            return True
        backend.posted.clear()
        await asyncio.wait_for(drive.drive(cfg,"demo",emit,fixture_confirm),25)
        assert any(e.kind=="unicode" for e in backend.posted)
        print("Simulated clicks, deny and allow checks OK")
    if "--cloud" in sys.argv:
        log.clear()
        await engine.run("guide", None, "请用 point 指出蓝色矩形的中心并说明颜色。",emit,reject,stop,True)
        print(log)
        assert any(t=="point" for t,_ in log)
    print("Session checks OK")


def shell():
    ui.ensure_dpi_aware()
    root = ui.tk.Tk()
    root.withdraw()
    app = ui.App(root)
    for m in ui.MODES.values():
        app.choose(m)
        assert app.mode == m
    app.choose("background")
    app.input.insert("end","demo")
    app.submit()
    assert not app.busy
    from marks import decode
    meta={"region":[80,50,500,500],"scale":.5}
    assert decode("arrow 10 10 20 20",meta)==("arrow",(100,70,120,90))
    for line in ["circle 50 50 10","arrow 10 10 20 20","highlight 10 10 40 50","clear"]:
        app.marks.show(decode(line,meta))
    assert not app.marks.active
    app.beacon.go((210,210))
    import realtime
    stopped=threading.Event()
    async def fake_live(app_name,emit,stop):
        emit("heard","只读测试")
        while not stop.is_set():
            await asyncio.sleep(.01)
        stopped.set()
    def advance():
        if app.last_heard and not app.stop.is_set():
            app.handoff()
        if stopped.is_set() and not app.busy:
            root.quit()
        else:
            root.after(30,advance)
    with patch.object(ui.messagebox,"askokcancel",return_value=True),patch.object(realtime,"live",fake_live),patch.object(engine,"run") as action:
        app.start_live()
        root.after(100,advance)
        root.after(3000,root.quit)
        root.mainloop()
        assert stopped.is_set() and not app.is_live and not app.busy
        assert app.mode=="dry-run" and app.input.get("1.0","end").strip()=="只读测试"
        action.assert_not_called()
    root.after(250,app.close)
    root.mainloop()
    print("UI checks OK")


if __name__ == "__main__":
    asyncio.run(check())
    shell()


