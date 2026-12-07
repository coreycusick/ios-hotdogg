#!/usr/bin/env python3
"""Build a sparse, legacy MH_EXECUTE APFS prelink for the SWEET probe.

This tool deliberately keeps XNU's executable type unchanged. It writes the
APFS/corecrypto flat Mach-O executables into free pages inside __PRELINK_TEXT,
maps their populated runtime pages at the uniformly slid kernelcache VAs, and
emits the legacy _PrelinkInfoDictionary consumed by OSKext.
"""
import argparse
import csv
import json
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
from collections import defaultdict

PAGE = 0x4000
SLIDE = 0x1370000
# Offset of kmod_info_t::address in the arm64 kernel ABI used by this tree.
# OSKext reads this field in kext_get_vm_map() before it walks the kext Mach-O.
KMOD_ADDRESS_OFFSET = 0x9c
KMOD_INFO_VERSION_OFFSET = 0x08
KMOD_VERSION_OFFSET = 0x50
KMOD_SIZE_OFFSET = 0xa4
KMOD_HDR_SIZE_OFFSET = 0xac
KMOD_START_OFFSET = 0xb4
KMOD_STOP_OFFSET = 0xbc
KMOD_INFO_SIZE = 0xc4
CODE_SECTIONS = {"__TEXT_EXEC", "__TEXT_BOOT_EXEC", "__TEXT"}
RUNTIME_SEGMENTS = {"__TEXT", "__TEXT_EXEC", "__DATA", "__DATA_CONST"}
CODELESS = 0x7FFFFFFFFFFFFFFF
# Unpaired read-only data chained from the 24B119 cache is deliberately
# pointed above VM_MAX_KERNEL_ADDRESS. For this SWEET arm64 large-memory
# configuration, XNU maps VM through 0xfffffffbffffffff; 0xfffffffc00000000
# is the first 16-KiB page beyond that range and is not part of any payload
# segment. A use produces a visible data abort rather than aliasing the wrong
# 12377 object.
CHAINED_DATA_GUARD_BASE = 0xFFFF_FFFC_0000_0000


def read_macho(path):
    b = bytearray(open(path, "rb").read())
    if struct.unpack_from("<I", b)[0] != 0xfeedfacf:
        raise ValueError(f"not arm64 Mach-O: {path}")
    _, cpu, subtype, ftype, ncmds, sizeofcmds, flags, reserved = struct.unpack_from("<8I", b)
    commands, segs, symtab = [], [], None
    off = 32
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", b, off)
        c = dict(cmd=cmd, cmdsize=cmdsize, off=off)
        if cmd == 0x19:
            name = b[off+8:off+24].split(b"\0", 1)[0].decode()
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from("<4Q", b, off+24)
            maxprot, initprot, nsects, sf = struct.unpack_from("<4I", b, off+56)
            sections = []
            so = off + 72
            for i in range(nsects):
                sect = b[so:so+16].split(b"\0",1)[0].decode()
                segname = b[so+16:so+32].split(b"\0",1)[0].decode()
                addr, size = struct.unpack_from("<QQ", b, so+32)
                file_offset = struct.unpack_from("<I", b, so+48)[0]
                sections.append(dict(name=sect, segname=segname, addr=addr, size=size, offset=file_offset, so=so))
                so += 80
            s = dict(name=name, vmaddr=vmaddr, vmsize=vmsize, fileoff=fileoff,
                     filesize=filesize, maxprot=maxprot, initprot=initprot,
                     nsects=nsects, cmd_off=off, sections=sections)
            c["segment"] = s
            segs.append(s)
        elif cmd == 0x2:
            symoff, nsyms, stroff, strsize = struct.unpack_from("<4I", b, off+8)
            symtab = (symoff, nsyms, stroff, strsize)
        commands.append(c)
        off += cmdsize
    return b, dict(cpu=cpu, subtype=subtype, filetype=ftype, flags=flags,
                   ncmds=ncmds, sizeofcmds=sizeofcmds, commands=commands,
                   segs=segs, symtab=symtab)


def parse_target_prelink(kernelcache):
    b, m = read_macho(kernelcache)
    info = None
    for s in m["segs"]:
        if s["name"] != "__PRELINK_INFO":
            continue
        for sec in s["sections"]:
            if sec["name"] == "__info":
                data = bytes(b[sec["offset"]:sec["offset"]+sec["size"]])
                end = data.find(b"</plist>")
                if end < 0:
                    raise ValueError("target __PRELINK_INFO has no closing plist")
                info = plistlib.loads(data[:end+8])
                break
    if not info:
        raise ValueError("could not parse target kernelcache __PRELINK_INFO")
    entries = info.get("_PrelinkInfoDictionary")
    if not isinstance(entries, list):
        raise ValueError("target prelink plist has no _PrelinkInfoDictionary")
    return entries


def parse_target_sections(kernelcache):
    b, m = read_macho(kernelcache)
    entries = {}
    for c in m["commands"]:
        if c["cmd"] != 0x80000035:
            continue
        o = c["off"]
        vmaddr, fileoff = struct.unpack_from("<QQ", b, o+8)
        str_off = struct.unpack_from("<I", b, o+24)[0]
        name = b[o+str_off:o+c["cmdsize"]].split(b"\0",1)[0].decode()
        entries[name] = dict(vmaddr=vmaddr,fileoff=fileoff)
    return b, m, entries


