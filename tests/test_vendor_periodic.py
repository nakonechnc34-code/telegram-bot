"""Executable periodic reader + actual loopback mTLS staging; no live source."""
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import asyncio
import os
from pathlib import Path
import threading
from uuid import uuid4

import pytest
from scripts import vendor_periodic_reader as reader,vendor_periodic_listener as listener
from scripts import vendor_reverse_tls_listener as tls
from tests.vendor_reverse_snapshot_fixture import certificates,fingerprint,client_context
from utils import vendor_periodic_stage as stage,vendor_periodic_receiver as receiver
from utils import vendor_reverse_snapshot as wire,vendor_reverse_snapshot_worker as legacy
from utils.vendor_visible_robot import pack_observation

M={"point0":"Synthetic point 0","point1":"Synthetic point 1"}
T=datetime(2026,12,26,10,tzinfo=timezone.utc)

def observation(stamp,n=1,rating=5):
    day=stamp.astimezone(stage.MOSCOW).date()
    raw=[{"order":f"Заказ № {day.strftime('%y%m%d')}-{i:07d}","address":M["point"+str(i%2)],
          "day":"Сегодня","rating":rating if i==1 else 2} for i in range(1,n+1)]
    return pack_observation(M,raw,len(raw),stamp,day-timedelta(days=1),day)

def permit(stamp):
    return {"version":stage.VERSION,"purpose":"read_only_stage","provider_permission_reference":"CI fixture, not provider authorization",
            "provider_allows_periodic_visible_read":True,"provider_allows_visible_comments":True,"until":(stamp+timedelta(days=1)).isoformat(),
            "point_count":len(M),"manifest_sha256":sha256(wire.encode(M)).hexdigest(),
            **dict(zip(("generation","binding","mapping"),(str(uuid4()) for _ in range(3))))}

class Clock:
    def __init__(self):self.stamp=T;self.seconds=0
    def now(self):return self.stamp
    def mono(self):return self.seconds
    def sleep(self,delay):self.seconds+=delay;self.stamp+=timedelta(seconds=delay)

class Browser:
    def __init__(self,fail=None):self.reads=0;self.comment_reads=0;self.fail=fail
    def read(self,mapping,clock,authorize=lambda:True):
        assert authorize()
        self.reads+=1
        if self.reads==self.fail:raise stage.Stop("activity_blocked")
        return observation(clock(),self.reads)
    def comment_state(self,mapping,snapshot,row):
        self.comment_reads+=1
        return "absent"

@contextmanager
def directories(tmp_path):
    a=tmp_path/"source";b=tmp_path/"receipt"
    a.mkdir(mode=0o700);b.mkdir(mode=0o700)
    fds=[os.open(x,os.O_RDONLY|os.O_DIRECTORY) for x in (a,b)]
    try:yield fds
    finally:
        for fd in fds:os.close(fd)

def test_permission_required_and_expired():
    value=permit(T)
    for wrong in (dict(value,provider_allows_periodic_visible_read=False),dict(value,point_count=14),
                  dict(value,manifest_sha256="0"*64),dict(value,until=T.isoformat())):
        with pytest.raises(stage.Stop):stage.grant(wire.encode(wrong),M,T)
    assert stage.grant(wire.encode(value),M,T)[2] is True

def test_periodic_executable_loop_failure_retains_last_and_no_comment_history(tmp_path):
    c=Clock();b=Browser(fail=3);raw=wire.encode(permit(T))
    cfg=lambda stamp:(M,stage.grant(raw,M,stamp))
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=3)==2
        assert b.reads==3 and c.seconds==600 and b.comment_reads==1
        h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        assert h["state"]=="stopped" and h["reason"]=="activity_blocked" and h["last_success"]==(T+timedelta(minutes=5)).isoformat()
        snap=wire.parse(stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid()),cfg(T)[1][0])
        assert snap.observation["visible_total"]==2
        assert "comment_states" not in snap.observation and not any("comment" in row for row in snap.observation["rows"])
        slot=listener.Slot(source,receipt,os.geteuid(),os.getegid(),cfg,c.now)
        assert slot.health()["state"]=="stopped"
        with pytest.raises(stage.Stop):slot.get()

def test_grant_revocation_stops_before_new_browser_read(tmp_path):
    c=Clock();b=Browser();raw=wire.encode(permit(T))
    def cfg(stamp):
        if c.seconds>=15:raise stage.Stop("permission_changed")
        return M,stage.grant(raw,M,stamp)
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=3)==2
        assert b.reads==1 and b.comment_reads==0
        h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        assert h["reason"]=="permission_changed" and h["last_success"]==T.isoformat()


def test_change_duplicate_and_restart_baseline():
    one=observation(T)
    later=observation(T+timedelta(seconds=300),2)
    assert len(stage.compare(M,one,later,T+timedelta(seconds=300))[0])==1
    with pytest.raises(stage.Stop,match="observation_changed"):
        stage.compare(M,one,observation(T+timedelta(seconds=300),1,2),T+timedelta(seconds=300))
    with pytest.raises(stage.Stop,match="observation_changed"):
        stage.compare(M,later,observation(T+timedelta(seconds=600),1),T+timedelta(seconds=600))
    assert stage.compare(M,one,observation(T+timedelta(days=1)),T+timedelta(days=1))==([],True)
    duplicate=dict(later,rows=later["rows"]+[later["rows"][0]],visible_total=3)
    with pytest.raises(stage.Stop):stage.compare(M,one,duplicate,T+timedelta(seconds=300))

def publish(source,pins,obs,now):
    raw=wire.envelope(pins,obs);stamp=stage.timestamp(obs["observed_at"])
    stage.publish(source,"latest.json",raw)
    stage.publish(source,"health.json",wire.encode(stage.health("healthy","healthy",now,stamp,obs["visible_total"],sha256(raw).hexdigest())))
    return raw

@contextmanager
def server(pki,slot):
    ctx=tls.context(True,pki/"client-ca.crt",pki/"server.crt",pki/"server.key")
    with tls.Server(("127.0.0.1",0),ctx,"127.0.0.1",fingerprint(pki)) as s:
        s.RequestHandlerClass=listener.Handler;s.slot=slot
        worker=threading.Thread(target=s.serve_forever,daemon=True);worker.start()
        try:yield s
        finally:s.shutdown();worker.join(5)

def test_actual_pinned_mtls_frozen_snapshot_ack_and_stale_health(tmp_path):
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));pins=cfg(T)[1][0]
    pki=certificates(tmp_path/"pki")
    with directories(tmp_path) as (source,receipt):
        first=publish(source,pins,observation(T),T)
        slot=listener.Slot(source,receipt,os.geteuid(),os.getegid(),cfg,c.now)
        with server(pki,slot) as peer:
            call=lambda path,method="GET",body=None,ctx=None:asyncio.run(legacy._exchange("127.0.0.1",peer.server_port,
                ctx or client_context(pki),method,path,body))
            assert call(wire.GET_PATH)==first
            assert wire.decode(call(stage.HEALTH_PATH))["state"]=="healthy"
            with pytest.raises(wire.PullError):call(wire.GET_PATH,ctx=client_context(pki,client="other"))
            c.sleep(200)
            second=publish(source,pins,observation(c.now(),2),c.now())
            assert call(wire.GET_PATH)==first  # frozen owner review across replacement
            with pytest.raises(wire.PullError):call(wire.ACK_PATH,"POST",wire.encode({"sha256":"0"*64}))
            assert call(wire.ACK_PATH,"POST",wire.encode({"sha256":sha256(first).hexdigest()}))==wire.ACK_BODY
            assert call(wire.GET_PATH)==second
            assert call(wire.ACK_PATH,"POST",wire.encode({"sha256":sha256(second).hexdigest()}))==wire.ACK_BODY
            assert call(wire.GET_PATH)==wire.EMPTY_BODY
            c.sleep(601)
            assert wire.decode(call(stage.HEALTH_PATH))["reason"]=="heartbeat_stale"
            with pytest.raises(wire.PullError):call(wire.GET_PATH)
        # Receipt survived separate listener instance; not an actual send receipt.
        assert listener.Slot(source,receipt,os.geteuid(),os.getegid(),cfg,c.now).acknowledged()==sha256(second).hexdigest()

def test_receiver_off_no_network(monkeypatch):
    monkeypatch.delenv(receiver.PREFIX+"TRANSPORT_ALLOWED",raising=False)
    assert asyncio.run(receiver.health())=={"available":False}
    assert receiver.config({}) is None


def order_permit(base,epoch,start=T):
    from utils import vendor_order_alert_proof as proof
    return {"version":proof.VERSION,"epoch":epoch,"not_before":start.isoformat(),
            "until":(start+timedelta(hours=1)).isoformat(),"base_grant_sha256":base[3].hex(),
            "provider_allows_comment_transfer":True,"provider_permission_reference":"CI fixture only"}


def test_order_proof_reader_and_actual_mtls_lease_no_raw_contacts(tmp_path):
    from utils import vendor_order_alert_proof as proof
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));pins=cfg(T)[1][0]
    epoch=str(uuid4());grant=order_permit(cfg(T)[1],epoch)
    current=[wire.encode(grant)]
    def read_alert(base,stamp):return proof.permission(current[0],base,stamp)
    class ProofBrowser(Browser):
        def comment_evidence(self,mapping,snapshot,row,stamp):
            self.comment_reads+=1
            return proof.evidence(row,"Хорошо. test@example.net +79991234567 https://example.net" if row["visible_order_number"].endswith("0000002") else None,stamp)
    b=ProofBrowser();pki=certificates(tmp_path/"pki")
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=3,
                    read_alert_config=read_alert)==0
        assert b.comment_reads==3
        snap=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(snap,pins).observation
        protected=stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
        parsed=proof.parse(protected,obs,snap,epoch,c.now(),T)
        assert sorted(x["state"] for x in parsed.values())==["absent","visible"]
        assert b"test@example.net" not in protected and b"79991234567" not in protected and b"https://example.net" not in protected
        assert not any("comment" in row for row in obs["rows"]) and len(parsed)==2
        slot=listener.Slot(source,receipt,os.geteuid(),os.getegid(),cfg,c.now,read_alert)
        with server(pki,slot) as peer:
            call=lambda path,method="GET",body=None,ctx=None:asyncio.run(legacy._exchange("127.0.0.1",peer.server_port,
                ctx or client_context(pki),method,path,body))
            with pytest.raises(wire.PullError):call(proof.PATH)
            assert call(wire.GET_PATH)==snap and call(proof.PATH)==protected
            with pytest.raises(wire.PullError):call(proof.PATH,ctx=client_context(pki,client="other"))
            c.sleep(100)
            later_obs=observation(c.now(),4);later=wire.envelope(pins,later_obs)
            next_proofs=proof.carry(obs,later_obs,parsed,c.now())
            next_row=next(x for x in later_obs["rows"] if proof.key(x) not in {proof.key(y) for y in obs["rows"]})
            next_proofs.append(proof.evidence(next_row,None,c.now()))
            later_proof=proof.build(later,epoch,next_proofs)
            stage.publish(source,proof.FILE,later_proof)
            publish(source,pins,later_obs,c.now())
            assert call(wire.GET_PATH)==snap and call(proof.PATH)==protected
            current[0]=wire.encode(dict(grant,provider_allows_comment_transfer=False))
            with pytest.raises(wire.PullError):call(proof.PATH)
            assert slot.acknowledged() is None
            current[0]=wire.encode(grant)
            assert call(wire.ACK_PATH,"POST",wire.encode({"sha256":sha256(snap).hexdigest()}))==wire.ACK_BODY
            with pytest.raises(wire.PullError):call(proof.PATH)
            assert call(wire.GET_PATH)==later and call(proof.PATH)==later_proof
            c.sleep(201)
            assert wire.decode(call(stage.HEALTH_PATH))["state"]=="healthy"
            trimmed=proof.parse(call(proof.PATH),later_obs,later,epoch,c.now(),T)
            assert len(trimmed)==2 and all(x["state"]=="absent" for x in trimmed.values())
        # A stopped/expired grant or tampered row cannot reappear as proof.
        for change in (dict(grant,base_grant_sha256="0"*64),dict(grant,provider_allows_comment_transfer=False)):
            with pytest.raises(stage.Stop):proof.permission(wire.encode(change),cfg(c.now())[1],c.now())
        bad=wire.decode(protected);bad["proofs"][0]["comment"]="raw@example.net";bad["proofs"][0]["state"]="visible"
        with pytest.raises(stage.Stop):proof.parse(wire.encode(bad),obs,snap,epoch,c.now(),T)
        proof.discard(source)
        with pytest.raises(FileNotFoundError):stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())


