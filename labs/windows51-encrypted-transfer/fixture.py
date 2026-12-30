"""Windows CI synthetic localhost mTLS server; never connects outside loopback."""
import hashlib,json, pathlib,socket,ssl,sys,time

root=pathlib.Path(sys.argv[1])
plan=json.loads((root/"fixture.json").read_text())
def sha(x): return hashlib.sha256(x).hexdigest()
def save_events():
    (root/"events.json").write_text(json.dumps(events))
events={"requests":0,"uploads":0,"downloads":0,"tls13":0}
save_events()
ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.minimum_version=ctx.maximum_version=ssl.TLSVersion.TLSv1_3
ctx.verify_mode=ssl.CERT_REQUIRED
ctx.load_verify_locations(cafile=str(root/"ca.pem"))
ctx.load_cert_chain(str(root/"server.pem"),str(root/"server.key"))
receipt=json.dumps({"artifact":"synthetic-archive","run_id":plan["run_id"],"size":plan["size"],"sha256":plan["sha256"]},sort_keys=True,separators=(",",":")).encode()
archive=None
def reply(c,status,body=b"",media="application/json"):
    c.sendall((f"HTTP/1.1 {status} {'Created' if status==201 else 'OK'}\r\nContent-Length: {len(body)}\r\nContent-Type: {media}\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n").encode()+body)
with socket.socket() as sock:
    sock.bind(("127.0.0.1",0)); sock.listen(2); sock.settimeout(.2)
    (root/"ready.json").write_text(json.dumps({"port":sock.getsockname()[1]}))
    until=time.monotonic()+120
    while time.monotonic()<until:
        try: raw,_=sock.accept()
        except socket.timeout: continue
        try:
            with raw:
                raw.settimeout(4)
                with ctx.wrap_socket(raw,server_side=True) as c:
                    assert c.version()=="TLSv1.3"
                    events["tls13"]+=1; save_events()
                    pin=sha(c.getpeercert(binary_form=True))
                    header=bytearray()
                    while not header.endswith(b"\r\n\r\n"):
                        if len(header)>=8192: raise ValueError()
                        b=c.recv(1)
                        if not b: raise ValueError()
                        header+=b
                    events["requests"]+=1; save_events()
                    line,*headers=header[:-4].decode("ascii").split("\r\n")
                    method,path,version=line.split(" ")
                    fields=dict(x.split(": ",1) for x in headers)
                    assert version=="HTTP/1.1" and fields["Host"]=="localhost" and fields["Connection"]=="close"
                    prefix="/transfer/"+plan["run_id"]+"/"
                    if method=="PUT" and path==prefix+"archive/synthetic-archive" and pin==plan["writer"]:
                        assert archive is None and int(fields["Content-Length"])==plan["size"]<=4*1024**2
                        data=bytearray()
                        while len(data)<plan["size"]:
                            part=c.recv(min(65536,plan["size"]-len(data)))
                            if not part: raise ValueError()
                            data+=part
                        assert sha(data)==plan["sha256"]
                        archive=bytes(data); events["uploads"]+=1; save_events(); reply(c,201,receipt)
                    elif method=="GET" and pin==plan["reader"] and archive is not None:
                        if path==prefix+"receipt/synthetic-archive": reply(c,200,receipt)
                        elif path==prefix+"archive/synthetic-archive":
                            events["downloads"]+=1; save_events(); reply(c,200,archive,"application/octet-stream")
                        else: raise ValueError()
                    else: raise ValueError()
        except (OSError,ssl.SSLError,ValueError,AssertionError,KeyError):
            pass
