#!/system/bin/sh
# One UI root helper. It only creates/updates /data/apple/apple.img and its
# sidecar map; it never writes a boot partition. Rebuild/replace the boot
# payload with ROOTFILE_MAP=<pulled sidecar> to refresh /chosen.
set -eu

FILE=/data/apple/apple.img
MAP=/data/apple/apple.img.map
PART=/dev/block/by-name/userdata
HELPER=/data/local/tmp/sweetrootmap
CHUNK=16777216

die() { echo "sweet-rootfile: $*" >&2; exit 1; }
need_root() { [ "$(id -u)" = 0 ] || die "run as root"; }
need_tools() {
	command -v fallocate >/dev/null 2>&1 || die "fallocate is required (install the matching toybox/tool binary)"
	command -v dd >/dev/null 2>&1 || die "dd is required"
	[ -x "$HELPER" ] || die "$HELPER missing; build tools/sweet-rootfile/sweetrootmap.c for Android arm64"
	[ -b "$PART" ] || die "$PART is not a block device"
}
# 2026-12-07: sizes are in MiB. Android's mksh does 32-bit shell arithmetic, so a byte count like 42949672960
# (40 GiB) overflowed and every create failed with "size must be at least 16 MiB".
validate_size() {
	case "$1" in ''|*[!0-9]*) die "size must be an integer MiB count";; esac
	[ "$1" -ge 16 ] || die "size must be at least 16 MiB"
	[ $(( $1 % 16 )) -eq 0 ] || die "size must be a multiple of 16 MiB"
}
write_zeros() {
	# Explicitly write every byte. fallocate alone leaves FIEMAP UNWRITTEN
	# extents, which the kernel deliberately rejects.
	dd if=/dev/zero of="$FILE" bs="$CHUNK" count="$1" conv=notrunc,fsync
}
refresh_map() {
	sync
	"$HELPER" map "$FILE" "$PART" "$MAP"
	chmod 0600 "$MAP"
	echo "Map ready: $MAP (pull it to the host and embed with ROOTFILE_MAP=... tools/hotdogg-mkboot.sh)"
}

need_root
need_tools
mkdir -p /data/apple
chmod 0700 /data/apple

case "${1:-}" in
create)
	SIZE=${2:-40960} # MiB: 40 GiB
	validate_size "$SIZE"
	[ ! -e "$FILE" ] || die "$FILE already exists; use grow or remove it deliberately first"
	fallocate -l "${SIZE}m" "$FILE"
	write_zeros "$((SIZE / 16))"
	chmod 0600 "$FILE"
	refresh_map
	;;
grow)
	[ -f "$FILE" ] || die "$FILE does not exist; run create first"
	SIZE=${2:-}
	[ -n "$SIZE" ] || die "usage: $0 grow NEW_TOTAL_MIB"
	validate_size "$SIZE"
	OLD=$(( $(stat -c %b "$FILE") / 2048 ))     # 512-byte blocks -> MiB (fully written file)
	[ $(( OLD % 16 )) -eq 0 ] || die "existing size is not 16 MiB aligned"
	[ "$SIZE" -gt "$OLD" ] || die "new size must be larger than $OLD MiB"
	fallocate -l "${SIZE}m" "$FILE"
	# Only the newly added range needs first-write initialization.
	dd if=/dev/zero of="$FILE" bs="$CHUNK" seek=$((OLD / 16)) count=$(((SIZE - OLD) / 16)) conv=notrunc,fsync
	refresh_map
	;;
map)
	[ -f "$FILE" ] || die "$FILE does not exist"
	refresh_map
	;;
*)
	cat >&2 <<EOF
Usage:
  $0 create [total_MiB]     # defaults to 40960 (40 GiB); initializes all extents
  $0 grow NEW_TOTAL_MIB     # initializes only the added range and refreshes FIEMAP
  $0 map                    # re-scan and refresh the map

After every create/grow/map, pull $MAP to the build host and rebuild the
boot payload with ROOTFILE_MAP=<map> tools/hotdogg-mkboot.sh. Do not boot a
stale map; the kernel rejects invalid maps before mounting root.
EOF
	exit 2
	;;
esac
