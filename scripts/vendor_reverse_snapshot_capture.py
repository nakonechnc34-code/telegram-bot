"""VPS-only one-shot capture, using the reviewed #635 supervised package.

Not an unattended worker. No network except the already authorized visible
browser read. No Telegram, raw output, profile copy, hidden API or passwords.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile

from utils import vendor_reverse_snapshot as wire
from utils.yandex_ui_poll import vendor_all_order_window


def publish(directory, raw):
    """Private immutable file; never overwrite/reuse an earlier observation."""
    path=directory/"snapshot.json"
    if path.exists() or path.is_symlink():raise wire.PullError("fixture_slot_exists")
    fd,name=tempfile.mkstemp(prefix=".snapshot-",dir=directory)
    try:
        with os.fdopen(fd,"wb") as file:
            file.write(raw);file.flush();os.fsync(file.fileno())
        os.link(name,path,follow_symlinks=False)
        parent=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(parent)
        finally:os.close(parent)
    finally:os.unlink(name)


def stage(observation,mapping,pins,directory,now):
    proof=vendor_all_order_window(mapping,observation,now,b"\x00"*32)
    if any(row[2] is None for row in proof["order_observations"].values()):
        raise wire.PullError("incomplete")
    raw=wire.envelope(pins,observation)
    publish(directory,raw)
    return proof["visible_rows"]


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("profile-dir","state-dir","manifest","output-dir"):
        p.add_argument("--"+name,type=Path,required=True)
    for name in ("generation","binding","mapping"):
        p.add_argument("--"+name,required=True)
    p.add_argument("--permit-rendered-read",action="store_true")
    p.add_argument("--permit-supervised-transfer",action="store_true")
    a=p.parse_args(argv)
    lock=None;old_umask=os.umask(0o077)
    try:
        if not a.permit_supervised_transfer:raise wire.PullError("permission_required")
        pins=(a.generation,a.binding,a.mapping)
        # Syntax-check pins before opening the browser.
        wire.envelope(pins,{})
        # Deliberately only present on the independently reviewed VPS package;
        # normal WOKKER runtime never imports or starts the browser.
        from scripts.vendor_vps_supervised import require_operator,load_mapping,browser_read,private,local_lock
        require_operator(a)
        profile=private(a.profile_dir,True);state=private(a.state_dir,True)
        output=private(a.output_dir,True)
        if any(x==y or x in y.parents or y in x.parents for x,y in
               ((profile,state),(profile,output),(state,output))):
            raise wire.PullError("private_directory_conflict")
        if (output/"snapshot.json").exists() or (output/"snapshot.json").is_symlink():
            raise wire.PullError("fixture_slot_exists")
        lock=local_lock(state)
        mapping=load_mapping(a.manifest)
        observation=browser_read(profile,mapping,True)
        if input("Разрешаете передать только текущий полный снимок оценок по заказам в WOKKER? "
                 "Первая запись без рассылки. Введите ДА или YES: ").strip() not in ("ДА","YES"):
            raise wire.PullError("operator_stopped")
        count=stage(observation,mapping,pins,output,datetime.now(timezone.utc))
        print(json.dumps({"snapshot_staged":True,"visible_rows":count,"telegram_sent":False}),flush=True)
        return 0
    except (Exception,KeyboardInterrupt):
        print('{"snapshot_staged":false,"telegram_sent":false}',flush=True)
        return 2
    finally:
        if lock is not None:os.close(lock)
        os.umask(old_umask)


if __name__=="__main__":
    raise SystemExit(main())
