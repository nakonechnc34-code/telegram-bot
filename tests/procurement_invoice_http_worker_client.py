"""Standard-library loopback-only worker client for synthetic rehearsal.

The Windows app can integrate this contract later. This does not claim OCR nor
write to the Windows offline queue, provider, or accounting system.
"""
import hashlib,json,re
from urllib.parse import urlsplit
from urllib.request import build_opener,ProxyHandler,HTTPRedirectHandler,Request

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class Worker:
    def __init__(self,endpoint,token):
        u=urlsplit(endpoint)
        if (u.scheme!="http" or u.hostname!="127.0.0.1" or not u.port
            or u.netloc!=f"127.0.0.1:{u.port}" or u.path or u.query or u.fragment
            or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}",token)):
            raise ValueError("isolated loopback fixture only")
        self.base=endpoint+"/_fixture_worker/invoices/";self.token=token
        self.opener=build_opener(ProxyHandler({}),NoRedirect())
    def _request(self,op,data,mime,limit):
        with self.opener.open(Request(self.base+op,data=json.dumps(data).encode(),method="POST",
            headers={"Authorization":"Bearer "+self.token,"Content-Type":"application/json"}),timeout=10) as r:
            if r.status!=200 or r.headers.get_content_type()!=mime:raise ValueError("unexpected response")
            raw=r.read(limit+1)
            if len(raw)>limit:raise ValueError("oversized response")
            return raw,r.headers
    def _json(self,op,data):
        raw,_=self._request(op,data,"application/json",131072)
        result=json.loads(raw)
        if result.get("posted") is not False:raise ValueError("not a fixture response")
        return result
    def poll(self):
        r=self._json("poll",{})
        if r.get("fixture") is not True:raise ValueError("not a fixture")
        return r["job"]
    def read(self,job):
        raw,heads=self._request("read",{k:job[k] for k in ("job_id","lease")},"image/png",1024)
        sha=hashlib.sha256(raw).hexdigest()
        if job["mime"]!="image/png" or job["byte_count"]!=len(raw) or job["sha256"]!=sha or heads.get("X-Content-SHA256")!=sha:
            raise ValueError("media mismatch")
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):raise ValueError("invalid signature")
        return raw
    def ack_needs_review(self,job):
        # No successful OCR claims are made by this bridge.
        return self._json("ack",{**{k:job[k] for k in ("job_id","lease")},"result":"needs_review"})["ack"]
