#!/usr/bin/env python3
"""NeuroNächte mechanism animation generator (deterministic, no Node/browser).

Renders a short motion-graphics clip straight to H.264 MP4 via ffmpeg:
  - neuron   : signal traveling along a pathway between two labelled nodes
  - bars     : staggered comparison bars with counting values
  - textcard : kinetic 1–3 line chapter / quote card
  - ring     : animated one-stat circular gauge with count-up value
  - timeline : 2–6 step mechanism / time-axis with a filling line

Deps: Python 3.11+, Pillow, numpy, ffmpeg (libx264) on PATH.
Palette: bg #0B0D12, amber #F5A524, ice #7DD3FC, text #E8E6E1, muted #8A93A6.

Examples:
  python3 mechanism_anim.py neuron --out /tmp/opencode/anim/neuron.mp4 \
      --label-a "Reiz" --label-b "Amygdala" --caption "In 90 Millisekunden übernimmt dein Körper."
  python3 mechanism_anim.py bars --out bars.mp4 --labels "Erinnert|Erfunden" --values "38|72" --suffix "%"
  python3 mechanism_anim.py textcard --out card.mp4 --lines "Dein Gehirn|belügt dich" --kicker "Kapitel 1"
  python3 mechanism_anim.py ring --out ring.mp4 --values "72" --suffix "%" --labels "der Befragten"
  python3 mechanism_anim.py timeline --out timeline.mp4 --labels "Reiz|Amygdala|Reaktion" --values "0 ms|90 ms|300 ms"
  python3 mechanism_anim.py neuron ... --size 1080x1920   # 9:16 Shorts
"""
from __future__ import annotations

import argparse
import math
import os
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- palette
BG = (11, 13, 18)          # #0B0D12
AMBER = (245, 165, 36)     # #F5A524
ICE = (125, 211, 252)      # #7DD3FC
TEXT = (232, 230, 225)     # #E8E6E1
MUTED = (138, 147, 166)    # #8A93A6
PATH_DIM = (46, 55, 72)

FONT_CANDIDATES_BOLD = [
    "/usr/share/fonts/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]
FONT_CANDIDATES_REG = [
    "/usr/share/fonts/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]


def find_font(bold: bool = True, override: str | None = None) -> str:
    if override and os.path.exists(override):
        return override
    for p in (FONT_CANDIDATES_BOLD if bold else FONT_CANDIDATES_REG):
        if os.path.exists(p):
            return p
    sys.exit("No usable TTF font found — pass --font-bold/--font-regular")


# ---------------------------------------------------------------- math helpers
def clamp(x: float, a: float = 0.0, b: float = 1.0) -> float:
    return max(a, min(b, x))


def ease_out(t: float) -> float:
    t = clamp(t)
    return 1.0 - (1.0 - t) ** 3


def ease_in_out(t: float) -> float:
    t = clamp(t)
    return 0.5 - 0.5 * math.cos(math.pi * t)


def lerp(a, b, t):
    if isinstance(a, tuple):
        return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))
    return a + (b - a) * t


def mix(bg, fg, t):
    """linear interpolation between two RGB tuples (t may be 0..1)."""
    t = clamp(t)
    return tuple(int(round(bg[i] + (fg[i] - bg[i]) * t)) for i in range(3))


