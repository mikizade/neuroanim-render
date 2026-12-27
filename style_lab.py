#!/usr/bin/env python3
"""Stil laboratoriyası — 3-cü tərəf skill-lərdən seçilmiş stillərin server renderi.

Hər stil 3-cü tərəf repo-nun kataloqundakı "style recipe" əsasında öz kodumuzla
(PIL + numpy + ffmpeg) çəkilir. 1920x1080, 30 fps, VO = assets/style_test/vo_*.mp3.

Lokal yalnız `--stills` ilə kadr yoxlanılır; final MP4 serverdə (GitHub Actions) render olunur.

İstifadə:
  python3 style_lab.py --stills /tmp/prev --only collage_explainer,emil_ui
  python3 style_lab.py --style collage_explainer --out out/stil_xxx.mp4
"""
from __future__ import annotations

import argparse
import math
import subprocess
import sys
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets" / "style_test"
W, H = 1920, 1080
FPS = 30
SR = 44100

PAPER = (243, 236, 220)
CREAM = (240, 233, 216)
NAVY = (18, 26, 45)
INK = (16, 20, 27)
AMBER = (245, 165, 36)
AMBER_L = (255, 198, 88)
ICE = (125, 211, 252)
CORAL = (240, 126, 108)
WHITE = (255, 255, 255)
VERM = (216, 61, 67)
GREY = (150, 160, 178)


def _find(cands):
    for c in cands:
        if Path(c).exists():
            return c
    raise FileNotFoundError(f"font not found: {cands}")


F_SANS = _find([
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
])
F_SERIF = _find([
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
])
F_MONO = _find([
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
])
F_BRUSH = str(ASSETS / "Kalam-Bold.ttf")
F_HAND = str(ASSETS / "PatrickHand-Regular.ttf")
F_SCRIPT = str(ASSETS / "Caveat.ttf")


# ----------------------------------------------------------------------------
# math / easing
# ----------------------------------------------------------------------------
def clamp01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def lerp(a, b, t):
    return a + (b - a) * t


def ease_out(p: float) -> float:
    p = clamp01(p)
    return 1.0 - (1.0 - p) ** 3


def ease_in(p: float) -> float:
    p = clamp01(p)
    return p * p * p


def ease_in_out(p: float) -> float:
    p = clamp01(p)
    return 0.5 - 0.5 * math.cos(math.pi * p)


def ease_out_back(p: float, s: float = 1.8) -> float:
    p = clamp01(p)
    return 1.0 + (s + 1.0) * (p - 1.0) ** 3 + s * (p - 1.0) ** 2


def ease_out_elastic(p: float, amp: float = 0.14, freq: float = 3.2) -> float:
    p = clamp01(p)
    if p in (0.0, 1.0):
        return p
    return 1.0 + amp * math.exp(-5.5 * p) * math.sin(2 * math.pi * freq * p) - (1 - p) ** 2 * 0.0 - (1.0 - p) / (1.0 - p + 1e-9) * 0.0 + ((1 - p) * 0.0)


def popv(t: float, t0: float, d: float = 0.35, s: float = 1.8):
    """(scale, alpha) — 0-dan overshoot ilə açılan element."""
    p = clamp01((t - t0) / d)
    if p <= 0:
        return 0.0, 0.0
    return ease_out_back(p, s), min(1.0, p * 4.0)


def fadev(t: float, t0: float, d: float = 0.35):
    """(offset_1_to_0, alpha) — aşağıdan sürüşərək gələn element."""
    p = clamp01((t - t0) / d)
    return 1.0 - ease_out(p), min(1.0, p * 3.5)


# ----------------------------------------------------------------------------
# fonts / sprites / paste
# ----------------------------------------------------------------------------
@lru_cache(maxsize=None)
def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(path, size)
    if path == F_SCRIPT:
        try:
            f.set_variation_by_axes([700])
        except Exception:
            pass
    return f


def _rgba(c):
    return c if len(c) == 4 else (c[0], c[1], c[2], 255)


@lru_cache(maxsize=None)
def text_spr(text: str, fpath: str, size: int, fill, stroke: int = 0, stroke_fill=(0, 0, 0), pad: int | None = None) -> Image.Image:
    f = font(fpath, size)
    tmp = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    bb = tmp.textbbox((0, 0), text, font=f, stroke_width=stroke)
    p = pad if pad is not None else max(4, stroke + 4)
    w, h = bb[2] - bb[0] + 2 * p, bb[3] - bb[1] + 2 * p
    im = Image.new("RGBA", (max(1, w), max(1, h)), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((p - bb[0], p - bb[1]), text, font=f, fill=_rgba(fill),
                            stroke_width=stroke, stroke_fill=_rgba(stroke_fill))
    return im


def spr_scaled(spr: Image.Image, scale: float = 1.0, angle: float = 0.0, alpha: float = 1.0) -> Image.Image:
    im = spr
    if abs(scale - 1.0) > 0.003:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.LANCZOS)
    if abs(angle) > 0.05:
        im = im.rotate(angle, resample=Image.BICUBIC, expand=True)
    if alpha < 0.995:
        a = im.getchannel("A").point(lambda v: int(v * max(0.0, alpha)))
        im = im.copy()
        im.putalpha(a)
    return im


def _safe_composite(dst: Image.Image, src: Image.Image, x: int, y: int) -> None:
    lx, ly = max(0, x), max(0, y)
    rx, ry = min(dst.width, x + src.width), min(dst.height, y + src.height)
    if rx <= lx or ry <= ly:
        return
    dst.alpha_composite(src, (lx, ly), (lx - x, ly - y, rx - x, ry - y))


def paste(base: Image.Image, spr: Image.Image, cx: float, cy: float, scale: float = 1.0,
          angle: float = 0.0, alpha: float = 1.0, anchor: str = "mm") -> None:
    if alpha <= 0.004 or scale <= 0.01:
        return
    im = spr_scaled(spr, scale, angle, alpha)
    if anchor == "mm":
        x, y = cx - im.width / 2, cy - im.height / 2
    elif anchor == "lm":
        x, y = cx, cy - im.height / 2
    elif anchor == "rm":
        x, y = cx - im.width, cy - im.height / 2
    elif anchor == "lt":
        x, y = cx, cy
    else:
        x, y = cx, cy
    _safe_composite(base, im, int(round(x)), int(round(y)))


def camera_zoom(img: Image.Image, zoom: float = 1.0, cx: float = W / 2, cy: float = H / 2, pan=(0.0, 0.0)) -> Image.Image:
    if abs(zoom - 1.0) < 0.0015 and abs(pan[0]) < 0.4 and abs(pan[1]) < 0.4:
        return img
    w, h = img.size
    cw, ch = w / zoom, h / zoom
    x0 = min(max(0.0, cx + pan[0] - cw / 2), w - cw)
    y0 = min(max(0.0, cy + pan[1] - ch / 2), h - ch)
    return img.crop((int(round(x0)), int(round(y0)), int(round(x0 + cw)), int(round(y0 + ch)))).resize((w, h), Image.LANCZOS)


@lru_cache(maxsize=None)
def glow_spr(radius: int, color: tuple) -> Image.Image:
    r = int(radius)
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1].astype(np.float32)
    d = np.sqrt(xx * xx + yy * yy) / max(1.0, r)
    a = np.clip(np.exp(-(d * 2.1) ** 2) * 0.85 + np.exp(-(d * 1.15) ** 2) * 0.20, 0, 1)
    arr = np.zeros((2 * r + 1, 2 * r + 1, 4), dtype=np.uint8)
    arr[..., 0], arr[..., 1], arr[..., 2] = color[:3]
    arr[..., 3] = (a * 235).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def glow_at(base: Image.Image, cx: float, cy: float, r: float, alpha: float = 1.0, color=(255, 186, 84)) -> None:
    if alpha <= 0.004 or r <= 1:
        return
    spr = glow_spr(128, color)
    paste(base, spr, cx, cy, scale=r / 128.0, alpha=clamp01(alpha))


