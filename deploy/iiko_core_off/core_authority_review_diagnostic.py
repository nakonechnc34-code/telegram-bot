"""Categorized exact OFF review failure localization, no DB/provider or file writes."""
from datetime import datetime,timezone
import hashlib,importlib.util,os
from pathlib import Path
import stat,sys
from uuid import uuid4

REVIEW_SHA="2e162df3e8fef3d4f3a7b45717759c66562a8c0ac4ab0bfe06f490bd08512f7d"
VAULT_SHA="06d8bfe9502229ef3bb8d1e67afaaee4f6679b9c1be14dee2c58cc6d166168d0"
def need(ok):
    if not ok:raise ValueError("HOLD")
def module(path,pin):
    p=Path(path);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0
         and not s.st_mode&0o022 and s.st_nlink==1 and hashlib.sha256(p.read_bytes()).hexdigest()==pin)
    spec=importlib.util.spec_from_file_location(p.stem,p);v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v);return v
def failure(stage,e,review,vault):
    # Only public pinned source line number/type: no exception strings, paths,
    # values, local variables, traceback text or protected contents are printed.
    location="WRAPPER";line=0
    t=e.__traceback__
    while t:
        f=Path(t.tb_frame.f_code.co_filename)
        if t.tb_frame.f_code.co_name not in ("need","pin","uid"):
            if f==review:location="REVIEW";line=t.tb_lineno
            elif f==vault:location="VAULT";line=t.tb_lineno
        t=t.tb_next
    typ=type(e).__name__
    if typ not in ("ValueError","KeyError","TypeError","FileNotFoundError","PermissionError","OSError","JSONDecodeError","AttributeError","AssertionError"):typ="OTHER"
    print("CORE_OFF_DIAG_HOLD_STAGE="+stage+" SOURCE="+location+" LINE="+str(line)+" TYPE="+typ,flush=True)
def diagnose(review,vault,root,luks,prior,candidate):
    review=Path(review);vault=Path(vault);fd=None;stage="PINNED_MODULES"
    try:
        b=module(review,REVIEW_SHA);v=module(vault,VAULT_SHA)
        stage="ISOLATION";v.environment()
        stage="LUKS_MOUNT";root=Path(root);fd=v.vault_fd(root,luks)
        stage="PRIOR_INDEX_AND_FOUR_ATTEMPTS";old=b.old_evidence(root,b.pin(prior))
        stage="CANDIDATE_AND_ORIGINAL_BINDING";new=b.fingerprints(v,root,old,b.pin(candidate),prior)
        stage="SIX_CONNECTIVITY_FILES";d=b.folder(root/"iiko-wokker-core-connectivity-evidence",root)
        need({x.name for x in d.iterdir()}==b.NAMES);raw={n:b.private(d/n) for n in b.NAMES}
        stage="DIAGNOSTIC_PAIR_CHRONOLOGY";steps=b.diagnostics(raw,candidate,prior,datetime.now(timezone.utc))
        stage="RENDER_ONLY";sql=b.render(old,new,steps,str(uuid4()))
        need(sql.endswith("ROLLBACK;\n"))
        print("CORE_OFF_DIAG_ALL_REVIEW_INPUTS_OK_NO_DATABASE_NO_PROVIDER",flush=True);return 0
    except BaseException as e:
        failure(stage,e,review,vault);return 78
    finally:
        if fd is not None:os.close(fd)
if __name__=="__main__":
    if len(sys.argv)!=7:
        print("CORE_OFF_DIAG_HOLD_ARGUMENTS",flush=True);raise SystemExit(78)
    raise SystemExit(diagnose(*sys.argv[1:]))
