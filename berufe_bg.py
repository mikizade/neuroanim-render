#!/usr/bin/env python3
"""Verlorene Berufe — kilidli fon kitabxanası (fixed background plates), sırf kod: PIL + numpy.

Hər fon 1920×1080 PNG kimi `assets/berufe/bg/`-də saxlanır və bütün epizodlarda təkrar istifadə olunur.
Palitra: #0B0D12 fon, amber #F5A524, buz #7DD3FC, kağız #F0E9D8.
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import anim_lab as A  # reuse night-village / Wasen / Galgenberg layers of the VB001 film
from style_lab import (  # noqa: E402
    W, H, PAPER, CREAM, AMBER, AMBER_L, ICE, clamp01, lerp,
    gradient, glow_at, glow_spr, _safe_composite,
)

BG_DIR = HERE / "assets" / "berufe" / "bg"


# ----------------------------------------------------------------------------
# shared helpers
# ----------------------------------------------------------------------------
def _stars(d, seed=42, n=140, ymax=620, alpha=225):
    rng = random.Random(seed)
    for _ in range(n):
        x, y = rng.uniform(0, W), rng.uniform(0, ymax * 0.92)
        r = rng.uniform(0.8, 2.3)
        a = rng.randint(90, alpha)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(228, 236, 248, a))


def _finish(img, grain=5.5, seed=3, vignette=True):
    if vignette:
        img.alpha_composite(A.vignette_spr())
    arr = np.asarray(img.convert("RGB"), dtype=np.float32)
    rng = np.random.default_rng(seed)
    noise = rng.normal(0, grain, (H, W, 1)).astype(np.float32)
    arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def _rays(img, source, angles, length=900, width=0.075, color=(255, 196, 120), alpha=16, blur=18):
    """Light shafts fanning from a source point (overlay RGBA, blurred)."""
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    sx, sy = source
    for ang in angles:
        a0, a1 = ang - width, ang + width
        p1 = (sx + math.cos(a0) * length, sy + math.sin(a0) * length)
        p2 = (sx + math.cos(a1) * length, sy + math.sin(a1) * length)
        d.polygon([(sx, sy), p1, p2], fill=color + (alpha,))
    ov = ov.filter(ImageFilter.GaussianBlur(blur))
    img.alpha_composite(ov)


def _soft_clouds(img, clouds, blur=13):
    """Soft layered cloud bands (blurred overlay); clouds = [(cx, cy, rx, ry, alpha, rgb), ...]."""
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for (cx, cy, rx, ry, col, a) in clouds:
        for k in range(3):
            sh = 1.0 - k * 0.24
            yo = k * ry * 0.55
            d.ellipse((cx - rx * sh, cy - ry * sh + yo, cx + rx * sh, cy + ry * sh + yo), fill=col + (a,))
    img.alpha_composite(ov.filter(ImageFilter.GaussianBlur(blur)))


def _reeds(d, x0, x1, y, n, seed=1, col=(8, 12, 18, 255), hmax=120):
    rng = random.Random(seed)
    for _ in range(n):
        x = rng.uniform(x0, x1)
        h = rng.uniform(hmax * 0.35, hmax)
        lean = rng.uniform(-26, 26)
        d.line([(x, y), (x + lean * 0.4, y - h * 0.6), (x + lean, y - h)], fill=col, width=rng.randint(2, 4),
               joint="curve")
        if rng.random() < 0.4:
            d.ellipse((x + lean - 5, y - h - 22, x + lean + 5, y - h + 2), fill=(24, 20, 16, 255))


def _trunk(d, x, base, top, w, col=(8, 12, 19, 255), lean=0.0, branches=4, seed=0):
    rng = random.Random(seed)
    pts = [(x - w / 2, base), (x + w / 2, base),
           (x + w * 0.32 + lean, top), (x - w * 0.32 + lean, top)]
    d.polygon(pts, fill=col)

    def branch(px, py, ang, ln, wd, depth):
        ex, ey = px + math.cos(ang) * ln, py - math.sin(ang) * ln
        d.line([(px, py), (ex, ey)], fill=col, width=max(1, int(wd)))
        if depth <= 0:
            return
        for k in range(2):
            da = rng.uniform(0.28, 0.62) * (1 if k == 0 else -1)
            branch(ex, ey, ang + da, ln * rng.uniform(0.55, 0.74), wd * 0.6, depth - 1)

    for i in range(branches):
        y = top + (base - top) * rng.uniform(0.08, 0.42)
        side = 1 if i % 2 == 0 else -1
        branch(x + side * w * 0.25, y, math.pi / 2 - side * rng.uniform(0.45, 0.95), rng.uniform(70, 130),
               max(3, w * 0.16), 3)


# ----------------------------------------------------------------------------
# 1. Dorf bei Nacht  (night village, no character — walk-cycle scenes spawn the puppet)
# ----------------------------------------------------------------------------
def bg_dorf_nacht():
    img = A.sky_base().copy()
    d = ImageDraw.Draw(img, "RGBA")
    _stars(d, n=110, ymax=700)
    ms = A.moon_spr()
    _safe_composite(img, ms, 1510 - ms.width // 2, 196 - ms.height // 2)
    glow_at(img, 1510, 196, 300, 0.22, (150, 182, 222))
    cb = A.cloud_band()
    img.alpha_composite(cb.crop((180, 0, 180 + W, cb.height)), (0, 120))

    img.alpha_composite(A.hills_layer().crop((60, 0, 60 + W, H)))
    img.alpha_composite(A.village_layer().crop((0, 0, W, H)))
    d = ImageDraw.Draw(img, "RGBA")
    for (x0, y0, x1, y1, ph, inten) in A._WINDOWS:
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if -20 < cx < W + 20:
            d.rectangle((x0, y0, x1, y1), fill=(255, 196, 104, int(228 * inten)))
            glow_at(img, cx, cy, 40, 0.22 * inten, (255, 178, 78))
    d = ImageDraw.Draw(img, "RGBA")
    mc = getattr(A.village_layer, "mill_c", None)
    if mc:
        cx, cy, mr = mc
        if 0 < cx < W:
            for k in range(8):
                a = k * math.pi / 4 + 0.2
                d.line([(cx, cy), (cx + math.cos(a) * mr, cy + math.sin(a) * mr)], fill=(9, 13, 21, 255), width=7)
                px_, py_ = cx + math.cos(a + 0.20) * mr * 0.86, cy + math.sin(a + 0.20) * mr * 0.86
                qx_, qy_ = cx + math.cos(a - 0.16) * mr * 0.5, cy + math.sin(a - 0.16) * mr * 0.5
                d.polygon([(cx + math.cos(a) * mr, cy + math.sin(a) * mr), (px_, py_), (qx_, qy_)],
                          fill=(9, 13, 21, 255))
            d.ellipse((cx - mr, cy - mr, cx + mr, cy + mr), outline=(9, 13, 21, 255), width=9)
            d.ellipse((cx - 12, cy - 12, cx + 12, cy + 12), fill=(9, 13, 21, 255))

    # chimney smoke (static rising column, blurred)
    sm = Image.new("RGBA", (W, 560), (0, 0, 0, 0))
    ds = ImageDraw.Draw(sm, "RGBA")
    for (cx0, cy0) in A._CHIMNEYS:
        if -40 < cx0 < W + 40:
            for k in range(18):
                life = k / 18.0
                yy = cy0 - 14 - life * 300
                xx = cx0 + 46 * life + 16 * math.sin(life * 6.0 + cx0 * 0.01)
                rr = 9 + life * 42
                ds.ellipse((xx - rr, yy - rr, xx + rr, yy + rr),
                           fill=(146, 168, 196, int((1 - life) ** 1.4 * 60 * min(1, life * 8))))
    _safe_composite(img, sm.filter(ImageFilter.GaussianBlur(6)), 0, 0)

    img.alpha_composite(A.trees_layer().crop((240, 0, 240 + W, H)))
    img.alpha_composite(A.ground_layer().crop((40, 0, 40 + W, H)))
    fb = A.fog_band()
    img.alpha_composite(fb.crop((500, 0, 500 + W, fb.height)).resize((W, 220), 1), (0, 700))
    img.alpha_composite(A.fore_layer().crop((160, 0, 160 + W, H)))
    return _finish(img, seed=11)


# ----------------------------------------------------------------------------
# 2. Dorf im Morgengrauen  (same village, cold dawn light, few windows lit)
# ----------------------------------------------------------------------------
def bg_dorf_morgen():
    img = gradient((22, 36, 58), (214, 170, 122), (96, 112, 136), 0.62, w=W, h=H).convert("RGBA")
    glow_at(img, 420, 700, 520, 0.42, (255, 206, 150))
    glow_at(img, 420, 700, 150, 0.55, (255, 232, 196))
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse((372, 652, 468, 748), fill=(255, 240, 212, 235))
    # thin warm clouds (soft)
    _soft_clouds(img, [(760, 250, 300, 15, (240, 196, 150), 42), (1280, 330, 360, 17, (240, 196, 150), 38),
                       (1660, 200, 240, 12, (240, 196, 150), 34), (1040, 480, 320, 10, (240, 196, 150), 32)])
    img.alpha_composite(A.hills_layer().crop((300, 0, 300 + W, H)))
    img.alpha_composite(A.village_layer().crop((240, 0, 240 + W, H)))
    d = ImageDraw.Draw(img, "RGBA")
    for k, (x0, y0, x1, y1, ph, inten) in enumerate(A._WINDOWS):
        cx = x0 - 240
        if 0 < cx < W and k % 5 == 0:
            d.rectangle((cx, y0, cx + (x1 - x0), y1), fill=(255, 200, 110, 150))
    img.alpha_composite(A.trees_layer().crop((520, 0, 520 + W, H)))
    img.alpha_composite(A.ground_layer().crop((240, 0, 240 + W, H)))
    fb = A.fog_band()
    img.alpha_composite(fb.crop((900, 0, 900 + W, fb.height)).resize((W, 240), 1), (0, 690))
    img.alpha_composite(A.fore_layer().crop((800, 0, 800 + W, H)))
    return _finish(img, grain=5, seed=12)


# ----------------------------------------------------------------------------
# 3. Wasen  (Abdecker's yard outside the village: hut, boiling kettle, fire, crows)
# ----------------------------------------------------------------------------
def bg_wasen():
    tc = 1.3  # frozen instant
    img = A.sky_base().copy()
    d = ImageDraw.Draw(img, "RGBA")
    _stars(d, seed=7, n=120, ymax=640)
    ms = A.moon_spr()
    _safe_composite(img, ms, 420 - ms.width // 2, 214 - ms.height // 2)
    glow_at(img, 420, 214, 260, 0.20, (150, 182, 222))
    cb = A.cloud_band()
    img.alpha_composite(cb.crop((560, 0, 560 + W, cb.height)), (0, 96))
    img.alpha_composite(A.c_distant())
    d = ImageDraw.Draw(img, "RGBA")
    for (x, y, ph) in A._C_WINDOWS:
        d.rectangle((x - 3, y - 4, x + 3, y + 4), fill=(255, 196, 104, 228))
    for (x, y, ph) in A._C_WINDOWS[::3]:
        glow_at(img, x, y, 34, 0.28, (255, 178, 78))
    img.alpha_composite(A.c_treeline())
    img.alpha_composite(A.c_ground())
    fb = A.fog_band()
    img.alpha_composite(fb.crop((300, 0, 300 + W, fb.height)).resize((W, 220), 1), (0, 700))
    _safe_composite(img, A.c_props(), 0, 0)
    # hut windows
    for k, (x0, y0, x1, y1) in enumerate(A._C_HUT_WINDOWS):
        glow_at(img, (x0 + x1) / 2, (y0 + y1) / 2, 90, 0.34, (255, 170, 66))
    d = ImageDraw.Draw(img, "RGBA")
    for (x0, y0, x1, y1) in A._C_HUT_WINDOWS:
        d.rectangle((x0, y0, x1, y1), fill=(255, 188, 96, 232))
        d.line([((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1)], fill=(10, 14, 24, 255), width=5)
        d.line([(x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)], fill=(10, 14, 24, 255), width=5)
    # chimney smoke
    sm = Image.new("RGBA", (W, 560), (0, 0, 0, 0))
    ds = ImageDraw.Draw(sm, "RGBA")
    for k in range(18):
        life = k / 18.0
        yy = A.C_CHIMNEY[1] - 10 - life * 320
        xx = A.C_CHIMNEY[0] + 70 * life + 24 * math.sin(life * 5.5 + 0.4)
        rr = 10 + life * 46
        ds.ellipse((xx - rr, yy - rr, xx + rr, yy + rr),
                   fill=(146, 168, 196, int((1 - life) ** 1.5 * 64 * min(1.0, life * 8))))
    _safe_composite(img, sm.filter(ImageFilter.GaussianBlur(5)), 0, 0)
    # fire glow + flames under the kettle
    fx, fy = A.C_FIRE_X, A.C_FIRE_Y
    glow_at(img, fx, fy - 8, 280, 0.42, (255, 150, 52))
    glow_at(img, fx, fy - 18, 130, 0.55, (255, 178, 70))
    glow_at(img, fx, fy + 20, 380, 0.20, (255, 140, 50))
    d = ImageDraw.Draw(img, "RGBA")
    for k in range(7):
        ph = k * 1.31
        bx = fx - 66 + k * 22 + 4 * math.sin(tc * 3.1 + ph)
        hgt = 56 + 20 * math.sin(tc * 9.0 + ph) + 10 * math.sin(tc * 15.0 + ph * 2)
        sway = 10 * math.sin(tc * 6.0 + ph * 1.7)
        d.polygon([(bx - 12, 886), (bx + sway, 886 - hgt), (bx + 12, 886)], fill=(255, 150, 48, 210))
        d.polygon([(bx - 6, 886), (bx + sway * 0.6, 886 - hgt * 0.62), (bx + 6, 886)], fill=(255, 214, 120, 220))
    # kettle contents + bubbles
    d.ellipse((848, 748, 1012, 778), fill=(112, 66, 26, 255))
    for k in range(9):
        life = (tc * 0.85 + k * 0.113) % 1.0
        bx = 878 + (k * 37 % 110) + 6 * math.sin(tc * 2.0 + k * 0.9)
        by = 766 - life * 8
        br = 2.5 + life * 6.5
        if life < 0.82:
            d.ellipse((bx - br, by - br * 0.7, bx + br, by + br * 0.7), outline=(255, 196, 104, 190), width=2)
    # steam
    st = Image.new("RGBA", (W, 560), (0, 0, 0, 0))
    dst = ImageDraw.Draw(st, "RGBA")
    for k in range(26):
        life = (tc * 0.36 + k / 26.0) % 1.0
        yy = 762 - 30 - life * 330
        xx = fx + 70 * math.sin(k * 2.1) * life + 30 * math.sin(life * 5.0 + k * 0.7)
        rr = 10 + life * 52
        dst.ellipse((xx - rr, yy - rr, xx + rr, yy + rr),
                    fill=(206, 218, 234, int((1 - life) ** 1.4 * 70 * min(1.0, life * 8))))
    _safe_composite(img, st.filter(ImageFilter.GaussianBlur(8)), 0, 0)
    # hide on the drying frame (slight sway)
    d = ImageDraw.Draw(img, "RGBA")
    shear = 12.0 * math.sin(tc * 1.5)
    top = [(1268, 656), (1330, 662), (1392, 652), (1454, 654)]
    bot = [(1450, 830), (1408, 812), (1374, 842), (1338, 814), (1304, 840), (1270, 820)]

    def _sh(p):
        return (p[0] + shear * (p[1] - 650) / 190.0, p[1])

    d.polygon([_sh(p) for p in top] + [_sh(p) for p in bot], fill=(42, 34, 32, 255))
    d.line([_sh((1268, 656)), _sh((1268, 760)), _sh((1304, 840))], fill=(120, 146, 176, 110), width=3)
    d.line([_sh((1268, 656)), _sh((1454, 654))], fill=(86, 108, 138, 150), width=3)
    # crows circling
    d = ImageDraw.Draw(img, "RGBA")
    A._draw_flock(d, tc, A._C_FLOCK, cy_off=-20)
    # a few static snowflakes
    rng = random.Random(5)
    for _ in range(70):
        x, y, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(1.3, 3.0)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(232, 238, 248, rng.randint(90, 180)))
    return _finish(img, seed=13)


# ----------------------------------------------------------------------------
# 4. Galgenberg  (gallows hill, big moon, swinging rope, crows — no character)
# ----------------------------------------------------------------------------
def bg_galgenberg():
    td = 1.15
    img = A.sky_base().copy()
    d = ImageDraw.Draw(img, "RGBA")
    _stars(d, seed=21, n=150, ymax=800)
    dm = A.d_moon()
    _safe_composite(img, dm, 1240 - dm.width // 2, 330 - dm.height // 2)
    glow_at(img, 1240, 330, 380, 0.30, (150, 182, 222))
    cb = A.cloud_band()
    img.alpha_composite(cb.crop((400, 0, 400 + W, cb.height)), (0, 150))
    img.alpha_composite(A.hills_layer().crop((120, 0, 120 + W, H)))
    img.alpha_composite(A.d_hill())
    d = ImageDraw.Draw(img, "RGBA")
    wood = (6, 9, 15, 255)
    gx = A.GALLOWS_X
    top_y, base_y = 252.0, A._hill_y(gx) + 12
    d.polygon([(gx - 15, base_y), (gx - 11, top_y), (gx + 11, top_y), (gx + 15, base_y)], fill=wood)
    d.polygon([(gx - 150, top_y - 6), (gx + 150, top_y - 6), (gx + 150, top_y + 20), (gx - 150, top_y + 20)], fill=wood)
    d.polygon([(gx + 150, top_y - 10), (gx + 176, top_y + 2), (gx + 150, top_y + 24)], fill=wood)
    d.line([(gx, top_y + 96), (gx + 106, top_y + 22)], fill=wood, width=15)
    d.line([(gx, top_y + 80), (gx - 80, top_y + 20)], fill=wood, width=12)
    d.line([(gx + 11, top_y + 3), (gx + 14, base_y)], fill=(104, 128, 160, 150), width=3)
    d.line([(gx - 148, top_y - 4), (gx + 150, top_y - 4)], fill=(120, 146, 180, 165), width=3)
    piv_x, piv_y = gx + 58.0, top_y + 20.0
    ang = 0.10 * math.sin(td * 1.35) + 0.035 * math.sin(td * 2.1 + 1.0)
    rope_len = 196.0
    ex, ey = piv_x + math.sin(ang) * rope_len, piv_y + math.cos(ang) * rope_len
    rope_col = (176, 152, 110, 255)
    d.line([(piv_x, piv_y), (ex, ey)], fill=rope_col, width=6)
    d.line([(piv_x + 1, piv_y), (ex + 1, ey)], fill=(86, 74, 54, 200), width=2)
    d.ellipse((ex - 9, ey - 8, ex + 9, ey + 10), fill=rope_col)
    nx, ny = ex + math.sin(ang) * 26, ey + math.cos(ang) * 26
    d.ellipse((nx - 22, ny - 26, nx + 22, ny + 28), outline=rope_col, width=8)
    d.line([(ex, ey + 6), (nx + 2, ny - 22)], fill=rope_col, width=6)
    for (bx, by, sz, ph) in ((gx - 92, top_y - 8, 22, 0.3), (gx + 112, top_y - 8, 20, 2.2)):
        py = by - 2 * math.sin(td * 0.9 + ph)
        d.ellipse((bx - sz * 0.82, py - sz * 0.52, bx + sz * 0.62, py + sz * 0.42), fill=(5, 8, 14, 255))
        d.polygon([(bx - sz * 0.8, py - sz * 0.1), (bx - sz * 1.5, py + sz * 0.08), (bx - sz * 0.7, py + sz * 0.18)],
                  fill=(5, 8, 14, 255))
        hx, hy = bx + sz * 0.62 + 2 * math.sin(td * 2.1 + ph), py - sz * 0.42 + 2.5 * math.sin(td * 1.7 + ph)
        d.ellipse((hx - sz * 0.34, hy - sz * 0.32, hx + sz * 0.34, hy + sz * 0.32), fill=(5, 8, 14, 255))
        d.polygon([(hx + sz * 0.28, hy - sz * 0.05), (hx + sz * 0.86, hy + sz * 0.10), (hx + sz * 0.24, hy + sz * 0.20)],
                  fill=(5, 8, 14, 255))
    A._draw_flock(d, td, A._D_CROWS, cy_off=0)
    fb = A.fog_band()
    img.alpha_composite(fb.crop((500, 0, 500 + W, fb.height)).resize((W, 200), 1), (0, 780))
    d = ImageDraw.Draw(img, "RGBA")
    rng = random.Random(8)
    for _ in range(80):
        x, y, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(1.3, 3.2)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(232, 238, 248, rng.randint(80, 175)))
    return _finish(img, seed=14)


# ----------------------------------------------------------------------------
# 5. Wald  (forest at dusk — Köhler / Zeidler / hiding scenes)
# ----------------------------------------------------------------------------
def bg_wald():
    img = gradient((12, 24, 38), (86, 96, 86), (30, 46, 54), 0.60, w=W, h=H).convert("RGBA")
    glow_at(img, 600, 640, 620, 0.36, (255, 166, 74))
    glow_at(img, 600, 640, 260, 0.36, (255, 206, 132))
    # far misty trees
    d = ImageDraw.Draw(img, "RGBA")
    rng = random.Random(101)
    for _ in range(70):
        x = rng.uniform(-20, W + 20)
        top = rng.uniform(430, 640)
        w = rng.uniform(6, 16)
        col_t = (24, 36, 46, int(rng.uniform(170, 235)))
        d.polygon([(x - w, 790), (x - w * 0.3, top), (x + w * 0.3, top), (x + w, 790)], fill=col_t)
        for _b in range(3):
            by = top + rng.uniform(30, 150)
            d.line([(x, by), (x + rng.choice([-1, 1]) * rng.uniform(24, 60), by - rng.uniform(18, 46))],
                   fill=col_t, width=max(2, int(w * 0.3)))
        for _c in range(rng.randint(2, 4)):
            rr = rng.uniform(12, 30)
            cx_ = x + rng.uniform(-24, 24)
            cy_ = top - rng.uniform(-10, 70)
            d.ellipse((cx_ - rr, cy_ - rr * 0.8, cx_ + rr, cy_ + rr * 0.6), fill=(24, 36, 46, int(rng.uniform(100, 175))))
    fog = Image.new("RGBA", (W, 300), (0, 0, 0, 0))
    df = ImageDraw.Draw(fog, "RGBA")
    for _ in range(26):
        x, y, rx, ry = rng.uniform(0, W), rng.uniform(60, 240), rng.uniform(180, 420), rng.uniform(26, 60)
        df.ellipse((x - rx, y - ry, x + rx, y + ry), fill=(126, 146, 158, 26))
    img.alpha_composite(fog.filter(ImageFilter.GaussianBlur(18)), (0, 480))
    # light shafts from the low sun between trunks
    _rays(img, (600, 560), [math.radians(a) for a in (2, 14, 27, 40)], length=1300, width=0.055,
          color=(255, 190, 110), alpha=17, blur=22)
    # middle trunks
    d = ImageDraw.Draw(img, "RGBA")
    _trunk(d, 250, 880, 60, 62, seed=1, branches=5)
    _trunk(d, 520, 870, 20, 50, seed=2, branches=4, lean=-8)
    _trunk(d, 980, 870, 70, 74, seed=3, branches=5, lean=6)
    _trunk(d, 1330, 880, 40, 56, seed=4, branches=4)
    _trunk(d, 1660, 890, 100, 80, seed=5, branches=5, lean=-4)
    # forest floor
    top = [(x, 800 + 12 * math.sin(x / 190) + 5 * math.sin(x / 61 + 1.2)) for x in range(0, W + 1, 24)]
    d.polygon(top + [(W, H), (0, H)], fill=(10, 15, 22, 255))
    d.polygon([(x, y + 6) for x, y in top] + [(W, 870), (0, 870)], fill=(23, 30, 32, 230))
    # winding path catching the warm light
    d.polygon([(640, 820), (760, 814), (1180, 1080), (420, 1080)], fill=(38, 38, 36, 255))
    d.polygon([(688, 818), (736, 818), (820, 1080), (600, 1080)], fill=(64, 54, 42, 255))
    for (gx, gy, gw, a) in ((700, 1000, 150, 14), (650, 920, 90, 16), (720, 860, 50, 14)):
        d.ellipse((gx - gw, gy - gw * 0.08, gx + gw, gy + gw * 0.08), fill=(255, 178, 90, a))
    # grass and ferns
    for _ in range(160):
        gx = rng.uniform(0, W)
        gy = rng.uniform(815, 1070)
        gh = rng.uniform(10, 32) * (0.5 + (gy - 800) / 400)
        for _k in range(3):
            d.line([(gx, gy), (gx + rng.uniform(-14, 14), gy - gh * rng.uniform(0.6, 1.0))],
                   fill=(8, 13, 15, 235), width=rng.randint(2, 4))
    # foreground trunks framing the scene
    _trunk(d, 70, 1080, -40, 150, col=(5, 8, 12, 255), seed=6, branches=2)
    _trunk(d, 1870, 1080, -40, 130, col=(5, 8, 12, 255), seed=7, branches=2)
    fb = A.fog_band()
    img.alpha_composite(fb.crop((300, 0, 300 + W, fb.height)).resize((W, 190), 1), (0, 790))
    return _finish(img, seed=15)


# ----------------------------------------------------------------------------
# 6. Fluss  (river bank at dawn — Flößer / Treidler / fishing)
# ----------------------------------------------------------------------------
def bg_fluss():
    img = gradient((16, 30, 50), (226, 168, 112), (88, 104, 124), 0.58, w=W, h=H).convert("RGBA")
    glow_at(img, 1320, 560, 460, 0.44, (255, 200, 140))
    glow_at(img, 1320, 560, 120, 0.60, (255, 232, 190))
    d = ImageDraw.Draw(img, "RGBA")
    _soft_clouds(img, [(520, 230, 310, 14, (244, 200, 152), 38), (1020, 320, 370, 16, (244, 200, 152), 36),
                       (1640, 190, 250, 12, (244, 200, 152), 32)])
    d = ImageDraw.Draw(img, "RGBA")
    horizon = 590
    # far bank + hills
    d.polygon([(0, horizon), (0, 548)] + [(x, 548 + 12 * math.sin(x / 300 + 0.6) + 6 * math.sin(x / 90))
                                          for x in range(0, W + 1, 30)] + [(W, horizon)],
              fill=(28, 38, 52, 255))
    rng = random.Random(31)
    d.polygon([(0, horizon)] + [(x, 560 + 14 * math.sin(x / 210 + 1.2)) for x in range(0, W + 1, 24)] + [(W, horizon)],
              fill=(16, 24, 34, 255))
    for _ in range(70):
        x = rng.uniform(0, W)
        th = rng.uniform(12, 40)
        d.polygon([(x - 2, horizon - 6), (x, horizon - 6 - th), (x + 2, horizon - 6)], fill=(14, 22, 32, 255))
    # river surface
    d.rectangle((0, horizon, W, 900), fill=(26, 38, 54, 255))
    for k in range(64):
        y = horizon + (k / 64.0) ** 1.5 * 310
        alpha = int(26 + 34 * (k / 64.0))
        d.line([(0, y), (W, y)], fill=(52, 72, 96, alpha), width=2)
    # sun reflection column
    for k in range(46):
        y = horizon + 6 + (k / 46.0) ** 1.35 * 300
        half = 10 + (y - horizon) * 0.42
        jitter = 16 * math.sin(k * 1.7)
        a = int(165 * (1 - k / 52.0))
        d.line([(1320 + jitter - half, y), (1320 + jitter + half, y)], fill=(255, 206, 140, a), width=4)
        if k % 3 == 0:
            d.line([(1320 - jitter - half * 0.6, y + 5), (1320 - jitter + half * 0.6, y + 5)],
                   fill=(255, 232, 190, int(a * 0.6)), width=2)
    # near bank
    top = [(x, 838 + 16 * math.sin(x / 230 + 0.4) + 6 * math.sin(x / 70)) for x in range(0, W + 1, 24)]
    d.polygon(top + [(W, H), (0, H)], fill=(11, 16, 23, 255))
    d.polygon([(x, y + 5) for x, y in top] + [(W, 862)] + [(0, 862)], fill=(24, 32, 34, 255))
    # jetty (right) with punt
    wood = (12, 15, 20, 255)
    d.polygon([(1180, 900), (W, 878), (W, 912), (1180, 936)], fill=(20, 24, 30, 255))
    for px_ in (1230, 1420, 1620, 1820):
        d.line([(px_, 912 - (px_ - 1180) * 0.035), (px_, 990)], fill=wood, width=16)
    d.line([(1180, 902), (W, 880)], fill=(118, 140, 168, 120), width=3)
    # rafts / logs moored by the bank (Flößer motif)
    for (rx, ry, rl) in ((90, 940, 420), (150, 990, 360)):
        d.rounded_rectangle((rx, ry, rx + rl, ry + 34), radius=17, fill=(17, 20, 26, 255))
        d.ellipse((rx + rl - 26, ry, rx + rl + 8, ry + 34), fill=(38, 34, 30, 255))
        d.line([(rx + 12, ry + 5), (rx + rl - 30, ry + 5)], fill=(72, 90, 112, 100), width=3)
    for k in range(3):
        rx = 470 + k * 130
        d.line([(rx, 948), (rx + 360, 930)], fill=(9, 11, 16, 255), width=12)
    # willow on the left
    d.line([(230, 860), (250, 640), (235, 520)], fill=(9, 12, 17, 255), width=26)
    for k in range(22):
        bx = 120 + k * 16 + rng.uniform(-8, 8)
        by = 500 + rng.uniform(-20, 30)
        ln = rng.uniform(180, 340)
        d.line([(bx, by), (bx + rng.uniform(-18, 18), by + ln)], fill=(9, 13, 19, 255), width=3)
    # reeds
    _reeds(d, 1050, 1220, 900, 34, seed=4, hmax=150)
    _reeds(d, 0, 200, 890, 22, seed=5, hmax=160)
    fb = A.fog_band()
    img.alpha_composite(fb.crop((700, 0, 700 + W, fb.height)).resize((W, 180), 1), (0, 600))
    return _finish(img, seed=16)


# ----------------------------------------------------------------------------
# 7. Hof  (farmyard at dawn — peasant scenes, Bauernhof)
# ----------------------------------------------------------------------------
def bg_hof():
    img = gradient((22, 36, 58), (210, 168, 124), (98, 112, 134), 0.62, w=W, h=H).convert("RGBA")
    glow_at(img, 380, 650, 440, 0.40, (255, 206, 150))
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse((336, 608, 424, 696), fill=(255, 240, 212, 230))
    _soft_clouds(img, [(820, 230, 320, 14, (244, 200, 152), 40), (1420, 300, 340, 16, (244, 200, 152), 34),
                       (1720, 190, 240, 12, (244, 200, 152), 30)])
    d = ImageDraw.Draw(img, "RGBA")
    # far hills + tree line
    pts = [(x, 600 + 18 * math.sin(x / 260 + 0.7) + 8 * math.sin(x / 80)) for x in range(0, W + 1, 30)]
    d.polygon(pts + [(W, 820), (0, 820)], fill=(34, 44, 60, 255))
    rng = random.Random(41)
    for _ in range(60):
        x = rng.uniform(0, W)
        th = rng.uniform(20, 56)
        d.polygon([(x - th * 0.3, 704), (x, 704 - th), (x + th * 0.3, 704)], fill=(20, 28, 40, 255))
    # ground / yard
    d.rectangle((0, 704, W, H), fill=(24, 28, 36, 255))
    top = [(x, 840 + 10 * math.sin(x / 240)) for x in range(0, W + 1, 30)]
    d.polygon(top + [(W, H), (0, H)], fill=(20, 24, 31, 255))
    d.polygon([(560, 850), (760, 846), (1180, 1080), (260, 1080)], fill=(48, 44, 42, 255))
    d.polygon([(620, 848), (720, 848), (980, 1080), (560, 1080)], fill=(70, 60, 50, 255))
    # farmhouse (left)
    wall = (16, 20, 28, 255)
    d.rectangle((150, 610, 610, 862), fill=wall)
    d.polygon([(96, 622), (380, 452), (664, 622)], fill=(10, 13, 20, 255))
    d.line([(96, 620), (380, 450), (664, 620)], fill=(118, 140, 168, 170), width=4)
    for x in range(180, 600, 46):
        d.line([(x, 620), (x, 850)], fill=(8, 11, 17, 200), width=3)
    d.rectangle((548, 486, 592, 570), fill=(11, 15, 23, 255))
    for (wx, wy) in ((230, 690), (470, 686)):
        d.rectangle((wx, wy, wx + 62, wy + 74), fill=(255, 190, 102, 225))
        d.line([(wx + 31, wy), (wx + 31, wy + 74)], fill=wall, width=5)
        d.line([(wx, wy + 37), (wx + 62, wy + 37)], fill=wall, width=5)
        glow_at(img, wx + 31, wy + 37, 76, 0.30, (255, 170, 66))
    d.rectangle((372, 712, 450, 860), fill=(6, 8, 13, 255))
    d.line([(372, 712), (450, 712)], fill=(52, 66, 90, 255), width=5)
    # barn (right)
    d.rectangle((1070, 590, 1800, 880), fill=(14, 18, 26, 255))
    d.polygon([(1000, 606), (1432, 372), (1868, 606)], fill=(9, 12, 19, 255))
    d.line([(1000, 604), (1432, 370), (1868, 604)], fill=(118, 140, 168, 160), width=4)
    for k in range(10):
        x = 1090 + k * 78
        d.line([(x, 606), (x + 8, 870)], fill=(8, 11, 17, 190), width=3)
    d.rectangle((1280, 650, 1500, 878), fill=(5, 7, 12, 255))
    d.polygon([(1280, 650), (1390, 600), (1500, 650)], fill=(7, 10, 16, 255))
    glow_at(img, 1390, 800, 150, 0.20, (255, 168, 70))
    d.polygon([(1300, 878), (1330, 790), (1450, 790), (1480, 878)], fill=(66, 52, 32, 255))
    for k in range(8):
        d.line([(1318 + k * 20, 800), (1312 + k * 22, 876)], fill=(120, 96, 54, 190), width=3)
    d.rectangle((1408, 500, 1486, 552), fill=(255, 190, 102, 190))
    # haystack beside the well
    d.polygon([(700, 860), (742, 730), (806, 690), (870, 730), (906, 860)], fill=(30, 28, 26, 255))
    for k in range(9):
        d.line([(720 + k * 6, 740 + k * 12), (890 - k * 4, 744 + k * 12)], fill=(64, 54, 36, 200), width=2)
    # well (center)
    d.rectangle((930, 760, 1010, 862), fill=(24, 28, 36, 255))
    d.ellipse((914, 742, 1026, 786), fill=(38, 44, 56, 255))
    d.ellipse((934, 750, 1006, 776), fill=(8, 11, 17, 255))
    d.line([(936, 760), (940, 610)], fill=(12, 16, 24, 255), width=9)
    d.line([(1004, 760), (1000, 610)], fill=(12, 16, 24, 255), width=9)
    d.polygon([(906, 616), (970, 556), (1034, 616)], fill=(9, 12, 19, 255))
    d.line([(906, 616), (970, 556), (1034, 616)], fill=(118, 140, 168, 150), width=3)
    # fence foreground
    for k in range(11):
        x = 60 + k * 178
        d.line([(x, 892), (x + 4, 1000)], fill=(10, 13, 20, 255), width=12)
    d.line([(0, 918), (W, 902)], fill=(10, 13, 20, 255), width=9)
    d.line([(0, 966), (W, 950)], fill=(10, 13, 20, 255), width=9)
    d.line([(0, 916), (W, 900)], fill=(96, 116, 144, 120), width=2)
    # chickens
    for (cx, cy, s) in ((1140, 960, 1.0), (1220, 990, 0.85), (560, 930, 0.9)):
        d.ellipse((cx - 16 * s, cy - 14 * s, cx + 16 * s, cy + 10 * s), fill=(9, 11, 16, 255))
        d.ellipse((cx + 10 * s, cy - 28 * s, cx + 28 * s, cy - 10 * s), fill=(9, 11, 16, 255))
        d.line([(cx + 26 * s, cy - 20 * s), (cx + 36 * s, cy - 17 * s)], fill=(9, 11, 16, 255), width=4)
        d.line([(cx - 4 * s, cy + 8 * s), (cx - 4 * s, cy + 22 * s)], fill=(9, 11, 16, 255), width=3)
        d.line([(cx + 6 * s, cy + 8 * s), (cx + 6 * s, cy + 22 * s)], fill=(9, 11, 16, 255), width=3)
    # chimney smoke
    sm = Image.new("RGBA", (W, 520), (0, 0, 0, 0))
    ds = ImageDraw.Draw(sm, "RGBA")
    for k in range(16):
        life = k / 16.0
        yy = 480 - life * 300
        xx = 568 + 80 * life + 22 * math.sin(life * 5 + 0.6)
        rr = 10 + life * 44
        ds.ellipse((xx - rr, yy - rr, xx + rr, yy + rr), fill=(150, 170, 196, int((1 - life) ** 1.4 * 56 * min(1, life * 8))))
    _safe_composite(img, sm.filter(ImageFilter.GaussianBlur(6)), 0, 0)
    fb = A.fog_band()
    img.alpha_composite(fb.crop((400, 0, 400 + W, fb.height)).resize((W, 180), 1), (0, 690))
    return _finish(img, grain=5, seed=17)


# ----------------------------------------------------------------------------
# 8. Markt  (market square in a small town — Gaukler / Händler / Schultheiß)
# ----------------------------------------------------------------------------
def bg_markt():
    img = gradient((28, 44, 72), (196, 166, 134), (92, 104, 124), 0.60, w=W, h=H).convert("RGBA")
    glow_at(img, 1460, 470, 460, 0.34, (255, 202, 140))
    d = ImageDraw.Draw(img, "RGBA")
    _soft_clouds(img, [(420, 210, 320, 14, (244, 204, 160), 36), (1040, 290, 360, 16, (244, 204, 160), 32),
                       (1720, 170, 240, 11, (244, 204, 160), 28)])
    d = ImageDraw.Draw(img, "RGBA")
    horizon = 610
    rng = random.Random(52)
    # back row: gabled town houses
    x = -30
    i = 0
    while x < W + 40:
        w = rng.uniform(140, 220)
        h = rng.uniform(170, 270)
        col = (rng.randint(16, 24), rng.randint(22, 32), rng.randint(34, 46), 255)
        top = horizon - h
        d.rectangle((x, top, x + w, horizon + 10), fill=col)
        roof = rng.uniform(70, 120)
        # stepped / simple gable
        if i % 3 == 0:
            d.polygon([(x - 12, top), (x + w * 0.5, top - roof), (x + w + 12, top)], fill=col)
        else:
            d.polygon([(x - 10, top), (x + 16, top - roof), (x + w - 16, top - roof), (x + w + 10, top)], fill=col)
        for wy in range(int(top) + 36, horizon - 40, 62):
            for wx in range(int(x) + 30, int(x + w) - 30, 52):
                if rng.random() < 0.62:
                    lit = rng.random() < 0.25
                    d.rectangle((wx, wy, wx + 24, wy + 34),
                               fill=(255, 196, 108, 215) if lit else (10, 14, 23, 230))
        if i % 4 == 1:
            # shop sign bracket
            d.line([(x + w * 0.5, top + 70), (x + w * 0.5 + 70, top + 70)], fill=(8, 11, 18, 255), width=6)
            d.rectangle((x + w * 0.5 + 46, top + 72, x + w * 0.5 + 88, top + 112), fill=(24, 30, 42, 255))
            d.rectangle((x + w * 0.5 + 54, top + 84, x + w * 0.5 + 80, top + 100), fill=(245, 165, 36, 210))
        x += w + rng.uniform(4, 16)
        i += 1
    # church tower on the right
    d.rectangle((1540, 250, 1668, horizon + 10), fill=(15, 21, 32, 255))
    d.polygon([(1528, 250), (1604, 110), (1680, 250)], fill=(12, 17, 27, 255))
    d.line([(1604, 110), (1604, 70)], fill=(12, 17, 27, 255), width=6)
    d.ellipse((1590, 330, 1618, 386), outline=(255, 200, 116, 190), width=5)
    d.line([(1604, 340), (1604, 362), (1616, 370)], fill=(255, 200, 116, 190), width=4)
    # town hall arcade (left-center)
    d.rectangle((560, 430, 1020, horizon + 10), fill=(18, 24, 36, 255))
    d.polygon([(536, 432), (790, 330), (1044, 432)], fill=(12, 16, 26, 255))
    for ax in range(590, 990, 86):
        d.rectangle((ax, 500, ax + 56, horizon), fill=(8, 11, 18, 255))
        d.ellipse((ax, 470, ax + 56, 540), fill=(8, 11, 18, 255))
    # square
    d.rectangle((0, horizon, W, H), fill=(36, 40, 50, 255))
    arr = np.asarray(img.convert("RGB"), dtype=np.float32)
    yy = np.arange(H, dtype=np.float32)[:, None]
    t = np.clip((yy - horizon) / (H - horizon), 0, 1)
    arr = np.clip(arr + (t[..., None] ** 1.4) * 10 - 8, 0, 255)
    img = Image.fromarray(arr.astype(np.uint8), "RGB").convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")
    for row in range(16):
        y = horizon + (row / 15.0) ** 1.7 * 460
        step = 26 + row * 7
        off = (row % 2) * step * 0.5
        for x in range(-int(off), W + step, step):
            d.arc((x, y - step * 0.10, x + step, y + step * 0.30), 200, 340, fill=(70, 78, 94, 90), width=2)
    glow_at(img, 1460, 620, 360, 0.16, (255, 196, 130))
    d = ImageDraw.Draw(img, "RGBA")

    def stall(x0, x1, top_y, counter_y, awn_cols, goods):
        w = x1 - x0
        # posts
        for px_ in (x0 + 14, x1 - 14):
            d.line([(px_, top_y + 26), (px_, counter_y + 120)], fill=(12, 16, 24, 255), width=12)
        # awning stripes
        n = 7
        for k in range(n):
            xa = x0 + w * k / n
            xb = x0 + w * (k + 1) / n
            d.polygon([(xa, top_y - 26), (xb, top_y - 26), (xb + 18, top_y + 34), (xa + 18, top_y + 34)],
                      fill=awn_cols[k % 2])
        d.line([(x0, top_y - 26), (x1, top_y - 26)], fill=(14, 18, 26, 255), width=8)
        # table
        d.rectangle((x0 + 4, counter_y, x1 - 4, counter_y + 26), fill=(40, 32, 26, 255))
        d.rectangle((x0 + 14, counter_y + 26, x1 - 14, counter_y + 36), fill=(20, 16, 14, 255))
        d.line([(x0 + 4, counter_y + 2), (x1 - 4, counter_y + 2)], fill=(120, 106, 84, 150), width=3)
        # goods
        for k, kind in enumerate(goods):
            gx = x0 + 46 + k * (w - 92) / max(1, len(goods) - 1)
            gy = counter_y - 2
            if kind == "loaf":
                for j in range(3):
                    d.ellipse((gx - 30 + j * 16, gy - 30, gx - 2 + j * 16, gy - 4), fill=(74, 54, 32, 255))
                    d.arc((gx - 30 + j * 16, gy - 30, gx - 2 + j * 16, gy - 4), 200, 260, fill=(150, 112, 64, 200), width=2)
            elif kind == "pot":
                d.polygon([(gx - 26, gy - 44), (gx + 26, gy - 44), (gx + 18, gy), (gx - 18, gy)], fill=(32, 36, 46, 255))
                d.ellipse((gx - 28, gy - 52, gx + 28, gy - 36), fill=(20, 24, 32, 255))
                d.arc((gx - 24, gy - 48, gx + 24, gy - 32), 190, 290, fill=(140, 160, 190, 150), width=2)
            elif kind == "cabbage":
                for j, (dx, dy) in enumerate(((-26, 0), (0, -8), (26, 0), (0, 10))):
                    d.ellipse((gx + dx - 22, gy + dy - 22, gx + dx + 22, gy + dy + 2), fill=(30, 48, 38, 255))
                    d.arc((gx + dx - 20, gy + dy - 20, gx + dx + 20, gy + dy), 210, 300, fill=(72, 104, 80, 170), width=2)
            elif kind == "sack":
                d.ellipse((gx - 30, gy - 58, gx + 30, gy + 2), fill=(46, 40, 34, 255))
                d.polygon([(gx - 14, gy - 54), (gx + 14, gy - 54), (gx + 8, gy - 76), (gx - 8, gy - 76)], fill=(36, 31, 27, 255))
            elif kind == "jug":
                d.rectangle((gx - 12, gy - 54, gx + 12, gy), fill=(38, 36, 44, 255))
                d.ellipse((gx - 14, gy - 62, gx + 14, gy - 46), fill=(22, 24, 32, 255))
                d.arc((gx + 8, gy - 44, gx + 30, gy - 14), 280, 100, fill=(38, 36, 44, 255), width=6)
        # hanging lantern under awning
        lx = x1 - 40
        d.line([(lx, top_y + 30), (lx, top_y + 70)], fill=(10, 13, 20, 255), width=4)
        d.rectangle((lx - 9, top_y + 70, lx + 9, top_y + 98), fill=(255, 188, 96, 230))
        glow_at(img, lx, top_y + 84, 56, 0.30, (255, 170, 66))

    d = ImageDraw.Draw(img, "RGBA")
    cream = (196, 176, 132, 255)
    stall(150, 580, 560, 720, [(176, 118, 44, 255), cream], ["loaf", "sack", "loaf", "cabbage"])
    stall(700, 1090, 520, 660, [(58, 86, 112, 255), (154, 160, 162, 255)], ["pot", "jug", "pot", "cabbage"])
    stall(1310, 1790, 580, 740, [(176, 118, 44, 255), cream], ["cabbage", "loaf", "sack", "pot", "jug"])
    # central well (front)
    d.ellipse((760, 900, 1100, 1010), fill=(46, 50, 60, 255))
    d.ellipse((760, 860, 1100, 970), fill=(62, 68, 82, 255))
    d.ellipse((792, 874, 1068, 952), fill=(10, 14, 22, 255))
    d.arc((760, 860, 1100, 970), 190, 300, fill=(140, 156, 180, 120), width=3)
    d.line([(806, 880), (806, 700)], fill=(12, 16, 24, 255), width=12)
    d.line([(1054, 880), (1054, 700)], fill=(12, 16, 24, 255), width=12)
    d.polygon([(772, 706), (930, 628), (1088, 706)], fill=(10, 14, 22, 255))
    d.line([(772, 706), (930, 628), (1088, 706)], fill=(120, 140, 168, 150), width=3)
    d.line([(930, 700), (930, 790)], fill=(22, 20, 18, 255), width=4)
    d.rounded_rectangle((910, 790, 950, 826), radius=4, fill=(30, 26, 22, 255))
    # barrels + crates at the edges
    for (bx, bw, bh, by) in ((40, 96, 130, 990), (1390, 84, 112, 1040), (1790, 104, 140, 1010)):
        d.rounded_rectangle((bx, by - bh, bx + bw, by), radius=10, fill=(22, 18, 16, 255))
        for hh in (0.25, 0.75):
            d.line([(bx + 3, by - bh * hh), (bx + bw - 3, by - bh * hh)], fill=(52, 44, 36, 255), width=6)
        d.line([(bx + 10, by - bh + 6), (bx + 10, by - 8)], fill=(120, 140, 168, 70), width=3)
    d.rectangle((1560, 960, 1700, 1050), fill=(28, 24, 20, 255))
    d.line([(1560, 960), (1700, 960)], fill=(86, 72, 52, 160), width=3)
    d.line([(1630, 960), (1630, 1050)], fill=(14, 12, 10, 255), width=4)
    # pennant string
    xs = list(range(520, 1080, 20))
    ys = [360 + 70 * math.sin((x - 520) / 560 * math.pi) for x in xs]
    d.line(list(zip(xs, ys)), fill=(14, 18, 26, 220), width=3)
    for k in range(0, len(xs) - 1, 2):
        px_, py_ = xs[k], ys[k]
        d.polygon([(px_, py_), (px_ + 18, py_ + 4), (px_ + 8, py_ + 30)],
                  fill=(176, 118, 44, 235) if (k // 2) % 2 == 0 else (170, 160, 140, 225))
    # pigeons
    for (cx, cy) in ((520, 900), (1180, 980), (320, 1040)):
        d.ellipse((cx - 14, cy - 10, cx + 12, cy + 6), fill=(16, 20, 28, 255))
        d.ellipse((cx + 6, cy - 20, cx + 20, cy - 8), fill=(16, 20, 28, 255))
        d.line([(cx - 2, cy + 5), (cx - 2, cy + 14)], fill=(16, 20, 28, 255), width=2)
    return _finish(img, grain=5, seed=18)


# ----------------------------------------------------------------------------
# 9. Amtsstube  (official's room: table, candle, papers, seal, shelf, window)
# ----------------------------------------------------------------------------
def bg_amt_stube():
    img = gradient((24, 29, 40), (13, 16, 25), w=W, h=H).convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")
    # wall planks
    for x in range(0, W + 1, 136):
        d.line([(x, 0), (x, 760)], fill=(8, 11, 18, 150), width=4)
        d.line([(x + 5, 0), (x + 5, 760)], fill=(44, 54, 74, 50), width=2)
    # wainscot band
    d.rectangle((0, 700, W, 790), fill=(15, 19, 28, 255))
    d.line([(0, 700), (W, 700)], fill=(46, 58, 80, 200), width=4)
    for x in range(40, W, 300):
        d.rectangle((x, 720, x + 250, 776), outline=(34, 42, 58, 230), width=3)
    # window (left) with cool light
    wx0, wy0, wx1, wy1 = 210, 120, 540, 500
    d.rectangle((wx0 - 18, wy0 - 18, wx1 + 18, wy1 + 18), fill=(10, 13, 20, 255))
    sky = gradient((52, 78, 112), (150, 164, 170), None, 0.5, w=wx1 - wx0, h=wy1 - wy0)
    img.paste(sky, (wx0, wy0))
    d = ImageDraw.Draw(img, "RGBA")
    for gx in range(wx0, wx1 + 1, (wx1 - wx0) // 3):
        d.line([(gx, wy0), (gx, wy1)], fill=(10, 13, 20, 255), width=8)
    for gy in range(wy0, wy1 + 1, (wy1 - wy0) // 4):
        d.line([(wx0, gy), (wx1, gy)], fill=(10, 13, 20, 255), width=8)
    d.rectangle((wx0 - 26, wy1 + 10, wx1 + 26, wy1 + 34), fill=(17, 21, 30, 255))
    glow_at(img, (wx0 + wx1) / 2, (wy0 + wy1) / 2, 260, 0.22, (150, 186, 226))
    _rays(img, ((wx0 + wx1) / 2, (wy0 + wy1) / 2), [0.55, 0.72, 0.9], length=1200, width=0.06,
          color=(164, 196, 228), alpha=17, blur=16)
    d = ImageDraw.Draw(img, "RGBA")
    # wall map / framed plan (center-right)
    fx0, fy0, fx1, fy1 = 880, 150, 1200, 430
    d.rectangle((fx0 - 14, fy0 - 14, fx1 + 14, fy1 + 14), fill=(12, 16, 24, 255))
    d.rectangle((fx0, fy0, fx1, fy1), fill=(120, 110, 92, 255))
    d.rectangle((fx0, fy0, fx1, fy1), fill=(30, 34, 44, 70))
    rng = random.Random(61)
    for _ in range(7):
        pts = [(fx0 + 20, rng.uniform(fy0 + 20, fy1 - 20))]
        for k in range(1, 6):
            pts.append((fx0 + 20 + k * 52, pts[-1][1] + rng.uniform(-26, 26)))
        d.line(pts, fill=(36, 50, 72, 235), width=4, joint="curve")
    d.ellipse((fx1 - 60, fy0 + 30, fx1 - 12, fy0 + 78), outline=(196, 168, 110, 210), width=4)
    d.line([(fx1 - 36, fy0 + 40), (fx1 - 36, fy0 + 68)], fill=(196, 168, 110, 210), width=3)
    d.line([(fx1 - 36, fy0 + 54), (fx1 - 20, fy0 + 54)], fill=(196, 168, 110, 210), width=3)
    # shelf with books (right top)
    d.rectangle((1280, 310, 1820, 326), fill=(14, 18, 26, 255))
    d.rectangle((1280, 470, 1820, 486), fill=(14, 18, 26, 255))
    bookcols = [(92, 52, 44), (40, 54, 78), (66, 62, 44), (52, 40, 46), (34, 48, 56), (90, 70, 44)]
    bx = 1300
    i = 0
    while bx < 1780:
        bw = rng.randint(16, 34)
        bh = rng.randint(78, 128)
        col = bookcols[i % len(bookcols)]
        d.rectangle((bx, 310 - bh, bx + bw, 310), fill=col + (255,))
        d.line([(bx + 3, 310 - bh + 8), (bx + 3, 302)], fill=(220, 200, 160, 60), width=2)
        if i % 3 == 0:
            d.line([(bx, 310 - bh * 0.72), (bx + bw, 310 - bh * 0.72)], fill=(190, 166, 110, 170), width=3)
        bx += bw + rng.randint(2, 8)
        i += 1
        if i == 14:
            # glass flask gap
            d.ellipse((bx + 4, 260, bx + 42, 302), fill=(30, 44, 54, 255))
            d.rectangle((bx + 18, 232, bx + 28, 262), fill=(30, 44, 54, 255))
            bx += 60
    # second shelf: ledgers lying flat + box
    for k in range(5):
        d.rectangle((1310 + k * 90, 440 + (k % 2) * 6, 1390 + k * 90, 470), fill=bookcols[k % len(bookcols)] + (255,))
    d.rectangle((1620, 404, 1780, 470), fill=(22, 20, 20, 255))
    d.rectangle((1620, 404, 1780, 418), fill=(52, 42, 30, 255))
    # chair behind the table (left-center)
    d.rectangle((610, 560, 760, 600), fill=(12, 15, 22, 255))
    d.rectangle((622, 596, 648, 820), fill=(10, 13, 20, 255))
    d.rectangle((724, 596, 750, 820), fill=(10, 13, 20, 255))
    d.rectangle((648, 640, 724, 668), fill=(10, 13, 20, 255))
    # table
    d.polygon([(470, 800), (1750, 776), (1840, 900), (360, 936)], fill=(46, 34, 26, 255))
    d.polygon([(360, 936), (1840, 900), (1840, 962), (360, 1000)], fill=(26, 19, 15, 255))
    d.line([(470, 802), (1750, 778)], fill=(120, 98, 72, 170), width=4)
    d.line([(360, 938), (1840, 902)], fill=(86, 66, 46, 180), width=4)
    d.polygon([(420, 990), (500, 988), (520, 1080), (440, 1080)], fill=(18, 13, 10, 255))
    d.polygon([(1700, 960), (1776, 958), (1790, 1080), (1714, 1080)], fill=(18, 13, 10, 255))
    # papers + seal
    for k, (px_, py_, ang) in enumerate(((760, 842, -3), (820, 852, 2), (790, 830, 0))):
        sheet = Image.new("RGBA", (320, 220), (0, 0, 0, 0))
        ds = ImageDraw.Draw(sheet, "RGBA")
        ds.polygon([(10, 10), (300, 4), (308, 200), (18, 208)], fill=(196, 186, 164, 255))
        for ln in range(7):
            ds.line([(36, 42 + ln * 22), (272 - (ln % 3) * 34, 40 + ln * 22)], fill=(78, 72, 66, 190), width=3)
        ds.ellipse((228, 140, 276, 188), fill=(150, 44, 42, 235))
        ds.ellipse((238, 150, 266, 178), outline=(220, 170, 130, 160), width=2)
        sheet = sheet.rotate(ang, resample=Image.BICUBIC, expand=True)
        img.alpha_composite(sheet, (px_ - 160, py_ - 110))
    d = ImageDraw.Draw(img, "RGBA")
    # candle (center-right of table)
    cx, cy = 1180, 800
    d.ellipse((cx - 58, cy - 14, cx + 58, cy + 20), fill=(24, 20, 18, 255))
    d.rectangle((cx - 12, cy - 84, cx + 12, cy), fill=(190, 178, 152, 255))
    d.rectangle((cx - 12, cy - 84, cx - 4, cy), fill=(120, 110, 96, 255))
    d.ellipse((cx - 12, cy - 92, cx + 12, cy - 74), fill=(206, 192, 164, 255))
    d.polygon([(cx - 8, cy - 92), (cx, cy - 128), (cx + 8, cy - 92)], fill=(255, 174, 70, 255))
    d.polygon([(cx - 4, cy - 94), (cx, cy - 114), (cx + 4, cy - 94)], fill=(255, 232, 170, 255))
    glow_at(img, cx, cy - 106, 300, 0.40, (255, 170, 70))
    glow_at(img, cx, cy - 106, 120, 0.55, (255, 196, 110))
    # inkwell + quill
    d = ImageDraw.Draw(img, "RGBA")
    ix, iy = 1350, 800
    d.rounded_rectangle((ix - 30, iy - 44, ix + 30, iy + 6), radius=10, fill=(14, 17, 24, 255))
    d.ellipse((ix - 22, iy - 50, ix + 22, iy - 34), fill=(8, 10, 16, 255))
    d.line([(ix + 4, iy - 40), (ix + 56, iy - 168)], fill=(206, 194, 166, 255), width=5)
    for k in range(6):
        d.line([(ix + 16 + k * 6, iy - 70 - k * 18), (ix + 46 + k * 2, iy - 92 - k * 18)],
               fill=(190, 178, 150, 230), width=4)
    # sealed letter + small chest at right
    d.polygon([(1480, 820), (1620, 812), (1660, 870), (1510, 886)], fill=(190, 180, 158, 255))
    d.ellipse((1572, 832, 1606, 866), fill=(150, 44, 42, 235))
    d.rectangle((1700, 764, 1822, 852), fill=(30, 24, 20, 255))
    d.line([(1700, 764), (1822, 764)], fill=(96, 78, 54, 190), width=5)
    d.rectangle((1750, 764, 1772, 800), fill=(80, 66, 44, 255))
    # warm pool of candle light on the table
    glow_at(img, cx, 836, 420, 0.16, (255, 170, 80))
    return _finish(img, grain=6, seed=19)


# ----------------------------------------------------------------------------
# 10. Kirche  (church interior — baptism, "unehrlich" seating, wedding, funeral)
# ----------------------------------------------------------------------------
def bg_kirche():
    img = gradient((20, 24, 36), (9, 11, 19), w=W, h=H).convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")
    # vault ribs
    for k in range(-2, 4):
        cx = k * 520 + 260
        d.arc((cx - 520, -420, cx + 520, 900), 200, 340, fill=(36, 42, 58, 220), width=8)
    d.arc((300, -100, 1620, 1500), 200, 340, fill=(46, 54, 72, 200), width=10)
    # columns
    for cx in (160, 720):
        d.rectangle((cx - 44, -10, cx + 44, 900), fill=(15, 19, 28, 255))
        d.rectangle((cx - 58, 560, cx + 58, 596), fill=(22, 27, 38, 255))
        d.rectangle((cx - 58, 880, cx + 58, 920), fill=(22, 27, 38, 255))
        d.line([(cx + 34, 0), (cx + 34, 890)], fill=(72, 92, 122, 100), width=4)
    # left lancet windows (cool)
    for wx in (300, 470):
        d.polygon([(wx - 46, 520), (wx - 46, 190), (wx, 90), (wx + 46, 190), (wx + 46, 520)], fill=(40, 56, 80, 255))
        for gy in range(210, 500, 58):
            d.line([(wx - 46, gy), (wx + 46, gy)], fill=(12, 15, 24, 255), width=6)
        d.line([(wx, 100), (wx, 520)], fill=(12, 15, 24, 255), width=6)
        glow_at(img, wx, 320, 150, 0.20, (130, 170, 210))
    # great east window (right-center)
    gx0, gx1, gy0, gy1 = 1120, 1560, 520, 110
    gx = (gx0 + gx1) // 2
    d.polygon([(gx0 - 22, 540), (gx0 - 22, 240), (gx, gy0 - 10), (gx1 + 22, 240), (gx1 + 22, 540)], fill=(14, 18, 28, 255))
    d.polygon([(gx0, 522), (gx0, 244), (gx, gy0 + 18), (gx1, 244), (gx1, 522)], fill=(54, 72, 96, 255))
    cols = [(176, 122, 48), (64, 92, 122), (150, 138, 112), (118, 56, 50), (176, 122, 48), (64, 92, 122)]
    rng = random.Random(71)
    for row in range(6):
        y0 = 252 + row * 46
        for col in range(8):
            x0 = gx0 + 8 + col * 54
            if y0 < 300 and abs(x0 + 25 - gx) > 150 - (y0 - 250) * 1.2:
                continue
            c = cols[(row + col) % len(cols)]
            d.rectangle((x0, y0, x0 + 48, y0 + 40), fill=c + (210,))
    for gxx in range(gx0, gx1 + 1, 54):
        d.line([(gxx, 236), (gxx, 522)], fill=(12, 15, 24, 255), width=5)
    for gyy in range(252, 523, 46):
        d.line([(gx0, gyy), (gx1, gyy)], fill=(12, 15, 24, 255), width=5)
    glow_at(img, gx, 360, 360, 0.34, (255, 196, 120))
    glow_at(img, gx, 360, 180, 0.28, (186, 206, 232))
    _rays(img, (gx, 380), [math.radians(a) for a in (118, 136, 152, 170)], length=1100, width=0.062,
          color=(210, 206, 190), alpha=15, blur=20)
    # chancel step + altar under the window
    d.rectangle((1040, 690, 1760, 730), fill=(22, 26, 36, 255))
    d.rectangle((1120, 616, 1680, 700), fill=(16, 20, 29, 255))
    d.rectangle((1140, 628, 1660, 648), fill=(130, 122, 104, 255))
    # altar cloth + cross
    d.polygon([(1320, 616), (1480, 616), (1500, 700), (1300, 700)], fill=(160, 150, 130, 255))
    d.rectangle((1392, 430, 1408, 616), fill=(16, 20, 29, 255))
    d.rectangle((1350, 470, 1450, 486), fill=(16, 20, 29, 255))
    d.line([(1408, 430), (1408, 616)], fill=(190, 166, 120, 110), width=3)
    for cx_ in (1270, 1530):
        d.rectangle((cx_ - 5, 540, cx_ + 5, 616), fill=(170, 156, 128, 255))
        d.rectangle((cx_ - 22, 612, cx_ + 22, 622), fill=(70, 54, 34, 255))
        d.polygon([(cx_ - 7, 538), (cx_, 512), (cx_ + 7, 538)], fill=(255, 184, 84, 255))
        glow_at(img, cx_, 524, 90, 0.50, (255, 178, 80))
    # floor
    d.rectangle((0, 900, W, H), fill=(20, 24, 35, 255))
    for k in range(8):
        y = 900 + k * 24
        d.line([(0, y), (W, y)], fill=(38, 46, 64, 170), width=2)
    for k in range(-6, 14):
        d.line([(k * 220 + 100, 900), (k * 300 - 400, H)], fill=(10, 13, 20, 180), width=3)
    # reflection of the great window on the floor
    glow_at(img, 1340, 960, 300, 0.18, (255, 196, 120))
    # pews (3 rows, perspective)
    d = ImageDraw.Draw(img, "RGBA")
    pew = (8, 10, 16, 255)
    for row, (y0, y1, xl, xr) in enumerate(((870, 930, 40, 920), (950, 1020, -20, 990), (1040, 1120, -80, 1080))):
        d.polygon([(xl, y0), (xr, y0), (xr + 30, y1), (xl - 30, y1)], fill=pew)
        d.line([(xl, y0), (xr, y0)], fill=(140, 162, 192, 190), width=5)
        d.line([(xr, y0), (xr + 30, y1)], fill=(84, 106, 134, 160), width=5)
        for k in range(6):
            px_ = xl + (xr - xl) * (k + 0.5) / 6
            d.rectangle((px_ - 12, y1 - 6, px_ + 12, y1 + 90), fill=pew)
    # a small candle glow at left column
    d.rectangle((262, 430, 276, 452), fill=(255, 188, 96, 230))
    glow_at(img, 269, 440, 80, 0.35, (255, 170, 66))
    fb = A.fog_band()
    img.alpha_composite(fb.crop((200, 0, 200 + W, fb.height)).resize((W, 160), 1), (0, 720))
    return _finish(img, grain=6, seed=20)


# ----------------------------------------------------------------------------
# 11. Schinderhütte  (Abdecker's hut interior — tools, hide, bench, lantern)
# ----------------------------------------------------------------------------
def bg_schinderhuette():
    img = gradient((24, 25, 32), (13, 14, 21), w=W, h=H).convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")
    # log wall
    for y in range(40, 760, 64):
        d.line([(0, y), (W, y)], fill=(8, 10, 16, 220), width=5)
        d.line([(0, y + 6), (W, y + 6)], fill=(48, 54, 72, 60), width=2)
    # top beam
    d.rectangle((0, 0, W, 86), fill=(9, 11, 17, 255))
    d.line([(0, 86), (W, 86)], fill=(60, 70, 92, 160), width=4)
    # small window (left) — dusk outside
    wx0, wy0, wx1, wy1 = 170, 130, 430, 350
    d.rectangle((wx0 - 16, wy0 - 16, wx1 + 16, wy1 + 16), fill=(9, 12, 18, 255))
    sky = gradient((34, 52, 80), (200, 152, 104), None, 0.72, w=wx1 - wx0, h=wy1 - wy0)
    img.paste(sky, (wx0, wy0))
    d = ImageDraw.Draw(img, "RGBA")
    d.line([((wx0 + wx1) // 2, wy0), ((wx0 + wx1) // 2, wy1)], fill=(9, 12, 18, 255), width=8)
    d.line([(wx0, (wy0 + wy1) // 2), (wx1, (wy0 + wy1) // 2)], fill=(9, 12, 18, 255), width=8)
    d.rectangle((wx0 - 24, wy1 + 10, wx1 + 24, wy1 + 30), fill=(16, 19, 26, 255))
    glow_at(img, (wx0 + wx1) / 2, (wy0 + wy1) / 2, 220, 0.20, (200, 180, 150))
    _rays(img, ((wx0 + wx1) / 2, (wy0 + wy1) / 2), [0.5, 0.68, 0.86], length=1100, width=0.07,
          color=(236, 198, 150), alpha=15, blur=18)
    d = ImageDraw.Draw(img, "RGBA")
    # lantern hanging from the beam (center-left)
    lx, ly = 790, 250
    d.line([(lx, 86), (lx, ly - 34)], fill=(8, 10, 16, 255), width=5)
    d.rounded_rectangle((lx - 28, ly - 36, lx + 28, ly + 38), radius=8, fill=(40, 28, 16, 255))
    d.rectangle((lx - 20, ly - 24, lx + 20, ly + 28), fill=(255, 184, 82, 255))
    d.ellipse((lx - 10, ly - 10, lx + 10, ly + 14), fill=(255, 232, 168, 255))
    for dx in (-10, 0, 10):
        d.line([(lx + dx, ly - 24), (lx + dx, ly + 28)], fill=(40, 28, 16, 255), width=3)
    glow_at(img, lx, ly, 380, 0.36, (255, 170, 70))
    glow_at(img, lx, ly, 150, 0.50, (255, 196, 110))
    # tool board on wall (right-center)
    tx0, ty0, tx1, ty1 = 1080, 400, 1600, 630
    d.rectangle((tx0, ty0, tx1, ty1), fill=(15, 18, 26, 255))
    d.rectangle((tx0, ty0, tx1, ty1), outline=(52, 62, 82, 220), width=4)
    # tools: knives, hook, scraper, saw
    d.polygon([(tx0 + 40, ty0 + 40), (tx0 + 40, ty0 + 170), (tx0 + 76, ty0 + 150), (tx0 + 66, ty0 + 40)], fill=(92, 106, 128, 255))
    d.rectangle((tx0 + 44, ty0 + 150, tx0 + 62, ty0 + 210), fill=(26, 20, 16, 255))
    d.line([(tx0 + 140, ty0 + 30), (tx0 + 140, ty0 + 130)], fill=(26, 20, 16, 255), width=16)
    d.arc((tx0 + 110, ty0 + 120, tx0 + 170, ty0 + 190), 0, 180, fill=(104, 118, 140, 255), width=10)
    d.polygon([(tx0 + 220, ty0 + 30), (tx0 + 240, ty0 + 30), (tx0 + 252, ty0 + 190), (tx0 + 226, ty0 + 190)], fill=(84, 98, 120, 255))
    d.line([(tx0 + 232, ty0 + 190), (tx0 + 232, ty0 + 220)], fill=(26, 20, 16, 255), width=14)
    d.polygon([(tx0 + 300, ty0 + 70), (tx0 + 470, ty0 + 94), (tx0 + 466, ty0 + 126), (tx0 + 300, ty0 + 110)], fill=(88, 102, 124, 255))
    d.rectangle((tx0 + 286, ty0 + 62, tx0 + 316, ty0 + 116), fill=(24, 18, 14, 255))
    for k in range(9):
        d.polygon([(tx0 + 328 + k * 16, ty0 + 116), (tx0 + 336 + k * 16, ty0 + 150), (tx0 + 344 + k * 16, ty0 + 118)], fill=(70, 84, 106, 255))
    # hanging hide from the beam (right)
    hide_top = [(1180, 90), (1250, 96), (1320, 88), (1390, 94)]
    hide_bot = [(1380, 360), (1320, 330), (1260, 372), (1200, 336), (1150, 350)]
    d.line([(1210, 88), (1210, 240)], fill=(120, 100, 70, 255), width=5)
    d.line([(1350, 88), (1350, 250)], fill=(120, 100, 70, 255), width=5)
    d.polygon(hide_top + hide_bot, fill=(42, 34, 32, 255))
    d.line([(1200, 336), (1180, 98)], fill=(110, 132, 160, 120), width=3)
    d.line([(1250, 96), (1260, 372)], fill=(24, 20, 20, 140), width=2)
    # workbench (right/front)
    d.polygon([(960, 740), (1760, 720), (1800, 800), (930, 826)], fill=(44, 33, 25, 255))
    d.polygon([(930, 826), (1800, 800), (1800, 860), (930, 890)], fill=(24, 18, 14, 255))
    d.line([(960, 742), (1760, 722)], fill=(120, 98, 72, 160), width=4)
    d.polygon([(990, 884), (1060, 880), (1076, 1080), (1000, 1080)], fill=(18, 13, 10, 255))
    d.polygon([(1690, 856), (1760, 852), (1790, 1080), (1716, 1080)], fill=(18, 13, 10, 255))
    # bench items: cleaver, bowl, jars, sack
    d.rectangle((1100, 744, 1270, 760), fill=(78, 92, 114, 255))
    d.polygon([(1264, 730), (1330, 742), (1320, 776), (1264, 764)], fill=(96, 110, 132, 255))
    d.rectangle((1040, 712, 1078, 748), fill=(26, 20, 16, 255))
    d.ellipse((1400, 712, 1500, 766), fill=(34, 38, 48, 255))
    d.ellipse((1412, 706, 1488, 744), fill=(14, 17, 24, 255))
    for (jx, jh) in ((1560, 76), (1624, 58), (1672, 90)):
        d.rounded_rectangle((jx, 800 - 40 - jh, jx + 44, 800 - 40), radius=8, fill=(26, 34, 42, 255))
        d.ellipse((jx + 8, 800 - 52 - jh, jx + 36, 800 - 32 - jh), fill=(52, 40, 28, 255))
        d.line([(jx + 8, 800 - 60 - jh), (jx + 8, 800 - 112 - jh)], fill=(90, 112, 138, 120), width=3)
    # barrel near the window
    d.rounded_rectangle((500, 690, 640, 900), radius=16, fill=(24, 19, 16, 255))
    for yy in (724, 808, 884):
        d.line([(504, yy), (636, yy)], fill=(56, 46, 36, 255), width=8)
    d.arc((530, 668, 610, 712), 180, 360, fill=(12, 10, 9, 255), width=8)
    # stool
    d.ellipse((700, 800, 820, 840), fill=(30, 23, 18, 255))
    d.line([(716, 836), (708, 940)], fill=(18, 13, 10, 255), width=12)
    d.line([(804, 836), (812, 940)], fill=(18, 13, 10, 255), width=12)
    d.line([(760, 844), (762, 930)], fill=(18, 13, 10, 255), width=8)
    # tub bottom-right
    d.ellipse((1500, 930, 1770, 1010), fill=(24, 28, 36, 255))
    d.ellipse((1500, 900, 1770, 980), fill=(46, 52, 62, 255))
    d.ellipse((1528, 914, 1742, 972), fill=(14, 18, 26, 255))
    # floor planks
    d.rectangle((0, 890, 930, H), fill=(17, 17, 22, 255))
    for k in range(1, 8):
        d.line([(0, 890 + k * 26), (930 - k * 20, 890 + k * 26)], fill=(8, 9, 13, 200), width=3)
    for k in range(-2, 10):
        d.line([(k * 190 + 40, 890), (k * 240 - 200, H)], fill=(8, 9, 13, 180), width=3)
    glow_at(img, 780, 900, 360, 0.14, (255, 170, 80))
    return _finish(img, grain=6, seed=21)


# ----------------------------------------------------------------------------
# 12. Werkstatt  (smithy / workshop interior — Kupferschmied, Bader, Kesselflicker)
# ----------------------------------------------------------------------------
def bg_werkstatt():
    img = gradient((26, 26, 32), (13, 14, 20), w=W, h=H).convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")
    rng = random.Random(81)
    # stone wall blocks
    for row in range(12):
        y = 20 + row * 68
        d.line([(0, y), (W, y)], fill=(9, 11, 17, 190), width=4)
        off = (row % 2) * 90
        for x in range(-off, W + 90, 170):
            d.line([(x, y), (x + 6, y + 68)], fill=(9, 11, 17, 170), width=3)
        for c in range(5):
            bx = rng.uniform(0, W)
            d.line([(bx, y + 10), (bx + rng.uniform(50, 130), y + 10)], fill=(52, 56, 70, 50), width=2)
    # top beam
    d.rectangle((0, 0, W, 70), fill=(8, 10, 15, 255))
    d.line([(0, 70), (W, 70)], fill=(56, 64, 84, 150), width=4)
    # window top-left (cool)
    wx0, wy0, wx1, wy1 = 110, 110, 380, 350
    d.rectangle((wx0 - 16, wy0 - 16, wx1 + 16, wy1 + 16), fill=(9, 11, 17, 255))
    sky = gradient((46, 70, 102), (150, 166, 172), None, 0.6, w=wx1 - wx0, h=wy1 - wy0)
    img.paste(sky, (wx0, wy0))
    d = ImageDraw.Draw(img, "RGBA")
    d.line([((wx0 + wx1) // 2, wy0), ((wx0 + wx1) // 2, wy1)], fill=(9, 11, 17, 255), width=8)
    d.line([(wx0, (wy0 + wy1) // 2), (wx1, (wy0 + wy1) // 2)], fill=(9, 11, 17, 255), width=8)
    glow_at(img, (wx0 + wx1) / 2, (wy0 + wy1) / 2, 220, 0.18, (150, 186, 226))
    _rays(img, ((wx0 + wx1) / 2, (wy0 + wy1) / 2), [0.62, 0.8, 0.98], length=1200, width=0.06,
          color=(170, 198, 226), alpha=14, blur=20)
    d = ImageDraw.Draw(img, "RGBA")
    # forge hood + chimney
    d.polygon([(1420, 0), (1420, 240), (1700, 420), (1700, 0)], fill=(17, 18, 24, 255))
    d.polygon([(1420, 0), (1420, 240), (1160, 430), (1160, 0)], fill=(20, 21, 28, 255))
    d.line([(1420, 240), (1160, 430)], fill=(60, 66, 82, 160), width=4)
    d.line([(1420, 240), (1700, 420)], fill=(60, 66, 82, 160), width=4)
    # forge opening + hearth
    d.rectangle((1160, 430, 1700, 900), fill=(15, 15, 20, 255))
    d.pieslice((1220, 430, 1640, 800), 180, 360, fill=(8, 8, 12, 255))
    d.rectangle((1220, 610, 1640, 900), fill=(8, 8, 12, 255))
    glow_at(img, 1430, 780, 520, 0.42, (255, 132, 46))
    glow_at(img, 1430, 790, 280, 0.55, (255, 160, 60))
    # coals bed
    d.ellipse((1240, 760, 1620, 880), fill=(40, 22, 12, 255))
    for k in range(70):
        a = rng.uniform(0, 2 * math.pi)
        rr = rng.uniform(0, 1)
        cx = 1430 + math.cos(a) * 165 * rr
        cy = 822 + math.sin(a) * 42 * rr
        r = rng.uniform(5, 16)
        hot = rng.random()
        col = (255, 224, 150, 235) if hot > 0.72 else (255, 156, 60, 225) if hot > 0.3 else (150, 70, 28, 230)
        d.ellipse((cx - r, cy - r * 0.6, cx + r, cy + r * 0.6), fill=col)
    # small flames + sparks
    for k in range(8):
        fx = 1300 + k * 38 + rng.uniform(-8, 8)
        fh = rng.uniform(30, 82)
        d.polygon([(fx - 13, 790), (fx + rng.uniform(-10, 10), 790 - fh), (fx + 13, 790)], fill=(255, 160, 56, 190))
        d.polygon([(fx - 6, 790), (fx + rng.uniform(-4, 4), 790 - fh * 0.6), (fx + 6, 790)], fill=(255, 220, 132, 200))
    for _ in range(26):
        sx, sy = rng.uniform(1260, 1600), rng.uniform(560, 780)
        r = rng.uniform(1.2, 2.6)
        d.ellipse((sx - r, sy - r, sx + r, sy + r), fill=(255, 214, 132, rng.randint(130, 230)))
    # anvil on stump (center-left)
    ax, ay = 640, 910
    d.rectangle((ax - 86, ay - 70, ax + 86, ay + 20), fill=(28, 20, 15, 255))
    d.line([(ax - 86, ay - 46), (ax + 86, ay - 46)], fill=(62, 46, 32, 190), width=5)
    d.polygon([(ax - 150, ay - 150), (ax + 120, ay - 150), (ax + 120, ay - 108), (ax + 40, ay - 96),
               (ax + 55, ay - 70), (ax - 60, ay - 70), (ax - 45, ay - 96), (ax - 150, ay - 112)],
              fill=(12, 14, 20, 255))
    d.line([(ax - 150, ay - 148), (ax + 118, ay - 148)], fill=(140, 160, 188, 170), width=4)
    d.arc((ax + 90, ay - 150, ax + 160, ay - 100), 270, 90, fill=(12, 14, 20, 255), width=18)
    # hammer resting on the anvil
    d.line([(ax - 20, ay - 156), (ax + 96, ay - 186)], fill=(30, 22, 16, 255), width=12)
    d.rectangle((ax + 78, ay - 216, ax + 122, ay - 160), fill=(46, 52, 66, 255))
    d.line([(ax + 78, ay - 214), (ax + 122, ay - 214)], fill=(150, 170, 196, 150), width=3)
    # quench tub between anvil and forge
    d.ellipse((840, 930, 1040, 1010), fill=(24, 27, 34, 255))
    d.ellipse((840, 896, 1040, 976), fill=(44, 48, 58, 255))
    d.ellipse((862, 908, 1018, 962), fill=(10, 14, 22, 255))
    d.line([(886, 922), (960, 916)], fill=(120, 150, 184, 120), width=3)
    glow_at(img, 940, 930, 150, 0.14, (255, 160, 70))
    # tool rack on the wall (left)
    tx0, ty0, tx1, ty1 = 80, 400, 520, 560
    d.rectangle((tx0, ty0, tx1, ty1), fill=(16, 17, 23, 255))
    d.rectangle((tx0, ty0, tx1, ty1), outline=(50, 56, 72, 220), width=4)
    d.line([(tx0 + 40, ty0 + 30), (tx0 + 40, ty0 + 150)], fill=(24, 18, 14, 255), width=12)
    d.rectangle((tx0 + 14, ty0 + 10, tx0 + 66, ty0 + 46), fill=(50, 56, 70, 255))
    d.line([(tx0 + 110, ty0 + 20), (tx0 + 118, ty0 + 150)], fill=(56, 64, 82, 255), width=7)
    d.line([(tx0 + 156, ty0 + 20), (tx0 + 148, ty0 + 150)], fill=(56, 64, 82, 255), width=7)
    d.ellipse((tx0 + 104, ty0 + 132, tx0 + 170, ty0 + 168), outline=(46, 54, 70, 255), width=8)
    d.line([(tx0 + 230, ty0 + 24), (tx0 + 230, ty0 + 140)], fill=(26, 20, 16, 255), width=10)
    d.polygon([(tx0 + 214, ty0 + 140), (tx0 + 250, ty0 + 140), (tx0 + 260, ty0 + 170), (tx0 + 204, ty0 + 170)], fill=(70, 80, 100, 255))
    d.polygon([(tx0 + 320, ty0 + 20), (tx0 + 360, ty0 + 20), (tx0 + 380, ty0 + 160), (tx0 + 330, ty0 + 160)], fill=(70, 80, 100, 255))
    # workbench under the rack
    d.polygon([(40, 760), (540, 748), (580, 820), (20, 840)], fill=(42, 32, 24, 255))
    d.polygon([(20, 840), (580, 820), (580, 876), (20, 900)], fill=(22, 17, 13, 255))
    d.line([(40, 762), (540, 750)], fill=(116, 96, 70, 160), width=4)
    d.polygon([(70, 896), (136, 892), (150, 1080), (80, 1080)], fill=(16, 12, 10, 255))
    d.polygon([(470, 872), (536, 868), (560, 1080), (490, 1080)], fill=(16, 12, 10, 255))
    for (gx, gw, gh, gc) in ((120, 90, 34, (96, 70, 40)), (270, 70, 46, (34, 40, 52)), (400, 110, 30, (92, 66, 38))):
        d.rounded_rectangle((gx, 762 - gh, gx + gw, 772), radius=6, fill=gc + (255,))
    # floor glow from the forge
    d = ImageDraw.Draw(img, "RGBA")
    glow_at(img, 1380, 990, 480, 0.26, (255, 140, 52))
    glow_at(img, 660, 1000, 300, 0.12, (255, 160, 70))
    return _finish(img, grain=6, seed=22)


BG_SPECS = [
    ("bg_dorf_nacht", "Dorf bei Nacht", "Gecə kəndi", bg_dorf_nacht,
     ["vb001", "vb002", "vb003", "vb004", "vb005", "vb006", "vb007", "vb008"]),
    ("bg_dorf_morgen", "Dorf im Morgengrauen", "Dan yeri söküləndə kənd", bg_dorf_morgen,
     ["vb001", "vb002", "vb004", "vb005", "vb006", "vb008"]),
    ("bg_wasen", "Wasen (Abdeckerei vor dem Dorf)", "Wasen — kənddən kənar Abdecker həyəti", bg_wasen,
     ["vb001", "vb006"]),
    ("bg_galgenberg", "Galgenberg", "Dar ağacı təpəsi", bg_galgenberg, ["vb001", "vb002"]),
    ("bg_hof", "Bauernhof", "Kəndli həyəti (ferma)", bg_hof, ["vb001", "vb002", "vb003", "vb008"]),
    ("bg_markt", "Marktplatz", "Bazar meydanı", bg_markt,
     ["vb001", "vb002", "vb004", "vb005", "vb006", "vb007", "vb008"]),
    ("bg_wald", "Wald", "Meşə", bg_wald, ["vb001", "vb003", "vb008"]),
    ("bg_fluss", "Flussufer", "Çay sahili", bg_fluss, ["vb001", "vb003", "vb004", "vb008"]),
    ("bg_amt_stube", "Amtsstube", "Məmur otağı", bg_amt_stube,
     ["vb001", "vb002", "vb003", "vb004", "vb005", "vb006", "vb008"]),
    ("bg_kirche", "Kirche", "Kilsə", bg_kirche, ["vb001", "vb002", "vb004", "vb007"]),
    ("bg_schinderhuette", "Schinderhütte (innen)", "Abdecker daxması (içi)", bg_schinderhuette,
     ["vb001"]),
    ("bg_werkstatt", "Werkstatt (Schmiede)", "Emalatxana (dəmirçi)", bg_werkstatt,
     ["vb001", "vb005", "vb006", "vb008"]),
]


def build_backgrounds(out_dir: str | Path | None = None) -> list[dict]:
    out = Path(out_dir) if out_dir else BG_DIR
    out.mkdir(parents=True, exist_ok=True)
    items = []
    for (bid, name_de, name_az, fn, used_in) in BG_SPECS:
        img = fn()
        assert img.size == (W, H), (bid, img.size)
        path = out / f"{bid}.png"
        img.save(path, optimize=True)
        items.append({"id": bid, "name_de": name_de, "name_az": name_az, "file": f"bg/{bid}.png",
                      "width": W, "height": H, "used_in": used_in})
        print(f"bg  {bid:18s} {path.stat().st_size // 1024:5d} KB", flush=True)
    return items
