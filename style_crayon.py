#!/usr/bin/env python3
"""Stil testi B — "Crayon Capital" tipli: doodle / flomaster üslubu, tam kodla çəkilir.

1920x1080, 30 fps, səs (Edge TTS mp3) ilə. 2x supersampling (3840x2160 -> 1920x1080).
Lokal yalnız `--stills` ilə kadr yoxlamaq üçün; final MP4 serverdə (GitHub Actions) render olunur.
"""
from __future__ import annotations

import argparse
import math
import subprocess
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets" / "style_test"
W, H = 1920, 1080
FPS = 30
S = 2
SR = 44100

INK = (16, 20, 27)
BLUE = (127, 184, 240)
BLUE_DARK = (86, 140, 205)
AMBER = (245, 165, 36)
AMBER_LIGHT = (255, 198, 88)
PAPER = (247, 243, 234)
WHITE = (255, 255, 255)
CORAL = (240, 126, 108)
GREY = (196, 204, 214)

F_BRUSH = str(ASSETS / "Kalam-Bold.ttf")
F_SCRIPT = str(ASSETS / "Caveat.ttf")
F_HAND = str(ASSETS / "PatrickHand-Regular.ttf")


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def ease_out(p: float) -> float:
    p = clamp01(p)
    return 1.0 - (1.0 - p) ** 3


def ease_in(p: float) -> float:
    p = clamp01(p)
    return p * p


def ease_in_out(p: float) -> float:
    p = clamp01(p)
    return 0.5 - 0.5 * math.cos(math.pi * p)


def ease_out_back(p: float, s: float = 1.9) -> float:
    p = clamp01(p)
    return 1.0 + (s + 1.0) * (p - 1.0) ** 3 + s * (p - 1.0) ** 2


@lru_cache(maxsize=None)
def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(path, size)
    if path == F_SCRIPT:
        try:
            f.set_variation_by_axes([700])
        except Exception:
            pass
    return f


# ----------------------------------------------------------------------------
# 2x layer helpers
# ----------------------------------------------------------------------------
def new_layer() -> Image.Image:
    return Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))


def down(layer: Image.Image) -> Image.Image:
    return layer.resize((W, H), Image.LANCZOS)


@lru_cache(maxsize=None)
def sprite(text: str, fpath: str, size: int, fill: tuple, stroke: int = 0,
           stroke_fill: tuple = INK, anchor: str = "mm") -> Image.Image:
    """Mətn sprite-ı 2x ölçüdə (logical size * S)."""
    f = font(fpath, size * S)
    tmp = Image.new("RGBA", (10, 10))
    d = ImageDraw.Draw(tmp)
    sw = stroke * S
    bb = d.textbbox((0, 0), text, font=f, stroke_width=sw)
    pad = 10
    w, h = bb[2] - bb[0] + pad * 2, bb[3] - bb[1] + pad * 2
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((pad - bb[0], pad - bb[1]), text, font=f, fill=fill,
                            stroke_width=sw, stroke_fill=stroke_fill)
    return im


def with_alpha(im: Image.Image, alpha: float) -> Image.Image:
    if alpha >= 0.999:
        return im
    out = im.copy()
    out.putalpha(im.getchannel("A").point(lambda v: int(v * alpha)))
    return out


def put2(layer: Image.Image, spr: Image.Image, cx: float, cy: float, scale: float = 1.0,
         angle: float = 0.0, alpha: float = 1.0, anchor: str = "mm") -> None:
    """Sprite-ı 2x layera logical koordinatlarda yerləşdirir."""
    if alpha <= 0.004 or scale <= 0.02:
        return
    im = spr
    if abs(scale - 1.0) > 0.004:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.LANCZOS)
    if abs(angle) > 0.05:
        im = im.rotate(angle, resample=Image.BICUBIC, expand=True)
    im = with_alpha(im, alpha)
    X, Y = cx * S, cy * S
    if anchor == "mm":
        X -= im.width / 2
        Y -= im.height / 2
    elif anchor == "lm":
        Y -= im.height / 2
    elif anchor == "rm":
        X -= im.width
        Y -= im.height / 2
    layer.alpha_composite(im, (int(round(X)), int(round(Y))))