def test_cutover_reread_only_authorized_current_items_actual_mtls(tmp_path):
    from utils import vendor_order_alert_proof as proof,vendor_cutover_recovery_wire as recovery
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));base=cfg(T)[1];pins=base[0]
    epoch=str(uuid4());grant=order_permit(base,epoch)
    alert_cfg=lambda b,stamp:proof.permission(wire.encode(grant),b,stamp)
    card=observation(T)["rows"][0]
    item={k:card[k] for k in ("restaurant_key","visible_order_number","display_group_day","rating")} | {"binding_revision":str(uuid4())}
    g={"version":recovery.VERSION,"receipt":str(uuid4()),"epoch":epoch,"not_before":T.isoformat(),
       "until":(T+timedelta(minutes=30)).isoformat(),"feed_observed_at":(T-timedelta(seconds=20)).isoformat(),
       "pins":list(pins),"route_sha256":"a"*64,"items":[item]}
    current=[wire.encode(g)]
    r_cfg=lambda b,a,stamp:recovery.manifest(current[0],b,a,stamp)
    class RecoverBrowser(Browser):
        def __init__(self):super().__init__();self.checked=[]
        def comment_evidence(self,mapping,snapshot,row,stamp):
            self.checked.append(proof.key(row));return proof.evidence(row,"Проверено test@example.net",stamp)
    b=RecoverBrowser();pki=certificates(tmp_path/"pki")
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=2,
            read_alert_config=alert_cfg,read_recovery_config=r_cfg,capture_alert_proofs=False)==0
        assert b.checked==[proof.key(item),proof.key(item)] and b.comment_reads==1
        with pytest.raises(FileNotFoundError):stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
        snap=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(snap,pins).observation
        raw_proof=stage.read_file(source,recovery.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
        assert b"test@example.net" not in raw_proof
        result=recovery.parse(raw_proof,obs,snap,r_cfg(base,alert_cfg(base,c.now()),c.now()),c.now())
        assert len(result)==1 and result[proof.key(item)]["verified_at"]==c.now().isoformat()
        slot=listener.Slot(source,receipt,os.geteuid(),os.getegid(),cfg,c.now,alert_cfg,r_cfg,serve_alerts=False)
        with server(pki,slot) as peer:
            call=lambda path:asyncio.run(legacy._exchange("127.0.0.1",peer.server_port,client_context(pki),"GET",path))
            with pytest.raises(wire.PullError):call(recovery.PATH)
            assert call(wire.GET_PATH)==snap and call(recovery.PATH)==raw_proof
            with pytest.raises(wire.PullError):call(proof.PATH)
            current[0]=wire.encode(dict(g,items=[dict(item,rating=1)]))
            with pytest.raises(wire.PullError):call(recovery.PATH)
            assert slot.acknowledged() is None


def test_partial_comment_keeps_complete_source_and_rechecks_after_restart(tmp_path,monkeypatch):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    from utils import vendor_visible_robot as ui
    monkeypatch.setenv(partial.FLAG,"1")
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));pins=cfg(T)[1][0]
    epoch=str(uuid4());grant=order_permit(cfg(T)[1],epoch)
    read_alert=lambda base,stamp:proof.permission(wire.encode(grant),base,stamp)
    class PartialBrowser(Browser):
        resolved=False;fatal=False
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize() and snapshot["visible_total"]==self.reads
        def comment_evidence(self,mapping,snapshot,row,stamp):
            if self.fatal:raise ui.RobotError("access_or_activity_blocked")
            if row["visible_order_number"].endswith("0000002") and not self.resolved:
                raise reader.CommentUnverified("comment_unverified")
            return proof.evidence(row,"Подтверждённый текст test@example.net" if row["visible_order_number"].endswith("0000003") else None,stamp)
    b=PartialBrowser();pki=certificates(tmp_path/"pki")
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=3,read_alert_config=read_alert)==0
        snap=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(snap,pins).observation
        protected=stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
        parsed=partial.parse(protected,obs,snap,epoch,c.now(),T)
        assert sorted(x["state"] for x in parsed.values())==["unverified","visible"]
        unknown=next(x for x in parsed.values() if x["state"]=="unverified")
        assert unknown["comment"] is None and unknown["reason"]=="layout_unverified"
        assert b"test@example.net" not in protected and obs["visible_total"]==3
        h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        assert h["state"]=="healthy" and h["comment_states"]=={"visible":1,"absent":0,"unverified":1}
        metadata=stage.read_file(source,partial.LEDGER,wire.MAX_BODY,os.geteuid(),os.getegid())
        assert b"test@example.net" not in metadata and b'"comment"' not in metadata and len(partial.parse_ledger(metadata,obs,snap,read_alert(cfg(T)[1],c.now()),c.now()))==2
        slot=listener.Slot(source,receipt,os.geteuid(),os.getegid(),cfg,c.now,read_alert)
        with server(pki,slot) as peer:
            call=lambda path,method="GET",body=None:asyncio.run(legacy._exchange("127.0.0.1",peer.server_port,
                client_context(pki),method,path,body))
            assert call(wire.GET_PATH)==snap and call(proof.PATH)==protected
            assert call(wire.ACK_PATH,"POST",wire.encode({"sha256":sha256(snap).hexdigest()}))==wire.ACK_BODY
        with pytest.raises(stage.Stop):proof.parse(protected,obs,snap,epoch,c.now(),T)
        bad=wire.decode(protected);next(x for x in bad["proofs"] if x["state"]=="unverified")["comment"]="not allowed"
        with pytest.raises(stage.Stop):partial.parse(wire.encode(bad),obs,snap,epoch,c.now(),T)
        # Graceful stop discards text, not the exact same-grant metadata.
        proof.discard(source);c.sleep(300);b.resolved=True
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=1,read_alert_config=read_alert)==0
        newer=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        new_obs=wire.parse(newer,pins).observation
        new_proof=stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
        recovered=partial.parse(new_proof,new_obs,newer,epoch,c.now(),T)[partial.key(unknown)]
        assert recovered["state"]=="absent" and recovered["first_seen"]==unknown["first_seen"] and recovered["checked_at"]!=unknown["checked_at"]
        c.sleep(300);b.fatal=True
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=1,read_alert_config=read_alert)==2
        h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        assert h["reason"]=="activity_blocked" and h["state"]=="stopped"
        assert stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())==newer


def test_partial_transport_budget_keeps_explicit_markers_not_lost_rows():
    from utils import vendor_partial_order_proof as partial
    stamp=T;obs=observation(stamp,199);pins=tuple(str(uuid4()) for _ in range(3));raw=wire.envelope(pins,obs);epoch=str(uuid4())
    items=[partial.evidence(x,stamp,stamp,"Т"*1200) for x in obs["rows"]]
    bounded=partial.bounded(raw,epoch,items)
    assert len(bounded)<=wire.MAX_BODY
    parsed=partial.parse(bounded,obs,raw,epoch,stamp,stamp)
    assert len(parsed)==199 and any(x["state"]=="visible" for x in parsed.values())
    assert any(x["state"]=="unverified" for x in parsed.values())
    assert all(x["comment"] is None and x["reason"]=="proof_budget" for x in parsed.values() if x["state"]=="unverified")


@pytest.mark.parametrize("failure,expected,reads",[
    ("repeat","source_incomplete",4),
    ("generic","source_incomplete",2),
    ("blocked","activity_blocked",2),
    ("revoked","permission_changed",2),
    ("identity","observation_changed",3),
])
def test_bounded_growth_deferral_does_not_weaken_fatal_guards(tmp_path,monkeypatch,failure,expected,reads):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    from utils import vendor_visible_robot as ui
    monkeypatch.setenv(partial.FLAG,"1")
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp))
    epoch=str(uuid4());grant=order_permit(cfg(T)[1],epoch)
    read_alert=lambda base,stamp:proof.permission(wire.encode(grant),base,stamp)
    class ChangingBrowser(Browser):
        def read(self,mapping,clock,authorize=lambda:True):
            assert authorize();self.reads+=1
            if self.reads==2:
                if failure=="generic":raise stage.Stop("source_incomplete")
                raise ui.VisibleTotalIncreased()
            if self.reads in (3,4) and failure=="repeat":raise ui.VisibleTotalIncreased()
            return observation(clock(),self.reads,2 if self.reads==3 and failure=="identity" else 5)
        def confirm_transient(self,clock,authorize):
            assert authorize()
            if failure=="blocked":raise ui.RobotError("access_or_activity_blocked")
            if failure=="revoked":raise stage.Stop("permission_changed")
        def verify_snapshot(self,mapping,snapshot,clock,authorize):assert authorize()
        def comment_evidence(self,mapping,snapshot,row,stamp):return proof.evidence(row,None,stamp)
    browser=ChangingBrowser()
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(browser,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,
                                 max_cycles=4,read_alert_config=read_alert)==2
        assert browser.reads==reads
        h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        assert (h["state"],h["reason"],h["last_success"])==("stopped",expected,T.isoformat())
        snap=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(snap,cfg(T)[1][0]).observation
        assert obs["visible_total"]==1
        assert not partial.parse_ledger(stage.read_file(source,partial.LEDGER,wire.MAX_BODY,os.geteuid(),os.getegid()),
                                        obs,snap,read_alert(cfg(T)[1],T),c.now())
        slot=listener.Slot(source,receipt,os.geteuid(),os.getegid(),cfg,c.now,read_alert)
        with pytest.raises(stage.Stop):slot.get()


