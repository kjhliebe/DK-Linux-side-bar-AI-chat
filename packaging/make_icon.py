#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ai-bar 아이콘(256x256 PNG)을 표준 라이브러리만으로 그린다.

사용: python3 packaging/make_icon.py out/ai-bar.png
"""
import struct
import sys
import zlib
from pathlib import Path

W = H = 256
SS = 3  # 슈퍼샘플링 배율

BG = (27, 29, 33)        # #1b1d21
PANEL = (35, 38, 43)     # #23262b
ACCENT = (61, 126, 255)  # #3d7eff
LIGHT = (230, 230, 230)  # #e6e6e6


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def rounded_rect(x, y, x0, y0, x1, y1, r):
    if x < x0 or x > x1 or y < y0 or y > y1:
        return False
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def sample(x, y):
    """한 점의 RGBA. (좌상단 원점, 0..256 좌표)"""
    if not rounded_rect(x, y, 8, 8, 248, 248, 46):
        return (0, 0, 0, 0)

    # 대각선 그라데이션 배경
    t = min(1.0, max(0.0, (x + y) / 512.0))
    color = lerp(BG, (44, 48, 56), t)

    # 오른쪽 사이드바 강조
    if x >= 206:
        if rounded_rect(x, y, 206, 8, 248, 248, 40):
            color = lerp(ACCENT, (24, 60, 150), (y - 8) / 240.0)

    # 채팅 말풍선
    if rounded_rect(x, y, 34, 62, 190, 158, 26):
        color = LIGHT
    # 말풍선 꼬리
    if 52 <= x <= 84 and 150 <= y <= 196:
        t = (y - 150) / 46.0
        if (x - 52) / 32.0 + t <= 1.05:
            color = LIGHT

    # 말줄임 점 3개
    for cx in (66, 104, 142):
        if (x - cx) ** 2 + (y - 110) ** 2 <= 9 * 9:
            color = (61, 126, 255)

    # 사이드바 위 커서 모양
    if 216 <= x <= 238 and 96 <= y <= 150:
        if (x - 216) <= 22 - abs(y - 123) * 0.55:
            color = LIGHT

    return color + (255,)


def render():
    rows = []
    for py in range(H):
        row = bytearray()
        for px in range(W):
            r = g = b = a = 0
            for sy in range(SS):
                for sx in range(SS):
                    x = px + (sx + 0.5) / SS
                    y = py + (sy + 0.5) / SS
                    cr, cg, cb, ca = sample(x, y)
                    r += cr * ca
                    g += cg * ca
                    b += cb * ca
                    a += ca
            n = SS * SS
            if a == 0:
                row += bytes((0, 0, 0, 0))
            else:
                row += bytes((int(r / a), int(g / a), int(b / a), int(a / n)))
        rows.append(bytes(row))
    return rows


def write_png(path: Path, rows):
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9))
    png += chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def main(argv):
    out = Path(argv[1] if len(argv) > 1 else "ai-bar.png")
    write_png(out, render())
    print(f"wrote {out} ({out.stat().st_size} bytes, {W}x{H})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
