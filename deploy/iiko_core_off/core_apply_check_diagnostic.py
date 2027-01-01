"""Categorized exact --check only. No provider/DB calls or writes."""
import hashlib,importlib.util
from pathlib import Path
import stat,sys
APPLY_SHA="bb569bb65c8ba4c26c8c705b7df8df4bdc3f6aa8b55dde43ec80ea1d4b446f6b"
def need(ok):
    if not ok:raise ValueError("HOLD")
def module(path):
    p=Path(path);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0
         and not s.st_mode&0o022 and s.st_nlink==1 and hashlib.sha256(p.read_bytes()).hexdigest()==APPLY_SHA)
    spec=importlib.util.spec_from_file_location("verified_core_apply",p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def diagnose(argv):
    stage="PINNED_APPLY";allowed={}
    try:
        need(len(argv)==13 and argv[1]=="--check")
        # Only the pinned non-mutating check code is ever invoked. No --apply.
        ap,_,review,operator,refresh,cfg,cfg_pin,src,luks,rd,rp,ff,fp=argv
        a=module(ap);allowed={Path(ap):"APPLY",Path(review):"REVIEW",Path(operator):"OPERATOR",
                              Path(refresh):"REFRESH",Path(src)/"credential_vault_operator.py":"VAULT"}
        stage="EXACT_OFF_CHECK"
        a.execute(*argv[1:])
        return 0
    except BaseException as e:
        # Fixed category and public source line only. No private message,
        # variable, stdout/stderr, paths or stack text.
        source="WRAPPER";line=0;entry=0
        t=e.__traceback__
        while t:
            p=Path(t.tb_frame.f_code.co_filename)
            if p==Path(argv[0]) and t.tb_frame.f_code.co_name=="execute":entry=t.tb_lineno
            if p in allowed and t.tb_frame.f_code.co_name not in ("need","pin","uid"):
                source=allowed[p];line=t.tb_lineno
            t=t.tb_next
        typ=type(e).__name__
        if typ not in ("ValueError","KeyError","TypeError","FileNotFoundError","PermissionError","OSError","JSONDecodeError",
                       "TimeoutExpired","AttributeError","AssertionError"):typ="OTHER"
        print("CORE_APPLY_CHECK_DIAG_HOLD_STAGE="+stage+" APPLY_LINE="+str(entry)+" SOURCE="+source+" LINE="+str(line)+" TYPE="+typ,flush=True)
        return 78
if __name__=="__main__":
    raise SystemExit(diagnose(sys.argv[1:]))
