#!/usr/bin/env python3
"""Read-only exact native owner+Sales precheck diagnostic; cannot start listener."""
import argparse
import asyncio
import os
from pathlib import Path
import re
import sys
import traceback

ROOT="/app/deploy/closed_portal_owner_off"
async def no_listener(*args):
    print("DIAG_PRECHECK_OK_NO_LISTENER",flush=True)
def diagnose(sales):
    if not (os.getuid()==os.geteuid()==19001 and os.getgid()==os.getegid()==19001):
        raise RuntimeError("HOLD")
    q=Path(sales)
    if q.parent!=Path("/run/wokker-sales-receipt") or not re.fullmatch(r"[a-zA-Z0-9._-]+\.json",q.name):
        raise RuntimeError("HOLD")
    sys.path.insert(0,ROOT)
    import private_sales_owner_runtime as r
    r.owner.run_private=no_listener
    sys.argv=["precheck-only","--receipt","/run/wokker-owner-receipt/runtime.json","--sales-receipt",str(q)]
    r.main()
def main():
    a=argparse.ArgumentParser()
    a.add_argument("--sales-receipt",required=True)
    opt=a.parse_args()
    try:
        diagnose(opt.sales_receipt)
    except Exception as exc:
        # Never show exception text, data, source line or locals.
        print("DIAG_HOLD",type(exc).__name__)
        for frame in traceback.extract_tb(exc.__traceback__):
            print(Path(frame.filename).name,frame.name,frame.lineno)
        return 78
    return 0
if __name__=="__main__":
    raise SystemExit(main())
