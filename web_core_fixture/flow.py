"""One fixed loopback TLS fixture, synthetic data only. No external traffic or production storage."""
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from html.parser import HTMLParser
import os
from pathlib import Path
import secrets
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading

ROOT=Path(__file__).resolve().parent
LIMIT=16384
ENV={"LANG":"C.UTF-8","PATH":"/usr/bin:/bin"}
class Rejected(Exception):pass
class DataBlock(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False);self.active=False;self.count=0;self.data=""
    def handle_starttag(self,tag,attrs):
        if tag!="script":return
        if self.active or dict(attrs)!={"id":"data","type":"application/json"} or self.count:raise Rejected()
        self.active=True;self.count+=1
    def handle_endtag(self,tag):
        if tag=="script" and self.active:self.active=False
    def handle_data(self,data):
        if self.active:self.data+=data

def decode(raw):
    def pairs(xs):
        result={}
        for k,v in xs:
            if k in result:raise Rejected()
            result[k]=v
        return result
    return json.loads(raw,object_pairs_hook=pairs)

def obtain(port,cert,token):
    c=http.client.HTTPSConnection("127.0.0.1",port,context=ssl.create_default_context(cafile=cert),timeout=2)
    try:
        c.request("GET","/fixture",headers={"Authorization":"Bearer "+token})
        r=c.getresponse()
        n=r.getheader("Content-Length","")
        if r.status!=200 or r.getheader("Content-Type")!="text/html; charset=utf-8" or not n.isdecimal() or int(n)>LIMIT:raise Rejected()
        raw=r.read(int(n)+1)
        if len(raw)!=int(n):raise Rejected()
        p=DataBlock();p.feed(raw.decode("utf-8"));p.close()
        if p.active or p.count!=1:raise Rejected()
        data=decode(p.data)
        if set(data)!={"complete","total","rows"} or data["complete"] is not True or type(data["total"]) is not int or data["total"]!=len(data["rows"]) or not 0<=data["total"]<=20:raise Rejected()
        ids=set()
        for row in data["rows"]:
            if set(row)!={"id","point","rating","comment"} or type(row["rating"]) is not int or not 1<=row["rating"]<=5 or row["point"] not in ("own","foreign") or not isinstance(row["id"],str) or not 1<=len(row["id"])<=50 or row["id"] in ids or (row["comment"] is not None and (not isinstance(row["comment"],str) or len(row["comment"])>500)):raise Rejected()
            ids.add(row["id"])
        return data["rows"]
    finally:c.close()

def observe(node,port,directory,token):
    rows=obtain(port,directory/"cert.pem",token)
    p=subprocess.run([node,"--max-old-space-size=64",str(ROOT/"flow.mjs")],input=json.dumps(rows).encode(),capture_output=True,env=ENV,timeout=3,check=True)
    if len(p.stdout)>LIMIT:raise Rejected()
    dom=decode(p.stdout)
    expected=[{"tag":"article","dataset":{"id":r["id"],"point":r["point"],"rating":str(r["rating"]),"hasComment":"0" if r["comment"] is None else "1"},"textContent":r["comment"] or ""} for r in rows]
    if dom!=expected:raise Rejected()
    with sqlite3.connect(directory/"fixture.sqlite") as db:
        db.executescript("CREATE TABLE IF NOT EXISTS seen(id TEXT PRIMARY KEY, content TEXT NOT NULL); CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY, kind TEXT, comment TEXT); CREATE TABLE IF NOT EXISTS baseline(done INTEGER);")
        db.execute("BEGIN IMMEDIATE")
        established=db.execute("SELECT done FROM baseline").fetchone()
        for e in dom:
            d=e["dataset"];rid=d["id"];content=json.dumps(e,sort_keys=True)
            old=db.execute("SELECT content FROM seen WHERE id=?",(rid,)).fetchone()
            if old:
                if old[0]!=content:raise Rejected()
                continue
            db.execute("INSERT INTO seen VALUES (?,?)",(rid,content))
            if established and d["point"]=="own":
                rating=int(d["rating"]);kind="complaint" if rating<=3 else "review" if rating==4 else "praise"
                db.execute("INSERT INTO outbox VALUES (?,?,?)",(rid,kind,e["textContent"] if d["hasComment"]=="1" else None))
        if not established:db.execute("INSERT INTO baseline VALUES (1)")