def test_signed_mailbox_exact_owner_receipt_loopback_and_expiry(tmp_path,monkeypatch,capsys):
    from cryptography import x509
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    from utils import vendor_cutover_recovery_wire as recovery,vendor_recovery_mailbox as mailbox
    monkeypatch.setenv(partial.FLAG,"1")
    pki=certificates(tmp_path/"pki")
    start=x509.load_pem_x509_certificate((pki/"client.crt").read_bytes()).not_valid_before_utc+timedelta(minutes=1)
    if start.astimezone(stage.MOSCOW).hour>=23:start+=timedelta(hours=1)
    c=Clock();c.stamp=start
    raw=wire.encode(permit(start));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));base=cfg(start)[1];pins=base[0]
    epoch=str(uuid4());grant=order_permit(base,epoch,start)
    read_alert=lambda b,stamp:proof.permission(wire.encode(grant),b,stamp)
    rev0,rev1=str(uuid4()),str(uuid4())
    routes={"point0":rev0,"point1":rev1};pol={"version":mailbox.VERSION,"epoch":epoch,"pins":list(pins),
        "until":grant["until"],"base_grant_sha256":base[3].hex(),"alert_grant_sha256":read_alert(base,start)[3].hex(),
        "client_fingerprint":fingerprint(pki),"route_sha256":"a"*64,"routes":routes,
        "max_items":199,"provider_allows_signed_recovery_transfer":True}
    policy_raw=wire.encode(pol)
    read_policy=lambda m,b,g,t:mailbox.policy(policy_raw,m,b,g,t)
    def snap(stamp,n=14):
        value=observation(stamp,n)
        for i,row in enumerate(value["rows"]):
            point="point0" if i<4 else "point1"
            row.update(restaurant_key=point,source_key=M[point])
        return value
    items=[{k:row[k] for k in ("restaurant_key","visible_order_number","display_group_day","rating")}
           | {"binding_revision":routes[row["restaurant_key"]]} for row in snap(start)["rows"]]
    g={"version":recovery.VERSION,"receipt":str(uuid4()),"epoch":epoch,"not_before":start.isoformat(),
       "until":(start+timedelta(minutes=12)).isoformat(),"feed_observed_at":start.isoformat(),"pins":list(pins),
       "route_sha256":pol["route_sha256"],"items":sorted(items,key=proof.key)}
    cert=(pki/"client.crt").read_text();key=(pki/"client.key").read_text()
    signed=mailbox.sign(g,cert,key)
    with pytest.raises(stage.Stop):mailbox.sign(g,cert,(pki/"other.key").read_text())
    class MailBrowser(Browser):
        reads=0
        second_reads=[]
        guard_calls=0
        def read(self,mapping,clock,authorize):
            assert authorize();self.reads+=1;return snap(clock(),14 if self.reads==1 else 34)
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize();self.guard_calls+=1
        def comment_evidence(self,mapping,snapshot,row,stamp):
            if self.reads==2:
                self.second_reads.append(proof.key(row));c.sleep(14)
            if self.reads==3 and proof.key(row)==proof.key(g["items"][0]):
                raise reader.CommentUnverified("comment_unverified")
            return proof.evidence(row,"Синтетический текст" if row["rating"]==2 else None,stamp)
    browser=MailBrowser();path=tmp_path/"mail";path.mkdir(mode=0o700)
    mfd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:
        box=mailbox.Mailbox(mfd,os.geteuid(),os.getegid(),read_policy)
        ctx=lambda:(M,base,read_alert(base,c.now()),c.now())
        current=lambda m,b,g,t:box.current(m,b,g,t)
        with directories(tmp_path) as (source,receipt):
            slot=listener.Slot(source,receipt,os.geteuid(),os.getegid(),cfg,c.now,read_alert,
                read_mailbox_config=current,install_mailbox=lambda body,pin:box.install(body,*ctx(),pin))
            with server(pki,slot) as peer:
                call=lambda path,method="GET",body=None,client="client":asyncio.run(legacy._exchange(
                    "127.0.0.1",peer.server_port,client_context(pki,client=client),method,path,body))
                phases=set();leases={}
                def sleep(delay):
                    # Hook only the ordinary sleep between four consecutive
                    # reader cycles. No restart and no real source requests.
                    if browser.reads==1 and "installed" not in phases:
                        phases.add("installed")
                        assert box.current(*ctx()) is None
                        with pytest.raises(wire.PullError):call(mailbox.PATH,"POST",signed,client="other")
                        tampered=wire.decode(signed);tampered["manifest"]["items"][0]["rating"]=3
                        with pytest.raises(wire.PullError):call(mailbox.PATH,"POST",wire.encode(tampered))
                        for wrong in (dict(g,route_sha256="b"*64),dict(g,epoch=str(uuid4())),
                                      dict(g,items=g["items"]+[g["items"][0]]),
                                      dict(g,items=[dict(g["items"][0],binding_revision=rev1)]+g["items"][1:]),
                                      dict(g,until=(start+timedelta(minutes=5)).isoformat())):
                            with pytest.raises(wire.PullError):call(mailbox.PATH,"POST",mailbox.sign(wrong,cert,key))
                        ack=mailbox.receipt_ack(recovery.manifest(recovery.canonical(g),base,ctx()[2],c.now()))
                        assert call(mailbox.PATH,"POST",signed)==ack
                        before=(path/mailbox.FILE).stat().st_ino
                        assert call(mailbox.PATH,"POST",signed)==ack and (path/mailbox.FILE).stat().st_ino==before
                        other=dict(g,receipt=str(uuid4()))
                        with pytest.raises(wire.PullError):call(mailbox.PATH,"POST",mailbox.sign(other,cert,key))
                        assert slot.acknowledged() is None
                        # Active manifest without exact proof cannot block
                        # ordinary transport and cannot yield recovery text.
                        ordinary=call(wire.GET_PATH);assert wire.parse(ordinary,pins).observation["visible_total"]==14
                        with pytest.raises(wire.PullError):call(recovery.PATH)
                    if browser.reads==2 and "proof" not in phases:
                        phases.add("proof")
                        ordinary=call(wire.GET_PATH);observed=wire.parse(ordinary,pins).observation
                        protected=call(recovery.PATH)
                        leases.update(snapshot=ordinary,proof=protected)
                        result=recovery.parse(protected,observed,ordinary,box.current(*ctx()),c.now())
                        assert len(result)==14 and sum(x["binding_revision"]==rev0 for x in result.values())==4
                        assert sum(x["binding_revision"]==rev1 for x in result.values())==10
                        assert observed["visible_total"]==34
                        # The 20 unrelated new observations alone would use the
                        # old 260s scan budget before an exact 14-item proof.
                        assert browser.second_reads[:14]==[proof.key(x) for x in g["items"]]
                        assert len(browser.second_reads)>14 and len(browser.second_reads)<34
                        assert browser.guard_calls>=3
                        ordinary_proof=call(proof.PATH)
                        ordinary_items=partial.parse(ordinary_proof,observed,ordinary,epoch,c.now(),start)
                        assert len(ordinary_items)==20
                        assert any(x["reason"]=="scan_budget" for x in ordinary_items.values())
                        assert slot.acknowledged() is None
                    if browser.reads==3 and "withheld" not in phases:
                        phases.add("withheld")
                        assert slot.health()["state"]=="healthy"
                        # The current capture withheld its new proof; the
                        # previous fully verified frozen lease may still be
                        # served only as its original snapshot until expiry.
                        with pytest.raises(FileNotFoundError):stage.read_file(source,recovery.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
                        assert call(wire.GET_PATH)==leases["snapshot"]
                        assert call(recovery.PATH)==leases["proof"]
                    if c.now()>=start+timedelta(minutes=12) and "expired" not in phases:
                        phases.add("expired")
                        assert box.current(*ctx()) is None
                        with pytest.raises(wire.PullError):call(recovery.PATH)
                        box.purge_expired(*ctx());assert not (path/mailbox.FILE).exists()
                        with pytest.raises(wire.PullError):call(mailbox.PATH,"POST",signed)
                    c.sleep(delay)
                assert reader.run_cycles(browser,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,sleep,
                    max_cycles=4,read_alert_config=read_alert,read_mailbox_config=current)==0
                assert phases=={"installed","proof","withheld","expired"} and browser.reads==4
                events=[x for x in capsys.readouterr().out.splitlines() if x.startswith("VENDOR_PERIODIC_RECOVERY:")]
                assert "VENDOR_PERIODIC_RECOVERY: verified targets=14 verified=14" in events
                assert "VENDOR_PERIODIC_RECOVERY: comment_unverified targets=14 verified=0" in events
                assert "VENDOR_PERIODIC_RECOVERY: no_active_receipt targets=0 verified=0" in events
                assert slot.health()["state"]=="healthy" and slot.acknowledged() is None
                with pytest.raises(FileNotFoundError):stage.read_file(source,recovery.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
                with pytest.raises(wire.PullError):call(recovery.PATH)
                # Replaced mailbox bytes do not become an authorized policy or
                # receipt, even if written with the expected UID/mode.
                replaced=wire.decode(signed);replaced["manifest"]["items"][0]["rating"]=4
                stage.publish(mfd,mailbox.FILE,wire.encode(replaced))
                with pytest.raises(stage.Stop):box.current(*ctx())
    finally:os.close(mfd)



def test_mailbox_proof_fixed_withheld_reasons_and_no_partial_record():
    from utils import vendor_order_alert_proof as proof,vendor_cutover_recovery_wire as recovery
    from unittest.mock import Mock
    c=Clock();stamp=c.now();obs=observation(stamp,14);pins=tuple(str(uuid4()) for _ in range(3));raw=wire.envelope(pins,obs)
    g={"version":recovery.VERSION,"receipt":str(uuid4()),"epoch":str(uuid4()),
       "not_before":stamp.isoformat(),"until":(stamp+timedelta(minutes=30)).isoformat(),
       "feed_observed_at":stamp.isoformat(),"pins":list(pins),"route_sha256":"a"*64,
       "items":sorted([{k:row[k] for k in ("restaurant_key","visible_order_number","display_group_day","rating")}
                        | {"binding_revision":str(uuid4())} for row in obs["rows"]],key=proof.key)}
    cfg=(g,sha256(recovery.canonical(g)).hexdigest())
    class Source:
        read=Mock()
        def comment_evidence(self,mapping,observation,row,at):
            self.read(row)
            return proof.evidence(row,None,at)
    b=Source();allowed=lambda:True;current=lambda:cfg
    invoke=lambda content=obs,receipt=cfg,cur=current,begun=0:reader.mailbox_proof(
        b,M,content,raw,receipt,cur,allowed,c.now,c.mono,begun)
    empty=lambda reason,verified=0:(None,reason,verified,{})
    assert invoke(cur=lambda:None)==empty("receipt_changed")
    assert invoke(begun=-stage.INTERVAL)==empty("scan_budget")
    assert invoke(content=observation(stamp-timedelta(seconds=1),14))==empty("before_authorization")
    bad=observation(stamp,14);bad["rows"][0]["rating"]=1
    assert invoke(content=bad)==empty("target_changed")
    b.read.assert_not_called()
    original=b.comment_evidence
    def comment(mapping,observation,row,at):
        if b.read.call_count==3:raise reader.CommentUnverified("comment_unverified")
        return original(mapping,observation,row,at)
    b.comment_evidence=comment
    assert invoke()==empty("comment_unverified",3)
    assert b.read.call_count==3
    b.comment_evidence=original;b.read.reset_mock()
    b.comment_evidence=lambda *args: (c.sleep(90),original(*args))[1]
    assert invoke()==empty("scan_budget",3)
    assert b.read.call_count==3


def test_mailbox_priority_reuses_complete_same_capture_only_for_ordinary_candidates(tmp_path,monkeypatch):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    from utils import vendor_cutover_recovery_wire as recovery
    monkeypatch.setenv(partial.FLAG,"1")
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));base=cfg(T)[1]
    epoch=str(uuid4());grant=order_permit(base,epoch,T)
    read_alert=lambda b,stamp:proof.permission(wire.encode(grant),b,stamp)
    second=T+timedelta(seconds=stage.INTERVAL)
    targets=observation(second,14)["rows"]
    g={"version":recovery.VERSION,"receipt":str(uuid4()),"epoch":epoch,"not_before":second.isoformat(),
       "until":(second+timedelta(minutes=30)).isoformat(),"feed_observed_at":second.isoformat(),"pins":list(base[0]),
       "route_sha256":"a"*64,"items":sorted([{k:row[k] for k in ("restaurant_key","visible_order_number","display_group_day","rating")}
                        | {"binding_revision":str(uuid4())} for row in targets],key=proof.key)}
    raw_manifest=recovery.canonical(g)
    class Source(Browser):
        third_reads=[]
        guard_calls=0
        def read(self,mapping,clock,authorize):
            assert authorize();self.reads+=1;return observation(clock(),(1,14,34)[self.reads-1])
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize();self.guard_calls+=1
        def comment_evidence(self,mapping,snapshot,row,at):
            if self.reads==3:self.third_reads.append(proof.key(row))
            return proof.evidence(row,"Тест" if row["rating"]==2 else None,at)
    b=Source()
    def current(m,b_cfg,g_cfg,stamp):
        if b.reads<2:return None
        return recovery.manifest(raw_manifest,b_cfg,g_cfg,stamp)
    with directories(tmp_path) as (source,_):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,
            max_cycles=3,read_alert_config=read_alert,read_mailbox_config=current)==0
        uid=os.geteuid();gid=os.getegid()
        raw_snapshot=stage.read_file(source,"latest.json",wire.MAX_BODY,uid,gid)
        observed=wire.parse(raw_snapshot,base[0]).observation
        raw_recovery=stage.read_file(source,recovery.FILE,wire.MAX_BODY,uid,gid)
        exact=recovery.parse(raw_recovery,observed,raw_snapshot,current(M,base,read_alert(base,c.now()),c.now()),c.now())
        ordinary=partial.parse(stage.read_file(source,proof.FILE,wire.MAX_BODY,uid,gid),observed,raw_snapshot,epoch,c.now(),T)
        assert len(exact)==14 and len(ordinary)==33 and observed["visible_total"]==34
        assert b.third_reads[:14]==[proof.key(x) for x in g["items"]]
        assert len(b.third_reads)==34 and len(set(b.third_reads))==34
        assert len(set(exact)&set(ordinary))==13
        for ident in set(exact)&set(ordinary):
            assert ordinary[ident]["first_seen"]==second.isoformat()
            assert ordinary[ident]["checked_at"]==observed["observed_at"]
            assert ordinary[ident]["state"]==exact[ident]["state"]
        assert b.guard_calls>=4


def test_two_proven_growth_deferrals_preserve_prior_and_never_serve_stale(tmp_path,monkeypatch):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    from utils import vendor_visible_robot as ui
    monkeypatch.setenv(partial.FLAG,"1")
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));base=cfg(T)[1]
    epoch=str(uuid4());grant=order_permit(base,epoch)
    read_alert=lambda b,stamp:proof.permission(wire.encode(grant),b,stamp)
    stamps=[]
    class ChangingBrowser(Browser):
        def read(self,mapping,clock,authorize=lambda:True):
            assert authorize();self.reads+=1;stamps.append(clock())
            if self.reads in (2,3):raise ui.VisibleTotalIncreased()
            return observation(clock(),self.reads)
        def confirm_transient(self,clock,authorize):assert authorize()
        def verify_snapshot(self,mapping,snapshot,clock,authorize):assert authorize()
        def comment_evidence(self,mapping,snapshot,row,stamp):return proof.evidence(row,None,stamp)
    browser=ChangingBrowser()
    with directories(tmp_path) as (source,receipt):
        slot=listener.Slot(source,receipt,os.geteuid(),os.getegid(),cfg,c.now,read_alert)
        files=("latest.json",partial.LEDGER,proof.FILE);before={};stale=[]
        def read(name):return stage.read_file(source,name,wire.MAX_BODY,os.geteuid(),os.getegid())
        def sleep(delay):
            if browser.reads==1 and not before:before.update({name:read(name) for name in files})
            if browser.reads in (2,3):
                assert before=={name:read(name) for name in files}
                h=slot.health()
                assert h["state"]!="healthy"
                if h["state"]=="stopped":
                    assert h["reason"]=="heartbeat_stale";stale.append(True)
                with pytest.raises(stage.Stop):slot.get()
            c.sleep(delay)
        assert reader.run_cycles(browser,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,sleep,
                                 max_cycles=4,read_alert_config=read_alert)==0
        assert stamps==[T,T+timedelta(minutes=5),T+timedelta(minutes=10),T+timedelta(minutes=15)] and stale
        assert slot.health()["state"]=="healthy"
        current=read("latest.json");obs=wire.parse(current,base[0]).observation
        assert obs["visible_total"]==4
        parsed=partial.parse(read(proof.FILE),obs,current,epoch,c.now(),T)
        assert len(parsed)==3 and {row["first_seen"] for row in parsed.values()}=={stamps[-1].isoformat()}
        assert slot.acknowledged() is None

def test_static_exact_recovery_never_defers_growth(tmp_path,monkeypatch):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    from utils import vendor_visible_robot as ui
    monkeypatch.setenv(partial.FLAG,"1")
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));base=cfg(T)[1]
    epoch=str(uuid4());grant=order_permit(base,epoch)
    read_alert=lambda b,stamp:proof.permission(wire.encode(grant),b,stamp)
    class Strict(Browser):
        def read(self,mapping,clock,authorize=lambda:True):
            assert authorize();self.reads+=1;raise ui.VisibleTotalIncreased()
        def confirm_transient(self,*args):raise AssertionError("manual exact recovery must not defer")
    b=Strict()
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,
            max_cycles=3,read_alert_config=read_alert,read_recovery_config=lambda b,g,t:({"fixture":True},"fixture"),
            capture_alert_proofs=False)==2
        assert b.reads==1 and c.seconds==0
        h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        assert (h["state"],h["reason"])==("stopped","source_incomplete")


