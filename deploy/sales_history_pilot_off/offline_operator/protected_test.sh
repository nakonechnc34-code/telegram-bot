#!/bin/bash
# CI-only disposable encrypted loopback image; never targets a pre-existing device.
set -euo pipefail
umask 077
[ "$(id -u)" -eq 0 ]
work=$(mktemp -d /dev/shm/wokker-luks-fixture-XXXXXXXX)
name="wokker-luks-fixture-$(openssl rand -hex 8)"
loop=
opened=0
mounted=0
cleanup() {
  set +e
  if [ "$mounted" -eq 1 ]; then umount "$work/mount" || return 1; fi
  if [ "$opened" -eq 1 ]; then cryptsetup close "$name" || return 1; fi
  if [ -n "$loop" ]; then
    [ "$(losetup -n -O BACK-FILE "$loop")" = "$work/loop.img" ] || return 1
    losetup -d "$loop" || return 1
  fi
  rm -f "$work/key" "$work/loop.img"
  rmdir "$work/mount" "$work" || true
}
trap cleanup EXIT
mkdir "$work/mount"
truncate -s 80M "$work/loop.img"
dd if=/dev/urandom of="$work/key" bs=32 count=1 status=none
loop=$(losetup --find --show "$work/loop.img")
[ "$(losetup -n -O BACK-FILE "$loop")" = "$work/loop.img" ]
cryptsetup luksFormat --batch-mode --type luks2 --pbkdf pbkdf2 --pbkdf-force-iterations 1000 --key-file "$work/key" "$loop"
cryptsetup open --type luks2 --key-file "$work/key" "$loop" "$name"
opened=1
mkfs.ext4 -q "/dev/mapper/$name"
mount -o nodev,nosuid,noexec "/dev/mapper/$name" "$work/mount"
mounted=1
python3 "$(dirname "$0")/protected_test.py" "$work/mount"
