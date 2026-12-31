"""Synthetic only actual LUKS2, OAEP4096, sealed candidate, no provider/DB."""
from pathlib import Path
from datetime import datetime,timezone
from uuid import uuid4
import base64
import hashlib
import hmac
import io
import json
import os
import shutil
import stat
import sys
import tempfile
from contextlib import redirect_stdout

HERE=Path(__file__).parent.resolve()
sys.path.insert(0,str(HERE))
import credential_transfer_diagnostic_off as s
UID=10011
MOUNT=Path(sys.argv[1]);LUKS=sys.argv[2]
OLD=dict(appId=str(uuid4()),clientSecret="fixture-old-client",apiKey="ABCDefgh1234ijklQRSTuvwx5678YZab")
ALT=dict(appId=str(uuid4()),clientSecret="fixture-alternate-client")
NEW=dict(appId=ALT["appId"],clientSecret="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopq=",apiKey="QRSTuvwx5678YZabABCDefgh1234ijkl")
BIND="2a"*32
ACCOUNT,REV,ALTREV=map(str,(uuid4(),uuid4(),uuid4()))
def enc(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def hm(v):return hmac.new(BIND.encode(),enc(v),hashlib.sha256).hexdigest()
def put(p,b,owner=0,mode=0o400):
    if not isinstance(b,bytes):b=enc(b)
    p.write_bytes(b);os.chown(p,owner,owner);p.chmod(mode);return sha(b)
def folder(p,owner=0,gid=0,mode=0o700):
    p.mkdir(mode=mode);os.chown(p,owner,gid);p.chmod(mode);return p
def directory_archive(p,files,classification,flag):
    folder(p);h={n:put(p/n,b) for n,b in files.items()}
    return put(p/"index.json",dict(version=1,classification=classification,files=h,**flag))
def unchanged(paths):return {str(p):sha(p.read_bytes()) for p in paths}
assert os.geteuid()==0
with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    p=Path(d);alt_source=p/"alternative_app_vault.py";vault_source=p/"credential_vault_operator.py"
    for f in (alt_source,vault_source):shutil.copyfile(HERE/f.name,f);f.chmod(0o444)
    old=folder(MOUNT/"iiko-credential-vault",0,UID,0o750)
    credential=old/"credentials.json";put(credential,dict(binding=BIND,credentials=OLD),UID)
    fp=dict(binding_sha256=sha(BIND.encode()),credential_fingerprint=hm(OLD),
        company_fingerprint=hmac.new(BIND.encode(),b"iiko-company-key-v1\0"+OLD["apiKey"].encode(),hashlib.sha256).hexdigest())
    fpraw=enc(fp);oldarm="e"*64
    origpin=put(old/"receipt.json",dict(prior_arm_sha256=oldarm,prior_fingerprint_sha256=sha(fpraw),
        action="owner_one_time_encrypted_credential_storage_only",explicit_owner_storage_consent=True),0,0o600)
    phase=enc(dict(fixture=True))
    diag=dict(classification="AUTH_HTTP_400_OBSERVED_TWO_COMPLETE_AUTH_NO_TREE_HOLD",complete_auth_count=2,tree_count=0,prior_unchanged=True,
         held=False,reserved=False,readonly=True,phase_receipt_sha256=sha(phase),old_prior_sha256="1"*64,new_attempt_sha256="2"*64,
         initial_snapshot_sha256="3"*64,current_snapshot_sha256="4"*64)
    files={"two-auth-diagnostic.json":enc(diag),"evidence-private-prior-proof.json":enc(dict(prior_attempt_sha256="1"*64,prior_arm_sha256=oldarm)),
           "proof-fingerprint.json":fpraw,"proof-manifest.json":enc(dict(account=ACCOUNT,revision=REV)),"observed-phase.json":phase}
    post=MOUNT/"iiko-auth400-evidence"
    postpin=directory_archive(post,files,"HOLD_AUTH_HTTP_400_NO_TREE",dict(contains_no_binding_or_credentials=True))
    av=folder(MOUNT/"iiko-alternative-app-vault",0,UID,0o750);put(av/"alternate-app.json",ALT,UID)
    afp=hm(dict(ALT,apiKey=OLD["apiKey"]))
    ar=dict(version=1,action="owner_one_time_alternative_app_pair_prepared_off",same_company_key=True,owner_storage_consent=True,
        original_storage_receipt_sha256=origpin,account=ACCOUNT,original_revision=REV,alternative_app_id_sha256=sha(ALT["appId"].encode()),
        company_fingerprint=fp["company_fingerprint"],binding_sha256=fp["binding_sha256"],post400_index_sha256=postpin,
        alternative_credential_fingerprint=afp)
    ar_raw=enc(ar);ap=put(av/"receipt.json",ar_raw,0,0o600)
    au=folder(MOUNT/"iiko-alternative-authority-evidence")
    ip=put(au/"intent.json",dict(fixture=True))
    result=dict(classification="SAME_ACCOUNT_AUTHORITY_AMENDED_OFF_NO_PROVIDER",intent_sha256=ip,account=ACCOUNT,
         alternate_receipt_sha256=ap,post400_index_sha256=postpin,new_credential_fingerprint=afp,new_revision=ALTREV,
         prior_attempt_sha256="1"*64,second_attempt_sha256="2"*64,after_snapshot_sha256="5"*64)
    rr=enc(result);rp=put(au/"result.json",rr)
    aup=put(au/"index.json",dict(classification="AMENDED_EXISTING_ACCOUNT_OFF",intent_sha256=ip,result_sha256=rp))
    ledger=dict(same=True,held=True,reserved=True,snapshot="6"*64,account_not_before_utc="2026-01-01T00:02:00+00:00",
        auth_not_before_utc="2026-01-01T00:12:00+00:00",
        attempts=[dict(digest=k*64,method=s.AUTH,state="uncertain" if k=="7" else "complete",limited_recorded=False,scope_ok=True) for k in ("1","2","7")])
    req=MOUNT/"iiko-alternative-request-evidence"
    reqfiles={"proof-authority-result.json":rr,"proof-alternative-receipt.json":ar_raw,
        "proof-prior-review.json":enc(dict(authority_index_sha=aup,current_snapshot_sha256="5"*64)),
        "proof-fingerprint.json":enc(dict(fp,credential_fingerprint=afp)),
        "proof-manifest.json":enc(dict(account=ACCOUNT,revision=ALTREV)),
        "client-fixed-phase.txt":b"ALTERNATE_PHASE AUTH_CLAIM_COMMITTED AUTH_HTTP_401 AUTH_ERROR_METADATA_PRIVATE\n",
        "private-auth-error-metadata.json":enc(dict(method="AUTH",http_status=401)),
        "dedicated-ledger-outcome.json":enc(ledger)}
    reqpin=directory_archive(req,reqfiles,"ALTERNATE_REQUEST_HOLD_NO_RETRY",dict(contains_no_binding_or_credentials_or_raw_provider_body=True))
    paths=[f for root in (old,post,av,au,req) for f in root.iterdir()]
    before=unchanged(paths)
    prior_nonce="ab"*32;prior_proof=hmac.new(NEW["apiKey"].encode(),s.CHALLENGE+bytes.fromhex(prior_nonce),hashlib.sha256).hexdigest()
    args=list(map(str,(alt_source,vault_source,MOUNT,LUKS,postpin,aup,reqpin,prior_nonce,prior_proof,ALT["appId"],"8"*64)))
    out=io.StringIO()
    with redirect_stdout(out):s.prepare(*args)
    markers=out.getvalue().splitlines();session=Path(next(x.split("=",1)[1] for x in markers if x.startswith("SESSION=")))
    mp=next(x.split("=",1)[1] for x in markers if x.startswith("MANIFEST_SHA="))
    manifest=s.decode((session/"manifest.json").read_bytes());private=session/"recipient.pem"
    pub=p/"public.pem";pub.write_bytes(s.cmd("pkey","-in",private,"-pubout"))
    def packet(key,client,wrong_nonce=False):
        plain=s.DOMAIN+bytes.fromhex("cd"*32 if wrong_nonce else manifest["transfer_nonce"])+bytes.fromhex(manifest["key_id"])+ALT["appId"].encode()+key.encode()+len(client).to_bytes(2,"big")+client.encode()
        cipher=s.cmd("pkeyutl","-encrypt","-pubin","-inkey",pub,"-pkeyopt","rsa_padding_mode:oaep","-pkeyopt","rsa_oaep_md:sha256","-pkeyopt","rsa_mgf1_md:sha256",inp=plain)
        return s.sha(cipher)+" "+base64.b64encode(cipher).decode()
    need_order=manifest["public_order_sha256"];assert need_order==s.sha(s.public_order(manifest))
    def hold(fn):
        try:fn()
        except (ValueError,OSError):pass
        else:raise AssertionError("expected HOLD")
    try:
        # Typing error in ciphertext before checksum validation preserves the
        # exact one-time session; no decrypt or stage occurred.
        hold(lambda:s.stage(session,mp,lambda:"f"*64+" "+packet(NEW["apiKey"],NEW["clientSecret"]).split()[1]))
        assert private.exists() and not (session/"consumed").exists() and unchanged(paths)==before
        wrong=s.parse_packet(packet(OLD["apiKey"],NEW["clientSecret"]))
        phases=[];hold(lambda:s.recover(private,manifest,wrong,phases.append));assert phases[-1]=="PRIOR_HMAC"
        phases=[];bad_nonce=s.parse_packet(packet(NEW["apiKey"],NEW["clientSecret"],True))
        hold(lambda:s.recover(private,manifest,bad_nonce,phases.append));assert phases[-1]=="PAYLOAD_TRANSFER_NONCE"
        # Reproduce the actual valid-ciphertext/wrong-transfer-nonce failure:
        # exact fixed phase, no candidate, private recipient gone, evidence intact.
        with redirect_stdout(out):hold(lambda:s.stage(session,mp,lambda:packet(NEW["apiKey"],NEW["clientSecret"],True)))
        assert (session/"consumed").exists() and not private.exists() and not (MOUNT/s.TARGET).exists()
        assert "SEALED_STAGE_HOLD_PAYLOAD_TRANSFER_NONCE" in out.getvalue() and unchanged(paths)==before
        shutil.rmtree(session)
        # New one-time fixture session with correct public order. No old replay.
        again=io.StringIO()
        with redirect_stdout(again):s.prepare(*args)
        lines=again.getvalue().splitlines();session=Path(next(x.split("=",1)[1] for x in lines if x.startswith("SESSION=")))
        mp=next(x.split("=",1)[1] for x in lines if x.startswith("MANIFEST_SHA="))
        manifest=s.decode((session/"manifest.json").read_bytes());private=session/"recipient.pem"
        pub.write_bytes(s.cmd("pkey","-in",private,"-pubout"))
        good=packet(NEW["apiKey"],NEW["clientSecret"])
        with redirect_stdout(out):s.stage(session,mp,lambda:good)
        target=MOUNT/s.TARGET
        assert not private.exists() and (session/"consumed").exists()
        assert unchanged(paths)==before
        stored=target/"credentials.json";assert json.loads(stored.read_bytes())==NEW
        assert stored.stat().st_uid==stored.stat().st_gid==UID and stat.S_IMODE(stored.stat().st_mode)==0o400
        receipt=json.loads((target/"receipt.json").read_bytes())
        assert receipt["provider_calls"]==receipt["db_writes"]==receipt["grants_amended"]==receipt["new_accounts"]==0 and receipt["active"] is False
        assert receipt["account"]==ACCOUNT and receipt["revision"]==ALTREV and receipt["prior_attempt_sha256s"]==["1"*64,"2"*64,"7"*64]
        assert receipt["ledger_snapshot_sha256"]=="6"*64 and receipt["held"] is True and receipt["reserved"] is True and receipt["uncertain_third_attempt_sha256"]=="7"*64 and receipt["alternate_client_secret_unchanged"] is False
        assert receipt["new_credential_fingerprint"]==hm(NEW)
        assert receipt["new_company_fingerprint"]!=fp["company_fingerprint"] and receipt["old_company_fingerprint"]==fp["company_fingerprint"]
        hold(lambda:s.stage(session,mp,lambda:good))
        assert "SEALED_HOST_SYNTHETIC_32_44_OAEP_ROUNDTRIP_OK" in out.getvalue() and "SEALED_STAGE_CANDIDATE_COMMITTED" in out.getvalue()
        assert not any(v.encode() in out.getvalue().encode() for v in (OLD["apiKey"],ALT["clientSecret"],NEW["apiKey"],NEW["clientSecret"],BIND))
        print("SEALED_LUKS2_CORRECTED_CANDIDATE_RSA_OAEP_PRIOR_THREE_PRESERVED_ONE_USE_OK")
    finally:shutil.rmtree(session,ignore_errors=True)
