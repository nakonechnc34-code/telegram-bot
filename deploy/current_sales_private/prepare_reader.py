"""Materialize only public exact reader inputs. No Docker or network."""
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import sys

PROFILE="91bd5f0c21343215f4e3d12f1957531e08e708b0"
WHEEL="psycopg2_binary-2.9.13-cp311-cp311-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"
HASH="930e7e58b33a4f9c39e7532d7a40147925cf3372baed4229cbebe0cf3ba9ce6b"
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}


def need(v):
    if not v:raise ValueError("HOLD exact reader context")


def main():
    if len(sys.argv)==1:print("PRIVATE_CURRENT_BUILD_OFF");return
    need(len(sys.argv)==5 and sys.argv[1]=="--materialize")
    rev,wheel,dst=sys.argv[2:]
    need(re.fullmatch(r"[a-f0-9]{40}",rev))
    def git(*args):
        return sp.check_output(["git",*args],env=ENV,timeout=10)
    need(git("rev-parse","HEAD").decode().strip()==rev
         and not git("status","--porcelain","--untracked-files=no").strip())
    wheel=Path(wheel);dst=Path(dst)
    need(wheel.is_absolute() and wheel.resolve()==wheel and wheel.name==WHEEL
         and dst.is_absolute() and dst.resolve()==dst and not dst.exists())
    fd=os.open(wheel,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_size==4281172)
        raw=f.read()
    need(sha256(raw).hexdigest()==HASH)
    dst.mkdir(mode=0o700)
    def write(path,data):
        p=dst/path;p.parent.mkdir(parents=True,exist_ok=True)
        with p.open("xb") as f:f.write(data)
    for name in ("modular_iiko_kernel.py","modular_sales_kernel.py"):
        write("app/utils/"+name,git("show",PROFILE+":utils/"+name))
    for name in ("contract.py","reader.py"):
        write("app/deploy/current_sales_private/"+name,git("show",rev+":deploy/current_sales_private/"+name))
    write("Dockerfile",git("show",rev+":deploy/current_sales_private/Dockerfile.reader"))
    write("requirements.txt",f"psycopg2-binary==2.9.13 --hash=sha256:{HASH}\n".encode())
    write("wheels/"+WHEEL,raw)
    print("PRIVATE_CURRENT_READER_CONTEXT_OK_NO_NETWORK")


if __name__=="__main__":
    try:main()
    except Exception:print("PRIVATE_CURRENT_BUILD_HOLD");raise SystemExit(78) from None
