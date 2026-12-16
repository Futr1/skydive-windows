"""One user prompt per submitted task. Additional risky actions fail closed."""
import asyncio


class Consent:
    def __init__(self,ask,emit):
        self.ask=ask
        self.emit=emit
        self.asked=False
        self.grants=set()
        self.lock=asyncio.Lock()

    async def once(self,prompt,*scopes):
        async with self.lock:
            if scopes and set(scopes)<=self.grants:
                return True
            if self.asked:
                self.emit("step","操作超出本次授权，已停止，未再次弹窗。")
                return False
            self.asked=True
            ok=await self.ask(prompt)
            if ok:
                self.grants.update(scopes)
            return ok

    async def __call__(self,prompt):
        return await self.once(prompt)


def for_task(ask,emit):
    return ask if isinstance(ask,Consent) else Consent(ask,emit)

