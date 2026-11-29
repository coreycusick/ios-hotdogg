#!/usr/bin/env python3
"""Split LUN0's userdata into userdata + ios27 + macos (hotdogg, 2026-11-28), as on guacamole (docs/dualboot.md).

  gpt-split-userdata.py HEAD.bin TAIL.bin OUTPREFIX [--ios-gib 80] [--macos-gib 80]

HEAD.bin: LUN0 LBA 0-5 as read from the phone (protective MBR, header, entries); TAIL.bin: the last 5 LBAs
(backup entries + backup header). 4 KiB sectors. Writes OUTPREFIX-head.bin / OUTPREFIX-tail.bin (same sizes) and
prints the old and new layout. userdata keeps its start, type and unique GUIDs and becomes the rest; ios27 and macos
get the Linux type GUID, attributes 0 and new unique GUIDs (as guacamole's). Each new partition is the asked size plus
16 MiB (the iOS root's kernel log ring sits in its last 4 MiB + 4 KiB, so an 80 GiB image needs more than 80 GiB),
starts on a 1 MiB boundary, and macos ends before the 4 MiB at the end of the usable area: the shim's boot-menu block
(last usable LBA - 1023 .. last usable LBA), which must stay outside every entry. Nothing is written to the phone.
"""
import struct, sys, uuid, zlib

SS = 4096
LINUX = uuid.UUID('0fc63daf-8483-4772-8e79-3d69d8477de4')
HDR = '<8sIIIIQQQQ16sQIII'


def arg(name, default):
    return float(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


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
n, esz, first, last, cur, bak, ent = ph[11], ph[12], ph[7], ph[8], ph[5], ph[6], ph[10]
assert cur == 1 and ent == 2 and esz == 128 and n * esz <= 4 * SS
E = bytearray(H[2 * SS:2 * SS + n * esz])
assert zlib.crc32(bytes(E)) & 0xffffffff == ph[13], 'primary entries CRC mismatch'
bh = parse_hdr(T[4 * SS:5 * SS])
assert bh[5] == bak and bh[10] == bak - 4, 'backup header not where the primary says'
assert bytes(T[:n * esz]) == bytes(E), 'backup entries differ from the primary'

rows, free = [], []
for i in range(n):
    e = E[i * esz:(i + 1) * esz]
    t, u, s, en, attr = struct.unpack_from('<16s16sQQQ', e, 0)
    name = e[56:128].decode('utf-16le').rstrip('\0')
    if t == bytes(16):
        free.append(i)
        continue
    rows.append((i, name, s, en))
names = {r[1]: r for r in rows}
assert 'userdata' in names and 'ios27' not in names and 'macos' not in names
ui, _, us, ue = names['userdata']
assert ue == last, 'userdata does not run to the end of the usable area'
assert max(r[3] for r in rows) == ue
assert len(free) >= 2

MIB = (1 << 20) // SS
menu_first = last - 1023                      # shim boot-menu block, no entry
size = lambda gib: int(gib * (1 << 30)) // SS + 16 * MIB
ios_n, mac_n = size(arg('--ios-gib', 80)), size(arg('--macos-gib', 80))
mac_s = (menu_first - mac_n) // MIB * MIB
mac_e = menu_first - 1
ios_s = (mac_s - ios_n) // MIB * MIB
ios_e = mac_s - 1
new_ue = ios_s - 1
assert new_ue > us + 8 * (1 << 30) // SS, 'userdata would be under 8 GiB'


def entry(name, s, e):
    b = bytearray(esz)
    struct.pack_into('<16s16sQQQ', b, 0, LINUX.bytes_le, uuid.uuid4().bytes_le, s, e, 0)
    b[56:56 + 2 * len(name)] = name.encode('utf-16le')
    return b


struct.pack_into('<Q', E, ui * esz + 40, new_ue)
E[free[0] * esz:(free[0] + 1) * esz] = entry('ios27', ios_s, ios_e)
E[free[1] * esz:(free[1] + 1) * esz] = entry('macos', mac_s, mac_e)
E = bytes(E)

NH = bytearray(H)
NH[2 * SS:2 * SS + len(E)] = E
NH[SS:SS + 92] = pack_hdr(ph, E)
NT = bytearray(T)
NT[:len(E)] = E
NT[4 * SS:4 * SS + 92] = pack_hdr(bh, E)
open(out + '-head.bin', 'wb').write(NH)
open(out + '-tail.bin', 'wb').write(NT)

g = lambda a, b: f'{(b - a + 1) * SS / (1 << 30):9.3f} GiB'
print(f'userdata  {us:>9}-{ue:<9} {g(us, ue)}  ->  {us:>9}-{new_ue:<9} {g(us, new_ue)}  (entry {ui}, start and GUIDs kept)')
print(f'ios27     {"":19} {"":13}      {ios_s:>9}-{ios_e:<9} {g(ios_s, ios_e)}  (entry {free[0]})')
print(f'macos     {"":19} {"":13}      {mac_s:>9}-{mac_e:<9} {g(mac_s, mac_e)}  (entry {free[1]})')
print(f'menu block (no entry)                         {menu_first:>9}-{last:<9} {g(menu_first, last)}')
print(f'entries in use: {len(rows)} -> {len(rows) + 2} of {n}')
print(f'{out}-head.bin: write at LUN0 LBA 0 (6 sectors); {out}-tail.bin: write at LBA {bak - 4} (5 sectors)')
