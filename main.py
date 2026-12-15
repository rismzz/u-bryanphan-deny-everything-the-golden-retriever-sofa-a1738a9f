#!/usr/bin/env python3
"""Deny Everything: golden retriever in exploded sofa fluff (program/v1).

Stdlib-only editorial cartoon renderer. Draws at 2x and box-downsamples
to a deterministic 1024x1024 PNG (<=1 MiB) at entry.png in the output dir.
No PIL in the sandbox, so shapes are rasterised by hand into a bytearray.
"""
import math
import os
import struct
import zlib
from pathlib import Path

S = 2                      # supersample factor for smooth edges
W = H = 1024
CW, CH = W * S, H * S
buf = bytearray(CW * CH * 3)

# Limited punchy palette: cream wall, teal sofa, golden dog, white fluff.
CREAM = (246, 231, 199)
WALL = (250, 238, 210)
FLOOR = (176, 116, 72)
FLOOR_D = (146, 92, 54)
TEAL = (38, 122, 128)
TEAL_D = (24, 88, 98)
TEAL_L = (74, 158, 160)
GOLD = (232, 164, 62)
GOLD_D = (196, 118, 36)
GOLD_L = (250, 199, 104)
CREAM_FUR = (255, 236, 196)
INK = (58, 36, 24)
WHITE = (255, 252, 244)
FLUFF_SH = (226, 220, 205)
RUST = (196, 84, 52)
PINK = (238, 138, 138)


def px(x, y, c):
    if 0 <= x < CW and 0 <= y < CH:
        i = (y * CW + x) * 3
        buf[i:i + 3] = bytes(c)


def fill(c):
    buf[:] = bytes(c) * (CW * CH)


def rect(x0, y0, x1, y1, c):
    x0, y0, x1, y1 = [int(v * S) for v in (x0, y0, x1, y1)]
    x0, x1 = max(0, x0), min(CW, x1)
    if x1 <= x0:
        return
    row = bytes(c) * (x1 - x0)
    for y in range(max(0, y0), min(CH, y1)):
        i = (y * CW + x0) * 3
        buf[i:i + len(row)] = row


def span(y, xa, xb, c):
    """Fill one supersampled row between xa and xb (canvas coords)."""
    if not 0 <= y < CH:
        return
    xa, xb = max(0, int(xa)), min(CW - 1, int(xb))
    if xb < xa:
        return
    i = (y * CW + xa) * 3
    buf[i:i + 3 * (xb - xa + 1)] = bytes(c) * (xb - xa + 1)


def ellipse(cx, cy, rx, ry, c, rot=0.0):
    cx, cy, rx, ry = cx * S, cy * S, rx * S, ry * S
    if rot == 0.0:
        # Fast path: one filled span per row (keeps runtime well under
        # the 60s sandbox budget; per-pixel loops were ~25s locally).
        for y in range(int(cy - ry), int(cy + ry) + 1):
            t = (y - cy) / ry
            if abs(t) > 1.0:
                continue
            dx = rx * math.sqrt(1.0 - t * t)
            span(y, cx - dx, cx + dx, c)
        return
    r = max(rx, ry)
    cosr, sinr = math.cos(rot), math.sin(rot)
    for y in range(int(cy - r), int(cy + r) + 1):
        if not 0 <= y < CH:
            continue
        for x in range(int(cx - r), int(cx + r) + 1):
            dx, dy = x - cx, y - cy
            u = (dx * cosr + dy * sinr) / rx
            v = (-dx * sinr + dy * cosr) / ry
            if u * u + v * v <= 1.0:
                px(x, y, c)


def oellipse(cx, cy, rx, ry, c, rot=0.0, ow=5):
    """Ellipse with a bold ink outline (drawn first, slightly larger)."""
    ellipse(cx, cy, rx + ow, ry + ow, INK, rot)
    ellipse(cx, cy, rx, ry, c, rot)


def circle(cx, cy, r, c):
    ellipse(cx, cy, r, r, c)


def ocircle(cx, cy, r, c, ow=5):
    oellipse(cx, cy, r, r, c, 0.0, ow)


def poly(pts, c):
    pts = [(x * S, y * S) for x, y in pts]
    ys = [p[1] for p in pts]
    for y in range(int(min(ys)), int(max(ys)) + 1):
        if not 0 <= y < CH:
            continue
        xs = []
        for i in range(len(pts)):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % len(pts)]
            if (y1 <= y < y2) or (y2 <= y < y1):
                xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            for x in range(int(xs[i]), int(xs[i + 1]) + 1):
                px(x, y, c)


