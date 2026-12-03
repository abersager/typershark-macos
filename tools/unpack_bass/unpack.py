#!/usr/bin/env python3
"""Unpack the game's PEtite-compressed bass.dll into a plain DLL.

    unpack.py <packed bass.dll> <output dll>

Why: the PEtite 2.x stub's first VirtualProtect call (on the DLL's own header
page) crashes inside Wine's WoW64 layer on macOS whenever cnc-ddraw is loaded
into the game. An unpacked bass.dll has no stub, so that never happens.

How: the stub is run in a Unicorn x86 emulator with the PE mapped at its
preferred base. Its few API calls are answered here: GlobalAlloc,
VirtualProtect, LoadLibraryA and GetProcAddress, where each returned address
is a unique fake that records which DLL/function it stands for. Emulation
stops the moment execution enters the original code section (the real entry
point). The image is then written out as a normal PE: one RWX section with the
decompressed code/data, a fresh import table that points at the IAT slots the
stub filled in, the original export table, and the real entry point.

Needs: pip install unicorn
"""
import os
import struct
import sys

from unicorn import (UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE, UC_HOOK_BLOCK,
                     UC_HOOK_MEM_INVALID, Uc, UcError)
from unicorn.x86_const import (UC_X86_REG_EAX, UC_X86_REG_EBX, UC_X86_REG_ECX, UC_X86_REG_EDX,
                                UC_X86_REG_EIP, UC_X86_REG_ESI, UC_X86_REG_EDI, UC_X86_REG_ESP,
                                UC_X86_REG_GDTR, UC_X86_REG_SS, UC_X86_REG_DS, UC_X86_REG_ES,
                                UC_X86_REG_FS)

API_BASE = 0x70000000      # fake addresses of the stub's own imports
FAKE_PROC = 0x68000000     # fake addresses handed out by GetProcAddress
FAKE_MOD = 0x60000000      # fake module handles from LoadLibraryA
HEAP = 0x20000000
STACK_TOP = 0x00200000
RETURN_MAGIC = 0x7FFF0000


GDT = 0x00300000
TEB = 0x00301000
PEB = 0x00302000


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


FAKE_FUNC_RVA = 0x10000
FAKE_ORDINALS = 1024


def fake_module():
    """Minimal PE image with an export table of FAKE_ORDINALS functions, so
    PEtite can resolve ordinal imports by reading it directly."""
    m = bytearray(0x10000)
    m[0:2] = b"MZ"
    struct.pack_into("<I", m, 0x3C, 0x80)
    m[0x80:0x84] = b"PE\0\0"
    exp = 0x1000
    struct.pack_into("<I", m, 0x80 + 0x78, exp)            # export directory rva
    funcs = 0x2000
    # Characteristics, TimeDateStamp, Version, Name, Base, NumberOfFunctions,
    # NumberOfNames, AddressOfFunctions, AddressOfNames, AddressOfNameOrdinals
    struct.pack_into("<IIIIIIIIII", m, exp, 0, 0, 0, 0, 1, FAKE_ORDINALS, 0, funcs, 0, 0)
    for i in range(FAKE_ORDINALS):
        struct.pack_into("<I", m, funcs + 4 * i, FAKE_FUNC_RVA + 16 * i)
    return bytes(m)


def gdt_entry(base, limit, access, flags):
    return struct.pack("<HHBBBB", limit & 0xFFFF, base & 0xFFFF, (base >> 16) & 0xFF, access,
                       ((limit >> 16) & 0x0F) | (flags << 4), (base >> 24) & 0xFF)


def setup_teb(mu):
    """Flat code/data segments plus an fs segment pointing at a minimal TEB."""
    mu.mem_map(GDT, 0x3000)
    gdt = (b"\0" * 8 +
           gdt_entry(0, 0xFFFFF, 0x9B, 0xC) +       # 0x08 code, ring 0
           gdt_entry(0, 0xFFFFF, 0x93, 0xC) +       # 0x10 data, ring 0
           gdt_entry(TEB, 0xFFF, 0x93, 0x4))        # 0x18 fs -> TEB
    mu.mem_write(GDT, gdt)
    mu.reg_write(UC_X86_REG_GDTR, (0, GDT, len(gdt) - 1, 0))
    teb = bytearray(0x1000)
    struct.pack_into("<III", teb, 0, 0xFFFFFFFF, STACK_TOP, STACK_TOP - 0x100000)  # SEH, stack
    struct.pack_into("<I", teb, 0x18, TEB)                                          # Self
    struct.pack_into("<I", teb, 0x30, PEB)                                          # PEB
    mu.mem_write(TEB, bytes(teb))
    mu.reg_write(UC_X86_REG_SS, 0x10)
    mu.reg_write(UC_X86_REG_DS, 0x10)
    mu.reg_write(UC_X86_REG_ES, 0x10)
    mu.reg_write(UC_X86_REG_FS, 0x18)


