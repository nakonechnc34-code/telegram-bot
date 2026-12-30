"""Client only on isolated entry network, no host port."""
import hashlib,http.client,json,os,ssl,sys
from pathlib import Path
def main():
    verb=sys.argv[1]
    ca=Path("/fixture-ca.crt")
    if hashlib.sha256(ca.read_bytes()).hexdigest()!=os.getenv("IW_FIXTURE_CA_SHA256"): raise RuntimeError("CA pin")
    ctx=ssl.create_default_context(cafile=str(ca)); ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    paths={"ready":"/readyz","home":"/fixture/home","sales":"/fixture/sales","unauth":"/fixture/sales","forged":"/fixture/sales","direct":"/read","wrong_host":"/readyz"}
    headers={} if verb in ("ready","unauth") else {"Cookie":"fixture_session=synthetic-only"}
    if verb=="forged": headers["X-Fixture-Lane"]="sales"
    if verb=="wrong_host": headers["Host"]="wrong.invalid"
    c=http.client.HTTPSConnection("portal-fixture.wokker.test",8443,context=ctx,timeout=8)
    try:
        c.request("GET",paths[verb],headers=headers); r=c.getresponse(); data=r.read(262145)
        if len(data)>262144: raise RuntimeError("fixture bound")
        print(json.dumps({"status":r.status,"body":json.loads(data)},ensure_ascii=False))
        if verb=="ready" and r.status!=200: raise RuntimeError("unready")
    finally: c.close()
if __name__=="__main__": main()
