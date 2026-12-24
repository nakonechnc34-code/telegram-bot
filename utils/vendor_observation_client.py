"""TLS-only transport to the WOKKER server, never directly to Telegram."""
import json
import re
from urllib.request import Request,build_opener,HTTPRedirectHandler

BASE="https://wokkeruser.ru/api/internal/vendor-order-observation"
class TransportError(RuntimeError): pass
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise TransportError("redirect_blocked")

class ObservationTransport:
    def __init__(self,token):
        if not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",token):
            raise TransportError("invalid_token")
        self._header="WokkerVendorObservation "+token
        self._opener=build_opener(NoRedirect())
    def post(self,operation,data):
        if operation not in ("snapshot","dispatch"):raise TransportError("invalid_operation")
        try:
            request=Request(BASE+"/"+operation,data=json.dumps(data,ensure_ascii=False,allow_nan=False).encode("utf-8"),
                           headers={"Authorization":self._header,"Content-Type":"application/json"},method="POST")
            with self._opener.open(request,timeout=35) as response:
                if response.status!=200:raise TransportError("server_rejected")
                raw=response.read(4097)
                if len(raw)>4096:raise TransportError("invalid_response")
                value=json.loads(raw)
            if operation=="snapshot":
                if (type(value) is not dict or set(value)!={"baseline","visible","queued"}
                    or type(value["baseline"]) is not bool
                    or any(type(value[x]) is not int or not 0<=value[x]<200 for x in ("visible","queued"))):
                    raise TransportError("invalid_response")
            elif type(value) is not dict or set(value)!={"state"} or value["state"] not in ("sent","unconfirmed","suppressed","empty"):
                raise TransportError("invalid_response")
            return value
        except Exception:
            # Do not log request, URL arguments, token, orders or provider body.
            raise TransportError("server_unavailable_or_unconfirmed") from None