class PE:
    def __init__(self, data):
        self.d = data
        self.pe = u32(data, 0x3C)
        self.opt = self.pe + 24
        self.nsec = struct.unpack_from("<H", data, self.pe + 6)[0]
        self.optsz = struct.unpack_from("<H", data, self.pe + 20)[0]
        self.base = u32(data, self.opt + 28)
        self.entry = u32(data, self.opt + 16)
        self.size = u32(data, self.opt + 56)
        self.hdr_size = u32(data, self.opt + 60)
        self.sections = []
        for i in range(self.nsec):
            o = self.opt + self.optsz + 40 * i
            vs, va, rs, ra = struct.unpack_from("<IIII", data, o + 8)
            self.sections.append((va, vs, ra, rs))

    def dir(self, i):
        return struct.unpack_from("<II", self.d, self.opt + 96 + 8 * i)

    def image(self):
        img = bytearray(self.size)
        img[:self.hdr_size] = self.d[:self.hdr_size]
        for va, vs, ra, rs in self.sections:
            n = min(rs, vs) if vs else rs
            img[va:va + n] = self.d[ra:ra + n]
        return img

    def imports(self, img):
        """[(dll, name, iat_rva)] from an image's import directory."""
        rva, _ = self.dir(1)
        out = []
        cstr = lambda r: img[r:img.index(b"\0", r)].decode()
        while True:
            ilt, _, _, name, iat = struct.unpack_from("<IIIII", img, rva)
            if not name:
                return out
            p = ilt or iat
            i = 0
            while True:
                v = u32(img, p + 4 * i)
                if not v:
                    break
                fn = ("#%d" % (v & 0xFFFF)) if v & 0x80000000 else cstr(v + 2)
                out.append((cstr(name), fn, iat + 4 * i))
                i += 1
            rva += 20


