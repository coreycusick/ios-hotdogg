#!/bin/bash
# 2026-12-07 v12: corecrypto/APFS start check walks segments; prelink bss + LINKEDIT fixes; __TEXT_EXEC made RX (page-granular __PRELINK_TEXT, sweetapfstest=1).
# Rebuild the APFS test boot image with the kernel console back on screen (2026-12-06: the 2026-11-22/23 boot-logo
# patches - kernel boot picture, quiet console, hidden early marks - were reverted in the shared xnu-12377 tree).
#   bash ~/Documents/Codex/2026-11-06/ok/work/ios-hotdogg/tools/apfstest-console-build.sh
set -euo pipefail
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
	> /tmp/xnu-apfstest-v36.log 2>&1 || { grep -n -E "error:|\*\*\*" /tmp/xnu-apfstest-v36.log | head -30; exit 1; }
K=$X/BUILD/obj-ios26-sweet/DEVELOPMENT_ARM64_SWEET/mach.development.sweet
shasum -a 256 "$K"
for s in sweet_bootpic_draw sweet_console_quiet_early; do
	nm "$K" 2>/dev/null | grep -q "$s" && { echo "kernel still has $s - revert did not build"; exit 1; }
done
echo "== 2/3 APFS prelink"
cd "$H"
python3 tools/apfs-prelink.py --kernel "$K" --symbols "$K" \
	--kernelcache "$R/24B119__iPhone15,2/kernelcache.release.iPhone15,2" --research "$R" \
	--outdir outputs/apfs-prelink-work-v40 --lower-script "$W/ios-sweet-latest/tools/pac/lower-macho.py"
echo "== 3/3 boot image (console on screen)"
SHIM=shim/out/Image.hotdogg-recmenu-green PCIE1=1 CONSOLE=1 \
	KERNEL=outputs/apfs-prelink-work-v40/mach.development.sweet.apfstest \
	APFS_PRELINK_MANIFEST=outputs/apfs-prelink-work-v40/extra-segments.json \
	bash tools/hotdogg-mkboot.sh outputs/hotdogg-boot_b-apfstest-v36.img "log-gpu=1 sweetapfstest=1"
shasum -a 256 outputs/hotdogg-boot_b-apfstest-v36.img
echo "flash: fastboot flash boot_b $H/outputs/hotdogg-boot_b-apfstest-v36.img && fastboot reboot"
