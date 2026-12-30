#!/usr/bin/env python3
"""Synthetic-only exact-IP mTLS passthrough edge; no WOKKER or DB tunnel."""
import argparse, ctypes, hashlib, ipaddress, json, os, re, select, signal, socket, ssl, stat, subprocess, sys, tempfile, time
from pathlib import Path

RECEIVER_SHA="f362b655cdf51aa3d116f1929d8f8ae93723a97bb36d590f7dd5ad40bd80a975"
POLICY_SHA="61129023d548d18db97687eb973d214617a87b98933e40ba80f7541288d4e375"
LIMIT=4*1024**2
WIRE_LIMIT=LIMIT+512*1024
TTL=240
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C","LANG":"C"}

class Hold(Exception):
    pass

def strict_json(data):
    def pairs(xs):
        result={}
        for k,v in xs:
            if k in result: raise Hold("duplicate key")
            result[k]=v
        return result
    return json.loads(data,object_pairs_hook=pairs)

def root_path(path):
    if not path.is_absolute(): raise Hold("absolute path required")
    for p in (path,*path.parents):
        st=p.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:
            raise Hold("untrusted path")

def root_file(path,mode=None,bound=65536):
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_nlink!=1 or st.st_mode&0o022 or not 0<st.st_size<=bound or (mode is not None and stat.S_IMODE(st.st_mode)!=mode):
            raise Hold("untrusted file")
        data=f.read(bound+1)
        if len(data)!=st.st_size: raise Hold("file changed")
        return data

def sha(data): return hashlib.sha256(data).hexdigest()

def command(args,timeout=8):
    p=subprocess.run(args,capture_output=True,env=ENV,timeout=timeout)
    if p.returncode or p.stderr or len(p.stdout)>1024*1024: raise Hold("read-only verification failed")
    return p.stdout

def ip(value,public):
    a=ipaddress.IPv4Address(value)
    if str(a)!=value or (public and (not a.is_global or a.is_multicast or a.is_reserved)) or (not public and not a.is_loopback):
        raise Hold("exact IPv4 required")

def public_preflight(server,policy):
    if sys.platform!="linux" or os.uname().machine!="x86_64" or not Path("/var/run/docker.sock").is_socket():
        raise Hold("host platform unqualified")
    assigned=strict_json(command(["ip","-j","-4","addr","show"]))
    if not any(i.get("ifname")!="lo" and any(a.get("local")==server and a.get("scope")=="global" for a in i.get("addr_info",[])) for i in assigned):
        raise Hold("address not assigned")
    if command(["ss","-H","-ltn","sport = :443"]).strip() or command(["ss","-H","-lun","sport = :443"]).strip():
        raise Hold("443 occupied")
    with tempfile.TemporaryDirectory(prefix="wokker-edge-policy-",dir="/run") as tmp:
        cfg=Path(tmp)/"docker-config"; cfg.mkdir(mode=0o700)
        docker=["docker","--config",str(cfg),"--host","unix:///var/run/docker.sock"]
        if command(docker+["ps","-a","--format","{{.Names}}"]).strip(): raise Hold("Docker host not empty")
        if sorted(command(docker+["network","ls","--format","{{.Name}}"]).decode().splitlines())!=["bridge","host","none"]:
            raise Hold("unexpected networks")
        v=re.fullmatch(r"(\d+)\.(\d+)\.(\d+)",command(docker+["version","--format","{{.Server.Version}}"]).decode().strip())
        if not v or int(v[1])<26: raise Hold("Docker version unqualified")
        bridges=Path(tmp)/"bridges.json"; bridges.write_bytes(command(docker+["network","inspect","bridge"]))
        if command([sys.executable,"-I","-B",str(policy),str(bridges)],60).strip()!=b"HOST_POLICY_NEUTRAL_READONLY_OK":
            raise Hold("policy unqualified")

