"""List file paths from an unencrypted UE5 IoStore .utoc directory index."""
import struct
import sys


def read_fstring(b, o):
    n = struct.unpack_from("<i", b, o)[0]
    o += 4
    if n == 0:
        return "", o
    if n > 0:
        s = b[o:o + n - 1].decode("utf-8", "replace")
        return s, o + n
    n = -n
    s = b[o:o + 2 * (n - 1)].decode("utf-16-le", "replace")
    return s, o + 2 * n


def list_paths(path):
    b = open(path, "rb").read()
    ver = b[16]
    (hdr, n, nblk, blksz, cmcount, cmlen, _blocksize, dirsize, _parts) = struct.unpack_from("<9I", b, 20)
    flags = b[80]
    seeds = struct.unpack_from("<I", b, 84)[0]
    nophash = struct.unpack_from("<I", b, 96)[0]
    assert flags & 8, "not indexed"
    assert not flags & 2, "encrypted"
    o = hdr + 12 * n + 10 * n
    if ver >= 4:
        o += 4 * seeds
    if ver >= 5:
        o += 4 * nophash
    o += blksz * nblk + cmcount * cmlen
    if flags & 4:  # signed
        hs = struct.unpack_from("<i", b, o)[0]
        o += 4 + 2 * hs + 20 * nblk
    d = b[o:o + dirsize]
    p = 0
    mount, p = read_fstring(d, p)
    cnt = struct.unpack_from("<i", d, p)[0]; p += 4
    dirs = [struct.unpack_from("<4I", d, p + 16 * i) for i in range(cnt)]; p += 16 * cnt
    cnt = struct.unpack_from("<i", d, p)[0]; p += 4
    files = [struct.unpack_from("<3I", d, p + 12 * i) for i in range(cnt)]; p += 12 * cnt
    cnt = struct.unpack_from("<i", d, p)[0]; p += 4
    strings = []
    for _ in range(cnt):
        s, p = read_fstring(d, p)
        strings.append(s)
    NONE = 0xFFFFFFFF
    paths = []

    def walk(di, prefix):
        name, first_child, next_sib, first_file = dirs[di]
        here = prefix if name == NONE else prefix + strings[name] + "/"
        fi = first_file
        while fi != NONE:
            fname, nxt, _ud = files[fi]
            paths.append(here + strings[fname])
            fi = nxt
        c = first_child
        while c != NONE:
            walk(c, here)
            c = dirs[c][2]

    walk(0, mount)
    return sorted(paths)


def main(path, out):
    paths = list_paths(path)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(paths))
    print(f"files={len(paths)}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