def test_ordinary_comment_scan_reserves_claim_window_without_discarding_witnesses(tmp_path,monkeypatch):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    monkeypatch.setenv(partial.FLAG,"1")
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));base=cfg(T)[1]
    epoch=str(uuid4());grant=order_permit(base,epoch)
    read_alert=lambda cfg,stamp:proof.permission(wire.encode(grant),cfg,stamp)
    class Slow(Browser):
        def __init__(self):
            super().__init__();self.checked=[]
        def read(self,mapping,clock,authorize):
            assert authorize();self.reads+=1
            return observation(clock(),1 if self.reads==1 else 7)
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize();c.sleep(30)
        def comment_evidence(self,mapping,snapshot,row,stamp):
            self.checked.append(proof.key(row));c.sleep(45)
            return proof.evidence(row,None,stamp)
    b=Slow()
    def read_state(source):
        snap=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(snap,base[0]).observation
        raw=stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
        items=partial.parse(raw,obs,snap,epoch,c.now(),T)
        h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        return obs,items,h
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=2,read_alert_config=read_alert)==0
        obs,items,h=read_state(source)
        assert obs["visible_total"]==7 and len(items)==6 and h["state"]=="healthy"
        assert sum(x["state"]=="absent" for x in items.values())==4
        skipped={k for k,x in items.items() if x["state"]=="unverified" and x["reason"]=="scan_budget"}
        assert len(skipped)==2 and len(b.checked)==4
        assert c.now()-stage.timestamp(obs["observed_at"])==timedelta(seconds=210)
        assert c.now()-stage.timestamp(obs["observed_at"])<timedelta(minutes=3,seconds=45)
        c.sleep(90);b.checked.clear()
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=1,read_alert_config=read_alert)==0
        newer,after,h=read_state(source)
        assert newer["visible_total"]==7 and after.keys()==items.keys() and h["state"]=="healthy"
        assert set(b.checked[:2])==skipped
        assert all(after[k]["state"]=="absent" and after[k]["first_seen"]==items[k]["first_seen"] for k in skipped)


def test_ordinary_reader_waits_across_moscow_midnight_without_source_request(tmp_path,monkeypatch):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    monkeypatch.setenv(partial.FLAG,"1")
    c=Clock();c.stamp=datetime(2026,12,26,20,57,tzinfo=timezone.utc)
    raw=wire.encode(permit(c.now()));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));base=cfg(c.now())[1]
    epoch=str(uuid4());grant=order_permit(base,epoch,c.now())
    read_alert=lambda cfg,stamp:proof.permission(wire.encode(grant),cfg,stamp)
    reads=[]
    class Boundary(Browser):
        def read(self,mapping,clock,authorize):
            assert authorize();reads.append(clock());return observation(clock(),1)
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize()
    b=Boundary()
    with directories(tmp_path) as (source,receipt):
        def sleep(delay):
            h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
            assert h["state"]=="checking"
            assert reads==[]
            c.sleep(delay)
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,sleep,max_cycles=1,read_alert_config=read_alert)==0
        assert reads==[datetime(2026,12,26,21,tzinfo=timezone.utc)]
        raw=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        assert wire.parse(raw,base[0]).observation["through_date"]=="2026-12-27"


def test_opt_in_adjacent_day_source_proves_only_exact_new_current_witnesses(tmp_path,monkeypatch):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    old_at=datetime(2026,12,26,20,55,tzinfo=timezone.utc)
    new_at=datetime(2026,12,26,21,0,20,tzinfo=timezone.utc)
    c=Clock();c.stamp=new_at
    old=observation(old_at,1);prior=old["rows"][0]
    old_day=old_at.astimezone(stage.MOSCOW).date();day=new_at.astimezone(stage.MOSCOW).date()
    raw=[{"order":"Заказ № "+prior["visible_order_number"],"address":prior["source_key"],"day":"Вчера","rating":prior["rating"]},
         {"order":f"Заказ № {day.strftime('%y%m%d')}-0000002","address":M["point0"],"day":"Сегодня","rating":2}]
    current=pack_observation(M,raw,2,new_at,old_day,day)
    config_raw=wire.encode(permit(old_at));cfg=lambda stamp:(M,stage.grant(config_raw,M,stamp));base=cfg(new_at)[1];pins=base[0]
    epoch=str(uuid4());grant=order_permit(base,epoch,old_at-timedelta(minutes=1))
    read_alert=lambda cfg,stamp:proof.permission(wire.encode(grant),cfg,stamp)
    g=read_alert(base,new_at)
    assert partial.rollover(old,current,M,g,new_at)=={proof.key(current["rows"][1]):partial.marker(current["rows"][1],new_at)}
    changed=pack_observation(M,[dict(raw[0],rating=3),raw[1]],2,new_at,old_day,day)
    missing=pack_observation(M,[raw[1]],1,new_at,old_day,day)
    assert partial.rollover(old,changed,M,g,new_at) is None
    assert partial.rollover(old,missing,M,g,new_at) is None
    assert partial.rollover(old,current,M,(g[0],old_at+timedelta(seconds=1),*g[2:]),new_at) is None
    old_raw=wire.envelope(pins,old)
    class Boundary(Browser):
        def read(self,mapping,clock,authorize):
            assert authorize();return current
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize()
        def comment_evidence(self,mapping,snapshot,row,stamp):
            self.comment_reads+=1
            assert row==current["rows"][1] and stamp==new_at
            return proof.evidence(row,"Синтетический комментарий",stamp)
    monkeypatch.setenv(partial.FLAG,"1")
    with directories(tmp_path) as (source,receipt):
        stage.publish(source,"latest.json",old_raw)
        stage.publish(source,partial.LEDGER,partial.ledger(old_raw,epoch,[]))
        b=Boundary()
        monkeypatch.setenv(partial.ROLLOVER_FLAG,"1")
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=1,read_alert_config=read_alert)==0
        snap=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(snap,pins).observation
        protected=stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
        parsed=partial.parse(protected,obs,snap,epoch,c.now(),g[1])
        assert len(parsed)==1 and b.comment_reads==1 and obs["visible_total"]==2
        item=next(iter(parsed.values()))
        assert item["first_seen"]==new_at.isoformat() and item["state"]=="visible"
        assert partial.parse_ledger(stage.read_file(source,partial.LEDGER,wire.MAX_BODY,os.geteuid(),os.getegid()),obs,snap,g,c.now())=={proof.key(current["rows"][1]):partial.marker(current["rows"][1],new_at)}


def test_continuous_rollover_with_midnight_wait_and_proof_reserve(tmp_path,monkeypatch):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    old_at=datetime(2026,12,26,20,55,tzinfo=timezone.utc)
    c=Clock();c.stamp=datetime(2026,12,26,20,57,tzinfo=timezone.utc)
    old=observation(old_at,1);prior=old["rows"][0]
    old_day=old_at.astimezone(stage.MOSCOW).date();day=old_day+timedelta(days=1)
    config_raw=wire.encode(permit(old_at));cfg=lambda stamp:(M,stage.grant(config_raw,M,stamp));base=cfg(c.now())[1];pins=base[0]
    epoch=str(uuid4());grant=order_permit(base,epoch,old_at-timedelta(minutes=1))
    read_alert=lambda cfg,stamp:proof.permission(wire.encode(grant),cfg,stamp)
    reads=[];comments=[]
    class Boundary(Browser):
        def read(self,mapping,clock,authorize):
            assert authorize();reads.append(clock())
            raw=[{"order":"Заказ № "+prior["visible_order_number"],"address":prior["source_key"],"day":"Вчера","rating":prior["rating"]},
                 {"order":f"Заказ № {day.strftime('%y%m%d')}-0000002","address":M["point0"],"day":"Сегодня","rating":2}]
            return pack_observation(M,raw,2,clock(),old_day,day)
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize();c.sleep(30)
        def comment_evidence(self,mapping,snapshot,row,stamp):
            comments.append(row["visible_order_number"]);c.sleep(45)
            return proof.evidence(row,"Синтетический комментарий",stamp)
    monkeypatch.setenv(partial.FLAG,"1")
    monkeypatch.setenv(partial.ROLLOVER_FLAG,"1")
    with directories(tmp_path) as (source,receipt):
        raw=wire.envelope(pins,old)
        stage.publish(source,"latest.json",raw)
        stage.publish(source,partial.LEDGER,partial.ledger(raw,epoch,[]))
        def sleep(delay):
            h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
            assert h["state"]=="checking" and reads==[]
            c.sleep(delay)
        assert reader.run_cycles(Boundary(),source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,sleep,max_cycles=1,read_alert_config=read_alert)==0
        assert reads==[datetime(2026,12,26,21,tzinfo=timezone.utc)]
        assert comments==[f"{day.strftime('%y%m%d')}-0000002"]
        snap=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(snap,pins).observation
        protected=stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
        parsed=partial.parse(protected,obs,snap,epoch,c.now(),old_at-timedelta(minutes=1))
        assert obs["visible_total"]==2 and len(parsed)==1
        item=next(iter(parsed.values()))
        assert item["first_seen"]==reads[0].isoformat() and item["state"]=="visible"
        assert c.now()-stage.timestamp(obs["observed_at"])==timedelta(seconds=75)


def test_exact_operator_group_recovery_preserves_old_witness_no_stale_comment(tmp_path,monkeypatch):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    c=Clock();old=observation(T,3);c.sleep(300)
    config_raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(config_raw,M,stamp));base=cfg(c.now())[1];pins=base[0]
    epoch=str(uuid4());permit_raw=wire.encode(order_permit(base,epoch,T))
    read_alert=lambda cfg,stamp:proof.permission(permit_raw,cfg,stamp)
    old_raw=wire.envelope(pins,old)
    ledger=partial.ledger(old_raw,epoch,[partial.marker(x,T) for x in old["rows"][1:]])
    day=T.astimezone(stage.MOSCOW).date()
    def candidate():
        raw=[{"order":"Заказ № "+x["visible_order_number"],"address":x["source_key"],"day":"Вчера","rating":x["rating"]} for x in old["rows"]]
        raw.append({"order":f"Заказ № {day.strftime('%y%m%d')}-0000004","address":M["point0"],"day":"Сегодня","rating":2})
        return pack_observation(M,raw,len(raw),c.now(),day-timedelta(days=1),day)
    current=candidate();grant=read_alert(base,c.now());items=partial.parse_ledger(ledger,old,old_raw,grant,c.now())
    monkeypatch.setenv(partial.FLAG,"1")
    monkeypatch.setenv(reader.GROUP_RECOVERY_WIRE,sha256(old_raw).hexdigest())
    monkeypatch.setenv(reader.GROUP_RECOVERY_LEDGER,sha256(ledger).hexdigest())
    with pytest.raises(stage.Stop):reader.group_recovery(M,old,current,grant,c.now(),ledger,items,pins)
    monkeypatch.setenv(reader.GROUP_RECOVERY_FLAG,"1")
    fresh,markers,arch=reader.group_recovery(M,old,current,grant,c.now(),ledger,items,pins)
    assert len(fresh)==len(markers)==1 and len(wire.decode(arch)["witnesses"])==2 and b"visible_order_number" not in arch
    for bad_current in (dict(current,rows=current["rows"][:-1]),
                        dict(current,rows=[dict(current["rows"][0],rating=3),*current["rows"][1:]])):
        with pytest.raises(stage.Stop):reader.group_recovery(M,old,bad_current,grant,c.now(),ledger,items,pins)
    comments=[]
    class Shift(Browser):
        def read(self,mapping,clock,authorize):
            assert authorize();return candidate()
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize() and snapshot["visible_total"]==4
        def comment_evidence(self,mapping,snapshot,row,stamp):
            comments.append(row["visible_order_number"])
            return proof.evidence(row,"New only",stamp)
    with directories(tmp_path) as (source,receipt):
        stage.publish(source,"latest.json",old_raw)
        stage.publish(source,partial.LEDGER,ledger)
        assert reader.run_cycles(Shift(),source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=1,read_alert_config=read_alert)==0
        assert comments==[f"{day.strftime('%y%m%d')}-0000004"]
        stored=stage.read_file(source,reader.GROUP_RECOVERY_ARCHIVE,wire.MAX_BODY,os.geteuid(),os.getegid(),mode=0o600)
        assert stored==arch
        snap=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(snap,pins).observation
        current_proof=stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
        parsed=partial.parse(current_proof,obs,snap,epoch,c.now(),T)
        assert len(parsed)==1 and next(iter(parsed.values()))["comment"]=="New only"


