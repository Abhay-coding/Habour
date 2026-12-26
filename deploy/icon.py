"""Build the Windows icon from Harbor's sail mark in the dashboard header."""

import struct
import sys
import zlib
from pathlib import Path


def bitmap(size):
    pixels = bytearray()
    for y in reversed(range(size)):
        for x in range(size):
            u = (x + 0.5) * 44 / size - 4
            v = (y + 0.5) * 44 / size - 4
            outside = max(abs(u - 18) - 13, 0) ** 2 + max(abs(v - 18) - 13, 0) ** 2 > 81
            sail = (1 <= v <= 24 and 17 - (v - 1) * 16 / 23 <= u <= 17) or (
                7 <= v <= 24 and 20 <= u <= 20 + (v - 7) * 14 / 17
            )
            hull = 27 <= v <= 33 and v - 26 <= u <= 34 - (v - 27) * 5 / 6
            pixels.extend(
                (0, 0, 0, 0)
                if outside
                else (190, 230, 116, 255)
                if sail or hull
                else (22, 21, 16, 255)
            )
    header = struct.pack(
        "<IIIHHIIIIII", 40, size, size * 2, 1, 32, 0, len(pixels), 0, 0, 0, 0
    )
    return header + pixels + bytes(((size + 31) // 32) * 4 * size)


def png(size, room=1.0, clear=False):
    """A full-bleed icon for phones, which round the corners themselves."""
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            hits = 0
            for dx, dy in ((0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)):
                u = ((x + dx) / size - 0.5) * 52 * room + 18
                v = ((y + dy) / size - 0.5) * 52 * room + 17
                sail = (1 <= v <= 24 and 17 - (v - 1) * 16 / 23 <= u <= 17) or (
                    7 <= v <= 24 and 20 <= u <= 20 + (v - 7) * 14 / 17
                )
                hits += sail or (27 <= v <= 33 and v - 26 <= u <= 34 - (v - 27) * 5 / 6)
            mark, back = (116, 230, 190), (16, 21, 22)
            if clear:
                rows.extend((*mark, hits * 255 // 4))
            else:
                rows.extend((*((m * hits + b * (4 - hits)) // 4 for m, b in zip(mark, back)), 255))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + chunk(b"IEND", b"")
    )


if "--phone" in sys.argv:
    # Committed files. Run this again only when the mark changes.
    for size in (180, 192, 512):
        Path(f"harbor/static/icon-{size}.png").write_bytes(png(size, 1.25))
    Path("mobile/icon.png").write_bytes(png(1024, 1.1))
    Path("mobile/icon-foreground.png").write_bytes(png(1024, 1.5, clear=True))
    sys.exit()

sizes = (16, 32, 48, 64, 128, 256)
directory = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
images = bytearray()
for size in sizes:
    data = bitmap(size)
    directory.extend(
        struct.pack(
            "<BBBBHHII",
            size % 256,
            size % 256,
            0,
            0,
            1,
            32,
            len(data),
            6 + 16 * len(sizes) + len(images),
        )
    )
    images.extend(data)
Path("build").mkdir(exist_ok=True)
Path("build/Harbor.ico").write_bytes(directory + images)