# ---------------------------------------------------------------- static assets
def make_background(W: int, H: int, seed: int = 7) -> Image.Image:
    """Dark radial vignette + subtle film grain, built once per render."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = W * 0.5, H * 0.44
    d = np.sqrt(((xx - cx) / (W * 0.62)) ** 2 + ((yy - cy) / (H * 0.68)) ** 2)
    falloff = np.clip(1.0 - 0.55 * d ** 1.7, 0.30, 1.0)
    rng = np.random.default_rng(seed)
    grain = rng.normal(0.0, 1.4, size=(H, W)).astype(np.float32)
    base = np.array(BG, dtype=np.float32).reshape(1, 1, 3)
    img = base * falloff[:, :, None] + grain[:, :, None]
    img = np.clip(img, 0, 255).astype(np.uint8)
    return Image.fromarray(img, "RGB")


def glow_sprite(color, radius: int) -> tuple[Image.Image, Image.Image]:
    """Soft radial glow: returns (rgb, alpha-mask) images of 2*radius square."""
    yy, xx = np.mgrid[-radius:radius, -radius:radius].astype(np.float32)
    d = np.sqrt(xx * xx + yy * yy) / max(radius, 1)
    a = np.exp(-(d ** 2) * 4.2) * (1.0 - np.clip((d - 0.82) / 0.18, 0, 1))
    alpha = Image.fromarray(np.clip(a * 255, 0, 255).astype(np.uint8), "L")
    rgb = Image.new("RGB", (radius * 2, radius * 2), color)
    return rgb, alpha


def paste_glow(frame: Image.Image, sprite, cx: float, cy: float, radius: int, strength: float = 1.0):
    if strength <= 0.01:
        return
    rgb, alpha = sprite
    if strength < 0.999:
        alpha = alpha.point(lambda v: int(v * strength))
    frame.paste(rgb, (int(cx - radius), int(cy - radius)), alpha)


# ---------------------------------------------------------------- text helpers
def wrap_lines(draw: ImageDraw.ImageDraw, text: str, font, max_width: float) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit_font(path: str, size: float, draw: ImageDraw.ImageDraw, text: str, max_width: float):
    size = int(size)
    while size > 14:
        f = ImageFont.truetype(path, size)
        if draw.textlength(text, font=f) <= max_width:
            return f
        size -= 2
    return ImageFont.truetype(path, 14)


def draw_eyebrow(draw, x, y, s, bold, alpha=1.0):
    """Small brand/chapter kicker with a tracking feel."""
    text = "N E U R O N Ä C H T E"
    f = ImageFont.truetype(bold, int(24 * s))
    draw.text((x, y), text, font=f, fill=mix(BG, AMBER, 0.85 * alpha))


def draw_caption(draw, W, H, s, bold, caption, y_frac=0.84, align="left", margin_frac=0.065):
    if not caption:
        return
    margin = int(W * margin_frac)
    max_w = W - 2 * margin
    size = 58 * s
    f = ImageFont.truetype(bold, int(size))
    lines = wrap_lines(draw, caption, f, max_w)
    line_h = int(size * 1.22)
    y = int(H * y_frac) - (len(lines) - 1) * line_h if y_frac > 0.5 else int(H * y_frac)
    for ln in lines:
        w = draw.textlength(ln, font=f)
        x = margin if align == "left" else (W - w) / 2
        draw.text((x, y), ln, font=f, fill=TEXT)
        y += line_h


def draw_progress(draw, W, H, s, t, duration):
    p = clamp(t / duration)
    h = max(2, int(4 * s))
    y = H - h
    draw.rectangle([0, y, W, H], fill=(24, 28, 38))
    draw.rectangle([0, y, int(W * p), H], fill=AMBER)


def bezier(p0, p1, p2, p3, n=140):
    pts = []
    for i in range(n + 1):
        u = i / n
        v = 1 - u
        x = v**3 * p0[0] + 3 * v * v * u * p1[0] + 3 * v * u * u * p2[0] + u**3 * p3[0]
        y = v**3 * p0[1] + 3 * v * v * u * p1[1] + 3 * v * u * u * p2[1] + u**3 * p3[1]
        pts.append((x, y))
    return pts


# ---------------------------------------------------------------- presets
def render_neuron(args, W, H, t, dur, bg, bold, reg, s):
    portrait = H > W
    frame = bg.copy()
    d = ImageDraw.Draw(frame)

    # geometry
    if portrait:
        A = (W * 0.50, H * 0.30)
        B = (W * 0.50, H * 0.64)
        c1 = (W * 0.72, H * 0.39)
        c2 = (W * 0.28, H * 0.55)
    else:
        A = (W * 0.21, H * 0.49)
        B = (W * 0.79, H * 0.49)
        c1 = (W * 0.42, H * 0.33)
        c2 = (W * 0.58, H * 0.65)

    pts = bezier(A, c1, c2, B, 150)
    d.line(pts, fill=PATH_DIM, width=max(3, int(7 * s)), joint="curve")
    # faint highlight along the path
    d.line(pts, fill=(62, 76, 98), width=max(1, int(2 * s)), joint="curve")

    node_r = 27 * s
    glow_r = int(120 * s)
    sprite_ice = glow_sprite(ICE, glow_r)
    sprite_amber = glow_sprite(AMBER, glow_r)

    # pulses travel A -> B in a loop; n staggered
    n_pulses = 3
    speed = 0.34  # loops per second
    energy_b = 0.0  # arrival glow on node B
    pulse_positions = []
    for k in range(n_pulses):
        phase = (t * speed + k / n_pulses) % 1.0
        pulse_positions.append(phase)
        # arrival energy just after reaching B
        if phase > 0.93:
            energy_b = max(energy_b, (1 - (1 - phase) / 0.07))

    # node glows
    paste_glow(frame, sprite_ice, A[0], A[1], glow_r, 0.40)
    paste_glow(frame, sprite_amber, B[0], B[1], glow_r, 0.35 + 0.55 * energy_b)
    d = ImageDraw.Draw(frame)

    # nodes: outer ring + inner dot
    for (cx, cy), col, glow in ((A, ICE, 1.0), (B, AMBER, 1.0 + 0.0)):
        r = node_r
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col, width=max(3, int(5 * s)))
        r2 = 8 * s
        d.ellipse([cx - r2, cy - r2, cx + r2, cy + r2], fill=col)
    # arrival ripple ring on B
    if energy_b > 0.02:
        rr = node_r * (1.15 + (1 - energy_b) * 1.5)
        col = mix(BG, AMBER, energy_b * 0.75)
        d.ellipse([B[0] - rr, B[1] - rr, B[0] + rr, B[1] + rr], outline=col, width=max(2, int(3 * s)))

    # travelling pulses (head + fading tail)
    trail_len = 0.085
    for phase in pulse_positions:
        # tail
        steps = 10
        for j in range(steps, 0, -1):
            u = phase - trail_len * (j / steps)
            if u < 0:
                continue
            idx = int(u * (len(pts) - 1))
            x, y = pts[idx]
            rr = lerp(4.0, 13.0, 1 - j / steps) * s
            fade = (1 - j / steps) ** 1.6
            col = mix(BG, ICE, 0.25 + 0.65 * fade)
            d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=col)
        # head glow + core
        idx = int(phase * (len(pts) - 1))
        hx, hy = pts[idx]
        paste_glow(frame, sprite_ice, hx, hy, glow_r, 0.85)
        d = ImageDraw.Draw(frame)
        hr = 11 * s
        d.ellipse([hx - hr, hy - hr, hx + hr, hy + hr], fill=(235, 248, 255))

    # labels
    lab_f = ImageFont.truetype(bold, int(36 * s))
    sub_f = ImageFont.truetype(reg, int(22 * s))
    la, lb = args.label_a or "A", args.label_b or "B"
    if portrait:
        lx = A[0] + 58 * s
        d.text((lx, A[1] - 26 * s), la, font=lab_f, fill=ICE)
        d.text((lx, B[1] - 26 * s), lb, font=lab_f, fill=AMBER)
        if args.sublabel_a:
            d.text((lx, A[1] + 18 * s), args.sublabel_a, font=sub_f, fill=MUTED)
        if args.sublabel_b:
            d.text((lx, B[1] + 18 * s), args.sublabel_b, font=sub_f, fill=MUTED)
    else:
        for (cx, cy), col, lab, sub in ((A, ICE, la, args.sublabel_a), (B, AMBER, lb, args.sublabel_b)):
            w = d.textlength(lab, font=lab_f)
            d.text((cx - w / 2, cy + 58 * s), lab, font=lab_f, fill=col)
            if sub:
                w2 = d.textlength(sub, font=sub_f)
                d.text((cx - w2 / 2, cy + 104 * s), sub, font=sub_f, fill=MUTED)

    # chapter caption + brand
    draw_eyebrow(d, int(W * 0.065), int(H * 0.07), s, bold)
    draw_caption(d, W, H, s, bold, args.caption, y_frac=0.86)
    draw_progress(d, W, H, s, t, dur)
    return frame


def render_bars(args, W, H, t, dur, bg, bold, reg, s):
    frame = bg.copy()
    d = ImageDraw.Draw(frame)

    labels = [x for x in (args.labels or args.caption or "A|B").split("|") if x.strip()]
    values = [float(x) for x in (args.values or "|".join(str(50 + 25 * i) for i in range(len(labels)))).split("|")]
    n = min(len(labels), len(values), 5)
    labels, values = labels[:n], values[:n]
    vmax = max(values) or 1.0

    draw_eyebrow(d, int(W * 0.065), int(H * 0.07), s, bold)

    # caption at top (wrap under eyebrow)
    margin = int(W * 0.065)
    cap_f = ImageFont.truetype(bold, int(52 * s))
    y_cap = int(H * 0.125)
    if args.caption:
        for ln in wrap_lines(d, args.caption, cap_f, W - 2 * margin)[:2]:
            d.text((margin, y_cap), ln, font=cap_f, fill=TEXT)
            y_cap += int(62 * s)

    area_top = H * (0.34 if args.caption else 0.26)
    area_bot = H * (0.70 if not args.caption else 0.735)
    max_bar_w = min(W * 0.12, (W - 2 * margin) / (n * 1.9))
    gap = max_bar_w * 0.75
    total_w = n * max_bar_w + (n - 1) * gap
    x0 = (W - total_w) / 2
    base_y = area_bot
    chart_h = area_bot - area_top

    # baseline
    d.rectangle([margin, base_y + 1, W - margin, base_y + max(2, int(3 * s))], fill=(34, 40, 54))

    lab_f = ImageFont.truetype(bold, int(30 * s))
    val_f = ImageFont.truetype(bold, int(40 * s))
    for i in range(n):
        start = 0.35 + i * 0.22
        grow = ease_out((t - start) / 1.0)
        bx = x0 + i * (max_bar_w + gap)
        col = AMBER if values[i] >= vmax else ICE
        # track
        d.rounded_rectangle([bx, area_top, bx + max_bar_w, base_y], radius=int(max_bar_w * 0.12),
                            fill=(20, 24, 34))
        # fill
        bh = chart_h * (values[i] / vmax) * grow
        if bh > 2:
            d.rounded_rectangle([bx, base_y - bh, bx + max_bar_w, base_y], radius=int(max_bar_w * 0.12), fill=col)
        # value label (counts up)
        shown = values[i] * grow
        txt = (f"{shown:.0f}" if abs(values[i]) >= 10 else f"{shown:.1f}") + (args.suffix or "")
        tw = d.textlength(txt, font=val_f)
        ty = max(area_top - 58 * s, base_y - bh - 64 * s)
        d.text((bx + (max_bar_w - tw) / 2, ty), txt, font=val_f, fill=mix(BG, col, grow))
        # category label
        lw = d.textlength(labels[i], font=lab_f)
        lf = lab_f
        if lw > max_bar_w * 1.25:
            lf = fit_font(args.font_bold if hasattr(args, "font_bold") else FONT_CANDIDATES_BOLD[0],
                          30 * s, d, labels[i], max_bar_w * 1.25)
            lw = d.textlength(labels[i], font=lf)
        d.text((bx + (max_bar_w - lw) / 2, base_y + 22 * s), labels[i], font=lf, fill=TEXT)

    if args.source:
        sf = ImageFont.truetype(reg, int(20 * s))
        d.text((margin, int(H * 0.93)), args.source, font=sf, fill=MUTED)
    draw_progress(d, W, H, s, t, dur)
    return frame


def render_textcard(args, W, H, t, dur, bg, bold, reg, s):
    frame = bg.copy()
    d = ImageDraw.Draw(frame)
    draw_eyebrow(d, int(W * 0.065), int(H * 0.07), s, bold)

    portrait = H > W
    lines = [ln.strip() for ln in (args.lines or args.caption or "Dein Gehirn|belügt dich").split("|") if ln.strip()]
    max_w = W * (0.86 if not portrait else 0.84)
    base_size = (104 if not portrait else 86) * s
    fonts = []
    for ln in lines:
        if len(ln) > 24 or d.textlength(ln, font=ImageFont.truetype(bold, int(base_size))) > max_w:
            fonts.append(fit_font(bold, base_size * 0.82, d, ln, max_w))
        else:
            fonts.append(ImageFont.truetype(bold, int(base_size)))
    line_h = [int(f.size * 1.16) for f in fonts]
    block_h = sum(line_h)
    cy = H * 0.47
    y = cy - block_h / 2

    # optional kicker above
    if args.kicker:
        kf = ImageFont.truetype(bold, int(30 * s))
        k_alpha = ease_out((t - 0.12) / 0.5)
        kw = d.textlength(args.kicker.upper(), font=kf)
        d.text(((W - kw) / 2, y - 64 * s), args.kicker.upper(), font=kf, fill=mix(BG, AMBER, k_alpha))

    last_w = 0
    for i, (ln, f, lh) in enumerate(zip(lines, fonts, line_h)):
        start = 0.28 + i * 0.38
        a = ease_out((t - start) / 0.55)
        if a <= 0.001:
            y += lh
            continue
        w = d.textlength(ln, font=f)
        slide = (1 - a) * 34 * s
        d.text(((W - w) / 2, y + slide), ln, font=f, fill=mix(BG, TEXT, a))
        last_w = w
        y += lh

    # accent underline wipes in center-out after the last line
    ul = ease_out((t - (0.28 + len(lines) * 0.38)) / 0.6)
    if ul > 0.01:
        line_w = max(W * 0.10, min(last_w, W * 0.38)) * ul
        uy = int(cy + block_h / 2 + 30 * s)
        d.rounded_rectangle([(W - line_w) / 2, uy, (W + line_w) / 2, uy + max(3, int(6 * s))],
                            radius=int(3 * s), fill=AMBER)

    if args.subtitle:
        sf = ImageFont.truetype(reg, int(30 * s))
        sa = ease_out((t - 0.9) / 0.7)
        sw = d.textlength(args.subtitle, font=sf)
        d.text(((W - sw) / 2, H * 0.72), args.subtitle, font=sf, fill=mix(BG, MUTED, sa))

    if args.caption:
        draw_caption(d, W, H, s, bold, args.caption, y_frac=0.86)
    draw_progress(d, W, H, s, t, dur)
    return frame


def render_ring(args, W, H, t, dur, bg, bold, reg, s):
    """Animated circular one-stat gauge (value / max)."""
    frame = bg.copy()
    d = ImageDraw.Draw(frame)
    portrait = H > W
    margin = int(W * 0.065)
    draw_eyebrow(d, margin, int(H * 0.07), s, bold)

    cap_f = ImageFont.truetype(bold, int(52 * s))
    y_cap = int(H * 0.125)
    if args.caption:
        for ln in wrap_lines(d, args.caption, cap_f, W - 2 * margin)[:2]:
            d.text((margin, y_cap), ln, font=cap_f, fill=TEXT)
            y_cap += int(62 * s)

    vals = [x.strip() for x in (args.values or "72").split("|") if x.strip()]
    value = float(vals[0]) if vals else 0.0
    vmax = args.max if args.max else 100.0
    frac = clamp(value / vmax) if vmax > 0 else 0.0

    cx = W * 0.5
    cy = H * (0.56 if not portrait else 0.52)
    r = min(W, H) * (0.205 if not portrait else 0.27)
    w = max(10, int(28 * s))

    # dim full track
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(26, 31, 43), width=w)

    grow = ease_in_out((t - 0.35) / 1.25)
    frac_now = frac * grow
    start_deg = -90.0
    end_deg = start_deg + 360.0 * frac_now

    if frac_now > 0.002:
        d.arc([cx - r, cy - r, cx + r, cy + r], start=start_deg, end=end_deg, fill=AMBER, width=w)
        # rounded caps at both ends of the arc
        for deg in (start_deg, end_deg):
            a = math.radians(deg)
            px, py = cx + r * math.cos(a), cy + r * math.sin(a)
            cr = w / 2
            d.ellipse([px - cr, py - cr, px + cr, py + cr], fill=AMBER)
        # subtle inner accent ring
        rr = r - w * 0.95
        if rr > 10:
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=(30, 38, 54), width=max(2, int(3 * s)))

    shown = value * grow
    txt = (f"{shown:.0f}" if abs(value) >= 10 else f"{shown:.1f}") + (args.suffix or "")
    vf = fit_font(args.font_bold, 124 * s, d, txt, r * 1.35)
    d.text((cx, cy), txt, font=vf, fill=mix(BG, TEXT, 0.2 + 0.8 * grow), anchor="mm")

    lab = ""
    if args.labels:
        lab = [x.strip() for x in args.labels.split("|") if x.strip()][0]
    if lab:
        lf = fit_font(args.font_bold, 30 * s, d, lab, r * 1.35)
        d.text((cx, cy + r * 0.42), lab, font=lf, fill=mix(BG, MUTED, 0.25 + 0.75 * grow), anchor="mm")

    if args.source:
        sf = ImageFont.truetype(reg, int(20 * s))
        d.text((margin, int(H * 0.93)), args.source, font=sf, fill=MUTED)
    draw_progress(d, W, H, s, t, dur)
    return frame


def render_timeline(args, W, H, t, dur, bg, bold, reg, s):
    """2–6 step horizontal (or vertical in 9:16) timeline with a filling line."""
    frame = bg.copy()
    d = ImageDraw.Draw(frame)
    portrait = H > W
    margin = int(W * 0.065)
    draw_eyebrow(d, margin, int(H * 0.07), s, bold)

    cap_f = ImageFont.truetype(bold, int(52 * s))
    y_cap = int(H * 0.125)
    if args.caption:
        for ln in wrap_lines(d, args.caption, cap_f, W - 2 * margin)[:2]:
            d.text((margin, y_cap), ln, font=cap_f, fill=TEXT)
            y_cap += int(62 * s)

    labels = [x.strip() for x in (args.labels or "A|B|C").split("|") if x.strip()][:6]
    n = len(labels)
    values = [x.strip() for x in (args.values or "").split("|") if x.strip()]
    p = ease_in_out((t - 0.35) / max(0.9, dur * 0.60))

    if not portrait:
        x0, x1 = W * 0.12, W * 0.88
        y = H * 0.53
        d.line([(x0, y), (x1, y)], fill=PATH_DIM, width=max(4, int(7 * s)))
        xp = x0 + (x1 - x0) * p
        if xp > x0:
            d.line([(x0, y), (xp, y)], fill=mix(BG, AMBER, 0.9), width=max(4, int(7 * s)))
        cell = (x1 - x0) / max(n - 1, 1)
        for i, lab in enumerate(labels):
            fi = i / max(n - 1, 1)
            xi = x0 + (x1 - x0) * fi
            active = p >= fi - 1e-6
            if active:
                r = 13 * s
                d.ellipse([xi - r, y - r, xi + r, y + r], fill=AMBER)
            else:
                r = 11 * s
                d.ellipse([xi - r, y - r, xi + r, y + r], outline=(80, 92, 116), width=max(2, int(4 * s)))
            if i < len(values) and values[i]:
                vf = fit_font(args.font_bold, 38 * s, d, values[i], cell * 0.9)
                vw = d.textlength(values[i], font=vf)
                d.text((xi - vw / 2, y - 78 * s), values[i], font=vf,
                       fill=mix(BG, AMBER if active else MUTED, 0.95 if active else 0.7))
            lf = fit_font(args.font_bold, 29 * s, d, lab, cell * 0.9)
            lw = d.textlength(lab, font=lf)
            d.text((xi - lw / 2, y + 34 * s), lab, font=lf,
                   fill=mix(BG, TEXT, 0.9 if active else 0.55))
    else:
        x = W * 0.22
        y0, y1 = H * 0.32, H * 0.68
        d.line([(x, y0), (x, y1)], fill=PATH_DIM, width=max(4, int(7 * s)))
        yp = y0 + (y1 - y0) * p
        if yp > y0:
            d.line([(x, y0), (x, yp)], fill=mix(BG, AMBER, 0.9), width=max(4, int(7 * s)))
        for i, lab in enumerate(labels):
            fi = i / max(n - 1, 1)
            yi = y0 + (y1 - y0) * fi
            active = p >= fi - 1e-6
            if active:
                r = 13 * s
                d.ellipse([x - r, yi - r, x + r, yi + r], fill=AMBER)
            else:
                r = 11 * s
                d.ellipse([x - r, yi - r, x + r, yi + r], outline=(80, 92, 116), width=max(2, int(4 * s)))
            tx = x + 44 * s
            max_w = W - tx - margin
            if i < len(values) and values[i]:
                vf = fit_font(args.font_bold, 36 * s, d, values[i], max_w)
                d.text((tx, yi - 46 * s), values[i], font=vf,
                       fill=mix(BG, AMBER if active else MUTED, 0.95 if active else 0.7))
                lf = fit_font(args.font_bold, 28 * s, d, lab, max_w)
                d.text((tx, yi + 2 * s), lab, font=lf,
                       fill=mix(BG, TEXT, 0.9 if active else 0.55))
            else:
                lf = fit_font(args.font_bold, 30 * s, d, lab, max_w)
                d.text((tx, yi - 20 * s), lab, font=lf,
                       fill=mix(BG, TEXT, 0.9 if active else 0.55))

    if args.source:
        sf = ImageFont.truetype(reg, int(20 * s))
        d.text((margin, int(H * 0.93)), args.source, font=sf, fill=MUTED)
    draw_progress(d, W, H, s, t, dur)
    return frame


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="NeuroNächte mechanism animation generator")
    ap.add_argument("preset", choices=["neuron", "bars", "textcard", "ring", "timeline"])
    ap.add_argument("--out", required=True, help="output .mp4 path")
    ap.add_argument("--duration", type=float, default=6.0)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--size", default="1920x1080", help="WxH, e.g. 1920x1080 or 1080x1920")
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--label-a", default="Signal")
    ap.add_argument("--label-b", default="Gehirn")
    ap.add_argument("--sublabel-a", default="")
    ap.add_argument("--sublabel-b", default="")
    ap.add_argument("--caption", default="")
    ap.add_argument("--labels", default="")
    ap.add_argument("--values", default="")
    ap.add_argument("--suffix", default="")
    ap.add_argument("--max", type=float, default=100.0, help="ring: maximum value for the gauge")
    ap.add_argument("--source", default="")
    ap.add_argument("--lines", default="")
    ap.add_argument("--kicker", default="")
    ap.add_argument("--subtitle", default="")
    ap.add_argument("--font-bold", default="")
    ap.add_argument("--font-regular", default="")
    args = ap.parse_args()

    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg not found on PATH")
    try:
        W, H = [int(x) for x in args.size.lower().split("x")]
    except Exception:
        sys.exit("--size must look like 1920x1080")

    bold = find_font(True, args.font_bold)
    reg = find_font(False, args.font_regular)
    args.font_bold = bold
    s = min(W, H) / 1080.0

    bg = make_background(W, H)
    nframes = max(1, int(round(args.duration * args.fps)))
    renderer = {"neuron": render_neuron, "bars": render_bars, "textcard": render_textcard,
                "ring": render_ring, "timeline": render_timeline}[args.preset]

    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(args.fps), "-i", "-",
        "-an", "-c:v", "libx264", "-preset", "medium", "-crf", str(args.crf),
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", out,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    fade_in, fade_out = 0.45, 0.35
    for i in range(nframes):
        t = i / args.fps
        frame = renderer(args, W, H, t, args.duration, bg, bold, reg, s)
        # global fade in/out via blend against background
        a = ease_out(t / fade_in) * ease_out((args.duration - t) / fade_out)
        if a < 0.999:
            frame = Image.blend(bg, frame, clamp(a))
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        sys.exit(f"ffmpeg failed with exit code {rc}")
    print(out)


if __name__ == "__main__":
    main()
