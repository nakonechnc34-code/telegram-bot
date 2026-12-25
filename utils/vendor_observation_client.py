"""TLS-only transport to the WOKKER server, never directly to Telegram."""
import json
import re
from datetime import datetime
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError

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
        if operation not in ("preflight","snapshot","next","dispatch"):raise TransportError("invalid_operation")
        if operation=="preflight" and data!={}:raise TransportError("invalid_preflight")
        try:
            request=Request(BASE+"/"+operation,data=json.dumps(data,ensure_ascii=False,allow_nan=False).encode("utf-8"),
                           headers={"Authorization":self._header,"Content-Type":"application/json"},method="POST")
            with self._opener.open(request,timeout=35) as response:
                if response.status!=200:raise TransportError("server_rejected")
                raw=response.read(4097)
                if len(raw)>4096:raise TransportError("invalid_response")
                value=json.loads(raw)
            if operation=="preflight":
                if value!={"state":"ready"}:raise TransportError("invalid_response")
            elif operation=="snapshot":
                if (type(value) is not dict or set(value)!={"baseline","visible","queued"}
                    or type(value["baseline"]) is not bool
                    or any(type(value[x]) is not int or not 0<=value[x]<200 for x in ("visible","queued"))):
                    raise TransportError("invalid_response")
            elif operation=="next":
                if value=={"state":"empty"}:return value
                if (type(value) is not dict or set(value)!={"state","observation_id","restaurant_key","order_number","rating","observed_at"}
                    or value["state"]!="ready" or type(value["observation_id"]) is not str or not re.fullmatch(r"[0-9a-f]{64}",value["observation_id"])
                    or type(value["restaurant_key"]) is not str or not 1<=len(value["restaurant_key"])<=100
                    or type(value["order_number"]) is not str or not re.fullmatch(r"[0-9]{6}-[0-9]{7}",value["order_number"])
                    or type(value["rating"]) is not int or not 1<=value["rating"]<=5
                    or type(value["observed_at"]) is not str or not 1<=len(value["observed_at"])<=40):
                    raise TransportError("invalid_response")
            elif type(value) is not dict or set(value)!={"state"} or value["state"] not in ("sent","unconfirmed","suppressed","empty"):
                raise TransportError("invalid_response")
            return value
        except HTTPError as exc:
            # Only the existing fixed receiver error codes are surfaced to
            # an explicit preflight. Never return arbitrary HTTP body text.
            if operation=="preflight":
                try:
                    raw=exc.read(129)
                    value=json.loads(raw) if len(raw)<=128 else None
                    if exc.code==403 and value=={"error":"forbidden"}:
                        raise TransportError("preflight_tls_or_host_unverified") from None
                    if exc.code==403 and value=={"error":"forbidden_or_not_ready"}:
                        raise TransportError("preflight_credential_or_context_unverified") from None
                    if exc.code==404 and value=={"error":"unavailable"}:
                        raise TransportError("preflight_disabled_or_unavailable") from None
                except TransportError:raise
                except Exception:pass
            raise TransportError("server_unavailable_or_unconfirmed") from None
        except Exception:
            # Do not log request, URL arguments, token, orders or provider body.
            raise TransportError("server_unavailable_or_unconfirmed") from None

def dispatch_body(candidate,observation,comment):
    """Attach text only to the exact pending order in the current complete snapshot."""
    try:
        if candidate["state"]!="ready" or observation["complete"] is not True:raise TransportError("match")
        a=datetime.fromisoformat(candidate["observed_at"].replace("Z","+00:00"))
        b=datetime.fromisoformat(observation["observed_at"].replace("Z","+00:00"))
        if a.tzinfo is None or b.tzinfo is None or a!=b:raise TransportError("match")
        rows=[x for x in observation["rows"] if x["restaurant_key"]==candidate["restaurant_key"]
            and x["visible_order_number"]==candidate["order_number"] and x["rating"]==candidate["rating"]
            and x["display_group_day"]==observation["through_date"]]
        if len(rows)!=1 or (comment is not None and (type(comment) is not str or len(comment)>8000)):
            raise TransportError("match")
        from utils.vendor_observation_outbox import clean_comment
        return {k:v for k,v in candidate.items() if k!="state"}|{"comment":clean_comment(comment)}
    except Exception:raise TransportError("comment_or_snapshot_not_verified") from None
