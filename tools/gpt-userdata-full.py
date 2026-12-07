#!/usr/bin/env python3
"""Give userdata all of LUN0's tail again, keeping 64 MiB free at the end (hotdogg, 2026-12-07).

  gpt-userdata-full.py HEAD.bin TAIL.bin OUTPREFIX

The iOS and macOS roots move into files on userdata (tools/sweet-rootfile), so the ios27 and macos entries
(written by tools/gpt-split-userdata.py on 2026-11-28) are removed and userdata (start, type, GUIDs and
attributes kept) runs to 64 MiB before the end of the usable area. Those last 64 MiB have no entry:
  last usable - 16383 .. last usable - 1024   60 MiB, the kernel's persistent boot log
  last usable - 1023  .. last usable          4 MiB, the shim's boot-menu block (as before)
HEAD.bin: LUN0 LBA 0-5 (protective MBR, header, entries); TAIL.bin: the last 5 LBAs (backup entries + backup
header). 4 KiB sectors. Writes OUTPREFIX-head.bin / OUTPREFIX-tail.bin (same sizes). Nothing is written to the phone.
"""
import struct, sys, zlib

SS = 4096
HDR = '<8sIIIIQQQQ16sQIII'
RESERVE = 64 * (1 << 20) // SS      # 16384 sectors
MENU = 1024


def parse_hdr(blk):
    f = list(struct.unpack_from(HDR, blk, 0))
    assert f[0] == b'EFI PART', 'no GPT header'
    return f


def pack_hdr(f, entries):
    f = list(f)
    f[13] = zlib.crc32(entries) & 0xffffffff
    f[3] = 0
    raw = struct.pack(HDR, *f)
    f[3] = zlib.crc32(raw[:f[2]]) & 0xffffffff
    return struct.pack(HDR, *f)


head, tail, out = sys.argv[1], sys.argv[2], sys.argv[3]
H = bytearray(open(head, 'rb').read())
T = bytearray(open(tail, 'rb').read())
assert len(H) == 6 * SS and len(T) == 5 * SS, 'HEAD must be 6 sectors, TAIL 5'
ph = parse_hdr(H[SS:2 * SS])
assert zlib.crc32(bytes(H[SS:SS + 16]) + b'\0' * 4 + bytes(H[SS + 20:SS + ph[2]])) & 0xffffffff == ph[3], \
    'primary header CRC mismatch'
n, esz, first, last, cur, bak, ent = ph[11], ph[12], ph[7], ph[8], ph[5], ph[6], ph[10]
assert cur == 1 and ent == 2 and esz == 128 and n * esz <= 4 * SS
E = bytearray(H[2 * SS:2 * SS + n * esz])
assert zlib.crc32(bytes(E)) & 0xffffffff == ph[13], 'primary entries CRC mismatch'
bh = parse_hdr(T[4 * SS:5 * SS])
assert bh[5] == bak and bh[10] == bak - 4, 'backup header not where the primary says'
assert bytes(T[:n * esz]) == bytes(E), 'backup entries differ from the primary'

rows = {}
for i in range(n):
    e = E[i * esz:(i + 1) * esz]
    t, u, s, en, attr = struct.unpack_from('<16s16sQQQ', e, 0)
    if t == bytes(16):
        continue
    name = e[56:128].decode('utf-16le').rstrip('\0')
    assert name not in rows, f'duplicate entry {name}'
    rows[name] = (i, s, en)
for want in ('userdata', 'ios27', 'macos'):
    assert want in rows, f'{want} entry missing: this is not the 2026-11-28 layout'
ui, us, ue = rows['userdata']
_, is_, ie = rows['ios27']
_, ms, me = rows['macos']
assert ue + 1 == is_ and ie + 1 == ms, 'userdata, ios27, macos are not back to back'
assert me == last - MENU, f'macos does not end at the menu block ({me} vs {last - MENU})'
others = [r for k, r in rows.items() if k not in ('userdata', 'ios27', 'macos')]
assert all(r[2] < us for r in others), 'another partition lies after userdata'

new_ue = last - RESERVE
mib = (1 << 20) // SS
new_ue = (new_ue + 1) // mib * mib - 1          # userdata ends on a 1 MiB boundary
assert new_ue > ue
struct.pack_into('<Q', E, ui * esz + 40, new_ue)
for k in ('ios27', 'macos'):
    i = rows[k][0]
    E[i * esz:(i + 1) * esz] = bytes(esz)
E = bytes(E)

NH = bytearray(H)
NH[2 * SS:2 * SS + len(E)] = E
NH[SS:SS + 92] = pack_hdr(ph, E)
NT = bytearray(T)
NT[:len(E)] = E
NT[4 * SS:4 * SS + 92] = pack_hdr(bh, E)
open(out + '-head.bin', 'wb').write(NH)
open(out + '-tail.bin', 'wb').write(NT)

g = lambda a, b: f'{(b - a + 1) * SS / (1 << 30):8.3f} GiB'
print(f'userdata  {us}-{ue} {g(us, ue)}  ->  {us}-{new_ue} {g(us, new_ue)}  (entry {ui}, start/type/GUIDs kept)')
print(f'ios27     {is_}-{ie} {g(is_, ie)}  ->  removed (entry {rows["ios27"][0]})')
print(f'macos     {ms}-{me} {g(ms, me)}  ->  removed (entry {rows["macos"][0]})')
print(f'free, no entry: {new_ue + 1}-{last} ({(last - new_ue) * SS >> 20} MiB): boot log {new_ue + 1}-{last - MENU}, '
      f'boot menu {last - MENU + 1}-{last}')
print(f'entries in use: {len(rows)} -> {len(rows) - 2} of {n}')
print(f'{out}-head.bin: write at LUN0 LBA 0 (6 sectors); {out}-tail.bin: write at LBA {bak - 4} (5 sectors)')