def collect_module_chains(kernelcache, module_paths):
    """Return all target-kernelcache chain fixups whose site is in APFS/corecrypto."""
    kb, root, entries = parse_target_sections(kernelcache)
    children = {}
    for ident, path in module_paths.items():
        info = entries["com.apple.filesystems.apfs" if ident == "apfs" else "com.apple.kec.corecrypto"]
        sections=[]
        for cmd,o,n in read_child_commands(kb,info["fileoff"]):
            if cmd != 0x19: continue
            segname=kb[o+8:o+24].split(b"\0",1)[0].decode()
            nsects=struct.unpack_from("<I",kb,o+64)[0]
            so=o+72
            for _ in range(nsects):
                sect=kb[so:so+16].split(b"\0",1)[0].decode()
                seg=kb[so+16:so+32].split(b"\0",1)[0].decode()
                addr,size=struct.unpack_from("<QQ",kb,so+32)
                if size: sections.append((addr,addr+size,seg,sect))
                so+=80
        children[ident]=dict(info=info,sections=sections,macho=read_macho(path)[1])

    fixups=None
    for c in root["commands"]:
        if c["cmd"]==0x80000034:
            fixups=struct.unpack_from("<II",kb,c["off"]+8)
    if not fixups: raise ValueError("target kernelcache lacks chained fixups")
    dataoff,_=fixups
    _,starts_off,_,_,imports_count,_,_=struct.unpack_from("<7I",kb,dataoff)
    if imports_count: raise ValueError("kernelcache root has chained binds; expected rebase-only chains")
    starts=dataoff+starts_off
    segcount,=struct.unpack_from("<I",kb,starts)
    if segcount!=len(root["segs"]): raise ValueError("fixup segment count mismatch")
    image_base=root["segs"][0]["vmaddr"]
    result={"apfs":[],"corecrypto":[]}
    targets=set()
    def visit(segment,page,start):
        loc=segment["fileoff"]+page*page_size+start
        while True:
            raw,=struct.unpack_from("<Q",kb,loc)
            target=image_base+(raw&((1<<30)-1)); nxt=(raw>>51)&0xfff
            site=segment["vmaddr"]+(loc-segment["fileoff"])
            owner=None
            for ident,c in children.items():
                if any(lo<=site<hi for lo,hi,_,_ in c["sections"]): owner=ident; break
            if owner:
                child_m=children[owner]["macho"]
                local=None
                for s in child_m["segs"]:
                    if s["vmaddr"]<=site<s["vmaddr"]+s["vmsize"]:
                        pos=s["fileoff"]+(site-s["vmaddr"])
                        if pos+8<=os.path.getsize(module_paths[owner]): local=pos
                        break
                if local is None:
                    raise ValueError(f"chain site {site:#x} has no file-backed location in {owner}")
                result[owner].append(dict(site=site,target=target,fileoff=local,raw=raw))
                targets.add(target)
            if not nxt: break
            loc+=nxt*4
    for si,segment in enumerate(root["segs"]):
        info_off,=struct.unpack_from("<I",kb,starts+4+4*si)
        if not info_off:continue
        base=starts+info_off
        size,page_size,pfmt,seg_off,max_valid,page_count=struct.unpack_from("<IHHQIH",kb,base)
        if pfmt!=8: raise ValueError(f"{segment['name']} chained pointer format {pfmt}, expected 8")
        page_starts=struct.unpack_from(f"<{page_count}H",kb,base+22)
        overflow=base+22+2*page_count
        for pg,st in enumerate(page_starts):
            if st==0xffff:continue
            if st&0x8000:
                idx=st&0x7fff
                while True:
                    val,=struct.unpack_from("<H",kb,overflow+2*idx)
                    visit(segment,pg,val&0x7fff)
                    idx+=1
                    if val&0x8000:break
            else:visit(segment,pg,st)
    return result, sorted(targets), root["segs"], children


def read_child_commands(buf, at):
    h=struct.unpack_from("<8I",buf,at);o=at+32
    for _ in range(h[4]):
        cmd,size=struct.unpack_from("<II",buf,o);yield cmd,o,size;o+=size


def kernel_symbol_names(research):
    p=os.path.join(research,"24B119__iPhone15,2/symbolicated/kernelcache.release.iPhone15,2.symbols.json")
    with open(p) as f:return {int(k):v for k,v in json.load(f).items()}


def verified_target_names(research):
    """Name anchors established against this 12377 source tree (not addresses)."""
    out = {}
    # The first file is the direct 24B119-to-12377 map; the second adds KDK
    # data anchors for stripped globals that have no iOS symbol-map name.
    for filename in ("kernel-match.json", "kernel-match-kdk-26B123.json"):
        p = os.path.join(research, filename)
        with open(p) as f:
            match = json.load(f)
        groups = ("functions", "data") if filename == "kernel-match.json" else ("data",)
        for group in groups:
            for target, row in match.get(group, {}).items():
                if isinstance(row, dict) and row.get("name"):
                    key = int(target, 0)
                    # Direct 24B119-to-12377 pairs take precedence over the
                    # broader KDK candidate map, which can contain conflicts.
                    out.setdefault(key, row["name"])
    # 2026-12-07: kernel functions identified by disassembly against this 12377 build (corecrypto gaps
    # that otherwise went to panic trampolines). These override the broader candidate maps.
    p = os.path.join(research, "code-bindings-verified-2026-12-07.tsv")
    if os.path.exists(p):
        with open(p, newline="") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                out[int(r["target_va"], 16)] = r["provider_symbol"]
    return out


def root_owner(target, segments):
    # Prefer more specific mapped regions where the kernelcache segment ranges overlap.
    matches=[s for s in segments if s["vmaddr"]<=target<s["vmaddr"]+s["vmsize"]]
    if not matches:return None
    return min(matches,key=lambda s:s["vmsize"])["name"]


def nm_symbols(kernel):
    text = subprocess.check_output(["nm", "-nm", kernel], text=True, errors="replace")
    rows = []
    for line in text.splitlines():
        m = re.match(r"^([0-9a-fA-F]+) \(([^)]*)\) .*? ([^ ]+)$", line)
        if m:
            addr = int(m.group(1), 16)
            raw = m.group(3)
            rows.append((addr, raw))
    names = {}
    for addr, raw in rows:
        names[raw] = addr
        names[raw.lstrip("_")] = addr
    demangled = subprocess.check_output(["c++filt"], input="\n".join(n for _, n in rows)+"\n",
                                        text=True, errors="replace").splitlines()
    for (addr, raw), dem in zip(rows, demangled):
        names[dem] = addr
    return names


def resolve_name(name, symbols):
    if not name:
        return None
    for candidate in (name, name.lstrip("_")):
        if candidate in symbols:
            return symbols[candidate]
    return None


