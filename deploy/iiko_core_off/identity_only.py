"""Separate metadata-only admission on exact #980 installed core; no OLAP.
This does not modify or weaken the six-request #977 contract. Durable attempts
are retained; #977 cannot run on the nonempty ledger without a later reviewed
continuation protocol.
"""
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import json
import logging
import os
from pathlib import Path
import re
import sys
from time import monotonic

from contract import (need, private, decode, digest, exact, ref, fresh, hexvalue, uid,
                      utc, absolute, public_ca, UnixStore, credentials_match, DB, SHA)
import qualifier
from scripts import check_iiko_sales_access as access
from utils import iiko_sales, iiko_shared_admission as admission
from utils.modular_iiko_collector import mapping_digest
from utils.modular_iiko_kernel import Scope

AUTH, TREE = qualifier.AUTH, qualifier.TREE
PATHS = (AUTH, TREE)
LIMITS = (2, 600, 60, 1000)


@dataclass(frozen=True)
class IdentityArm:
    path: Path
    pin: str
    scope: Scope
    card: iiko_sales.RestaurantCard
    expires: datetime
    fingerprint: str
    company_fingerprint: str
    binding_path: Path
    binding_pin: str
    ca_path: str
    ca_pin: str
    socket_dir: Path
    port: int
    socket_identity: tuple
    db_oid: int
    limits: tuple
    state_dir: Path

    def current(self):
        need(load(self.path, self.pin) == self)


def load(path, pin, now=None):
    now = now or datetime.now(timezone.utc)
    m = decode(private(path, pin))
    exact(m, "version mode account revision card expires_at cutover authority provider gate consent binding state_dir")
    need(m["version"] == 1 and m["mode"] == "single_point_identity_only")
    account, revision = uid(m["account"]), uid(m["revision"])
    expires = utc(m["expires_at"])
    need(now < expires <= now + timedelta(minutes=10))
    c = m["card"]; exact(c, "key name code digest")
    need(all(type(c[k]) is str and 0 < len(c[k]) <= 200 and c[k] == c[k].strip() for k in ("key","name","code")))
    card = iiko_sales.RestaurantCard(c["key"], c["name"], c["code"])
    scope = Scope(account, revision, card.restaurant_key, mapping_digest(card))
    need(scope.mapping == hexvalue(c["digest"]))
    common = "checked_at expires_at account revision"
    cut = ref(m, "cutover")
    exact(cut, common+" legacy_deploy_sha replica_actual replica_desired integration_disconnected all_known_callers_fenced known_inflight_zero owner_no_known_external_callers unknown_external_callers_not_ruled_out quiet_since max_inflight_seconds fence_until evidence_sha256")
    need(SHA.fullmatch(cut["legacy_deploy_sha"]) is not None
         and type(cut["replica_actual"]) is int and cut["replica_actual"] == 0
         and type(cut["replica_desired"]) is int and cut["replica_desired"] == 0
         and all(cut[k] is True for k in ("integration_disconnected","all_known_callers_fenced","known_inflight_zero",
                  "owner_no_known_external_callers","unknown_external_callers_not_ruled_out"))
         and cut["max_inflight_seconds"] == 3600 and utc(cut["quiet_since"])+timedelta(hours=1) <= now
         and utc(cut["fence_until"]) >= expires)
    hexvalue(cut["evidence_sha256"])
    auth = ref(m, "authority")
    exact(auth, common+" mapping mapping_frozen active_not_office company_owner app_authorized identity_scope_verified credential_fingerprint company_fingerprint binding_sha256 evidence_sha256")
    need(auth["mapping"] == scope.mapping and all(auth[k] is True for k in ("mapping_frozen","active_not_office","company_owner","app_authorized","identity_scope_verified")))
    fp, company_fp = hexvalue(auth["credential_fingerprint"]), hexvalue(auth["company_fingerprint"])
    hexvalue(auth["evidence_sha256"])
    binding = m["binding"]; exact(binding, "path sha256")
    need(binding["sha256"] == hexvalue(auth["binding_sha256"]) and
         re.fullmatch(rb"[a-f0-9]{64}", private(binding["path"],binding["sha256"],128)))
    provider = ref(m, "provider")
    exact(provider, common+" origin official_source_verified exact_paths max_calls quota_policy_verified remaining_capacity_unknown account_seconds bucket_seconds lease_seconds ledger_limit ca_path ca_sha256 evidence_sha256")
    need(provider["origin"] == access.ORIGIN == "https://api-ru.iiko.services"
         and provider["exact_paths"] == list(PATHS) and provider["max_calls"] == 2
         and all(provider[k] is True for k in ("official_source_verified","quota_policy_verified","remaining_capacity_unknown")))
    limits = tuple(provider[k] for k in ("account_seconds","bucket_seconds","lease_seconds","ledger_limit"))
    need(limits == LIMITS and all(type(v) is int for v in limits))
    hexvalue(provider["evidence_sha256"]); public_ca(provider["ca_path"],provider["ca_sha256"])
    gate = ref(m, "gate")
    exact(gate, common+" dedicated_cluster peer_only no_tcp database socket_dir port device inode owner_uid database_oid evidence_sha256")
    need(all(gate[k] is True for k in ("dedicated_cluster","peer_only","no_tcp"))
         and gate["database"] == DB and type(gate["port"]) is int and 1024 <= gate["port"] <= 65535
         and all(type(gate[k]) is int and gate[k] > 0 for k in ("device","inode","owner_uid","database_oid")))
    hexvalue(gate["evidence_sha256"])
    socket_dir = absolute(gate["socket_dir"])
    meta = (socket_dir/f".s.PGSQL.{gate['port']}").lstat()
    import stat
    identity = (gate["device"],gate["inode"],gate["owner_uid"])
    need(stat.S_ISSOCK(meta.st_mode) and identity == (meta.st_dev,meta.st_ino,meta.st_uid))
    consent = ref(m, "consent")
    exact(consent, common+" cutover_sha authority_sha provider_sha gate_sha one_shot approved trusted_tty no_screen_recording two_call_residual_risk_accepted")
    need(all(consent[k] is True for k in ("one_shot","approved","trusted_tty","no_screen_recording","two_call_residual_risk_accepted"))
         and all(consent[k+"_sha"] == m[k]["sha256"] for k in ("cutover","authority","provider","gate")))
    for record in (cut, auth, provider, gate, consent):
        need(record["account"] == str(account) and record["revision"] == str(revision))
        fresh(record,now,expires)
    return IdentityArm(absolute(str(path)),hexvalue(pin),scope,card,expires,fp,company_fp,
          absolute(binding["path"]),binding["sha256"],provider["ca_path"],provider["ca_sha256"],
          socket_dir,gate["port"],identity,gate["database_oid"],limits,absolute(m["state_dir"]))