def emulate(pe):
    img = pe.image()
    code_lo = pe.base + pe.sections[0][0]
    code_hi = code_lo + pe.sections[0][1]
    stub_imports = pe.imports(img)

    mu = Uc(UC_ARCH_X86, UC_MODE_32)
    mu.mem_map(pe.base, (pe.size + 0xFFF) & ~0xFFF)
    mu.mem_write(pe.base, bytes(img))
    mu.mem_map(STACK_TOP - 0x100000, 0x100000)
    mu.mem_map(HEAP, 0x1000000)
    mu.mem_map(API_BASE, 0x1000)
    mu.mem_write(API_BASE, b"\xC3" * 0x1000)
    mu.mem_map(RETURN_MAGIC, 0x1000)
    setup_teb(mu)

    # Point the stub's IAT at fake API addresses.
    api = {}
    for i, (dll, fn, iat) in enumerate(stub_imports):
        addr = API_BASE + 16 * i
        api[addr] = fn
        mu.mem_write(pe.base + iat, struct.pack("<I", addr))

    state = {"heap": HEAP, "mods": {}, "procs": {}, "oep": None, "error": None}

    def cstr(addr):
        s = b""
        while True:
            c = mu.mem_read(addr, 1)
            if c == b"\0":
                return s.decode("latin-1")
            s += bytes(c)
            addr += 1

    def stdcall_return(value, nargs):
        esp = mu.reg_read(UC_X86_REG_ESP)
        ret = u32(mu.mem_read(esp, 4), 0)
        mu.reg_write(UC_X86_REG_EAX, value & 0xFFFFFFFF)
        mu.reg_write(UC_X86_REG_ESP, esp + 4 + 4 * nargs)
        mu.reg_write(UC_X86_REG_EIP, ret)

    def on_api(uc, addr, size, _):
        fn = api.get(addr)
        if fn is None:
            return
        esp = uc.reg_read(UC_X86_REG_ESP)
        arg = lambda n: u32(uc.mem_read(esp + 4 + 4 * n, 4), 0)
        if fn == "GlobalAlloc":
            size_ = arg(1)
            p = state["heap"]
            state["heap"] += (size_ + 0xFFF) & ~0xFFF
            stdcall_return(p, 2)
        elif fn == "GlobalFree":
            stdcall_return(0, 1)
        elif fn == "VirtualProtect":
            if arg(3):
                uc.mem_write(arg(3), struct.pack("<I", 0x40))
            stdcall_return(1, 4)
        elif fn == "LoadLibraryA":
            name = cstr(arg(0)).lower()
            if name not in state["mods"]:
                h = FAKE_MOD + 0x100000 * len(state["mods"])
                state["mods"][name] = h
                uc.mem_map(h, 0x100000)
                uc.mem_write(h, fake_module())
                # Ordinal imports are looked up in the export table directly.
                for i in range(FAKE_ORDINALS):
                    state["procs"][h + FAKE_FUNC_RVA + 16 * i] = (name, "#%d" % (i + 1))
            stdcall_return(state["mods"][name], 1)
        elif fn == "GetProcAddress":
            h, p = arg(0), arg(1)
            mod = next((m for m, v in state["mods"].items() if v == h), None)
            if mod is None:
                state["error"] = "GetProcAddress on unknown module %#x" % h
                uc.emu_stop()
                return
            name = ("#%d" % p) if p < 0x10000 else cstr(p)
            fake = FAKE_PROC + 16 * len(state["procs"])
            state["procs"][fake] = (mod, name)
            stdcall_return(fake, 2)
        else:
            state["error"] = "stub called %s (corrupt input?)" % fn
            uc.emu_stop()

    entry_esp = STACK_TOP - 0x1000

    def on_block(uc, addr, size, _):
        # PEtite jumps into the image more than once (part of its loader is
        # itself compressed); the real entry point is reached after it has
        # restored the registers it pushed (pushf/pushal), i.e. with the
        # stack pointer back where DllMain was entered.
        if code_lo <= addr < code_hi and uc.reg_read(UC_X86_REG_ESP) == entry_esp:
            state["oep"] = addr
            uc.emu_stop()

    def on_invalid(uc, access, addr, size, value, _):
        state["error"] = "invalid memory access at %#x (eip %#x)" % (addr, uc.reg_read(UC_X86_REG_EIP))
        return False

    if os.environ.get("UNPACK_TRACE"):
        limit = int(os.environ["UNPACK_TRACE"])
        count = [0]

        def on_trace(uc, addr, size, _):
            count[0] += 1
            if count[0] <= limit and pe.base <= addr < pe.base + pe.size:
                r = uc.reg_read
                print("%08x %-16s eax=%08x ebx=%08x ecx=%08x edx=%08x esi=%08x edi=%08x esp=%08x" % (
                    addr, bytes(uc.mem_read(addr, size)).hex(), r(UC_X86_REG_EAX), r(UC_X86_REG_EBX),
                    r(UC_X86_REG_ECX), r(UC_X86_REG_EDX), r(UC_X86_REG_ESI), r(UC_X86_REG_EDI),
                    r(UC_X86_REG_ESP)))
        mu.hook_add(UC_HOOK_CODE, on_trace)

    mu.hook_add(UC_HOOK_CODE, on_api, begin=API_BASE, end=API_BASE + 0xFFF)
    mu.hook_add(UC_HOOK_BLOCK, on_block, begin=code_lo, end=code_hi - 1)
    mu.hook_add(UC_HOOK_MEM_INVALID, on_invalid)

    # DllMain(hinst, DLL_PROCESS_ATTACH, NULL) called from a magic return address
    esp = entry_esp
    mu.mem_write(esp, struct.pack("<IIII", RETURN_MAGIC, pe.base, 1, 0))
    mu.reg_write(UC_X86_REG_ESP, esp)
    try:
        mu.emu_start(pe.base + pe.entry, RETURN_MAGIC, count=200_000_000)
    except UcError as e:
        if not state["error"]:
            state["error"] = "emulation error: %s at eip %#x" % (e, mu.reg_read(UC_X86_REG_EIP))
    if state["error"] or not state["oep"]:
        sys.exit("unpack failed: %s" % (state["error"] or "never reached the code section"))

    dump = bytearray(mu.mem_read(pe.base, pe.size))

    # IAT slots: dwords holding a fake import address, either directly or via
    # one of the "jmp <import>" stubs PEtite redirects some imports through.
    procs = state["procs"]
    slots = {}
    for off in range(pe.sections[0][0], code_hi - pe.base - 3, 4):
        v = u32(dump, off)
        if v in procs:
            slots[off] = procs[v]
            continue
        try:
            stub = bytes(mu.mem_read(v, 5))
        except UcError:
            continue
        if stub[0] == 0xE9:
            target = (v + 5 + struct.unpack("<i", stub[1:])[0]) & 0xFFFFFFFF
            if target in procs:
                slots[off] = procs[target]
    if not slots:
        sys.exit("unpack failed: no resolved imports found")
    return dump, state["oep"] - pe.base, slots


