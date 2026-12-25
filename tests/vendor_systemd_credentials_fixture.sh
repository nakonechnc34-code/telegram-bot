#!/usr/bin/env bash
# Disposable CI VM only: generated synthetic credentials/observations.
set -euo pipefail
umask 077
app=/opt/wokker-vendor
test "$(id -u)" -eq 0
test "$(cat /proc/1/comm)" = systemd
test ! -e "$app"
useradd --system --no-create-home --shell /usr/sbin/nologin wokker-transport
useradd --system --no-create-home --shell /usr/sbin/nologin wokker-browser
install -d -m755 "$app" "$app/scripts" "$app/utils" "$app/deploy" "$app/.venv/bin" "$app/acl-fixture"
python_path=$(readlink -f "$(command -v python3)")
[[ -x "$python_path" ]] || { echo FIXTURE_PYTHON_MISSING; exit 2; }
ln -s "$python_path" "$app/.venv/bin/python"
for f in scripts/vendor_reverse_snapshot_listener.py scripts/vendor_reverse_tls_listener.py utils/vendor_reverse_snapshot.py utils/yandex_ui_poll.py utils/yandex_collector_contract.py deploy/vendor-reverse-snapshot-listener.sh; do
  install -m644 "$f" "$app/$f"
done
orig=$(mktemp -d)
chmod 700 "$orig"
trap 'rm -rf -- "$orig"' EXIT
# Synthetic key/certs only. No repository secrets or source/Telegram access.
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=fixture-client-ca \
  -keyout "$orig/ca.key" -out "$orig/ca" >/dev/null 2>&1
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=fixture-server \
  -addext 'subjectAltName=IP:8.8.8.8' -addext 'extendedKeyUsage=serverAuth' \
  -keyout "$orig/key" -out "$orig/cert" >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes -subj /CN=fixture-client \
  -keyout "$orig/client.key" -out "$orig/client.csr" >/dev/null 2>&1
openssl x509 -req -in "$orig/client.csr" -CA "$orig/ca" -CAkey "$orig/ca.key" \
  -CAcreateserial -days 1 -out "$orig/client.crt" >/dev/null 2>&1
openssl x509 -in "$orig/client.crt" -outform DER | sha256sum | cut -d' ' -f1 > "$orig/fingerprint"
cd "$app"
python3 -B - "$orig" <<'PY'
from datetime import datetime,timedelta,timezone
from pathlib import Path
import sys
from uuid import uuid4
from utils import vendor_reverse_snapshot as wire
from utils.yandex_collector_contract import MOSCOW
root=Path(sys.argv[1])
now=datetime.now(timezone.utc);day=now.astimezone(MOSCOW).date()
mapping={"fixture":"Synthetic point"}
pins=tuple(str(uuid4()) for _ in range(3))
raw={"source":"vendor","service":"vendor_all","filter":"all","interface":"authorized_visible_ui",
     "complete":True,"pagination_complete":True,"from_date":(day-timedelta(days=1)).isoformat(),
     "through_date":day.isoformat(),"observed_at":now.isoformat(),
     "rows":[{"restaurant_key":"fixture","source_key":"Synthetic point",
              "visible_order_number":day.strftime("%y%m%d")+"-0000001","display_group_day":day.isoformat(),
              "rating":5,"kind":"restaurant_feedback"}],"visible_total":1,"point_scope":mapping,
     "all_ratings":True,"all_comments":True,"all_statuses":True,"window_mode":"rolling_day_ui"}
