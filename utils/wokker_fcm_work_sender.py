"""Default-off, unwired Firebase transport; no runtime caller."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import math
import os
import re

from utils.wokker_notification_delivery import ProviderOutcome, classify_provider_reply

_MAX=4096
_SCOPE_PROJECT="wokker-62b62"
_FLAG="WOKKER_FCM_WORK_SENDER_ENABLED"
_FCM_TYPE="type.googleapis.com/google.firebase.fcm.v1.FcmError"

@dataclass(frozen=True)
class Result:
    outcome: ProviderOutcome
    retry_after_seconds: int | None = None

_UNKNOWN=Result(ProviderOutcome.UNCERTAIN)

def _pairs(items):
    out={}
    for k,v in items:
        if k in out:
            raise ValueError("ambiguous response")
        out[k]=v
    return out

def classify(status, body, retry_after=None):
    if not isinstance(body,bytes) or not 1<=len(body)<=_MAX:
        return _UNKNOWN
    try:
        p=json.loads(body.decode("utf-8"),object_pairs_hook=_pairs)
    except (ValueError,RecursionError):
        return _UNKNOWN
    if not isinstance(p,dict):
        return _UNKNOWN
    if status==200:
        name=p.get("name")
        if set(p)=={"name"} and isinstance(name,str) and re.fullmatch(
            r"projects/"+re.escape(_SCOPE_PROJECT)+r"/messages/[A-Za-z0-9._:%\-]{1,300}",name):
            return Result(ProviderOutcome.ACCEPTED)
        return _UNKNOWN
    err=p.get("error")
    if set(p)!={"error"} or not isinstance(err,dict) or err.get("code")!=status:
        return _UNKNOWN
    rpc=err.get("status")
    details=err.get("details",[])
    if not isinstance(details,list) or len(details)>16:
        return _UNKNOWN
    if status!=429:
        return Result(classify_provider_reply(status,rpc,validated_fcm_error=True))
    if rpc!="RESOURCE_EXHAUSTED" or not any(isinstance(d,dict) and (
        (d.get("@type")==_FCM_TYPE and d.get("errorCode")=="QUOTA_EXCEEDED") or
        d.get("@type")=="type.googleapis.com/google.rpc.QuotaFailure") for d in details):
        return _UNKNOWN
    try:
        if retry_after is None:
            delay=60
        elif not isinstance(retry_after,str) or not 1<=len(retry_after)<=100:
            return _UNKNOWN
        elif re.fullmatch(r"[0-9]{1,9}",retry_after):
            delay=int(retry_after)
        else:
            delay=math.ceil((parsedate_to_datetime(retry_after)-datetime.now(timezone.utc)).total_seconds())
    except (ValueError,TypeError,OverflowError):
        return _UNKNOWN
    return Result(ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION,max(60,delay)) if 0<=delay<=86400 else _UNKNOWN

async def _http_post(access_token,registration_token,*,session_factory=None):
    from aiohttp import ClientSession,ClientTimeout
    create=ClientSession if session_factory is None else session_factory
    url=f"https://fcm.googleapis.com/v1/projects/{_SCOPE_PROJECT}/messages:send"
    headers={"Authorization":"Bearer "+access_token,"Accept":"application/json",
             "Accept-Encoding":"identity","Content-Type":"application/json"}
    payload=json.dumps({"message":{"token":registration_token,"data":{"kind":"work_event"},
                                  "android":{"priority":"high","ttl":"120s"}}}).encode()
    timeout=ClientTimeout(total=8,connect=3,sock_connect=3,sock_read=4,ceil_threshold=60)
    async with create(timeout=timeout,trust_env=False,auto_decompress=False,max_line_size=4096,
                      max_field_size=4096) as session:
        async with session.post(url,data=payload,headers=headers,allow_redirects=False,ssl=True) as response:
            if response.content_type!="application/json" or response.headers.get("Content-Encoding","identity").casefold()!="identity":
                return _UNKNOWN
            if response.content_length is not None and not 1<=response.content_length<=_MAX:
                return _UNKNOWN
            body=bytearray()
            async for chunk in response.content.iter_chunked(1024):
                if len(body)+len(chunk)>_MAX:
                    return _UNKNOWN
                body.extend(chunk)
            retry=response.headers.getall("Retry-After",[])
            return _UNKNOWN if len(retry)>1 else classify(response.status,bytes(body),retry[0] if retry else None)

def _direct_key(project,email,env):
    from utils.wokker_fcm_direct_credentials import fresh_direct_fcm_token
    return fresh_direct_fcm_token(project,email,env=env)

async def prepare_work_sender(project,expected_email,*,env=None,credential=None,post=None):
    """Prepare credentials before durable network boundary; call returned sender after commit."""
    env=os.environ if env is None else env
    if env.get(_FLAG)!="1" or project!=_SCOPE_PROJECT or not isinstance(expected_email,str):
        return None
    try:
        token=await asyncio.wait_for(asyncio.to_thread(
            _direct_key if credential is None else credential,project,expected_email,env),timeout=10)
    except Exception:
        return None
    if not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9_.\-]{20,4096}",token):
        return None

    async def send(registration_token):
        if not isinstance(registration_token,str) or not re.fullmatch(r"[A-Za-z0-9_:.\-]{20,4096}",registration_token):
            return _UNKNOWN
        try:
            result=await asyncio.wait_for((_http_post if post is None else post)(token,registration_token),timeout=8)
        except Exception:
            return _UNKNOWN
        return result if isinstance(result,Result) else _UNKNOWN

    return send