def rebuild(pe, dump, oep_rva, slots):

    # Group consecutive slots into one import descriptor per run and DLL.
    runs = []
    for off in sorted(slots):
        dll, name = slots[off]
        if runs and runs[-1]["dll"] == dll and off == runs[-1]["end"]:
            runs[-1]["names"].append(name)
            runs[-1]["end"] += 4
        else:
            runs.append({"dll": dll, "start": off, "end": off + 4, "names": [name]})

    # New .idata section after the image.
    idata_rva = (pe.size + 0xFFF) & ~0xFFF
    idata = bytearray()
    desc_size = 20 * (len(runs) + 1)
    idata += b"\0" * desc_size

    def add(blob, align=2):
        while len(idata) % align:
            idata.append(0)
        r = idata_rva + len(idata)
        idata.extend(blob)
        return r

    descs = []
    for run in runs:
        name_rvas = []
        for n in run["names"]:
            if n.startswith("#"):
                name_rvas.append(0x80000000 | int(n[1:]))
            else:
                name_rvas.append(add(struct.pack("<H", 0) + n.encode() + b"\0"))
        ilt = add(b"".join(struct.pack("<I", r) for r in name_rvas) + b"\0\0\0\0", 4)
        dll_rva = add(run["dll"].encode() + b"\0")
        descs.append((ilt, dll_rva, run["start"]))
        # Unbound IAT on disk: same contents as the ILT.
        for i, r in enumerate(name_rvas):
            struct.pack_into("<I", dump, run["start"] + 4 * i, r)
    for i, (ilt, dll_rva, iat) in enumerate(descs):
        struct.pack_into("<IIIII", idata, 20 * i, ilt, 0, 0, dll_rva, iat)
    while len(idata) % 0x1000:
        idata.append(0)

    # Export table: take it from the packed file (it lives in the stub section,
    # which the stub may have scribbled on).
    exp_rva, exp_size = pe.dir(0)
    clean = pe.image()
    dump[exp_rva:exp_rva + exp_size] = clean[exp_rva:exp_rva + exp_size]

    # Headers: keep DOS/PE header, rewrite the optional header bits we change
    # and replace the section table with two sections.
    hdr = bytearray(clean[:0x1000])
    opt = pe.opt
    struct.pack_into("<H", hdr, pe.pe + 6, 2)                        # sections
    chars = struct.unpack_from("<H", hdr, pe.pe + 22)[0]
    struct.pack_into("<H", hdr, pe.pe + 22, chars | 0x0001)          # relocs stripped
    struct.pack_into("<I", hdr, opt + 16, oep_rva)                   # entry point
    struct.pack_into("<I", hdr, opt + 32, 0x1000)                    # section alignment
    struct.pack_into("<I", hdr, opt + 36, 0x1000)                    # file alignment
    size = idata_rva + len(idata)
    struct.pack_into("<I", hdr, opt + 56, size)                      # SizeOfImage
    struct.pack_into("<I", hdr, opt + 60, 0x1000)                    # SizeOfHeaders
    struct.pack_into("<I", hdr, opt + 64, 0)                         # checksum
    struct.pack_into("<H", hdr, opt + 70, 0)                         # DllCharacteristics
    for i in range(16):
        if i not in (0,):
            struct.pack_into("<II", hdr, opt + 96 + 8 * i, 0, 0)
    struct.pack_into("<II", hdr, opt + 96 + 8 * 1, idata_rva, desc_size)
    sec = opt + pe.optsz
    hdr[sec:0x1000] = b"\0" * (0x1000 - sec)
    struct.pack_into("<8sIIIIIIHHI", hdr, sec, b".text", pe.size - 0x1000, 0x1000,
                     pe.size - 0x1000, 0x1000, 0, 0, 0, 0, 0xE0000060)
    struct.pack_into("<8sIIIIIIHHI", hdr, sec + 40, b".idata", len(idata), idata_rva,
                     len(idata), idata_rva, 0, 0, 0, 0, 0xC0000040)

    body = bytes(dump[0x1000:pe.size]).ljust(idata_rva - 0x1000, b"\0")
    return bytes(hdr) + body + bytes(idata), runs


def main():
    src, dst = sys.argv[1:3]
    pe = PE(open(src, "rb").read())
    dump, oep_rva, slots = emulate(pe)
    out, runs = rebuild(pe, dump, oep_rva, slots)
    open(dst, "wb").write(out)
    print("entry point rva %#x, %d imports from %s" % (
        oep_rva, sum(len(r["names"]) for r in runs),
        ", ".join(sorted({r["dll"] for r in runs}))))


if __name__ == "__main__":
    main()
