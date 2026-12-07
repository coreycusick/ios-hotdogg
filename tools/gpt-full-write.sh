#!/bin/bash
# 2026-12-07: from TWRP (adb), back up LUN0's live GPT, check it is the 2026-11-28 split layout, write the
# userdata-full table from tools/gpt-userdata-full.py, read it back, and reboot to the bootloader.
#   bash tools/gpt-full-write.sh 2>&1 | tee /tmp/gpt-step2.txt
set -euo pipefail
cd "$(dirname "$0")/.."
G=backup/edl-a12/gpt-lun0
echo "== 1/4 read the live table"
adb shell 'dd if=/dev/block/sda of=/tmp/live-head.bin bs=4096 count=6 && dd if=/dev/block/sda of=/tmp/live-tail.bin bs=4096 skip=61409275 count=5'
adb pull /tmp/live-head.bin $G/live-2026-12-07-head.bin
adb pull /tmp/live-tail.bin $G/live-2026-12-07-tail.bin
# The live table may differ from the 2026-11-28 readback only in partition attributes (ABL moves the
# active-slot bit between recovery_a and recovery_b): every entry's type, GUID, start, end and name must match.
python3 - $G/live-2026-12-07-head.bin $G/check-head.bin <<'PY'
import struct, sys
a, b = (open(f, 'rb').read() for f in sys.argv[1:3])
for i in range(32):
    ea, eb = a[8192 + 128 * i:8192 + 128 * (i + 1)], b[8192 + 128 * i:8192 + 128 * (i + 1)]
    name = ea[56:].decode('utf-16le').rstrip(chr(0))
    slot = name.endswith(('_a', '_b'))
    # A/B entries: ABL swaps the type GUID (active/inactive) and the slot attribute bits on a slot change.
    keep = (lambda e: e[16:48] + e[56:]) if slot else (lambda e: e[:48] + e[56:])
    if keep(ea) != keep(eb):
        sys.exit(f'entry {i} ({name}) changed since 2026-11-28 beyond slot type/attributes; not writing')
    if ea != eb:
        print(f'entry {i} ({name}): type {eb[:4][::-1].hex()}.. -> {ea[:4][::-1].hex()}.., attributes {eb[48:56][::-1].hex()} -> {ea[48:56][::-1].hex()} (slot change, kept)')
PY
echo "live table = 2026-11-28 layout (entries match apart from attributes)"
echo "== 2/4 build the new table"
python3 tools/gpt-userdata-full.py $G/live-2026-12-07-head.bin $G/live-2026-12-07-tail.bin $G/gpt-full
echo "== 3/4 write and read back"
adb push $G/gpt-full-head.bin /tmp/new-head.bin
adb push $G/gpt-full-tail.bin /tmp/new-tail.bin
adb shell 'dd if=/tmp/new-head.bin of=/dev/block/sda bs=4096 seek=0 count=6 conv=notrunc,fsync && dd if=/tmp/new-tail.bin of=/dev/block/sda bs=4096 seek=61409275 count=5 conv=notrunc,fsync && sync && dd if=/dev/block/sda of=/tmp/rb-head.bin bs=4096 count=6 && dd if=/dev/block/sda of=/tmp/rb-tail.bin bs=4096 skip=61409275 count=5 && cmp /tmp/rb-head.bin /tmp/new-head.bin && cmp /tmp/rb-tail.bin /tmp/new-tail.bin && echo READBACK OK' | tee /tmp/gpt-readback.txt
grep -q "READBACK OK" /tmp/gpt-readback.txt
echo "== 4/4 reboot to the bootloader"
adb reboot bootloader
