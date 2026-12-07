#!/bin/sh
# Read the SWEET console log (kernel patch 0047) from a phone booted into
# OrangeFox recovery (fastboot boot recovery/recovery.img; adb root shell).
#   tools/sweet-log-pull.sh [-s SERIAL] OUT.txt
# Only reads: 1025 blocks (4 KiB) at the end of LUN 0 below the boot-menu block (or the end of PART=name).
set -eu

if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
	echo "Usage: $(basename "$0") [-s SERIAL] OUT.txt"
	echo "Pull the 4 MiB kernel log ring from the iOS root partition (ios, ios16 or userdata; PART=name) via recovery ADB."
	exit 0
fi

ADB="adb"
if [ "${1:-}" = "-s" ]; then
	shift
	SERIAL=${1:?Error: -s requires a device serial}
	shift
	ADB="adb -s $SERIAL"
fi

out=${1:?usage: sweet-log-pull.sh [-s SERIAL] OUT.txt}
command -v adb >/dev/null 2>&1 || { echo "Error: adb not found in PATH" >&2; exit 1; }

# 2026-12-07 (hotdogg, roots in files on userdata): the ring is in the free space at the end of LUN 0
# (/dev/block/sda), right below the 4 MiB boot-menu block: blocks last_usable-2048 .. last_usable-1024.
# That is the default when no ios/ios16 partition exists; PART=name reads the end of a partition instead.
# Works from TWRP (root adb) and from One UI (through Magisk su).
asroot() { if [ "$($ADB shell id -u | tr -d '\r')" = 0 ]; then echo "$1"; else echo "su -c '$1'"; fi; }
dev=""
if [ -n "${PART:-}" ]; then
	dev=$($ADB shell "for d in /dev/block/by-name/$PART /dev/block/bootdevice/by-name/$PART; do [ -e \$d ] && readlink -f \$d && exit 0; done" 2>/dev/null | tr -d '\r')
	[ -n "$dev" ] || { echo "no partition named $PART" >&2; exit 1; }
	bytes=$($ADB shell "$(asroot "blockdev --getsize64 $dev")" | tr -d '\r')
	skip=$((bytes / 4096 - 1025))
else
	dev=/dev/block/sda
	last=$($ADB exec-out "$(asroot "dd if=$dev bs=4096 skip=1 count=1 2>/dev/null")" | python3 -c 'import sys,struct;b=sys.stdin.buffer.read();assert b[:8]==b"EFI PART",b[:8];print(struct.unpack_from("<Q",b,48)[0])')
	skip=$((last + 1 - 1024 - 1025))
	bytes="last usable LBA $last"
fi
$ADB exec-out "$(asroot "dd if=$dev bs=4096 skip=$skip count=1025 2>/dev/null")" > "$out.bin"
echo "$dev: $bytes, read blocks $skip.. ($(stat -f %z "$out.bin" 2>/dev/null || stat -c %s "$out.bin") bytes)" >&2
python3 "$(dirname "$0")/sweet-log.py" "$out.bin" "$out"
