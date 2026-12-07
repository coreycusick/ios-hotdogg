#!/usr/bin/env python3
"""Cut the APFS container out of a raw disk image (hdiutil UDTO .cdr with a GPT, or a bare container).

  apfs-container-extract.py IMAGE.cdr OUT.apfs

Finds the NX superblock ("NXSB" at byte 32 of the container's block 0) on a 4 KiB boundary in the first 64 MiB and
copies nx_block_count * nx_block_size bytes from there. Copies with sparse holes where the source has zeros
(2026-12-07, APFS iOS root for tools/rootfile-simg.py).
"""
import os, struct, sys

src, dst = sys.argv[1], sys.argv[2]
with open(src, 'rb') as f:
    head = f.read(64 << 20)
    start = None
    for off in range(0, len(head) - 4096, 512):
        if head[off + 32:off + 36] == b'NXSB':
            start = off
            break
    assert start is not None, 'no APFS container superblock in the first 64 MiB'
    bsize, bcount = struct.unpack_from('<IQ', head, start + 36)
    assert bsize == 4096, f'container block size {bsize}, want 4096'
    total = bsize * bcount
    print(f'container at byte {start}, {bcount} blocks of {bsize} = {total / (1 << 30):.2f} GiB')
    f.seek(start)
    with open(dst, 'wb') as o:
        left, data = total, 0
        zero = bytes(1 << 20)
        while left:
            b = f.read(min(left, 1 << 20))
            assert b, 'source image ends inside the container'
            if b == zero[:len(b)]:
                o.seek(len(b), os.SEEK_CUR)
            else:
                o.write(b); data += len(b)
            left -= len(b)
        o.truncate(total)
print(f'wrote {dst}: {total} bytes ({data >> 20} MiB non-zero)')