(root/"snapshot").write_bytes(wire.envelope(pins,raw))
(root/"manifest").write_bytes(wire.encode(mapping))
(root/"vars").write_text(" ".join((*pins,(now+timedelta(minutes=5)).isoformat(),str(uuid4())))+"\n")
PY
chmod 600 "$orig"/{snapshot,manifest,ca,cert,key,fingerprint,vars}
read -r generation binding mapping until receipt < "$orig/vars"
# Make the disposable fixture match root-installed package invariants.
# GitHub runner sudo may preserve a group, or toolchain-created modes.
chown -R root:root "$app"
find "$app" -xdev \( -type f -o -type d \) -exec chmod go-w {} +
printf "FIXTURE_EXECUTABLE=%s ROOT_UID=%s\\n" "$(test -x "$app/.venv/bin/python" && echo yes || echo no)" "$(stat -c %u "$app")"
find "$app" -xdev \( -type f -o -type d \) \( ! -user root -o -perm /022 \) -printf "FIXTURE_UNSAFE %m %u %p\\n"
set +e
result=$(bash "$app/deploy/vendor-reverse-snapshot-listener.sh" --verify-credentials-only \
  --permit-supervised-transfer 10.1.2.3 8.8.8.8 "$generation" "$binding" "$mapping" "$until" \
  "$orig/snapshot" "$orig/manifest" "$orig/ca" "$orig/cert" "$orig/key" "$orig/fingerprint" "$receipt" 2>&1)
status=$?
set -e
printf '%s\n' "$result"
test "$status" -eq 0
grep -Fxq '{"snapshot_credentials":"verified","vendor_read":false,"telegram_sent":false}' <<< "$result"
test ! -e "/var/lib/wokker-vendor-reverse-snapshot-$receipt/receipt"
test -z "$(ss -H -ltn 'sport = :8443')"
# Exercise the exact observed Linux root-owned model even if this runner's
# systemd version uses chown instead: kernel ACL, real different unprivileged
# UID, no secret files, no socket. Reject extra group/user permissions.
python3 - <<'PY'
from pathlib import Path
import os,pwd,struct
uid=pwd.getpwnam("wokker-transport").pw_uid
other=pwd.getpwnam("wokker-browser").pw_uid
root=Path("/opt/wokker-vendor/acl-fixture")
u=0xffffffff
def acl(path,permission,extra=(),group=0):
    entries=[(1,permission,u),(2,permission,uid),*extra,(4,group,u),(16,permission,u),(32,0,u)]
    os.setxattr(path,"system.posix_acl_access",struct.pack("<I",2)+b"".join(struct.pack("<HHI",*x) for x in entries))
for name in ("allow","group","other"):
    (root/name).write_bytes(b"synthetic")
acl(root/"allow",4)
acl(root/"group",4,group=4)
acl(root/"other",4,extra=((2,4,other),) if uid<other else ())
# Named users must be ordered numerically in the kernel ACL. The exact
# root-owned group case is always independently checked below.
if other<uid:
    entries=[(1,4,u),(2,4,other),(2,4,uid),(4,0,u),(16,4,u),(32,0,u)]
    os.setxattr(root/"other","system.posix_acl_access",struct.pack("<I",2)+b"".join(struct.pack("<HHI",*x) for x in entries))
dirpath=root/"allow-dir";dirpath.mkdir()
acl(dirpath,5)
(root/"link").symlink_to(root/"allow")
PY
runuser -u wokker-transport -- "$app/.venv/bin/python" -B - <<'PY'
from pathlib import Path
import os
from scripts.vendor_reverse_snapshot_listener import _credential_acl
from utils.vendor_reverse_snapshot import PullError
base=Path("/opt/wokker-vendor/acl-fixture")
assert os.geteuid()!=0
for name,directory in (("allow",False),("allow-dir",True)):
    fd=os.open(base/name,os.O_RDONLY|os.O_NOFOLLOW)
    try: _credential_acl(fd,os.geteuid(),directory)
    finally: os.close(fd)
for name in ("group","other"):
    fd=os.open(base/name,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        try: _credential_acl(fd,os.geteuid(),False)
        except PullError: pass
        else: raise AssertionError("unsafe ACL accepted")
    finally: os.close(fd)
try: os.open(base/"link",os.O_RDONLY|os.O_NOFOLLOW)
except OSError: pass
else: raise AssertionError("symlink accepted")
print("SYSTEMD_AND_EXACT_KERNEL_ACL_VERIFIED_NO_NETWORK")
PY
