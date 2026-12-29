"""Core-only list adapter; caller must use the existing bound portal policy."""
import json
import math
import re
from aiohttp import ClientSession,ClientTimeout,UnixConnector
from utils import control_archive_bridge as protocol

_MAX_RESPONSE=1024*1024


def _text(x,n):
    return isinstance(x,str) and len(x)<=n and "\x00" not in x


def validate_result(data,scope):
    if not isinstance(data,dict) or set(data)!={"items","restaurants","more"} or type(data["more"]) is not bool:
        raise ValueError()
    items,rests=data["items"],data["restaurants"]
    if not isinstance(items,list) or len(items)>50 or not isinstance(rests,list) or len(rests)>2000:
        raise ValueError()
    directory={}
    for rest in rests:
        if (not isinstance(rest,dict) or set(rest)!={"key","name","territory"} or
            not all(_text(rest[k],400) for k in rest) or not rest["key"] or rest["key"] in directory
            or (scope[0]=="own" and rest["key"]!=scope[1])):
            raise ValueError()
        directory[rest["key"]]=rest
    seen=set()
    for item in items:
        if not isinstance(item,dict) or set(item)!={"id","restaurant_key","restaurant_name","territory","kind","completed_at","score"}:
            raise ValueError()
        key=item["restaurant_key"]
        if (not isinstance(key,str) or key not in directory or item["restaurant_name"]!=directory[key]["name"]
            or item["territory"]!=directory[key]["territory"] or item["kind"] not in ("guest","op")
            or not isinstance(item["id"],str) or not re.fullmatch(r"[1-9][0-9]{0,18}",item["id"]) or item["id"] in seen
            or not _text(item["completed_at"],64)):
            raise ValueError()
        seen.add(item["id"])
        value=item["score"]
        if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=100):
            raise ValueError()
    return data


async def _json(response,limit):
    if response.status!=200 or response.content_type!="application/json":
        raise ValueError()
    data=bytearray()
    async for chunk in response.content.iter_chunked(16384):
        data.extend(chunk)
        if len(data)>limit:
            raise ValueError()
    return json.loads(data)


async def read_list(user,access,raw):
    try:
        cfg=protocol.config(protocol.CORE)
        scope=protocol.scope_for(user,access)
        if not isinstance(raw,bytes) or not 0<len(raw)<=8192:
            raise ValueError()
        cfg.socket_stat()
        timeout=ClientTimeout(total=4,connect=1.5,sock_read=3)
        async with ClientSession(connector=UnixConnector(path=str(cfg.path)),timeout=timeout) as client:
            async with client.post("http://wokker-internal/challenge",allow_redirects=False) as response:
                challenge=await _json(response,512)
            ticket=protocol.make_ticket(cfg.key,challenge,scope,raw)
            async with client.post("http://wokker-internal"+protocol.PATH,data=raw,allow_redirects=False,
                                    headers={protocol.TICKET:ticket,"Content-Type":"application/json"}) as response:
                result=await _json(response,_MAX_RESPONSE)
        return validate_result(result,scope)
    except Exception:
        raise RuntimeError(protocol.ERROR) from None