@pytest.mark.parametrize("phase",[226,240,269,299])
def test_fast_private_pull_breaks_repeated_lease_margin_phase(monkeypatch,phase):
    """Fixed five-minute source cycles, exact 225s claim limit, no extra read."""
    from utils import vendor_private_poll as auto
    for name in ("ORDER_ALERTS","ORDER_SOURCE_OK","PARTIAL_PROOF"):
        monkeypatch.setenv(auto.PREFIX+name,"1")

    def simulate():
        # Source is independently observed every 300s, published after 150s.
        # This models only receiver scheduling; the actual claim/dedup path is
        # separately exercised by the PostgreSQL + mTLS collector fixtures.
        now=phase
        attempted=[]
        checked=[]
        acked=set()
        while now<900:
            checked.append(now)
            snapshot=(now//300)*300
            age=now-snapshot
            if age<150:result="source_checking"
            elif snapshot in acked:result="empty"
            else:
                acked.add(snapshot)
                if age<=225:attempted.append(snapshot)
                result="snapshot_acknowledged"
            now+=auto.poll_interval(result)
        return checked,attempted

    monkeypatch.delenv(auto.PREFIX+"FAST_PULL",raising=False)
    legacy,attempted=simulate()
    assert legacy==[phase,phase+300,phase+600] and not attempted
    monkeypatch.setenv(auto.PREFIX+"FAST_PULL","1")
    fast,attempted=simulate()
    assert 300 in attempted and len(attempted)==len(set(attempted))
    assert all(b-a>=30 for a,b in zip(fast,fast[1:]))
    assert len(fast)<=23
    for start in fast:
        assert sum(start<=t<start+300 for t in fast)<=10


def test_fast_private_pull_is_opt_in_and_refusals_backoff(monkeypatch):
    from utils import vendor_private_poll as auto
    gates=("FAST_PULL","ORDER_ALERTS","ORDER_SOURCE_OK","PARTIAL_PROOF")
    for gate in gates:monkeypatch.setenv(auto.PREFIX+gate,"1")
    assert auto.poll_interval("snapshot_acknowledged")==30
    assert auto.poll_interval("empty")==30
    for gate in gates:
        with monkeypatch.context() as disabled:
            disabled.delenv(auto.PREFIX+gate)
            assert auto.poll_interval("snapshot_acknowledged")==stage.INTERVAL
            assert auto.poll_interval("empty")==stage.INTERVAL
    for result in ("source_not_healthy","source_permission_required",
                   "order_alert_permission_required","delivery_uncertain",
                   "ack_unconfirmed","configuration_changed",
                   "order_alert_proof_unverified","prepared_waiting_comment",
                   "unavailable_or_unconfirmed",None):
        assert auto.poll_interval(result)==stage.INTERVAL
    assert auto.poll_interval("source_checking")==30


def standing_fixture(start=T):
    from utils import vendor_order_standing_grant as standing
    root=wire.encode(dict(permit(start),until=(start+timedelta(days=7)).isoformat()))
    base=stage.grant(root,M,start)
    authority={"version":standing.VERSION,"scope_id":str(uuid4()),"scope":standing.SCOPE,
        "technical_lease_seconds":standing.LEASE_SECONDS,"route_sha256":"a"*64,
        "not_before":start.isoformat(),"until":(start+timedelta(days=5)).isoformat(),
        "base_grant_sha256":base[3].hex(),"provider_allows_comment_transfer":True,
        "provider_allows_standing_comment_transfer":True,
        "provider_permission_reference":"CI fixture only, no real authority"}
    return root,base,authority


def test_standing_authority_exact_scope_expiry_and_immutable_epoch():
    from utils import vendor_order_alert_proof as proof,vendor_order_standing_grant as standing
    root,base,authority=standing_fixture()
    raw=wire.encode(authority)
    env={standing.FLAG:"1",standing.PREFIX+"PARTIAL_PROOF":"1"}
    first=proof.permission(raw,base,T,env=env)
    assert first[0]==standing.effective_epoch(sha256(raw).hexdigest(),authority["route_sha256"])
    assert first[1:3]==(T,T+timedelta(days=5))
    assert proof.permission(raw,stage.grant(root,M,T+timedelta(days=2)),T+timedelta(days=2),env=env)==first
    changed=wire.encode(dict(authority,provider_permission_reference="Different actual reference fixture"))
    assert proof.permission(changed,base,T,env=env)[0]!=first[0]
    changed_route=wire.encode(dict(authority,route_sha256="b"*64))
    assert proof.permission(changed_route,base,T,env=env)[0]!=first[0]
    with pytest.raises(stage.Stop):proof.permission(raw,base,T+timedelta(days=5),env=env)
    for wrong in (
        dict(authority,scope="all_sources"),
        dict(authority,route_sha256="invalid"),
        dict(authority,technical_lease_seconds=3600),
        dict(authority,provider_allows_standing_comment_transfer=False),
        dict(authority,provider_allows_comment_transfer=False),
        dict(authority,until=(T+timedelta(days=8)).isoformat()),
        dict(authority,base_grant_sha256="0"*64),
        dict(authority,not_before=(T+timedelta(minutes=1)).isoformat()),
    ):
        with pytest.raises(stage.Stop):proof.permission(wire.encode(wrong),base,T,env=env)
    for wrong_env in ({},{standing.FLAG:"1"},dict(env,**{standing.INCOMPATIBLE[0]:"1"}),
                      dict(env,**{standing.INCOMPATIBLE[1]:"1"}),dict(env,**{standing.FLAG:"true"})):
        with pytest.raises(stage.Stop):proof.permission(raw,base,T,env=wrong_env)
    legacy_order=order_permit(base,str(uuid4()))
    assert proof.permission(wire.encode(legacy_order),base,T,env={})[0]==legacy_order["epoch"]
    with pytest.raises(stage.Stop):proof.permission(wire.encode(legacy_order),base,T,env=env)
    with pytest.raises(stage.Stop):
        proof.permission(wire.encode(dict(legacy_order,until=(T+timedelta(days=2)).isoformat())),base,T,env={})


def test_standing_reader_and_actual_five_minute_mtls_lease_after_24h(tmp_path,monkeypatch):
    from utils import vendor_order_standing_grant as standing,vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    c=Clock();c.stamp=T+timedelta(days=2)
    root,base,authority=standing_fixture();pins=base[0]
    currently=[wire.encode(authority)]
    monkeypatch.setenv(standing.FLAG,"1")
    monkeypatch.setenv(partial.FLAG,"1")
    cfg=lambda stamp:(M,stage.grant(root,M,stamp))
    read_alert=lambda cfg,stamp:proof.permission(currently[0],cfg,stamp)
    grant=read_alert(base,c.now());epoch=grant[0]
    class StandingBrowser(Browser):
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize()
        def comment_evidence(self,mapping,snapshot,row,stamp):
            self.comment_reads+=1
            return proof.evidence(row,None,stamp)
    b=StandingBrowser();pki=certificates(tmp_path/"pki")
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,
                                 max_cycles=2,read_alert_config=read_alert)==0
        assert b.reads==2 and b.comment_reads==1
        first=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(first,pins).observation
        protected=stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid())
        parsed=partial.parse(protected,obs,first,epoch,c.now(),T)
        assert len(parsed)==1 and next(iter(parsed.values()))["state"]=="absent"
        assert next(iter(parsed.values()))["first_seen"]==obs["observed_at"]
        slot=listener.Slot(source,receipt,os.geteuid(),os.getegid(),cfg,c.now,read_alert)
        with server(pki,slot) as peer:
            call=lambda path,method="GET",body=None,ctx=None:asyncio.run(legacy._exchange("127.0.0.1",peer.server_port,
                ctx or client_context(pki),method,path,body))
            with pytest.raises(wire.PullError):call(proof.PATH)
            assert call(wire.GET_PATH)==first and call(proof.PATH)==protected
            assert slot.active[3]==c.now()+timedelta(seconds=standing.LEASE_SECONDS)
            with pytest.raises(wire.PullError):call(proof.PATH,ctx=client_context(pki,client="other"))
            c.sleep(299)
            next_obs=observation(c.now(),3);next_raw=wire.envelope(pins,next_obs)
            items=[]
            for row in next_obs["rows"]:
                ident=partial.key(row)
                if ident in parsed:
                    items.append(partial.evidence(row,stage.timestamp(parsed[ident]["first_seen"]),c.now(),None))
                elif row["visible_order_number"].endswith("0000003"):
                    items.append(partial.evidence(row,c.now(),c.now(),None))
            next_proof=partial.build(next_raw,epoch,items)
            stage.publish(source,proof.FILE,next_proof)
            publish(source,pins,next_obs,c.now())
            assert call(wire.GET_PATH)==first
            c.sleep(1)
            assert call(wire.GET_PATH)==next_raw and call(proof.PATH)==next_proof
            assert slot.active[3]==c.now()+timedelta(seconds=standing.LEASE_SECONDS)
            with pytest.raises(wire.PullError):call(wire.ACK_PATH,"POST",wire.encode({"sha256":sha256(first).hexdigest()}))
            currently[0]=wire.encode(dict(authority,provider_allows_standing_comment_transfer=False))
            assert wire.decode(call(stage.HEALTH_PATH))["state"]=="stopped"
            with pytest.raises(wire.PullError):call(proof.PATH)
            with pytest.raises(wire.PullError):call(wire.ACK_PATH,"POST",wire.encode({"sha256":sha256(next_raw).hexdigest()}))
            assert slot.acknowledged() is None


@pytest.mark.parametrize("failure",["permission_changed","activity_blocked"])
def test_standing_reader_stops_without_new_provider_read_or_retry(tmp_path,monkeypatch,failure):
    from utils import vendor_order_standing_grant as standing,vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    c=Clock();c.stamp=T+timedelta(days=2)
    root,base,authority=standing_fixture()
    monkeypatch.setenv(standing.FLAG,"1")
    monkeypatch.setenv(partial.FLAG,"1")
    cfg=lambda stamp:(M,stage.grant(root,M,stamp))
    def read_alert(cfg,stamp):
        if failure=="permission_changed" and c.seconds>=15:
            raise stage.Stop("permission_changed")
        return proof.permission(wire.encode(authority),cfg,stamp)
    class StandingBrowser(Browser):
        def verify_snapshot(self,mapping,snapshot,clock,authorize):assert authorize()
    b=StandingBrowser(fail=2 if failure=="activity_blocked" else None)
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=3,
                                 read_alert_config=read_alert)==2
        assert b.reads==(1 if failure=="permission_changed" else 2)
        h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        assert h["state"]=="stopped" and h["reason"]==failure


@pytest.mark.parametrize("case,reads,success,reason",[
    ("recover",3,True,"healthy"),
    ("exhaust",4,False,"source_incomplete"),
    ("off",2,False,"source_incomplete"),
    ("unknown",2,False,"source_incomplete"),
    ("blocked",2,False,"activity_blocked"),
    ("auth",2,False,"auth_or_origin_changed"),
    ("scope",2,False,"source_incomplete"),
    ("identity",2,False,"observation_changed"),
    ("revoke",2,False,"permission_changed"),
    ("growth_shared",4,False,"source_incomplete"),
])
def test_incomplete_capture_backoff_is_bounded_and_never_publishes_invalid_input(tmp_path,monkeypatch,capsys,case,reads,success,reason):
    from utils import vendor_order_standing_grant as standing,vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    from utils import vendor_visible_robot as ui
    monkeypatch.setenv(standing.FLAG,"1")
    monkeypatch.setenv(partial.FLAG,"1")
    for flag in standing.INCOMPATIBLE:monkeypatch.setenv(flag,"0")
    monkeypatch.setenv(reader.INCOMPLETE_BACKOFF_FLAG,"0" if case=="off" else "1")
    c=Clock();root,base,authority=standing_fixture();cfg=lambda stamp:(M,stage.grant(root,M,stamp))
    def read_alert(base,stamp):
        if case=="revoke" and c.seconds>300:raise stage.Stop("permission_changed")
        return proof.permission(wire.encode(authority),base,stamp)
    class IncompleteBrowser(Browser):
        confirmations=0
        def read(self,mapping,clock,authorize):
            assert authorize();self.reads+=1
            if self.reads==1:return observation(clock(),1)
            if case=="blocked":raise stage.Stop("activity_blocked")
            if case=="auth":raise ui.RobotError("login_or_origin_changed")
            if case=="scope":raise ui.RobotError("point_scope_changed")
            if case=="unknown":raise stage.Stop("source_incomplete")
            if case=="identity":return observation(clock(),2,rating=2)
            if case=="growth_shared" and self.reads==2:raise ui.VisibleTotalIncreased()
            if self.reads==2 or case in ("exhaust","growth_shared"):
                # Synthetic malformed new capture; real source never passes
                # this to a published snapshot. Do not repair or infer rating.
                current=observation(clock(),2)
                current["rows"][-1]["rating"]=None
                return current
            return observation(clock(),3)
        def confirm_transient(self,clock,authorize):
            assert authorize();self.confirmations+=1
        def verify_snapshot(self,mapping,snapshot,clock,authorize):assert authorize()
        def comment_evidence(self,mapping,snapshot,row,first):
            self.comment_reads+=1
            return proof.evidence(row,None,first)
    b=IncompleteBrowser()
    with directories(tmp_path) as (source,receipt):
        old={}
        def sleep(delay):
            if not old:
                old["snapshot"]=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
                old["ledger"]=stage.read_file(source,partial.LEDGER,wire.MAX_BODY,os.geteuid(),os.getegid())
            if b.reads>=2:
                # The actual listener refuses even an older complete lease
                # throughout incomplete backoff; no ACK or new proof leaves.
                slot=listener.Slot(source,receipt,os.geteuid(),os.getegid(),cfg,c.now,read_alert)
                with pytest.raises(stage.Stop):slot.get()
                assert stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())==old["snapshot"]
                assert stage.read_file(source,partial.LEDGER,wire.MAX_BODY,os.geteuid(),os.getegid())==old["ledger"]
            c.sleep(delay)
        result=reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,sleep,
                                max_cycles=3 if success else 4,read_alert_config=read_alert)
        assert result==(0 if success else 2) and b.reads==reads
        h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        assert (h["state"],h["reason"])==("healthy" if success else "stopped",reason)
        raw=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        snap=wire.parse(raw,base[0]).observation
        grant=proof.permission(wire.encode(authority),base,T)
        ledger=partial.parse_ledger(stage.read_file(source,partial.LEDGER,wire.MAX_BODY,os.geteuid(),os.getegid()),
                                    snap,raw,grant,c.now())
        printed=capsys.readouterr().out
        if success:
            assert c.seconds==600 and b.confirmations==1 and h["last_success"]==c.now().isoformat()
            assert snap["visible_total"]==3 and len(ledger)==2 and b.comment_reads==2
            assert all(x["first_seen"]==c.now().isoformat() for x in ledger.values())
            assert "reason=proof_missing_rating attempt=1 next_cycle_s=300" in printed
        else:
            assert h["last_success"]==T.isoformat() and raw==old["snapshot"] and not ledger and b.comment_reads==0
            if case=="exhaust":
                assert c.seconds==1200 and b.confirmations==2
                assert "attempt=2 next_cycle_s=600" in printed
            elif case=="growth_shared":
                assert c.seconds==1200 and b.confirmations==2
                assert "attempt=1 next_cycle_s=600" in printed
            elif case=="revoke":assert c.seconds==315 and b.confirmations==1
            else:assert c.seconds==300 and b.confirmations==0
        assert "Synthetic point" not in printed and "Заказ №" not in printed


