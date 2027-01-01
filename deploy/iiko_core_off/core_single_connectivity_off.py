"""One explicitly approved CORE connectivity test; runtime remains OFF."""
import ctypes
from datetime import datetime,timezone
import hashlib, http.client, importlib.util, json, os, re, resource, ssl, stat, sys
from pathlib import Path
from uuid import UUID

HOST='api-ru.iiko.services'
AUTH='/api/v2/access_token'
ORGS='/api/1/organizations'
TARGET='iiko-wokker-core-connectivity-evidence'
VAULT_SHA='06d8bfe9502229ef3bb8d1e67afaaee4f6679b9c1be14dee2c58cc6d166168d0'
def require(ok):
    if not ok: raise ValueError('HOLD')
def sha(b): return hashlib.sha256(b).hexdigest()
def pin(s): require(type(s) is str and re.fullmatch('[a-f0-9]{64}',s));return s
def now(): return datetime.now(timezone.utc).isoformat()
def encode(obj): return json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
def json_load(b):
    def pairs(xs):
        d=dict(xs);require(len(d)==len(xs));return d
    return json.loads(b,object_pairs_hook=pairs)
def private(path,limit=65536):
    path=Path(path);require(path.is_absolute() and path.resolve()==path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno());require(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o400 and 0<s.st_size<=limit)
        raw=f.read(limit+1)
    require(0<len(raw)<=limit);return raw
def safe_uuid(x):
    try:
        return str(UUID(x)) if type(x) is str and str(UUID(x))==x.lower() and UUID(x).int else None
    except (ValueError,TypeError):return None
def public_error(b):
    try:
        obj=json_load(b);require(isinstance(obj,dict));corr=safe_uuid(obj.get('correlationId'))
        info=' '.join(str(obj.get(k,'')) for k in ('error','errorCode','errorDescription','message')).lower()
        reason='BLOCKED' if 'blocked' in info else 'LICENSE_EXPIRED' if 'license' in info and 'expir' in info else 'OTHER'
        return dict(correlation_id=corr,reason=reason)
    except Exception:return dict(correlation_id=None,reason='UNPARSED')
def request(path,body,token=None):
    require(path in (AUTH,ORGS) and (token is None)==(path==AUTH))
    headers={'Content-Type':'application/json','Accept':'application/json'}
    if token is not None:headers['Authorization']='Bearer '+token
    conn=http.client.HTTPSConnection(HOST,443,timeout=15,context=ssl.create_default_context())
    try:
        conn.request('POST',path,body=encode(body),headers=headers)
        with conn.getresponse() as r:
            status=r.status;raw=r.read(1_048_577)
        require(len(raw)<=1_048_576)
        if status!=200:return status,None,public_error(raw)
        data=json_load(raw);require(isinstance(data,dict));return status,data,{'correlation_id':safe_uuid(data.get('correlationId'))}
    finally:headers.clear();conn.close()
def probe(values,record,send=request):
    token=None
    for stage,path in [('AUTH',AUTH),('ORGANIZATIONS',ORGS)]:
        record(stage+'_intent',dict(utc=now(),path=path,operation='one_shot',state='possible_request'))
        try:
            status,data,meta=send(path,values if stage=='AUTH' else {'returnAdditionalInfo':False,'includeDisabled':False},None if stage=='AUTH' else token)
            result=dict(utc=now(),path=path,http_status=status,**meta)
            if status!=200:
                record(stage+'_result',result);print(stage+'_HTTP_'+str(status)+' STOP_NO_RETRY',flush=True);return False
            if stage=='AUTH':
                token=data.get('token');require(type(token) is str and 0<len(token)<=16384 and token.isascii() and all(33<=ord(ch)<127 for ch in token))
                record(stage+'_result',dict(result,token_received=True));print('CORE_VPS_AUTH_OK',flush=True)
            else:
                orgs=data.get('organizations');require(type(orgs) is list)
                ids=[safe_uuid(x.get('id')) for x in orgs if type(x) is dict]
                require(len(ids)==len(orgs) and None not in ids and len(ids)==len(set(ids)))
                record(stage+'_result',dict(result,organizations_count=len(ids),unique_ids=True))
                print('CORE_VPS_RESTAURANTS_COUNT='+str(len(ids)),flush=True)
                return len(ids)==18
        except Exception:
            record(stage+'_unknown',dict(utc=now(),path=path,state='unknown_no_retry'))
            print(stage+'_HOLD_NO_RETRY',flush=True);return False
    return False
