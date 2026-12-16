"""Optional paid integration check. Repository fixtures only, no microphone or desktop."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import asyncio
import threading
import wave
import time
from realtime import live, Duplex

root=Path(__file__).resolve().parents[3]
class Fixture(Duplex):
    def open(self):
        async def play():
            with wave.open(str(root/"tests/fixtures/voice/en_open_type.wav")) as w:
                pcm=bytes(12800)+w.readframes(w.getnframes())
            i=0
            while True:
                self.incoming.append(pcm[i:i+1600].ljust(1600,b"\0"))
                self.last_input=time.monotonic()
                i+=1600
                await asyncio.sleep(.05)
        self.task=asyncio.create_task(play())
    def close(self):
        self.task.cancel()

async def test():
    stop=threading.Event()
    audio=Fixture()
    events=[]
    def show(key,msg):
        print(key,msg,flush=True)
        events.append(key)
        if key=="reply":
            stop.set()
    img=(root/"clients/core/fixtures/frame.jpg").read_bytes()
    await asyncio.wait_for(live(None,show,stop,audio,lambda:img),35)
    assert "heard" in events and "reply" in events and len(audio.audio)>1000
    print("audio bytes",len(audio.audio))

if __name__=="__main__":
    asyncio.run(test())