@pytest.mark.parametrize("prior_value",["1","invalid"])
def test_incomplete_backoff_cannot_enter_prior_day_lane(tmp_path,monkeypatch,prior_value):
    from utils import vendor_order_standing_grant as standing,vendor_order_alert_proof as proof,vendor_partial_order_proof as partial,vendor_prior_day_source as prior
    monkeypatch.setenv(standing.FLAG,"1")
    monkeypatch.setenv(partial.FLAG,"1")
    monkeypatch.setenv(reader.INCOMPLETE_BACKOFF_FLAG,"1")
    monkeypatch.setenv(prior.FLAG,prior_value)
    for flag in standing.INCOMPATIBLE:monkeypatch.setenv(flag,"0")
    root,base,authority=standing_fixture()
    cfg=lambda stamp:(M,stage.grant(root,M,stamp))
    read_alert=lambda cfg,stamp:proof.permission(wire.encode(authority),cfg,stamp)
    c=Clock(); b=Browser()
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=3,read_alert_config=read_alert)==2
        assert b.reads==0 and b.comment_reads==0
        h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        assert (h["state"],h["reason"])==("stopped","permission_required")


def test_incomplete_backoff_never_retries_corrupt_retained_proof():
    from utils import vendor_order_standing_grant as standing,vendor_order_alert_proof as proof
    root,base,authority=standing_fixture()
    grant=proof.permission(wire.encode(authority),base,T,env={standing.FLAG:"1",standing.PREFIX+"PARTIAL_PROOF":"1"})
    now=T+timedelta(minutes=5)
    normal=dict(enabled=True,previous=observation(T),last=T,grant=grant,now=now,consecutive=0)
    # A previous staged proof failure is not a new incomplete capture.
    assert reader.incomplete_delay(stage.ProofIncomplete("proof_missing_rating"),**normal) is None
    assert reader.incomplete_delay(reader.SourceIncomplete("proof_missing_rating"),**normal)==300
    assert reader.incomplete_delay(reader.SourceIncomplete("proof_missing_rating"),**dict(normal,consecutive=2)) is None
    assert reader.incomplete_delay(reader.SourceIncomplete("proof_missing_rating"),**dict(normal,now=T+timedelta(minutes=31))) is None
    assert reader.incomplete_delay(reader.SourceIncomplete("proof_missing_rating"),**dict(normal,now=T+timedelta(minutes=29))) is None
    assert reader.incomplete_delay(reader.SourceIncomplete("proof_missing_rating"),**dict(normal,grant=(grant[0],grant[1],now+timedelta(seconds=30),grant[3]))) is None


def test_incomplete_backoff_corrupt_retained_snapshot_stops_before_browser(tmp_path,monkeypatch):
    from utils import vendor_order_standing_grant as standing,vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    monkeypatch.setenv(standing.FLAG,"1")
    monkeypatch.setenv(partial.FLAG,"1")
    monkeypatch.setenv(reader.INCOMPLETE_BACKOFF_FLAG,"1")
    root,base,authority=standing_fixture()
    cfg=lambda stamp:(M,stage.grant(root,M,stamp))
    read_alert=lambda cfg,stamp:proof.permission(wire.encode(authority),cfg,stamp)
    c=Clock(); b=Browser()
    with directories(tmp_path) as (source,receipt):
        old=observation(T,1);old["rows"][0]["rating"]=None
        raw=publish(source,base[0],old,T)
        stage.publish(source,partial.LEDGER,partial.ledger(raw,read_alert(base,T)[0],[]))
        c.sleep(300)
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=3,read_alert_config=read_alert)==2
        assert b.reads==0 and b.comment_reads==0
        h=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        assert (h["state"],h["reason"])==("stopped","source_incomplete")
        assert stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())==raw


def test_standing_adjacent_day_retains_exact_previous_witness_only():
    from utils import vendor_order_standing_grant as standing,vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    root,base,authority=standing_fixture()
    old_at=T+timedelta(days=2,hours=10,minutes=55)
    at=old_at+timedelta(minutes=5)
    env={standing.FLAG:"1",partial.FLAG:"1"}
    grant=proof.permission(wire.encode(authority),stage.grant(root,M,at),at,env=env)
    old=observation(old_at,1);prior=old["rows"][0]
    day=at.astimezone(stage.MOSCOW).date();before=day-timedelta(days=1)
    raw=[{"order":"Заказ № "+prior["visible_order_number"],"address":prior["source_key"],"day":"Вчера","rating":prior["rating"]},
         {"order":f"Заказ № {day.strftime('%y%m%d')}-0000002","address":M["point0"],"day":"Сегодня","rating":2}]
    current=pack_observation(M,raw,2,at,before,day)
    markers=partial.rollover(old,current,M,grant,at)
    assert len(markers)==1 and next(iter(markers.values()))["first_seen"]==at.isoformat()
    raw[0]["rating"]=3
    changed=pack_observation(M,raw,2,at,before,day)
    assert partial.rollover(old,changed,M,grant,at) is None
    absent=pack_observation(M,raw[1:],1,at,before,day)
    assert partial.rollover(old,absent,M,grant,at) is None


def test_terminal_missing_reader_114_to_134_then_exact_reappearance(tmp_path,monkeypatch):
    from utils import vendor_order_standing_grant as standing,vendor_partial_order_proof as partial
    from utils import vendor_order_alert_proof as proof,vendor_visibility_tombstones as missing
    for name in standing.INCOMPATIBLE:monkeypatch.setenv(name,"0")
    monkeypatch.setenv(standing.FLAG,"1")
    monkeypatch.setenv(partial.FLAG,"1")
    monkeypatch.setenv(missing.FLAG,"1")
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp))
    pins=cfg(T)[1][0];grant=(str(uuid4()),T-timedelta(minutes=1),T+timedelta(hours=1),b"k"*32)
    old=observation(T,114);old_raw=wire.envelope(pins,old)
    monkeypatch.setenv(missing.START,sha256(old_raw).hexdigest())
    class LifecycleBrowser(Browser):
        def read(self,mapping,clock,authorize=lambda:True):
            assert authorize();self.reads+=1
            complete=observation(clock(),136)
            rows=complete["rows"][2:] if self.reads==1 else complete["rows"]
            return dict(complete,rows=rows,visible_total=len(rows))
        def verify_snapshot(self,mapping,snapshot,clock,authorize):assert authorize()
        def comment_evidence(self,mapping,snapshot,row,first):
            self.comment_reads+=1
            return proof.evidence(row,None,first)
    b=LifecycleBrowser()
    with directories(tmp_path) as (source,receipt):
        publish(source,pins,old,T)
        stage.publish(source,partial.LEDGER,partial.ledger(old_raw,grant[0],[partial.marker(old["rows"][0],T)]))
        c.sleep(300)
        run=lambda:reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,max_cycles=1,
                                       read_alert_config=lambda base,stamp:grant)
        assert run()==0
        newraw=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        new=wire.parse(newraw,pins).observation
        assert new["visible_total"]==134 and b.comment_reads==22
        tombs=missing.load(source,os.geteuid(),os.getegid(),newraw,grant)
        assert len(tombs)==2
        ledger=partial.parse_ledger(stage.read_file(source,partial.LEDGER,wire.MAX_BODY,os.geteuid(),os.getegid()),new,newraw,grant,c.now())
        assert len(ledger)==22
        assert all(partial.key(x) not in ledger for x in old["rows"][:2])
        c.sleep(300)
        assert run()==0  # actual restart: exact reappearance not a new proof
        restoredraw=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        restored=wire.parse(restoredraw,pins).observation
        assert restored["visible_total"]==136 and b.comment_reads==44
        assert missing.load(source,os.geteuid(),os.getegid(),restoredraw,grant)==tombs
        ledger=partial.parse_ledger(stage.read_file(source,partial.LEDGER,wire.MAX_BODY,os.geteuid(),os.getegid()),restored,restoredraw,grant,c.now())
        assert len(ledger)==22 and all(partial.key(x) not in ledger for x in old["rows"][:2])
        # Torn/removed tombstone file cannot construct an empty replacement.
        os.unlink(missing.FILE,dir_fd=source);c.sleep(300)
        assert run()==2 and b.reads==2


def test_terminal_missing_plan_refuses_changed_reappeared_and_incomplete(monkeypatch):
    from utils import vendor_visibility_tombstones as missing
    grant=(str(uuid4()),T-timedelta(minutes=1),T+timedelta(hours=1),b"k"*32)
    old=observation(T,3);stamp=T+timedelta(minutes=5);cur=observation(stamp,4)
    cur=dict(cur,rows=cur["rows"][1:],visible_total=3)
    fresh,baseline,tombs,reappeared,withdrawn=missing.plan(M,old,cur,grant,stamp,{})
    assert len(fresh)==len(tombs)==len(withdrawn)==1 and not baseline and not reappeared
    later=stamp+timedelta(minutes=5)
    changed=observation(later,4,rating=1)
    with pytest.raises(stage.Stop,match="observation_changed"):
        missing.plan(M,cur,changed,grant,later,tombs)
    with pytest.raises(stage.Stop):
        missing.plan(M,old,dict(cur,pagination_complete=False),grant,stamp,{})
    with pytest.raises(stage.Stop,match="observation_changed"):
        missing.plan(M,old,observation(stamp,4,rating=3),grant,stamp,{})
    with pytest.raises(stage.Stop):
        missing.plan(M,old,dict(cur,visible_total=99),grant,stamp,{})


@pytest.mark.parametrize("enabled,first_guard,expected_checks,expected_age",[
    (False,30,4,210),(True,30,2,120),(True,70,1,75)])
def test_early_source_publication_reserves_delivery_without_relaxing_guard(tmp_path,monkeypatch,enabled,first_guard,expected_checks,expected_age):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    from utils import vendor_order_standing_grant as standing
    for name in standing.INCOMPATIBLE:monkeypatch.setenv(name,"0")
    monkeypatch.setenv(standing.FLAG,"1")
    monkeypatch.setenv(partial.FLAG,"1")
    monkeypatch.setenv(reader.EARLY_PUBLISH_FLAG,"1" if enabled else "0")
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));pins=cfg(T)[1][0]
    grant=(str(uuid4()),T-timedelta(minutes=1),T+timedelta(hours=1),b"k"*32)
    class Slow(Browser):
        def read(self,mapping,clock,authorize):
            assert authorize();self.reads+=1
            return observation(clock(),1 if self.reads==1 else 7)
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize();c.sleep(first_guard if self.reads==1 else 30)
        def comment_evidence(self,mapping,snapshot,row,first):
            self.comment_reads+=1;c.sleep(45)
            return proof.evidence(row,None,first)
    b=Slow()
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,
                                 max_cycles=2,read_alert_config=lambda b,t:grant)==0
        snap=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(snap,pins).observation
        items=partial.parse(stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid()),
                            obs,snap,grant[0],c.now(),grant[1])
        age=(c.now()-stage.timestamp(obs["observed_at"])).total_seconds()
        assert obs["visible_total"]==7 and len(items)==6 and b.comment_reads==expected_checks
        assert sum(x["state"]=="absent" for x in items.values())==expected_checks
        assert sum(x["reason"]=="scan_budget" for x in items.values())==6-expected_checks
        assert age==expected_age
        # The old 30-second internal polling phase can cross 225s, while
        # the early candidate retains a real claim window without lowering it.
        assert (age+30<225)==enabled
        assert stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())["state"]=="healthy"