def line(x1, y1, x2, y2, c, w=5):
    steps = int(max(abs(x2 - x1), abs(y2 - y1)) * S) + 1
    for i in range(steps + 1):
        t = i / steps
        circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, w / 2, c)


def opoly(pts, c, ow=5):
    poly(pts, c)
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        line(x1, y1, x2, y2, INK, ow)


def rrect(x0, y0, x1, y1, r, c):
    rect(x0 + r, y0, x1 - r, y1, c)
    rect(x0, y0 + r, x1, y1 - r, c)
    for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r),
                   (x0 + r, y1 - r), (x1 - r, y1 - r)):
        circle(cx, cy, r, c)


def orrect(x0, y0, x1, y1, r, c, ow=5):
    rrect(x0 - ow, y0 - ow, x1 + ow, y1 + ow, r + ow, INK)
    rrect(x0, y0, x1, y1, r, c)


def arc(cx, cy, rx, ry, a0, a1, c, w=5):
    steps = 90
    prev = None
    for i in range(steps + 1):
        a = a0 + (a1 - a0) * i / steps
        p = (cx + rx * math.cos(a), cy + ry * math.sin(a))
        if prev:
            line(prev[0], prev[1], p[0], p[1], c, w)
        prev = p


def cloud(cx, cy, r, c=WHITE, outline=True):
    """A puff of cushion fluff: clustered circles, soft shadow under."""
    blobs = [(0, 0, 1.0), (-0.75, 0.25, 0.68), (0.75, 0.22, 0.72),
             (-0.35, -0.5, 0.66), (0.4, -0.48, 0.62), (0, 0.42, 0.7)]
    if outline:
        for dx, dy, k in blobs:
            circle(cx + dx * r, cy + dy * r + 3, r * k + 4, INK)
    for dx, dy, k in blobs:
        circle(cx + dx * r, cy + dy * r, r * k, c)
    circle(cx - r * 0.25, cy - r * 0.35, r * 0.28, WHITE)


