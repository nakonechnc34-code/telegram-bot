"""Approved public wheel byte staging only. No app, DB, Docker, provider, or install."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import stat
import sys
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError

CATALOG_SHA="bb8a31b68576335d14e2b70000807a9db24e29e3d00d08f707bc40315f918f83"
SOURCE="4aa7e94b119d3fe9bdafcd80822838a56b9d48f3"
RECIPE="38c948db987a217212dbea432061dd9a2f980855"
PYPI="https://pypi.org/pypi/"
FILES="https://files.pythonhosted.org/packages/"
MAX_META=2*1024*1024
FIELDS={"name","version","filename","sha256","size","url","metadata_url","provenance"}

def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v)is str and re.fullmatch("[a-f0-9]{64}",v));return v
def enc(v):return (json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=True)+"\n").encode()
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def canonical(p):
    p=Path(p);need(p.is_absolute() and p.resolve()==p and p!=Path("/") and "," not in str(p));return p
def directory(p,strict=True):
    p=canonical(p);s=p.lstat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022)
    if strict:need(stat.S_IMODE(s.st_mode)==0o700)
    return p
def file(p,max_size,private=False):
    p=canonical(p);s=p.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=max_size)
    if private:need(stat.S_IMODE(s.st_mode) in (0o400,0o600))
    return p.read_bytes()
def path_ok(url,name):
    return bool(type(url)is str and re.fullmatch(r"https://files\.pythonhosted\.org/packages/[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]{60}/"+re.escape(name),url))
def catalog(path,pin_value):
    need(pin(pin_value)==CATALOG_SHA);b=file(path,128*1024);need(sha(b)==CATALOG_SHA);x=decode(b)
    need(set(x)=={"format","app_source","portal_recipe","previous_963_source","previous_963_wheels_sha256","new_metadata_reviewed_utc","wheels"}
         and x["format"]=="wokker-official-cp311-linux-x86_64-wheel-catalog-v1" and x["app_source"]==SOURCE and x["portal_recipe"]==RECIPE
         and x["previous_963_source"]=="f4696942071ce9f24d0c84f086fe066fb341f8c9" and x["previous_963_wheels_sha256"]=="9e5b6cfc9d8cae6a72b945130f8b1ea64637f4221f8b128ed5911fe3d82f399f")
    seen=set();names=set();rows=x["wheels"];need(type(rows)is list and len(rows)==42)
    for r in rows:
        need(set(r)==FIELDS and re.fullmatch("[a-z0-9-]+",r["name"]) and r["name"] not in names and re.fullmatch("[0-9.]+",r["version"]) and pin(r["sha256"])
             and type(r["size"])is int and 0<r["size"]<=150*1024*1024 and re.fullmatch("[A-Za-z0-9_.+-]+\\.whl",r["filename"]) and r["filename"] not in seen
             and r["metadata_url"]==PYPI+r["name"]+"/"+r["version"]+"/json"
             and (path_ok(r["url"],r["filename"]) or (r["name"]=="pycparser" and r["url"] is None))
             and r["provenance"] in ("prior-963-official-wheel-lock","official-pypi-json-reviewed-2027-01-01T00:22Z"))
        names.add(r["name"]);seen.add(r["filename"])
    need(sum(r["provenance"]=="prior-963-official-wheel-lock" for r in rows)==17
         and sum(r["size"] for r in rows)==35375693)
    return rows,b

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None
def opener():
    need(not os.environ.get("SSLKEYLOGFILE"))
    ctx=ssl.create_default_context(cafile="/etc/ssl/certs/ca-certificates.crt")
    need(ctx.check_hostname and ctx.verify_mode==ssl.CERT_REQUIRED)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    return urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ctx))
def request(url,accept):
    # No inherited proxy, cookies, bearer, auth handler, redirects or unpinned hosts.
    return urllib.request.Request(url,method="GET",headers={"Accept":accept,"Accept-Encoding":"identity","User-Agent":"WOKKER-OFF-wheel-stage/1"})
def exact_url(row):
    if row["url"] is not None:return row["url"]
    # One reviewed wheel's public metadata is allowed to supply only the URL,
    # never its version, filename, content digest or byte count.
    need(row["name"]=="pycparser" and row["version"]=="3.12")
    with opener().open(request(row["metadata_url"],"application/json"),timeout=20) as r:
        need(r.status==200 and r.geturl()==row["metadata_url"])
        b=r.read(MAX_META+1);need(len(b)<=MAX_META)
    d=decode(b);need(d["info"]["version"]==row["version"])
    matches=[f for f in d["urls"] if f["filename"]==row["filename"] and f["packagetype"]=="bdist_wheel" and f["digests"]["sha256"]==row["sha256"] and f["size"]==row["size"] and not f.get("yanked")]
    need(len(matches)==1 and path_ok(matches[0]["url"],row["filename"]))
    return matches[0]["url"]
def verify_wheel(p,r):
    p=canonical(p);s=p.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and s.st_size==r["size"])
    with p.open("rb") as f:actual=hashlib.file_digest(f,"sha256").hexdigest()
    need(actual==r["sha256"])
def put(p,b):
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno())
def write_wheel(dest,row,cache=None):
    target=dest/row["filename"];need(not target.exists())
    existing=None if cache is None else cache/row["filename"]
    if existing is not None and (existing.exists() or existing.is_symlink()):
        verify_wheel(existing,row)
        fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"wb") as out,existing.open("rb") as src:
            while b:=src.read(65536):out.write(b)
            out.flush();os.fsync(out.fileno())
        verify_wheel(target,row);return "reused"
    url=exact_url(row);need(path_ok(url,row["filename"]))
    start=time.monotonic();n=0;h=hashlib.sha256()
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as out,opener().open(request(url,"application/octet-stream"),timeout=30) as resp:
        need(resp.status==200 and resp.geturl()==url and resp.headers.get("Content-Encoding","identity").lower()=="identity")
        lengths=resp.headers.get_all("Content-Length",[])
        if lengths:need(len(lengths)==1 and lengths[0].isdigit() and int(lengths[0])==row["size"])
        while b:=resp.read(65536):
            n+=len(b);need(n<=row["size"] and time.monotonic()-start<=120);h.update(b);out.write(b)
        need(n==row["size"] and h.hexdigest()==row["sha256"]);out.flush();os.fsync(out.fileno())
    verify_wheel(target,row);return "downloaded"
def review(rows):
    return enc(dict(format="reviewed-offline-cp311-linux-x86_64-wheels-v1",source_commit=SOURCE,
         independent_wheel_review_sha256=CATALOG_SHA,wheels=[{k:r[k] for k in ("name","version","filename","sha256","size")} for r in rows]))
def lock(rows):
    return "".join(f"{r['name']}=={r['version']} --hash=sha256:{r['sha256']}\n" for r in rows).encode()
def check(path,pin_value,dest):
    rows,b=catalog(path,pin_value);dest=directory(dest);wh=directory(dest/"wheelhouse")
    need({p.name for p in wh.iterdir()}=={r["filename"] for r in rows})
    for r in rows:verify_wheel(wh/r["filename"],r)
    rev=review(rows);need(file(dest/"review.json",65536,True)==rev and file(dest/"requirements-locked.txt",65536,True)==lock(rows)
          and file(dest/"catalog.json",128*1024,True)==b)
    need(set(p.name for p in dest.iterdir())=={"wheelhouse","catalog.json","review.json","requirements-locked.txt","receipt.json"})
    receipt=decode(file(dest/"receipt.json",4096,True))
    need(set(receipt)=={"format","catalog_sha256","review_sha256","lock_sha256","count","downloaded","reused","total_bytes","installed_nothing","provider_calls","containers_started"}
         and receipt["format"]=="PORTAL_WHEELHOUSE_VERIFIED_OFF" and receipt["catalog_sha256"]==CATALOG_SHA and receipt["review_sha256"]==sha(rev)
         and receipt["lock_sha256"]==sha(lock(rows)) and receipt["count"]==42 and receipt["reused"]+receipt["downloaded"]==42
         and receipt["total_bytes"]==35375693 and receipt["installed_nothing"] is True and receipt["provider_calls"]==receipt["containers_started"]==0)
    print("PORTAL_WHEELHOUSE_OFF_CHECK_OK "+sha(rev),flush=True)
def materialize(path,pin_value,cache,destination):
    rows,b=catalog(path,pin_value);dest=canonical(destination);directory(dest.parent);need(not dest.exists())
    previous=None if cache=="-" else directory(cache,False)
    dest.mkdir(mode=0o700);wh=dest/"wheelhouse";wh.mkdir(mode=0o700)
    # Bounded parallel public downloads. No retries, no alternate host, no install.
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda row:write_wheel(wh,row,previous),rows))
    # No review receipt on partial or failed fetch.
    rev=review(rows);put(dest/"catalog.json",b);put(dest/"review.json",rev);put(dest/"requirements-locked.txt",lock(rows))
    put(dest/"receipt.json",enc(dict(format="PORTAL_WHEELHOUSE_VERIFIED_OFF",catalog_sha256=CATALOG_SHA,review_sha256=sha(rev),lock_sha256=sha(lock(rows)),
        count=42,downloaded=results.count("downloaded"),reused=results.count("reused"),total_bytes=sum(r["size"] for r in rows),installed_nothing=True,provider_calls=0,containers_started=0)))
    check(path,pin_value,dest)
    print("PORTAL_WHEELHOUSE_42_OFF_REVIEW_READY "+sha(rev)+" REUSED="+str(results.count("reused"))+" DOWNLOADED="+str(results.count("downloaded")),flush=True)
def main(a):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__)
    os.umask(0o077)
    if len(a)==1:print("PORTAL_WHEEL_STAGING_OFF_NO_INSTALL_NO_PROVIDER");return
    if len(a)==6 and a[1]=="--materialize":materialize(*a[2:])
    elif len(a)==5 and a[1]=="--check":check(*a[2:])
    else:raise ValueError("HOLD")
if __name__=="__main__":
    try:main(sys.argv)
    except BaseException:print("PORTAL_WHEEL_STAGING_HOLD_NO_INSTALL_NO_PROVIDER",flush=True);raise SystemExit(78) from None