def test_early_publication_fair_rotation_new_arrivals_prior_witnesses_and_restart(tmp_path,monkeypatch):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    from utils import vendor_order_standing_grant as standing
    for name in standing.INCOMPATIBLE:monkeypatch.setenv(name,"0")
    monkeypatch.setenv(standing.FLAG,"1")
    monkeypatch.setenv(partial.FLAG,"1")
    monkeypatch.setenv(reader.EARLY_PUBLISH_FLAG,"1")
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));pins=cfg(T)[1][0]
    grant=(str(uuid4()),T-timedelta(minutes=1),T+timedelta(hours=1),b"k"*32)
    old=observation(T,44);old_raw=wire.envelope(pins,old)
    earlier={partial.key(x) for x in old["rows"]}
    first_37={partial.key(x) for x in observation(T+timedelta(minutes=5),81)["rows"]}-earlier
    assert len(first_37)==37
    class Busy(Browser):
        def __init__(self):
            super().__init__();self.read_times=[];self.checked=[]
        def read(self,mapping,clock,authorize):
            assert authorize();self.reads+=1;self.read_times.append(clock());self.checked.append([])
            return observation(clock(),81+(self.reads-1)*3)
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize();c.sleep(10)
        def comment_evidence(self,mapping,snapshot,row,first):
            self.checked[-1].append(partial.key(row));c.sleep(2)
            return proof.evidence(row,None,first)
    b=Busy()
    def state(source):
        snap=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(snap,pins).observation
        ledger=partial.parse_ledger(stage.read_file(source,partial.LEDGER,wire.MAX_BODY,os.geteuid(),os.getegid()),obs,snap,grant,c.now())
        items=partial.parse(stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid()),
                            obs,snap,grant[0],c.now(),grant[1])
        return obs,ledger,items
    with directories(tmp_path) as (source,receipt):
        publish(source,pins,old,T)
        stage.publish(source,partial.LEDGER,partial.ledger(old_raw,grant[0],[partial.marker(x,T) for x in old["rows"]]))
        stage.publish(source,proof.FILE,partial.build(old_raw,grant[0],[partial.evidence(x,T,T) for x in old["rows"]]))
        c.sleep(300)
        run=lambda n:reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,
                                      max_cycles=n,read_alert_config=lambda b,t:grant)
        assert run(7)==0
        assert all(len(x)==reader.EARLY_MAX_COMMENT_CHECKS for x in b.checked)
        assert all(y-x==timedelta(seconds=300) for x,y in zip(b.read_times,b.read_times[1:]))
        # Within a bounded sequence every initially new witness gets actual
        # fresh verification even with earlier (potentially delivered) witnesses
        # and continued arrivals. No oscillation among the oldest 16 IDs.
        assert first_37<=set().union(*(set(x) for x in b.checked[:4]))
        assert earlier<=set().union(*(set(x) for x in b.checked))
        obs,ledger,items=state(source)
        assert len(ledger)==len(items)==obs["visible_total"]==99
        assert all(items[k]["first_seen"]==ledger[k]["first_seen"] for k in ledger)
        assert set(os.listdir(source))=={"latest.json","health.json",partial.LEDGER,proof.FILE}
        # Restart seeds scheduling only from validated previous proof. No
        # new persisted priority identities, new source requests, or first_seen.
        before={k:v["first_seen"] for k,v in ledger.items()}
        c.sleep(300-(c.now()-b.read_times[-1]).total_seconds())
        assert run(1)==0
        after,ledger2,items2=state(source)
        assert b.read_times[-1]-b.read_times[-2]==timedelta(seconds=300)
        assert len(b.checked[-1])==16 and first_37<=ledger2.keys()
        assert all(ledger2[k]["first_seen"]==v for k,v in before.items())
        assert len(ledger2)==len(items2)==after["visible_total"]==102
        assert set(os.listdir(source))=={"latest.json","health.json",partial.LEDGER,proof.FILE}


def test_early_publication_keeps_full_final_guard_and_rejects_nonstanding(tmp_path,monkeypatch):
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    from utils import vendor_order_standing_grant as standing
    for name in standing.INCOMPATIBLE:monkeypatch.setenv(name,"0")
    monkeypatch.setenv(standing.FLAG,"1")
    monkeypatch.setenv(partial.FLAG,"1")
    monkeypatch.setenv(reader.EARLY_PUBLISH_FLAG,"1")
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));pins=cfg(T)[1][0]
    grant=(str(uuid4()),T-timedelta(minutes=1),T+timedelta(hours=1),b"k"*32)
    class Changed(Browser):
        def read(self,mapping,clock,authorize):
            assert authorize();self.reads+=1
            return observation(clock(),1 if self.reads==1 else 3)
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize()
            if self.reads==2:raise stage.Stop("observation_changed")
        def comment_evidence(self,mapping,snapshot,row,first):
            self.comment_reads+=1
            return proof.evidence(row,None,first)
    b=Changed()
    with directories(tmp_path) as (source,receipt):
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,
                                 max_cycles=2,read_alert_config=lambda b,t:grant)==2
        oldraw=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        assert wire.parse(oldraw,pins).observation==observation(T,1)
        assert b.comment_reads==2
        health=stage.valid_health(stage.read_file(source,"health.json",4096,os.geteuid(),os.getegid()),c.now())
        assert health["state"]=="stopped" and health["reason"]=="observation_changed"
        monkeypatch.setenv(standing.FLAG,"0")
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,
                                 max_cycles=1,read_alert_config=lambda b,t:grant)==2
        assert b.reads==2


@pytest.mark.parametrize("enabled,expected_age,expected_checks,expected_capacity",[
    (False,160,75,3),(True,42,16,15)])
def test_early_publication_modeled_multi_record_claim_capacity(tmp_path,monkeypatch,enabled,expected_age,expected_checks,expected_capacity):
    """Same 5-minute cycle, same 225/75s margins, synthetic 10s delivery."""
    from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
    from utils import vendor_order_standing_grant as standing
    for name in standing.INCOMPATIBLE:monkeypatch.setenv(name,"0")
    monkeypatch.setenv(standing.FLAG,"1")
    monkeypatch.setenv(partial.FLAG,"1")
    monkeypatch.setenv(reader.EARLY_PUBLISH_FLAG,"1" if enabled else "0")
    c=Clock();raw=wire.encode(permit(T));cfg=lambda stamp:(M,stage.grant(raw,M,stamp));pins=cfg(T)[1][0]
    grant=(str(uuid4()),T-timedelta(minutes=1),T+timedelta(hours=1),b"k"*32)
    old=observation(T,44);old_raw=wire.envelope(pins,old)
    earlier={partial.key(x) for x in old["rows"]}
    new_ids={partial.key(x) for x in observation(T+timedelta(minutes=5),81)["rows"]}-earlier
    assert len(new_ids)==37
    class Busy(Browser):
        def read(self,mapping,clock,authorize):
            assert authorize();self.reads+=1;return observation(clock(),81)
        def verify_snapshot(self,mapping,snapshot,clock,authorize):
            assert authorize();c.sleep(10)
        def comment_evidence(self,mapping,snapshot,row,first):
            self.comment_reads+=1;c.sleep(2);return proof.evidence(row,None,first)
    b=Busy()
    with directories(tmp_path) as (source,receipt):
        publish(source,pins,old,T)
        stage.publish(source,partial.LEDGER,partial.ledger(old_raw,grant[0],[partial.marker(x,T) for x in old["rows"]]))
        stage.publish(source,proof.FILE,partial.build(old_raw,grant[0],[partial.evidence(x,T,T) for x in old["rows"]]))
        c.sleep(300)
        assert reader.run_cycles(b,source,os.geteuid(),os.getegid(),cfg,c.now,c.mono,c.sleep,
                                 max_cycles=1,read_alert_config=lambda b,t:grant)==0
        snap=stage.read_file(source,"latest.json",wire.MAX_BODY,os.geteuid(),os.getegid())
        obs=wire.parse(snap,pins).observation
        items=partial.parse(stage.read_file(source,proof.FILE,wire.MAX_BODY,os.geteuid(),os.getegid()),obs,snap,grant[0],c.now(),grant[1])
        at=stage.timestamp(obs["observed_at"]);age=(c.now()-at).total_seconds()
        assert age==expected_age and b.comment_reads==expected_checks
        assert b.reads==1 and obs["visible_total"]==81 and len(items)==81
        # Model only verified newly pending records, not prior delivered
        # witnesses. Allow a full 30s poll phase and conservative 10s per
        # complete claim+delivery; stop before either unchanged margin or
        # the next regular source cycle. These are not live latency estimates.
        available=sum(items[k]["state"] in ("visible","absent") for k in new_ids)
        tick=c.now()+timedelta(seconds=30);capacity=0
        while capacity<available:
            finish=tick+timedelta(seconds=10)
            if (tick-at>timedelta(seconds=225) or grant[2]<=tick+timedelta(seconds=75)
                    or finish-at>timedelta(seconds=225) or finish-at>=timedelta(seconds=300)):break
            capacity+=1;tick=finish
        assert capacity==expected_capacity


def test_vendor_business_clock_and_relative_group_dates_midnight():
    # The source contains relative date headings; order prefixes are irrelevant.
    before=datetime(2026,12,27,20,59,59,tzinfo=timezone.utc)
    edge=datetime(2026,12,27,21,0,tzinfo=timezone.utc)
    aligned=datetime(2026,12,28,0,0,tzinfo=timezone.utc)
    assert not reader.relative_day_ambiguous(before)
    assert reader.relative_day_ambiguous(edge)
    assert reader.relative_day_ambiguous(aligned-timedelta(seconds=1))
    assert not reader.relative_day_ambiguous(aligned)
    class Page:
        def __init__(self,value):self.value=value
        def evaluate(self,script):
            assert script==reader.CLOCK_CONTEXT
            return self.value
    value={"zone":"Europe/Moscow","day":"2026-12-28","offset_minutes":-180,
           "epoch_ms":int(edge.timestamp()*1000)}
    reader.verify_business_clock(Page(value),lambda:edge)
    for wrong in (dict(value,zone="UTC"),dict(value,day="2026-12-27"),
                  dict(value,offset_minutes=0),dict(value,epoch_ms=value["epoch_ms"]-31000)):
        with pytest.raises(reader.SourceIncomplete):reader.verify_business_clock(Page(wrong),lambda:edge)
    with pytest.raises(reader.SourceIncomplete):reader.relative_day_ambiguous(edge.replace(tzinfo=None))
    raw=[{"order":"Заказ № 261225-0000001","address":M["point0"],"day":"Сегодня","rating":5},
         {"order":"Заказ № 261226-0000002","address":M["point1"],"day":"Вчера","rating":2}]
    day=edge.astimezone(stage.MOSCOW).date()
    obs=pack_observation(M,raw,2,edge,day-timedelta(days=1),day)
    links=[{k:x[k] for k in ("order","address","day")}|{"date":date}
           for x,date in zip(raw,("2026-12-28","2026-12-27"))]
    reader.verify_group_dates(links,obs,M)
    assert obs["rows"][0]["display_group_day"]=="2026-12-28"
    assert obs["rows"][0]["visible_order_number"].startswith("261225")
    for bad in ([dict(links[0],date="2026-12-27"),links[1]],
                [links[0],dict(links[1],date="2026-12-28")],
                [links[0],None],[links[0]],[],[links[0],links[0]],
                [dict(links[0],address=M["point1"]),links[1]]):
        with pytest.raises(reader.DateContextUnverified):reader.verify_group_dates(bad,obs,M)
    empty=pack_observation(M,[],0,edge,day-timedelta(days=1),day)
    with pytest.raises(reader.DateContextUnverified):reader.verify_group_dates([],empty,M)


def test_date_context_mismatch_defers_without_repeat_navigation_or_proof_write(tmp_path,monkeypatch):
    c=Clock();c.stamp=datetime(2026,12,27,20,55,tzinfo=timezone.utc)
    original=c.stamp;raw=wire.encode(permit(original))
    cfg=lambda stamp:(M,stage.grant(raw,M,stamp))
    class DateBrowser(Browser):
        def __init__(self):super().__init__();self.blocked=False
        def date_context_ready(self,stamp):
            if not reader.relative_day_ambiguous(stamp):self.blocked=False
            return not self.blocked
        def read(self,mapping,clock,authorize=lambda:True):
            assert authorize();self.reads+=1
            if reader.relative_day_ambiguous(clock()):
                self.blocked=True
                raise reader.DateContextUnverified()
            return observation(clock(),self.reads)
    b=DateBrowser();watch=[]
    monkeypatch.setattr(reader,"notify",lambda msg:watch.append(msg))
    with directories(tmp_path) as (source,receipt):
        uid=os.geteuid();gid=os.getegid()
        assert reader.run_cycles(b,source,uid,gid,cfg,c.now,c.mono,c.sleep,max_cycles=3)==0
        # First known good snapshot, one mismatching read at midnight, then
        # zero further source navigation while the calendars still disagree.
        assert b.reads==2 and b.comment_reads==0
        health_raw=stage.read_file(source,"health.json",4096,uid,gid)
        h=wire.decode(health_raw,limit=4096)
        assert h["state"]=="checking" and h["last_success"]==original.isoformat()
        # Consumer independently treats the retained snapshot as stale, so
        # no transport may serve it while the date context is unresolved.
        stale=stage.valid_health(health_raw,c.now())
        assert stale["state"]=="stopped" and stale["reason"]=="heartbeat_stale"
        retained=stage.read_file(source,"latest.json",wire.MAX_BODY,uid,gid)
        assert wire.parse(retained,cfg(original)[1][0]).observation["observed_at"]==original.isoformat()
        with pytest.raises(FileNotFoundError):stage.read_file(source,reader.alert_proof.FILE,wire.MAX_BODY,uid,gid)
        assert "WATCHDOG=1" in watch
        # No reset/deletion: the last good stage is still the comparison
        # witness. The same browser may resume its next ordinary cadence
        # only after the calendars align.
        c.stamp=datetime(2026,12,27,23,56,tzinfo=timezone.utc)
        assert reader.run_cycles(b,source,uid,gid,cfg,c.now,c.mono,c.sleep,max_cycles=2)==0
        assert b.reads==3 and b.comment_reads==0
        h=stage.valid_health(stage.read_file(source,"health.json",4096,uid,gid),c.now())
        assert h["state"]=="healthy" and h["last_success"]==datetime(2026,12,28,0,1,tzinfo=timezone.utc).isoformat()
        assert retained!=stage.read_file(source,"latest.json",wire.MAX_BODY,uid,gid)


@pytest.mark.parametrize("case",["success","missing_today","wrong_rating","wrong_point","wrong_digest",
                                 "shifted_marker","no_absolute_proof","bad_withdraw_count"])
