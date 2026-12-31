"""Read-only validation of explicit protected-local-dump mode (Linux root only)."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp


def _read(*argv):
    return sp.run(argv,check=True,stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=10,env={"PATH":"/usr/bin:/usr/sbin","LC_ALL":"C"}).stdout.decode()


def _major_minor(n):
    return f"{os.major(n)}:{os.minor(n)}"


def inspect_mount(path, info):
    if (os.getuid()!=0 or os.geteuid()!=0 or not path.is_absolute()
            or path.resolve(strict=True)!=path or not stat.S_ISREG(info.st_mode)
            or info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o600):
        raise ValueError()
    fs=json.loads(_read("/usr/bin/findmnt","--json","--target",str(path),
                         "--output","TARGET,SOURCE,FSTYPE,OPTIONS,MAJ:MIN"))["filesystems"]
    if len(fs)!=1:
        raise ValueError()
    m=fs[0]
    target=Path(m["target"])
    source=m["source"]
    if (target==Path("/") or target.resolve(strict=True)!=target or not path.is_relative_to(target)
            or m["fstype"]!="ext4" or not {"nodev","nosuid"}<=set(m["options"].split(","))
            or not re.fullmatch(r"/dev/mapper/[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}",source)):
        raise ValueError()
    dev=Path(source).stat()
    if (not stat.S_ISBLK(dev.st_mode) or _major_minor(dev.st_rdev)!=m["maj:min"]
            or info.st_dev!=dev.st_rdev or _major_minor(target.stat().st_dev)!=m["maj:min"]):
        raise ValueError()
    # Do not infer encryption from the mapper name. Kernel block type and
    # cryptsetup independently prove the active device and LUKS2 metadata.
    lsblk=_read("/usr/bin/lsblk","-dn","-o","TYPE,MAJ:MIN",source).split()
    if lsblk!=["crypt",m["maj:min"]]:
        raise ValueError()
    status=_read("/usr/sbin/cryptsetup","status",Path(source).name)
    if not re.search(r"^\s*type:\s*LUKS2\s*$",status,re.M):
        raise ValueError()
    return (target,source,m["maj:min"])


def open_protected(path):
    if not path.is_absolute() or path.resolve(strict=True)!=path:
        raise ValueError()
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    stream=os.fdopen(fd,"rb")
    try:
        inspect_mount(path,os.fstat(fd))
        return stream
    except BaseException:
        stream.close()
        raise
