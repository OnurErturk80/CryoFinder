"""Tank haritası uygulama simgesi: dewar mavisi zemin, tank ağzı dairesi, dört straw rengi.

Bağımlılıksız: PNG, ICO (Windows) ve ICNS (Mac) dosyalarını doğrudan yazar. Kenarlar alt örneklemeyle yumuşatılır.
"""
from __future__ import annotations

import struct
import zlib

BG = (15, 59, 82)          # #0f3b52
RING = (19, 74, 102)       # #134a66
DOTS = [((-0.155, -0.155), (47, 111, 222)), ((0.155, -0.155), (242, 194, 27)),
        ((-0.155, 0.155), (46, 163, 91)), ((0.155, 0.155), (238, 122, 31))]


def _sample(x: float, y: float, rounded: bool):
    """(x, y) birim karede [-0.5, 0.5]; döner: RGBA."""
    if rounded:                                   # yuvarlatılmış kare (köşe yarıçapı %22)
        r = 0.22
        qx, qy = max(abs(x) - (0.5 - r), 0), max(abs(y) - (0.5 - r), 0)
        if qx * qx + qy * qy > r * r:
            return (0, 0, 0, 0)
    for (cx, cy), col in DOTS:
        if (x - cx) ** 2 + (y - cy) ** 2 <= 0.098 ** 2:
            return col + (255,)
    if x * x + y * y <= 0.385 ** 2:
        return RING + (255,)
    return BG + (255,)


def render(size: int, rounded: bool = False) -> bytes:
    ss = 4 if size <= 64 else 2
    n = ss * ss
    rows = bytearray()
    for py in range(size):
        rows.append(0)
        for px in range(size):
            acc = [0, 0, 0, 0]
            for sy in range(ss):
                for sx in range(ss):
                    x = (px + (sx + 0.5) / ss) / size - 0.5
                    y = (py + (sy + 0.5) / ss) / size - 0.5
                    r, g, b, a = _sample(x, y, rounded)
                    acc[0] += r * a; acc[1] += g * a; acc[2] += b * a; acc[3] += a
            a = acc[3]
            rows.extend((round(acc[0] / a), round(acc[1] / a), round(acc[2] / a), round(a / n)) if a else (0, 0, 0, 0))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


def ico(pngs: dict[int, bytes]) -> bytes:
    """PNG gömülü ICO (Windows Vista ve sonrası)."""
    sizes = sorted(pngs)
    out = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    body = b""
    for s in sizes:
        data = pngs[s]
        out += struct.pack("<BBBBHHII", 0 if s >= 256 else s, 0 if s >= 256 else s, 0, 0, 1, 32, len(data), offset)
        offset += len(data); body += data
    return out + body


def icns(pngs: dict[int, bytes]) -> bytes:
    """PNG gömülü ICNS (ic07=128, ic08=256, ic09=512)."""
    kinds = {128: b"ic07", 256: b"ic08", 512: b"ic09"}
    body = b"".join(kinds[s] + struct.pack(">I", 8 + len(pngs[s])) + pngs[s] for s in sorted(pngs) if s in kinds)
    return b"icns" + struct.pack(">I", 8 + len(body)) + body