def plan(config,public):
    root_path(config); st=config.lstat()
    if stat.S_IMODE(st.st_mode)!=0o750: raise Hold("config mode")
    e=strict_json(root_file(config/"edge.json",0o400,4096))
    if type(e) is not dict or set(e)!={"version","synthetic","public","server_ip","allowed_ip","edge_uid","edge_gid","expires","run_id"} or type(e["version"]) is not int or e["version"]!=1 or e["synthetic"] is not True or e["public"] is not public:
        raise Hold("exact synthetic plan required")
    if any(type(e[k]) is not int for k in ("edge_uid","edge_gid","expires")) or e["edge_uid"]<=0 or e["edge_gid"]<=0 or not 0<e["expires"]-time.time()<=TTL:
        raise Hold("invalid edge identity/expiry")
    ip(e["server_ip"],public); ip(e["allowed_ip"],public)
    if (public and e["server_ip"]==e["allowed_ip"]) or (not public and (e["server_ip"],e["allowed_ip"])!=("127.0.0.1","127.0.0.1")):
        raise Hold("invalid source")
    r=strict_json(root_file(config/"plan.json",0o440,16384))
    if r.get("run_id")!=e["run_id"] or r.get("expires")!=e["expires"] or r.get("enabled") is not True or any(type(r.get(k)) is not int or r[k]<=0 for k in ("uid","gid")) or r["uid"]==e["edge_uid"] or r["gid"]==e["edge_gid"] or r["gid"]!=st.st_gid:
        raise Hold("distinct receiver identity required")
    if type(r.get("max_bytes")) is not int or not 0<r["max_bytes"]<=LIMIT or set(r.get("artifacts",{}))!={"synthetic-archive"} or type(r["artifacts"]["synthetic-archive"].get("size")) is not int or not 0<r["artifacts"]["synthetic-archive"]["size"]<=r["max_bytes"]:
        raise Hold("synthetic quota only")
    if type(r.get("port")) is not int or (public and not 1024<=r["port"]<=65535): raise Hold("receiver port")
    ca=root_file(config/"ca.pem",0o440); leaf=root_file(config/"server.pem",0o440)
    if sha(ca)!=r.get("ca_sha256") or sha(ssl.PEM_cert_to_DER_cert(leaf.decode("ascii")))!=r.get("server_sha256"):
        raise Hold("server identity mismatch")
    san=[line.strip() for line in command(["openssl","x509","-in",str(config/"server.pem"),"-noout","-ext","subjectAltName"]).decode().splitlines()]
    if san!=["X509v3 Subject Alternative Name:","IP Address:"+e["server_ip"]]: raise Hold("exact IP SAN required")
    command(["openssl","verify","-CAfile",str(config/"ca.pem"),"-purpose","sslserver","-verify_ip",e["server_ip"],str(config/"server.pem")])
    return e,r

def no_caps(status):
    return all(re.search(r"(?m)^"+k+r":[ \t]+0+$",status) for k in ("CapEff","CapPrm","CapAmb"))

def relay(client,port,deadline):
    counts=[0,0]
    with socket.create_connection(("127.0.0.1",port),timeout=2) as backend:
        peers=(client,backend)
        while time.monotonic()<deadline:
            ready,_,_=select.select(peers,[],[],min(5,max(0,deadline-time.monotonic())))
            if not ready: return
            for source in ready:
                i=0 if source is client else 1
                source.settimeout(min(2,max(.001,deadline-time.monotonic())))
                chunk=source.recv(65536)
                if not chunk: return
                counts[i]+=len(chunk)
                if counts[i]>WIRE_LIMIT: return
                target=peers[1-i]
                target.settimeout(min(2,max(.001,deadline-time.monotonic())))
                target.sendall(chunk)

def edge_worker(listener,e,port,deadline):
    os.setgroups([]); os.setgid(e["edge_gid"]); os.setuid(e["edge_uid"])
    if os.getresuid()!=(e["edge_uid"],)*3 or os.getresgid()!=(e["edge_gid"],)*3 or os.getgroups() or not no_caps(Path("/proc/self/status").read_text()) or ctypes.CDLL(None,use_errno=True).prctl(38,1,0,0,0)!=0:
        os._exit(2)
    fd=listener.fileno()
    for entry in list(Path("/proc/self/fd").iterdir()):
        try:
            n=int(entry.name)
            if n>2 and n!=fd: os.close(n)
        except OSError: pass
    halted=False
    def halt(*_):
        nonlocal halted
        halted=True
    for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP): signal.signal(sig,halt)
    with listener:
        for _ in range(12):
            while not halted and time.monotonic()<deadline:
                listener.settimeout(min(.25,max(.001,deadline-time.monotonic())))
                try:
                    client,peer=listener.accept()
                    break
                except socket.timeout: continue
            else: break
            with client:
                # Kernel raw source, no proxy headers; reject before any backend connection.
                if peer[0]!=e["allowed_ip"]: continue
                try: relay(client,port,deadline)
                except OSError: pass
    os._exit(0)

