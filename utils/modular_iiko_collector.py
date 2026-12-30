"""Standalone collector boundary for synthetic qualification only.

No app startup, SQL provisioning, live credentials or provider opener.
Future production transport must be separately authorized and bound to the
existing shared admission Store, then the old caller cutover proven.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import os
import re
from time import monotonic
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler, Request

from scripts import check_iiko_sales_access as access
from utils import iiko_sales, iiko_shared_admission as admission
from utils.modular_iiko_kernel import Kernel, Scope, Observation, KnownFailure

ENABLE = "WOKKER_MODULAR_IIKO_COLLECTOR_ENABLED"
LEGACY_BOOLEAN_FLAGS = (
    "IIKO_SALES_ENABLE_NETWORK","IIKO_SALES_ENABLE_PILOT",
    iiko_sales.CARD_SYNC_ENV,iiko_sales.CARD_IMPORT_ENV,
    "IIKO_SALES_RATING_SYNC","IIKO_SALES_FAST_ALL",
    "WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED","WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED",
    "WOKKER_IIKO_ROSTER_WARMUP_ENABLED","WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED",
)
LEGACY_SCOPE_FLAGS = (iiko_sales.MAPPINGS_ENV,iiko_sales.PRESET_ENV,
                      iiko_sales.COMBINED_CHECKS_CARD_ENV,"IIKO_SALES_FAST_RESTAURANT_KEY")
_ALLOWED_PATHS = {access.CHECKS[i][0]: (3 if i==3 else 1) for i in (0,2,3,4)}


@dataclass(frozen=True)
class FixtureProof:
    scope: Scope
    observed_at: datetime
    legacy_quiescent: bool
    shared_verified: bool
    fixture_only: bool


def mapping_digest(card):
    if (type(card) is not iiko_sales.RestaurantCard
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}",card.restaurant_key)
            or not all(type(x) is str and 0<len(x)<=limit and x.strip()==x and x.isprintable()
                       for x,limit in ((card.name,150),(card.code,40)))):
        raise ValueError("unqualified_card")
    return hashlib.sha256(json.dumps([card.restaurant_key,card.name,card.code],
                                    separators=(",",":"),ensure_ascii=False).encode()).hexdigest()


def _ready(scope,card,proof,env):
    try:
        now=datetime.now(timezone.utc)
        return (env.get(ENABLE)=="1"
                and env.get("WOKKER_MODULAR_IIKO_COLLECTOR_FIXTURE")=="1"
                and env.get("WOKKER_IIKO_SHARED_ADMISSION_ENABLED")=="1"
                and env.get("WOKKER_IIKO_ACCOUNT_HOLD_ENABLED","") in ("","0")
                and all(env.get(k,"").lower() in ("","0","false") for k in LEGACY_BOOLEAN_FLAGS)
                and all(not env.get(k,"").strip() for k in LEGACY_SCOPE_FLAGS)
                and type(proof) is FixtureProof and proof.scope==scope
                and proof.fixture_only is True and proof.legacy_quiescent is True
                and proof.shared_verified is True and type(proof.observed_at) is datetime
                and proof.observed_at.utcoffset()==timedelta(0)
                and timedelta(0)<=now-proof.observed_at<=timedelta(seconds=30)
                and scope.restaurant==card.restaurant_key and scope.mapping==mapping_digest(card)
                and all(env.get(name)==value for (_,name),value in zip(access.CREDENTIALS,
                       ("fixture-app","fixture-secret","fixture-key"))))
    except (ValueError,TypeError,AttributeError):
        return False


class _Boundary:
    """No fallback opener. Only exact read paths while durable permit verified.

    The fixture may supply only a numeric loopback port. URLs, proxy,
    redirects and real hosts cannot be injected. A second metadata request
    is blocked before physical HTTP.
    """
    def __init__(self,scope,card,proof,port,permit_active):
        self.scope,self.card,self.proof=scope,card,proof
        self.port,self.permit_active=port,permit_active
        self.local=build_opener(ProxyHandler({}),access.NoRedirect())
        self.calls={}
        self.started=monotonic()
        self.denied=False

    def open(self,request,*,timeout):
        path=urlsplit(request.full_url).path
        if (not _ready(self.scope,self.card,self.proof,os.environ)
                or not admission.enabled()
                or request.full_url!=access.ORIGIN+path or request.get_method()!="POST"
                or path not in _ALLOWED_PATHS or self.calls.get(path,0)>=_ALLOWED_PATHS[path]
                or sum(self.calls.values())>=6 or not 0<timeout<=16
                or monotonic()-self.started+timeout>70
                or not self.permit_active(self.scope,path)):
            self.denied=True
            raise ValueError("collector_boundary_hold")
        self.calls[path]=self.calls.get(path,0)+1
        local=Request('http://127.0.0.1:'+str(self.port)+path,request.data,
                      dict(request.header_items()),method='POST')
        return self.local.open(local,timeout=timeout)


def _convert(scope,days,result):
    if type(result) is not dict or set(result)!=set(days):
        raise ValueError("unqualified_snapshot")
    payload={}
    for day,rows in result.items():
        converted=[]
        if type(rows) is not list or not rows:
            raise ValueError("unverified_empty")
        for r in rows:
            if (r.get("sale_date")!=day
                    or "iiko_payment_checks_rejected" in r
                    or not {"opening_hour","payment_method","total_amount",
                            "iiko_hour_checks_contribution","iiko_hour_discount_contribution",
                            "iiko_verified_payment_checks"}<=r.keys()):
                # This first pilot requires exact complete independent metrics.
                # Never replace last-good verified checks with unverified nulls.
                raise ValueError("unverified_metrics")
            converted.append({
                "hour":r["opening_hour"],"payment":r["payment_method"],
                "amount":r["total_amount"],"hour_checks":r["iiko_hour_checks_contribution"],
                "hour_discount":r["iiko_hour_discount_contribution"],
                "payment_checks":r["iiko_verified_payment_checks"],
            })
        payload[day]=converted
    return Observation(scope,datetime.now(timezone.utc),True,payload)


def run_fixture_once(kernel,scope,card,proof,*,port,permit_active):
    """Test harness only. A durable kernel claim precedes construction of the adapter."""
    if os.getenv(ENABLE)!="1":
        return "disabled"
    if (type(kernel) is not Kernel or not kernel.enabled
            or not _ready(scope,card,proof,os.environ) or not callable(permit_active)
            or type(port) is not int or not 1024<=port<=65535):
        return "unqualified"
    def adapter(active,days):
        boundary=_Boundary(active,card,proof,port,permit_active)
        try:
            result=iiko_sales.fetch_card_sales_range(
                card,*days,opener=boundary,with_metrics=True,with_channel_checks=True,
                stop_on_throttle=True,combined_channel_report=False)
        except access.ProbeHTTPError as exc:
            # Only a complete 429 is eligible for cooldown; real shared gate
            # already records Retry-After independently. No retry or fallback.
            if exc.status==429 and not boundary.denied:
                raise KnownFailure(limited=True) from None
            raise
        if boundary.denied:
            raise ValueError("collector_boundary_hold")
        return _convert(active,days,result)
    return kernel.run(scope,adapter)


def standalone_status(env=os.environ):
    """Deployable entrypoint remains inert. Never infer remote quiescence from env."""
    if env.get(ENABLE,"") in ("","0"):
        return "COLLECTOR_OFF_NO_PROVIDER_NO_DATABASE",0
    return "HOLD_COLLECTOR_REAL_CUTOVER_NOT_QUALIFIED",78
