#!/bin/bash
# Pack the SWEETBOX that gives a hotdogg iOS root its own Wi-Fi pieces (2026-11-28). The fresh root carries
# guacamole's modem firmware and modem EFS in /var/local/fw (mkios27root-mac.sh extras); hotdogg needs its own:
#   ROOT/private/var/local/bin/wland              userland/out/wland (board-aware modem region: wland.c mpss_size)
#   ROOT/private/var/local/fw/modem/...           hotdogg's modem_a image/ files (modem.mdt + .bNN, wlanmdsp.mbn,
#                                                 bdwlan.*, modemuw.jsn) from the EDL backup
#   ROOT/private/var/local/fw/rmtfs/*.img         hotdogg's modemst1/modemst2/fsg/fsc (its IMEI and calibration)
# Firmware and EFS come from backup/ (never in git) and only go to the phone. Writes nothing to the phone itself:
#   tools/hotdogg-wifi-box.sh OUT.img      then  fastboot flash rawdump OUT.img  and boot with sweetboxroot=1
set -euo pipefail
[ $# -eq 1 ] || { sed -n '2,10p' "$0"; exit 1; }
abs() { case "$1" in /*) echo "$1" ;; *) echo "$PWD/$1" ;; esac; }
OUT=$(abs "$1")
cd "$(dirname "$0")/.."
B=backup/edl-a12
FW=$B/modem_a-fat/image
[ -f "$FW/modem.mdt" ] || python3 backup/fat16x.py $B/dumps/lun4/modem_a.bin $B/modem_a-fat image
grep -aq "IODeviceTree:/sweet-board" userland/out/wland 2>/dev/null ||
	{ echo "userland/out/wland is missing or older than the hotdogg modem-region change: run userland/build.sh"; exit 1; }
args=(ROOT/private/var/local/bin/wland userland/out/wland)
for f in "$FW"/modem.mdt "$FW"/modem.b[0-9][0-9] "$FW"/wlanmdsp.mbn "$FW"/modemuw.jsn "$FW"/bdwlan.*; do
	args+=("ROOT/private/var/local/fw/modem/$(basename "$f" | tr 'A-Z' 'a-z')" "$f")
done
for p in modemst1 modemst2 fsg fsc; do
	args+=("ROOT/private/var/local/fw/rmtfs/$p.img" "$B/dumps/lun5/$p.bin")
done
python3 tools/sweet-mailbox.py pack "$OUT" "${args[@]}" | tail -2
