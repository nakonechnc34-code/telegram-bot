"""Executable codec with synthetic source fixtures, no provider or DB."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import pytest
from utils import vendor_prior_day_proof as prior, vendor_periodic_stage as stage, vendor_reverse_snapshot as wire
from utils.yandex_collector_contract import stable_hash

NOW=datetime(2026,1,28,8,tzinfo=timezone.utc)
def at(seconds):return (NOW+timedelta(seconds=seconds)).isoformat()

@pytest.fixture
def scene(monkeypatch):
    monkeypatch.setenv(prior.FLAG,"1")
    pins=tuple("00000000-0000-4000-8000-%012d"%x for x in range(1,4))
    mapping={"one":"point-one","two":"point-two"}
    key=b"0"*32
    row=dict(restaurant_key="one",source_key="point-one",visible_order_number="260126-1234567",
             display_group_day="2026-01-27",rating=3,kind="restaurant_feedback")
    another=dict(row,restaurant_key="two",source_key="point-two",
                 visible_order_number="260128-1234568",display_group_day="2026-01-28")
    kwargs=dict(pins=pins,grant=("00000000-0000-4000-8000-000000000004", NOW-timedelta(minutes=2),
                               NOW+timedelta(minutes=10),b"1"*32),owner="a"*64,route="b"*64,
                base_sha="c"*64,mapping=mapping,stamp=NOW)
    manifest=dict(version=prior.VERSION,receipt="00000000-0000-4000-8000-000000000005",
                  owner=kwargs["owner"],route_sha256=kwargs["route"],base_grant_sha256=kwargs["base_sha"],
                  grant_sha256=kwargs["grant"][3].hex(),epoch=kwargs["grant"][0],pins=list(pins),
                  not_before=at(-90),until=at(60),
                  item=dict(row,binding_revision="00000000-0000-4000-8000-000000000006",
                            observation_hash=stable_hash(key,"vendor",row["source_key"],
                               "all-order-observation:"+row["visible_order_number"]),
                            origin_receipt_sha256="d"*64))
    def snap(t):
        return dict(source="vendor",service="vendor_all",filter="all",
                    interface="authorized_visible_ui",complete=True,pagination_complete=True,
                    from_date="2026-01-27",through_date="2026-01-28",observed_at=at(t),
                    rows=deepcopy([row,another]),visible_total=2,point_scope=mapping,
                    all_ratings=True,all_comments=True,all_statuses=True,window_mode="rolling_day_ui")
    def card(t):
        return dict(restaurant_key="one",source_key="point-one",visible_order_number=row["visible_order_number"],
                    display_label="Вчера",rating=3,verified_at=at(t),state="absent",comment=None)
    return manifest,snap(-60),snap(-10),card(-50),card(-20),kwargs,key

def raw(scene):
    g,b,a,c1,c2,k,key=scene
    return wire.encode(g),wire.envelope(k["pins"],b),wire.envelope(k["pins"],a)

def build(scene):
    return prior.build(*raw(scene),scene[3],scene[4],**scene[5])

def parse(scene,proof,**overrides):
    args=dict(scene[5],stable_key=scene[6],expected_manifest_sha256=sha256(raw(scene)[0]).hexdigest())
    args.update(overrides)
    return prior.parse(proof,*raw(scene),**args)

def test_round_trip_no_comment(scene):
    proof=build(scene)
    candidate=parse(scene,proof)
    assert candidate["state"]=="absent" and candidate["comment"] is None
    assert candidate["origin_receipt_sha256"]=="d"*64
    assert set(candidate)=={"proof_sha256","manifest_sha256","before_sha256","after_sha256",
                            "observation_hash","origin_receipt_sha256","state","comment","verified_at"}

def test_redact_raw_before_transport(scene):
    for c in scene[3:5]:c.update(state="visible",comment="Плохо, guest@example.test")
    proof=build(scene)
    assert b"guest@example.test" not in proof
    assert parse(scene,proof)["comment"]=="Плохо, [контакт скрыт]"

def test_raw_comment_change_even_if_redacted_equal(scene):
    scene[3].update(state="visible",comment="guest@example.test")
    scene[4].update(state="visible",comment="other@example.test")
    with pytest.raises(stage.Stop,match="comment_unverified"):build(scene)

@pytest.mark.parametrize("factor",["partial","duplicate","scope","point","missing","changed",
                                   "past","future","wrong_order","wrong_day","wrong_rating",
                                   "blank","unknown","early","same_stamp","raw_field"])
def test_source_rejects(scene,factor):
    m,b,a,c1,c2,k,key=scene
    if factor=="partial":a["pagination_complete"]=False
    if factor=="duplicate":a["rows"].append(deepcopy(a["rows"][0]));a["visible_total"]+=1
    if factor=="scope":a["point_scope"]={"one":"point-one"}
    if factor=="point":a["rows"][0]["source_key"]="point-two"
    if factor=="missing":
        for s in (b,a):s["rows"].pop(0);s["visible_total"]-=1
    if factor=="changed":a["rows"][0]["rating"]=4
    if factor=="past":b["observed_at"]=at(-120)
    if factor=="future":a["observed_at"]=at(1)
    if factor=="wrong_order":c2["visible_order_number"]="260126-1234568"
    if factor=="wrong_day":c2["display_label"]="Сегодня"
    if factor=="wrong_rating":c2["rating"]=4
    if factor=="blank":c1.update(state="visible",comment=" ");c2.update(state="visible",comment=" ")
    if factor=="unknown":c1.update(state="unverified")
    if factor=="early":c1["verified_at"]=at(-65)
    if factor=="same_stamp":c2["verified_at"]=c1["verified_at"]
    if factor=="raw_field":c1["raw_phone"]="synthetic"
    with pytest.raises(stage.Stop,match="comment_unverified"):build(scene)

@pytest.mark.parametrize("field,value",[("owner","f"*64),("route","f"*64),("base_sha","f"*64),
                                         ("expected_manifest_sha256","f"*64),("stable_key",b"f"*32)])
def test_receiver_independent_bindings(scene,field,value):
    proof=build(scene)
    with pytest.raises(stage.Stop):parse(scene,proof,**{field:value})

def test_manifest_changed_origin(scene):
    proof=build(scene)
    scene[0]["item"]["origin_receipt_sha256"]="f"*64
    with pytest.raises(stage.Stop):parse(scene,proof)

@pytest.mark.parametrize("field,value",[("epoch","bad"),("grant_sha256","f"*64),("not_before",at(-121)),
                                         ("until",at(0)),("pins",[]),("receipt","bad")])
def test_manifest_lease_binding(scene,field,value):
    scene[0][field]=value
    with pytest.raises(stage.Stop,match="permission_required"):build(scene)

def test_off_and_tamper(scene,monkeypatch):
    proof=build(scene)
    x=wire.decode(proof);x["cards"][0]["comment"]="raw@example.test";x["cards"][0]["state"]="visible"
    with pytest.raises(stage.Stop):parse(scene,wire.encode(x))
    with pytest.raises(stage.Stop):parse(scene,proof+b" ")
    monkeypatch.delenv(prior.FLAG)
    with pytest.raises(stage.Stop,match="permission_required"):build(scene)
    with pytest.raises(stage.Stop,match="permission_required"):parse(scene,proof)

def test_prior_observer_three_scans_and_isolated_hold(scene, monkeypatch):
    from utils import vendor_prior_day_observer as observer
    monkeypatch.setenv(observer.FLAG,"1")
    g,b,a,c1,c2,k,key=scene
    times=iter([NOW+timedelta(seconds=i/1000) for i in range(-40000,5000)])
    clock=lambda:next(times)
    # One requested exact manifest; two independent rendered DOM reads.
    entries=((wire.encode(g),k["route"]),)
    class Browser:
        def __init__(self):self.scans=0; self.verifies=0
        def read(self,mapping,clock,guard):
            guard();self.scans+=1
            s=deepcopy(b);s["observed_at"]=clock().isoformat()
            return s
        def verify_calendar_recovery(self,mapping,observation,clock,guard):
            guard();self.verifies+=1
    browser=Browser()
    comments=iter(["Плохо, guest@example.test","Плохо, guest@example.test"])
    def card(browser,mapping,observation,row,clock,guard):
        guard(); return dict(c1,verified_at=clock().isoformat(),state="visible",comment=next(comments))
    monkeypatch.setattr(observer,"_card",card)
    args=dict(expected_count=1,authority=lambda:entries,mapping=k["mapping"],pins=k["pins"],
              grant=k["grant"],owner=k["owner"],base_sha=k["base_sha"],clock=clock,
              still_authorized=lambda:True)
    result=observer.observe(browser,entries,**args)
    assert browser.scans==3 and browser.verifies==5
    assert (result["requested"],result["verified"],result["withheld"])==(1,1,0)
    proof=next(iter(result["candidates"].values()))
    assert b"guest@example.test" not in proof
    # A changed raw comment must not pass even if the redacted version matches.
    comments=iter(["a@example.test","b@example.test"])
    result=observer.observe(Browser(),entries,**args)
    assert result["verified"]==0 and result["withheld"]==1 and not result["candidates"]
    with pytest.raises(stage.Stop,match="permission_required"):
        observer.observe(Browser(),entries,**dict(args,expected_count=2))
    with pytest.raises(stage.Stop,match="permission_changed"):
        observer.observe(Browser(),entries,**dict(args,authority=lambda:()))
    monkeypatch.delenv(observer.FLAG)
    with pytest.raises(stage.Stop,match="permission_required"):
        observer.observe(Browser(),entries,**args)

def test_prior_observer_exact_35_scope_and_one_bad_comment(scene, monkeypatch):
    from utils import vendor_prior_day_observer as observer
    from uuid import UUID
    monkeypatch.setenv(observer.FLAG,"1")
    g,b,a,c1,c2,k,key=scene
    observations=[]
    manifests=[]
    for i in range(35):
        manifest=deepcopy(g)
        row=manifest["item"]
        row["visible_order_number"]="260126-%07d"%(1234500+i)
        row["observation_hash"]=stable_hash(key,"vendor",row["source_key"],
                                "all-order-observation:"+row["visible_order_number"])
        manifest["receipt"]=str(UUID(int=100+i))
        observations.append({x:y for x,y in row.items() if x not in
                            ("binding_revision","observation_hash","origin_receipt_sha256")})
        manifests.append((wire.encode(manifest),k["route"]))
    entries=tuple(manifests)
    times=iter([NOW+timedelta(seconds=i/1000) for i in range(-40000,5000)])
    clock=lambda:next(times)
    class Browser:
        def __init__(self):self.scans=0
        def read(self,mapping,clock,guard):
            guard();self.scans+=1
            s=deepcopy(b);s["rows"]=deepcopy(observations)
            s["visible_total"]=35;s["observed_at"]=clock().isoformat()
            return s
        def verify_calendar_recovery(self,mapping,observation,clock,guard):guard()
    def card(browser,mapping,observation,row,clock,guard):
        guard()
        if row["visible_order_number"].endswith("1234500"):
            return None
        return dict(c1,visible_order_number=row["visible_order_number"],
                    verified_at=clock().isoformat())
    monkeypatch.setattr(observer,"_card",card)
    args=dict(expected_count=35,authority=lambda:entries,mapping=k["mapping"],pins=k["pins"],
              grant=k["grant"],owner=k["owner"],base_sha=k["base_sha"],clock=clock,
              still_authorized=lambda:True)
    result=observer.observe(Browser(),entries,**args)
    assert (result["requested"],result["verified"],result["withheld"])==(35,34,1)
    assert sha256(entries[0][0]).hexdigest() not in result["candidates"]
    assert len(result["candidates"])==34
    duplicate=entries[:-1]+(entries[0],)
    with pytest.raises(stage.Stop,match="permission_required"):
        observer.observe(Browser(),duplicate,**dict(args,authority=lambda:duplicate))

def test_prior_source_signed_scope_and_read_only_get(scene,tmp_path,monkeypatch):
    from datetime import timezone
    import os
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes,serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    from utils import vendor_prior_day_source as source
    monkeypatch.setenv(source.FLAG,"1")
    g,b,a,c1,c2,k,key=scene
    priv=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"synthetic-source-test")])
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(priv.public_key())
        .serial_number(1).not_valid_before(NOW-timedelta(days=1)).not_valid_after(NOW+timedelta(days=1))
        .sign(priv,hashes.SHA256()))
    pem=cert.public_bytes(serialization.Encoding.PEM).decode()
    key_pem=priv.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption()).decode()
    request=source.sign((wire.encode(g),),pem,key_pem)
    fingerprint=sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
    base=(k["pins"],k["grant"][2]+timedelta(minutes=1),True,bytes.fromhex(k["base_sha"]))
    policy=dict(version=source.VERSION,provider_allows_prior_day_comment_transfer=True,
                owner=k["owner"],route_sha256=k["route"],base_grant_sha256=k["base_sha"],
                grant_sha256=k["grant"][3].hex(),pins=list(k["pins"]),epoch=k["grant"][0],
                not_before=g["not_before"],until=g["until"],client_fingerprint=fingerprint,
                routes={"one":g["item"]["binding_revision"],"two":g["receipt"]},max_items=1)
    policy_raw=wire.encode(policy)
    scope=source.verify(policy_raw,request,k["mapping"],base,k["grant"],NOW)
    mailbox_dir=tmp_path/"mailbox";mailbox_dir.mkdir()
    monkeypatch.setattr(source,"_policy",lambda group:policy_raw)
    monkeypatch.setattr(source,"_mailbox",lambda group:(os.open(mailbox_dir,os.O_DIRECTORY),os.geteuid()))
    installed=source.install(os.getegid(),k["mapping"],base,k["grant"],NOW,request,fingerprint)
    assert wire.decode(installed)=={"state":"installed","scope_sha256":scope[2],"count":1}
    resigned=source.sign((wire.encode(g),),pem,key_pem)
    assert source.install(os.getegid(),k["mapping"],base,k["grant"],NOW,resigned,fingerprint)==installed
    assert (mailbox_dir/source.REQUEST).read_bytes()==request
    assert source.load(os.getegid(),k["mapping"],base,k["grant"],NOW)==scope
    with pytest.raises(stage.Stop):
        source.install(os.getegid(),k["mapping"],base,k["grant"],NOW,resigned,"a"*64)

    manifest,before,after=raw(scene);proof=build(scene)
    digest=sha256(manifest).hexdigest()
    fd=os.open(tmp_path,os.O_DIRECTORY)
    try:
        protected=source.artifact(manifest,before,after,proof)
        stage.publish(fd,source._name(digest),protected)
        args=(fd,os.geteuid(),os.getegid(),digest,scope,k["mapping"],base,k["grant"],NOW)
        assert source.get(*args,fingerprint)==protected
        with pytest.raises(stage.Stop):source.get(*args,"a"*64)
        policy["provider_allows_prior_day_comment_transfer"]=False
        with pytest.raises(stage.Stop):
            source.verify(wire.encode(policy),request,k["mapping"],base,k["grant"],NOW)
    finally:os.close(fd)


def test_prior_source_post_publication_keeps_ordinary_artifacts(scene,tmp_path,monkeypatch):
    import os
    from utils import vendor_prior_day_source as source
    from utils import vendor_prior_day_observer as observer
    monkeypatch.setenv(source.FLAG,"1")
    g,b,a,c1,c2,k,key=scene
    manifest=wire.encode(g);digest=sha256(manifest).hexdigest()
    p=dict(owner=k["owner"],route_sha256=k["route"],base_grant_sha256=k["base_sha"],until=g["until"])
    scope=(p,((manifest,g["item"]),),"f"*64)
    monkeypatch.setattr(source,"load",lambda *args:scope)
    state=[stage.timestamp(c1["verified_at"])]
    def clock():return state[0]
    class Browser:
        def verify_calendar_recovery(self,mapping,observation,clock,guard):guard()
        def read(self,mapping,clock,guard):
            guard();state[0]=NOW
            result=deepcopy(a);result["observed_at"]=at(-1)
            return result
    browser=Browser()
    monkeypatch.setattr(observer,"_card",lambda browser,mapping,observation,row,clock,guard:
                       dict(c1,verified_at=clock().isoformat()))
    base=(k["pins"],k["grant"][2]+timedelta(minutes=1),True,bytes.fromhex(k["base_sha"]))
    fd=os.open(tmp_path,os.O_DIRECTORY)
    try:
        stage.publish(fd,"latest.json",b"ordinary-sentinel")
        hook=source.PostPublication()
        args=(fd,os.geteuid(),os.getegid(),k["mapping"],base,k["grant"],clock,lambda:0,0,lambda:True)
        hook.run(browser,b,*args)
        assert not (tmp_path/source._name(digest)).exists()
        state[0]=NOW-timedelta(seconds=5)
        hook.run(browser,a,*args)
        assert (tmp_path/source._name(digest)).exists()
        assert (tmp_path/"latest.json").read_bytes()==b"ordinary-sentinel"
        assert not hook.first
        # A fresh process cannot re-observe same exact receipt.
        hook=source.PostPublication()
        hook.run(browser,a,*args)
        assert hook.first is None
    finally:os.close(fd)

def test_prior_v2_current_addition_allowed_but_old_rows_immutable(scene):
    before=scene[1];after=scene[2]
    extra=dict(after["rows"][1],visible_order_number="260128-1234569")
    after["rows"].append(extra);after["visible_total"]+=1
    assert parse(scene,build(scene))["state"]=="absent"
    extra["display_group_day"]=before["from_date"]
    with pytest.raises(stage.Stop,match="comment_unverified"):build(scene)
    extra["display_group_day"]=before["through_date"]
    after["rows"].pop(0);after["visible_total"]-=1
    with pytest.raises(stage.Stop,match="comment_unverified"):build(scene)