class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_GET(self):
        s=self.server
        if self.path!="/fixture" or self.headers.get("Authorization")!="Bearer "+s.fixture_token:
            self.send_response(401);self.end_headers();return
        if s.mode=="down":self.send_response(503);self.end_headers();return
        data=[{"id":"old","point":"own","rating":5,"comment":None}]
        if s.mode!="base":data.extend([{"id":"new","point":"own","rating":2,"comment":"Тестовый комментарий"},{"id":"other","point":"foreign","rating":5,"comment":None}])
        if s.mode=="changed":data[0]["rating"]=4
        payload={"complete":s.mode!="partial","total":len(data),"rows":data}
        b=("<html><div id=\"reviews\"></div><script id=\"data\" type=\"application/json\">"+json.dumps(payload)+"</script></html>").encode()
        self.send_response(200);self.send_header("Content-Type","text/html; charset=utf-8");self.send_header("Content-Length",str(len(b)));self.end_headers();self.wfile.write(b)

def scenario(node):
    if os.getuid()==0:raise Rejected()
    with tempfile.TemporaryDirectory(prefix="wokker-web-core-flow-") as tmp:
        directory=Path(tmp);cert=directory/"cert.pem";key=directory/"key.pem"
        subprocess.run(["/usr/bin/openssl","req","-x509","-newkey","rsa:2048","-nodes","-keyout",str(key),"-out",str(cert),"-days","1","-subj","/CN=127.0.0.1","-addext","subjectAltName=IP:127.0.0.1"],env=ENV,capture_output=True,timeout=3,check=True)
        s=ThreadingHTTPServer(("127.0.0.1",0),Fixture);s.fixture_token=secrets.token_hex(16)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
        s.socket = ctx.wrap_socket(s.socket, server_side=True)
        t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        def execute(mode,valid=True,token=None):
            s.mode=mode
            p=subprocess.run([sys.executable,"-I","-B",str(ROOT/"flow.py"),"observe",node,str(s.server_port),tmp],input=(token or s.fixture_token).encode(),env=ENV,capture_output=True,timeout=5)
            if p.returncode!=(0 if valid else 3):raise Rejected()
        def queue():
            with sqlite3.connect(directory/"fixture.sqlite") as db:return db.execute("SELECT id,kind,comment FROM outbox").fetchall()
        def state():
            with sqlite3.connect(directory/"fixture.sqlite") as db:return db.execute("SELECT id,content FROM seen ORDER BY id").fetchall(),queue()
        try:
            execute("base")
            if queue():raise Rejected()
            initial=state()
            for mode in ("partial","down"):execute(mode,False)
            execute("base",False,token="invalid")
            if state()!=initial:raise Rejected()
            execute("new")
            if queue()!=[("new","complaint","Тестовый комментарий")]:raise Rejected()
            complete=state();execute("new");execute("changed",False)
            if state()!=complete:raise Rejected()
        finally:s.shutdown();s.server_close();t.join(timeout=2)

if __name__=="__main__":
    try:
        if len(sys.argv)==2:scenario(sys.argv[1])
        elif len(sys.argv)==5 and sys.argv[1]=="observe":
            path=Path(sys.argv[4]).resolve()
            if os.getuid()==0 or path.parent!=Path(tempfile.gettempdir()).resolve() or not path.name.startswith("wokker-web-core-flow-"):raise Rejected()
            observe(sys.argv[2],int(sys.argv[3]),path,sys.stdin.read(100))
        else:raise Rejected()
    except Exception:sys.exit(3)
