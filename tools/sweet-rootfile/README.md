# SWEET file-backed HFS+ root (Stage 1)

This is an opt-in block-offset translation layer for the existing HFS+ root
device. The default `rd=ufsroot0` path remains the named GPT partition. When
the boot args include `sweetrootfile=1 ufsroot=userdata`, XNU requires a
validated `/chosen/sweet-rootfile-map` and presents the file as the same
`ufsroot0` block device, so the normal HFS+ matcher and root mount flow remain
in use. No discard/unmap operation is implemented. The root file is a
single-OS boot target: do not mount the same HFS+ file as two OS roots.

The `/chosen/sweet-rootfile-map` value is a little-endian v1 record: a 64-byte
header (`SWRFEXT1`, version, header/total byte counts, extent count, 4096-byte
block size, zero reserved word, file size, partition-relative base `0`, total
userdata blocks, FNV-1a-64 checksum calculated with the checksum field zero),
followed by `extent_count` triples of 64-bit (`logical_block`,
`physical_block`, `block_count`). The kernel accepts at most 4096 extents and
requires complete ordered logical coverage, aligned in-range physical ranges,
and no overlaps.

## Android helper

Build the FIEMAP collector with an Android NDK (for example, NDK r27):

```sh
NDK=$ANDROID_NDK_HOME
"$NDK/toolchains/llvm/prebuilt/darwin-x86_64/bin/aarch64-linux-android34-clang" \
  -O2 -Wall -Wextra -Werror -o sweetrootmap sweetrootmap.c
adb push sweetrootmap /data/local/tmp/sweetrootmap
adb shell su -c 'chmod 0755 /data/local/tmp/sweetrootmap'
adb push rootfile.sh /data/local/tmp/rootfile.sh
adb shell su -c 'chmod 0755 /data/local/tmp/rootfile.sh'
```

The One UI-side commands are:

```sh
su -c '/data/local/tmp/rootfile.sh create'          # default 40 GiB
su -c '/data/local/tmp/rootfile.sh grow 53687091200' # grow to 50 GiB
su -c '/data/local/tmp/rootfile.sh map'              # refresh FIEMAP only
```

The helper requires unencrypted ext4, checks FIEMAP coverage and 4 KiB alignment, and
refuses fscrypt, holes, delayed allocation, unwritten extents, shared extents, and
other unsafe FIEMAP flags. The script first uses `fallocate`, then explicitly
writes zeroes across the complete file (or just its newly grown tail), because
fallocate alone can leave unwritten extents. The kernel independently checks
the map checksum, version, exact lengths, file coverage, partition capacity,
logical ordering, physical bounds, and physical overlap before activating it.

## Put the map in the boot ADT

Pull the generated map to the build host. Rebuild the boot payload/image with
the refreshed map; this is a local image build and does not flash or install:

```sh
adb pull /data/apple/apple.img.map ./apple.img.map
ROOTFILE_MAP="$PWD/apple.img.map" \
  SHIM=shim/out/Image.hotdogg-recmenu-green PCIE1=1 \
  tools/hotdogg-mkboot.sh outputs/hotdogg-boot_b-rootfile.img
```

The boot script embeds the raw map bytes in `/chosen/sweet-rootfile-map` and
adds `sweetrootfile=1 ufsroot=userdata`, while retaining `rd=ufsroot0`.
Without `ROOTFILE_MAP`, the script continues to use `ufsroot=ios27` and does
not include the file-map property or boot argument.

Any grow/map operation invalidates the previous extent map. Pull the new map
and rebuild the ADT-bearing boot image before booting. The kernel validates the
map's internal integrity and exposes exactly the mapped file size; it cannot
query ext4 to prove that the map is the newest sidecar, so do not boot an old
image after growing or relocating the file. Re-run `map` after HFS+ formatting
and after every grow. Keep a known-good partition-root image and do not select
the file-root boot args until ext4, the HFS+ image, and the pulled map have
been independently checked.
