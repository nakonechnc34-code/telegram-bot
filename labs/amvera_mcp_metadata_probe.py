#!/usr/bin/env python3
"""Owner-terminal metadata probe; only three fixed MCP handshake/list POSTs."""
import getpass
import http.client
import json
import re
import resource
import signal
import ssl
import stat
import sys
import warnings
from pathlib import Path

HOST = "openmcp.amvera.ru"
PATH = "/mcp"
CA = Path("/etc/ssl/certs/ca-certificates.crt")
VERSION = "2025-11-25"
SUPPORTED = {"2025-03-26", "2025-06-18", "2025-11-25"}
MAX = 1024 * 1024
VISIBLE = re.compile(r"[\x21-\x7e]{1,256}\Z")
TOKEN = re.compile(r"[A-Za-z0-9._~+/-]+={0,4}\Z")
TYPES = {"object","array","string","integer","number","boolean","null"}
FIELDS = set("""email region regionId project projectId projectName projectSlug slug name
application applicationId applicationName id type space source storage storageType
folder folderPath file fileName filePath filename path directory directoryPath
repository repositoryName repo repoType repositoryType branch commit revision
root data fileType archive archiveType format encoding contentType
content fileBase64 base64 dataBase64 base64Data contentBase64 archiveBase64
zipBase64 zip fileContent result response status message success error isError
size length downloadUrl url files limit cursor nextCursor page pageSize recursive
isFolder isDirectory storagePath repoPath sourcePath sourceType projectEmail""".split())
NUMS = {"minLength","maxLength","minimum","maximum","minItems","maxItems","minProperties","maxProperties"}
OMIT = {"description","title","examples","default","enum","const","$ref","$defs","format","pattern","$schema","x-mcp-header"}

class Hold(Exception):
    pass

def stop(reason):
    raise Hold(reason)

def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            stop("duplicate_json_key")
        result[key] = value
    return result

def decode(raw):
    try:
        return json.loads(raw.decode("utf8","strict"), object_pairs_hook=pairs,
                          parse_constant=lambda _: stop("non_json_number"))
    except (ValueError, UnicodeError, RecursionError):
        stop("invalid_json")

def one(response, key):
    values = [v for k,v in response.getheaders() if k.lower() == key.lower()]
    if len(values) > 1:
        stop("duplicate_http_header")
    return values[0] if values else None

def framing(response):
    cl,te,ce = [one(response,k) for k in ("Content-Length","Transfer-Encoding","Content-Encoding")]
    if ce not in (None,"identity") or te not in (None,"chunked") or cl is not None and te is not None:
        stop("ambiguous_http_framing")
    if cl is not None and (not cl.isascii() or not cl.isdigit() or len(cl)>10 or int(cl)>MAX):
        stop("response_size")

def read_message(response, media):
    if media == "application/json":
        body = response.read(MAX+1)
        if len(body)>MAX: stop("response_size")
        return decode(body)
    if media != "text/event-stream": stop("unexpected_content_type")
    data=[]; used=0
    while used <= MAX:
        line=response.readline(min(MAX-used+1, 65537)); used+=len(line)
        if used>MAX or len(line)>65536: stop("response_size")
        if not line or not line.endswith(b"\n"): stop("incomplete_sse_frame")
        line=line.rstrip(b"\r\n")
        if not line:
            if data: return decode(b"\n".join(data))
        elif line.startswith(b":"): continue
        elif line.startswith(b"data:"): data.append(line[5:].removeprefix(b" "))
        elif line.startswith(b"event:"):
            if line.split(b":",1)[1].strip() not in (b"message",b""): stop("unexpected_sse_event")
        elif line.startswith((b"id:",b"retry:")): continue
        else: stop("unexpected_sse_field")
    stop("response_size")

def exchange(connect, token, method, rpc_id=None, params=None, version=None, session=None):
    if method not in {"initialize","notifications/initialized","tools/list"}: stop("forbidden_method")
    payload={"jsonrpc":"2.0","method":method}
    if rpc_id is not None: payload["id"]=rpc_id
    if params is not None: payload["params"]=params
    headers={"Authorization":"Bearer "+token,"Content-Type":"application/json",
             "Accept":"application/json, text/event-stream","Accept-Encoding":"identity",
             "User-Agent":"amvera-metadata-probe/1.0","Connection":"close"}
    if version: headers["MCP-Protocol-Version"]=version
    if session: headers["Mcp-Session-Id"]=session
    conn=connect()
    try:
        conn.set_debuglevel(0)
        conn.request("POST",PATH,body=json.dumps(payload,separators=(",",":")).encode("ascii"),headers=headers)
        response=conn.getresponse(); framing(response)
        if method=="notifications/initialized":
            if response.status!=202 or response.read(1): stop("notification_not_accepted")
            return None,None,"accepted"
        if response.status!=200: stop("http_not_200")
        raw_ct=one(response,"Content-Type")
        media=raw_ct.split(";",1)[0].strip().lower() if raw_ct else ""
        obj=read_message(response,media)
        if (not isinstance(obj,dict) or set(obj)!={"jsonrpc","id","result"} or obj["jsonrpc"]!="2.0"
                or type(obj["id"]) is not int or obj["id"]!=rpc_id or not isinstance(obj["result"],dict)):
            stop("unexpected_rpc_response")
        sid=one(response,"Mcp-Session-Id")
        if sid is not None and not VISIBLE.fullmatch(sid): stop("invalid_session_header")
        if method!="initialize" and sid not in (None,session): stop("session_changed")
        return obj["result"],sid,media
    finally:
        conn.close()

