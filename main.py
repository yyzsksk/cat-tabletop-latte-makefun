#!/usr/bin/env python3
"""Today's Special: Tabletop Latte.

A barista cat sits primly beside a tipped mug and presents the spill as
latte art.  Pure-stdlib vector-style rasterizer, supersampled 2x, writes a
1024x1024 PNG to /output/entry.png (or argv[1] when given, for local checks).
"""
import math
import os
import struct
import sys
import zlib

S = 2                 # supersampling factor
W = 1024 * S
H = 1024 * S


def C(hexstr):
    h = hexstr.lstrip('#')
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)

    def span(self, y, x0, x1, col):
        if y < 0 or y >= H:
            return
        x0 = max(0, int(round(x0)))
        x1 = min(W - 1, int(round(x1)))
        if x1 < x0:
            return
        i = (y * W + x0) * 3
        self.px[i:i + (x1 - x0 + 1) * 3] = bytes(col) * (x1 - x0 + 1)

    def rect(self, x, y, w, h, col):
        for yy in range(int(y * S), int((y + h) * S)):
            self.span(yy, x * S, (x + w) * S - 1, col)

    def vgrad(self, x, y, w, h, top, bottom):
        rows = int(h * S)
        for r in range(rows):
            col = mix(top, bottom, r / max(1, rows - 1))
            self.span(int(y * S) + r, x * S, (x + w) * S - 1, col)

    def ellipse(self, cx, cy, rx, ry, col):
        cx, cy, rx, ry = cx * S, cy * S, rx * S, ry * S
        for yy in range(int(cy - ry), int(cy + ry) + 1):
            t = (yy - cy) / ry
            if abs(t) > 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            self.span(yy, cx - dx, cx + dx, col)

    def ring(self, cx, cy, rx, ry, width, col):
        cx, cy, rx, ry = cx * S, cy * S, rx * S, ry * S
        wdt = width * S
        for yy in range(int(cy - ry), int(cy + ry) + 1):
            t = (yy - cy) / ry
            if abs(t) > 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            ti = (yy - cy) / max(1.0, ry - wdt)
            if abs(ti) < 1:
                dxi = (rx - wdt) * math.sqrt(1 - ti * ti)
                self.span(yy, cx - dx, cx - dxi, col)
                self.span(yy, cx + dxi, cx + dx, col)
            else:
                self.span(yy, cx - dx, cx + dx, col)

    def poly(self, pts, col):
        pts = [(x * S, y * S) for x, y in pts]
        ys = [p[1] for p in pts]
        for yy in range(int(min(ys)), int(max(ys)) + 1):
            nodes = []
            n = len(pts)
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                if (y0 <= yy < y1) or (y1 <= yy < y0):
                    nodes.append(x0 + (yy - y0) * (x1 - x0) / (y1 - y0))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.span(yy, nodes[i], nodes[i + 1], col)

    def rounded(self, x, y, w, h, r, col):
        self.rect(x + r, y, w - 2 * r, h, col)
        self.rect(x, y + r, w, h - 2 * r, col)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.ellipse(cx, cy, r, r, col)

    def capsule(self, x0, y0, x1, y1, width, col):
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * width / 2, dx / length * width / 2
        self.poly([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny),
                   (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)], col)
        self.ellipse(x0, y0, width / 2, width / 2, col)
        self.ellipse(x1, y1, width / 2, width / 2, col)

    def bezier(self, p0, p1, p2, p3, width, col, steps=60):
        prev = p0
        for i in range(1, steps + 1):
            t = i / steps
            u = 1 - t
            x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
            y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
            self.capsule(prev[0], prev[1], x, y, width, col)
            prev = (x, y)

    def blob(self, cx, cy, rx, ry, wobble, col, seed=0.0):
        pts = []
        for i in range(72):
            a = i / 72 * 2 * math.pi
            r = 1 + wobble * math.sin(3 * a + seed) + wobble * 0.6 * math.sin(5 * a + seed * 2)
            pts.append((cx + rx * r * math.cos(a), cy + ry * r * math.sin(a)))
        self.poly(pts, col)

    def rellipse(self, cx, cy, rx, ry, angle_deg, col):
        a = math.radians(angle_deg)
        pts = []
        for i in range(72):
            t = i / 72 * 2 * math.pi
            x, y = rx * math.cos(t), ry * math.sin(t)
            pts.append((cx + x * math.cos(a) - y * math.sin(a),
                        cy + x * math.sin(a) + y * math.cos(a)))
        self.poly(pts, col)

    def heart(self, cx, cy, size, squash, col):
        pts = []
        for i in range(80):
            t = i / 80 * 2 * math.pi
            x = 16 * math.sin(t) ** 3
            y = (13 * math.cos(t) - 5 * math.cos(2 * t)
                 - 2 * math.cos(3 * t) - math.cos(4 * t))
            pts.append((cx + x * size / 16, cy - y * size / 16 * squash))
        self.poly(pts, col)