def load_tables(research):
    rows, kdk_rows = {}, {}
    for fname in ("apfs-got-coverage.tsv", "corecrypto-got-coverage.tsv"):
        component = "apfs" if fname.startswith("apfs") else "corecrypto"
        with open(os.path.join(research, fname), newline="") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                rows[(component, r["got_section"], int(r["index"]))] = r
        kdk_name = fname.replace("-got-coverage.tsv", "-kdk-got-coverage.tsv")
        with open(os.path.join(research, kdk_name), newline="") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                kdk_rows[(component, r["got_section"], int(r["index"]))] = r
    pairs = {}
    with open(os.path.join(research, "kdk-import-pairing.tsv"), newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            component = r["kext"]
            pairs[(component, r["got_section"], int(r["index"]))] = r
    manual = {}
    with open(os.path.join(research, "manual-bindings-verified-2026-12-06.tsv"), newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            manual[(r["image"], r["got_section"], int(r["index"]))] = r
    return rows, pairs, manual, kdk_rows


DATA_SYMBOLS = {
    # 2026-12-07: four entries corrected to X::metaClass: in 24B119 each slot holds a pointer to X::gMetaClass
    # (APFS loads it for OSDynamicCast); the vtable binding made IOMedia casts fail (NULL deref in APFS probe).
    # The remaining data-only bindings verified against 24B119 class metadata,
    # the KDK anchors, and the 12377 provider symbol table.
    "0xfffffff007c3b8c8": "__ZN15IORegistryEntry9metaClassE",
    "0xfffffff007c3e638": "__ZTV12IOUserClient",
    "0xfffffff007c6d230": "__ZTV9IOService",
    "0xfffffff007c6d788": "__ZN12OSDictionary9metaClassE",
    "0xfffffff007c6d790": "__ZN9OSBoolean9metaClassE",
    "0xfffffff007c6d798": "__ZN8OSNumber9metaClassE",
    "0xfffffff007c6d7a8": "__ZN9IOService9metaClassE",
    "0xfffffff007c6d7b0": "__ZN8OSString9metaClassE",
    "0xfffffff007c6d7b8": "_kOSBooleanFalse",
    "0xfffffff007c6d7c0": "__ZN6OSData9metaClassE",
    "0xfffffff007c6e5f0": "_kOSBooleanTrue",
    # Verified name-anchor pairing in data-targets-2026-12-06.md: APFS
    # __got[41] sits immediately before the exact _vnop_read_desc anchor.
    "0xfffffff00ad65bb0": "_rsr_check_vnode",
    # Adjacent VOP descriptor anchor in the verified KDK data map: the
    # imported slot immediately follows _vnop_offtoblk_desc by one descriptor.
    "0xfffffff00aced768": "_vnop_blockmap_desc",
    "0xfffffff007cedb38": "__ZN10IOWatchdog9metaClassE",
    "0xfffffff007d63118": "__ZN22AppleEffaceableStorage9metaClassE",
    "0xfffffff007f57dc8": "__ZN16CoreAnalyticsHub9metaClassE",
    "0xfffffff008064988": "__ZN7IOMedia9metaClassE",
    # The APFS __got[22] slot and chained references resolve to the IOMedia
    # vtable group start at +0x10 from the class metadata address noted in
    # the earlier triage table. Bind to the same provider vtable symbol.
    "0xfffffff008064998": "__ZTV7IOMedia",
    "0xfffffff008065040": "__ZTV16IOMediaBSDClient",
    "0xfffffff008065660": "__ZTV17IOPartitionScheme",
    "0xfffffff008065cc8": "__ZTV9IOStorage",
}


def make_binding_plan(research, symbols):
    rows, pairs, manual, kdk_rows = load_tables(research)
    target_names = verified_target_names(research)
    verified = {}
    vp = os.path.join(research, "code-bindings-verified-2026-12-07.tsv")
    if os.path.exists(vp):
        with open(vp, newline="") as f:
            for vr in csv.DictReader(f, delimiter="\t"):
                verified[int(vr["target_va"], 16)] = vr["provider_symbol"]
    plan, tramp = {}, set()
    for key, r in rows.items():
        comp, section, idx = key
        orig = int(r["target_va"], 16)
        owner = r["owner"]
        ownseg = r["owner_segment"]
        pair = pairs.get(key, {})
        kdk_row = kdk_rows.get(key, {})
        accepted = pair.get("accepted_name", "") or kdk_row.get("kdk_name", "")
        # 2026-12-07: a disassembly-verified binding (code-bindings-verified TSV) wins over the KDK/macOS
        # name pairing; the pairing bound [433] vflush as _sleep and umount slept forever.
        mapped_name = resolve_name(verified.get(orig, ""), symbols)
        if mapped_name is None:
            mapped_name = resolve_name(accepted, symbols)
        if mapped_name is None:
            mapped_name = resolve_name(r.get("name", ""), symbols)
        if mapped_name is None:
            mapped_name = resolve_name(target_names.get(orig, ""), symbols)
        if owner == "com.apple.kec.corecrypto" and comp == "apfs":
            dest = orig + SLIDE
        elif owner == "com.apple.kernel":
            # A named KDK/macOS anchor takes precedence over stale addresses;
            # otherwise use the exact address pair from the checked coverage.
            if mapped_name is not None:
                dest = mapped_name
            elif r.get("native_pair"):
                dest = int(r["native_pair"], 16)
            elif ownseg in CODE_SECTIONS:
                dest = None
                tramp.add(orig)
            else:
                manual_row = manual.get((comp, section, idx))
                provider = manual_row.get("provider_address") if manual_row else None
                manual_name = manual_row.get("provider_symbol") if manual_row else None
                # A recorded address can move when this kernel is relinked.
                # Resolve verified symbol names against this exact provider
                # build first; retain the address only as a final fallback.
                dest = resolve_name(manual_name, symbols) if manual_name else None
                if dest is None:
                    dest = int(provider, 16) if provider else None
                if dest is None:
                    sname = DATA_SYMBOLS.get(hex(orig))
                    dest = resolve_name(sname, symbols) if sname else None
                if dest is None and mapped_name is not None:
                    dest = mapped_name
                if dest is None:
                    raise ValueError(f"unbound kernel data GOT target {hex(orig)} {comp}:{section}[{idx}]")
        elif ownseg in CODE_SECTIONS and mapped_name is not None:
            # 2026-12-07: a dependency function (IOStorageFamily built into this kernel) identified in
            # code-bindings-verified-2026-12-07.tsv binds to the 12377 symbol.
            dest = mapped_name
        elif ownseg in CODE_SECTIONS:
            # Hardware/dependency calls intentionally fail loudly until a
            # matching built-in provider is implemented.
            dest = None
            tramp.add(orig)
        else:
            # The dependency-owned data addresses are class vtable groups or
            # metaClass objects and bind to the built-in stand-in identities.
            sname = DATA_SYMBOLS.get(hex(orig))
            dest = resolve_name(sname, symbols) if sname else mapped_name
            if dest is None:
                raise ValueError(f"unbound dependency data GOT target {hex(orig)} {comp}:{section}[{idx}]")
        if dest is not None:
            old = plan.get((comp, section, idx))
            if old is not None and old != dest:
                raise ValueError(f"conflicting binding {comp}:{section}[{idx}]")
            plan[(comp, section, idx)] = dest
    return plan, sorted(tramp)


def emit_stubs(path, targets):
    lines = ["/* Generated by tools/apfs-prelink.py; do not edit. */",
             "#include <stdint.h>",
             "extern \"C\" __attribute__((noreturn)) void sweet_apfs_unmapped_import_panic(uint64_t, uint64_t);",
             "#define SWEET_APFS_STUB(T) extern \"C\" __attribute__((used,noinline,noreturn)) void sweet_apfs_trap_##T(void) { sweet_apfs_unmapped_import_panic(0x##T##ULL, (uint64_t)__builtin_return_address(0)); }",
             "#if !XNU_TARGET_OS_OSX && defined(ARM64_BOARD_CONFIG_SWEET)"]
    names = []
    for t in targets:
        n = f"{t:016x}"
        names.append(n)
        lines.append(f"SWEET_APFS_STUB({n})")
    # Retain every thunk against the kernel's dead-strip pass.
    lines.append("__attribute__((used)) static void *volatile sweet_apfs_trap_retain[] = {")
    lines.extend(f"    (void *)&sweet_apfs_trap_{n}," for n in names)
    lines += ["};", "#endif", ""]
    open(path, "w").write("\n".join(lines))


def get_sections(buf, m):
    out = {}
    for seg in m["segs"]:
        for sec in seg["sections"]:
            out[(seg["name"], sec["name"])] = (seg, sec)
    return out


def lower_module(src, dst, lower_script):
    shutil.copyfile(src, dst)
    result = subprocess.run([sys.executable, lower_script, dst], text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    print(result.stdout.strip())


def relocate_macho(path, slide, got_rows, pairs, manual, symbols, target_symbols, comp):
    b, m = read_macho(path)
    if m["filetype"] != 0xB:
        raise ValueError(f"{path} is not MH_KEXT_BUNDLE")
    sections = get_sections(b, m)
    # Slide all segment and section VMAs. File offsets remain bundle-relative.
    for seg in m["segs"]:
        struct.pack_into("<Q", b, seg["cmd_off"] + 24, seg["vmaddr"] + slide)
        seg["vmaddr"] += slide
        for sec in seg["sections"]:
            struct.pack_into("<Q", b, sec["so"] + 32, sec["addr"] + slide)
            sec["addr"] += slide
    # Symbols are consumed by the legacy linker/debug path; keep their values
    # consistent with the uniformly slid segment VMAs.
    if m["symtab"]:
        symoff, nsyms, stroff, strsize = m["symtab"]
        for i in range(nsyms):
            noff = symoff + i * 16
            n_type = b[noff + 4]
            n_value = struct.unpack_from("<Q", b, noff + 8)[0]
            n_kind = n_type & 0x0e
            if not (n_type & 0xe0) and n_kind not in (0, 2) and n_value:
                struct.pack_into("<Q", b, noff + 8, n_value + slide)
    for (image, got_section, idx), r in got_rows.items():
        if image != comp:
            continue
        sec = sections.get(("__DATA_CONST", got_section))
        if sec is None:
            raise ValueError(f"missing {comp} __DATA_CONST,{got_section}")
        _, s = sec
        dest = target_symbols.get((comp, got_section, idx))
        if dest is None:
            orig = int(r["target_va"], 16)
            # Panic thunk symbol is derived from the immutable target address.
            dest = symbols.get(f"sweet_apfs_trap_{orig:016x}")
            if dest is None:
                raise ValueError(f"no binding or panic thunk for {comp}:{got_section}[{idx}] target={hex(orig)}")
        loc = s["offset"] + idx * 8
        if loc + 8 > len(b):
            raise ValueError("GOT slot outside module file")
        struct.pack_into("<Q", b, loc, dest)
    open(path, "wb").write(b)
    return b, read_macho(path)[1]


def resolve_chain_targets(chains, module_paths, got_rows, plan, symbols, research, root_segments):
    """Resolve every chained rebase to an internal slide, verified binding, or trap."""
    kernel_names=kernel_symbol_names(research)
    target_names=verified_target_names(research)
    got_target_map={}
    for (comp,section,index),r in got_rows.items():
        d=plan.get((comp,section,index))
        if d is not None:
            orig=int(r["target_va"],16)
            prior=got_target_map.get(orig)
            if prior is not None and prior!=d:
                raise ValueError(f"one GOT target has conflicting provider bindings {orig:#x}")
            got_target_map[orig]=d
    modules={}
    for comp,path in module_paths.items():
        _,m=read_macho(path)
        modules[comp]=[s for s in m["segs"] if s["name"] in RUNTIME_SEGMENTS]
    destinations={};traps=set();guarded_data={}
    for _,fixups in chains.items():
        for f in fixups:
            target=f["target"]
            if target in destinations: continue
            own=next((comp for comp,segs in modules.items() if any(s["vmaddr"]<=target<s["vmaddr"]+s["vmsize"] for s in segs)),None)
            if own:
                destinations[target]=target+SLIDE;continue
            if target in got_target_map:
                destinations[target]=got_target_map[target];continue
            mapped=resolve_name(target_names.get(target, ""), symbols)
            if mapped is not None:
                destinations[target]=mapped;continue
            mapped=resolve_name(kernel_names.get(target,""),symbols)
            if mapped is not None:
                destinations[target]=mapped;continue
            region=root_owner(target,root_segments)
            if region in CODE_SECTIONS or region=="__PRELINK_TEXT":
                traps.add(target);continue
            fallback=DATA_SYMBOLS.get(hex(target))
            mapped=resolve_name(fallback,symbols) if fallback else None
            if mapped is not None:
                destinations[target]=mapped;continue
            # Earlier review explicitly approved unmapped guards for any
            # chained data target that remains unnamed after both pairing
            # maps. Give each target its own page so the fault address
            # identifies which unresolved object APFS touched.
            guard = CHAINED_DATA_GUARD_BASE + len(guarded_data) * PAGE
            if guard <= 0xFFFF_FFFB_FFFF_FFFF:
                raise ValueError(f"guard VA {guard:#x} is within XNU's VM range")
            if any(s["vmaddr"] <= guard < s["vmaddr"] + s["vmsize"] for s in root_segments):
                raise ValueError(f"guard VA {guard:#x} overlaps a kernelcache segment")
            guarded_data[target] = guard
            destinations[target] = guard
    for target, guard in sorted(guarded_data.items()):
        print(f"guarded unpaired chained data target {target:#x} -> unmapped {guard:#x}")
    print(f"unpaired chained data guarded: {len(guarded_data)}")
    return destinations, sorted(traps)


def emit_complete_stubs(path, kernel, research, module_paths):
    symbols=nm_symbols(kernel)
    rows,pairs,manual,kdk_rows=load_tables(research)
    root_kc=os.path.join(research,"24B119__iPhone15,2/kernelcache.release.iPhone15,2")
    chains,chain_targets,root_segments,_=collect_module_chains(root_kc,module_paths)
    kernel_names=kernel_symbol_names(research)
    traps=set()
    for key,r in rows.items():
        comp,section,index=key; target=int(r["target_va"],16)
        if r["owner_segment"] not in CODE_SECTIONS:continue
        owner=r["owner"]
        if owner=="com.apple.kec.corecrypto" and comp=="apfs":continue
        pair=pairs.get(key,{})
        name=pair.get("accepted_name","") or r.get("name","")
        if owner=="com.apple.kernel" and resolve_name(name,symbols) is not None:continue
        if owner=="com.apple.kernel" and r.get("native_pair"):continue
        traps.add(target)
    # Non-GOT chained code references (e.g. vtable methods) get the same
    # provider-name check and per-original-target panic treatment.
    module_segments={}
    for comp,p in module_paths.items():
        _,mm=read_macho(p)
        module_segments[comp]=[s for s in mm["segs"] if s["name"] in RUNTIME_SEGMENTS]
    for target in chain_targets:
        internal=any(s["vmaddr"]<=target<s["vmaddr"]+s["vmsize"]
                     for ss in module_segments.values() for s in ss)
        if internal:continue
        region=root_owner(target,root_segments)
        if region not in CODE_SECTIONS and region!="__PRELINK_TEXT":continue
        if resolve_name(kernel_names.get(target,""),symbols) is not None:continue
        traps.add(target)
    emit_stubs(path,sorted(traps))
    print(f"panic targets: {len(traps)}; wrote {path}")


def append_segment_data(buf, m, page_map, module):
    for seg in m["segs"]:
        if seg["name"] not in RUNTIME_SEGMENTS:
            continue
        if seg["vmsize"] == 0:
            continue
        vm = seg["vmaddr"]
        src = bytes(buf[seg["fileoff"]:seg["fileoff"]+seg["filesize"]])
        if len(src) != seg["filesize"]:
            raise ValueError(f"short segment in {module}:{seg['name']}")
        i = 0
        while i < len(src):
            va = vm + i
            pg = va & ~(PAGE-1)
            po = va - pg
            take = min(len(src)-i, PAGE-po)
            target = page_map.setdefault(pg, bytearray(PAGE))
            chunk = src[i:i+take]
            for j, v in enumerate(chunk):
                old = target[po+j]
                if old and v and old != v:
                    raise ValueError(f"overlapping module file bytes at {hex(va+j)} ({module})")
                if v:
                    target[po+j] = v
            i += take
        # 2026-12-07: zero-fill (__bss/__common) past filesize needs real pages too. Without them
        # corecrypto's __DATA tail fell outside __PRELINK_TEXT, __PRELINK_INFO was placed on top of it
        # (and freed after boot), and OSKext::verifySegmentMapping refused the kext.
        pg = (vm + seg["filesize"]) & ~(PAGE-1)
        while pg < vm + seg["vmsize"]:
            page_map.setdefault(pg, bytearray(PAGE))
            pg += PAGE


def allocate_blob(page_map, base, end, data, label):
    occupied = set(page_map)
    need = (len(data)+PAGE-1)&~(PAGE-1)
    start = (base+PAGE-1)&~(PAGE-1)
    while start + need <= end:
        pages = range(start, start+need, PAGE)
        if all(p not in occupied for p in pages):
            for i, p in enumerate(pages):
                page = bytearray(PAGE)
                chunk = data[i*PAGE:(i+1)*PAGE]
                page[:len(chunk)] = chunk
                page_map[p] = page
            return start
        start += PAGE
    raise ValueError(f"no free __PRELINK_TEXT hole for {label} ({need:#x})")


def compact_page_runs(page_map, outdir):
    pages = sorted(page_map)
    runs = []
    for page in pages:
        if not runs or page != runs[-1][-1] + PAGE:
            runs.append([page])
        else:
            runs[-1].append(page)
    manifest = []
    for i, run in enumerate(runs):
        path = os.path.join(outdir, f"prelink-pages-{i:02d}.bin")
        with open(path, "wb") as f:
            for p in run:
                f.write(page_map[p])
        manifest.append(dict(vmaddr=run[0], vmsize=len(run)*PAGE, path=os.path.abspath(path)))
    return manifest


def update_kernel_prelink(kernel_in, kernel_out, prelink_base, prelink_size, info_plist,
                          macho_list_addr, macho_list_size, outdir):
    b, m = read_macho(kernel_in)
    if m["filetype"] != 2:
        raise ValueError("provider kernel must remain MH_EXECUTE")
    pre = next(s for s in m["segs"] if s["name"] == "__PRELINK_TEXT")
    info = next(s for s in m["segs"] if s["name"] == "__PRELINK_INFO")
    # kalloc_type_view_parse otherwise scans PRELINK_TEXT as a contiguous
    # sequence and mistakes the first sparse hole for the end of the kext list.
    # Add the native sparse-header index; its entries are unslid addresses of
    # the raw APFS/corecrypto Mach-O headers in the PRELINK_TEXT overlay.
    extra_section_size = 80  # sizeof(struct section_64)
    old_cmd_size = struct.unpack_from("<I", b, pre["cmd_off"] + 4)[0]
    if old_cmd_size != 72 + 80 or len(pre["sections"]) != 1:
        raise ValueError("unexpected __PRELINK_TEXT load-command placeholder")
    tail_start = pre["cmd_off"] + old_cmd_size
    tail_end = 32 + m["sizeofcmds"]
    first_data = min((sec.get("offset", 0xFFFFFFFF) for seg in m["segs"]
                      for sec in seg["sections"] if sec.get("size", 0) and sec.get("offset", 0)),
                     default=0xFFFFFFFF)
    if tail_end + extra_section_size >= first_data:
        raise ValueError("no Mach-O header padding for sparse __macho_list section")
    tail = bytes(b[tail_start:tail_end])
    b[tail_start:tail_end] = b"\0" * len(tail)
    b[tail_start + extra_section_size:tail_end + extra_section_size] = tail
    struct.pack_into("<I", b, 20, m["sizeofcmds"] + extra_section_size)
    m["sizeofcmds"] += extra_section_size
    struct.pack_into("<I", b, pre["cmd_off"] + 4, old_cmd_size + extra_section_size)
    struct.pack_into("<I", b, pre["cmd_off"] + 64, 2)
    for seg in m["segs"]:
        if seg["cmd_off"] > pre["cmd_off"]:
            seg["cmd_off"] += extra_section_size
            for sec in seg["sections"]:
                sec["so"] += extra_section_size
    psec = pre["sections"][0]
    list_off = pre["cmd_off"] + 72 + 80
    sectname = b"__macho_list".ljust(16, b"\0")
    segname = b"__PRELINK_TEXT".ljust(16, b"\0")
    struct.pack_into("<16s16sQQIIIIIIII", b, list_off,
                     sectname, segname, macho_list_addr, macho_list_size,
                     0, 3, 0, 0, 0, 0, 0, 0)

    # Populate the native placeholders with the sparse overlay and plist.
    struct.pack_into("<4Q", b, pre["cmd_off"] + 24, prelink_base, prelink_size, 0, 0)
    struct.pack_into("<QQI", b, psec["so"] + 32, prelink_base, prelink_size, 0)
    info_off = (len(b) + PAGE - 1) & ~(PAGE-1)
    b.extend(b"\0" * (info_off-len(b)))
    b.extend(info_plist)
    info_size = (len(info_plist) + PAGE - 1) & ~(PAGE-1)
    # Native empty placeholders overlap __LINKINFO in VM. Put the populated
    # legacy plist after PRELINK_TEXT, then put LINKEDIT after the plist while
    # retaining LINKEDIT's original file offsets and bytes.
    info_vmaddr = (prelink_base + prelink_size + PAGE - 1) & ~(PAGE-1)
    struct.pack_into("<4Q", b, info["cmd_off"] + 24, info_vmaddr, info_size, info_off, len(info_plist))
    struct.pack_into("<I", b, info["cmd_off"] + 64, 1)
    isec = info["sections"][0]
    struct.pack_into("<QQI", b, isec["so"] + 32, info_vmaddr, len(info_plist), info_off)
    link = next(s for s in m["segs"] if s["name"] == "__LINKEDIT")
    link_vmaddr = (info_vmaddr + info_size + PAGE - 1) & ~(PAGE-1)
    struct.pack_into("<Q", b, link["cmd_off"] + 24, link_vmaddr)
    open(kernel_out, "wb").write(b)


def build_prelink(args):
    os.makedirs(args.outdir, exist_ok=True)
    symbols = nm_symbols(args.symbols or args.kernel)
    if args.emit_stubs:
        paths={"apfs":os.path.join(args.research,"extracted/com.apple.filesystems.apfs"),
               "corecrypto":os.path.join(args.research,"extracted/com.apple.kec.corecrypto")}
        emit_complete_stubs(args.emit_stubs,args.symbols or args.kernel,args.research,paths)
        return
    plan, tramp = make_binding_plan(args.research, symbols)

    # Ensure the final kernel contains the generated thunk symbols and stand-ins.
    missing_tramps = [t for t in tramp if f"sweet_apfs_trap_{t:016x}" not in symbols]
    if missing_tramps:
        raise ValueError(f"provider missing {len(missing_tramps)} panic thunks; first={hex(missing_tramps[0])}")

    apfs_src = os.path.join(args.research, "extracted/com.apple.filesystems.apfs")
    cc_src = os.path.join(args.research, "extracted/com.apple.kec.corecrypto")
    module_sources={"apfs":apfs_src,"corecrypto":cc_src}
    lower_script = args.lower_script
    apfs_path = os.path.join(args.outdir, "apfs.lowered.macho")
    cc_path = os.path.join(args.outdir, "corecrypto.lowered.macho")
    lower_module(apfs_src, apfs_path, lower_script)
    lower_module(cc_src, cc_path, lower_script)

    # Got rows are keyed by index; construct the current provider-name view,
    # including the generated target-specific panic thunks.
    symbol_addrs = dict(symbols)
    rows, pairs, manual, kdk_rows = load_tables(args.research)
    for target in tramp:
        sym = f"sweet_apfs_trap_{target:016x}"
        if sym in symbol_addrs:
            continue

    chains,all_chain_targets,root_segments,_=collect_module_chains(args.kernelcache,module_sources)
    chain_destinations,chain_tramps=resolve_chain_targets(chains,module_sources,rows,plan,symbol_addrs,args.research,root_segments)
    missing_chain_tramps=[t for t in chain_tramps if f"sweet_apfs_trap_{t:016x}" not in symbol_addrs]
    if missing_chain_tramps:
        raise ValueError(f"provider missing {len(missing_chain_tramps)} chained-target panic thunks; first={hex(missing_chain_tramps[0])}")
    page_map = {}
    module_meta = []
    for comp, path, bundleid in (("apfs", apfs_path, "com.apple.filesystems.apfs"),
                                 ("corecrypto", cc_path, "com.apple.kec.corecrypto")):
        b, m = read_macho(path)
        b,m=read_macho(path)
        # All root chains, including non-GOT initializers/vtable pointers, are
        # applied before the direct GOT table pass.
        for f in chains[comp]:
            dest=chain_destinations.get(f["target"])
            if dest is None:
                dest=symbol_addrs.get(f"sweet_apfs_trap_{f['target']:016x}")
            if dest is None:
                raise ValueError(f"no final target for chain {comp} site {f['site']:#x}")
            struct.pack_into("<Q",b,f["fileoff"],dest)
        open(path,"wb").write(b)
        b,m=relocate_macho(path,SLIDE,rows,pairs,manual,symbol_addrs,plan,comp)
        if comp == "corecrypto":
            # 2026-12-07: corecrypto_kext_start reads boot-arg fips_mode (default 0) for fipspost_post();
            # bit 2 (4) skips the POST, whose integrity HMAC cannot match the lowered/rebound code
            # ("FIPS Kernel POST Failed (-2074)"). Make the no-boot-arg default 4 instead of 0:
            #   cbz w0,+0xc; ldr w0,[sp,#84]; b +8; str wzr,[sp,#84]  ->  ...; mov w0,#4
            pat = struct.pack("<4I", 0x34000060, 0xb94057e0, 0x14000002, 0xb90057ff)
            hits = [i for i in range(0, len(b) - 15, 4) if b[i:i+16] == pat]
            if len(hits) != 1:
                raise ValueError(f"corecrypto fips_mode default pattern found {len(hits)} times")
            struct.pack_into("<I", b, hits[0] + 12, 0x52800080)
            open(path, "wb").write(b)
            print(f"corecrypto: fips_mode default 0 -> 4 at file offset {hits[0]+12:#x}")
        append_segment_data(b, m, page_map, comp)
        textseg = next(s for s in m["segs"] if s["name"] == "__TEXT")
        dataseg = next(s for s in m["segs"] if s["name"] == "__DATA")
        module_meta.append(dict(comp=comp, path=path, bundleid=bundleid, loadaddr=textseg["vmaddr"],
                                size=len(b), kmod=dataseg["vmaddr"]))

    if not page_map:
        raise ValueError("no runtime segment pages collected")
    entries = parse_target_prelink(args.kernelcache)
    entry_by_id = {e.get("CFBundleIdentifier"): e for e in entries}
    for md in module_meta:
        md["bundle_version"] = str(entry_by_id[md["bundleid"]].get("CFBundleVersion", ""))
    prelink_base = min(page_map)
    prelink_end = max(page_map) + PAGE
    # Place raw Mach-O inputs into unused pages of the same legacy PRELINK_TEXT
    # extent so OSKext can parse an executable OSData while live segments stay
    # at their original uniformly slid addresses.
    for md in module_meta:
        data = open(md["path"], "rb").read()
        source = allocate_blob(page_map, prelink_base, prelink_end, data, md["comp"])
        md["loadaddr"] = source
        md["sourceaddr"] = source

        # 2026-12-07: the lowered __LINKEDIT kept the fileset's shared address (0xfffffff00c2ac000),
        # past vm_kernel_slid_top (= end of __PRELINK_INFO), so OSKext's ml_static_slide() zeroed it and
        # verifySegmentMapping (keepsyms wires LINKEDIT) refused "page 0". Point it at the raw bytes
        # that already sit in this blob at source + fileoff.
        limage, lm = read_macho(md["path"])
        link = next((s for s in lm["segs"] if s["name"] == "__LINKEDIT"), None)
        if link is not None:
            lva = source + link["fileoff"]
            lsz = (link["filesize"] + PAGE - 1) & ~(PAGE - 1)
            hdr_off = link["cmd_off"] + 24
            newbytes = struct.pack("<QQ", lva, lsz)
            limage[hdr_off:hdr_off + 16] = newbytes
            open(md["path"], "wb").write(limage)
            for k, byte in enumerate(newbytes):
                va = source + hdr_off + k
                page_map[va & ~(PAGE - 1)][va & (PAGE - 1)] = byte
            print(f"{md['comp']}: __LINKEDIT {link['vmaddr']:#x} -> {lva:#x}+{lsz:#x}")

        # The source kernelcache's kmod_info::address points to its original
        # executable header.  This emitter puts the executable header at the
        # allocated PRELINK_TEXT blob instead, so update both copies: the
        # runtime __DATA page and the raw Mach-O blob that OSKext parses.
        image, im = read_macho(md["path"])
        data_seg = next(s for s in im["segs"] if s["name"] == "__DATA")
        kmod_va = md["kmod"]
        field_va = kmod_va + KMOD_ADDRESS_OFFSET
        if not (data_seg["vmaddr"] <= kmod_va and
                field_va + 8 <= data_seg["vmaddr"] + data_seg["filesize"]):
            raise ValueError(f"{md['comp']} kmod_info/address field is outside file-backed __DATA")
        field_off = data_seg["fileoff"] + (field_va - data_seg["vmaddr"])
        struct.pack_into("<Q", image, field_off, source)
        # The legacy prelink loader stamps kmod name/version after loading,
        # but keep the on-image record self-consistent for early consumers.
        bundle_version = md.get("bundle_version")
        if bundle_version:
            encoded_version = bundle_version.encode("ascii")
            if len(encoded_version) >= 64:
                raise ValueError(f"{md['comp']} bundle version does not fit kmod_info_t")
            image[field_off - (KMOD_ADDRESS_OFFSET - KMOD_VERSION_OFFSET):
                  field_off - (KMOD_ADDRESS_OFFSET - KMOD_VERSION_OFFSET) + 64] = (
                      encoded_version + bytes(64 - len(encoded_version)))
        with open(md["path"], "wb") as f:
            f.write(image)

        page = page_map[field_va & ~(PAGE - 1)]
        page_off = field_va & (PAGE - 1)
        struct.pack_into("<Q", page, page_off, source)
        version_va = kmod_va + KMOD_VERSION_OFFSET
        version_page = page_map[version_va & ~(PAGE - 1)]
        version_off = version_va & (PAGE - 1)
        version = md["bundle_version"].encode("ascii")
        version_page[version_off:version_off + 64] = version + bytes(64 - len(version))
        print(f"kmod_info {md['comp']}: {kmod_va:#x} address -> {source:#x}")

    chosen = ["com.apple.filesystems.apfs", "com.apple.kec.corecrypto"]
    # Dependency closure comes directly from 24B119 metadata; real hardware
    # drivers are represented as codeless bundle/version stand-ins.
    todo = list(chosen)
    closure = set(chosen)
    while todo:
        ident = todo.pop()
        e = entry_by_id.get(ident)
        if not e:
            continue
        for dep in e.get("OSBundleLibraries", {}):
            if dep not in closure and dep in entry_by_id:
                closure.add(dep); todo.append(dep)
    out_entries = []
    by_id_meta = {x["bundleid"]: x for x in module_meta}
    for ident in sorted(closure):
        # The native kernel component supplies KPIs; do not duplicate Apple's
        # com.apple.kpi.* pseudo-kexts in this legacy prelink plist. OSKext's
        # SWEET resolver aliases missing KPI IDs to its initialized kernel
        # object, which carries the kernel kmod_info record.
        if ident.startswith("com.apple.kpi."):
            continue
        original = dict(entry_by_id[ident])
        if ident in by_id_meta:
            md = by_id_meta[ident]
            original["_PrelinkExecutableLoadAddr"] = md["loadaddr"]
            original["_PrelinkExecutableSourceAddr"] = md["sourceaddr"]
            original["_PrelinkExecutableSize"] = md["size"]
            original["_PrelinkKmodInfo"] = md["kmod"]
        else:
            original["_PrelinkExecutableLoadAddr"] = CODELESS
            for k in ("_PrelinkExecutableSourceAddr", "_PrelinkExecutableSize", "_PrelinkKmodInfo"):
                original.pop(k, None)
            # These are metadata-only stand-ins backed by built-in kernel
            # classes/symbols.  Keeping CFBundleExecutable makes
            # OSKext::declaresExecutable() true even with the CODELESS load
            # sentinel; setVMAttributes() then calls kext_get_vm_map(nullptr).
            original.pop("CFBundleExecutable", None)
            original.pop("_PrelinkExecutableRelativePath", None)
            original["OSBundleIsInterface"] = True
        out_entries.append(original)

    # Audit the exact legacy plist semantics before writing it.  Every real
    # executable must have a mapped kmod_info_t and the stand-ins must be
    # codeless to OSKext, rather than merely carrying the CODELESS sentinel.
    if any(entry.get("CFBundleIdentifier", "").startswith("com.apple.kpi.")
           for entry in out_entries):
        raise ValueError("kernel KPI pseudo-kexts must not be duplicated in __PRELINK_INFO")
    for entry in out_entries:
        ident = entry.get("CFBundleIdentifier", "<unknown>")
        if ident not in by_id_meta:
            if "CFBundleExecutable" in entry or entry.get("_PrelinkExecutableLoadAddr") != CODELESS:
                raise ValueError(f"stand-in {ident} would still declare an executable")
            continue
        md = by_id_meta[ident]
        kmod_va = entry.get("_PrelinkKmodInfo", 0)
        if not kmod_va or kmod_va != md["kmod"]:
            raise ValueError(f"executable {ident} has missing/mismatched _PrelinkKmodInfo")
        kmod_data_seg = next(s for s in read_macho(md["path"])[1]["segs"] if s["name"] == "__DATA")
        kmod_field_va = kmod_va + KMOD_ADDRESS_OFFSET
        if not (kmod_data_seg["initprot"] & 0x2):
            raise ValueError(f"{ident} kmod_info_t is not in a writable __DATA segment")
        if not (kmod_data_seg["vmaddr"] <= kmod_va and
                kmod_va + KMOD_INFO_SIZE <= kmod_data_seg["vmaddr"] + kmod_data_seg["filesize"]):
            raise ValueError(f"{ident} kmod_info_t is not wholly inside file-backed __DATA")
        if any((kmod_va + off) & ~(PAGE - 1) not in page_map
               for off in (0, KMOD_ADDRESS_OFFSET, KMOD_ADDRESS_OFFSET + 8,
                           KMOD_ADDRESS_OFFSET + 0x18, KMOD_ADDRESS_OFFSET + 0x20)):
            raise ValueError(f"{ident} kmod_info_t does not land on populated payload pages")
        data, parsed = read_macho(md["path"])
        seg = next(s for s in parsed["segs"] if s["name"] == "__DATA")
        base = seg["fileoff"] + (kmod_va - seg["vmaddr"])
        kmod_name = bytes(data[base + 0x10:base + 0x50]).split(b"\0", 1)[0].decode("ascii", "replace")
        kmod_version = bytes(data[base + KMOD_VERSION_OFFSET:base + 0x90]).split(b"\0", 1)[0].decode("ascii", "replace")
        kmod_info_version = struct.unpack_from("<i", data, base + KMOD_INFO_VERSION_OFFSET)[0]
        kmod_address, kmod_size, kmod_hdr_size, kmod_start, kmod_stop = (
            struct.unpack_from("<Q", data, base + off)[0]
            for off in (KMOD_ADDRESS_OFFSET, KMOD_SIZE_OFFSET, KMOD_HDR_SIZE_OFFSET,
                        KMOD_START_OFFSET, KMOD_STOP_OFFSET))
        text_exec = next(s for s in parsed["segs"] if s["name"] == "__TEXT_EXEC")
        if (kmod_info_version != 1 or kmod_name != ident or
                kmod_version != str(entry.get("CFBundleVersion", "")) or
                kmod_address != md["loadaddr"] or not kmod_size or
                not (text_exec["vmaddr"] <= kmod_start < text_exec["vmaddr"] + text_exec["vmsize"]) or
                not (text_exec["vmaddr"] <= kmod_stop < text_exec["vmaddr"] + text_exec["vmsize"])):
            raise ValueError(f"{ident} kmod_info_t identity/address/size/start/stop does not validate")
        runtime_page = page_map[kmod_va & ~(PAGE - 1)]
        runtime_off = kmod_va & (PAGE - 1)
        runtime_record = runtime_page[runtime_off:runtime_off + KMOD_INFO_SIZE]
        runtime_name = bytes(runtime_record[0x10:0x50]).split(b"\0", 1)[0].decode("ascii", "replace")
        runtime_version = bytes(runtime_record[KMOD_VERSION_OFFSET:0x90]).split(b"\0", 1)[0].decode("ascii", "replace")
        runtime_fields = (
            struct.unpack_from("<i", runtime_record, KMOD_INFO_VERSION_OFFSET)[0],
            struct.unpack_from("<Q", runtime_record, KMOD_ADDRESS_OFFSET)[0],
            struct.unpack_from("<Q", runtime_record, KMOD_SIZE_OFFSET)[0],
            struct.unpack_from("<Q", runtime_record, KMOD_HDR_SIZE_OFFSET)[0],
            struct.unpack_from("<Q", runtime_record, KMOD_START_OFFSET)[0],
            struct.unpack_from("<Q", runtime_record, KMOD_STOP_OFFSET)[0],
        )
        if (runtime_name != ident or runtime_version != str(entry.get("CFBundleVersion", "")) or
                runtime_fields != (kmod_info_version, kmod_address, kmod_size,
                                   kmod_hdr_size, kmod_start, kmod_stop)):
            raise ValueError(f"{ident} mapped runtime kmod_info_t bytes differ from audited executable")
        print(f"kmod_info audit {ident}: ptr={kmod_va:#x} mapped writable; info_version={kmod_info_version} "
              f"address={kmod_address:#x} size={kmod_size:#x} hdr_size={kmod_hdr_size:#x} "
              f"start={kmod_start:#x} stop={kmod_stop:#x} "
              f"name/version={kmod_name}/{kmod_version} bundle={entry.get('CFBundleVersion')}")
    plist = plistlib.dumps({"_PrelinkInfoDictionary": out_entries}, fmt=plistlib.FMT_XML, sort_keys=False)
    emitted_entries = plistlib.loads(plist)["_PrelinkInfoDictionary"]
    for entry in emitted_entries:
        ident = entry["CFBundleIdentifier"]
        if ident in by_id_meta:
            md = by_id_meta[ident]
            if (entry.get("_PrelinkExecutableLoadAddr") != md["loadaddr"] or
                    entry.get("_PrelinkExecutableSize") != md["size"] or
                    entry.get("_PrelinkKmodInfo") != md["kmod"]):
                raise ValueError(f"serialized prelink plist lost executable/kmod metadata for {ident}")
        elif ("CFBundleExecutable" in entry or
              entry.get("_PrelinkExecutableLoadAddr") != CODELESS or
              entry.get("OSBundleIsInterface") is not True or
              "_PrelinkKmodInfo" in entry):
            raise ValueError(f"serialized stand-in {ident} is not a codeless interface")
    info_page = None
    # The native __PRELINK_INFO placeholder is in the free interval after data
    # and before __LINKEDIT; the plist is appended to the Mach-O file payload.
    base_page = (min(page_map) // PAGE) * PAGE
    # Store the unslid component-header addresses where XNU's sparse kalloc
    # walker expects them. The index itself is covered by the same overlay map.
    header_addrs = [md["sourceaddr"] for md in module_meta]
    macho_list = b"".join(struct.pack("<Q", addr) for addr in header_addrs)
    list_addr = allocate_blob(page_map, base_page, prelink_end, macho_list, "__macho_list")
    # page_map keys are page starts; include the final populated page, including
    # the index page if it extended the previous high-water mark.
    end_page = max(page_map) + PAGE
    span = end_page - base_page
    if span >= 0x04000000:
        raise ValueError(f"prelink span with __macho_list {span:#x} exceeds XNU's 64 MiB guard")
    info_vm = (end_page + PAGE - 1) & ~(PAGE-1)
    # Metadata gets added by update_kernel_prelink; it is not part of the
    # sparse PRELINK_TEXT overlay map.
    pages = compact_page_runs(page_map, args.outdir)
    kernel_out = os.path.join(args.outdir, "mach.development.sweet.apfstest")
    update_kernel_prelink(args.kernel, kernel_out, base_page, span, plist,
                          list_addr, len(macho_list), args.outdir)
    manifest = dict(slide=hex(SLIDE), page_size=PAGE, prelink_text=dict(vmaddr=hex(base_page),vmsize=hex(span)),
                    modules=module_meta,
                    macho_list=dict(vmaddr=hex(list_addr), size=len(macho_list), headers=[hex(x) for x in header_addrs]),
                    extra_segments=pages, closure_count=len(out_entries),
                    info_vmaddr=hex(info_vm), info_size=len(plist))
    manifest_path = os.path.join(args.outdir, "extra-segments.json")
    with open(manifest_path,"w") as f: json.dump(manifest,f,indent=2)
    print(f"kernel: {kernel_out}")
    print(f"prelink __PRELINK_TEXT {hex(base_page)}+{hex(span)} ({span/1024/1024:.2f} MiB)")
    print(f"info plist {len(plist)} bytes; dependency closure {len(out_entries)} entries")
    print(f"populated extra runs {len(pages)}, bytes {sum(x['vmsize'] for x in pages)}; chain fixes {sum(map(len,chains.values()))}")
    print(f"manifest: {manifest_path}")


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--kernel", required=True)
    ap.add_argument("--kernelcache", required=True)
    ap.add_argument("--research", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--lower-script", required=True)
    ap.add_argument("--symbols", help="unstripped kernel for provider symbols; --kernel stays the payload image")
    ap.add_argument("--emit-stubs")
    a=ap.parse_args()
    build_prelink(a)

if __name__ == "__main__": main()
