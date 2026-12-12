"""app.ico 생성기 — 외부 패키지 없이 PNG 를 직접 인코딩해 여러 크기의 .ico 로 묶는다.

사용법:  python tools/make_icon.py   →  프로젝트 폴더에 app.ico 생성
"""

import os
import struct
import zlib

SIZES = (16, 24, 32, 48, 64, 128, 256)
SS = 4  # 슈퍼샘플링 배율 (가장자리 부드럽게)

BG_TOP = (0x5A, 0xA8, 0xFF)
BG_BOTTOM = (0x2F, 0x6F, 0xE0)
WHITE = (0xFF, 0xFF, 0xFF)
BAR_DIM = (0xC9, 0xDE, 0xFF)


def inside_round_rect(x, y, x0, y0, x1, y1, r):
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def sample(u, v):
    """0..1 좌표의 RGBA."""
    if not inside_round_rect(u, v, 0.03, 0.03, 0.97, 0.97, 0.22):
        return (0, 0, 0, 0)
    t = v
    col = tuple(int(a + (b - a) * t) for a, b in zip(BG_TOP, BG_BOTTOM))
    # 막대 4개 — 오른쪽으로 갈수록 높아지는 사용률 게이지
    bars = [(0.20, 0.42), (0.36, 0.55), (0.52, 0.68), (0.68, 0.80)]
    w = 0.11
    base = 0.78
    for i, (x, h) in enumerate(bars):
        top = base - (h - 0.2)
        if x <= u <= x + w and inside_round_rect(u, v, x, top, x + w, base, 0.03):
            return (*(WHITE if i < 3 else BAR_DIM), 255)
    return (*col, 255)


def render(size):
    n = size * SS
    rows = []
    for py in range(size):
        row = bytearray()
        for px in range(size):
            acc = [0, 0, 0, 0]
            for sy in range(SS):
                for sx in range(SS):
                    r, g, b, a = sample((px * SS + sx + 0.5) / n, (py * SS + sy + 0.5) / n)
                    acc[0] += r * a
                    acc[1] += g * a
                    acc[2] += b * a
                    acc[3] += a
            a = acc[3] / (SS * SS)
            if acc[3]:
                row += bytes((acc[0] // acc[3], acc[1] // acc[3], acc[2] // acc[3], int(a)))
            else:
                row += bytes(4)
        rows.append(bytes(row))
    return rows


def png(size, rows):
    def chunk(tag, data):
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + r for r in rows)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main():
    images = [png(s, render(s)) for s in SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = b""
    for s, data in zip(SIZES, images):
        dim = 0 if s >= 256 else s
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.ico")
    with open(out, "wb") as f:
        f.write(header + entries + b"".join(images))
    # 미리보기용 PNG
    with open(os.path.splitext(out)[0] + "_preview.png", "wb") as f:
        f.write(images[-1])
    print("wrote", out)


if __name__ == "__main__":
    main()
