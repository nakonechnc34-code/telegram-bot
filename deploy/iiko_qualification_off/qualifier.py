"""Single operator-arm; capture only, NEVER publication or recurring worker."""
import getpass
import json
import logging
import os
from pathlib import Path
import resource
import ssl
import stat
import subprocess as sp
import sys
import warnings
from datetime import datetime, timezone, timedelta
from time import monotonic
from contextlib import contextmanager
from urllib.request import build_opener, ProxyHandler, HTTPSHandler
from urllib.parse import urlsplit

from scripts import check_iiko_sales_access as access
from utils import iiko_sales, iiko_shared_admission as admission
from utils.modular_iiko_collector import _convert, LEGACY_BOOLEAN_FLAGS, LEGACY_SCOPE_FLAGS
from utils.modular_iiko_kernel import _normalize
from utils.iiko_shared_admission_core import GateCore
from contract import need, load, credentials_match, public_ca, digest, PATHS, FIELDS, UnixStore, private, absolute

AUTH,TREE,META,OLAP=PATHS[:4]

def check_env():
    need(not any(k.startswith(("IIKO_","WOKKER_IIKO_","WOKKER_MODULAR_IIKO_","PG"))
                 for k in os.environ))
    need(not any(os.environ.get(k) for k in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy","SSLKEYLOGFILE")))
    need(all(not os.environ.get(k) for k in LEGACY_BOOLEAN_FLAGS+LEGACY_SCOPE_FLAGS))

def secure_local(arm):
    need(os.getuid()>0)
    meta=arm.state_dir.lstat()
    need(stat.S_ISDIR(meta.st_mode) and meta.st_uid==os.getuid() and stat.S_IMODE(meta.st_mode)==0o700)
    need(sp.check_output(["/usr/bin/findmnt","-n","-o","FSTYPE","--target",str(arm.state_dir)]).strip()==b"tmpfs")
    need(len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))

def read_owner():
    with open("/dev/tty","rb",buffering=0) as tty:
        need(os.isatty(0) and os.isatty(1) and os.isatty(2) and os.isatty(tty.fileno()))
        need(os.tcgetpgrp(tty.fileno())==os.getpgrp())
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            values={field:getpass.getpass(field+" (hidden): ",stream=sys.stderr)
                    for field,_ in access.CREDENTIALS}
    return values

class Boundary:
    def __init__(self,arm,store,values):
        self.arm,self.store,self.values=arm,store,dict(values)
        self.gate=GateCore(store,fixture_only=False,enabled=admission.enabled)
        self.token_scope=(arm.scope.account,arm.scope.revision,arm.fingerprint)
        ctx=ssl.create_default_context(cadata=public_ca(arm.ca_path,arm.ca_pin))
        need(ctx.check_hostname and ctx.verify_mode==ssl.CERT_REQUIRED)
        ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        self.opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ctx),access.NoRedirect())
        self.started=monotonic()
        self.calls=0
        self.failed=False

    def validate(self,path,payload,token):
        self.arm.current()
        need(not self.failed and self.calls<len(PATHS) and PATHS[self.calls]==path
             and monotonic()-self.started<70)
        if path==AUTH:
            need(token is None and type(payload) is dict and set(payload)==FIELDS and payload==self.values)
        else:
            admission._bind_token(token,self.token_scope)
            if path==TREE:
                need(payload=={})
            elif path==META:
                need(payload=={"reportType":"SALES"})
            else:
                need(type(payload) is dict and set(payload)=={"reportType","buildSummary","groupByRowFields","aggregateFields","filters"})
                start,end=self.arm.days
                expected=[dict(name=iiko_sales.DAY_FIELD,filterType="DateRange",periodType="CUSTOM",
                     **{"from":start.isoformat(),"to":(end+timedelta(days=1)).isoformat()},
                     includeLow=True,includeHigh=False),
                    dict(name=iiko_sales.DEPARTMENT_ID,filterType="IncludeValues",values=[self.arm.department])]
                groups,metrics=payload["groupByRowFields"],payload["aggregateFields"]
                need(payload["reportType"]=="SALES" and payload["buildSummary"] is False
                     and payload["filters"]==expected and type(groups) is list and type(metrics) is list
                     and groups[:2]==[iiko_sales.DAY_FIELD,iiko_sales.DEPARTMENT_ID]
                     and len(groups)==(3 if self.calls==4 else 4)
                     and len(metrics)==(1,3,2)[self.calls-3]
                     and metrics[0]==iiko_sales.NET_FIELD
                     and all(type(f) is str and iiko_sales.FIELD_NAME.fullmatch(f) for f in groups+metrics)
                     and len(set(groups+metrics))==len(groups+metrics))

    def prepare(self,lane,path,payload,token):
        need(lane=="sales")
        try:
            self.validate(path,payload,token)
        except Exception:
            self.failed=True
            raise admission.AdmissionBlocked("qualification_scope_hold") from None
        return self.gate,self.store.authority,self.token_scope,path==AUTH

    def open(self,request,*,timeout):
        path=urlsplit(request.full_url).path
        try:
            self.arm.current()
            need(not self.failed and self.calls<len(PATHS) and PATHS[self.calls]==path
                 and request.full_url==access.ORIGIN+path and request.get_method()=="POST"
                 and 0<timeout<=16 and monotonic()-self.started+timeout<=70
                 and datetime.now(timezone.utc)+timedelta(seconds=timeout)<self.arm.expires)
            self.store.active(path)
            self.calls+=1
            return self.opener.open(request,timeout=timeout)
        except BaseException:
            self.failed=True
            raise