class IdentityStore(UnixStore):
    def final(self):
        self.locked()
        conn = self._connect()
        try:
            conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
            with conn, conn.cursor() as cur:
                self.verify(cur,False)
                cur.execute("SELECT active AND owner IS NULL AND NOT held FROM wokker_iiko_admission.account")
                need(cur.fetchall() == [(True,)])
                cur.execute("SELECT lane,method,state,limited_recorded FROM wokker_iiko_admission.attempt ORDER BY method")
                need(cur.fetchall() == [("sales",p,"complete",False) for p in sorted(PATHS)])
        finally:
            conn.close()


class IdentityBoundary(qualifier.Boundary):
    def validate(self, path, payload, token):
        self.arm.current()
        need(not self.failed and self.calls < 2 and PATHS[self.calls] == path and monotonic()-self.started < 70)
        if path == AUTH:
            need(token is None and type(payload) is dict and payload == self.values)
        else:
            admission._bind_token(token,self.token_scope)
            need(payload == {})

    def open(self, request, *, timeout):
        need(self.calls < 2)
        return super().open(request,timeout=timeout)


def match(tree, card):
    # Reuse actual adapter exact name+code and stable positive unique UUID.
    # No name-only fallback; do not retain or print any other department.
    department, unique_name = iiko_sales._department_match(tree, *card.identity)
    need(unique_name is True and department is not None)
    uid(department)
    return department


def stage(arm, department):
    arm.current()
    raw = json.dumps({"format":"IDENTITY_ONLY_NOT_PUBLISHED", "arm_sha256":arm.pin,
         "account":str(arm.scope.account),"revision":str(arm.scope.revision),
         "mapping":arm.scope.mapping,"department":department,"observed_at":datetime.now(timezone.utc).isoformat()},
         sort_keys=True,separators=(",",":")).encode()
    fd = os.open(arm.state_dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        tmp = os.open(".identity.tmp",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        with os.fdopen(tmp,"wb") as file:
            file.write(raw); file.flush(); os.fsync(file.fileno())
        os.link(".identity.tmp","identity.json",src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
        os.unlink(".identity.tmp",dir_fd=fd); os.fsync(fd)
    finally:
        os.close(fd)
    return digest(raw)


def preflight(path, pin):
    qualifier.check_env()
    arm = load(path,pin)
    qualifier.secure_local(arm)
    need(not any(arm.state_dir.iterdir()))
    IdentityStore(arm).preflight()
    return arm


def qualify(arm, values):
    qualifier.check_env(); qualifier.secure_local(arm); credentials_match(arm,values)
    arm.current()
    store = IdentityStore(arm)
    with store.batch():
        store.preflight()
        need(not any(arm.state_dir.iterdir()))
        fd = os.open(arm.state_dir/"single-use.lock",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        os.close(fd)
        boundary = IdentityBoundary(arm,store,values)
        try:
            with qualifier.local_admission(boundary):
                token = access.report_token(access.iiko_request(boundary,0,values,timeout=15))
                tree = access.iiko_request(boundary,4,{},token,timeout=15)
                need(not boundary.failed and boundary.calls == 2)
                department = match(tree,arm.card)
                del tree, token
                store.final()
                return stage(arm,department)
        finally:
            admission._TOKENS.clear()
            boundary.values.clear()


def prompt_and_run(arm):
    logging.disable(logging.CRITICAL)
    print("IDENTITY_LOCAL_GATE_OK_ENTER_OWNER_CREDENTIALS",flush=True)
    values = qualifier.read_owner()
    try:
        proof = qualify(arm,values)
    finally:
        values.clear()
    print("IDENTITY_ONLY_MATCH_STAGED_NO_REPORT",proof,flush=True)
    return 0