def draw(cv):
    # ---- cafe backdrop -------------------------------------------------
    cv.vgrad(0, 0, 1024, 640, C('#173f3a'), C('#25655a'))          # teal wall
    # warm arch window glow behind the cat
    cv.ellipse(392, 400, 330, 360, C('#2c7263'))
    cv.ellipse(392, 400, 292, 324, C('#f2d492'))
    cv.ellipse(392, 400, 262, 296, C('#f7e3ae'))
    cv.ring(392, 400, 292, 324, 10, C('#2c7263'))                   # arch frame
    cv.capsule(392, 84, 392, 210, 12, C('#2c7263'))                 # short top mullion
    # hanging lamp, top right
    cv.capsule(858, 0, 858, 118, 7, C('#10251f'))
    cv.poly([(782, 196), (934, 196), (888, 112), (828, 112)], C('#e8a13c'))
    cv.ellipse(858, 200, 76, 16, C('#f6c453'))
    cv.ellipse(858, 214, 30, 20, C('#ffe9a8'))
    # chalk menu board with a cup doodle (no words: the gag is visual)
    cv.rounded(700, 252, 262, 196, 14, C('#6b4426'))
    cv.rounded(714, 266, 234, 168, 10, C('#22302c'))
    cv.poly([(786, 306), (862, 306), (852, 360), (796, 360)], C('#e9e2cf'))
    cv.bezier((862, 316), (892, 318), (892, 348), (856, 350), 7, C('#e9e2cf'))
    cv.heart(824, 336, 24, 1.0, C('#22302c'))
    cv.bezier((806, 296), (794, 280), (816, 272), (806, 258), 6, C('#cfc6ab'))
    cv.bezier((842, 296), (830, 280), (852, 272), (842, 258), 6, C('#cfc6ab'))
    for i, wdt in enumerate((150, 118, 136)):
        cv.rounded(744, 388 + i * 20, wdt, 7, 3, C('#8fa398'))
    # shelf with cups, top left
    cv.rect(56, 196, 210, 14, C('#6b4426'))
    for i, col in enumerate(('#e4572e', '#f2d492', '#7fb5a8')):
        x = 78 + i * 66
        cv.rounded(x, 150, 46, 46, 8, C(col))
        cv.ring(x + 52, 172, 13, 15, 7, C(col))

    # ---- table ----------------------------------------------------------
    cv.vgrad(0, 624, 1024, 400, C('#a9713f'), C('#7c4c26'))
    cv.rect(0, 624, 1024, 12, C('#c08a4e'))
    for i in range(5):                                              # plank seams
        y = 700 + i * 72
        cv.capsule(0, y, 1024, y - 26, 5, C('#8a5a30'))
    for x in (150, 470, 800):                                       # grain knots
        cv.ring(x, 930, 34, 10, 4, C('#8a5a30'))

    orange = C('#e8893a')
    orange_dark = C('#c96a24')
    cream = C('#fdf0d5')
    ink = C('#33241a')

    # soft shadows on the table
    cv.ellipse(392, 866, 268, 46, C('#8a5a30'))
    cv.ellipse(790, 838, 190, 34, C('#8a5a30'))

    # ---- tail curling round the front ----------------------------------
    cv.bezier((238, 780), (96, 820), (104, 916), (268, 916), 58, orange)
    cv.bezier((268, 916), (360, 916), (420, 892), (470, 884), 52, orange)
    for x, y in ((150, 872), (208, 902), (300, 908)):
        cv.capsule(x, y - 24, x + 16, y + 22, 15, orange_dark)
    cv.ellipse(478, 882, 34, 26, cream)                             # cream tail tip

    # ---- body -----------------------------------------------------------
    cv.ellipse(258, 788, 122, 108, orange)                          # haunches
    cv.ellipse(526, 788, 122, 108, orange)
    cv.ellipse(392, 686, 206, 238, orange)                          # torso
    cv.ellipse(392, 648, 128, 196, cream)                           # chest

    # apron
    teal = C('#1f7a6d')
    teal_dark = C('#175e53')
    cv.capsule(322, 520, 392, 584, 20, teal_dark)                   # neck straps
    cv.capsule(462, 520, 392, 584, 20, teal_dark)
    cv.poly([(306, 574), (478, 574), (540, 858), (244, 858)], teal)
    cv.poly([(306, 574), (478, 574), (492, 640), (292, 640)], teal_dark)
    cv.rounded(330, 742, 124, 92, 14, teal_dark)                    # pocket
    for i in range(7):                                              # stitching
        cv.capsule(340 + i * 18, 756, 350 + i * 18, 756, 4, C('#bfe3d8'))
    cv.heart(392, 692, 34, 1.0, cream)                              # apron emblem
    cv.ellipse(392, 584, 26, 18, teal_dark)                         # apron knot

    # front leg planted, paw down (the picture of innocence)
    cv.capsule(300, 690, 292, 842, 84, orange_dark)
    cv.capsule(292, 690, 284, 842, 76, orange)
    cv.ellipse(284, 856, 56, 34, orange)
    for dx in (-26, 0, 26):
        cv.capsule(284 + dx, 838, 284 + dx, 862, 5, orange_dark)
    # presenting arm, paw open above the spill like a proud barista
    cv.capsule(508, 652, 602, 688, 76, orange_dark)
    cv.capsule(500, 640, 596, 676, 66, orange)
    cv.rellipse(626, 684, 60, 40, -18, orange_dark)
    cv.rellipse(622, 678, 56, 37, -18, orange)
    cv.rellipse(636, 686, 34, 22, -18, cream)                       # paw pad side
    for dx in (-24, 0, 24):
        cv.capsule(622 + dx, 656, 630 + dx, 680, 5, orange_dark)

    # ---- head -----------------------------------------------------------
    cv.poly([(238, 300), (206, 128), (356, 196)], orange)           # ears
    cv.poly([(546, 300), (578, 128), (428, 196)], orange)
    cv.poly([(252, 272), (234, 168), (326, 212)], C('#f4a9a0'))
    cv.poly([(532, 272), (550, 168), (458, 212)], C('#f4a9a0'))
    cv.ellipse(392, 388, 218, 188, orange)
    cv.ellipse(392, 470, 132, 86, cream)                            # muzzle
    for dx in (-64, 0, 64):                                         # forehead stripes
        cv.capsule(392 + dx, 216, 392 + dx * 1.15, 268, 17, orange_dark)
    cv.capsule(196, 380, 248, 396, 15, orange_dark)                 # cheek stripes
    cv.capsule(588, 380, 536, 396, 15, orange_dark)
    # raised innocent brows
    cv.bezier((262, 318), (300, 292), (348, 292), (366, 314), 11, orange_dark)
    cv.bezier((418, 314), (436, 292), (484, 292), (522, 318), 11, orange_dark)
    # wide eyes, glancing at the viewer
    for cx in (316, 468):
        cv.ellipse(cx, 392, 50, 60, C('#ffffff'))
        cv.ellipse(cx, 396, 32, 45, C('#3d9970'))
        cv.ellipse(cx, 398, 16, 32, ink)
        cv.ellipse(cx - 12, 374, 11, 14, C('#ffffff'))
        cv.ellipse(cx + 14, 414, 6, 8, C('#ffffff'))
    cv.ellipse(268, 466, 34, 20, C('#f6b48a'))                      # blush
    cv.ellipse(516, 466, 34, 20, C('#f6b48a'))
    cv.poly([(368, 448), (416, 448), (392, 476)], C('#e56b7a'))     # nose
    cv.ring(392, 500, 17, 20, 7, ink)                               # tiny "o" mouth
    for side in (-1, 1):                                            # whiskers
        for i, dy in enumerate((-16, 4, 24)):
            cv.capsule(392 + side * 92, 466 + dy,
                       392 + side * 238, 448 + dy * 2.1, 5, C('#fff7e0'))

    # ---- the spill: latte art, apparently ------------------------------
    coffee = C('#4a2413')
    coffee_hi = C('#6e3a1c')
    cv.blob(652, 884, 238, 74, 0.10, coffee, seed=1.3)
    cv.blob(652, 880, 206, 60, 0.08, coffee_hi, seed=2.1)
    cv.heart(652, 888, 124, 0.58, cream)                            # rosetta heart
    cv.heart(652, 886, 94, 0.58, coffee_hi)
    cv.heart(652, 884, 64, 0.58, cream)
    cv.heart(652, 882, 36, 0.58, coffee_hi)
    cv.capsule(652, 852, 652, 922, 9, cream)                        # rosetta stem
    for x, y, r in ((428, 852, 15), (884, 846, 18), (922, 902, 12),
                    (472, 930, 11), (806, 942, 14)):
        cv.ellipse(x, y, r, r * 0.55, coffee)                       # droplets
    cv.bezier((540, 850), (590, 840), (640, 840), (686, 848), 7, C('#8a5326'))

    # ---- tipped mug ------------------------------------------------------
    coral = C('#e4572e')
    coral_dark = C('#c2431f')
    cv.bezier((892, 632), (982, 646), (986, 766), (904, 792), 34, coral)  # handle
    cv.poly([(706, 642), (892, 614), (914, 792), (724, 820)], coral)     # body
    cv.poly([(706, 642), (776, 632), (792, 812), (724, 820)], coral_dark)
    cv.rellipse(712, 730, 48, 94, -10, cream)                       # rim
    cv.rellipse(708, 730, 36, 80, -10, coffee)                      # coffee inside
    cv.rellipse(702, 694, 17, 36, -10, coffee_hi)
    cv.heart(836, 708, 40, 1.0, cream)                              # mug emblem
    cv.capsule(764, 644, 784, 800, 14, C('#f07b52'))                # highlight
    # last of the coffee still pouring out
    cv.poly([(692, 798), (720, 802), (702, 868), (678, 862)], coffee_hi)
    cv.ellipse(690, 868, 26, 11, coffee)
    # steam curls: freshly served
    steam = C('#f3e5c3')
    cv.bezier((700, 620), (668, 566), (724, 540), (692, 486), 11, steam)
    cv.bezier((556, 826), (532, 782), (574, 756), (552, 712), 9, steam)


def write_png(cv, path):
    out_w, out_h = W // S, H // S
    raw = bytearray()
    px = cv.px
    for y in range(out_h):
        raw.append(0)
        r0 = (2 * y) * W * 3
        r1 = (2 * y + 1) * W * 3
        for x in range(out_w):
            i0 = r0 + 6 * x
            i1 = r1 + 6 * x
            for ch in range(3):
                raw.append((px[i0 + ch] + px[i0 + 3 + ch]
                            + px[i1 + ch] + px[i1 + 3 + ch] + 2) // 4)

    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data
                + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

    png = (b'\x89PNG\r\n\x1a\n'
           + chunk(b'IHDR', struct.pack('>IIBBBBB', out_w, out_h, 8, 2, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(bytes(raw), 9))
           + chunk(b'IEND', b''))
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, 'wb') as fh:
        fh.write(png)
    return len(png)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else '/output/entry.png'
    cv = Canvas()
    draw(cv)
    size = write_png(cv, path)
    print(f'wrote {path}: 1024x1024, {size} bytes')


if __name__ == '__main__':
    main()
