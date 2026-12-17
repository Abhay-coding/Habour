"""Build the Windows icon from Harbor's sail mark in the dashboard header."""

import struct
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
