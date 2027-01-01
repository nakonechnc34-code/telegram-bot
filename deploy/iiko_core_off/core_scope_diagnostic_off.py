"""Categorical read-only diagnostics for exact #1053; stops before output."""
import hashlib,os,runpy,stat,sys,traceback
from pathlib import Path
EXPECTED="966af7310e7576667e6e96e0511e9d8518000f55bf18b6a5c896051138e34b0c"
STOP_LINE=190
class DryStop(Exception):pass
def need(x):
    if not x:raise ValueError("HOLD")
def inspect(script,args):
    p=Path(script);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0
        and not s.st_mode&0o022 and s.st_nlink==1)
    raw=p.read_bytes()
    need(hashlib.sha256(raw).hexdigest()==EXPECTED
         and raw.decode().splitlines()[STOP_LINE-1].lstrip().startswith("h.put(fenceout,"))
    need(len(args)==18)
    # Exact original reviewed script; prevent first output write even if
    # every source/CA/DNS/metadata gate passes. No provider HTTP / DB.
    m=runpy.run_path(str(p))
    def trace(frame,event,arg):
        if event=="line" and frame.f_code.co_filename==str(p) and frame.f_lineno==STOP_LINE:raise DryStop()
        return trace
    try:
        sys.settrace(trace)
        m["prepare"](*args)
    except DryStop:
        print("CORE_SCOPE_DIAG_ALL_GATES_READY_STOPPED_BEFORE_WRITE",flush=True);return 0
    except BaseException as e:
        sys.settrace(None)
        fs=traceback.extract_tb(e.__traceback__)[-8:]
        print("CORE_SCOPE_DIAG_HOLD_TYPE="+type(e).__name__+" FRAMES="+",".join(
            Path(f.filename).name+":"+str(f.lineno)+":"+f.name for f in fs),flush=True);return 78
    finally:sys.settrace(None)
    raise ValueError("UNEXPECTED_RETURN")
if __name__=="__main__":
    try:
        need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__)
        if len(sys.argv)==1:print("CORE_SCOPE_DIAG_OFF_NO_DATABASE_NO_PROVIDER")
        else:raise SystemExit(inspect(sys.argv[1],sys.argv[2:]))
    except SystemExit:raise
    except BaseException:print("CORE_SCOPE_DIAG_HOLD_BEFORE_EXACT_CALL",flush=True);raise SystemExit(78) from None
