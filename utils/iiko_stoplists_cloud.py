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
AUTH = "/api/1/access_token"  # existing legacy boundary
AUTH_V2 = "/api/v2/access_token"
PLAN_ENV = "WOKKER_IIKO_STOPLIST_CLOUD_PLAN"
KEY_ENV = "WOKKER_IIKO_STOPLIST_CLOUD_API_LOGIN"
AUTH_MODE_ENV = "WOKKER_IIKO_STOPLIST_CLOUD_AUTH_VERSION"
REUSE_ROSTER_ENV = "WOKKER_IIKO_STOPLIST_CLOUD_REUSE_ROSTER"
V2_ENV = {"appId":"WOKKER_IIKO_STOPLIST_CLOUD_APP_ID",
          "clientSecret":"WOKKER_IIKO_STOPLIST_CLOUD_CLIENT_SECRET",
          "apiKey":"WOKKER_IIKO_STOPLIST_CLOUD_API_KEY"}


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


def fingerprints_v2(values, serialized_plan, binding):
    """Owner-only HMAC; the complete dedicated v2 credential is bound.
    v1 hashes cannot authorize v2, even if apiLogin and apiKey are identical.
    """
    if (type(values) is not dict or set(values) != set(V2_ENV)
            or any(type(v) is not str or not v or len(v)>4096 or not v.isascii()
                   or any(c.isspace() or ord(c)<33 or ord(c)==127 for c in v)
                   for v in values.values())):
        raise Refused("cloud_scope_unqualified")
    canonical=json.dumps(values,sort_keys=True,separators=(",",":"))
    return _digest("cloud-v2-credential",canonical,binding), _digest("cloud-plan-v1",serialized_plan,binding)


