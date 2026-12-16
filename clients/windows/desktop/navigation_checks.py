"""Offline multi-step, focus, application isolation, and release checks."""
import sys,threading,asyncio
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from unittest.mock import patch,AsyncMock
import applications as apps
import navigator as n
import gestures
from freefall.act.backend import make_input_backend


async def test():
    route={"intent":"launch","app":"画图"}
    assert n.resolve_intent(route,"请帮我打开画图。")=="launch"
    assert n.resolve_intent(route,"画一个圆，打开画图")=="act"
    assert n.resolve_intent(route,"打开画图，新建画布")=="act"
    turn=n.watch.SpeechTurn()
    assert not turn.feed(0,"打开画图")
    assert not turn.feed(1.2,partial=True)
    assert not turn.feed(2,"画一个圆")
    assert turn.feed(3.2)==("task","打开画图画一个圆")
    assert not turn.feed(4,"打开记事本")
    assert turn.feed(4.5,"暂停值守")==("pause","暂停值守")
    assert turn.feed(7) is None
    installed=apps.catalog()
    for name in ("QQ","QQ音乐","计算器"):
        hits=apps.resolve(name,installed)
        print(name,"exact",len(hits)==1 and hits[0].name==name)
    stop=threading.Event()
    async def confirm(_):
        return True
    noop=lambda *_:None
    pair=(101,202)
    import drive
    original=(0,0,900,640)
    moved=(100,50,1000,690)
    with patch.object(drive,"current_rect",side_effect=[original,original,drive.ViewChanged("focus"),moved,moved]), \
         patch.object(drive,"run_view",AsyncMock(side_effect=[drive.ViewChanged("move"),"done"])) as run, \
         patch.object(asyncio,"sleep",AsyncMock()):
        assert await drive.drive(None,"test",noop,confirm,target_window=pair)=="done"
        assert [c.args[-1] for c in run.await_args_list]==[original,moved]
    with patch.object(drive,"current_rect",side_effect=drive.ViewChanged("focus")), \
         patch.object(drive,"run_view",AsyncMock()) as run,patch.object(asyncio,"sleep",AsyncMock()):
        assert "已停止" in await drive.drive(None,"test",noop,confirm,target_window=pair)
        run.assert_not_awaited()
    print("Focus timeout and geometry refresh OK")
    for query,app in [("使用QQ音乐播放青花瓷","QQ音乐"),("打开QQ小程序帮我玩象棋","QQ")]:
        route={"app":app,"intent":"launch","remaining":"","workflow":True}
        assert n.resolve_intent(route,query)=="act"
        with patch.object(n,"ask",AsyncMock(return_value=route)), \
             patch.object(apps,"catalog",return_value=installed), \
             patch.object(apps,"window",return_value=pair), \
             patch.object(n,"inspect",return_value=[]), \
             patch.object(n.watch,"unlocked",return_value=True), \
             patch.object(n.watch,"target",return_value=pair), \
             patch.object(n.engine,"run",AsyncMock(return_value="done · completed")) as runner, \
             patch.object(n,"verify",AsyncMock(return_value="verified")) as verify:
            assert await n.navigate(query,noop,confirm,stop)=="verified"
            assert runner.await_args.args[2]==query
            assert runner.await_args.kwargs["target_window"]==pair
            verify.assert_awaited_once_with(query,stop)
    print("Multistep goal preserved through final verification")
    with patch.object(n,"ask",AsyncMock(return_value={"app":"QQ","intent":"launch"})), \
         patch.object(apps,"selected",return_value=pair), \
         patch.object(apps,"invoke") as launch,patch.object(n.watch,"unlocked",return_value=True):
        await n.navigate("打开QQ",noop,confirm,stop,scope="test")
        launch.assert_not_called()
    device=make_input_backend(False)
    plan=gestures.validate([dict(keys=["right"],ms=50),dict(keys=["right","space"],ms=60)])
    assert await gestures.perform(plan,device,lambda:True)
    assert [(e.kind,e.key) for e in device.posted]==[
        ("key_down","right"),("key_down","space"),("key_up","space"),("key_up","right")]
    device.posted.clear()
    assert not await gestures.perform(plan,device,lambda:not device.posted)
    assert device.posted[-1].kind=="key_up"
    for bad in [[dict(keys=["alt","f4"],ms=100)],[dict(keys=["a"],ms=4000)]]:
        try:
            gestures.validate(bad)
        except ValueError:
            continue
        raise AssertionError("Unsafe gesture")
    print("Scope and timed key release OK")


if __name__=="__main__":
    asyncio.run(test())