def main(argv):
    require(len(argv)==5 and os.geteuid()==os.getegid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__)
    require(len(Path('/proc/swaps').read_text().splitlines())==1 and not(set(os.environ)-{'PATH','LANG','LC_ALL','TERM'}))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));require(ctypes.CDLL(None,use_errno=True).prctl(4,0,0,0,0)==0);os.umask(0o077)
    helper,root,luks,index_pin,candidate_pin=argv;root=Path(root);helper=Path(helper)
    s=helper.stat();require(helper.resolve()==helper and helper.is_absolute() and stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and sha(helper.read_bytes())==VAULT_SHA)
    spec=importlib.util.spec_from_file_location('vault_operator',helper);v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v)
    fd=v.vault_fd(root,luks);ef=None;values=None
    try:
        require(TARGET not in os.listdir(fd))
        prior_index=root/'iiko-corrected-auth-only-evidence'/'index.json'
        require(sha(private(prior_index))==pin(index_pin))
        cand=root/'iiko-wokker-core-candidate-off';s=cand.lstat()
        require(cand.resolve()==cand and stat.S_ISDIR(s.st_mode) and s.st_uid==s.st_gid==0 and stat.S_IMODE(s.st_mode)==0o700 and {x.name for x in cand.iterdir()}=={'credentials.json','receipt.json'})
        cr=private(cand/'receipt.json');require(sha(cr)==pin(candidate_pin));r=json_load(cr)
        require(r['action']=='owner_new_core_triplet_candidate_off' and r['active'] is False and r['all_three_different'] is True and r['provider_calls']==r['db_writes']==r['grants_changed']==0 and r['prior_auth_index_sha']==index_pin)
        values=json_load(private(cand/'credentials.json',16384));require(v.valid(values) and safe_uuid(values['appId'])==values['appId'] and len(values['apiKey'])==32 and 1<=len(values['clientSecret'])<=256)
        # Exact two diagnostics only, no automatic collector, admission or database change.
        # This evidence must be reconciled with the old durable ledger before startup.
        require(all(os.isatty(i) for i in (0,1,2)))
        print('ONE_MANUAL_TEST_ONLY: AUTH then organizations if AUTH succeeds. No retry, reports, scheduler, or DB write. Enter 1:',flush=True)
        require(input().strip()=='1')
        os.mkdir(TARGET,0o700,dir_fd=fd);os.fsync(fd)
        ef=os.open(TARGET,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
        def record(name,obj):
            v.write(ef,name.lower()+'.json',encode(obj),0,0o400);os.fsync(ef)
        record('manifest',dict(utc=now(),owner_confirmed_two_diagnostics=True,candidate_receipt_sha=candidate_pin,prior_index_sha=index_pin,provider_paths=[AUTH,ORGS],max_calls=2,auto_retry=False,activation_allowed=False))
        ok=probe(values,record)
        require(sha(private(prior_index))==index_pin and sha(private(cand/'receipt.json'))==candidate_pin)
        record('summary',dict(utc=now(),matches_18=ok,prior_intact=True,runtime_off=True,ledger_reconciliation_required=True))
        print('CORE_CONNECTIVITY_OK_RUNTIME_OFF' if ok else 'CORE_CONNECTIVITY_HOLD_RUNTIME_OFF',flush=True)
        return 0 if ok else 78
    finally:
        if values is not None:values.clear()
        if ef is not None:os.close(ef)
        os.close(fd)
if __name__=='__main__':
    try:sys.exit(main(sys.argv[1:]))
    except SystemExit:raise
    except BaseException:print('CORE_CONNECTIVITY_HOLD_NO_RETRY',flush=True);sys.exit(78)
