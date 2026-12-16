"""Offline reproduction of a multi-step search with the actual Freefall safety gate."""
import sys,asyncio,threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from unittest.mock import patch,Mock,AsyncMock
from PIL import Image
from freefall.types import DisplayGeometry
from freefall.commands import parse_line
from freefall.providers.fake import FakeProvider
from authorization import Consent
import drive,engine,navigator

async def main():
    from freefall.commands import LineParser
    parser=LineParser(width=1280,height=720,space="norm1000")
    parsed=parser.feed(drive.Planner.canonical("click 690 340 left 1")+"\n")[0]
    assert parsed.verb=="click" and (parsed.args["x"],parsed.args["y"])==(883,244)
    task="打开QQ音乐播放青花瓷"
    notes="需要选择未指定的游戏、登录、支付或缺少关键条件时向用户提问并停止。"
    gate=drive.DesktopGate(drive.get_decider("local",engine.Config()),live=True)
    gate.user_goal=task
    click=parse_line("click 200 38")
    old=await gate.assess(click,context="Task: "+notes+task)
    new=await gate.assess(click,context="Task: "+task)
    print("old",old.action,old.risk,"new",new.action,new.risk)
    assert old.action=="confirm" and new.action=="allow"
    for focus,expected in [("搜索歌曲","allow"),("","deny"),("搜索并支付","deny")]:
        command=parse_line("press return")
        with patch.object(drive,"focused_search",return_value=focus):
            result=await gate.finalize(command,await gate.assess(command,context="Task: "+task))
            assert result.action==expected,(focus,result)
    fixture=Path(__file__).resolve().parents[2]/"core/fixtures/frame.jpg"
    picture=Image.open(fixture).convert("RGB")
    display=DisplayGeometry(1,0,0,*picture.size,1)
    capture=Mock()
    capture.name="test"
    capture.grab.side_effect=lambda *_: picture.copy()
    monitor=Mock(error=None)
    monitor.idle_for.return_value=20
    backend=drive.make_input_backend(False)
    with patch.object(drive,"make_input_backend",return_value=backend), \
         patch.object(drive,"pick_display",return_value=display), \
         patch.object(drive,"make_backend",return_value=capture), \
         patch.object(drive,"cursor_position",return_value=(100,100)), \
         patch.object(drive,"UserInputMonitor",return_value=monitor):
        for risky in (False,True):
            backend.posted.clear()
            log=[]
            def emit(*args):
                log.append(args)
            request=AsyncMock(return_value=True)
            permission=Consent(request,emit)
            script='click 200 38\npress ctrl+a\ntype "青花瓷"\nclick 310 38\ndouble 240 260\n'
            if risky:
                script+='press ctrl+enter\n'
            fake=FakeProvider(script=[script+'done "测试"\n','done "测试"\n'])
            with patch.object(drive,"get_provider",return_value=fake):
                result=await engine.run("drive",None,task,emit,permission,threading.Event(),context=notes)
            print(result,log[:10],request.await_count)
            assert request.await_count==1
            assert sum(e.kind=="mouse_down" for e in backend.posted)>=4
            assert "".join(e.text for e in backend.posted if e.kind=="unicode")=="青花瓷"
            assert not any(e.kind=="key_down" and e.key=="return" for e in backend.posted)
            if risky:
                assert "停止" in result
        for blocker in (drive.os.getpid(),-1):
            backend.posted.clear()
            log=[]
            request=AsyncMock(return_value=True)
            def frame_backend(*args):
                b=Mock()
                b.name="fixture"
                b.grab.side_effect=lambda *_:picture.copy()
                return b
            providers=[FakeProvider(script=['click 200 38\n']),FakeProvider(script=['click 310 38\ndone "测试"\n','done "测试"\n'])]
            with patch.object(drive,"get_provider",side_effect=providers), \
                 patch.object(drive,"make_backend",side_effect=frame_backend), \
                 patch.object(drive,"current_rect",return_value=(0,0,*picture.size)), \
                 patch.object(drive,"point_owner",side_effect=[blocker,202,202]):
                result=await engine.run("drive",None,task,emit,request,threading.Event(),target_window=(101,202))
            print("Overlay recovery",result,log[:14])
            assert request.await_count==1
            assert any(k=="clear_point" for k,v in log)==(blocker==drive.os.getpid())
            assert sum(e.kind=="mouse_down" for e in backend.posted)==1
            assert sum(v=="正在获取第一帧" for k,v in log)==2
    request=AsyncMock(return_value=True)
    consent=Consent(request,print)
    assert await consent.once("task","launch","drive")
    assert await consent.once("task","drive")
    assert not await consent("other")
    assert request.await_count==1
    print("Approval regression checks OK")

if __name__=="__main__":
    asyncio.run(main())


