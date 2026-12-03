#!/usr/bin/env python3
"""Extract the first icon group from a Windows PE file into a .ico file.

usage: extract_icon.py <file.exe> <out.ico>   (prints the contained sizes)
"""
import struct
import sys


def main(exe_path, ico_path):
    d = open(exe_path, "rb").read()
    pe = struct.unpack_from("<I", d, 0x3C)[0]
    nsec = struct.unpack_from("<H", d, pe + 6)[0]
    optsz = struct.unpack_from("<H", d, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from("<H", d, opt)[0]
    ddir = opt + (96 if magic == 0x10B else 112)
    rsrc_rva = struct.unpack_from("<I", d, ddir + 2 * 8)[0]
    secs = []
    for i in range(nsec):
        o = opt + optsz + 40 * i
        vs, va, rs, ra = struct.unpack_from("<IIII", d, o + 8)
        secs.append((va, max(vs, rs), ra))

    def rva2off(rva):
        for va, sz, ra in secs:
            if va <= rva < va + sz:
                return ra + rva - va
        raise ValueError(hex(rva))

    base = rva2off(rsrc_rva)

    def entries(off):
        named, ids = struct.unpack_from("<HH", d, base + off + 12)
        for i in range(named + ids):
            name, ptr = struct.unpack_from("<II", d, base + off + 16 + 8 * i)
            yield name, ptr

    def leaf(ptr):
        # descend through subdirectories, taking the first entry each time
        while ptr & 0x80000000:
            ptr = next(entries(ptr & 0x7FFFFFFF))[1]
        rva, size = struct.unpack_from("<II", d, base + ptr)
        o = rva2off(rva)
        return d[o:o + size]

    types = dict(entries(0))
    icons = {}
    for name, ptr in entries(types[3] & 0x7FFFFFFF):
        icons[name] = leaf(ptr)
    group = leaf(next(entries(types[14] & 0x7FFFFFFF))[1])

    _, _, count = struct.unpack_from("<HHH", group, 0)
    header = struct.pack("<HHH", 0, 1, count)
    dirs, blobs = b"", b""
    offset = 6 + 16 * count
    for i in range(count):
        w, h, cc, r, planes, bpp, size, icon_id = struct.unpack_from("<BBBBHHIH", group, 6 + 14 * i)
        blob = icons[icon_id]
        dirs += struct.pack("<BBBBHHII", w, h, cc, r, planes, bpp, len(blob), offset + len(blobs))
        blobs += blob
        print(f"{w or 256}x{h or 256} {bpp}bpp")
    open(ico_path, "wb").write(header + dirs + blobs)


if __name__ == "__main__":
    main(*sys.argv[1:3])
