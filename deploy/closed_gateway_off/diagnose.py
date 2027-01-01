"""Diagnostic-only observer for immutable #1023 review.py. No host changes."""
import hashlib
from pathlib import Path
import stat
import os
import sys

PIN="50b5670b0b391c26f91914ae54cd0207fa82c78876f42eda6bc3dfe3eff61825"
CODE="<PINNED_GATEWAY_REVIEW>"
LABELS={
("__main__",162):"CLI_GUARD",("__main__",164):"REVIEW",
("review",150):"FILES_OR_CLI",("review",151):"DOCKER_EMPTY_BEFORE",
("review",153):"IMAGE_METADATA",("review",154):"DOCKER_EMPTY_AFTER",
("review_files",100):"STAGE_ROOT",("review_files",101):"EXTERNAL_PINS",
("review_files",102):"SOURCE_MANIFEST",("review_files",103):"SOURCE_RECEIPT",
("review_files",104):"SOURCE_HOLD_MARKER",("review_files",106):"SOURCE_FILE_BYTES",
("review_files",107):"PORTAL_BUILD_RECEIPT",("review_files",108):"SALES_BUILD_RECEIPT",
("review_files",109):"MODULE_BUILD_RECEIPT",("review_files",110):"NOTIFICATION_BUILD_RECEIPT",
("review_files",111):"PORTAL_SOURCE_RECEIPT",("review_files",112):"PORTAL_SOURCE_SHAPE",
("review_files",114):"PORTAL_SOURCE_FILE_BYTES",("review_files",115):"PORTAL_COMPOSE",
("review_files",116):"PORTAL_COMPOSE_SERVICE",("review_files",117):"PORTAL_COMPOSE_OFF",
("review_files",118):"PORTAL_COMPOSE_OFF",("review_files",120):"SALES_SOURCE_PACK",
("review_files",121):"SALES_SOURCE_TAR",("review_files",122):"SALES_SOURCE_MEMBERS",
("review_files",123):"SALES_PROFILE_PACK",("review_files",125):"DISTINCT_IMAGE_IDS",
("file",58):"FILE_METADATA",("file",59):"FILE_READ",("file",60):"FILE_SHA_PIN",
("directory",56):"DIRECTORY_METADATA",("canonical",55):"CANONICAL_PATH",
("source_receipt",71):"SOURCE_ROWS",("source_receipt",67):"SOURCE_RECEIPT_VALUES",
("source_receipt",68):"SOURCE_RECEIPT_VALUES",("source_receipt",69):"SOURCE_RECEIPT_VALUES",
("portal_receipt",75):"PORTAL_RECEIPT_VALUES",("portal_receipt",76):"PORTAL_RECEIPT_VALUES",
("sales_receipt",80):"SALES_RECEIPT_VALUES",("sales_receipt",81):"SALES_RECEIPT_VALUES",
("sales_receipt",82):"SALES_RECEIPT_VALUES",("sales_receipt",85):"SALES_IMAGE_RECEIPT",
("modules_receipt",88):"MODULE_RECEIPT_VALUES",("modules_receipt",89):"MODULE_RECEIPT_VALUES",
("modules_receipt",90):"MODULE_RECEIPT_VALUES",
("notification_receipt",95):"NOTIFICATION_RECEIPT_VALUES",("notification_receipt",96):"NOTIFICATION_RECEIPT_VALUES",
("notification_receipt",97):"NOTIFICATION_RECEIPT_VALUES",
("image_check",141):"IMAGE_ID_PLATFORM",("image_check",142):"IMAGE_LABELS_MOUNTS_PORTS",
("image_check",143):"IMAGE_USER_ENTRYPOINT_CMD",("image_check",145):"NOTIFICATION_ENV",
("image_check",146):"NOTIFICATION_OFF_ENV",("docker",148):"DOCKER_METADATA_COMMAND",
("exact_shape",64):"EXACT_FIELDS",("decode",54):"JSON_DECODE",("pairs",53):"JSON_UNIQUE_KEYS",
("pin",49):"PIN_SYNTAX",("iid",50):"IMAGE_ID_SYNTAX",("all_off",63):"OFF_FLAGS",
("need",47):"GUARD_REJECTED"}
# Python may attribute a multiline expression to a neighboring line. Unknown
# locations map to a fixed fallback, never display locals or exception text.
ERRORS={"ValueError","TypeError","KeyError","FileNotFoundError","PermissionError",
        "OSError","CalledProcessError","TimeoutExpired","ReadError","JSONDecodeError",
        "RuntimeError","AttributeError","AssertionError","SystemExit"}
def main():
    if not (os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode
            and __debug__ and sys.gettrace() is None and len(sys.argv)==9
            and sys.argv[2]=="--review"):
        print("GATEWAY_DIAGNOSTIC_PIN_OR_CLI_HOLD",flush=True);return 78
    p=Path(sys.argv[1])
    try:
        # The observer executes only immutable reviewed public source bytes,
        # not arbitrary caller-supplied Python and not the path after hashing.
        s=p.lstat()
        if not (p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode)
                and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=65536):
            raise ValueError()
        raw=p.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=PIN:raise ValueError()
        code=compile(raw,CODE,"exec")
    except (OSError,ValueError,SyntaxError):
        print("GATEWAY_DIAGNOSTIC_SOURCE_PIN_HOLD",flush=True);return 78
    old=sys.argv;sys.argv=old[1:];last=[]
    def trace(f,e,a):
        if f.f_code.co_filename==CODE and e=="exception" and a[0] is not SystemExit:
            name=f.f_code.co_name
            if name=="<module>":name="__main__"
            kind=a[0].__name__
            row=(LABELS.get((name,f.f_lineno),"REVIEW_OTHER"),kind if kind in ERRORS else "OTHER")
            if len(last)<128:last.append(row)
        return trace
    try:
        sys.settrace(trace)
        exec(code,{"__name__":"__main__","__file__":str(p)})
    except SystemExit as exc:
        # Preserve the original outcome; no retry or alternate execution.
        print("GATEWAY_DIAGNOSTIC "+" ".join(a+":"+b for a,b in last[-10:]),flush=True)
        return exc.code if type(exc.code)is int else 78
    finally:
        sys.settrace(None);sys.argv=old
    print("GATEWAY_DIAGNOSTIC_REVIEW_OK_STILL_HOLD_ACTIVATION",flush=True);return 0
if __name__=="__main__":raise SystemExit(main())