def _auth_config(raw, binding,*,inspection_company=False):
    # Existing unversioned configuration remains legacy v1; new integrations
    # explicitly select v2 and never fall back to v1 on a provider error.
    version=os.getenv(AUTH_MODE_ENV,"v1")
    legacy=os.getenv(KEY_ENV,"")
    values={k:os.getenv(name,"") for k,name in V2_ENV.items()}
    shared_company=shared.company_key_mode() or inspection_company
    reuse=os.getenv(REUSE_ROSTER_ENV,"0")
    if reuse not in ("0","","1"):
        raise Refused("cloud_scope_unqualified")
    if reuse=="1":
        # Explicit owner-qualified reuse, not copying a token or discovering
        # credentials. The current one-account gate may coordinate this only
        # when the existing WOKKER consumers use the same common key.
        if not shared_company or version!="v2" or legacy or any(values.values()):
            raise Refused("cloud_scope_unqualified")
        values=shared._credentials("roster")
    if version=="v1" and not any(values.values()) and not shared_company:
        fp,plan_fp=fingerprints(legacy,raw,binding)
        return (AUTH,{"apiLogin":legacy}),fp,plan_fp
    if version=="v2" and not legacy:
        # Do not silently duplicate the active Sales/roster key. An isolated
        # service may not have those credentials; its separate owner grant
        # still has to attest the actual independent key and quota.
        matches=[hmac.compare_digest(values["apiKey"].encode(),other.encode())
                 for other in (os.getenv("IIKO_CLOUD_API_KEY","").strip(),
                               os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_API_KEY","").strip()) if other]
        if (shared_company and not all(matches)) or (not shared_company and any(matches)):
            raise Refused("cloud_scope_unqualified")
        fp,plan_fp=fingerprints_v2(values,raw,binding)
        return (AUTH_V2,values),fp,plan_fp
    raise Refused("cloud_scope_unqualified")


def _unique_plan_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError()
        result[key]=value
    return result


def _scope_config(now,*,inspection_company=False):
    """Validate immutable local configuration, no database or provider I/O."""
    raw=os.getenv(PLAN_ENV,"")
    if len(raw.encode())>65536:
        raise Refused("cloud_scope_unqualified")
    try:
        # Exact grant hashes raw config bytes: no caller-supplied plan accepted.
        value=json.loads(raw,object_pairs_hook=_unique_plan_object)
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
        authorization,fp,plan_fp=_auth_config(raw,os.getenv("WOKKER_IIKO_SHARED_ADMISSION_BINDING_KEY",""),inspection_company=inspection_company)
        return a,plan,authorization,fp,plan_fp
    except Exception:
        raise Refused("cloud_scope_unqualified") from None


def _config(now):
    if not enabled():
        raise Refused("disabled")
    try:
        a,plan,authorization,fp,plan_fp=_scope_config(now)
        binding=os.getenv("WOKKER_IIKO_SHARED_ADMISSION_BINDING_KEY","")
        common=(shared.company_key_fingerprint(authorization[1]["apiKey"],binding) if shared.company_key_mode() else None)
        reused=(shared.credential_fingerprint(authorization[1],binding)
                if os.getenv(REUSE_ROSTER_ENV)=="1" else None)
        store=shared.Store(os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DSN",""),
            os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DB",""),a,fp,cloud_plan=plan_fp,lane="stoplists",
            company_key=common,reused_roster=reused)
        gate=GateCore(store,fixture_only=False,enabled=enabled)
        proof=source.BrokerProof(a.account,*(uuid5(a.account,x) for x in ("dictionaries","pos_availability","stoplists")),
                                 plan,True,True)
        return a,plan,proof,authorization,fp,plan_fp,gate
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
        a,plan,proof,authorization,fp,pfp,gate=_config(source._aware(clock()))
        reuse=os.getenv(REUSE_ROSTER_ENV,"0")
        async with _session_factory(timeout=aiohttp.ClientTimeout(total=15),trust_env=False,
                                    auto_decompress=False) as session:
            def ensure_current():
                aa,pp,_,_,f,p,_=_config(source._aware(clock()))
                if (aa,pp,f,p)!=(a,plan,fp,pfp) or os.getenv(REUSE_ROSTER_ENV,"0")!=reuse:
                    raise Refused("authority_changed")
            ensure_current()
            auth_path,auth_payload=authorization
            auth=await _admitted(gate,a,auth_path,auth_payload,None,session)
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


def provider_observation(batch, *, now):
    """Aggregate observation of the returned provider snapshot only.
    No source proof, event, last-good state or publication may be inferred.
    """
    result={"status":batch.status,"expected_groups":batch.expected,
            "provider_observed_at":None,"provider_empty_groups":0,
            "provider_nonempty_groups":0,"provider_stop_entries":0,
            "provider_limited_entries":0,"provider_unverified_groups":batch.expected,
            "pos_freshness_proven":0,"pos_freshness_hold_groups":batch.expected,
            "publication_allowed":False}
    if (batch.status!="freshness_unverified" or type(batch.snapshot) is not source.Snapshot
            or batch.freshness_proven!=0):
        return result
    snapshot=batch.snapshot
    try:
        # Age here constrains this received response, not the age of POS data.
        source.reconcile_inputs(snapshot,(),current_plan=snapshot.authority_plan,now=now)
        groups=dict(snapshot.groups)
        candidates=set(snapshot.terminal_candidates)
        expected=set(snapshot.authority_plan.expected_scopes)
        if (len(groups)!=len(snapshot.groups) or len(expected)!=batch.expected
                or len(candidates)!=batch.candidates or candidates-expected
                or candidates-set(groups) or any(groups[scope] is None for scope in candidates)):
            raise ValueError()
        entries=[entry for scope in candidates for entry in groups[scope]]
        empty=sum(not groups[scope] for scope in candidates)
        result.update(provider_observed_at=snapshot.observed_at.isoformat(),
            provider_empty_groups=empty,provider_nonempty_groups=len(candidates)-empty,
            provider_stop_entries=sum(e.status=="STOP" for e in entries),
            provider_limited_entries=sum(e.status=="LIMITED" for e in entries),
            provider_unverified_groups=len(expected-candidates))
    except Exception:
        # A stale/malformed snapshot cannot even qualify the provider display.
        result["status"]="provider_observation_unavailable"
    return result


async def qualification(*, clock=lambda:datetime.now(timezone.utc), _session_factory=aiohttp.ClientSession):
    batch=await acquire(clock=clock,_session_factory=_session_factory)
    return provider_observation(batch,now=source._aware(clock()))


if __name__=="__main__":
    # Explicit invocation only. The operator must supply the independently
    # authorized immutable grant and flags; no scheduled registration.
    print(json.dumps(asyncio.run(qualification()),sort_keys=True))
