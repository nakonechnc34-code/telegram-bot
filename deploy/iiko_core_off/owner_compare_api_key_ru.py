"""One hidden, read-only owner API-key comparison using exact #996 guards."""
import getpass
import hashlib
import hmac
import os
from pathlib import Path
import stat
import sys
import types
import warnings

SOURCE="/verified/owner_compare_iiko_identity.py"
SOURCE_SHA="1ec6d9d52d739e047a714bcaeeee45cf139a93207a8d6af610bf1f0000be38a2"
PROMPT=(
    "\nСравниваем только действующий API Key (из iikoWeb или проверенного первичного источника) "
    "с уже сохранённым на сервере. Ничего не меняем и не сохраняем. Запросов в iiko или базу данных нет.\n"
    "Не вводите Client Secret или App ID. Ввод скрыт. Enter подтверждает сравнение, Ctrl+C отменяет.\n"
    "API Key (hidden, Enter = compare; Ctrl+C = cancel): "
)
def need(ok):
    if not ok:raise ValueError("HOLD")
def source():
    p=Path(SOURCE);need(p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=65536)
        data=f.read(65537)
    need(0<len(data)<=65536 and hashlib.sha256(data).hexdigest()==SOURCE_SHA)
    m=types.ModuleType("verified_owner_compare");m.__file__=str(p)
    exec(compile(data,str(p),"exec"),m.__dict__)
    m.readonly_file(p)
    return m

def formatted(s):
    return int(len(s)==32 and s.isascii() and all(33<=ord(c)<127 for c in s))

def compare(fp_pin):
    m=source();m.environment();values=m.vault(fp_pin)
    try:
        need(all(os.isatty(n) for n in (0,1,2)))
        with open("/dev/tty","r",encoding="utf-8") as tty,open("/dev/tty","w",encoding="utf-8",buffering=1) as out:
            need(os.isatty(tty.fileno()) and os.tcgetpgrp(tty.fileno())==os.getpgrp())
            with warnings.catch_warnings():
                warnings.simplefilter("error",getpass.GetPassWarning)
                # All disclosure appears only AFTER native getpass disables echo.
                entered=getpass.getpass(PROMPT,stream=out)
        supplied=entered.strip()
        need(0<len(supplied)<=4096)
        stored=values["apiKey"]
        same=hmac.compare_digest(supplied.encode("utf-8"),stored.encode("ascii"))
        case_only=not same and supplied.isascii() and hmac.compare_digest(supplied.lower().encode("ascii"),stored.lower().encode("ascii"))
        flags=("API_KEY_MATCH" if same else "API_KEY_MISMATCH")+f" STORED_32_PRINTABLE_ASCII={formatted(stored)} SUPPLIED_32_PRINTABLE_ASCII={formatted(supplied)} TRIM_CHANGED={int(supplied!=entered)} CASE_ONLY_MATCH={int(case_only)} STORED_LEGACY_SHORT={int(len(stored)<=8)}"
        del entered,supplied,stored
        print("OWNER_API_KEY_COMPARE_ONLY_NO_PROVIDER_NO_DATABASE "+flags,flush=True)
    finally:values.clear()
def main(args):
    if not args:print("OWNER_API_KEY_COMPARE_RU_OFF_NO_PROVIDER_NO_DATABASE");return 0
    try:
        need(len(args)==2 and args[0]=="--api-key")
        compare(args[1]);return 0
    except BaseException:print("OWNER_API_KEY_COMPARE_RU_HOLD_NO_PROVIDER_NO_DATABASE",flush=True);return 78
if __name__=="__main__":sys.exit(main(sys.argv[1:]))
