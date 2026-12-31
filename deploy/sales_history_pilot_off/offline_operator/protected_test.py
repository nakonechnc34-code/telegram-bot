"""Only synthetic fixture, invoked on a freshly created LUKS test mount in CI."""
from pathlib import Path
import tempfile
import hashlib
import importlib.util
import os
import sys
import json
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("offline_preflight_impl",HERE/"offline_preflight.py")
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
from protected_dump import open_protected
import protected_dump


def denied(path):
    try:
        s=open_protected(path)
    except (ValueError,OSError,RuntimeError,mod.sp.SubprocessError):
        return
    s.close()
    raise AssertionError("protected rejection failed")


def main():
    mount=Path(sys.argv[1])
    if os.getuid()!=0 or not mount.name=="mount" or not mount.parent.name.startswith("wokker-luks-fixture-"):
        raise SystemExit(78)
    mod.prerequisites(synthetic=True)
    file=mount/"fixture.dump"
    with mod.Secondary() as source:
        source.psql(mod.DB,(HERE/"synthetic.sql").read_bytes())
        dump=source.exec("pg_dump","-h","/tmp","-U","postgres","-Fc",mod.DB)
    file.write_bytes(dump);file.chmod(0o600)
    digest=hashlib.sha256(dump).hexdigest()
    with open_protected(file) as s:
        assert hashlib.file_digest(s,"sha256").hexdigest()==digest
    with tempfile.TemporaryDirectory(prefix="wokker-protected-test-",dir="/dev/shm") as d:
        plain=Path(d)/"plain";plain.write_bytes(dump);plain.chmod(0o600)
        denied(plain)
        link=mount/"link";link.symlink_to(file);denied(link)
        file.chmod(0o644);denied(file);file.chmod(0o600)
        os.chown(file,1000,1000);denied(file);os.chown(file,0,0)
        real_read=protected_dump._read
        for bad in ("type","lsblk","options","device"):
            def altered(*argv):
                value=real_read(*argv)
                if bad=="type" and "cryptsetup" in argv[0]:
                    return value.replace("LUKS2","PLAIN")
                if bad=="lsblk" and "lsblk" in argv[0]:
                    return value.replace("crypt","part")
                if bad in ("options","device") and "findmnt" in argv[0]:
                    obj=json.loads(value)
                    fs=obj["filesystems"][0]
                    if bad=="options":fs["options"]=fs["options"].replace("nodev","dev")
                    else:fs["maj:min"]="1:2"
                    return json.dumps(obj)
                return value
            with patch.object(protected_dump,"_read",altered):
                denied(file)
        plan={"archive":str(file),"archive_sha":digest,"archive_at":"2001-01-03T00:00:00+03:00",
              "approved_name":"Тестовая точка","approved_day":"2001-01-01",
              "expected_total":"100.10","expected_groups":2,"reference_approved":True}
        p=Path(d)/"plan.json";p.write_text(json.dumps(plan));p.chmod(0o600)
        assert mod.read_plan(p,protected=True)==plan
        p.write_text(json.dumps(plan|{"archive_sha":"b"*64}))
        try: mod.read_plan(p,protected=True)
        except ValueError: pass
        else: raise AssertionError("wrong digest accepted")
        with mod.Secondary() as dest:
            try: dest.accept_archive(file,"b"*64,protected=True)
            except mod.Hold as exc: assert exc.phase=="PROTECTED"
            else: raise AssertionError("bad copy digest accepted")
            dest.accept_archive(file,digest,protected=True)
            assert dest.proof(dest.resolve(plan))
    print("PROTECTED_LUKS_FIXTURE_PASS")


if __name__=="__main__":
    main()