# 5x7 bitmap font for the speech bubble (only glyphs we need).
FONT = {
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "G": ["01110", "10001", "10000", "10111", "10001", "10001", "01111"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["01110", "00100", "00100", "00100", "00100", "00100", "01110"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "W": ["10001", "10001", "10001", "10101", "10101", "11011", "10001"],
    ".": ["00000", "00000", "00000", "00000", "00000", "01100", "01100"],
    " ": ["00000"] * 7,
}


def text(cx, cy, s, scale, c=INK):
    w = len(s) * 6 * scale - scale
    x = cx - w / 2
    for ch in s:
        glyph = FONT[ch]
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit == "1":
                    rect(x + gx * scale, cy + gy * scale,
                         x + (gx + 1) * scale, cy + (gy + 1) * scale, c)
        x += 6 * scale
    return w


def background():
    fill(WALL)
    # Floor with plank seams, rug under the sofa.
    rect(0, 800, W, H, FLOOR)
    for y in (852, 908, 964):
        rect(0, y, W, y + 5, FLOOR_D)
    for x in (150, 420, 700, 900):
        rect(x, 800, x + 5, H, FLOOR_D)
    line(0, 800, W, 800, INK, 6)
    oellipse(512, 905, 430, 92, RUST, ow=5)
    ellipse(512, 905, 380, 72, (214, 112, 70))
    ellipse(512, 905, 300, 50, RUST)
    # Crooked picture frame, knocked askew by the explosion.
    opoly([(96, 96), (300, 70), (322, 240), (118, 268)], (255, 248, 226), 6)
    opoly([(126, 118), (278, 98), (294, 222), (142, 244)], (168, 208, 214), 4)
    circle(238, 140, 26, GOLD_L)                       # painted sun
    poly([(142, 244), (210, 160), (262, 244)], TEAL)   # painted hill
    # (No clock: the speech bubble owns the top-right corner.)
    # Radiating "boom" ticks behind the sofa, cartoon style.
    for ang in (-2.75, -2.35, -1.95, -1.55, -1.15, -0.75, -0.4):
        x1 = 512 + 330 * math.cos(ang)
        y1 = 560 + 330 * math.sin(ang)
        x2 = 512 + 392 * math.cos(ang)
        y2 = 560 + 392 * math.sin(ang)
        line(x1, y1, x2, y2, RUST, 9)


def sofa():
    # Backrest: two humps, the middle burst open behind the dog.
    orrect(120, 428, 904, 700, 64, TEAL, 6)
    orrect(150, 452, 468, 640, 48, TEAL_L, 5)      # left back cushion
    orrect(556, 452, 874, 640, 48, TEAL_L, 5)      # right back cushion
    # The exploded hole: dark cavity with jagged torn fabric rim.
    jag = []
    for i in range(18):
        a = i * math.tau / 18
        r = 150 if i % 2 == 0 else 108
        jag.append((512 + r * 1.25 * math.cos(a), 585 + r * 0.82 * math.sin(a)))
    poly(jag, (18, 52, 58))
    for i in range(18):
        x1, y1 = jag[i]
        x2, y2 = jag[(i + 1) % 18]
        line(x1, y1, x2, y2, INK, 5)
    # Torn fabric flaps peeling outward from the hole.
    for pts in ([(360, 500), (300, 430), (392, 452)],
                [(664, 500), (730, 428), (636, 450)],
                [(352, 660), (282, 712), (386, 700)],
                [(672, 660), (744, 714), (640, 702)]):
        opoly(pts, TEAL_D, 5)
    # Seat base and cushions; centre seat is where the dog holds court.
    orrect(104, 648, 920, 806, 40, TEAL, 6)
    orrect(150, 656, 430, 752, 34, TEAL_L, 5)
    orrect(594, 656, 874, 752, 34, TEAL_L, 5)
    # A sprung coil poking out of the right seat cushion.
    pts = []
    for i in range(41):
        t = i / 40
        pts.append((760 + 46 * math.sin(t * math.tau * 3), 700 - 78 * t))
    for a, b in zip(pts, pts[1:]):
        line(a[0], a[1], b[0], b[1], (90, 90, 96), 6)
    # Chunky arms and stubby legs.
    orrect(66, 540, 196, 806, 52, TEAL_D, 6)
    orrect(828, 540, 958, 806, 52, TEAL_D, 6)
    ellipse(131, 566, 52, 26, TEAL_L)
    ellipse(893, 566, 52, 26, TEAL_L)
    rect(150, 806, 196, 852, INK)
    rect(828, 806, 874, 852, INK)
    # Button tufts on the surviving cushions.
    for cx, cy in ((230, 540), (390, 540), (634, 540), (794, 540),
                   (290, 704), (734, 704)):
        circle(cx, cy, 9, TEAL_D)


def dog():
    # Tail curling out to the right, tip dusted with fluff.
    arc(660, 700, 120, 62, -0.4, 2.4, GOLD_D, 44)
    arc(660, 700, 120, 62, -0.4, 2.4, GOLD, 30)
    # Haunches splayed proudly either side of the burst cushion.
    oellipse(392, 706, 96, 78, GOLD, rot=0.35, ow=6)
    oellipse(632, 706, 96, 78, GOLD, rot=-0.35, ow=6)
    # Upright torso, chest out like a statue unveiling itself.
    oellipse(512, 600, 138, 168, GOLD, ow=6)
    ellipse(512, 628, 88, 128, CREAM_FUR)          # cream chest bib
    for i in range(5):                              # chest feathering
        arc(512, 560 + i * 34, 62 - i * 4, 26, 0.25, math.pi - 0.25,
            (240, 210, 160), 5)
    # Straight front legs planted in the wreckage, big paws forward.
    for cx in (448, 576):
        orrect(cx - 34, 640, cx + 34, 792, 30, GOLD, 6)
        oellipse(cx, 792, 52, 30, GOLD_L, ow=6)
        for dx in (-20, 0, 20):
            line(cx + dx, 778, cx + dx, 800, INK, 5)
    # Hind paws poking out at the sides.
    oellipse(352, 786, 58, 30, GOLD_L, rot=0.25, ow=6)
    oellipse(672, 786, 58, 30, GOLD_L, rot=-0.25, ow=6)
    # Floppy retriever ears, darker gold, framing the face.
    oellipse(398, 392, 58, 118, GOLD_D, rot=0.28, ow=6)
    oellipse(626, 392, 58, 118, GOLD_D, rot=-0.28, ow=6)
    ellipse(404, 410, 30, 82, (214, 142, 52), rot=0.28)
    ellipse(620, 410, 30, 82, (214, 142, 52), rot=-0.28)
    # Head held high, chin up: the face of total innocence.
    oellipse(512, 372, 132, 118, GOLD, ow=6)
    ellipse(512, 322, 96, 58, GOLD_L)               # forehead sheen
    # Broad cream muzzle.
    oellipse(512, 438, 82, 56, CREAM_FUR, ow=5)
    oellipse(512, 404, 40, 28, INK, ow=3)           # nose
    ellipse(498, 394, 13, 8, (120, 100, 92))        # nose shine
    line(512, 430, 512, 452, INK, 6)
    # Smug closed-mouth smirk, lifted on one side.
    arc(488, 448, 30, 20, 0.15, math.pi * 0.72, INK, 7)
    arc(540, 448, 26, 17, math.pi * 0.28, math.pi * 0.95, INK, 7)
    # A guilty tuft of fluff still stuck to the corner of the mouth.
    cloud(574, 470, 20)
    # Eyes glancing sideways, away from the evidence. Brows raised.
    for cx in (458, 566):
        oellipse(cx, 356, 27, 30, WHITE, ow=5)
        circle(cx + 12, 358, 13, INK)               # pupil looks right
        circle(cx + 16, 352, 4, WHITE)
        # Heavy half-lowered lids: unbothered, faintly superior.
        ellipse(cx, 332, 30, 17, GOLD)
        arc(cx, 340, 28, 15, 0.1, math.pi - 0.1, INK, 6)
    arc(458, 316, 34, 18, math.pi * 1.08, math.pi * 1.92, GOLD_D, 10)
    arc(566, 306, 34, 18, math.pi * 1.08, math.pi * 1.92, GOLD_D, 10)
    # Rosy cheeks and a fluff hat it refuses to acknowledge.
    ellipse(424, 420, 24, 14, PINK)
    ellipse(600, 420, 24, 14, PINK)
    cloud(512, 248, 42)
    cloud(452, 272, 26)
    # Red collar with a gold tag: a respectable citizen.
    arc(512, 492, 96, 44, 0.12, math.pi - 0.12, RUST, 26)
    ocircle(512, 540, 20, (246, 196, 72), 5)
    circle(512, 540, 7, (196, 140, 40))


def fluff_storm():
    # Airborne fluff everywhere: the cushion did not survive.
    for cx, cy, r in ((180, 330, 34), (300, 210, 26), (700, 250, 30),
                      (842, 360, 38), (120, 500, 28), (910, 540, 30),
                      (250, 430, 22), (782, 452, 24), (640, 150, 22),
                      (392, 150, 20), (90, 660, 26), (938, 700, 28)):
        cloud(cx, cy, r)
    # Drifts piled on the sofa arms and seat.
    for cx, cy, r in ((140, 548, 40), (892, 548, 42), (268, 676, 44),
                      (756, 676, 46), (512, 806, 40), (392, 756, 38),
                      (636, 756, 38)):
        cloud(cx, cy, r)
    # A deep drift across the floor and rug, burying the sofa legs.
    for cx, cy, r in ((150, 880, 58), (300, 910, 66), (470, 892, 60),
                      (640, 912, 68), (800, 888, 60), (922, 918, 52),
                      (220, 958, 54), (560, 962, 62), (760, 958, 54)):
        cloud(cx, cy, r)
    # Small stray puffs and single feathers in the air.
    for cx, cy in ((210, 150), (560, 110), (760, 320), (330, 330),
                   (880, 250), (140, 410), (700, 560), (320, 580)):
        cloud(cx, cy, 13)
    for cx, cy, a in ((420, 190, 0.6), (610, 300, -0.5), (250, 540, 0.9),
                      (800, 610, -0.8), (480, 120, 0.3)):
        ellipse(cx, cy, 26, 8, WHITE, rot=a)
        line(cx - 22 * math.cos(a), cy - 22 * math.sin(a),
             cx + 22 * math.cos(a), cy + 22 * math.sin(a), FLUFF_SH, 4)


def speech():
    # The denial, in a bold bubble the dog delivers without blinking.
    opoly([(612, 238), (676, 168), (700, 262)], WHITE, 6)
    orrect(580, 36, 1000, 216, 44, WHITE, 6)
    # Three short lines at scale 5 stay legible even at 300px wide.
    text(790, 58, "IT WAS LIKE", 5)
    text(790, 108, "THIS WHEN I", 5)
    text(790, 158, "GOT HERE.", 5)


def write_png(path):
    # Box-downsample the 2x buffer to 1024x1024, then encode PNG by hand.
    raw = bytearray()
    for y in range(H):
        raw.append(0)  # filter: none
        top = (2 * y) * CW * 3
        bot = (2 * y + 1) * CW * 3
        for x in range(W):
            i = top + 6 * x
            j = bot + 6 * x
            for k in range(3):
                raw.append((buf[i + k] + buf[i + 3 + k] +
                            buf[j + k] + buf[j + 3 + k]) // 4)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    path.write_bytes(png)
    return len(png)


def main():
    background()
    sofa()
    dog()
    fluff_storm()
    speech()
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    out_dir.mkdir(parents=True, exist_ok=True)
    size = write_png(out_dir / "entry.png")
    assert size <= 1_048_576, f"entry.png is {size} bytes (max 1 MiB)"
    print(f"wrote {W}x{H} entry.png, {size} bytes, to {out_dir}")


if __name__ == "__main__":
    main()
