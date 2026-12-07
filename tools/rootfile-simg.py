#!/usr/bin/env python3
"""Android sparse image for the userdata partition that writes a container image INTO the root file.

  rootfile-simg.py apple.img.map CONTAINER.apfs OUT.simg

apple.img.map is the SWRFEXT1 extent map tools/sweet-rootfile/rootfile.sh made for /data/apple/apple.img
(logical 4 KiB block -> userdata-relative physical block). The output covers the whole userdata partition: RAW
chunks only at the physical blocks of apple.img where CONTAINER has non-zero data, DONT_CARE everywhere else, so
`fastboot flash userdata OUT.simg` writes nothing but those blocks. rootfile.sh create zero-fills apple.img first,
so leaving the container's all-zero blocks out is exact. (2026-12-07, APFS iOS root in a file on userdata.)
"""
import struct, sys

BS = 4096
mp, img, out = sys.argv[1], sys.argv[2], sys.argv[3]
m = open(mp, 'rb').read()
magic, ver, hdr, tot, n, bsz, rsv, fbytes, base, ublocks, csum = struct.unpack_from('<8sIIIIIIQQQQ', m, 0)
assert magic == b'SWRFEXT1' and ver == 1 and bsz == BS and base == 0, (magic, ver, bsz, base)
ext = [struct.unpack_from('<QQQ', m, hdr + 24 * i) for i in range(n)]
ext.sort()
cont = open(img, 'rb')
cont.seek(0, 2)
csize = cont.tell()
assert csize % BS == 0 and csize <= fbytes, f'container {csize} bytes does not fit the {fbytes}-byte root file'
# physical runs to write: (phys_block, count, logical_block), only non-zero data
runs = []
ZB = bytes(BS)
for lg, ph, cnt in ext:
    k = 0
    while k < cnt and (lg + k) * BS < csize:
        step = min(cnt - k, 256, (csize // BS) - (lg + k))
        cont.seek((lg + k) * BS)
        buf = cont.read(step * BS)
        for j in range(step):
            if buf[j * BS:(j + 1) * BS] == ZB:
                continue
            lb, pb = lg + k + j, ph + k + j
            if runs and runs[-1][0] + runs[-1][1] == pb and runs[-1][2] + runs[-1][1] == lb:
                runs[-1][1] += 1
            else:
                runs.append([pb, 1, lb])
        k += step
runs.sort()
chunks = []
pos = 0
for ph, cnt, lb in runs:
    if ph > pos:
        chunks.append(('skip', ph - pos, None))
    chunks.append(('raw', cnt, lb))
    pos = ph + cnt
if ublocks > pos:
    chunks.append(('skip', ublocks - pos, None))
with open(out, 'wb') as o:
    o.write(struct.pack('<IHHHHIIII', 0xED26FF3A, 1, 0, 28, 12, BS, ublocks, len(chunks), 0))
    data = 0
    for kind, cnt, lb in chunks:
        if kind == 'skip':
            o.write(struct.pack('<HHII', 0xCAC3, 0, cnt, 12))
        else:
            o.write(struct.pack('<HHII', 0xCAC1, 0, cnt, 12 + cnt * BS))
            cont.seek(lb * BS)
            left = cnt * BS
            while left:
                b = cont.read(min(left, 64 << 20)); o.write(b); left -= len(b)
            data += cnt * BS
print(f'{out}: {len(runs)} runs, {data >> 20} MiB of data into {len(ext)} file extents; userdata {ublocks} blocks')
