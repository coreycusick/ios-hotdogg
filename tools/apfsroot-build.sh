#!/bin/bash
# 2026-12-07: boot image for the APFS iOS root in /data/apple/apple.img (a file on userdata).
#   bash tools/apfsroot-build.sh MAP VERSION
# MAP: apple.img.map pulled from One UI (tools/sweet-rootfile/rootfile.sh map). VERSION: a number for the output names.
# Kernel (shared tree) -> APFS/corecrypto prelink -> outputs/hotdogg-boot_b-apfsroot-vVERSION.img, no console
# (the boot-args are at XNU's 607-byte limit); the kernel log goes to the free space at the end of LUN 0
# (tools/sweet-log-pull.sh).
set -euo pipefail
MAP=$(cd "$(dirname "$1")" && pwd)/$(basename "$1"); V=${2:?usage: apfsroot-build.sh MAP VERSION}
[ -f "$MAP" ] || { echo "no map $MAP"; exit 1; }
W=~/Documents/Codex/2026-11-06/ok/work
X=$W/ios-sweet-latest/work/xnu-12377
H=$W/ios-hotdogg
R=$W/ios-sweet-latest/research/ios27.2/apfs-prelink
echo "== 1/3 kernel"
cd "$X"
make -j8 MAKEJOBS=-j8 SDKROOT="$(xcrun --sdk iphoneos --show-sdk-path)" KERNEL_SDKROOT="$PWD/BUILD/sdk-ios26" \
	OBJROOT="$PWD/BUILD/obj-ios26-sweet" SYMROOT="$PWD/BUILD/obj-ios26-sweet" KERNEL_CONFIGS=DEVELOPMENT \
	ARCH_CONFIGS=ARM64 MACHINE_CONFIGS=SWEET BUILD_WERROR=0 BUILD_LTO=0 BUILD_DSYM=0 DO_CTFMERGE=0 \
	MEMORY_SIZE=34359738368 SYSCTL_HW_PHYSICALCPU=8 SYSCTL_HW_LOGICALCPU=8 RC_DARWIN_KERNEL_VERSION=25.5.0 \
	> /tmp/xnu-apfsroot-v$V.log 2>&1 || { grep -n -E "error:|\*\*\*" /tmp/xnu-apfsroot-v$V.log | head -30; exit 1; }
K=$X/BUILD/obj-ios26-sweet/DEVELOPMENT_ARM64_SWEET/mach.development.sweet
shasum -a 256 "$K"
echo "== 2/3 APFS prelink"
cd "$H"
python3 tools/apfs-prelink.py --kernel "$K" --symbols "$K" \
	--kernelcache "$R/24B119__iPhone15,2/kernelcache.release.iPhone15,2" --research "$R" \
	--outdir outputs/apfsroot-prelink-v$V --lower-script "$W/ios-sweet-latest/tools/pac/lower-macho.py"
echo "== 3/3 boot image (APFS root file, -v console on screen)"
SHIM=shim/out/Image.hotdogg-recmenu-green PCIE1=0 CONSOLE=1 ROOTFILE_MAP="$MAP" \
	KERNEL=outputs/apfsroot-prelink-v$V/mach.development.sweet.apfstest \
	APFS_PRELINK_MANIFEST=outputs/apfsroot-prelink-v$V/extra-segments.json \
	bash tools/hotdogg-mkboot.sh outputs/hotdogg-boot_b-apfsroot-v$V.img "sweetapfstest=1"
shasum -a 256 outputs/hotdogg-boot_b-apfsroot-v$V.img