# ----------------------------------------------------------------------------
# hand-drawn geometry
# ----------------------------------------------------------------------------
def catmull(pts: list[tuple], seg: int = 14, closed: bool = False) -> list[tuple]:
    P = list(pts)
    if closed:
        P = [P[-1]] + P + [P[0], P[1]]
    else:
        P = [P[0]] + P + [P[-1]]
    out = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for j in range(seg):
            t = j / seg
            t2, t3 = t * t, t * t * t
            x = 0.5 * (2 * p1[0] + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                       + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * (2 * p1[1] + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                       + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    if not closed:
        out.append(P[-2])
    return out


def wobble_pts(dense: list[tuple], amp: float, seed: float, closed: bool = False) -> list[tuple]:
    n = len(dense)
    if n < 3 or amp <= 0:
        return dense
    out = []
    for i, (x, y) in enumerate(dense):
        x0, y0 = dense[(i - 1) % n]
        x1, y1 = dense[(i + 1) % n]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / L, dx / L
        u = i / max(1, n - 1)
        env = 1.0 if closed else math.sin(math.pi * u) ** 0.6
        off = amp * env * (math.sin(u * 9.4 + seed) + 0.55 * math.sin(u * 21.0 + seed * 1.7 + 1.3))
        out.append((x + nx * off, y + ny * off))
    return out


def ellipse_pts(cx: float, cy: float, rx: float, ry: float, n: int = 48, a0: float = -90,
                a1: float = 270) -> list[tuple]:
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def rrect_pts(x0: float, y0: float, x1: float, y1: float, r: float) -> list[tuple]:
    r = min(r, abs(x1 - x0) / 2, abs(y1 - y0) / 2)
    pts = []
    corners = [(x1 - r, y0 + r, -90, 0), (x1 - r, y1 - r, 0, 90), (x0 + r, y1 - r, 90, 180),
               (x0 + r, y0 + r, 180, 270)]
    for cx, cy, a0, a1 in corners:
        for i in range(9):
            a = math.radians(a0 + (a1 - a0) * i / 8)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def stroke(layer: Image.Image, pts: list[tuple], width: float = 8, fill: tuple = INK,
           progress: float = 1.0, closed: bool = False) -> None:
    if progress <= 0.0 or len(pts) < 2:
        return
    prog = clamp01(progress)
    P = list(pts) + ([pts[0]] if closed else [])
    if prog < 0.999:
        n = max(2, int(len(P) * prog))
        P = P[:n]
    Q = [(x * S, y * S) for x, y in P]
    w = max(1, int(round(width * S)))
    d = ImageDraw.Draw(layer)
    d.line(Q, fill=fill, width=w, joint="curve")
    r = w / 2.0
    for (x, y) in (Q[0], Q[-1]):
        d.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def fill_poly(layer: Image.Image, pts: list[tuple], fill: tuple) -> None:
    Q = [(x * S, y * S) for x, y in pts]
    ImageDraw.Draw(layer).polygon(Q, fill=fill)


def fill_circle(layer: Image.Image, cx: float, cy: float, r: float, fill: tuple) -> None:
    ImageDraw.Draw(layer).ellipse(((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S), fill=fill)


def ring(layer: Image.Image, cx: float, cy: float, r: float, width: float, fill: tuple) -> None:
    ImageDraw.Draw(layer).ellipse(((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S),
                                  outline=fill, width=max(1, int(width * S)))


def hand_shape(layer: Image.Image, ctrl: list[tuple], fill: tuple | None = None, outline: tuple = INK,
               width: float = 8, closed: bool = True, amp: float = 1.4, seed: float = 0.0,
               progress: float = 1.0, seg: int = 10) -> list[tuple]:
    dense = catmull(ctrl, seg=seg, closed=closed)
    dense = wobble_pts(dense, amp, seed, closed=closed)
    if fill is not None and progress > 0.0:
        fill_poly(layer, dense, fill)
    stroke(layer, dense, width=width, fill=outline, progress=progress, closed=closed)
    return dense


def hand_rrect(layer: Image.Image, cx: float, cy: float, w: float, h: float, r: float, fill=None,
               outline=INK, width=8, amp=1.4, seed=0.0, progress=1.0) -> list[tuple]:
    ctrl = rrect_pts(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2, r)
    return hand_shape(layer, ctrl, fill=fill, outline=outline, width=width, closed=True, amp=amp,
                      seed=seed, progress=progress, seg=5)


def hand_line(layer: Image.Image, pts: list[tuple], width: float = 8, fill: tuple = INK,
              amp: float = 1.2, seed: float = 0.0, progress: float = 1.0) -> None:
    dense = catmull(pts, seg=16, closed=False)
    dense = wobble_pts(dense, amp, seed, closed=False)
    stroke(layer, dense, width=width, fill=fill, progress=progress)


# glow sprite (lantern / emblem üçün)
@lru_cache(maxsize=None)
def glow_sprite(radius: int, color: tuple) -> Image.Image:
    r = radius
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1].astype(np.float32)
    d = np.sqrt(xx * xx + yy * yy) / max(1.0, r)
    a = np.clip(np.exp(-(d * 2.1) ** 2) * 0.85 + np.exp(-(d * 1.1) ** 2) * 0.22, 0, 1)
    arr = np.zeros((2 * r + 1, 2 * r + 1, 4), dtype=np.uint8)
    arr[..., 0], arr[..., 1], arr[..., 2] = color
    arr[..., 3] = (a * 235).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def put_glow(layer: Image.Image, cx: float, cy: float, radius: float, alpha: float, color=(255, 190, 90)) -> None:
    if alpha <= 0.01:
        return
    spr = glow_sprite(int(radius), color)
    spr = with_alpha(spr, clamp01(alpha))
    x = int(cx * S - spr.width / 2)
    y = int(cy * S - spr.height / 2)
    # alpha_composite klip xətası verməsin deyə təhlükəsiz yerləşdirmə
    lx, ly = max(0, x), max(0, y)
    rx, ry = min(layer.width, x + spr.width), min(layer.height, y + spr.height)
    if rx <= lx or ry <= ly:
        return
    crop = spr.crop((lx - x, ly - y, rx - x, ry - y))
    layer.alpha_composite(crop, (lx, ly))


# ----------------------------------------------------------------------------
# background
# ----------------------------------------------------------------------------
def make_bg() -> Image.Image:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    u, v = xx / W, yy / H
    top = np.array([74, 84, 100], dtype=np.float32)
    bot = np.array([32, 37, 46], dtype=np.float32)
    g = top[None, None, :] * (1 - v[..., None]) + bot[None, None, :] * v[..., None]
    diag = np.clip(1 - np.abs((u * 0.9 + v * 0.55) - 0.52) / 0.42, 0, 1) ** 2
    g += diag[..., None] * np.array([14, 16, 20], dtype=np.float32)
    nx, ny = (u - 0.5) * 2, (v - 0.5) * 2
    r = np.sqrt(nx * nx * 0.9 + ny * ny * 0.95)
    g *= (1 - 0.42 * np.clip((r - 0.35) / 0.85, 0, 1) ** 1.6)[..., None]
    rng = np.random.default_rng(7)
    noise = rng.normal(0, 2.2, (H, W, 1)).astype(np.float32)
    g = np.clip(g + noise, 0, 255).astype(np.uint8)
    return Image.fromarray(g, "RGB")


BG = make_bg().convert("RGBA")


# ----------------------------------------------------------------------------
# characters & props
# ----------------------------------------------------------------------------
def draw_du(layer: Image.Image, cx: float, feet: float, sc: float, *, bob: float = 0.0,
            eyes: str = "open", mouth: str = "smile", arm_l: tuple = (-108, -100),
            arm_r: tuple = (108, -100), look: float = 0.0, t: float = 0.0,
            emblem: bool = True, arm_l_width: float = 9, arm_r_width: float = 9) -> tuple:
    """'DU' blob personajı. Qaytarır: sağ əlin koordinatı (lantern üçün)."""
    oy = feet - 52 * sc + bob
    ink_w = max(6.0, 9 * sc)
    # ayaqlar
    for sx in (-34, 34):
        stroke(layer, [(cx + sx * sc, oy), (cx + sx * 1.02 * sc, feet + bob)], width=ink_w)
        stroke(layer, [(cx + (sx - 20) * sc, feet + bob), (cx + (sx + 18) * sc, feet + bob)], width=ink_w)
    # qollar (bədəndən əvvəl)
    sl = (cx - 72 * sc, feet - 158 * sc + bob)
    srr = (cx + 72 * sc, feet - 158 * sc + bob)
    hl = (sl[0] + arm_l[0] * sc, sl[1] + arm_l[1] * sc)
    hr = (srr[0] + arm_r[0] * sc, srr[1] + arm_r[1] * sc)
    stroke(layer, [sl, hl], width=arm_l_width * sc)
    stroke(layer, [srr, hr], width=arm_r_width * sc)
    for h in (hl, hr):
        fill_circle(layer, h[0], h[1], 14 * sc, BLUE)
        ring(layer, h[0], h[1], 14 * sc, max(5.0, 7 * sc), INK)
    # bədən
    body = wobble_pts(ellipse_pts(cx, feet - 140 * sc + bob, 82 * sc, 102 * sc, 40), 1.6, 3.1, closed=True)
    fill_poly(layer, body, BLUE)
    stroke(layer, body, width=ink_w, closed=True)
    # qarın işığı (lantern emblem)
    if emblem:
        ey = feet - 134 * sc + bob
        put_glow(layer, cx, ey, 48 * sc, 0.45 + 0.2 * math.sin(t * 3.0))
        fill_circle(layer, cx, ey, 13 * sc, AMBER)
        ring(layer, cx, ey, 13 * sc, max(4.5, 6 * sc), INK)
    # baş
    head = wobble_pts(ellipse_pts(cx, feet - 300 * sc + bob, 88 * sc, 84 * sc, 44), 1.4, 7.7, closed=True)
    fill_poly(layer, head, BLUE)
    stroke(layer, head, width=ink_w, closed=True)
    # üz
    ex1, ex2 = cx - 33 * sc + look, cx + 33 * sc + look
    ey = feet - 308 * sc + bob
    for ex in (ex1, ex2):
        if eyes == "open":
            fill_circle(layer, ex, ey, 10 * sc, INK)
            fill_circle(layer, ex - 3 * sc, ey - 3 * sc, 3 * sc, WHITE)
        elif eyes == "closed":
            stroke(layer, [(ex - 13 * sc, ey), (ex + 13 * sc, ey)], width=max(5.0, 7 * sc))
        elif eyes == "happy":
            arc = ellipse_pts(ex, ey + 6 * sc, 17 * sc, 13 * sc, 12, 200, 340)
            stroke(layer, arc, width=max(5.0, 7 * sc))
    my = feet - 256 * sc + bob
    if mouth == "smile":
        stroke(layer, ellipse_pts(cx, my - 10 * sc, 32 * sc, 26 * sc, 14, 25, 155), width=max(5.0, 8 * sc))
    elif mouth == "grin":
        pts = ellipse_pts(cx, my - 14 * sc, 38 * sc, 34 * sc, 16, 15, 165)
        fill_poly(layer, pts, (30, 36, 48))
        stroke(layer, pts, width=max(5.0, 8 * sc))
    elif mouth == "flat":
        stroke(layer, [(cx - 26 * sc, my), (cx + 26 * sc, my)], width=max(5.0, 8 * sc))
    elif mouth == "o":
        ring(layer, cx, my, 15 * sc, max(5.0, 7 * sc), INK)
    return hr


@lru_cache(maxsize=None)
def bubble_sprite(text: str, fpath: str = F_BRUSH, size: int = 96) -> Image.Image:
    """Danışıq balonu (2x sprite): ağ fon, ink kontur, quyruq."""
    tmp = Image.new("RGBA", (10, 10))
    bb = ImageDraw.Draw(tmp).textbbox((0, 0), text, font=font(fpath, size * S))
    tw, th = (bb[2] - bb[0]) / S, (bb[3] - bb[1]) / S
    w, h = tw + 150, th + 96
    im = Image.new("RGBA", (int((w + 90) * S), int((h + 90) * S)), (0, 0, 0, 0))
    lx, ly = 20, 20
    cx, cy = lx + w / 2, ly + h / 2
    # quyruq (soldan aşağı)
    tail = [(lx + 60, ly + h - 26), (lx - 42, ly + h + 62), (lx + 150, ly + h - 8)]
    fill_poly(im, catmull(tail, 6, closed=True), INK)
    fill_poly(im, catmull([(tail[0][0] + 12, tail[0][1] - 8), (tail[1][0] + 22, tail[1][1] - 10),
                           (tail[2][0] - 26, tail[2][1] - 6)], 6, closed=True), PAPER)
    hand_rrect(im, cx, cy, w, h, 64, fill=PAPER, outline=INK, width=9, amp=2.0, seed=4.2)
    # quyruğun birləşməsini təmizlə
    fill_poly(im, catmull([(lx + 78, ly + h - 10), (lx + 30, ly + h - 10), (lx + 34, ly + h - 44),
                           (lx + 110, ly + h - 22)], 5, closed=True), PAPER)
    put2(im, sprite(text, fpath, size, INK), cx, cy, anchor="mm")
    return im


@lru_cache(maxsize=None)
def cloud_sprite(lines: tuple, w: int = 560, h: int = 300, size: int = 74) -> Image.Image:
    """Fikir balonu (cloud)."""
    pad = 30
    im = Image.new("RGBA", (int((w + pad * 2) * S), int((h + pad * 2) * S)), (0, 0, 0, 0))
    cx, cy = pad + w / 2, pad + h / 2
    puffs = [(cx - w * 0.30, cy + h * 0.10, h * 0.34), (cx - w * 0.10, cy - h * 0.18, h * 0.36),
             (cx + w * 0.20, cy - h * 0.16, h * 0.34), (cx + w * 0.33, cy + h * 0.12, h * 0.32),
             (cx + w * 0.05, cy + h * 0.20, h * 0.34), (cx - w * 0.02, cy + h * 0.02, h * 0.40)]
    d = ImageDraw.Draw(im)
    for (x, y, r) in puffs:
        d.ellipse(((x - r - 9) * S, (y - r - 9) * S, (x + r + 9) * S, (y + r + 9) * S), fill=INK)
    for (x, y, r) in puffs:
        d.ellipse(((x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S), fill=PAPER)
    # mətn sətirləri
    n = len(lines)
    for i, ln in enumerate(lines):
        put2(im, sprite(ln, F_BRUSH, size, INK), cx, cy + (i - (n - 1) / 2) * size * 1.12, anchor="mm")
    return im


def sparkle(layer: Image.Image, x: float, y: float, r: float, t: float, color=AMBER, phase: float = 0.0) -> None:
    k = 0.6 + 0.4 * math.sin(t * 4.0 + phase)
    rr = r * k
    if rr < 1.5:
        return
    stroke(layer, [(x - rr, y), (x + rr, y)], width=max(3.0, rr * 0.34), fill=color)
    stroke(layer, [(x, y - rr), (x, y + rr)], width=max(3.0, rr * 0.34), fill=color)


# ----------------------------------------------------------------------------
# scenes
# ----------------------------------------------------------------------------
def scene_b1(layer: Image.Image, t: float) -> None:
    # DU içəri girir (soldan), sonra dayanır
    p = ease_out(clamp01(t / 0.95))
    cx = 330 + (720 - 330) * p
    moving = t < 0.95
    bob = (abs(math.sin(t * 11.0)) * 11 if moving else math.sin(t * 2.2) * 4)
    blink = t > 1.7 and (t % 2.4) < 0.11
    eyes = "closed" if blink else "open"
    draw_du(layer, cx, 880, 1.05, bob=bob, eyes=eyes, mouth="smile" if t > 0.9 else "o",
            arm_l=(-112, -96 + (math.sin(t * 5) * 10 if moving else 0)), arm_r=(112, -96), t=t)
    # danışıq balonu
    bp = clamp01((t - 0.62) / 0.36)
    if bp > 0:
        sc = 0.6 + 0.4 * ease_out_back(bp)
        put2(layer, bubble_sprite("Ja, klar!", F_BRUSH, 104), 1210, 330, scale=sc, angle=-2.0,
             alpha=clamp01(bp * 3))
    # qığılcımlar
    sparkle(layer, 1560, 250, 26, t, AMBER, 0.3)
    sparkle(layer, 1690, 420, 18, t, AMBER_LIGHT, 1.4)
    sparkle(layer, 960, 500, 16, t, WHITE, 2.2)


def _jar(layer: Image.Image, cx: float, top: float, bot: float, seed: float, draw_p: float = 1.0) -> None:
    w, h = 300, bot - top
    # şüşə (yarımşəffaf) ayrıca layla
    glass = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    g = ImageDraw.Draw(glass)
    body = wobble_pts(catmull(rrect_pts(cx - w / 2, top, cx + w / 2, bot, 46), 5, closed=True), 1.6, seed, True)
    neck = wobble_pts(catmull(rrect_pts(cx - 92, top - 52, cx + 92, top + 16, 16), 5, closed=True), 1.2, seed + 3, True)
    for poly in (neck, body):
        g.polygon([(x * S, y * S) for x, y in poly], fill=(235, 242, 250, 26))
    layer.alpha_composite(glass)
    hand_shape(layer, rrect_pts(cx - 92, top - 52, cx + 92, top + 16, 16), fill=None, outline=INK, width=8,
               closed=True, amp=1.2, seed=seed + 3, progress=draw_p, seg=5)
    hand_shape(layer, rrect_pts(cx - w / 2, top, cx + w / 2, bot, 46), fill=None, outline=INK, width=8,
               closed=True, amp=1.6, seed=seed, progress=draw_p, seg=5)
    # şüşə işığı (şəffaf ağ zolaq)
    hi = [(cx - w / 2 + 34, top + 60), (cx - w / 2 + 22, top + 200)]
    if draw_p >= 0.95:
        stroke(layer, hi, width=10, fill=(255, 255, 255, 70))


def scene_b2(layer: Image.Image, t: float) -> None:
    # yer xətti
    hand_line(layer, [(140, 792), (1780, 792)], width=8, fill=INK, amp=2.2, seed=1.3,
              progress=ease_out(clamp01(t / 0.45)))
    # bankaların konturu
    dp = ease_out(clamp01(t / 0.55))
    _jar(layer, 470, 300, 752, 2.1, dp)
    _jar(layer, 1160, 300, 752, 5.7, dp)
    put2(layer, sprite("ANDERE", F_BRUSH, 82, AMBER, 8, INK), 470, 196, alpha=clamp01((t - 0.25) / 0.3))
    put2(layer, sprite("DU", F_BRUSH, 92, BLUE, 8, INK), 1160, 194, alpha=clamp01((t - 0.3) / 0.3))

    # sol banka dolur (kürəciklər)
    rows_y = [752 - 40 - i * 53 for i in range(7)]
    balls = []
    for ri, y in enumerate(rows_y):
        if ri % 2 == 0:
            xs = (-88, -29, 30, 89)
            balls += [(470 + dx, y) for dx in xs]
        else:
            xs = (-59, 0, 59)
            balls += [(470 + dx, y) for dx in xs]
    t0, dt = 0.42, 0.072
    for i, (bx, by) in enumerate(balls):
        q = clamp01((t - (t0 + i * dt)) / 0.24)
        if q <= 0:
            continue
        sc = ease_out_back(q, 2.6)
        r = 27.5 * sc
        if r < 2:
            continue
        fill_circle(layer, bx, by, r, AMBER if i % 3 else AMBER_LIGHT)
        ring(layer, bx, by, r, 6.5, INK)
        fill_circle(layer, bx - r * 0.32, by - r * 0.34, r * 0.2, (255, 244, 214))
    # daşan ulduzlar
    for k, (sx, sy, ph) in enumerate(((300, 286, 0.0), (648, 268, 1.1), (470, 236, 2.0))):
        q = clamp01((t - 2.25 - k * 0.16) / 0.3)
        if q > 0:
            sparkle(layer, sx, sy - math.sin(t * 2.4 + ph) * 8, 24 * ease_out_back(q, 2.5), t, AMBER, ph)

    # sağ banka: bir qırıntı düşür
    q = clamp01((t - 2.72) / 0.30)
    if q > 0:
        cy = 300 + (752 - 44 - 300) * ease_in(q)
        fill_circle(layer, 1160, cy, 9.5, AMBER)
        ring(layer, 1160, cy, 9.5, 5, INK)

    # nəhəng "0 %"
    p = clamp01((t - 3.05) / 0.36)
    if p > 0:
        spr = sprite("0 %", F_BRUSH, 310, AMBER, 18, INK)
        put2(layer, spr, 1160, 468, scale=0.55 + 0.45 * ease_out_back(p, 2.2), angle=-6.0, alpha=clamp01(p * 4))
    # qığılcımlar
    sparkle(layer, 1670, 360, 22, t, WHITE, 0.4)
    sparkle(layer, 1740, 560, 16, t, AMBER, 1.9)


def scene_b3(layer: Image.Image, t: float) -> None:
    # lövhə
    bx0, by0, bx1, by1 = 170, 78, 1750, 908
    bcx, bcy, bw, bh = (bx0 + bx1) / 2, (by0 + by1) / 2, bx1 - bx0, by1 - by0
    hand_rrect(layer, bcx, bcy, bw, bh, 22, fill=PAPER, outline=INK, width=9, amp=2.4, seed=6.1)
    # yapışqan lentlər
    tape = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    td = ImageDraw.Draw(tape)
    for tx in (300, 1620):
        pts = rrect_pts(tx - 80, 52, tx + 80, 104, 8)
        td.polygon([(x * S, y * S) for x, y in pts], fill=(255, 214, 110, 175))
    layer.alpha_composite(tape)

    # başlıq + dalğalı alt xətt
    put2(layer, sprite("Selbstbehauptungstraining hilft", F_BRUSH, 82, INK), 960, 158,
         alpha=clamp01((t - 0.15) / 0.35))
    up = ease_out(clamp01((t - 0.45) / 0.5))
    if up > 0:
        xs = np.linspace(520, 1400, 90)
        wav = [(float(x), 228 + math.sin((x - 520) / 44.0) * 9) for x in xs]
        stroke(layer, wav, width=11, fill=AMBER, progress=up)

    # oxlar
    ax_p = ease_out(clamp01((t - 0.55) / 0.45))
    base_y = 770
    stroke(layer, [(330, base_y), (1590, base_y)], width=9, fill=INK, progress=ax_p)
    stroke(layer, [(330, base_y), (330, 330)], width=9, fill=INK, progress=ax_p)

    # barlar
    specs = [
        ("Stress", 0.52, 590, AMBER, 1.05),
        ("Angst", 0.30, 930, (125, 211, 252), 1.95),
        ("Depressivität", 0.21, 1270, CORAL, 2.85),
    ]
    scale_px = 400 / 0.52
    for label, d, cx, col, t0 in specs:
        p = clamp01((t - t0) / 0.62)
        hh = d * scale_px * ease_out_back(p, 1.4) if p > 0 else 0.0
        if hh > 6:
            hand_rrect(layer, cx, base_y - hh / 2, 186, hh, 12, fill=col, outline=INK, width=9, amp=1.5,
                       seed=cx * 0.01)
            # dəyər
            q = clamp01((t - t0 - 0.42) / 0.28)
            if q > 0:
                put2(layer, sprite(f"d = {d:.2f}".replace(".", ","), F_BRUSH, 68, INK), cx,
                     base_y - hh - 48 - (1 - ease_out(q)) * 14, alpha=q)
        # kateqoriya adı
        put2(layer, sprite(label, F_BRUSH, 68, INK), cx, 830, alpha=clamp01((t - 0.75) / 0.3))

    # kiçik qeydlər
    qa = clamp01((t - 3.6) / 0.4)
    if qa > 0:
        put2(layer, sprite("d = Effektstärke (0,2 klein · 0,5 mittel)", F_HAND, 40, INK), 205, 882,
             alpha=qa, anchor="lm")
        put2(layer, sprite("ElBarazi et al. 2024 · randomisiert · N = 100", F_HAND, 40, INK), 1715, 882,
             alpha=qa, anchor="rm")

    # DU təqdimatçı (lövhənin sol kənarında, işarə edir)
    arm_up = ease_out(clamp01((t - 2.7) / 0.5))
    bob = math.sin(t * 2.2) * 4
    hr = draw_du(layer, 142, 944, 0.66, bob=bob, eyes="open", mouth="smile",
                 arm_l=(-92, -66), arm_r=(104, -88 - 80 * arm_up), look=6, t=t)
    if arm_up > 0:
        tip = (hr[0] + 250 * arm_up, hr[1] - 210 * arm_up)
        stroke(layer, [hr, tip], width=8, fill=INK)
        fill_circle(layer, tip[0], tip[1], 9, AMBER)
        ring(layer, tip[0], tip[1], 9, 5, INK)


def scene_b4(layer: Image.Image, t: float) -> None:
    # DU fənərlə
    bob = math.sin(t * 2.3) * 4
    sw = math.sin(t * 2.0) * 8
    hr = draw_du(layer, 620, 900, 1.08, bob=bob, eyes="happy", mouth="grin", arm_l=(-112, -92),
                 arm_r=(156, -150 + sw), t=t)
    # fənər (əlində)
    lx, ly = hr[0] + 14, hr[1] + 54 + sw * 0.4
    stroke(layer, [(hr[0], hr[1] + 12), (lx, ly - 30)], width=8)
    put_glow(layer, lx, ly, 150, 0.55 + 0.14 * math.sin(t * 4.5))
    fill_circle(layer, lx, ly, 30, AMBER)
    ring(layer, lx, ly, 30, 8, INK)
    stroke(layer, [(lx - 16, ly - 26), (lx, ly - 46), (lx + 16, ly - 26)], width=8)
    stroke(layer, [(lx - 20, ly + 26), (lx + 20, ly + 26)], width=8)
    fill_circle(layer, lx - 8, ly - 8, 7, (255, 242, 200))

    # fikir balonu
    p = clamp01((t - 0.75) / 0.38)
    if p > 0:
        sc = 0.6 + 0.4 * ease_out_back(p)
        put2(layer, cloud_sprite(("Ich zähle", "mich mit."), 560, 300, 80), 1350, 430, scale=sc, angle=1.5,
             alpha=clamp01(p * 3))
        # baloncuklar (kiçik dairələr)
        for i, (qx, qy, qr) in enumerate(((790, 540, 13), (872, 502, 19), (975, 470, 25))):
            q = clamp01((t - 0.55 - i * 0.07) / 0.22)
            if q > 0:
                r = qr * ease_out_back(q, 2.4)
                fill_circle(layer, qx, qy, r, PAPER)
                ring(layer, qx, qy, r, 6, INK)
        # ürək
        hq = clamp01((t - 1.5) / 0.3)
        if hq > 0:
            hs = ease_out_back(hq, 2.6)
            hx, hy = 1640, 330 + math.sin(t * 3) * 6
            heart = []
            for i in range(40):
                a = 2 * math.pi * i / 40
                px = 16 * math.sin(a) ** 3
                py = -(13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a))
                heart.append((hx + px * hs * 1.9, hy + py * hs * 1.9))
            fill_poly(layer, heart, CORAL)
            stroke(layer, heart, width=7, closed=True)

    # brend
    q = clamp01((t - 3.12) / 0.42)
    if q > 0:
        spr = sprite("NeuroNächte", F_SCRIPT, 150, AMBER, 12, INK)
        put2(layer, spr, 1530, 905, scale=0.7 + 0.3 * ease_out_back(q, 2.2), angle=-3.0, alpha=clamp01(q * 3))
    sparkle(layer, 280, 300, 24, t, AMBER, 0.2)
    sparkle(layer, 1680, 650, 18, t, AMBER_LIGHT, 1.1)
    sparkle(layer, 1030, 220, 16, t, WHITE, 2.4)


SCENES = [
    dict(key="b1", fn=scene_b1, dur=3.4, vo="vo_b1.mp3", vo_start=0.30,
         caption="Du sagst Ja. Wieder."),
    dict(key="b2", fn=scene_b2, dur=5.6, vo="vo_b2.mp3", vo_start=0.35,
         caption="Für alle gibst du alles. Und für dich? Bleibt null."),
    dict(key="b3", fn=scene_b3, dur=7.5, vo="vo_b3.mp3", vo_start=0.40,
         caption="Eine Studie mit 100 Studierenden: Selbstbehauptungstraining hilft – gegen Stress, Angst und Depressivität."),
    dict(key="b4", fn=scene_b4, dur=4.4, vo="vo_b4.mp3", vo_start=0.40,
         caption="Also: Zähl dich beim nächsten Mal mit."),
]


# ----------------------------------------------------------------------------
# captions + frame
# ----------------------------------------------------------------------------
def caption_lines(text: str, size: int = 48, max_w: int = 1560) -> list[str]:
    f = font(F_BRUSH, size * S)
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    lines, cur = [], ""
    for w in text.split():
        trial = (cur + " " + w).strip()
        if d.textlength(trial, font=f) / S <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def draw_caption(layer: Image.Image, text: str, alpha: float, dy: float = 0.0) -> None:
    size = 48
    lines = caption_lines(text, size)
    while len(lines) > 2 and size > 34:
        size -= 3
        lines = caption_lines(text, size)
    y0 = 998 - (len(lines) - 1) * 29 + dy
    for i, ln in enumerate(lines):
        put2(layer, sprite(ln, F_BRUSH, size, WHITE, 9, (8, 10, 14)), W / 2, y0 + i * 58, alpha=alpha)


def render_frame(idx: int, t: float) -> Image.Image:
    sc = SCENES[idx]
    layer = new_layer()
    sc["fn"](layer, t)
    # altyazı
    if sc.get("caption"):
        vo_end = sc["vo_start"] + sc["vo_dur"] - 0.22
        t_in = clamp01((t - sc["vo_start"] + 0.08) / 0.2)
        t_out = clamp01((min(sc["dur"] - 0.15, vo_end) - t) / 0.2)
        a = min(t_in, t_out)
        if a > 0:
            draw_caption(layer, sc["caption"], a, dy=(1 - ease_out(t_in)) * 10)
    frame = BG.copy()
    frame.alpha_composite(down(layer))
    return frame.convert("RGB")


# ----------------------------------------------------------------------------
# audio + encode
# ----------------------------------------------------------------------------
def decode_audio(path: Path, sr: int = SR) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", str(sr), "-"],
        check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def probe_dur(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True).stdout.strip()
    return float(out)


def build_audio(total_s: float, tmp_wav: Path) -> None:
    total = int(round(total_s * SR))
    track = np.zeros(total, dtype=np.float32)
    t0 = 0.0
    for sc in SCENES:
        pcm = decode_audio(ASSETS / sc["vo"])
        start = int(round((t0 + sc["vo_start"]) * SR))
        end = min(total, start + len(pcm))
        track[start:end] += pcm[: end - start]
        t0 += sc["dur"]
    n = int(0.05 * SR)
    track[:n] *= np.linspace(0, 1, n, dtype=np.float32)
    track[-n:] *= np.linspace(1, 0, n, dtype=np.float32)
    peak = float(np.max(np.abs(track))) or 1.0
    track = np.clip(track / peak * 0.89, -1, 1)
    with wave.open(str(tmp_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((track * 32767).astype(np.int16).tobytes())


def render_video(out_path: Path) -> None:
    for sc in SCENES:
        sc["vo_dur"] = probe_dur(ASSETS / sc["vo"])
    total_s = sum(sc["dur"] for sc in SCENES)
    tmp_wav = out_path.with_suffix(".wav")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    build_audio(total_s, tmp_wav)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", str(tmp_wav),
        "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart", "-shortest", str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None
    done = 0
    for idx, sc in enumerate(SCENES):
        nf = int(round(sc["dur"] * FPS))
        for k in range(nf):
            t = k / FPS
            arr = np.asarray(render_frame(idx, t), dtype=np.float32)
            fin = clamp01(t / 0.18)
            fout = clamp01((sc["dur"] - t - 1.0 / FPS) / 0.18)
            g = min(fin, fout) if 0 < idx < len(SCENES) - 1 else (fin if idx == 0 else fout)
            if g < 0.999:
                arr = arr * (g * g * (3 - 2 * g))
            proc.stdin.write(arr.astype(np.uint8).tobytes())
            done += 1
    proc.stdin.close()
    rc = proc.wait()
    tmp_wav.unlink(missing_ok=True)
    if rc != 0:
        raise SystemExit(f"ffmpeg failed: {rc}")
    print(f"OK {out_path} — {done} frames ({done / FPS:.1f}s)")


def render_stills(out_dir: Path, times: list[float]) -> None:
    for sc in SCENES:
        sc["vo_dur"] = probe_dur(ASSETS / sc["vo"])
    out_dir.mkdir(parents=True, exist_ok=True)
    for idx, sc in enumerate(SCENES):
        for frac in times:
            img = render_frame(idx, frac * sc["dur"])
            img.save(out_dir / f"B_{idx + 1}_{int(frac * 100):03d}.jpg", quality=86)
    print("stills ->", out_dir)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out/stil_B.mp4")
    ap.add_argument("--stills", default="")
    ap.add_argument("--times", default="0.25,0.6,0.9")
    args = ap.parse_args()
    if args.stills:
        render_stills(Path(args.stills), [float(x) for x in args.times.split(",") if x.strip()])
    else:
        render_video(Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