@lru_cache(maxsize=None)
def gradient(top: tuple, bottom: tuple, mid: tuple | None = None, midpos: float = 0.5, w: int = W, h: int = H) -> Image.Image:
    arr = np.zeros((h, w, 4), np.uint8)
    arr[..., 3] = 255
    ys = np.linspace(0, 1, h, dtype=np.float32)
    top_a, bot_a = np.array(top, np.float32), np.array(bottom, np.float32)
    if mid is None:
        col = top_a[None, :] * (1 - ys[:, None]) + bot_a[None, :] * ys[:, None]
    else:
        mid_a = np.array(mid, np.float32)
        col = np.where((ys < midpos)[:, None],
                       top_a + (mid_a - top_a) * (ys / midpos)[:, None],
                       mid_a + (bot_a - mid_a) * ((ys - midpos) / (1 - midpos))[:, None])
    arr[..., :3] = np.clip(col[:, None, :], 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def with_shadow(spr: Image.Image, blur: int = 16, offset=(10, 14), alpha: int = 120) -> Image.Image:
    pad = blur * 2 + max(abs(offset[0]), abs(offset[1])) + 2
    w, h = spr.width + 2 * pad, spr.height + 2 * pad
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    a = spr.getchannel("A").point(lambda v: int(v * alpha / 255))
    black = Image.new("RGBA", spr.size, (0, 0, 0, 255))
    black.putalpha(a)
    sh.alpha_composite(black, (pad + offset[0], pad + offset[1]))
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    out.alpha_composite(sh)
    out.alpha_composite(spr, (pad, pad))
    return out


def gradient_text_fill(fpath: str, size: int, text: str, top, bottom, stroke: int = 0, stroke_fill=(0, 0, 0), pad: int | None = None) -> Image.Image:
    mask = text_spr(text, fpath, size, WHITE, stroke, stroke_fill, pad)
    w, h = mask.size
    grad = gradient(tuple(top), tuple(bottom), w=w, h=h)
    grad.putalpha(mask.getchannel("A"))
    return grad


# ----------------------------------------------------------------------------
# captions, style tag, grain
# ----------------------------------------------------------------------------
def _wrap(text: str, fpath: str, size: int, max_w: int) -> list[str]:
    f = font(fpath, size)
    d = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if d.textlength(trial, font=f) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def draw_caption(img: Image.Image, text: str, alpha: float, y_bottom: int = 1042) -> None:
    if alpha <= 0.01 or not text:
        return
    size = 48
    lines = _wrap(text, F_SANS, size, 1560)
    while len(lines) > 2 and size > 32:
        size -= 3
        lines = _wrap(text, F_SANS, size, 1560)
    if len(lines) > 2:
        lines = lines[:2]
        lines[1] = lines[1].rstrip() + " …"
    d = ImageDraw.Draw(img)
    f = font(F_SANS, size)
    for i, ln in enumerate(lines):
        bb = d.textbbox((0, 0), ln, font=f, stroke_width=6)
        cx = (W - (bb[2] - bb[0])) / 2 - bb[0]
        base_y = y_bottom - (len(lines) - 1 - i) * (size + 12)
        cy = base_y - (bb[3] - bb[1]) / 2 - bb[1]
        d.text((cx, cy), ln, font=f, fill=(255, 255, 255, int(255 * alpha)),
               stroke_width=6, stroke_fill=(6, 8, 14, int(230 * alpha)))


@lru_cache(maxsize=None)
def tag_sprite(main: str, sub: str) -> Image.Image:
    t1 = text_spr("STIL", F_SANS, 24, (170, 180, 198), pad=2)
    t2 = text_spr("· " + main, F_SANS, 28, WHITE, pad=2)
    t3 = text_spr(sub, F_SANS, 22, GREY, pad=2)
    sep = 18
    dot = 16
    padx, pady = 22, 14
    wtxt = dot + 12 + t1.width + 8 + t2.width + sep + t3.width
    hgt = max(t2.height, t3.height) + pady * 2
    spr = Image.new("RGBA", (wtxt + padx * 2, hgt), (0, 0, 0, 0))
    d = ImageDraw.Draw(spr)
    d.rounded_rectangle((0, 0, spr.width - 1, spr.height - 1), radius=hgt // 2, fill=(8, 10, 16, 190), outline=(255, 255, 255, 34), width=2)
    cy = hgt // 2
    d.ellipse((padx, cy - dot // 2, padx + dot, cy + dot // 2), fill=AMBER + (255,))
    x = padx + dot + 12
    _safe_composite(spr, t1, int(x), int(cy - t1.height / 2))
    x += t1.width + 8
    _safe_composite(spr, t2, int(x), int(cy - t2.height / 2))
    x += t2.width + sep // 2
    d.line((x, 12, x, hgt - 12), fill=(255, 255, 255, 46), width=2)
    x += sep - 6
    _safe_composite(spr, t3, int(x), int(cy - t3.height / 2))
    return spr


def draw_tag(img: Image.Image, main: str, sub: str, alpha: float = 1.0) -> None:
    if alpha <= 0.01:
        return
    spr = tag_sprite(main, sub)
    paste(img, spr, 42, 40, alpha=alpha, anchor="lt")


@lru_cache(maxsize=None)
def grain_bank(strength: int = 7, seed: int = 3) -> tuple:
    rng = np.random.default_rng(seed)
    return tuple(rng.normal(0, 1.0, (H, W)).astype(np.float32) for _ in range(4))


def add_grain(img: Image.Image, strength: float, idx: int) -> Image.Image:
    if strength <= 0:
        return img
    bank = grain_bank()
    g = bank[idx % 4] * strength
    arr = np.asarray(img.convert("RGB"), np.float32) + g[..., None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB").convert("RGBA")


# ----------------------------------------------------------------------------
# registry
# ----------------------------------------------------------------------------
STYLES: dict[str, dict] = {}


def style(key: str, **kw):
    def deco(fn):
        STYLES[key] = dict(fn=fn, **kw)
        return fn
    return deco


# ============================================================================
# 1) COLLAGE EXPLAINER — heygen-com/hyperframes (style-sampling)
# ============================================================================
@lru_cache(maxsize=None)
def collage_bg() -> Image.Image:
    rng = np.random.default_rng(11)
    base = np.array(PAPER, np.float32)
    arr = np.ones((H, W, 3), np.float32) * base
    low = rng.normal(0, 1, (18, 32)).astype(np.float32)
    low = (low - low.min()) / (np.ptp(low) + 1e-6)
    low = np.asarray(Image.fromarray((low * 255).astype(np.uint8)).resize((W, H), Image.BICUBIC), np.float32) / 255 - 0.5
    arr += low[..., None] * 15
    arr += rng.normal(0, 3.2, (H, W, 1)).astype(np.float32)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r = np.sqrt(((xx / W - 0.5) * 1.05) ** 2 + ((yy / H - 0.5) * 1.1) ** 2)
    arr *= (1 - 0.24 * np.clip((r - 0.42) / 0.5, 0, 1) ** 1.5)[..., None]
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    d = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(d)
    for gy in range(10, H, 13):
        for gx in range(10 + (gy // 13 % 2) * 6, W, 13):
            dd.ellipse((gx - 1, gy - 1, gx + 1, gy + 1), fill=(20, 26, 40, 22))
    img.alpha_composite(d)
    return img


@lru_cache(maxsize=None)
def torn_strip(w: int, h: int, color, seed: float, edge: int = 20) -> Image.Image:
    rng = np.random.default_rng(int(seed * 97) + 5)
    pts = []
    for x in range(0, w + 1, 26):
        pts.append((x + rng.uniform(-5, 5), rng.uniform(0, 5)))
    for y in range(0, h + 1, 22):
        pts.append((w + rng.uniform(-3, edge * 0.5), y + rng.uniform(-5, 5)))
    for x in range(w, -1, -26):
        pts.append((x + rng.uniform(-5, 5), h + rng.uniform(-5, 0)))
    for y in range(h, -1, -22):
        pts.append((rng.uniform(-edge * 0.5, 3), y + rng.uniform(-5, 5)))
    im = Image.new("RGBA", (w + edge * 2 + 16, h + 20), (0, 0, 0, 0))
    poly = [(x + edge + 8, y + 10) for x, y in pts]
    ImageDraw.Draw(im).polygon(poly, fill=_rgba(color))
    # fibers
    dd = ImageDraw.Draw(im)
    for _ in range(int(w * h / 260)):
        x = rng.uniform(edge, w + edge)
        y = rng.uniform(4, h + 16)
        ln = rng.uniform(4, 14)
        col = (255, 255, 255, 22) if rng.random() < 0.5 else (0, 0, 0, 18)
        dd.line((x, y, x + ln, y + rng.uniform(-1, 1)), fill=col, width=1)
    return im


@lru_cache(maxsize=None)
def halftone_photo() -> Image.Image:
    src = Image.open(ASSETS / "flow_hero_close.jpg").convert("L")
    crop = src.crop((230, 10, 980, 756)).resize((520, 560), Image.LANCZOS)
    crop = ImageOps.autocontrast(crop, cutoff=2)
    gw, gh = 104, 112
    cell = 5
    small = np.asarray(crop.resize((gw, gh), Image.LANCZOS), np.float32) / 255.0
    paper = np.array([236, 226, 205], np.float32)
    ink = np.array([16, 24, 42], np.float32)
    out = np.ones((gh * cell, gw * cell, 4), np.float32)
    out[..., :3] = paper
    out[..., 3] = 255
    im = Image.fromarray(out.astype(np.uint8), "RGBA")
    d = ImageDraw.Draw(im)
    for j in range(gh):
        for i in range(gw):
            r = (1.0 - float(small[j, i])) * 3.5
            if r > 0.35:
                cx, cy = i * cell + cell / 2, j * cell + cell / 2
                d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(int(ink[0]), int(ink[1]), int(ink[2]), 255))
    # polaroid frame
    frame = 26
    pol = Image.new("RGBA", (im.width + frame * 2, im.height + frame * 2 + 26), (242, 236, 222, 255))
    pol.alpha_composite(im, (frame, frame))
    ImageDraw.Draw(pol).rectangle((frame - 2, frame - 2, frame + im.width + 1, frame + im.height + 1),
                                  outline=(20, 26, 40, 90), width=3)
    return with_shadow(pol, blur=18, offset=(12, 16), alpha=110)


@lru_cache(maxsize=None)
def collage_kicker() -> Image.Image:
    st = torn_strip(640, 72, NAVY, 1.3)
    txt = text_spr("STUDIE  ·  HORNE ET AL. 2020", F_SANS, 30, CREAM, pad=2)
    _safe_composite(st, txt, int((st.width - txt.width) / 2), int((st.height - txt.height) / 2))
    return with_shadow(st, 8, (4, 6), 80)


@lru_cache(maxsize=None)
def collage_year() -> Image.Image:
    st = torn_strip(560, 128, AMBER, 4.1)
    txt = text_spr("7 Jahre", F_SERIF, 112, NAVY, pad=2)
    _safe_composite(st, txt, int((st.width - txt.width) / 2), int((st.height - txt.height) / 2))
    return with_shadow(st, 10, (5, 8), 95)


@lru_cache(maxsize=None)
def collage_note() -> Image.Image:
    st = torn_strip(760, 70, (33, 46, 74), 7.7)
    txt = text_spr("GEBEN  ⇄  ZUFRIEDENHEIT", F_SANS, 32, CREAM, pad=2)
    _safe_composite(st, txt, int((st.width - txt.width) / 2), int((st.height - txt.height) / 2))
    return with_shadow(st, 8, (4, 6), 85)


@lru_cache(maxsize=None)
def tape_sprite(w: int, h: int, seed: float) -> Image.Image:
    st = torn_strip(w, h, (226, 205, 150, 190), seed, edge=10)
    return st


@style("collage_explainer", dur=9.6, vo="vo_a4.mp3", vo_start=0.7, grain=3.5,
       caption="1.340 Paare, 7 Jahre: Geben und Zufriedenheit verstärken sich gegenseitig.",
       tag=("Collage Explainer", "heygen/hyperframes · style-sampling"))
def draw_collage(t: float) -> Image.Image:
    img = collage_bg().copy()
    # right: halftone polaroid
    q = clamp01((t - 0.85) / 0.85)
    px = lerp(1560, 1425, ease_out(q))
    pact = min(1.0, q * 3)
    paste(img, halftone_photo(), px, 520 + math.sin(t * 0.9) * 4, scale=0.95 + 0.05 * ease_out(q), angle=3.2, alpha=pact)
    # tape on photo corners
    tq = popv(t, 1.7, 0.3)
    if tq[1] > 0:
        paste(img, tape_sprite(150, 34, 2.2), 1162, 196, scale=tq[0], angle=-34, alpha=tq[1] * 0.95)
        paste(img, tape_sprite(150, 34, 5.5), 1648, 214, scale=tq[0], angle=38, alpha=tq[1] * 0.95)
    # left column
    sc, al = popv(t, 0.22, 0.36)
    paste(img, collage_kicker(), 455, 170, scale=sc, angle=-2.2, alpha=al)
    sc, al = popv(t, 0.42, 0.4)
    paste(img, text_spr("1.340", F_SERIF, 250, NAVY, pad=6), 480, 392, scale=sc, angle=-2.5, alpha=al)
    sc, al = popv(t, 0.62, 0.36)
    paste(img, text_spr("Paare", F_SERIF, 104, (40, 52, 78), pad=4), 490, 588, scale=sc, angle=-2.5, alpha=al)
    sc, al = popv(t, 1.6, 0.42, 2.0)
    paste(img, collage_year(), 530, 752, scale=sc, angle=1.8, alpha=al)
    sc, al = popv(t, 3.05, 0.4)
    paste(img, collage_note(), 520, 880, scale=0.6 + 0.4 * sc, angle=-1.2, alpha=al)
    # small amber circular stamp bottom-left
    sc, al = popv(t, 4.4, 0.35)
    if al > 0:
        stamp = Image.new("RGBA", (140, 140), (0, 0, 0, 0))
        sd = ImageDraw.Draw(stamp)
        sd.ellipse((6, 6, 134, 134), outline=VERM + (235,), width=8)
        stxt = text_spr("009", F_SANS, 46, VERM, pad=2)
        _safe_composite(stamp, stxt, int(70 - stxt.width / 2), int(70 - stxt.height / 2))
        paste(img, stamp, 130, 900, scale=sc, angle=-12, alpha=al)
    z = 1.0 + 0.04 * ease_in_out(clamp01(t / 9.6))
    img = camera_zoom(img, zoom=z, pan=(lerp(-8, 8, clamp01(t / 9.6)), 0))
    return img


# ============================================================================
# 2) UI MOTION — emilkowalski/skills (improve-animations / emil-design-eng)
# ============================================================================
@lru_cache(maxsize=None)
def emil_bg() -> Image.Image:
    img = gradient((10, 12, 19), (19, 23, 35))
    glow_at(img, 280, 860, 620, 0.16, (245, 165, 36))
    glow_at(img, 1680, 200, 560, 0.16, (90, 150, 230))
    return img


@lru_cache(maxsize=None)
def emil_panel() -> Image.Image:
    w, h = 1010, 820
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((2, 2, w - 3, h - 3), radius=46, fill=(17, 20, 29, 252), outline=(46, 54, 72, 255), width=3)
    d.ellipse((56, 56, 70, 70), fill=AMBER + (255,))
    kick = text_spr("BENACHRICHTIGUNG · SELBSTAUFGABE", F_MONO, 26, (150, 160, 180), pad=2)
    _safe_composite(im, kick, 86, 44)
    title = text_spr("Bitte bestätigen", F_SANS, 54, WHITE, pad=2)
    _safe_composite(im, title, 54, 100)
    d.line((56, 182, w - 56, 182), fill=(44, 52, 70, 255), width=3)
    hint = text_spr("Tippen zum Bestätigen", F_SANS, 28, (120, 130, 150), pad=2)
    _safe_composite(im, hint, int(w / 2 - hint.width / 2), 566)
    return with_shadow(im, blur=28, offset=(0, 22), alpha=150)


@lru_cache(maxsize=None)
def emil_button() -> Image.Image:
    w, h = 640, 176
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=88, fill=(245, 165, 36, 255))
    d.rounded_rectangle((0, 0, w - 1, h // 2), radius=88, fill=(255, 190, 76, 140))
    d.rounded_rectangle((8, 8, w - 9, h - 9), radius=80, outline=(255, 214, 130, 120), width=3)
    txt = text_spr("Ja", F_SANS, 88, (16, 18, 26), pad=4)
    _safe_composite(im, txt, int(w / 2 - txt.width / 2), int(h / 2 - txt.height / 2 + 2))
    return im


@lru_cache(maxsize=None)
def emil_cursor() -> Image.Image:
    im = Image.new("RGBA", (64, 78), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pts = [(10, 8), (10, 58), (23, 46), (32, 68), (42, 63), (33, 42), (52, 42)]
    d.polygon(pts, fill=(255, 255, 255, 255), outline=(10, 12, 18, 255))
    d.line(pts + [pts[0]], fill=(10, 12, 18, 255), width=4, joint="curve")
    return im.filter(ImageFilter.GaussianBlur(0.6))


def _check_circle(r: int = 17) -> Image.Image:
    im = Image.new("RGBA", (r * 2 + 8, r * 2 + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = r + 4
    d.ellipse((c - r, c - r, c + r, c + r), fill=AMBER + (255,))
    d.line([(c - 8, c), (c - 2, c + 7), (c + 9, c - 7)], fill=(16, 18, 26, 255), width=5, joint="curve")
    return im


def _toast_card(width: int, height: int) -> Image.Image:
    im = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, width - 1, height - 1), radius=20,
                                         fill=(26, 31, 44, 252), outline=(56, 66, 88, 255), width=2)
    return im


@style("emil_ui", dur=6.4, vo="vo_a1.mp3", vo_start=0.45,
       caption="Du sagst Ja. Wieder einmal.",
       tag=("UI Motion", "emilkowalski/skills · improve-animations"))
def draw_emil(t: float) -> Image.Image:
    img = emil_bg().copy()
    # panel in
    py_off, pal = fadev(t, 0.0, 0.45)
    py_off *= 0.001
    px, py = 960, 116 + (0.0 if pal > 0 else 0)
    # custom panel enter: translate + alpha
    p_off = (1 - ease_out(clamp01(t / 0.45))) * 30
    paste(img, emil_panel(), px, 116 + 410 + p_off, alpha=min(1.0, clamp01(t / 0.3) * 1.0 + 0.15))
    top = 116
    # button
    press = 0.0
    if 1.02 <= t < 1.46:
        down = ease_out(clamp01((t - 1.02) / 0.10))
        up = ease_out(clamp01((t - 1.34) / 0.12))
        press = down * (1 - up)
    if 1.46 <= t < 1.9:
        press = max(0.0, (1 - ease_out(clamp01((t - 1.46) / 0.35))) * 0.25)
    bscale = 1.0 - 0.075 * press
    # clicked glow
    cg = clamp01((t - 1.44) / 0.25)
    if cg > 0:
        glow_at(img, 960, top + 330, 330, 0.28 * cg, (245, 165, 36))
    paste(img, emil_button(), 960, top + 330, scale=bscale)
    # ripple
    if 1.46 <= t <= 2.1:
        rq = (t - 1.46) / 0.64
        rr = 110 + 250 * ease_out(rq)
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(ov).ellipse((960 - rr, top + 330 - rr * 0.62, 960 + rr, top + 330 + rr * 0.62),
                                   outline=(255, 198, 88, int(150 * (1 - rq))), width=7)
        img.alpha_composite(ov)
    # cursor
    cx, cy, ca = 1330, 760, 0.0
    if t >= 0.35:
        q = clamp01((t - 0.35) / 0.62)
        e = ease_in_out(q)
        cx = lerp(1330, 1058, e)
        cy = lerp(720, top + 330 + 26, e)
        ca = min(1.0, q * 3) * (1 - clamp01((t - 1.6) / 0.4))
        if t > 1.5:
            q2 = ease_in_out(clamp01((t - 1.5) / 0.55))
            cx = lerp(1058, 1260, q2)
            cy = lerp(top + 356, 800, q2)
        csc = 1.0 - 0.14 * press
        paste(img, emil_cursor(), cx, cy, scale=csc, angle=-8, alpha=ca)
    # toasts (staggered)
    toasts = [
        (1.70, "Ja gesagt.", "ease-out · 320 ms", None),
        (2.16, "Wieder einmal.", "spring · 420 ms", None),
        (2.64, "Dein Licht", "stagger · 180 ms", "licht"),
    ]
    card = _toast_card(878, 72)
    for i, (t0, label, note, extra) in enumerate(toasts):
        q = clamp01((t - t0) / 0.42)
        if q <= 0:
            continue
        yoff = (1 - ease_out_back(q, 2.1)) * 38
        al = min(1.0, q * 4)
        yc = top + 562 + i * 82 + yoff
        paste(img, card, 960, yc, alpha=al)
        paste(img, _check_circle(15), 590, yc, alpha=al)
        paste(img, text_spr(label, F_SANS, 34, WHITE, pad=2), 628, yc, anchor="lm", alpha=al)
        paste(img, text_spr(note, F_MONO, 22, GREY, pad=2), 1320, yc, anchor="rm", alpha=al)
        if extra == "licht":
            # light bar 100% -> 70%
            bx0, bx1, by = 1040, 1210, yc
            fill_q = 1.0 - 0.30 * ease_in_out(clamp01((t - 3.5) / 1.7))
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            od = ImageDraw.Draw(ov)
            od.rounded_rectangle((bx0, by - 6, bx1, by + 6), radius=6, fill=(44, 52, 70, int(255 * al)))
            od.rounded_rectangle((bx0, by - 6, bx0 + (bx1 - bx0) * fill_q, by + 6), radius=6, fill=(245, 165, 36, int(255 * al)))
            img.alpha_composite(ov)
            pct = text_spr(f"{int(round(100 * fill_q))} %", F_MONO, 24, (210, 218, 232), pad=2)
            paste(img, pct, 1318, yc, anchor="rm", alpha=al)
    return img


# ============================================================================
# 3) GSAP TIMELINE + STAGGER — greensock/gsap-skills
# ============================================================================
@lru_cache(maxsize=None)
def gsap_bg() -> Image.Image:
    img = gradient((9, 11, 17), (15, 19, 30))
    glow_at(img, 250, 880, 640, 0.13, (245, 165, 36))
    glow_at(img, 1680, 160, 560, 0.13, (90, 160, 240))
    d = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(d)
    for y in range(24, H, 48):
        for x in range(24, W, 48):
            dd.ellipse((x - 1, y - 1, x + 1, y + 1), fill=(255, 255, 255, 20))
    img.alpha_composite(d)
    return img


@style("gsap_stagger", dur=8.8, vo="vo_b3.mp3", vo_start=0.5,
       caption="Eine Studie mit 100 Studierenden: Selbstbehauptungstraining hilft – gegen Stress, Angst und Depressivität.",
       tag=("Timeline + Stagger", "greensock/gsap-skills"))
def draw_gsap(t: float) -> Image.Image:
    img = gsap_bg().copy()
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # header
    hq = clamp01((t - 0.45) / 0.4)
    if hq > 0:
        paste(img, text_spr("Selbstbehauptungstraining · ElBarazi et al. 2024 · N = 100", F_SANS, 36, (222, 228, 240), pad=2),
              960, 148, alpha=ease_out(hq))

    # staggered tile grid intro
    cols, rows, tw, th, gap = 7, 4, 104, 66, 14
    gx0 = 960 - (cols * tw + (cols - 1) * gap) / 2
    gy0 = 430 - (rows * th + (rows - 1) * gap) / 2
    if t < 2.0:
        for i in range(cols * rows):
            r, c = divmod(i, cols)
            t0 = 0.16 + i * 0.034
            q = clamp01((t - t0) / 0.30)
            if q <= 0:
                continue
            out = clamp01((t - (0.96 + i * 0.012)) / 0.26)
            sc = ease_out_back(q, 2.0) * (1 - ease_out(out))
            if sc <= 0.03:
                continue
            col = [AMBER, (58, 70, 96), ICE, (58, 70, 96)][i % 4]
            x0 = gx0 + c * (tw + gap)
            y0 = gy0 + r * (th + gap)
            cx, cy = x0 + tw / 2, y0 + th / 2
            ww, hh = tw * sc, th * sc
            al = int(255 * (1 - out) * min(1.0, q * 4))
            d.rounded_rectangle((cx - ww / 2, cy - hh / 2, cx + ww / 2, cy + hh / 2), radius=max(2, int(12 * sc)),
                                fill=col + (al,))

    # chart
    base_y = 800
    x0, x1 = 380, 1540
    pxd = 500 / 0.52
    axis_al = clamp01((t - 0.55) / 0.45)
    if axis_al > 0:
        aa = int(255 * axis_al)
        for dv in (0.1, 0.2, 0.3, 0.4, 0.5):
            yy = base_y - dv * pxd
            d.line((x0, yy, x1, yy), fill=(38, 46, 64, int(aa * 0.8)), width=2)
            paste(ov, text_spr(f"{dv:.1f}".replace(".", ","), F_MONO, 24, (110, 122, 146), pad=2),
                  x0 - 16, yy, anchor="rm", alpha=axis_al * 0.8)
        d.line((x0, base_y, x1, base_y), fill=(84, 96, 122, aa), width=3)
        d.line((x0, base_y, x0, base_y - 600), fill=(84, 96, 122, aa), width=3)
        paste(ov, text_spr("Effektstärke d", F_SANS, 28, (140, 152, 176), pad=2), (x0 + x1) / 2, 226,
              alpha=axis_al * 0.9)
    img.alpha_composite(ov)
    ov2 = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    specs = [("Stress", 0.52, 600, AMBER), ("Angst", 0.30, 960, ICE), ("Depressivität", 0.21, 1320, CORAL)]
    for i, (label, dv, cx, col) in enumerate(specs):
        t0 = 1.05 + i * 0.42
        p = ease_out_back(clamp01((t - t0) / 0.95), 1.5)
        hh = max(0.0, dv * pxd * p)
        if hh > 4:
            bd = ImageDraw.Draw(ov2)
            bd.rounded_rectangle((cx - 90, base_y - hh, cx + 90, base_y), radius=16, fill=_rgba(col))
            if hh > 36:
                bd.rectangle((cx - 90, base_y - hh + 16, cx + 90, base_y), fill=_rgba(col))
            # subtle top highlight
            if hh > 40:
                bd.rounded_rectangle((cx - 78, base_y - hh + 12, cx - 66, base_y - 10), radius=5, fill=(255, 255, 255, 46))
        # label under axis
        lq = clamp01((t - (0.80 + i * 0.14)) / 0.35)
        if lq > 0:
            paste(ov2, text_spr(label, F_SANS, 50, (232, 236, 244), pad=2), cx, 852 + (1 - ease_out(lq)) * 14,
                  alpha=min(1.0, lq * 3.5))
        # value count-up
        vq = clamp01((t - (t0 + 0.38)) / 0.35)
        if vq > 0 and hh > 8:
            cur = dv * ease_out(clamp01((t - (t0 + 0.38)) / 0.55))
            vtxt = f"d = {cur:.2f}".replace(".", ",")
            vs = text_spr(vtxt, F_SANS, 68, col, pad=2)
            paste(ov2, vs, cx, base_y - hh - 46, alpha=min(1.0, vq * 3.5))

    # timeline strip (GSAP timeline visual)
    ty = 918
    tx0, tx1 = 310, 1610
    ta = clamp01((t - 0.15) / 0.4)
    if ta > 0:
        bd = ImageDraw.Draw(ov2)
        bd.line((tx0, ty, tx1, ty), fill=(52, 62, 82, int(255 * ta)), width=3)
        dur = 8.8
        blocks = [(0.16, 1.30, AMBER, "stagger"), (1.05, 3.25, ICE, "bars"), (2.55, 4.25, CORAL, "labels")]
        for (b0, b1, col, name) in blocks:
            bx0 = tx0 + (tx1 - tx0) * b0 / dur
            bx1 = tx0 + (tx1 - tx0) * b1 / dur
            bd.rounded_rectangle((bx0, ty - 34, bx1, ty - 14), radius=8, fill=col + (int(235 * ta),))
            bd.text((bx0 + 10, ty - 31), name, font=font(F_SANS, 19), fill=(16, 20, 28, int(255 * ta)))
        ph = tx0 + (tx1 - tx0) * clamp01(t / dur)
        bd.line((tx0, ty, ph, ty), fill=(245, 165, 36, int(255 * ta)), width=4)
        bd.line((ph, ty - 44, ph, ty + 22), fill=(255, 198, 88, int(255 * ta)), width=4)
        bd.polygon([(ph - 9, ty - 52), (ph + 9, ty - 52), (ph, ty - 38)], fill=(255, 198, 88, int(255 * ta)))
        for sec in range(0, 9, 2):
            sx = tx0 + (tx1 - tx0) * sec / dur
            bd.line((sx, ty + 4, sx, ty + 12), fill=(120, 132, 156, int(255 * ta)), width=2)
            paste(ov2, text_spr(f"{sec}s", F_MONO, 20, (130, 142, 166), pad=2), sx, ty + 26, alpha=ta)
    img.alpha_composite(ov2)
    return img


# ============================================================================
# 4) AMBER NOIR — doorlessai/stickman-video-director (A6)
# ============================================================================
@lru_cache(maxsize=None)
def noir_bg() -> Image.Image:
    img = gradient((8, 9, 13), (16, 12, 17))
    # distant city blocks with tiny amber windows
    d = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(d)
    rng = np.random.default_rng(42)
    x = -40
    while x < W + 40:
        bw = int(rng.integers(110, 240))
        bh = int(rng.integers(240, 520))
        top = 880 - bh
        dd.rectangle((x, top, x + bw, 884), fill=(13, 13, 18, 200))
        for _ in range(int(bw * bh / 9000)):
            wx = int(rng.integers(x + 14, max(x + 18, x + bw - 14)))
            wy = int(rng.integers(top + 16, 860))
            lit = rng.random() < 0.35
            dd.rectangle((wx, wy, wx + 8, wy + 12), fill=(255, 178, 70, 90) if lit else (30, 30, 40, 160))
        x += bw + int(rng.integers(0, 30))
    img.alpha_composite(d)
    # ground
    g = gradient((16, 13, 16), (8, 8, 11), w=W, h=200)
    img.alpha_composite(g, (0, 880))
    ImageDraw.Draw(img).line((0, 884, W, 884), fill=(40, 34, 34, 180), width=3)
    return img


@lru_cache(maxsize=None)
def noir_vignette() -> Image.Image:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r = np.sqrt(((xx / W - 0.5) * 1.05) ** 2 + ((yy / H - 0.5) * 1.0) ** 2)
    a = np.clip((r - 0.32) / 0.55, 0, 1) ** 1.6 * 0.82
    arr = np.zeros((H, W, 4), np.uint8)
    arr[..., 3] = (a * 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


@lru_cache(maxsize=None)
def rain_far() -> np.ndarray:
    rng = np.random.default_rng(7)
    n = 90
    return np.stack([rng.uniform(-80, W + 80, n), rng.uniform(0, H, n), rng.uniform(26, 60, n), rng.uniform(700, 1100, n)], axis=1).astype(np.float32)


def _draw_rain(d: ImageDraw.ImageDraw, arr: np.ndarray, t: float, alpha: int, width: int) -> None:
    for (x0, y0, ln, sp) in arr:
        y = (y0 + sp * t) % (H + 120) - 60
        x = (x0 - y * 0.30) % (W + 160) - 80
        d.line((x, y, x - ln * 0.30, y + ln), fill=(150, 160, 185, alpha), width=width)


def _noir_limb(d: ImageDraw.ImageDraw, p0, p1, w: int, rim: float = 0.7, dark=(9, 9, 13)) -> None:
    # amber rim on the left, dark body on top
    d.line((p0[0] - 4, p0[1] - 1, p1[0] - 4, p1[1] - 1), fill=(245, 165, 36, int(210 * rim)), width=max(3, w // 4))
    d.line((p0[0], p0[1], p1[0], p1[1]), fill=_rgba(dark), width=w)
    for p in (p0, p1):
        d.ellipse((p[0] - w / 2, p[1] - w / 2, p[0] + w / 2, p[1] + w / 2), fill=_rgba(dark))


def _noir_stick(d: ImageDraw.ImageDraw, cx: float, feet: float, s: float, t: float, rim: float = 0.75,
                arm_r: tuple | None = None, arm_l: tuple | None = None, bob: float = 0.0) -> None:
    hip = (cx, feet - 250 * s + bob)
    sh = (cx, feet - 420 * s + bob)
    w = max(8, int(17 * s))
    # legs
    _noir_limb(d, hip, (cx - 36 * s, feet), w, rim)
    _noir_limb(d, hip, (cx + 36 * s, feet), w, rim)
    # torso
    _noir_limb(d, hip, sh, w, rim)
    # arms
    al = arm_l if arm_l is not None else (cx - 108 * s, feet - 315 * s + bob)
    ar = arm_r if arm_r is not None else (cx + 108 * s, feet - 315 * s + bob)
    _noir_limb(d, sh, al, w, rim)
    _noir_limb(d, sh, ar, w, rim)
    # head
    hc = (cx, feet - 492 * s + bob)
    hr = 46 * s
    d.ellipse((hc[0] - hr - 3, hc[1] - hr - 1, hc[0] + hr + 3, hc[1] + hr + 1), fill=(245, 165, 36, int(215 * rim)))
    d.ellipse((hc[0] - hr, hc[1] - hr, hc[0] + hr, hc[1] + hr), fill=(10, 10, 14, 255))
    # tiny cream eye marks
    for ex in (-15 * s, 15 * s):
        d.ellipse((hc[0] + ex - 4 * s, hc[1] - 6 * s, hc[0] + ex + 4 * s, hc[1] + 6 * s), fill=(238, 228, 210, int(230 * rim)))


@style("stickman_noir", dur=8.6, vo="vo_b2.mp3", vo_start=0.6, grain=2.5,
       caption="Für alle gibst du alles. Und für dich? Bleibt null.",
       tag=("Amber Noir", "doorlessai/stickman-video-director · A6"))
def draw_stickman_noir(t: float) -> Image.Image:
    img = noir_bg().copy()
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # rain back
    _draw_rain(d, rain_far(), t, 34, 2)
    img.alpha_composite(ov)

    cx, feet, s = 960, 884, 1.0
    swing = math.sin(t * 1.7) * 0.09
    lx, ly = cx + 186, feet - 318 + math.sin(t * 1.7) * 12

    # light level of DU's lantern decays as orbs are given
    n_orbs = 10
    give_progress = clamp01((t - 0.95) / (n_orbs * 0.30 + 0.85))
    light = 1.0 - 0.80 * give_progress

    # floor glow under lantern
    glow_at(img, lx, feet + 18, 210, 0.30 * light, (255, 170, 70))

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    # receivers
    targets = [(300, "ANDERE"), (1620, "ANDERE")]
    for k, (tx, lab) in enumerate(targets):
        _noir_stick(d, tx, 880, 0.78, t, rim=0.28 + 0.5 * clamp01(give_progress * 1.4), arm_l=(tx - 86, 880 - 255), arm_r=(tx + 86, 880 - 255))
        paste(ov, text_spr(lab, F_SANS, 34, (188, 176, 160), pad=2), tx, 742, alpha=0.85)
        # jar
        jw, jh = 104, 116
        jx0, jy0 = tx - jw / 2, 884 - jh
        d.rounded_rectangle((jx0, jy0, jx0 + jw, jy0 + jh), radius=14, outline=(120, 104, 84, 230), width=4, fill=(18, 16, 22, 180))
        rec = [0, 0]
        for i in range(n_orbs):
            if (i % 2) == k and t >= 0.95 + i * 0.30 + 0.85:
                rec[k] += 1
        for j in range(rec[k]):
            col = j // 2
            row = j % 2
            bx = jx0 + 30 + row * 30 + (col % 2) * 6
            by = jy0 + jh - 24 - col * 26
            d.ellipse((bx - 9, by - 9, bx + 9, by + 9), fill=(255, 190, 84, 255))
    # DU figure
    _noir_stick(d, cx, feet, s, t, rim=0.8, arm_r=(lx, ly - 34), arm_l=(cx - 118, feet - 306), bob=math.sin(t * 2.1) * 3)
    img.alpha_composite(ov)

    # lantern
    glow_at(img, lx, ly, 190, 0.55 * light, (255, 180, 80))
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.line((lx - 16, ly - 44, lx, ly - 62, lx + 16, ly - 44), fill=(210, 190, 160, 230), width=4)
    d.rounded_rectangle((lx - 30, ly - 44, lx + 30, ly + 40), radius=12, fill=(24, 20, 24, 255), outline=(150, 120, 78, 255), width=4)
    glass_col = (int(120 + 130 * light), int(86 + 100 * light), int(30 + 50 * light), 255)
    flick = 1.0 + 0.06 * math.sin(t * 11.0)
    d.rounded_rectangle((lx - 18 * flick, ly - 28 * flick, lx + 18 * flick, ly + 26 * flick), radius=8, fill=glass_col)
    d.ellipse((lx - 9, ly - 12, lx + 9, ly + 12), fill=(255, 238, 190, int(120 + 135 * light)))
    d.line((lx - 34, ly + 44, lx + 34, ly + 44), fill=(90, 74, 52, 230), width=5)
    img.alpha_composite(ov)

    # orbs flying to receivers
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for i in range(n_orbs):
        ts = 0.95 + i * 0.30
        tq = (t - ts) / 0.85
        if tq <= 0 or tq >= 1:
            continue
        tx, _ = targets[i % 2]
        ex, ey = tx, 884 - 116 - 10
        sx, sy = cx + 186, feet - 318
        mx, my = (sx + ex) / 2, min(sy, ey) - 250 - (i % 3) * 26
        u = tq
        ox = (1 - u) ** 2 * sx + 2 * (1 - u) * u * mx + u * u * ex
        oy = (1 - u) ** 2 * sy + 2 * (1 - u) * u * my + u * u * ey
        for tr in range(3):
            ut = max(0.0, u - 0.05 * (tr + 1))
            px = (1 - ut) ** 2 * sx + 2 * (1 - ut) * ut * mx + ut * ut * ex
            py = (1 - ut) ** 2 * sy + 2 * (1 - ut) * ut * my + ut * ut * ey
            rr = 9 - tr * 2
            d.ellipse((px - rr, py - rr, px + rr, py + rr), fill=(255, 180, 80, int(110 - tr * 30)))
        d.ellipse((ox - 9, oy - 9, ox + 9, oy + 9), fill=(255, 214, 140, 255))
        glow_at(img, ox, oy, 42, 0.5, (255, 180, 80))
    img.alpha_composite(ov)

    # DU's own empty jar
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    jx0, jy0, jw, jh = cx - 40, 900 - 96, 80, 96
    d.rounded_rectangle((jx0, jy0, jx0 + jw, jy0 + jh), radius=12, outline=(120, 130, 150, 210), width=4, fill=(14, 14, 20, 170))
    paste(ov, text_spr("DU", F_SANS, 30, (150, 160, 180), pad=2), cx, 772, alpha=0.9)
    img.alpha_composite(ov)

    # big amber 0
    sc, al = popv(t, 5.3, 0.42, 2.0)
    if al > 0:
        glow_at(img, 960, 262, 200, 0.34 * al, (255, 180, 80))
        paste(img, text_spr("0", F_SANS, 220, (255, 190, 70), stroke=0, pad=8), 960, 262, scale=sc, alpha=al)

    # front rain + vignette
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _draw_rain(ImageDraw.Draw(ov), rain_far()[:40], t * 1.15, 30, 3)
    img.alpha_composite(ov)
    img.alpha_composite(noir_vignette())
    return img


# ============================================================================
# 5) MINIMAL INK MINDSET — doorlessai/explainer-video (mindset-minimal-ink)
# ============================================================================
INK_FIELD = (37, 39, 43)
INK_WARM = (242, 234, 216)
INK_CORAL = (242, 118, 104)
F_SERIF_IT = _find([
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-BoldItalic.ttf",
    "/usr/share/fonts/TTF/DejaVuSerif-BoldItalic.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-BoldItalic.ttf",
])


@lru_cache(maxsize=None)
def ink_bg() -> Image.Image:
    rng = np.random.default_rng(31)
    arr = np.ones((H, W, 3), np.float32) * np.array(INK_FIELD, np.float32)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r = np.sqrt(((xx / W - 0.5) * 1.0) ** 2 + ((yy / H - 0.5) * 1.0) ** 2)
    arr *= (1 - 0.20 * np.clip((r - 0.30) / 0.55, 0, 1) ** 1.4)[..., None]
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for _ in range(1500):
        x, y = rng.uniform(0, W), rng.uniform(0, H)
        ln = rng.uniform(8, 26)
        a = rng.uniform(-0.5, 0.5)
        light = rng.random() < 0.55
        col = (255, 248, 230, int(rng.uniform(5, 16))) if light else (0, 0, 0, int(rng.uniform(8, 20)))
        d.line((x, y, x + ln * math.cos(a), y + ln * math.sin(a)), fill=col, width=1)
    img.alpha_composite(ov)
    return img


def wob_pts(cx, cy, rx, ry, seed=0.0, wob=0.03, n=44, tilt=0.0):
    pts = []
    ct, st = math.cos(tilt), math.sin(tilt)
    for i in range(n):
        a = 2 * math.pi * i / n
        r = 1.0 + wob * (math.sin(3 * a + seed * 1.7) * 0.6 + math.sin(5 * a + seed * 0.9 + 1.3) * 0.4)
        px, py = rx * r * math.cos(a), ry * r * math.sin(a)
        pts.append((cx + px * ct - py * st, cy + px * st + py * ct))
    return pts


def ink_wob_line(d, pts, color=INK_WARM, width=8, closed=False, S=2):
    pp = [(x * S, y * S) for x, y in pts]
    if closed:
        pp = pp + [pp[0]]
    w = max(2, int(round(width * S)))
    d.line(pp, fill=_rgba(color), width=w, joint="curve")
    rr = w / 2
    for (x, y) in pp:
        d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=_rgba(color))


def ink_stroke(d, pts, color=INK_WARM, width=8, S=2):
    ink_wob_line(d, pts, color, width, False, S)


def ink_dot(d, cx, cy, r, color, S=2):
    rr = r * S
    d.ellipse((cx * S - rr, cy * S - rr, cx * S + rr, cy * S + rr), fill=_rgba(color))


def qbez(p0, p1, p2, u):
    return ((1 - u) ** 2 * p0[0] + 2 * (1 - u) * u * p1[0] + u * u * p2[0],
            (1 - u) ** 2 * p0[1] + 2 * (1 - u) * u * p1[1] + u * u * p2[1])


INK_DUR = 8.4
INK_LIGHTS = 7
INK_T0 = 1.05
INK_STEP = 0.37
INK_FLY = 0.82
INK_SLOTS = [(-46, 2), (0, 6), (46, 2), (-26, -16), (22, -16), (-8, -30), (6, 14)]


def _ink_light_s(t: float) -> float:
    left = sum(1 for i in range(INK_LIGHTS) if t < INK_T0 + i * INK_STEP + INK_FLY * 0.35)
    return 0.66 + 0.34 * left / INK_LIGHTS


@style("ink_mindset", dur=INK_DUR, vo="vo_a2.mp3", vo_start=0.35, grain=3.0,
       caption="Du gibst anderen dein Licht. Und dein eigenes wird immer kleiner.",
       tag=("Minimal Ink Mindset", "doorlessai/explainer-video · mindset-minimal-ink"),
       sfx=[(4.55, "thump", 0.14)])
def draw_ink_mindset(t: float) -> Image.Image:
    base = ink_bg().copy()
    S = 2
    lay = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    warm = INK_WARM
    lw = 8

    arrived_l, arrived_r = [], []
    for i in range(INK_LIGHTS):
        ts = INK_T0 + i * INK_STEP
        if t >= ts + INK_FLY:
            (arrived_l if i % 2 == 0 else arrived_r).append(i)
    give = clamp01((len(arrived_l) + len(arrived_r)) / INK_LIGHTS)
    empty = clamp01((t - 4.42) / 0.35)
    bowl_col = tuple(int(lerp(warm[k], INK_CORAL[k], empty)) for k in range(3))
    s = _ink_light_s(t)

    # table
    ink_stroke(d, [(170, 814), (520, 811), (960, 814), (1400, 811), (1750, 814)], warm, 6)
    ink_stroke(d, [(250, 816), (246, 900)], warm, 5)
    ink_stroke(d, [(1670, 816), (1674, 900)], warm, 5)

    # receivers
    def receiver(cx, flip, got):
        hx, hy = cx, 585
        ink_wob_line(d, wob_pts(hx, hy, 66, 58, seed=flip * 2.1, wob=0.035, tilt=-0.05 * flip), warm, lw, True)
        ex = 20 * flip
        ink_dot(d, hx + ex - 14, hy - 4, 5.2, warm)
        ink_dot(d, hx + ex + 14, hy - 4, 5.2, warm)
        smile = clamp01(len(got) / 3.0)
        mw = 16 + 5.0 * smile
        ink_stroke(d, [(hx + ex - mw, hy + 24), (hx + ex, hy + 24 + 9 * smile), (hx + ex + mw, hy + 24)], warm, 6)
        ink_stroke(d, [(hx - 58, 674), (hx, 680), (hx + 58, 674)], warm, lw)
        ink_stroke(d, [(hx - 40, 690), (hx - 36, 812)], warm, lw)
        ink_stroke(d, [(hx + 40, 690), (hx + 36, 812)], warm, lw)
        bx = cx + 210 * flip
        ink_stroke(d, [(hx + 56 * flip, 680), (hx + 122 * flip, 724), (bx - 62 * flip, 766)], warm, lw)
        ink_stroke(d, [(bx - 62 * flip, 766), (bx - 76 * flip, 776)], warm, 6)

    receiver(262, 1, arrived_l)
    receiver(1658, -1, arrived_r)

    # bowls
    def bowl(cx, cy, half, depth, col, lw_):
        pts = [(cx - half, cy)]
        for k in range(1, 12):
            a = math.pi * k / 12
            pts.append((cx - half * math.cos(a), cy + depth * math.sin(a)))
        pts.append((cx + half, cy))
        ink_wob_line(d, pts, col, lw_)
        ink_stroke(d, [(cx - half - 6, cy), (cx + half + 6, cy)], col, lw_)

    for (bx, got) in ((470, arrived_l), (1450, arrived_r)):
        bowl(bx, 792, 64, 42, warm, 7)
        for j, i in enumerate(got):
            px = bx - 30 + (j % 4) * 20 - (j // 4) * 10
            py = 784 + (j % 2) * 8 - (j // 4) * 12
            ink_dot(d, px, py, 12, (255, 248, 228))

    # DU figure
    hx, hy = 960, 548
    look = clamp01((t - 0.9) / 2.5)
    ink_wob_line(d, wob_pts(hx, hy, 84, 76, seed=1.3, wob=0.03, tilt=0.02), warm, lw, True)
    ink_stroke(d, [(hx - 10, hy - 74), (hx + 4, hy - 92), (hx + 20, hy - 78)], warm, 6)
    exl = lerp(0, -9, look)
    eyl = lerp(-2, 9, look)
    ink_dot(d, hx - 28 + exl, hy - 6 + eyl, 5.6, warm)
    ink_dot(d, hx + 28 + exl, hy - 6 + eyl, 5.6, warm)
    if empty > 0:
        ink_stroke(d, [(hx - 16, hy + 32), (hx, hy + 28), (hx + 16, hy + 32)], warm, 6)
    else:
        ink_stroke(d, [(hx - 14, hy + 30), (hx + 14, hy + 30)], warm, 6)
    ink_stroke(d, [(hx - 82, 648), (hx, 654), (hx + 82, 648)], warm, lw)
    half_bowl = 86 * (0.72 + 0.28 * (1 - give))
    ink_stroke(d, [(hx - 78, 652), (hx - 118, 722), (hx - half_bowl - 2, 780)], warm, lw)
    ink_stroke(d, [(hx + 78, 652), (hx + 118, 722), (hx + half_bowl + 2, 780)], warm, lw)
    ink_stroke(d, [(hx - 50, 668), (hx - 46, 812)], warm, lw)
    ink_stroke(d, [(hx + 50, 668), (hx + 46, 812)], warm, lw)

    bcy = 792
    bowl(960, bcy, 86 * (0.72 + 0.28 * (1 - give)), 40, bowl_col, lw)

    # lights
    lights = []
    for i in range(INK_LIGHTS):
        ts = INK_T0 + i * INK_STEP
        ox, oy = INK_SLOTS[i % len(INK_SLOTS)]
        tx, ty = (470, 780) if i % 2 == 0 else (1450, 780)
        if t < ts:
            lights.append((960 + ox * s, bcy - 8 + oy * s, 18, False))
        elif t < ts + INK_FLY:
            eu = ease_in_out((t - ts) / INK_FLY)
            s0 = _ink_light_s(ts)
            p0 = (960 + ox * s0, bcy - 8 + oy * s0)
            p2 = (tx, ty - 10)
            p1 = ((p0[0] + p2[0]) / 2, min(p0[1], p2[1]) - 170)
            x, y = qbez(p0, p1, p2, eu)
            lights.append((x, y, 17, True))
    for (x, y, r, flying) in lights:
        ink_dot(d, x, y, r, (255, 248, 226))

    base.alpha_composite(lay.resize((W, H), Image.LANCZOS))

    for (x, y, r, flying) in lights:
        glow_at(base, x, y, 64, 0.34, (255, 240, 205))
        if flying:
            glow_at(base, x, y, 96, 0.14, (255, 240, 205))
    glow_at(base, 470, 784, 90 + 26 * len(arrived_l), 0.16 + 0.08 * len(arrived_l), (255, 236, 190))
    glow_at(base, 1450, 784, 90 + 26 * len(arrived_r), 0.16 + 0.08 * len(arrived_r), (255, 236, 190))
    glow_at(base, 960, 780, 120, 0.30 * (1 - give) + 0.04, (255, 236, 190))

    # marker capitals with write-on reveal
    for (txt, size, x, y, t0, t1, ang) in (
        ("DU GIBST", 112, 912, 168, 0.12, 0.62, -1.8),
        ("ALLES.", 152, 916, 312, 0.48, 1.06, 1.1),
    ):
        q = clamp01((t - t0) / (t1 - t0))
        if q > 0:
            spr = text_spr(txt, F_BRUSH, size, warm, pad=6)
            if q < 1:
                w = max(2, int(spr.width * ease_out(q)))
                spr = spr.crop((0, 0, w, spr.height))
            paste(base, spr, x, y, angle=ang, alpha=1.0, anchor="lm")
    # coral italic serif reply
    q = clamp01((t - 4.50) / 0.38)
    if q > 0:
        spr = text_spr("und du?", F_SERIF_IT, 84, INK_CORAL, pad=6)
        paste(base, spr, 1118, 452 + (1 - ease_out(q)) * 12, scale=0.92 + 0.08 * ease_out_back(q, 2.0), angle=-3.5,
              alpha=min(1.0, q * 3), anchor="lm")
    return base


# ============================================================================
# 6) HARING POP — alchaincyf/huashu-art-motion (31_haring · 1982 Keith Haring)
# ============================================================================
HAR_YEL = (255, 213, 28)
HAR_GRN = (22, 165, 74)
HAR_BLK = (17, 17, 17)
HAR_RED = (232, 50, 42)
HAR_BLU = (42, 111, 214)
HAR_PNK = (255, 111, 168)
HAR_WHT = (255, 255, 255)
HAR_LW = 13
HAR_POSES = [
    # elbow_l, hand_l, elbow_r, hand_r, knee_l, foot_l, knee_r, foot_r  (relative to feet, y up = negative)
    ((-54, -238), (-92, -304), (54, -238), (92, -304), (-36, -56), (-62, 0), (36, -56), (62, 0)),
    ((-62, -206), (-108, -244), (58, -190), (102, -148), (-28, -64), (-14, 0), (40, -58), (66, 0)),
    ((-56, -160), (-94, -110), (56, -160), (94, -110), (-32, -58), (6, 0), (34, -58), (58, 0)),
    ((-60, -250), (-70, -322), (64, -168), (104, -196), (-46, -68), (-78, 0), (30, -60), (30, 0)),
]


@lru_cache(maxsize=None)
def haring_bg() -> Image.Image:
    img = Image.new("RGBA", (W, H), HAR_YEL + (255,))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 862, W, H), fill=HAR_GRN + (255,))
    d.rectangle((0, 855, W, 869), fill=HAR_BLK + (255,))
    return img


def _har_line(d, pts, col, width, S=2, closed=False):
    pp = [(x * S, y * S) for x, y in pts]
    if closed:
        pp = pp + [pp[0]]
    w = max(2, int(round(width * S)))
    d.line(pp, fill=_rgba(col), width=w, joint="curve")
    r = w / 2
    for (x, y) in pp:
        d.ellipse((x - r, y - r, x + r, y + r), fill=_rgba(col))


def haring_fig(d, cx, feet, sc, pose, fill, S=2, mirror=1, dy=0.0):
    el, hl, er, hr, kl, fl, kr, fr = HAR_POSES[pose % len(HAR_POSES)]
    LW = HAR_LW

    def P(p):
        return (cx + p[0] * sc * mirror, feet + (p[1] + dy) * sc)

    hip, sh, head = P((0, -104)), P((0, -196)), P((0, -252))
    segs = [
        (hip, P(kl), 27 * sc), (P(kl), P(fl), 25 * sc), (hip, P(kr), 27 * sc), (P(kr), P(fr), 25 * sc),
        (sh, hip, 36 * sc),
        (sh, P(el), 24 * sc), (P(el), P(hl), 22 * sc), (sh, P(er), 24 * sc), (P(er), P(hr), 22 * sc),
    ]
    hr_ = 37 * sc
    # outline pass (union of all parts in black)
    for (a, b, w) in segs:
        d.line((a[0] * S, a[1] * S, b[0] * S, b[1] * S), fill=_rgba(HAR_BLK),
               width=int(round((w + 2 * LW) * S)))
        rr = (w / 2 + LW) * S
        for q in (a, b):
            d.ellipse((q[0] * S - rr, q[1] * S - rr, q[0] * S + rr, q[1] * S + rr), fill=_rgba(HAR_BLK))
    ro = (hr_ + LW) * S
    d.ellipse((head[0] * S - ro, head[1] * S - ro, head[0] * S + ro, head[1] * S + ro), fill=_rgba(HAR_BLK))
    # fill pass
    for (a, b, w) in segs:
        d.line((a[0] * S, a[1] * S, b[0] * S, b[1] * S), fill=_rgba(fill), width=int(round(w * S)))
        rr = (w / 2) * S
        for q in (a, b):
            d.ellipse((q[0] * S - rr, q[1] * S - rr, q[0] * S + rr, q[1] * S + rr), fill=_rgba(fill))
    rf = hr_ * S
    d.ellipse((head[0] * S - rf, head[1] * S - rf, head[0] * S + rf, head[1] * S + rf), fill=_rgba(fill))


def _heart_pts(cx, cy, r, n=36, ang=0.0):
    pts = []
    ca, sa = math.cos(ang), math.sin(ang)
    for i in range(n):
        a = 2 * math.pi * i / n
        x = 16 * math.sin(a) ** 3
        y = -(13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a))
        x *= r / 16.0
        y *= r / 16.0
        pts.append((cx + x * ca - y * sa, cy + x * sa + y * ca))
    return pts


def haring_heart(d, cx, cy, r, col=HAR_WHT, S=2, ang=0.0, lw=10):
    pts = _heart_pts(cx, cy, r, ang=ang)
    d.polygon([(x * S, y * S) for x, y in pts], fill=_rgba(col))
    _har_line(d, pts, HAR_BLK, lw, S, closed=True)


def haring_rays(d, cx, cy, rx, ry, ang0, n=10, length=26, lw=8, S=2, gap=1.5):
    for i in range(n):
        a = 2 * math.pi * i / n + ang0
        x1, y1 = cx + rx * gap * math.cos(a), cy + ry * gap * math.sin(a)
        x2, y2 = cx + (rx * gap + length) * math.cos(a), cy + (ry * gap + length) * math.sin(a)
        _har_line(d, [(x1, y1), (x2, y2)], HAR_BLK, lw, S)


HAR_HOME = [(-175, -492), (-88, -560), (10, -580), (105, -560), (195, -492)]
HAR_GIVE = [1.15, 1.75, 2.35, 2.95, 3.55]
HAR_FLY = 0.62
HAR_TARGETS = [
    (210, 505), (1520, 505), (300, 405), (1620, 405), (390, 505),
]
HAR_FREEZE = 4.85
HAR_ZERO = 5.25


@style("haring_pop", dur=8.6, vo="vo_b2.mp3", vo_start=0.55, grain=2.2,
       caption="Für alle gibst du alles. Und für dich? Bleibt null.",
       tag=("Haring Pop", "alchaincyf/huashu-art-motion · 31_haring"),
       sfx=[(0.25 + k * 0.46875, "thump", 0.20) for k in range(18)])
def draw_haring(t: float) -> Image.Image:
    base = haring_bg().copy()
    S = 2
    lay = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    beat = 128 / 60 * math.pi
    bb = abs(math.sin(t * beat)) ** 0.6
    bb_r1 = abs(math.sin((t + 0.24) * beat)) ** 0.6
    bb_r2 = abs(math.sin((t + 0.47) * beat)) ** 0.6
    f8 = int(t * 8)
    frozen = t >= HAR_FREEZE

    # receivers (always dancing)
    r_dy1, r_dy2 = -12 * bb_r1, -12 * bb_r2
    haring_rays(d, 300, 690 + r_dy1, 150, 120, f8 * 0.41, n=9, length=25)
    haring_rays(d, 1620, 690 + r_dy2, 150, 120, f8 * 0.37 + 0.3, n=9, length=25)
    haring_fig(d, 300, 898, 1.08, [1, 3, 2, 0][(f8 + 2) % 4], HAR_RED, S, mirror=1, dy=r_dy1 / 1.08)
    haring_fig(d, 1620, 898, 1.08, [3, 1, 0, 2][(f8 + 1) % 4], HAR_PNK, S, mirror=-1, dy=r_dy2 / 1.08)

    # DU (freezes at HAR_FREEZE)
    du_dy = 0.0 if frozen else -12 * bb
    if not frozen:
        haring_rays(d, 960, 610 + du_dy * 1.3, 175, 250, f8 * 0.39, n=11, length=28)
        haring_fig(d, 960, 902, 1.32, [0, 2, 1, 3][f8 % 4], HAR_BLU, S, mirror=1, dy=du_dy / 1.32)
    else:
        haring_fig(d, 960, 902, 1.32, 2, HAR_BLU, S, mirror=1, dy=0.0)

    # hearts
    for i in range(5):
        hx0, hy0 = HAR_HOME[i]
        cx0, cy0 = 960 + hx0, 902 + hy0 + du_dy
        ts, tx, ty = HAR_GIVE[i], HAR_TARGETS[i][0], HAR_TARGETS[i][1]
        if t < ts:
            r = 30 * (1.0 + 0.08 * bb)
            haring_heart(d, cx0, cy0, r, HAR_WHT, S, ang=0.04 * math.sin(t * 4 + i))
        elif t < ts + HAR_FLY:
            u = clamp01((t - ts) / HAR_FLY)
            eu = ease_in_out(u)
            p1 = ((cx0 + tx) / 2, min(cy0, ty) - 170)
            x, y = qbez((cx0, cy0), p1, (tx, ty), eu)
            # two motion dashes trailing the heart
            for k in range(1, 3):
                ue = ease_in_out(max(0.0, u - 0.07 * k))
                px, py = qbez((cx0, cy0), p1, (tx, ty), ue)
                _har_line(d, [(px, py), ((px + x) / 2 + (y - py) * 0.18, (py + y) / 2 - (x - px) * 0.18)],
                          HAR_BLK, 8, S)
            haring_heart(d, x, y, 30, HAR_WHT, S, ang=(u - 0.5) * 1.5)
        else:
            bob = r_dy1 if i % 2 == 0 else r_dy2
            haring_heart(d, tx, ty + bob, 30 * (1.0 + 0.06 * (bb_r1 if i % 2 == 0 else bb_r2)), HAR_WHT, S,
                         ang=0.05 * math.sin(t * 5 + i))
            haring_rays(d, tx, ty + bob, 26, 26, f8 * 0.43 + i, n=8, length=20, lw=7, gap=1.5)

    # zero over DU
    q = clamp01((t - HAR_ZERO) / 0.34)
    if q > 0:
        sc = ease_out_back(q, 2.2)
        haring_rays(d, 960, 300, 120, 135, f8 * 0.33, n=12, length=34, lw=9, gap=1.42)
        spr = text_spr("0", F_SANS, 320, HAR_WHT, stroke=16, stroke_fill=HAR_BLK, pad=10)
        paste_img = spr_scaled(spr, scale=sc * S, angle=-7.0)
        lay.alpha_composite(paste_img, (int(960 * S - paste_img.width / 2), int(300 * S - paste_img.height / 2)))

    base.alpha_composite(lay.resize((W, H), Image.LANCZOS))
    return base


# ============================================================================
# 7) PIXEL EMBER — patch-gg/pixelfx (pixel-art VFX: lantern light, embers, glow)
# ============================================================================
PX_W, PX_H, PX_SCALE = 480, 270, 4
PX_GROUND_Y = 158
PX_SKY = [(8, 10, 22), (12, 16, 34), (17, 23, 47), (25, 33, 64)]
PX_FIRE = [(250, 240, 200), (255, 201, 74), (242, 138, 30), (184, 66, 26), (107, 35, 20), (42, 18, 16)]
PX_BAYER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], np.float32) / 16.0
PX_DUR = 8.0
PX_N = 8
PX_T0, PX_STEP, PX_FLY = 1.05, 0.36, 0.85
PX_ZERO = 5.30
PX_DIGITS = {"0": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"]}
PX_YY = None
PX_XX = None


def _px_grid():
    global PX_YY, PX_XX
    if PX_YY is None:
        PX_YY, PX_XX = np.mgrid[0:PX_H, 0:PX_W].astype(np.float32)
    return PX_YY, PX_XX


@lru_cache(maxsize=None)
def px_stars():
    rng = np.random.default_rng(77)
    out = []
    for _ in range(90):
        sx = int(rng.integers(1, PX_W - 1))
        sy = int(rng.integers(2, 128))
        out.append((sx, sy, float(rng.uniform(0, 6.28)), float(rng.uniform(0.8, 2.6)), float(rng.uniform(0.35, 0.95))))
    return tuple(out)


@lru_cache(maxsize=None)
def px_bg() -> np.ndarray:
    arr = np.zeros((PX_H, PX_W, 3), np.float32)
    for y in range(PX_GROUND_Y):
        t = (y / (PX_GROUND_Y - 1)) ** 1.25 * (len(PX_SKY) - 1)
        i0 = int(min(len(PX_SKY) - 2, math.floor(t)))
        fr = t - i0
        row_b = np.tile(PX_BAYER[y % 4], (PX_W // 4 + 1))[:PX_W]
        pick = fr > (row_b * 0.85 + 0.08)
        c0 = np.array(PX_SKY[i0], np.float32)
        c1 = np.array(PX_SKY[i0 + 1], np.float32)
        arr[y] = np.where(pick[:, None], c1, c0)
    xs = np.arange(PX_W, dtype=np.float32)
    far = (140 + 5 * np.sin(xs / 31.0) + 3 * np.sin(xs / 57.0 + 1.1)).astype(int)
    near = (149 + 4 * np.sin(xs / 23.0 + 2.0) + 2 * np.sin(xs / 44.0)).astype(int)
    hill_far = np.array((21, 27, 54), np.float32)
    hill_near = np.array((12, 16, 34), np.float32)
    for x in range(PX_W):
        f, n = min(far[x], near[x]), max(far[x], near[x])
        arr[f:n, x] = hill_far
        arr[n:PX_GROUND_Y, x] = hill_near
    for y in range(PX_GROUND_Y, PX_H):
        row_b = np.tile(PX_BAYER[y % 4], (PX_W // 4 + 1))[:PX_W]
        if y < PX_GROUND_Y + 2:
            arr[y] = (58, 60, 84)
        elif y < PX_GROUND_Y + 4:
            arr[y] = (38, 40, 60)
        else:
            depth = (y - PX_GROUND_Y) / (PX_H - PX_GROUND_Y)
            pick = (depth * 1.05 + (row_b - 0.5) * 0.35) > 0.60
            arr[y] = np.where(pick[:, None], np.array((14, 15, 26), np.float32), np.array((22, 24, 38), np.float32))
    return arr


@lru_cache(maxsize=None)
def px_vignette() -> np.ndarray:
    yy, xx = _px_grid()
    r = np.sqrt(((xx / PX_W - 0.5) * 1.05) ** 2 + ((yy / PX_H - 0.5) * 1.05) ** 2)
    return (1.0 - 0.34 * np.clip((r - 0.34) / 0.42, 0, 1) ** 1.5).astype(np.float32)


def pxr(arr, x, y, w, h, col):
    x0, y0 = max(0, int(x)), max(0, int(y))
    x1, y1 = min(PX_W, int(x + w)), min(PX_H, int(y + h))
    if x1 > x0 and y1 > y0:
        arr[y0:y1, x0:x1] = col


def px_draw_text(arr, text, x, y, scale, col):
    for ci, ch in enumerate(text):
        rows = PX_DIGITS.get(ch)
        if not rows:
            continue
        for ry, row in enumerate(rows):
            for rx, bit in enumerate(row):
                if bit == "1":
                    pxr(arr, x + (ci * 6 + rx) * scale, y + ry * scale, scale, scale, col)


def px_fig_du(arr, ox, oy, t, s=2.0):
    def R(x, y, w, h, col):
        pxr(arr, ox + int(round(x * s)), oy + int(round(y * s)),
            max(1, int(round(w * s))), max(1, int(round(h * s))), col)

    dark = (34, 32, 58)
    darker = (22, 21, 40)
    rim = (150, 90, 44)
    hip_rim = (196, 120, 52)
    # legs & feet
    R(-5, -18, 4, 15, darker)
    R(1, -18, 4, 15, darker)
    R(4, -17, 1, 13, rim)
    R(-6, -3, 5, 3, (14, 13, 26))
    R(2, -3, 5, 3, (14, 13, 26))
    # cloak
    R(-6, -37, 12, 19, dark)
    R(5, -36, 1, 16, hip_rim)
    R(-6, -37, 12, 1, (54, 48, 80))
    R(-9, -34, 3, 10, dark)
    R(-9, -34, 1, 8, rim)
    # right arm raised to lantern handle
    R(6, -35, 3, 2, dark)
    R(9, -37, 2, 2, dark)
    R(11, -39, 2, 2, dark)
    R(6, -36, 6, 1, rim)
    # hood / head
    R(-4, -47, 8, 10, dark)
    R(3, -46, 1, 8, hip_rim)
    R(-4, -47, 8, 1, (54, 48, 80))
    R(-2, -43, 4, 4, (10, 9, 20))
    R(-1, -42, 1, 1, (255, 214, 110))
    R(1, -42, 1, 1, (255, 214, 110))
    # lantern
    lx, ly = ox + int(round(16 * s)), oy - int(round(30 * s))
    frame = (150, 98, 50)
    lw = int(round(1 * s))

    def LR(x, y, w, h, col):
        pxr(arr, lx + int(round(x * s)), ly + int(round(y * s)),
            max(lw, int(round(w * s))), max(lw, int(round(h * s))), col)

    LR(-2, -9, 5, 1, frame)
    LR(-3, -8, 1, 1, frame)
    LR(3, -8, 1, 1, frame)
    LR(-4, -6, 9, 2, frame)
    LR(-4, -4, 1, 8, frame)
    LR(4, -4, 1, 8, frame)
    LR(-4, 4, 9, 2, frame)
    LR(-3, -4, 7, 8, (96, 48, 28))
    f = int(t * 9) % 3
    fo = (0, -1, 0)[f]
    LR(-3, 2, 7, 1, (242, 138, 30))
    LR(-2, -1 + fo, 4, 4, (255, 201, 74))
    LR(-1, -1 + fo, 2, 3, (255, 246, 208))
    return lx, ly


def px_fig_recv(arr, ox, oy, direction, s=1.65):
    def R(x, y, w, h, col):
        pxr(arr, ox + int(round(x * s)), oy + int(round(y * s)),
            max(1, int(round(w * s))), max(1, int(round(h * s))), col)

    dark = (28, 27, 48)
    darker = (19, 18, 36)
    rim = (120, 76, 40)
    R(-4, -14, 3, 12, darker)
    R(1, -14, 3, 12, darker)
    R(-5, -3, 4, 2, (14, 13, 26))
    R(1, -3, 4, 2, (14, 13, 26))
    R(-5, -28, 10, 15, dark)
    if direction > 0:
        R(4, -27, 1, 13, rim)
        R(5, -25, 6, 2, dark)
        R(5, -26, 6, 1, rim)
        R(10, -25, 1, 1, rim)
    else:
        R(-5, -27, 1, 13, rim)
        R(-11, -25, 6, 2, dark)
        R(-11, -26, 6, 1, rim)
        R(-11, -25, 1, 1, rim)
    R(-3, -35, 6, 7, dark)
    R(-3, -35, 6, 1, (46, 42, 70))
    if direction > 0:
        R(2, -34, 1, 5, rim)
        R(1, -32, 1, 1, (255, 214, 110))
    else:
        R(-3, -34, 1, 5, rim)
        R(-2, -32, 1, 1, (255, 214, 110))


def px_jar(arr, cx, base_y, filled, s=1.9, cold=False):
    w, h = int(round(12 * s)), int(round(14 * s))
    x0, y0 = cx - w // 2, base_y - h
    t1 = max(1, int(round(1 * s)))
    tr = max(1, int(round(2 * s)))
    if cold:
        frame = (92, 130, 164)
        pxr(arr, x0 + t1, y0 + tr, w - 2 * t1, h - tr - t1, (18, 22, 38))
        pxr(arr, x0 + tr, y0 + tr, t1, max(1, tr), (176, 220, 244))
    else:
        frame = (140, 104, 66)
        pxr(arr, x0 + t1, y0 + tr, w - 2 * t1, h - tr - t1, (70, 34, 24))
        if filled > 0:
            for yy in range(y0 + tr, y0 + h - t1):
                for xx in range(x0 + t1, x0 + w - t1):
                    rel = (yy - (y0 + tr)) / max(1.0, (h - tr - t1))
                    heat = 0.16 + filled * 0.22 + rel * 0.32 + ((xx * 7 + yy * 3) % 5) * 0.03
                    b = PX_BAYER[yy % 4, xx % 4] + 0.10
                    if heat * 0.62 > b:
                        idx = int(clamp01(0.20 + filled * 0.18 + rel * 0.46))
                        arr[yy, xx] = PX_FIRE[min(4, idx)]
    pxr(arr, x0, y0 + tr, t1, h - tr - t1, frame)
    pxr(arr, x0 + w - t1, y0 + tr, t1, h - tr - t1, frame)
    pxr(arr, x0, y0 + h - t1, w, t1, frame)
    pxr(arr, x0 - t1, y0, w + 2 * t1, tr, frame)
    pxr(arr, x0 + tr, y0 + tr, t1, h - tr - tr, tuple(min(255, c + 34) for c in frame))
    return (cx, y0 + tr + 1)


def px_light(arr, cx, cy, r, k, tint=(1.0, 0.60, 0.24)):
    yy, xx = _px_grid()
    f = np.clip(1.0 - np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / r, 0.0, 1.0) ** 2
    arr += f[..., None] * (np.array(tint, np.float32) * (k * 255.0))


@style("pixel_ember", dur=PX_DUR, vo="vo_a3.mp3", vo_start=0.50, grain=0.0,
       caption="Am Ende leuchtet es für alle. Nur nicht für dich.",
       tag=("Pixel Ember", "patch-gg/pixelfx · pixel-art light & embers"),
       sfx=[(PX_T0 + i * PX_STEP + PX_FLY, "thump", 0.10) for i in range(PX_N)] + [(PX_ZERO, "thump", 0.18)])
def draw_pixel_ember(t: float) -> Image.Image:
    arr = px_bg().copy()
    for (sx, sy, ph, sp, base) in px_stars():
        br = base * (0.60 + 0.40 * math.sin(t * sp + ph))
        if br > 0.10:
            c = np.array((70, 86, 130), np.float32) * (1 - br) + np.array((215, 230, 255), np.float32) * br
            arr[sy, sx] = c
    lx, ly = px_fig_du(arr, 240, 214, t, 2.0)
    px_fig_recv(arr, 62, 212, 1, 1.65)
    px_fig_recv(arr, 418, 212, -1, 1.65)
    cnt_l = sum(1 for i in range(PX_N) if i % 2 == 0 and t >= PX_T0 + i * PX_STEP + PX_FLY)
    cnt_r = sum(1 for i in range(PX_N) if i % 2 == 1 and t >= PX_T0 + i * PX_STEP + PX_FLY)
    px_jar(arr, 100, 224, cnt_l / 4.0, cold=False)
    px_jar(arr, 380, 224, cnt_r / 4.0, cold=False)
    px_jar(arr, 190, 228, 0.0, cold=True)
    lj_top, rj_top = (100, 196), (380, 196)

    def ember_at(u, sx0, sy0, tx, ty):
        return (lerp(sx0, tx, u), lerp(sy0, ty, u) - 54 * math.sin(math.pi * u))

    lights = []
    for i in range(PX_N):
        ts = PX_T0 + i * PX_STEP
        u = (t - ts) / PX_FLY
        tx, ty = lj_top if i % 2 == 0 else rj_top
        sx0, sy0 = lx, ly - 2
        if 0 < u < 1:
            for k, off in enumerate((0.0, 0.05, 0.10, 0.15)):
                uu = u - off
                if uu <= 0:
                    continue
                xx, yy = ember_at(uu, sx0, sy0, tx, ty)
                ix, iy = int(round(xx)), int(round(yy))
                if k == 0:
                    pxr(arr, ix - 2, iy - 2, 5, 5, PX_FIRE[3])
                    pxr(arr, ix - 1, iy - 1, 3, 3, PX_FIRE[1])
                    pxr(arr, ix, iy, 1, 1, PX_FIRE[0])
                    pxr(arr, ix - 1, iy, 1, 1, PX_FIRE[0])
                    pxr(arr, ix, iy - 1, 1, 1, PX_FIRE[0])
                    lights.append((xx, yy, 0.90 * (1 - 0.30 * u)))
                else:
                    pxr(arr, ix - 1, iy - 1, 2, 2, PX_FIRE[min(4, 2 + k)])
    # jar glows
    if cnt_l > 0:
        px_light(arr, 100, 208, 58 + 8 * cnt_l, 0.32 * min(1.0, cnt_l / 3.0))
    if cnt_r > 0:
        px_light(arr, 380, 208, 58 + 8 * cnt_r, 0.34 * min(1.0, cnt_r / 3.0))
    # fireflies around filled jars
    for (jx, cnt, base_y) in ((100, cnt_l, 208), (380, cnt_r, 208)):
        for k in range(4):
            if cnt <= 0:
                continue
            ph = k * 1.9 + jx
            tw = math.sin(t * (3.1 + k * 0.7) + ph)
            if tw > 0.45:
                ox = int(round(math.sin(ph * 2.3 + t * 0.6) * 26))
                oy = int(round(math.sin(ph + t * 1.1) * (-14)))
                fx, fy = jx + ox, base_y + oy
                if 0 <= fx < PX_W and 0 <= fy < PX_H:
                    arr[fy, fx] = (255, 226, 140) if tw > 0.8 else (214, 140, 56)
    # lantern + ember light
    nth = sum(1 for i in range(PX_N) if t >= PX_T0 + i * PX_STEP)
    Lk = 1.0 - 0.80 * (nth / PX_N)
    flick = 1.0 + 0.05 * math.sin(t * 11.0) + 0.03 * math.sin(t * 17.0 + 1.3)
    px_light(arr, lx, ly, 118, 0.86 * Lk * flick)
    for (ex, ey, k) in lights:
        px_light(arr, ex, ey, 44, 0.62 * k)
    # zero above DU
    q = clamp01((t - PX_ZERO) / 0.28)
    if q > 0:
        sc = 8 if q > 0.45 else 5
        px_draw_text(arr, "0", 240 - int(2.5 * sc) + 2, 70 - int(3.5 * sc) + 2, sc, (150, 62, 26))
        px_draw_text(arr, "0", 240 - int(2.5 * sc), 70 - int(3.5 * sc), sc, (255, 221, 102))
        px_light(arr, 240, 70, 52, 0.22 * q)

    arr *= px_vignette()[..., None]
    out = np.clip(arr, 0, 255).astype(np.uint8)
    im = Image.fromarray(out, "RGB").resize((W, H), Image.NEAREST).convert("RGBA")
    return im


# ============================================================================
# 8) MOTION PRINCIPLES — LottieFiles/motion-design-skill
#    (anticipation · squash & stretch · arcs · follow-through · staging)
# ============================================================================
MP_R = 136
MP_DUR = 6.9
MP_B4 = 3.05
MP_DROP_T = 0.55
MP_REL = (1.08, 2.06)
MP_FLY = 0.62
MP_LAND = (MP_REL[0] + MP_FLY, MP_REL[1] + MP_FLY)
MP_BACK = (3.15, 3.35)
MP_BACK_FLY = 0.92
MP_BACK_LAND = (MP_BACK[0] + MP_BACK_FLY, MP_BACK[1] + MP_BACK_FLY)
MP_JARS = ((420, 806), (1500, 806))
MP_EYE = (44, 24, 10)


@lru_cache(maxsize=None)
def orb_spr(size: int = 256) -> Image.Image:
    n = 256
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    u = (xx + 0.5) / n
    v = (yy + 0.5) / n
    r = np.sqrt((u - 0.5) ** 2 + (v - 0.5) ** 2) * 2.0
    edge = np.clip((0.985 - r) / 0.03, 0, 1)
    rr = np.clip(np.sqrt((u - 0.41) ** 2 + (v - 0.36) ** 2) / 0.66, 0, 1)
    hi_a = np.array((255, 234, 176), np.float32)
    mid_a = np.array((246, 166, 38), np.float32)
    lo_a = np.array((168, 78, 24), np.float32)
    t1 = np.clip(rr / 0.40, 0, 1)[..., None]
    t2 = np.clip((rr - 0.40) / 0.60, 0, 1)[..., None]
    col = (hi_a * (1 - t1) + mid_a * t1) * (1 - t2) + lo_a * t2
    rimring = np.exp(-((r - 0.90) / 0.05) ** 2) * np.clip((u - 0.46) + (v - 0.46), 0, 1) * 2.4
    col = col + rimring[..., None] * np.array((255, 220, 150), np.float32) * 0.55
    arr = np.zeros((n, n, 4), np.float32)
    arr[..., :3] = np.clip(col, 0, 255)
    arr[..., 3] = edge * 255
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


@lru_cache(maxsize=None)
def soft_shadow(rx: int = 120, ry: int = 16) -> Image.Image:
    w, h = rx * 2 + 80, ry * 2 + 80
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((40, 40, 40 + rx * 2, 40 + ry * 2), fill=(0, 0, 0, 175))
    return im.filter(ImageFilter.GaussianBlur(16))


@lru_cache(maxsize=None)
def mp_bg() -> Image.Image:
    img = gradient((8, 10, 17), (19, 14, 24))
    glow_at(img, 960, 940, 780, 0.16, (245, 150, 50))
    glow_at(img, 240, 260, 480, 0.10, (90, 150, 230))
    glow_at(img, 1700, 230, 460, 0.09, (240, 110, 120))
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.line((150, 806, W - 150, 806), fill=(255, 220, 170, 36), width=3)
    for gx in range(140, W - 130, 96):
        d.line((gx, 838, gx + 36, 838), fill=(255, 255, 255, 12), width=2)
    img.alpha_composite(ov)
    return img


def mp_paste(img, spr, cx, cy, sx=1.0, sy=1.0, alpha=1.0, angle=0.0):
    if alpha <= 0.004 or sx <= 0.01 or sy <= 0.01:
        return
    im = spr.resize((max(1, int(spr.width * sx)), max(1, int(spr.height * sy))), Image.LANCZOS)
    if abs(angle) > 0.1:
        im = im.rotate(angle, resample=Image.BICUBIC, expand=True)
    if alpha < 0.995:
        a = im.getchannel("A").point(lambda v: int(v * alpha))
        im = im.copy()
        im.putalpha(a)
    _safe_composite(img, im, int(round(cx - im.width / 2)), int(round(cy - im.height / 2)))


def mp_pulse(t, t0, rise, hold, fall):
    if t < t0:
        return 0.0
    if t < t0 + rise:
        return ease_in_out((t - t0) / rise)
    if t < t0 + rise + hold:
        return 1.0
    if t < t0 + rise + hold + fall:
        return 1.0 - ease_in_out((t - (t0 + rise + hold)) / fall)
    return 0.0


def mp_blob_state(t):
    sx, sy, lean, drop = 1.0, 1.0, 0.0, 0.0
    if t < MP_DROP_T:
        drop = -360.0 * (1.0 - ease_in(clamp01(t / MP_DROP_T)))
        sx, sy = 0.93, 1.09
    else:
        j = math.exp(-6.8 * (t - MP_DROP_T)) * math.sin(15.0 * (t - MP_DROP_T))
        sy *= 1 - 0.24 * j
        sx *= 1 + 0.18 * j
    a1 = mp_pulse(t, 0.78, 0.21, 0.05, 0.08)
    r1 = mp_pulse(t, 1.05, 0.07, 0.02, 0.28)
    a2 = mp_pulse(t, 1.80, 0.19, 0.05, 0.08)
    r2 = mp_pulse(t, 2.03, 0.07, 0.02, 0.28)
    ant, rel = a1 + a2, r1 + r2
    sy *= 1 - 0.27 * ant + 0.20 * rel
    sx *= 1 + 0.23 * ant - 0.13 * rel
    lean = -0.14 * a1 + 0.14 * a2
    base = (1.0 - 0.16 * ease_in_out(clamp01((t - 2.62) / 0.36))
            + 0.25 * ease_out_back(clamp01((t - MP_BACK_LAND[1] - 0.02) / 0.62), 1.7))
    hop = 0.0
    for tl, st in ((MP_BACK_LAND[0], 1.0), (MP_BACK_LAND[1], 0.7)):
        if t >= tl:
            jj = math.exp(-4.6 * (t - tl)) * math.sin(14.0 * (t - tl))
            sy *= 1 - 0.20 * jj * st
            sx *= 1 + 0.16 * jj * st
    if t >= MP_BACK_LAND[1]:
        dt = t - MP_BACK_LAND[1]
        hop = 30.0 * abs(math.sin(dt * 3.0)) * math.exp(-0.75 * dt)
    cx = 960 + lean * 140
    cy = 806 - MP_R * base * sy - hop + drop
    return cx, cy, sx * base, sy * base, base, hop


def mp_jar(img, cx, bottom, lit, wob=0.0, drops=0.0):
    w = 150 * (1 + 0.045 * wob)
    h = 190 * (1 - 0.06 * wob)
    x0, y0 = cx - w / 2, bottom - h
    if lit > 0.01:
        glow_at(img, cx, y0 + h * 0.56, 175, 0.42 * lit, (255, 170, 70))
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle((x0, y0 + 24, x0 + w, bottom), radius=42, fill=(22, 27, 46, 236),
                        outline=(98, 110, 148, 220), width=5)
    if lit > 0.01:
        d.rounded_rectangle((x0 + 12, y0 + 38, x0 + w - 12, bottom - 12), radius=32, fill=(96, 48, 20, int(210 * lit)))
        d.rounded_rectangle((x0 + 22, y0 + 64, x0 + w - 22, bottom - 20), radius=26, fill=(232, 140, 34, int(225 * lit)))
        d.ellipse((x0 + 12, y0 + 38, x0 + w - 12, y0 + 76), fill=(255, 196, 96, int(225 * lit)))
        d.ellipse((x0 + 34, y0 + 48, x0 + 74, y0 + 62), fill=(255, 236, 170, int(190 * lit)))
    d.rounded_rectangle((x0 - 9, y0, x0 + w + 9, y0 + 36), radius=18, fill=(58, 66, 100, 242),
                        outline=(124, 136, 176, 230), width=4)
    d.rounded_rectangle((x0 + 16, y0 + 50, x0 + 31, y0 + 140), radius=8, fill=(255, 255, 255, 46))
    d.rounded_rectangle((x0 + w - 34, y0 + 112, x0 + w - 14, y0 + 160), radius=10, fill=(255, 255, 255, 22))
    img.alpha_composite(ov)
    if drops > 0.5:
        mp_paste(img, orb_spr(), cx - 20, bottom - 56, sx=40 / 128, sy=40 / 128)
        mp_paste(img, orb_spr(), cx + 18, bottom - 82, sx=32 / 128, sy=32 / 128)


def mp_impact(img, cx, base_y, dt, k=1.0):
    if dt < 0 or dt > 0.55:
        return
    q = dt / 0.55
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    rx = 46 + 130 * ease_out(q)
    ry = 10 + 26 * ease_out(q)
    d.ellipse((cx - rx, base_y - ry, cx + rx, base_y + ry),
              outline=(255, 214, 140, int(160 * (1 - q) * k)), width=5)
    for i in range(7):
        a = -math.pi * (0.15 + 0.70 * i / 6)
        v = 240 + 120 * ((i * 37) % 5) / 4
        px = cx + math.cos(a) * v * dt * 1.5
        py = base_y - 30 + math.sin(a) * v * dt * 1.5 + 520 * dt * dt
        rr = 7 * (1 - q) + 2
        d.ellipse((px - rr, py - rr, px + rr, py + rr), fill=(255, 214, 140, int(220 * (1 - q) * k)))
    img.alpha_composite(ov)


def mp_flight(img, t, t0, fly, p0, p1, p2, r0, trail=3):
    u = (t - t0) / fly
    if not (0 < u < 1):
        return
    for k in range(trail, 0, -1):
        uu = u - 0.05 * k
        if uu > 0:
            x, y = qbez(p0, p1, p2, ease_in_out(uu))
            rr = r0 * (1 - 0.10 * k) / 128
            mp_paste(img, orb_spr(), x, y, sx=rr, sy=rr, alpha=0.34 * (1 - k / (trail + 0.5)))
    x, y = qbez(p0, p1, p2, ease_in_out(u))
    x2, y2 = qbez(p0, p1, p2, ease_in_out(min(1.0, u + 0.03)))
    ang = math.degrees(math.atan2(y2 - y, x2 - x)) if (abs(x2 - x) + abs(y2 - y)) > 0.01 else 0.0
    mp_paste(img, orb_spr(), x, y, sx=r0 / 128 * 1.30, sy=r0 / 128 * 0.88, angle=-ang)


def mp_face(img, cx, cy, sx, sy, t):
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    ex = 31 * sx
    ey = 10 * sy
    dark = MP_EYE + (255,)
    happy = t >= MP_BACK_LAND[1]
    if happy:
        for sgn in (-1, 1):
            d.arc((cx + sgn * ex - 12, cy - ey - 8, cx + sgn * ex + 12, cy - ey + 12),
                  start=190, end=350, fill=dark, width=7)
        d.arc((cx - 24, cy + 6 * sy, cx + 24, cy + 34 * sy), start=20, end=160, fill=dark, width=7)
        # blush
        for sgn in (-1, 1):
            d.ellipse((cx + sgn * (ex + 16) - 13, cy + 6 * sy - 7, cx + sgn * (ex + 16) + 13, cy + 6 * sy + 7),
                      fill=(255, 120, 90, 90))
    else:
        blink = (0.84 < t < 0.96) or (5.72 < t < 5.84) or (2.52 < t < 2.62)
        kh = 0.12 if blink else 1.0
        eyo = 10 if (t >= 1.0 and t < 4.25) else 3
        for sgn in (-1, 1):
            r = 10.5
            d.ellipse((cx + sgn * ex - r, cy - ey + eyo * sy - r * kh, cx + sgn * ex + r,
                       cy - ey + eyo * sy + r * kh), fill=dark)
            if not blink:
                d.ellipse((cx + sgn * ex - 4, cy - ey + eyo * sy - 5, cx + sgn * ex + 1, cy - ey + eyo * sy),
                          fill=(255, 246, 220, 210))
        if t >= 1.0 and t < 4.25:
            d.arc((cx - 18, cy + 14 * sy, cx + 18, cy + 42 * sy), start=205, end=335, fill=dark, width=6)
        else:
            d.line((cx - 13, cy + 28 * sy, cx + 13, cy + 28 * sy), fill=dark, width=6)
    img.alpha_composite(ov)


@style("motion_principles", dur=MP_DUR, vo="vo_b4.mp3", vo_start=MP_B4, grain=2.0,
       caption="Also: Zähl dich beim nächsten Mal mit.",
       tag=("Motion Principles", "LottieFiles/motion-design-skill · squash, anticipation, follow-through"),
       sfx=[(MP_DROP_T, "thump", 0.30), (MP_LAND[0], "thump", 0.24), (MP_LAND[1], "thump", 0.24),
            (MP_BACK_LAND[0], "thump", 0.20), (MP_BACK_LAND[1], "thump", 0.26)])
def draw_principles(t: float) -> Image.Image:
    img = mp_bg().copy()
    glow_at(img, 960, 770, 560, 0.20 + 0.16 * ease_in_out(clamp01((t - 4.1) / 0.7)), (255, 170, 70))

    # jars + impacts
    lit_l = (1.0 if t >= MP_LAND[0] else 0.0) * (1 - 0.62 * ease_in_out(clamp01((t - MP_BACK[0]) / 0.26)))
    lit_r = (1.0 if t >= MP_LAND[1] else 0.0) * (1 - 0.62 * ease_in_out(clamp01((t - MP_BACK[1]) / 0.26)))
    drops_l = 1.0 if (t >= MP_LAND[0] and t < MP_BACK[0]) else 0.0
    drops_r = 1.0 if (t >= MP_LAND[1] and t < MP_BACK[1]) else 0.0
    for k, (jx, jb) in enumerate(MP_JARS):
        tl = MP_LAND[k]
        wob = math.exp(-6.0 * (t - tl)) * math.sin(16.0 * (t - tl)) if t >= tl else 0.0
        mp_paste(img, soft_shadow(), jx, jb + 2, sx=0.74, sy=0.9, alpha=0.85)
        mp_jar(img, jx, jb, lit_l if k == 0 else lit_r, wob if t < tl + 0.6 else 0.0, drops_l if k == 0 else drops_r)
        mp_impact(img, jx, jb, t - tl, 1.0)

    # blob
    cx, cy, sx, sy, base, hop = mp_blob_state(t)
    sh_a = 0.60 * clamp01(1.0 - hop / 140.0) * (0.4 + 0.6 * clamp01((t - 0.3) / 0.3))
    mp_paste(img, soft_shadow(), cx, 808, sx=1.02 * sx * (1 - hop / 500), sy=1.05, alpha=sh_a)
    glow_at(img, cx, cy, 210 * min(1.2, base), 0.26 * base, (255, 176, 80))
    if t >= 0.42:
        mp_paste(img, orb_spr(), cx, cy, sx=MP_R * sx / 128, sy=MP_R * sy / 128)

    # outbound droplets
    sp0 = (960 - 118, 660 - 0.0)
    sp1 = (960 + 118, 660)
    mp_flight(img, t, MP_REL[0], MP_FLY, sp0, (610, 300), (420, 656), 38)
    mp_flight(img, t, MP_REL[1], MP_FLY, sp1, (1310, 300), (1500, 656), 38)

    # face
    if t >= 0.46:
        mp_face(img, cx, cy, sx, sy, t)

    # return sparks
    mp_flight(img, t, MP_BACK[0], MP_BACK_FLY, (420, 646), (560, 250), (960, 650), 30, trail=4)
    mp_flight(img, t, MP_BACK[1], MP_BACK_FLY, (1500, 646), (1350, 240), (960, 650), 30, trail=4)

    # arrival flashes + orbit sparkles
    for tl, k in ((MP_BACK_LAND[0], 1.0), (MP_BACK_LAND[1], 1.15)):
        if t >= tl:
            fl = math.exp(-7.0 * (t - tl)) * k
            glow_at(img, cx, cy, 330, 0.50 * fl, (255, 210, 130))
    if t >= MP_BACK_LAND[0]:
        for i in range(5):
            a = t * (1.1 + 0.17 * i) + i * 1.3
            ox = cx + math.cos(a) * (185 + 14 * i) * sx
            oy = cy + math.sin(a) * 74 * sy - 30
            tw = 0.55 + 0.45 * math.sin(t * 5.0 + i * 1.7)
            rr = (5.5 + 2.5 * (i % 2)) / 128
            mp_paste(img, orb_spr(), ox, oy, sx=rr, sy=rr, alpha=clamp01((t - MP_BACK_LAND[0]) * 1.5) * tw * 0.9)
    return img


# ----------------------------------------------------------------------------
# frame renderer / audio / video
# ----------------------------------------------------------------------------
GRAIN = {}


def render_frame(key: str, t: float) -> Image.Image:
    st = STYLES[key]
    img = st["fn"](t)
    if not isinstance(img, Image.Image):
        raise TypeError(f"{key}: draw function must return Image")
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    if st.get("grain"):
        img = add_grain(img, st["grain"], int(t * FPS))
    dur = st["dur"]
    al = clamp01((t - 0.12) / 0.3) * clamp01((dur - t) / 0.25)
    draw_tag(img, st["tag"][0], st["tag"][1], alpha=al)
    cap = st.get("caption")
    if cap:
        vo_start = st.get("vo_start", 0.4)
        vo_dur = st.get("vo_dur", 0.0)
        if vo_dur > 0:
            t_in = clamp01((t - vo_start + 0.1) / 0.22)
            t_out = clamp01((min(dur - 0.18, vo_start + vo_dur + 0.25) - t) / 0.22)
            ca = min(t_in, t_out)
        else:
            ca = clamp01((t - vo_start + 0.1) / 0.22) * clamp01((dur - t) / 0.3)
        draw_caption(img, cap, ca)
    return img.convert("RGB")


def render_stills(out_dir: Path, styles: list[str], times: list[float]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for sc in STYLES.values():
        if sc.get("vo"):
            sc["vo_dur"] = probe_dur(ASSETS / sc["vo"])
    for key in styles:
        st = STYLES[key]
        for idx, frac in enumerate(times):
            t = frac * st["dur"]
            img = render_frame(key, t)
            img.save(out_dir / f"{key}_{int(frac * 100):03d}.jpg", quality=86)
    print("stills ->", out_dir, len(styles), "styles")


# audio ----------------------------------------------------------------------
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


def _thump(dur: float = 0.22, freq: float = 88.0, gain: float = 0.30, sr: int = SR) -> np.ndarray:
    n = int(dur * sr)
    t = np.linspace(0, dur, n, dtype=np.float32)
    env = np.exp(-t * 22.0)
    wave_ = np.sin(2 * np.pi * (freq + 50.0 * np.exp(-t * 30.0)) * t).astype(np.float32)
    return (wave_ * env * gain).astype(np.float32)


def build_audio(st: dict, dur: float, tmp_wav: Path) -> None:
    total = int(round(dur * SR))
    track = np.zeros(total, dtype=np.float32)
    if st.get("vo"):
        pcm = decode_audio(ASSETS / st["vo"])
        start = int(round(st.get("vo_start", 0.4) * SR))
        end = min(total, start + len(pcm))
        track[start:end] += pcm[:end - start]
    for (tt, kind, gain) in st.get("sfx", []):
        if kind == "thump":
            w = _thump(gain=gain)
        else:
            continue
        s = int(round(tt * SR))
        e = min(total, s + len(w))
        if e > s:
            track[s:e] += w[:e - s]
    n = int(0.04 * SR)
    track[:n] *= np.linspace(0, 1, n, dtype=np.float32)
    track[-n:] *= np.linspace(1, 0, n, dtype=np.float32)
    peak = float(np.max(np.abs(track))) or 1.0
    track = np.clip(track / peak * 0.89, -1, 1)
    with wave.open(str(tmp_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((track * 32767).astype(np.int16).tobytes())


def render_video(key: str, out_path: Path) -> None:
    st = STYLES[key]
    if st.get("vo"):
        st["vo_dur"] = probe_dur(ASSETS / st["vo"])
    else:
        st["vo_dur"] = 0.0
    dur = st["dur"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_wav = out_path.with_suffix(".wav")
    build_audio(st, dur, tmp_wav)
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
    nf = int(round(dur * FPS))
    for k in range(nf):
        t = k / FPS
        frame = render_frame(key, t)
        arr = np.asarray(frame, dtype=np.float32)
        fin = clamp01(t / 0.16)
        fout = clamp01((dur - t - 1.0 / FPS) / 0.16)
        g = min(fin, fout)
        if g < 0.999:
            arr = arr * (g * g * (3 - 2 * g))
        proc.stdin.write(arr.astype(np.uint8).tobytes())
    proc.stdin.close()
    rc = proc.wait()
    tmp_wav.unlink(missing_ok=True)
    if rc != 0:
        raise SystemExit(f"ffmpeg failed: {rc}")
    print(f"OK {out_path} — {nf} frames ({nf / FPS:.1f}s)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--style", default="")
    ap.add_argument("--stills", default="")
    ap.add_argument("--only", default="")
    ap.add_argument("--times", default="0.25,0.55,0.88")
    args = ap.parse_args()
    if args.stills:
        keys = [k.strip() for k in args.only.split(",") if k.strip()] or list(STYLES.keys())
        bad = [k for k in keys if k not in STYLES]
        if bad:
            raise SystemExit(f"unknown style(s): {bad}; known: {list(STYLES)}")
        times = [float(x) for x in args.times.split(",") if x.strip()]
        render_stills(Path(args.stills), keys, times)
    else:
        if args.style not in STYLES:
            raise SystemExit(f"unknown style: {args.style!r}; known: {list(STYLES)}")
        out = Path(args.out or f"out/stil_{args.style}.mp4")
        render_video(args.style, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
