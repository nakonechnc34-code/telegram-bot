"""Preparation host only: regenerate the exact public read pilot content. No project imports, DB, Docker or secrets."""
import ast
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile

SOURCE_SHA = "adaaecad40970c8f2f1c699af62020f49e4cdd853d16d2a3280f17607cd01670"
LOCK_SHA = "e30ca08978f057645b21e4bd24b78d9aef5588888a20049a885130e65df9910b"
AUTH = "c38418a3a908f80a6838cb773ed09adb0ed46704"

def sha(d): return hashlib.sha256(d).hexdigest()

def compile_fn(source,key,ns):
    node, = [n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name==key]
    exec(compile(ast.Module(body=[node],type_ignores=[]), "<exact-pilot-material-function>", "exec"), ns)
    return ns[key]

class FakePath:
    def __init__(self,parent,read): self.parent,self.read=parent,read
    def __truediv__(self,key): return FakePath(self.parent+"/"+key,self.read)
    def read_bytes(self): return self.read(self.parent)

def reconstruct(source,lock,auth_tar):
    raw=Path(source).read_bytes(); lock_bytes=Path(lock).read_bytes()
    assert sha(raw)==SOURCE_SHA and sha(lock_bytes)==LOCK_SHA
    info=json.loads(lock_bytes)
    magic=b"WOKKER_MODULE_READ_SOURCE_STAGE_OFF_v1\n"+LOCK_SHA.encode()+b"\n"
    assert raw.startswith(magic)
    data={};pos=len(magic)
    for row in info["sources"]:
        body=raw[pos:pos+row["bytes"]]
        assert sha(body)==row["sha256"]
        data[(row["revision"],row["path"])]=body;pos+=len(body)
    assert pos==len(raw)
    class Public:
        AUTH=AUTH
        @staticmethod
        def read(rev,path): return data[(rev,path)]
    public=Public()
    ctl_dir="tests/module_control_read_off"
    ctl_rev=info["refs"]["pr968"]
    ctl=public.read(ctl_rev,ctl_dir+"/run.py")
    ns={"public":public,"need":lambda ok,label: ok or (_ for _ in ()).throw(ValueError(label)),
        "HERE":FakePath(ctl_dir,lambda path:public.read(ctl_rev,path))}
    for n in ast.parse(ctl).body:
        if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and n.targets[0].id in {"CONTROL","ACL","PROOF","ENTRY","SQL"}:
            ns[n.targets[0].id]=ast.literal_eval(n.value)
    for key in ("once","read","source_material"):compile_fn(ctl,key,ns)
    portal_files,control=ns["source_material"]()
    contract=control["contract.py"]
    overlays={"control":control}
    class Control:
        read=staticmethod(ns["read"])
    for role,ref in (("tabell","pr970"),("orders","pr971")):
        rev=info["refs"][ref]; root="tests/module_"+role+"_read_off"
        src=public.read(rev,root+"/run.py")
        n={"control":Control(),"public":public,"once":ns["once"],"HERE":FakePath(root,lambda path:public.read(rev,path))}
        for node in ast.parse(src).body:
            if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name) and node.targets[0].id in {role.upper(),"SQL"}:
                n[node.targets[0].id]=ast.literal_eval(node.value)
        derived=compile_fn(src,"materials",n)()
        # The #971 reader builds use the original shared proof contract, not the
        # fixture/admin provisioning contracts extracted by materials().
        overlays[role]={"contract.py":contract,role+"_peer.py":derived[role+"_peer.py"]}
    app={}
    with tarfile.open(auth_tar,"r:") as ar:
        for x in ar:
            p=Path(x.name); assert not p.is_absolute() and ".." not in p.parts
            if x.isdir():continue
            assert x.isfile() and x.name not in app
            assert x.name in ("config.py","db.py") or p.parts[0] in ("routes","utils","middleware")
            body=ar.extractfile(x).read()
            # No executable entrypoints copied from tests/scripts, no .env or config secrets.
            assert p.suffix in (".py",".html",".css",".js") and len(body)<1024*1024
            app["app/"+x.name]=body
    for role,files in overlays.items():
        for path,body in files.items(): app["overlays/"+role+"/"+path]=body
    # fixture env only; no command to launch the peer. Keep syntax checks pure.
    for name,obj in app.items():
        if name.endswith(".py"):compile(obj,name,"exec",ast.PyCF_ONLY_AST,dont_inherit=True)
    return app

def archive(files):
    stream=io.BytesIO()
    with gzip.GzipFile(fileobj=stream,mode="wb",filename="",mtime=0,compresslevel=9) as gz:
        with tarfile.open(fileobj=gz,mode="w",format=tarfile.USTAR_FORMAT) as tar:
            for name,data in sorted(files.items()):
                x=tarfile.TarInfo(name);x.mode=0o644;x.size=len(data);x.mtime=0
                tar.addfile(x,io.BytesIO(data))
    return stream.getvalue()

if __name__=="__main__":
    if len(sys.argv)!=5:raise SystemExit("prepare.py #1018.bundle #1018.lock auth-base.tar new-source.tar.gz")
    files=reconstruct(*sys.argv[1:4]);blob=archive(files)
    with Path(sys.argv[4]).open("xb") as out:out.write(blob)
    print("READ_SOURCE",len(files),len(blob),sha(blob))
