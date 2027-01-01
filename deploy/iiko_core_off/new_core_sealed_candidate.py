"""One-time WOKKER CORE candidate, root-only and OFF; no provider/DB changes."""
import base64
import ctypes
from datetime import datetime, timezone, timedelta
import getpass
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import warnings
from uuid import UUID, uuid4

DOMAIN = b'wokker-core-triplet-v1\0'
PUB_DOMAIN = b'wokker-rsa-oaep256-v1\0'
ORDER_DOMAIN = b'wokker-core-order-v1\0'
VAULT_SHA = '06d8bfe9502229ef3bb8d1e67afaaee4f6679b9c1be14dee2c58cc6d166168d0'
TARGET = 'iiko-wokker-core-candidate-off'
ENV = {'PATH':'/usr/bin:/bin','LC_ALL':'C'}

def need(ok):
    if not ok: raise ValueError('HOLD')

def sha(raw): return hashlib.sha256(raw).hexdigest()
def enc(obj): return json.dumps(obj,sort_keys=True,separators=(',',':')).encode('ascii')
def now(): return datetime.now(timezone.utc)
def dt(value):
    value = datetime.fromisoformat(value); need(value.utcoffset()==timedelta(0)); return value

def pin(value): need(type(value) is str and re.fullmatch('[a-f0-9]{64}',value)); return value

def read_file(path, owner=0, mode=0o400, limit=65536):
    path=Path(path); need(path.is_absolute() and path.resolve()==path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==owner and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==mode and 0<s.st_size<=limit)
        raw=f.read(limit+1)
    need(0<len(raw)<=limit); return raw

def write(path,raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,'wb') as f: f.write(raw); f.flush(); os.fsync(f.fileno())

def module(path):
    path=Path(path); need(path.is_absolute() and path.resolve()==path)
    s=path.stat(); need(s.st_uid==0 and not s.st_mode&0o022 and stat.S_ISREG(s.st_mode) and s.st_nlink==1 and sha(path.read_bytes())==VAULT_SHA)
    spec=importlib.util.spec_from_file_location('vault_operator',path); v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v);return v

def openssl(*args,body=None):
    return subprocess.run(['/usr/bin/openssl',*map(str,args)],input=body,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=60,env=ENV).stdout

def prior(root,index_pin):
    raw=read_file(root/'iiko-corrected-auth-only-evidence'/'index.json')
    need(sha(raw)==pin(index_pin))
    candidate=root/'iiko-corrected-credential-candidate'
    old=json.loads(read_file(candidate/'credentials.json',owner=10011,limit=16384))
    need(set(old)=={'appId','clientSecret','apiKey'} and all(type(x) is str for x in old.values()))
    receipt=json.loads(read_file(candidate/'receipt.json'))
    original=json.loads(read_file(root/'iiko-credential-vault'/'credentials.json',owner=10011,limit=16384))
    binding=original['binding'].encode(); need(re.fullmatch(b'[0-9a-f]{64}',binding))
    need(hmac.compare_digest(hmac.new(binding,enc(old),hashlib.sha256).hexdigest(),receipt['new_credential_fingerprint']))
    need(receipt['active'] is False)
    original.clear(); receipt.clear(); return old

def check(v,root,uuid,index_pin):
    fd=v.vault_fd(root,uuid)
    try:
        need(TARGET not in os.listdir(fd) and not any(x.startswith('.core-candidate-stage-') for x in os.listdir(fd)))
        old=prior(Path(root),index_pin); return fd,old
    except BaseException: os.close(fd);raise

def prepare(v,root,uuid,index_pin):
    fd,old=check(v,root,uuid,index_pin); old.clear();os.close(fd)
    v.mount_record(Path('/dev/shm'),'tmpfs')
    p=Path('/dev/shm')/('wokker-core-sealed-'+uuid4().hex); p.mkdir(0o700)
    key=p/'recipient.pem'
    try:
        openssl('genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:4096','-pkeyopt','rsa_keygen_pubexp:65537','-out',key)
        key.chmod(0o400)
        mod=bytes.fromhex(openssl('rsa','-in',key,'-noout','-modulus').decode().strip().removeprefix('Modulus='))
        need(len(mod)==512 and mod[0]&128)
        public=base64.b64encode(mod).decode('ascii'); kid=sha(PUB_DOMAIN+mod+b'\x01\x00\x01')
        nonce=os.urandom(32).hex(); created=now(); expires=(created+timedelta(minutes=20)).isoformat()
        order=sha(ORDER_DOMAIN+'\n'.join([nonce,kid,public,expires]).encode('ascii'))
        manifest=dict(root=root,luks_uuid=uuid,nonce=nonce,key_id=kid,modulus=public,created=created.isoformat(),expires=expires,order_sha=order,key_sha=sha(read_file(key)),prior_auth_index_sha=index_pin)
        raw=enc(manifest);write(p/'manifest.json',raw)
        print('CORE_SEALED_OFF_READY_NO_PROVIDER_NO_DATABASE')
        for k,x in [('SESSION',str(p)),('MANIFEST_SHA',sha(raw)),('NONCE',nonce),('KEY_ID',kid),('EXPIRES',expires),('MODULUS',public),('ORDER_SHA',order)]: print(k+'='+x)
    except BaseException:
        for f in p.iterdir(): f.unlink()
        p.rmdir();raise