def redact_schema(raw):
    count=0; incomplete=False
    def clean(n,depth=0):
        nonlocal count,incomplete
        count+=1
        if count>256 or depth>12: stop("schema_bound")
        if type(n) is bool: return n
        if not isinstance(n,dict): stop("invalid_schema")
        out={}
        for k,v in n.items():
            if k=="type":
                if isinstance(v,str) and v in TYPES: out[k]=v
                elif isinstance(v,list) and 1<=len(v)<=7 and all(isinstance(t,str) and t in TYPES for t in v): out[k]=v
                else: stop("invalid_schema_type")
            elif k=="properties":
                if not isinstance(v,dict) or len(v)>64: stop("invalid_schema_properties")
                d={}
                for i,(name,child) in enumerate(v.items()):
                    if name in FIELDS: key=name
                    else: key=f"[other-{i}]"; incomplete=True
                    d[key]=clean(child,depth+1)
                out[k]=d
            elif k=="required":
                if not isinstance(v,list) or len(v)>64 or not all(isinstance(x,str) for x in v): stop("invalid_required")
                out[k]=[x if x in FIELDS else "[other]" for x in v]
                incomplete |= any(x=="[other]" for x in out[k])
            elif k in {"items","additionalProperties"}:
                out[k]=clean(v,depth+1)
            elif k in {"anyOf","oneOf","allOf"}:
                if not isinstance(v,list) or not 1<=len(v)<=32: stop("invalid_schema_composition")
                out[k]=[clean(x,depth+1) for x in v]
            elif k in NUMS:
                if type(v) not in (int,float) or not -1e12<=v<=1e12: stop("invalid_schema_bound")
                out[k]=v
            elif k in OMIT:
                out.setdefault("omitted_keywords",[]).append(k)
                if k not in {"description","title","examples"}: incomplete=True
            else: incomplete=True
        return out
    return clean(raw),incomplete

def probe(connect,token):
    result,sid,first=exchange(connect,token,"initialize",1,{"protocolVersion":VERSION,"capabilities":{},"clientInfo":{"name":"amvera-metadata-probe","version":"1.0"}})
    version=result.get("protocolVersion")
    if not isinstance(version,str) or version not in SUPPORTED: stop("unsupported_protocol")
    caps=result.get("capabilities")
    if not isinstance(caps,dict) or not isinstance(caps.get("tools"),dict): stop("tools_capability_missing")
    exchange(connect,token,"notifications/initialized",version=version,session=sid)
    listed,_,second=exchange(connect,token,"tools/list",2,{},version,sid)
    if listed.get("nextCursor") not in (None,""): stop("paginated_list_hold")
    tools=listed.get("tools")
    if not isinstance(tools,list) or len(tools)>128 or not all(isinstance(t,dict) for t in tools): stop("invalid_tools_list")
    target=[t for t in tools if t.get("name")=="downloadFiles"]
    if len(target)!=1: stop("exact_download_tool_not_unique")
    tool=target[0]; raw=tool.get("inputSchema")
    if not isinstance(raw,dict) or raw.get("type")!="object": stop("input_schema_missing")
    ins,redacted=redact_schema(raw); outs=None
    if "outputSchema" in tool: outs,r=redact_schema(tool["outputSchema"]); redacted |= r
    return {"status":"metadata_only","protocol":version,"session_header_present":sid is not None,
            "initialize_media":first,"tools_list_media":second,"tool":"downloadFiles",
            "input_schema":ins,"output_schema":outs,"schema_incomplete":redacted,
            "response_cap_bytes":MAX,"remote_response_bound":"unverified",
            "download_streaming":"unverified","export_authorized":False}

def production_connect():
    s=CA.stat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode & 0o022: stop("unqualified_system_ca")
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cafile=str(CA))
    return http.client.HTTPSConnection(HOST,443,timeout=8,context=ctx)

def deadline(*_): stop("deadline")

def main():
    if len(sys.argv)!=1 or not sys.stdin.isatty() or not sys.stderr.isatty(): stop("interactive_owner_terminal_required")
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    warnings.simplefilter("error",getpass.GetPassWarning)
    token=getpass.getpass("Amvera bearer (owner terminal, hidden): ")
    if len(token)>4096 or not TOKEN.fullmatch(token): stop("invalid_bearer_shape")
    signal.signal(signal.SIGALRM,deadline); signal.setitimer(signal.ITIMER_REAL,45)
    try: result=probe(production_connect,token)
    finally:
        signal.setitimer(signal.ITIMER_REAL,0); token=None
    print(json.dumps(result,ensure_ascii=True,separators=(",",":")))

if __name__=="__main__":
    try: main()
    except Hold as exc:
        print(json.dumps({"status":"HOLD","reason":exc.args[0]})); sys.exit(1)
    except (Exception,KeyboardInterrupt):
        print('{"status":"HOLD","reason":"transport_or_terminal_failure"}'); sys.exit(1)
