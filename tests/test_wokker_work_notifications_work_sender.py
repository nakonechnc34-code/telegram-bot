import asyncio
import json
from contextlib import asynccontextmanager
from multidict import CIMultiDict
from utils import wokker_fcm_work_sender as sender
from utils.wokker_notification_delivery import ProviderOutcome

P="wokker-62b62"
KEY="fixture_"+ "a"*24
DEVICE="fixture_"+ "b"*24
ON={"WOKKER_FCM_WORK_SENDER_ENABLED":"1"}
QUOTA=json.dumps({"error":{"code":429,"status":"RESOURCE_EXHAUSTED","details":[{"@type":sender._FCM_TYPE,"errorCode":"QUOTA_EXCEEDED"}]}}).encode()

def test_exact_retry_and_ambiguous_outcomes():
    assert sender.classify(429,QUOTA,"120")==sender.Result(ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION,120)
    for status,body,delay in [(503,QUOTA,None),(429,b'{}',None),(429,QUOTA,"bad"),(429,QUOTA,"90000"),
                              (200,b'{"name":"projects/other/messages/x"}',None)]:
        assert sender.classify(status,body,delay).outcome is ProviderOutcome.UNCERTAIN

def test_disabled_scope_and_invalid_destinations():
    def credential(*_): raise AssertionError("disabled did not gate")
    assert asyncio.run(sender.prepare_work_sender(P,"fixture",env={},credential=credential)) is None
    assert asyncio.run(sender.prepare_work_sender("wrong","fixture",env=ON,credential=credential)) is None
    async def fake(*_): raise AssertionError("invalid destination did not gate")
    async def check():
        send=await sender.prepare_work_sender(P,"fixture",env=ON,credential=lambda *_:KEY,post=fake)
        assert (await send([DEVICE])).outcome is ProviderOutcome.UNCERTAIN
    asyncio.run(check())

def test_exact_single_opaque_gated_provider_call_and_no_timeout_replay():
    calls=[]
    class Content:
        async def iter_chunked(self,_):
            yield b'{"name":"projects/wokker-62b62/messages/fixture"}'
    class Session:
        @asynccontextmanager
        async def post(self,url,**kwargs):
            assert url=="https://fcm.googleapis.com/v1/projects/wokker-62b62/messages:send"
            assert not kwargs["allow_redirects"] and kwargs["ssl"]
            assert kwargs["headers"]["Authorization"]=="Bearer "+KEY
            assert json.loads(kwargs["data"])=={"message":{"token":DEVICE,"data":{"kind":"work_event"},
                "android":{"priority":"high","ttl":"120s"}}}
            response=type("Response",(),{"content_type":"application/json","headers":CIMultiDict(),
                 "content_length":None,"content":Content(),"status":200})
            yield response
    @asynccontextmanager
    async def factory(**kwargs):
        assert kwargs["timeout"].total==8 and not kwargs["trust_env"] and not kwargs["auto_decompress"]
        yield Session()
    async def fake(key, token):
        calls.append(token)
        return await sender._http_post(key,token,session_factory=factory)
    async def timed(*_):
        calls.append("timeout")
        raise TimeoutError("synthetic")
    async def check():
        create=lambda transport:sender.prepare_work_sender(P,"fixture",env=ON,credential=lambda *_:KEY,post=transport)
        send=await create(fake)
        assert (await send(DEVICE)).outcome is ProviderOutcome.ACCEPTED
        send=await create(timed)
        assert (await send(DEVICE)).outcome is ProviderOutcome.UNCERTAIN
    asyncio.run(check())
    assert calls==[DEVICE,"timeout"]