def parse_packet(text):
    parts=text.split();need(len(parts)==2 and re.fullmatch('[A-Za-z0-9+/]{683}=',parts[1]));d,c=parts
    pin(d); raw=base64.b64decode(c,validate=True);need(len(raw)==512 and hmac.compare_digest(sha(raw),d));return raw

def decode_payload(data, manifest):
    prefix=DOMAIN+bytes.fromhex(manifest['nonce'])+bytes.fromhex(manifest['key_id']); n=len(prefix)
    need(len(data)>=n+36+32+3 and hmac.compare_digest(data[:n],prefix)); data=data[n:]
    app=data[:36].decode('ascii'); need(str(UUID(app))==app and UUID(app).int!=0)
    api=data[36:68]; length=int.from_bytes(data[68:70],'big'); secret=data[70:]
    need(len(api)==32 and 1<=length<=256 and len(secret)==length and all(33<=b<=126 for b in api+secret))
    return dict(appId=app,apiKey=api.decode('ascii'),clientSecret=secret.decode('ascii'))

def paste():
    need(all(os.isatty(n) for n in (0,1,2)))
    with warnings.catch_warnings():
        warnings.simplefilter('error',getpass.GetPassWarning)
        return getpass.getpass('Paste SHA and encrypted packet ONLY (hidden): ')

def publish(v,fd,values,receipt):
    stage='.core-candidate-stage-'+uuid4().hex;os.mkdir(stage,0o700,dir_fd=fd)
    sf=os.open(stage,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
    try:
        v.write(sf,'credentials.json',enc(values),0,0o400)
        v.write(sf,'receipt.json',enc(receipt),0,0o400);os.fsync(sf)
        lib=ctypes.CDLL(None,use_errno=True);rename=lib.renameat2
        rename.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint];rename.restype=ctypes.c_int
        need(rename(fd,stage.encode(),fd,TARGET.encode(),1)==0);os.fsync(fd)
    finally:
        if stage in os.listdir(fd):
            for f in os.listdir(sf): os.unlink(f,dir_fd=sf)
            os.rmdir(stage,dir_fd=fd);os.fsync(fd)
        os.close(sf)

def receive(v,path,manifest_pin):
    p=Path(path);s=p.lstat();need(p.parent==Path('/dev/shm') and re.fullmatch('wokker-core-sealed-[a-f0-9]{32}',p.name) and stat.S_ISDIR(s.st_mode) and s.st_uid==s.st_gid==0 and stat.S_IMODE(s.st_mode)==0o700 and p.resolve()==p)
    v.mount_record(Path('/dev/shm'),'tmpfs'); need({x.name for x in p.iterdir()}=={'recipient.pem','manifest.json'})
    raw=read_file(p/'manifest.json');need(sha(raw)==pin(manifest_pin));m=json.loads(raw);index_pin=pin(m['prior_auth_index_sha']);need(dt(m['created'])<=now()<dt(m['expires']) and dt(m['expires'])-dt(m['created'])==timedelta(minutes=20))
    key=p/'recipient.pem';need(sha(read_file(key))==m['key_sha']);fd,old=check(v,m['root'],m['luks_uuid'],index_pin)
    values=None; clear=None
    try:
        cipher=parse_packet(paste());need(now()<dt(m['expires']));write(p/'consumed',b'ONE_USE\n')
        try:
            clear=bytearray(openssl('pkeyutl','-decrypt','-inkey',key,'-pkeyopt','rsa_padding_mode:oaep','-pkeyopt','rsa_oaep_md:sha256','-pkeyopt','rsa_mgf1_md:sha256',body=cipher))
            values=decode_payload(clear,m);need(all(not hmac.compare_digest(values[k],old[k]) for k in values))
            receipt=dict(action='owner_new_core_triplet_candidate_off',checked_at=now().isoformat(),all_three_different=True,manifest_sha=manifest_pin,cipher_sha256=sha(cipher),prior_auth_index_sha=index_pin,owner_reported_windows_auth_and_18_organizations=True,provider_calls=0,db_writes=0,grants_changed=0,active=False)
            publish(v,fd,values,receipt)
            print('CORE_ALL_THREE_CANDIDATE_STORED_OFF '+sha(enc(receipt)),flush=True)
        finally:
            key.unlink(missing_ok=True)
    finally:
        if clear is not None: clear[:]=b'\0'*len(clear)
        if values is not None: values.clear()
        old.clear();os.close(fd)

if __name__=='__main__':
    try:
        need((len(sys.argv)==6 and sys.argv[1]=='--prepare') or (len(sys.argv)==5 and sys.argv[1]=='--receive'))
        v=module(sys.argv[2]);v.environment()
        (prepare if sys.argv[1]=='--prepare' else receive)(v,*sys.argv[3:])
    except BaseException:
        print('CORE_SEALED_HOLD_NO_PROVIDER_NO_DATABASE',flush=True);raise SystemExit(78) from None
