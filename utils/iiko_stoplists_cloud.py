"""Owner-bound, OFF by default iikoCloud batch source. No runtime registration.

All five requests use the same durable account gate as Sales and roster.
The preflight is read-only at provider/business level; admission ledger writes
are essential. It does NOT generate freshness proof or publish anything.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import hmac
import json
import os
from uuid import uuid5

import aiohttp

from utils import iiko_shared_admission as shared
from utils.iiko_shared_admission_core import Authority, GateCore
from utils import iiko_stoplists_adapter as source

FLAG = "WOKKER_IIKO_STOPLIST_CLOUD_READ"
ROOT = "https://api-ru.iiko.services"
AUTH = "/api/1/access_token"
PLAN_ENV = "WOKKER_IIKO_STOPLIST_CLOUD_PLAN"
KEY_ENV = "WOKKER_IIKO_STOPLIST_CLOUD_API_LOGIN"


def enabled():
    return shared.enabled() and os.getenv(FLAG) == "1"


class Refused(Exception):
    pass


class ProviderError(Exception):
    def __init__(self, status=0, retry=None):
        self.status, self.retry = status, retry


def _digest(domain, value, binding):
    if type(binding) is not str or len(binding)<32:
        raise Refused("cloud_scope_unqualified")
    return hmac.new(binding.encode(), (domain+"\0"+value).encode(),sha256).hexdigest()


def fingerprints(login, serialized_plan, binding):
    """Owner-only provisioning helper; returns HMACs, not credentials."""
    if type(login) is not str or not login or len(login)>512 or not login.isascii() or any(c.isspace() or ord(c)<33 or ord(c)==127 for c in login):
        raise Refused("cloud_scope_unqualified")
    return _digest("cloud-login-v1",login,binding), _digest("cloud-plan-v1",serialized_plan,binding)


def _config(now):
    if not enabled():
        raise Refused("disabled")
    raw=os.getenv(PLAN_ENV,"")
    login=os.getenv(KEY_ENV,"")
    if len(raw.encode())>65536:
        raise Refused("cloud_scope_unqualified")
    try:
        # Exact grant hashes raw config bytes: no caller-supplied plan accepted.
        value=json.loads(raw)
        if set(value)!={"organizations","groups","valid_until"}:
            raise ValueError()
        a=Authority(shared._id("WOKKER_IIKO_SHARED_ADMISSION_SCOPE"),shared._id("WOKKER_IIKO_SHARED_ADMISSION_REVISION"),False,True,True)
        plan=source.Plan(tuple(tuple(x) for x in value["organizations"]),
            tuple(source.Scope(*x) for x in value["groups"]),str(a.revision),
            datetime.fromisoformat(value["valid_until"]))
        if (not plan.valid(now) or not plan.expected_scopes
            or set(dict(plan.organizations))!={s.organization_id for s in plan.expected_scopes}
            or len(set(dict(plan.organizations).values()))!=len(plan.organizations)):
            raise ValueError()
        fp,plan_fp=fingerprints(login,raw,os.getenv("WOKKER_IIKO_SHARED_ADMISSION_BINDING_KEY",""))
        store=shared.Store(os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DSN",""),
            os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DB",""),a,fp,cloud_plan=plan_fp)
        gate=GateCore(store,fixture_only=False,enabled=enabled)
        proof=source.BrokerProof(a.account,*(uuid5(a.account,x) for x in ("dictionaries","pos_availability","stoplists")),
                                 plan,True,True)
        return a,plan,proof,login,fp,plan_fp,gate
    except Exception:
        raise Refused("cloud_scope_unqualified") from None


async def _http(session,path,body,token):
    headers={"Accept":"application/json","Accept-Encoding":"identity"}
    if token is not None:
        shared._token_digest(token)
        headers["Authorization"]="Bearer "+token
    async with session.post(ROOT+path,json=body,headers=headers,allow_redirects=False) as response:
        if response.status!=200:
            retry=response.headers.get("Retry-After","")
            seconds=int(retry) if retry.isascii() and retry.isdigit() and len(retry)<=8 else None
            raise ProviderError(response.status,seconds)
        if response.headers.get("Content-Encoding","identity").lower()!="identity":
            raise ProviderError()
        if response.headers.get("Content-Type","").split(";",1)[0].strip().lower()!="application/json":
            raise ProviderError()
        buf=bytearray()
        async for part in response.content.iter_chunked(65536):
            if len(buf)+len(part)>source.MAX_BYTES:
                raise ProviderError()
            buf.extend(part)
        if not buf:
            raise ProviderError()
        data=json.loads(buf)
        if type(data) is not dict:
            raise ProviderError()
        return data


async def _admitted(gate,a,path,body,token,session):
    p=await shared._claim_async(gate,a,"stoplists",path)
    try:
        data=await _http(session,path,body,token)
    except BaseException as e:
        try:
            status=e.status if type(e) is ProviderError else 0
            outcome="limited" if status==429 else "denied" if status in (401,403) else "unknown"
            done=await asyncio.shield(asyncio.to_thread(gate.finish,a,p,outcome,
                retry_after=e.retry if status==429 else None))
            if done not in ("complete","limited","uncertain"):
                raise Refused("completion_unconfirmed")
        except Exception:
            raise Refused("completion_unconfirmed") from None
        if isinstance(e,asyncio.CancelledError):
            raise
        raise Refused("rate_limited" if status==429 else "permission_denied" if status in (401,403) else "unavailable") from None
    if await asyncio.to_thread(gate.finish,a,p,"complete")!="complete":
        raise Refused("completion_unconfirmed")
    return data


@dataclass(frozen=True)
class Batch:
    status: str
    expected: int=0
    candidates: int=0
    freshness_proven: int=0
    snapshot: source.Snapshot | None=None


async def acquire(*, clock=lambda:datetime.now(timezone.utc), _session_factory=aiohttp.ClientSession):
    """Exactly one configured batch; no arbitrary endpoint, credentials or plan
    input. A complete parse is still NOT source freshness proof.
    """
    if not enabled():
        return Batch("disabled")
    try:
        a,plan,proof,login,fp,pfp,gate=_config(source._aware(clock()))
        async with _session_factory(timeout=aiohttp.ClientTimeout(total=15),trust_env=False,
                                    auto_decompress=False) as session:
            def ensure_current():
                aa,pp,_,_,f,p,_=_config(source._aware(clock()))
                if (aa,pp,f,p)!=(a,plan,fp,pfp):
                    raise Refused("authority_changed")
            ensure_current()
            auth=await _admitted(gate,a,AUTH,{"apiLogin":login},None,session)
            token=auth.get("token")
            shared._token_digest(token)
            # Dedicated auth token only; never reuse Sales or roster token.
            step=source.start(plan,proof,enabled=True,clock=clock)
            state=step.state
            if state is None:
                raise Refused("cloud_scope_unqualified")
            for _ in range(4):
                if state.method is None:
                    break
                ensure_current()
                if not source._valid_state(state) or source._aware(clock())-state.started_at>source.MAX_RUN_AGE:
                    raise Refused("snapshot_stale")
                raw=await _admitted(gate,a,state.method.value,source._query(state),token,session)
                ensure_current()
                state=source._apply_reply(state,raw,source._aware(clock()))
                if (set(state.groups)|set(state.sleeping))-set(plan.expected_scopes):
                    return Batch("scope_changed",len(plan.expected_scopes))
            snap=state.snapshot
            if snap is None:
                return Batch("no_confirmed_groups",len(plan.expected_scopes))
            # Existing source reconciliation validates scope, structure and freshness.
            # Unapproved newly discovered groups or missing expected groups are not
            # silently re-mapped. No source freshness proof is created here.
            source.reconcile_inputs(snap,(),current_plan=plan,now=source._aware(clock()))
            expected=set(plan.expected_scopes)
            candidates=set(snap.terminal_candidates)
            if set(dict(snap.requested))!=expected:
                return Batch("scope_changed",len(expected),len(candidates&expected))
            return Batch("freshness_unverified",len(expected),len(candidates&expected),0,snap)
    except (Refused,shared.AdmissionBlocked) as e:
        return Batch(str(e))
    except Exception:
        return Batch("unavailable")


async def preflight(**kwargs):
    """Counts-only qualification; no snapshots, token, IDs or provider payload."""
    b=await acquire(**kwargs)
    return {"status":b.status,"expected_groups":b.expected,
            "candidate_groups":b.candidates,"freshness_proven":b.freshness_proven}

if __name__=="__main__":
    # Explicit invocation only. The operator must supply the independently
    # authorized immutable grant and flags; no scheduled registration.
    print(json.dumps(asyncio.run(preflight()),sort_keys=True))
