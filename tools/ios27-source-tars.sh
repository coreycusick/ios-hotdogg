#!/bin/bash
# 2026-12-07: regenerate the two source tars tools/mkios27root-mac.sh needs, os-root.tar and systemos-cryptex.tar,
# from the iOS 27.2 (24B119) iPhone15,2 IPSW: download it with `ipsw` if it is not there yet, extract the OS and
# SystemOS cryptex disk images (ipsw decrypts the .aea wrappers), mount them read-only and tar them as root with
# numeric owners. appos-cryptex.tar and the lowered overlays (research/ios27.2/overlay) are still there.
#   bash tools/ios27-source-tars.sh 2>&1 | tee /tmp/ios27-source-tars.txt
# Needs: ipsw (brew install blacktop/tap/ipsw), sudo, ~45 GB free (IPSW ~9 GB, images ~12 GB, tars ~20 GB).
set -euo pipefail
W=~/Documents/Codex/2026-11-06/ok/work
R=${RESEARCH:-$W/ios-sweet-latest/research/ios27.2}
D=${IPSW_DIR:-$R/ipsw-24B119}
command -v ipsw >/dev/null || { echo "ipsw not installed: brew install blacktop/tap/ipsw"; exit 1; }
for t in os-root.tar systemos-cryptex.tar; do [ ! -e "$R/$t" ] || { echo "$R/$t exists: remove it first"; exit 1; }; done
mkdir -p "$D"
IPSW=$(ls "$D"/*.ipsw 2>/dev/null | head -1 || true)
if [ -z "$IPSW" ]; then
	echo "== download iPhone15,2 24B119"
	ipsw download ipsw --device iPhone15,2 --build 24B119 --output "$D" --confirm
	IPSW=$(ls "$D"/*.ipsw | head -1)
fi
echo "IPSW: $IPSW"
ipsw info "$IPSW" | head -20
echo "== extract the filesystem (OS) and SystemOS cryptex images"
for t in fs sys; do
	find "$D/dmg-$t" -name '*.dmg.aea' 2>/dev/null | grep -q . || ipsw extract --dmg $t "$IPSW" --output "$D/dmg-$t"
	# iOS 18+: the images are AEA-encrypted (.dmg.aea); ipsw fetches the key and decrypts to .dmg
	for a in $(find "$D/dmg-$t" -name '*.dmg.aea'); do
		[ -f "${a%.aea}" ] || ipsw fw aea "$a" --output "$(dirname "$a")"
	done
done
FS=$(find "$D/dmg-fs" -name '*.dmg' -size +1G | head -1)
SYS=$(find "$D/dmg-sys" -name '*.dmg' | head -1)
[ -n "$FS" ] && [ -n "$SYS" ] || { echo "decrypted images not found under $D/dmg-fs, $D/dmg-sys"; find "$D" -name '*.dmg*'; exit 1; }
ls -l "$FS" "$SYS"
pack() {	# pack IMAGE TAR
	local mp=/tmp/ios27-src-mount
	hdiutil detach "$mp" >/dev/null 2>&1 || true
	hdiutil attach -readonly -nobrowse -noverify -owners on -mountpoint "$mp" "$1"
	echo "== $2 from $(basename "$1") ($(du -sh "$mp" 2>/dev/null | cut -f1))"
	sudo tar --numeric-owner -cf "$2" -C "$mp" .
	sudo chown "$(id -u):$(id -g)" "$2"
	hdiutil detach "$mp"
	ls -l "$2"
}
pack "$FS" "$R/os-root.tar"
pack "$SYS" "$R/systemos-cryptex.tar"
echo "done. Next: FS=apfs bash tools/hotdogg-mkroot.sh  (RESEARCH=$R if not the default)"
