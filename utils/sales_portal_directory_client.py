"""Core-only adapter for current portal Sales directory; no browser auth here."""
import json
import re
from aiohttp import ClientSession,ClientTimeout,UnixConnector
from utils import sales_portal_directory_bridge as protocol

def _text(x,n):
    return isinstance(x,str) and len(x)<=n and "\x00" not in x


def validate_result(data,scope):
    protocol.checked_scope(scope)
    if not isinstance(data,dict) or set(data)!={"success","data"} or data["success"] is not True:
        raise ValueError()
    items=data["data"]
    if not isinstance(items,list) or len(items)>len(scope):
        raise ValueError()
    seen=set()
    for item in items:
        if not isinstance(item,dict) or set(item)!={"key","name","address","territory_manager_id","territory_manager_name"}:
            raise ValueError()
        key=item["key"]
        if not _text(key,150) or key not in scope or key in seen or not _text(item["name"],1000):
            raise ValueError()
        seen.add(key)
        for field in ("address","territory_manager_name"):
            if item[field] is not None and not _text(item[field],1000):
                raise ValueError()
        mid=item["territory_manager_id"]
        if mid is not None and (not isinstance(mid,str) or not re.fullmatch(r"-?[0-9]{1,19}",mid)):
            raise ValueError()
    if seen!=set(scope):
        # Directory changed after central scope check. Do not silently drop it.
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


async def read_directory(scope,raw):
    try:
        cfg=protocol.config(protocol.CORE)
        if not isinstance(raw,bytes) or not 0<len(raw)<=8192:
            raise ValueError()
        protocol.checked_scope(scope)
        cfg.socket_stat()
        timeout=ClientTimeout(total=4,connect=1.5,sock_read=3)
        async with ClientSession(connector=UnixConnector(path=str(cfg.path)),timeout=timeout) as client:
            async with client.post("http://wokker-internal/challenge",allow_redirects=False) as response:
                challenge=await _json(response,512)
            ticket=protocol.make_ticket(cfg.key,challenge,scope,raw)
            async with client.post("http://wokker-internal"+protocol.PATH,data=raw,allow_redirects=False,
                                    headers={protocol.TICKET:ticket,"Content-Type":"application/json"}) as response:
                result=await _json(response,1024*1024)
        return validate_result(result,scope)
    except Exception:
        raise RuntimeError(protocol.ERROR) from None