def stage(arm,obs):
    arm.current()
    need(obs.scope==arm.scope and obs.complete is True and set(obs.rows)==set(arm.days))
    rows={}
    for day in arm.days:
        need(all(r["hour_checks"] is not None and r["hour_discount"] is not None and r["payment_checks"] is not None for r in obs.rows[day]))
        payload,hash_value=_normalize(obs.rows[day])
        rows[day.isoformat()]={"rows":json.loads(payload),"sha256":hash_value}
    result={"format":"STAGED_ONLY_NOT_PUBLISHED","arm_sha256":arm.pin,
            "account":str(arm.scope.account),"revision":str(arm.scope.revision),
            "restaurant":arm.scope.restaurant,"mapping":arm.scope.mapping,"department":arm.department,
            "observed_at":obs.observed_at.isoformat(),"days":rows}
    raw=json.dumps(result,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    need(len(raw)<600_000)
    directory=os.open(arm.state_dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        # Private tmpfs, no overwrite. A failed stage cannot be mistaken for
        # complete candidate.json; no auto cleanup or automatic retry.
        fd=os.open(".candidate.tmp",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory)
        with os.fdopen(fd,"wb") as file:
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        os.link(".candidate.tmp","candidate.json",src_dir_fd=directory,dst_dir_fd=directory,follow_symlinks=False)
        os.unlink(".candidate.tmp",dir_fd=directory)
        os.fsync(directory)
    finally:
        os.close(directory)
    return digest(raw)

@contextmanager
def local_admission(boundary):
    previous_prepare,previous_credentials=admission._prepare,access.credentials
    need(admission.FLAG not in os.environ)
    os.environ[admission.FLAG]="1"
    admission._prepare=boundary.prepare
    access.credentials=lambda *,interactive=False: dict(boundary.values)
    try:
        yield
    finally:
        access.credentials=previous_credentials
        admission._prepare=previous_prepare
        os.environ.pop(admission.FLAG,None)

def qualify(arm,values):
    check_env()
    secure_local(arm)
    credentials_match(arm,values)
    arm.current()
    store=UnixStore(arm)
    with store.batch():
        store.preflight()
        # One shot in this private directory; a fresh directory does not bypass
        # the durable nonempty gate ledger on a subsequent attempt.
        need(not any(arm.state_dir.iterdir()))
        fd=os.open(arm.state_dir/"single-use.lock",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        os.close(fd)
        boundary=Boundary(arm,store,values)
        # No credentials or binding key exported via environment/arguments.
        # This one-process seam preserves actual admission.claim/finish, native
        # token registry and provider adapter. No app or scheduler imported.
        access._manual_fields_cache=None
        with local_admission(boundary):
            try:
                result=iiko_sales.fetch_card_sales_range(
                    arm.card,*arm.days,opener=boundary,with_metrics=True,with_channel_checks=True,
                    stop_on_throttle=True,combined_channel_report=False)
                need(not boundary.failed and boundary.calls==6)
                obs=_convert(arm.scope,arm.days,result)
                arm.current()
                store.final()
                # Capture only after all durable provider completions and exact
                # independent hourly/payment metric reconciliation.
                return stage(arm,obs)
            finally:
                admission._TOKENS.clear()
                access._manual_fields_cache=None
                boundary.values.clear()

def fingerprint_only(binding_path,binding_pin,output):
    # Independent owner provisioning: no source connection or gate mutation.
    check_env()
    need(os.getuid()>0 and len(Path("/proc/swaps").read_text().splitlines())==1)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    binding=private(binding_path,binding_pin,128).decode("ascii")
    need(len(binding)==64 and all(c in "0123456789abcdef" for c in binding))
    output=absolute(output)
    meta=output.parent.lstat()
    need(stat.S_ISDIR(meta.st_mode) and meta.st_uid==os.getuid() and stat.S_IMODE(meta.st_mode)==0o700)
    values=read_owner()
    try:
        need(set(values)==FIELDS and all(v.isascii() and 1<=len(v)<=4096
             and all(33<=ord(c)<127 for c in v) for v in values.values()))
        result={"credential_fingerprint":admission.credential_fingerprint(values,binding),
                "company_fingerprint":admission.company_key_fingerprint(values["apiKey"],binding),
                "binding_sha256":binding_pin}
        fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"w") as file:
            json.dump(result,file,separators=(",",":"),sort_keys=True)
            file.flush()
            os.fsync(file.fileno())
    finally:
        values.clear()
    print("OWNER_FINGERPRINT_ONLY_NO_PROVIDER_NO_DATABASE",flush=True)

def main():
    if len(sys.argv)==1:
        print("COLLECTOR_QUALIFICATION_OFF_NO_PROVIDER_NO_DATABASE")
        return 0
    logging.disable(logging.CRITICAL)
    try:
        if len(sys.argv)==5 and sys.argv[1]=="--fingerprint":
            fingerprint_only(*sys.argv[2:])
            return 0
        if len(sys.argv)!=4 or sys.argv[1]!="--armed":
            return 78
        check_env()
        arm=load(sys.argv[2],sys.argv[3])
        secure_local(arm)
        # Read-only gate inspection before asking for credentials.
        UnixStore(arm).preflight()
        print("QUALIFICATION_PROOF_AND_LOCAL_GATE_OK",flush=True)
        values=read_owner()
        try:
            candidate=qualify(arm,values)
        finally:
            values.clear()
        print("QUALIFICATION_STAGED_ONLY",candidate,flush=True)
        return 0
    except BaseException:
        print("QUALIFICATION_HOLD_NO_PUBLICATION",flush=True)
        return 78

if __name__=="__main__":
    raise SystemExit(main())
