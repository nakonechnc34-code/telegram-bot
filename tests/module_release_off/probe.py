"""Candidate-only actual private Orders read check; no central or DB credentials."""
import asyncio
import json
import socket
import struct
from pathlib import Path
from contract import make_proof

async def read(action,uid,body,status=200):
    path="/api/portal/orders/"+action
    reader,writer=await asyncio.open_unix_connection("/orders/read.sock",limit=256*1024)
    try:
        sock=writer.get_extra_info("socket")
        assert struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]==10007
        nonce=(await reader.readexactly(32)).decode("ascii")
        payload=json.dumps([uid,body],ensure_ascii=True,separators=(",",":")).encode()
        key=bytes.fromhex(Path("/keys/orders-peer").read_text().strip())
        proof=make_proof(key,nonce,path,"",payload)
        writer.write(json.dumps([path,proof],separators=(",",":")).encode()+b"\n"+payload+b"\n")
        await writer.drain();actual,result=json.loads(await reader.readline())
        assert actual==status,(action,actual,status)
        return result["data"] if status==200 else None
    finally:
        writer.close();await writer.wait_closed()

async def main():
    owner=await read("setup",987101,{})
    assert owner["configure"] is True
    payload={"supplier":1,"date":owner["today"]}
    assert (await read("summary",987102,{**payload,"batch":"1"}))["totals"]=={"RICE":"6"}
    assert (await read("form",987104,{**payload,"batch":"1","restaurant":"orders-ci-extra"}))["quantities"]=={"RICE":"4"}
    assert {x["restaurant"] for x in (await read("history",987104,{}))["orders"]}=={"orders-ci-a","orders-ci-extra"}
    await read("territory_queue",987102,{"status":"all"})
    await read("setup",987106,{},403)
    await read("submit",987101,{},404)
    print("CANDIDATE_ACTUAL_PRIVATE_READ_CHECK_OK",flush=True)

if __name__=="__main__":
    assert __debug__
    asyncio.run(main())