def stop_proc(proc):
    if proc.poll() is None:
        proc.terminate()
        try: proc.wait(3)
        except subprocess.TimeoutExpired: proc.kill(); proc.wait(3)
    proc.communicate()

def run(config,public):
    if os.geteuid()!=0 or sys.platform!="linux": raise Hold("Linux root supervisor required")
    package=Path(__file__).resolve().parent
    root_path(package); root_file(package/"launcher.py")
    receiver=package/"receiver-pinned.py"; policy=package/"policy-891.py"
    if sha(root_file(receiver))!=RECEIVER_SHA or sha(root_file(policy))!=POLICY_SHA: raise Hold("pinned source mismatch")
    e,r=plan(config,public)
    if public: public_preflight(e["server_ip"],policy)
    deadline=time.monotonic()+(e["expires"]-time.time())
    proc=subprocess.Popen([sys.executable,"-I","-B",str(receiver),"--enable-temporary-transfer","--config-dir",str(config)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=ENV,user=r["uid"],group=r["gid"],extra_groups=[])
    child=None; listener=None; halted=False
    def halt(*_):
        nonlocal halted
        halted=True
    for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP): signal.signal(sig,halt)
    try:
        if not select.select([proc.stdout],[],[],5)[0]: raise Hold("receiver readiness timeout")
        msg=strict_json(proc.stdout.readline())
        status=Path(f"/proc/{proc.pid}/status").read_text()
        for key,num in (("Uid",r["uid"]),("Gid",r["gid"])):
            if not re.search(r"(?m)^"+key+r":[ \t]+"+r"[ \t]+".join([str(num)]*4)+r"[ \t]*$",status): raise Hold("receiver identity")
        if not no_caps(status) or not re.search(r"(?m)^Groups:[ \t]*$",status): raise Hold("receiver capabilities")
        if type(msg) is not dict or set(msg)!={"state","port"} or msg["state"]!="ready" or type(msg["port"]) is not int or not 1024<=msg["port"]<=65535 or (r["port"] and r["port"]!=msg["port"]): raise Hold("private receiver readiness")
        if public: public_preflight(e["server_ip"],policy)
        if halted or time.monotonic()>=deadline: raise Hold("expired")
        listener=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        listener.bind((e["server_ip"],443 if public else 0)); listener.listen(2)
        port=listener.getsockname()[1]
        child=os.fork()
        if child==0:
            try: edge_worker(listener,e,msg["port"],deadline)
            except BaseException: os._exit(2)
        listener.close(); listener=None
        print(json.dumps({"state":"synthetic-edge-ready","port":port}),flush=True)
        status=None
        while not halted and time.monotonic()<deadline and proc.poll() is None:
            ended,status=os.waitpid(child,os.WNOHANG)
            if ended: child=None; break
            time.sleep(.05)
        if status is not None and status!=0: raise Hold("edge failed")
        if proc.poll() not in (None,0): raise Hold("receiver aborted")
    finally:
        if listener is not None: listener.close()
        if child is not None:
            try: os.kill(child,signal.SIGTERM)
            except ProcessLookupError: pass
            until=time.monotonic()+3
            while time.monotonic()<until:
                end,_=os.waitpid(child,os.WNOHANG)
                if end: child=None; break
                time.sleep(.05)
            if child is not None:
                try: os.kill(child,signal.SIGKILL)
                except ProcessLookupError: pass
                os.waitpid(child,0)
        stop_proc(proc)
    print("SYNTHETIC_LISTENERS_CLOSED",flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--test-only",action="store_true")
    p.add_argument("--local-fixture",action="store_true")
    p.add_argument("--approved-public-synthetic",action="store_true")
    p.add_argument("--config-dir",type=Path)
    a=p.parse_args()
    if not a.test_only or a.local_fixture==a.approved_public_synthetic or a.config_dir is None:
        print("OFF"); return 2
    os.umask(0o077)
    try: run(a.config_dir,a.approved_public_synthetic); return 0
    except (OSError,ValueError,TypeError,KeyError,Hold,subprocess.TimeoutExpired) as exc:
        # Only a synthetic local fixture gets a fixed gate diagnostic, never public data.
        if a.local_fixture:
            print("LOCAL_FIXTURE_GATE:"+ (str(exc) if isinstance(exc,Hold) else type(exc).__name__),file=sys.stderr)
        print("HOLD",flush=True); return 2

if __name__=="__main__": raise SystemExit(main())
