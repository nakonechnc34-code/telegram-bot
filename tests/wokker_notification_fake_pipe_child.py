"""Fictional sink. Reads one bounded frame, has no provider or application imports."""
import os
import re
import sys
from time import sleep


def main():
    if len(sys.argv)!=1 or set(os.environ)-{"LC_CTYPE"}:
        return 3
    frame=sys.stdin.buffer.read(4098)
    if not re.fullmatch(rb"[A-Za-z0-9_:.-]{20,4096}\n",frame):
        return 4
    if frame.startswith(b"synthetic_timeout_"):
        sleep(30)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