def test_one_shot_calendar_correction_preserves_identity_and_archive(tmp_path,monkeypatch,case):
    from utils import vendor_order_standing_grant as standing,vendor_partial_order_proof as partial
    from utils import vendor_order_alert_proof as proof,vendor_visibility_tombstones as missing
    for name in standing.INCOMPATIBLE:monkeypatch.setenv(name,"0")
    for flag in (standing.FLAG,partial.FLAG,missing.FLAG,reader.CALENDAR_RECOVERY_FLAG):
        monkeypatch.setenv(flag,"1")
    old_at=datetime(2026,12,27,21,31,tzinfo=timezone.utc)
    at=datetime(2026,12,28,0,1,tzinfo=timezone.utc)
    c=Clock();c.stamp=at
    cfgraw=wire.encode(permit(old_at));cfg=lambda stamp:(M,stage.grant(cfgraw,M,stamp))
    pins=cfg(old_at)[1][0];grant=(str(uuid4()),old_at-timedelta(minutes=1),at+timedelta(hours=1),b"k"*32)
    day=at.astimezone(stage.MOSCOW).date()
    def card(n,group,rating=5,point="point0"):
        return {"order":f"Заказ № 261225-{n:07d}","address":M[point],"day":group,"rating":rating}
    def obs(stamp,rows):return pack_observation(M,rows,len(rows),stamp,day-timedelta(days=1),day)
    old=obs(old_at,[card(1,"Сегодня"),card(2,"Сегодня",2),card(3,"Вчера")])
    oldraw=wire.envelope(pins,old)
    prior_markers=[partial.marker(old["rows"][0],old_at)] if case=="shifted_marker" else []
    ledgerraw=partial.ledger(oldraw,grant[0],prior_markers)
    retired=obs(old_at,[card(9,"Вчера")])["rows"][0]
    prior_tombs={missing.identity(grant,retired):missing.witness(grant,retired)}
    tombraw=missing.encode(oldraw,grant,prior_tombs)
    for k,data in (("WIRE",oldraw),("LEDGER",ledgerraw),("TOMBSTONES",tombraw)):
        monkeypatch.setenv(reader.CALENDAR_RECOVERY_PREFIX+k,
                           "0"*64 if k=="WIRE" and case=="wrong_digest" else sha256(data).hexdigest())
    monkeypatch.setenv(reader.CALENDAR_RECOVERY_PREFIX+"SHIFT_COUNT","2")
    monkeypatch.setenv(reader.CALENDAR_RECOVERY_PREFIX+"UNCHANGED_COUNT","0")
    monkeypatch.setenv(reader.CALENDAR_RECOVERY_PREFIX+"WITHDRAW_COUNT","0" if case=="bad_withdraw_count" else "1")
    rows=[card(1,"Вчера"),card(2,"Вчера",2),card(4,"Сегодня")]
    if case=="missing_today":rows=rows[1:]
    if case=="wrong_rating":rows[1]=card(2,"Вчера",1)
    if case=="wrong_point":rows[1]=card(2,"Вчера",2,"point1")
    class CorrectionBrowser(Browser):
        def read(self,mapping,clock,authorize):
            assert authorize();self.reads+=1;return obs(clock(),rows)
        def verify_snapshot(self,mapping,snapshot,clock,authorize):assert authorize()
        def verify_calendar_recovery(self,mapping,snapshot,clock,authorize):
            assert authorize();self.guards+=1
            if case=="no_absolute_proof":raise stage.Stop("observation_changed")
        def comment_evidence(self,mapping,snapshot,row,first):
            self.comment_reads+=1;return proof.evidence(row,None,first)
    b=CorrectionBrowser();b.guards=0
    with directories(tmp_path) as (source,receipt):
        uid=os.geteuid();gid=os.getegid()
        publish(source,pins,old,old_at)
        stage.publish(source,partial.LEDGER,ledgerraw)
        stage.publish(source,missing.FILE,tombraw,mode=0o600)
        run=lambda:reader.run_cycles(b,source,uid,gid,cfg,c.now,c.mono,c.sleep,max_cycles=1,
                                       read_alert_config=lambda base,stamp:grant)
        if case!="success":
            assert run()==2
            assert b.comment_reads==0
            assert stage.read_file(source,"latest.json",wire.MAX_BODY,uid,gid)==oldraw
            assert stage.read_file(source,partial.LEDGER,wire.MAX_BODY,uid,gid)==ledgerraw
            assert stage.read_file(source,missing.FILE,wire.MAX_BODY,uid,gid,mode=0o600)==tombraw
            with pytest.raises(FileNotFoundError):
                stage.read_file(source,reader.CALENDAR_RECOVERY_ARCHIVE,wire.MAX_BODY,uid,gid,mode=0o600)
            return
        assert run()==0 and b.guards==2 and b.comment_reads==1
        newraw=stage.read_file(source,"latest.json",wire.MAX_BODY,uid,gid)
        new=wire.parse(newraw,pins).observation
        archive=stage.read_file(source,reader.CALENDAR_RECOVERY_ARCHIVE,wire.MAX_BODY,uid,gid,mode=0o600)
        a=wire.decode(archive)
        assert len(a["shifted"])==2 and len(a["withdrawn"])==1
        assert a["prior_sha256"]["WIRE"]==sha256(oldraw).hexdigest() and a["new_wire_sha256"]==sha256(newraw).hexdigest()
        assert "261225" not in archive.decode()
        tombs=missing.load(source,uid,gid,newraw,grant)
        assert len(tombs)==2 and all(tombs[k]==v for k,v in prior_tombs.items())
        markers=partial.parse_ledger(stage.read_file(source,partial.LEDGER,wire.MAX_BODY,uid,gid),new,newraw,grant,c.now())
        assert len(markers)==1 and next(iter(markers.values()))["visible_order_number"].endswith("0000004")
        assert next(iter(markers.values()))["first_seen"]==at.isoformat()
        c.sleep(300)
        assert run()==0 and b.guards==2 and b.comment_reads==2
        assert stage.read_file(source,reader.CALENDAR_RECOVERY_ARCHIVE,wire.MAX_BODY,uid,gid,mode=0o600)==archive
        finalraw=stage.read_file(source,"latest.json",wire.MAX_BODY,uid,gid)
        final=wire.parse(finalraw,pins).observation
        assert partial.parse_ledger(stage.read_file(source,partial.LEDGER,wire.MAX_BODY,uid,gid),final,finalraw,grant,c.now())==markers


@pytest.mark.parametrize("case",["success","success_new","missing_count","wrong_count","noncanonical_count",
                                 "unchanged_nonmarker","shifted_active","changed_active","no_absolute_proof"])
def test_mixed_calendar_correction_91_shift_3_exact_active(tmp_path,monkeypatch,case):
    from utils import vendor_order_standing_grant as standing,vendor_partial_order_proof as partial
    from utils import vendor_order_alert_proof as proof,vendor_visibility_tombstones as missing
    for name in standing.INCOMPATIBLE:monkeypatch.setenv(name,"0")
    for flag in (standing.FLAG,partial.FLAG,missing.FLAG,reader.CALENDAR_RECOVERY_FLAG):
        monkeypatch.setenv(flag,"1")
    old_at=datetime(2026,12,27,23,55,tzinfo=timezone.utc)
    at=datetime(2026,12,28,5,30,tzinfo=timezone.utc)
    c=Clock();c.stamp=at
    cfgraw=wire.encode(permit(old_at));cfg=lambda stamp:(M,stage.grant(cfgraw,M,stamp))
    pins=cfg(old_at)[1][0];grant=(str(uuid4()),old_at-timedelta(minutes=1),at+timedelta(hours=1),b"k"*32)
    day=at.astimezone(stage.MOSCOW).date()
    def card(n,group,rating=5):
        return {"order":f"Заказ № 261225-{n:07d}","address":M["point0"],"day":group,"rating":rating}
    def obs(stamp,rows):return pack_observation(M,rows,len(rows),stamp,day-timedelta(days=1),day)
    old=obs(old_at,[card(n,"Сегодня") for n in range(1,95)])
    oldraw=wire.envelope(pins,old)
    active={92,93,94}
    if case=="unchanged_nonmarker":active.remove(94)
    if case=="shifted_active":active.add(91);active.remove(94)
    prior_markers=[partial.marker(row,old_at) for row in old["rows"] if int(row["visible_order_number"].split("-")[-1]) in active]
    ledgerraw=partial.ledger(oldraw,grant[0],prior_markers)
    tombraw=missing.encode(oldraw,grant,{})
    for k,data in (("WIRE",oldraw),("LEDGER",ledgerraw),("TOMBSTONES",tombraw)):
        monkeypatch.setenv(reader.CALENDAR_RECOVERY_PREFIX+k,sha256(data).hexdigest())
    monkeypatch.setenv(reader.CALENDAR_RECOVERY_PREFIX+"SHIFT_COUNT","91")
    monkeypatch.setenv(reader.CALENDAR_RECOVERY_PREFIX+"WITHDRAW_COUNT","0")
    if case=="missing_count":monkeypatch.delenv(reader.CALENDAR_RECOVERY_PREFIX+"UNCHANGED_COUNT",raising=False)
    else:monkeypatch.setenv(reader.CALENDAR_RECOVERY_PREFIX+"UNCHANGED_COUNT",
                           {"wrong_count":"2","noncanonical_count":"03"}.get(case,"3"))
    rows=[card(n,"Вчера" if n<=91 else "Сегодня",2 if case=="changed_active" and n==94 else 5) for n in range(1,95)]
    if case=="success_new":rows.append(card(95,"Сегодня"))
    prior_proofs=[partial.evidence(row,old_at,old_at,raw="Original synthetic comment") for row in prior_markers]
    class CorrectionBrowser(Browser):
        guards=0
        def read(self,mapping,clock,authorize):
            assert authorize();self.reads+=1;return obs(clock(),rows)
        def verify_snapshot(self,mapping,snapshot,clock,authorize):assert authorize()
        def verify_calendar_recovery(self,mapping,snapshot,clock,authorize):
            assert authorize();self.guards+=1
            if case=="no_absolute_proof":raise stage.Stop("observation_changed")
        def comment_evidence(self,mapping,snapshot,row,first):
            self.comment_reads+=1;return proof.evidence(row,None,first)
    b=CorrectionBrowser()
    with directories(tmp_path) as (source,receipt):
        uid=os.geteuid();gid=os.getegid()
        publish(source,pins,old,old_at)
        stage.publish(source,partial.LEDGER,ledgerraw)
        stage.publish(source,proof.FILE,partial.build(oldraw,grant[0],prior_proofs))
        stage.publish(source,missing.FILE,tombraw,mode=0o600)
        run=lambda:reader.run_cycles(b,source,uid,gid,cfg,c.now,c.mono,c.sleep,max_cycles=1,
                                       read_alert_config=lambda base,stamp:grant)
        if case not in ("success","success_new"):
            assert run()==2 and b.comment_reads==0
            assert stage.read_file(source,"latest.json",wire.MAX_BODY,uid,gid)==oldraw
            assert stage.read_file(source,partial.LEDGER,wire.MAX_BODY,uid,gid)==ledgerraw
            assert stage.read_file(source,missing.FILE,wire.MAX_BODY,uid,gid,mode=0o600)==tombraw
            with pytest.raises(FileNotFoundError):
                stage.read_file(source,reader.CALENDAR_RECOVERY_ARCHIVE,wire.MAX_BODY,uid,gid,mode=0o600)
            return
        assert run()==0 and b.guards==2 and b.comment_reads==(4 if case=="success_new" else 3)
        newraw=stage.read_file(source,"latest.json",wire.MAX_BODY,uid,gid)
        new=wire.parse(newraw,pins).observation
        archive=stage.read_file(source,reader.CALENDAR_RECOVERY_ARCHIVE,wire.MAX_BODY,uid,gid,mode=0o600)
        a=wire.decode(archive)
        assert a["version"]=="wokker-vendor-calendar-correction-v2"
        assert len(a["shifted"])==91 and len(a["unchanged"])==3 and not a["withdrawn"]
        assert all(x["old_witness"]==x["new_witness"] for x in a["unchanged"])
        assert "261225" not in archive.decode()
        markers=partial.parse_ledger(stage.read_file(source,partial.LEDGER,wire.MAX_BODY,uid,gid),new,newraw,grant,c.now())
        original={partial.key(row):row for row in prior_markers}
        assert all(markers[k]==v for k,v in original.items())
        if case=="success_new":
            additions=set(markers)-set(original)
            assert len(additions)==1 and markers[next(iter(additions))]["first_seen"]==at.isoformat()
        else:assert markers==original
        refreshed=partial.parse(stage.read_file(source,proof.FILE,wire.MAX_BODY,uid,gid),new,newraw,grant[0],c.now(),grant[1])
        assert set(refreshed)==set(markers)
        assert all(refreshed[k]["first_seen"]==v["first_seen"] and refreshed[k]["state"]=="unverified"
                   and refreshed[k]["reason"]=="comment_changed" for k,v in original.items())
        assert missing.load(source,uid,gid,newraw,grant)=={}
        c.sleep(300)
        assert run()==0 and b.guards==2
        assert stage.read_file(source,reader.CALENDAR_RECOVERY_ARCHIVE,wire.MAX_BODY,uid,gid,mode=0o600)==archive
        finalraw=stage.read_file(source,"latest.json",wire.MAX_BODY,uid,gid)
        final=wire.parse(finalraw,pins).observation
        assert partial.parse_ledger(stage.read_file(source,partial.LEDGER,wire.MAX_BODY,uid,gid),final,finalraw,grant,c.now())==markers
