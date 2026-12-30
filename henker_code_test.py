#!/usr/bin/env python3
"""VB001 Henker — 1 min REAL puppet-motion test (paper-cut IK character).

Unlike berufe_lang.py (static cast PNG + pan/zoom), the Henker here is a
drawn puppet: 2-bone IK legs with a planting gait, counter-swinging arms,
a sword arm that raises and holds, gallows rope pendulum, flapping crows,
chimney smoke, twinkling windows, parallax layers scrolling past while the
camera tracks the walker. Reuses anim_lab.py scenery/puppet math and
berufe_lang.py subtitles/encoding. Server-only render (GitHub Actions):
  python3 henker_puppet_test.py --words out/vo/words.json --audio out/vo/x.wav \
      --out out --name vb001_puppet_test --workers 4
Still QA: --still 5,25,45,60 --still-dir /tmp/stills
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import anim_lab as A          # scenery layers, puppet math, snow/crows
import berufe_lang as B       # Subtitles, encode_segment, concat_and_mux
from PIL import Image, ImageDraw, ImageFilter

W, H, FPS = A.W, A.H, A.FPS
PW, PH = A.PW, A.PH
GROUND_Y = A.GROUND_Y
SIL, SIL_FAR, COAT = A.SIL, A.SIL_FAR, A.COAT
SCALE = 1.42
FEET_Y = 962.0
SCROLL_SPEED = 78.0           # ground px/s while walking (A.BASE_SPEED*0.6)

# ---------------------------------------------------------------------------
# Henker puppet pose (adapted from anim_lab.puppet_pose)
# mode: "walk" (gait phase advances) or "stand" (feet planted)
# raise_amt 0..1: sword arm lowered -> raised; bow 0..1: head/torso bow
# ---------------------------------------------------------------------------

def henker_pose(t: float, mode: str, phase: float, raise_amt: float, bow: float) -> dict:
    p = phase % 1.0
    walking = mode == "walk"
    if walking:
        bob = -5.0 + 4.0 * math.cos(4 * math.pi * p + 0.4)
        hipx = 300.0 + 6.0 * math.sin(2 * math.pi * p)
        lean = 0.16 + 0.03 * math.sin(4 * math.pi * p + 0.5) + 0.10 * bow

        def foot(ph):
            ph %= 1.0
            if ph < 0.62:
                u = ph / 0.62
                return (hipx + A.WALK_A * (1 - 2 * u) + 10.0, GROUND_Y, 0.0)
            u = (ph - 0.62) / 0.38
            lift = 30.0 * math.sin(math.pi * u) ** 1.15
            return (hipx - A.WALK_A + 2 * A.WALK_A * A.ease_in_out(u) + 10.0, GROUND_Y - lift, lift)

        fn, nn = foot(p + 0.5), foot(p)
    else:
        bob = 1.6 * math.sin(2 * math.pi * t / 3.2)          # breathing
        hipx = 300.0
        lean = 0.16 + 0.02 * math.sin(2 * math.pi * t / 3.2) + 0.22 * bow
        fn = (284.0, GROUND_Y, 0.0)
        nn = (320.0, GROUND_Y, 0.0)
    hipy = GROUND_Y - A.HIP_H + bob
    shx = hipx + math.sin(lean) * A.TORSO
    shy = hipy - math.cos(lean) * A.TORSO
    hcx = shx + 30.0 + 10.0 * math.sin(lean) + 14.0 * bow
    hcy = shy - 30.0 + 12.0 * bow
    hip = (hipx, hipy)
    kn_f = A._ik2(hip, (fn[0], fn[1]), 128, 128, True)
    kn_n = A._ik2(hip, (nn[0], nn[1]), 128, 128, True)
    # far arm: counter-swing while walking, hangs while standing
    sh_f = (shx - 8, shy + 8)
    if walking:
        sw = math.sin(2 * math.pi * p + math.pi)
        a1 = 0.16 + 0.26 * sw
        el_f = (sh_f[0] + math.sin(a1) * 78, sh_f[1] + math.cos(a1) * 78)
        a2 = a1 - 0.38 - 0.18 * sw
        hd_f = (el_f[0] + math.sin(a2) * 74, el_f[1] + math.cos(a2) * 74)
    else:
        sway = 3.0 * math.sin(2 * math.pi * t / 3.2 + 0.7)
        el_f = (sh_f[0] - 6 + sway, sh_f[1] + 76)
        hd_f = (el_f[0] - 4, el_f[1] + 72)
    # near arm: sword hand — lowered at the belt -> raised above the shoulder
    sh_n = (shx + 8, shy + 10)
    hand_down = (hipx + 80, hipy - 4)
    hand_up = (hipx + 114, shy - 8)
    hx = hand_down[0] + (hand_up[0] - hand_down[0]) * raise_amt
    hy = hand_down[1] + (hand_up[1] - hand_down[1]) * raise_amt
    if walking:
        hx += 9 * math.sin(4 * math.pi * p + 0.3)
        hy += 4 * math.sin(4 * math.pi * p)
    el_n = A._ik2(sh_n, (hx, hy), 80, 80, False)
    hand = (hx, hy)
    # sword direction: pointing down-forward -> up-forward as the arm raises
    d_down = (math.sin(0.32), math.cos(0.32))
    d_up = (math.sin(0.38), -math.cos(0.38))
    dx = d_down[0] + (d_up[0] - d_down[0]) * raise_amt
    dy = d_down[1] + (d_up[1] - d_down[1]) * raise_amt
    n = math.hypot(dx, dy) or 1.0
    sword_dir = (dx / n, dy / n)
    return dict(p=p, hip=hip, sh=(shx, shy), sh_f=sh_f, sh_n=sh_n, head=(hcx, hcy),
                lean=lean, kn_f=kn_f, ft_f=fn, kn_n=kn_n, ft_n=nn, el_f=el_f, hd_f=hd_f,
                el_n=el_n, hand=hand, sword_dir=sword_dir, walking=walking)


def draw_henker(t: float, mode: str, phase: float, raise_amt: float, bow: float,
                ss: int = 2) -> Image.Image:
    """Henker sprite (PW x PH, ss supersampling) — Henker/Scharfrichter silhouette."""
    g = henker_pose(t, mode, phase, raise_amt, bow)
    s = ss
    im = Image.new("RGBA", (PW * s, PH * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    p = g["p"]
    hip, sh = g["hip"], g["sh"]
    hx, hy = g["head"]
    walking = g["walking"]

    def limb(a, b, w, fill):
        A._limb(d, a, b, w, fill, s)

    def boot(ft, fill):  # planted foot flat, swinging foot toe-down (animation-principles: pose follows motion)
        fx, fy = ft[0], ft[1]
        lift = ft[2] if len(ft) > 2 else 0.0
        toe = (fx + 30, fy - 4) if lift < 4 else (fx + 17, fy + 15)
        limb((fx - 6, fy - 9), toe, 18, fill)
        limb((fx - 7, fy - 8), (fx - 7, fy + 2), 12, fill)   # heel

    # far side: arm + leg (behind coat)
    limb(g["sh_f"], g["el_f"], 27, SIL_FAR)
    limb(g["el_f"], g["hd_f"], 22, SIL_FAR)
    limb(hip, g["kn_f"], 46, SIL_FAR)
    limb(g["kn_f"], (g["ft_f"][0], g["ft_f"][1] - 10), 32, SIL_FAR)
    boot(g["ft_f"], SIL_FAR)
    # near leg
    limb(hip, g["kn_n"], 48, SIL)
    limb(g["kn_n"], (g["ft_n"][0], g["ft_n"][1] - 10), 34, SIL)
    boot(g["ft_n"], SIL)
    # coat (torn hem sways with the gait)
    hem = math.sin(2 * math.pi * p - 0.9) if walking else 0.4 * math.sin(2 * math.pi * t / 3.2)
    hl = 150 + 8 * hem
    coat = [
        (sh[0] - 34, sh[1] - 6), (sh[0] - 46, sh[1] + 54),
        (hip[0] - 62 + 6 * hem, hip[1] - 6), (hip[0] - 70 + 10 * hem, hip[1] + hl * 0.66),
        (hip[0] - 60 + 14 * hem, hip[1] + hl), (hip[0] - 40 + 8 * hem, hip[1] + hl - 22),
        (hip[0] - 26 + 12 * hem, hip[1] + hl + 6), (hip[0] - 4 + 8 * hem, hip[1] + hl - 16),
        (hip[0] + 14 + 8 * hem, hip[1] + hl + 4), (hip[0] + 36 + 4 * hem, hip[1] + hl * 0.72),
        (hip[0] + 44, hip[1] + 20), (sh[0] + 30, sh[1] + 62),
        (sh[0] + 22, sh[1] + 6), (sh[0] + 4, sh[1] - 14),
    ]
    d.polygon(A._poly(coat, s), fill=COAT)
    d.polygon(A._poly([(sh[0] - 12, sh[1] - 16), (sh[0] + 28, sh[1] - 6), (sh[0] + 18, sh[1] + 34)], s),
              fill=(12, 15, 24, 255))
    # capelet collar over the shoulders + front opening edge
    collar = [(sh[0] - 40, sh[1] + 4), (sh[0] + 36, sh[1] + 6),
              (hip[0] + 34, hip[1] - 42), (hip[0] - 54, hip[1] - 40)]
    d.polygon(A._poly(collar, s), fill=(17, 19, 27, 255))
    d.line(A._poly([(hip[0] - 54, hip[1] - 40), (hip[0] + 34, hip[1] - 42)], s),
           fill=(120, 96, 58, 200), width=int(3 * s))
    front_x = hip[0] + 30 + 0.3 * (sh[0] - hip[0])
    d.line(A._poly([(front_x, sh[1] + 30), (hip[0] + 24 + 8 * hem, hip[1] + hl - 8)], s),
           fill=(26, 29, 40, 255), width=int(5 * s))
    # belt (brown leather + brass buckle, like the locked cast henker)
    bw0 = (hip[0] - 42 + 0.35 * (sh[0] - hip[0]), hipy_belt := hip[1] - 58)
    bw1 = (hip[0] + 32 + 0.35 * (sh[0] - hip[0]), hipy_belt)
    d.line(A._poly([bw0, bw1], s), fill=(122, 84, 32, 255), width=int(17 * s))
    d.rectangle(((bw1[0] - 26) * s, (bw1[1] - 10) * s, (bw1[0] - 6) * s, (bw1[1] + 10) * s),
                fill=(245, 165, 36, 255))
    # belt pouch with lagged swing (follow-through)
    psw = (4.0 * math.sin(2 * math.pi * p - 0.9) if walking else 2.0 * math.sin(2 * math.pi * t / 3.2 - 0.7))
    pcx, pcy = bw1[0] - 34 + psw, hipy_belt + 30
    d.line(A._poly([(pcx, pcy - 16), (bw1[0] - 10, hipy_belt)], s), fill=(90, 62, 32, 255), width=int(6 * s))
    d.rounded_rectangle(((pcx - 19) * s, (pcy - 15) * s, (pcx + 19) * s, (pcy + 17) * s),
                        radius=int(6 * s), fill=(112, 78, 42, 255))
    d.line(A._poly([(pcx - 19, pcy - 4), (pcx + 19, pcy - 4)], s), fill=(66, 44, 24, 255), width=int(4 * s))
    # head group rotates around the neck pivot (look / bow), hat lags slightly
    neck = (sh[0] + 6, sh[1] - 2)
    tilt = -7.0 * bow - 3.0 * raise_amt + (1.5 * math.sin(4 * math.pi * p) if walking
                                           else 2.0 * math.sin(2 * math.pi * t / 3.4))

    def _rp(pt):
        a = math.radians(tilt)
        x, y = pt[0] - neck[0], pt[1] - neck[1]
        return (neck[0] + x * math.cos(a) + y * math.sin(a), neck[1] - x * math.sin(a) + y * math.cos(a))

    def _rpoly(pts):
        return A._poly([_rp(q) for q in pts], s)

    hxc, hyc = _rp((hx, hy))
    d.ellipse(((hxc - 27) * s, (hyc - 30) * s, (hxc + 31) * s, (hyc + 28) * s), fill=SIL)
    d.polygon(_rpoly([(hx + 24, hy - 6), (hx + 42, hy + 6), (hx + 26, hy + 14)]), fill=SIL)  # hooked nose
    d.polygon(_rpoly([(hx + 8, hy + 16), (hx + 24, hy + 17), (hx + 16, hy + 32)]),
              fill=(18, 16, 14, 255))  # beard wedge
    ex2, ey2 = _rp((hx + 20, hy - 3))
    d.ellipse(((ex2 - 3) * s, (ey2 - 2) * s, (ex2 + 4) * s, (ey2 + 2) * s), fill=(245, 190, 110, 255))  # eye glint
    crown = [(hx - 24, hy - 14), (hx - 18, hy - 54), (hx + 4, hy - 68), (hx + 10, hy - 62),
             (hx + 30, hy - 50), (hx + 32, hy - 14)]
    d.polygon(_rpoly(crown), fill=(10, 12, 20, 255))
    d.line(_rpoly([(hx - 22, hy - 30), (hx + 30, hy - 32)]), fill=(70, 54, 34, 255), width=int(5 * s))  # hat band
    brim = [(hx - 58, hy - 4), (hx + 58, hy + 2), (hx + 36, hy - 16), (hx - 30, hy - 18)]
    d.polygon(_rpoly(brim), fill=SIL)
    d.line(_rpoly([(hx - 58, hy - 4), (hx + 58, hy + 2)]), fill=(150, 186, 226, 110), width=int(3 * s))
    # near arm + cuff band at the wrist
    limb(g["sh_n"], g["el_n"], 29, SIL)
    limb(g["el_n"], g["hand"], 23, SIL)
    _dx, _dy = g["hand"][0] - g["el_n"][0], g["hand"][1] - g["el_n"][1]
    _dl = math.hypot(_dx, _dy) or 1.0
    _dx, _dy = _dx / _dl, _dy / _dl
    _cx, _cy = g["hand"][0] - _dx * 16, g["hand"][1] - _dy * 16
    d.line(A._poly([(_cx - _dy * 15, _cy + _dx * 15), (_cx + _dy * 15, _cy - _dx * 15)], s),
           fill=(84, 64, 40, 255), width=int(13 * s))
    # --- sword (Richtschwert): grip at the hand, blade along sword_dir ---
    hx2, hy2 = g["hand"]
    sdx, sdy = g["sword_dir"]
    perpx, perpy = -sdy, sdx
    tip = (hx2 + sdx * 228, hy2 + sdy * 228)
    blade = [(hx2 + perpx * 10, hy2 + perpy * 10),
             (tip[0] + perpx * 2, tip[1] + perpy * 2),
             (tip[0] - perpx * 2, tip[1] - perpy * 2),
             (hx2 - perpx * 10, hy2 - perpy * 10)]
    d.polygon(A._poly(blade, s), fill=(178, 190, 208, 255))
    d.line(A._poly([(hx2 + sdx * 18, hy2 + sdy * 18), (tip[0] - sdx * 22, tip[1] - sdy * 22)], s),
           fill=(110, 122, 142, 255), width=int(4 * s))
    d.line(A._poly([(hx2 + perpx * 8 + sdx * 16, hy2 + perpy * 8 + sdy * 16),
                    (tip[0] + perpx * 2 - sdx * 6, tip[1] + perpy * 2 - sdy * 6)], s),
           fill=(238, 244, 252, 230), width=int(3 * s))   # moonlit edge
    # guard + grip wraps + pommel
    gp0 = (hx2 + perpx * 26, hy2 + perpy * 26)
    gp1 = (hx2 - perpx * 26, hy2 - perpy * 26)
    d.line(A._poly([gp0, gp1], s), fill=(150, 160, 178, 255), width=int(9 * s))
    grip_end = (hx2 - sdx * 28, hy2 - sdy * 28)
    d.line(A._poly([(hx2, hy2), grip_end], s), fill=(58, 40, 24, 255), width=int(11 * s))
    for k in (0.35, 0.6, 0.85):
        wx2, wy2 = hx2 - sdx * 28 * k, hy2 - sdy * 28 * k
        d.line(A._poly([(wx2 - perpy * 6, wy2 + perpx * 6), (wx2 + perpy * 6, wy2 - perpx * 6)], s),
               fill=(30, 20, 12, 255), width=int(3 * s))
    r = 9 * s
    d.ellipse((grip_end[0] * s - r, grip_end[1] * s - r, grip_end[0] * s + r, grip_end[1] * s + r),
              fill=(245, 165, 36, 255))
    # gripping hand over the handle (mitten + thumb), far hand at its wrist
    d.ellipse(((hx2 - 12) * s, (hy2 - 13) * s, (hx2 + 13) * s, (hy2 + 12) * s), fill=SIL)
    d.ellipse(((hx2 + 6) * s, (hy2 - 4) * s, (hx2 + 18) * s, (hy2 + 8) * s), fill=SIL)
    fxh, fyh = g["hd_f"]
    d.ellipse(((fxh - 11) * s, (fyh - 12) * s, (fxh + 12) * s, (fyh + 11) * s), fill=SIL_FAR)
    # rim light: cold moonlight on the back/hat edge, warm amber on the sword side
    cr = (150, 186, 226, 105)
    ar = (255, 172, 70, 130)
    d.line(A._poly([(hxc - 16, hyc - 52), (hxc + 8, hyc - 65), (hxc + 28, hyc - 50)], s), fill=cr, width=int(4 * s))
    d.line(A._poly([(hxc + 28, hyc - 18), (hxc + 36, hyc + 4)], s), fill=ar, width=int(4 * s))
    d.line(A._poly([(g["el_n"][0] + 10, g["el_n"][1] - 6), (g["hand"][0] + 6, g["hand"][1] - 10)], s),
           fill=ar, width=int(3 * s))
    kx, ky = g["kn_n"]
    d.line(A._poly([(kx + 16, ky + 6), (g["ft_n"][0] + 14, g["ft_n"][1] - 30)], s), fill=ar, width=int(4 * s))
    if ss != 1:
        im = im.resize((PW, PH), Image.LANCZOS)
    return im


# ---------------------------------------------------------------------------
# gallows prop (adapted from anim_lab.scene_d): swaying rope, sitting crows
# ---------------------------------------------------------------------------

def draw_gallows(img: Image.Image, t: float, gx: float = 1400.0):
    d = ImageDraw.Draw(img, "RGBA")
    wood = (6, 9, 15, 255)
    top_y, base_y = 252.0, 800.0
    d.polygon([(gx - 15, base_y), (gx - 11, top_y), (gx + 11, top_y), (gx + 15, base_y)], fill=wood)
    d.polygon([(gx - 150, top_y - 6), (gx + 150, top_y - 6), (gx + 150, top_y + 20), (gx - 150, top_y + 20)], fill=wood)
    d.polygon([(gx + 150, top_y - 10), (gx + 176, top_y + 2), (gx + 150, top_y + 24)], fill=wood)
    d.line([(gx, top_y + 96), (gx + 106, top_y + 22)], fill=wood, width=15)
    d.line([(gx, top_y + 80), (gx - 80, top_y + 20)], fill=wood, width=12)
    d.line([(gx + 11, top_y + 3), (gx + 14, base_y)], fill=(104, 128, 160, 150), width=3)
    d.line([(gx - 148, top_y - 4), (gx + 150, top_y - 4)], fill=(120, 146, 180, 165), width=3)
    piv_x, piv_y = gx + 58.0, top_y + 20.0
    ang = 0.10 * math.sin(t * 1.35) + 0.035 * math.sin(t * 2.1 + 1.0)
    rope_len = 196.0
    ex, ey = piv_x + math.sin(ang) * rope_len, piv_y + math.cos(ang) * rope_len
    rope_col = (176, 152, 110, 255)
    d.line([(piv_x, piv_y), (ex, ey)], fill=rope_col, width=6)
    d.line([(piv_x + 1, piv_y), (ex + 1, ey)], fill=(86, 74, 54, 200), width=2)
    d.ellipse((ex - 9, ey - 8, ex + 9, ey + 10), fill=rope_col)
    nx = ex + math.sin(ang) * 26
    ny = ey + math.cos(ang) * 26
    d.ellipse((nx - 22, ny - 26, nx + 22, ny + 28), outline=rope_col, width=8)
    d.line([(ex, ey + 6), (nx + 2, ny - 22)], fill=rope_col, width=6)
    for (bx, by, sz, ph) in ((gx - 92, top_y - 8, 22, 0.3), (gx + 112, top_y - 8, 20, 2.2)):
        py = by - 2 * math.sin(t * 0.9 + ph)
        d.ellipse((bx - sz * 0.82, py - sz * 0.52, bx + sz * 0.62, py + sz * 0.42), fill=(5, 8, 14, 255))
        d.polygon([(bx - sz * 0.8, py - sz * 0.1), (bx - sz * 1.5, py + sz * 0.08), (bx - sz * 0.7, py + sz * 0.18)],
                  fill=(5, 8, 14, 255))
        hx3 = bx + sz * 0.62 + 2 * math.sin(t * 2.1 + ph)
        hy3 = py - sz * 0.42 + 2.5 * math.sin(t * 1.7 + ph)
        d.ellipse((hx3 - sz * 0.34, hy3 - sz * 0.32, hx3 + sz * 0.34, hy3 + sz * 0.32), fill=(5, 8, 14, 255))
        d.polygon([(hx3 + sz * 0.28, hy3 - sz * 0.05), (hx3 + sz * 0.86, hy3 + sz * 0.10), (hx3 + sz * 0.24, hy3 + sz * 0.20)],
                  fill=(5, 8, 14, 255))
    A._draw_flock(d, t, A._D_CROWS, cy_off=0)


# ---------------------------------------------------------------------------
# renderer: segments by sentence groups, signed scroll + walk distance
# ---------------------------------------------------------------------------
SEG_GROUPS = [(0, 2, "walk", +1), (2, 5, "stand", 0), (5, 7, "walk", -1), (7, 8, "stand", 0)]


class PuppetRenderer:
    def __init__(self, words: dict):
        self.words = words
        self.duration = float(words["duration"])
        self.total_frames = int(round(self.duration * FPS))
        sents = [s for b in words["blocks"] for s in b["sentences"]]
        self.subs = B.Subtitles(sents, self.duration)
        # segment boundaries at group-start sentence times
        bounds = [0.0] + [sents[g[0]]["t0"] for g in SEG_GROUPS[1:]] + [self.duration]
        self.segs = []
        s_signed, d_dist = 0.0, 0.0
        for i, (a, b_, mode, direction) in enumerate(SEG_GROUPS):
            t0, t1 = bounds[i], bounds[i + 1]
            self.segs.append(dict(t0=t0, t1=t1, mode=mode, dir=direction,
                                  s0=s_signed, d0=d_dist))
            dur = max(0.0, t1 - t0)
            s_signed += direction * SCROLL_SPEED * dur
            if mode == "walk":
                d_dist += SCROLL_SPEED * dur
        A.village_layer()  # populate _WINDOWS/_CHIMNEYS once
        self._centers = {}
        for name, fn in (("hills", A.hills_layer), ("village", A.village_layer),
                         ("trees", A.trees_layer), ("ground", A.ground_layer),
                         ("fore", A.fore_layer)):
            self._centers[name] = max(0, (fn().width - W) // 2)

    def _seg_at(self, t: float):
        for i, sg in enumerate(self.segs):
            if t < sg["t1"] or i == len(self.segs) - 1:
                return i, sg
        return len(self.segs) - 1, self.segs[-1]

    def _params(self, t: float, i: int, sg: dict):
        s_val = sg["s0"] + sg["dir"] * SCROLL_SPEED * max(0.0, t - sg["t0"]) if sg["mode"] == "walk" else sg["s0"]
        d_val = sg["d0"] + (SCROLL_SPEED * max(0.0, t - sg["t0"]) if sg["mode"] == "walk" else 0.0)
        phase = d_val / 130.0 / A.WALK_T
        raise_amt = 0.0
        bow = 0.0
        if i == 1:
            u = max(0.0, min(1.0, (t - sg["t0"]) / 2.5))
            raise_amt = u * u * (3 - 2 * u)
            if t < sg["t0"] + 0.6:   # anticipation: arm dips back before the raise
                raise_amt -= 0.10 * math.sin(math.pi * (t - sg["t0"]) / 0.6)
        if i == 3:
            u = max(0.0, min(1.0, (t - sg["t0"]) / 2.0))
            bow = u * u * (3 - 2 * u)
        return s_val, phase, raise_amt, bow

    def _ox(self, name: str, s_val: float, layer_w: int) -> int:
        ox = int(round(self._centers[name] + s_val * A.PAR[name]))
        return max(0, min(layer_w - W, ox))

    def _seg_frame(self, t: float, i: int) -> Image.Image:
        sg = self.segs[i]
        s_val, phase, raise_amt, bow = self._params(t, i, sg)
        img = A.sky_base().copy()
        dsky = ImageDraw.Draw(img, "RGBA")
        for (x, y, r, ph, sp, a) in A._STARS:
            tw = 0.55 + 0.45 * math.sin(t * sp + ph)
            dsky.ellipse((x - r, y - r, x + r, y + r), fill=(228, 236, 248, int(a * tw)))
        ms = A.moon_spr()
        A._safe_composite(img, ms, 1510 - ms.width // 2, 196 - ms.height // 2)
        A.glow_at(img, 1510, 196, 300, 0.22, (150, 182, 222))
        cb = A.cloud_band()
        ox = int((t * 8.0) % (cb.width - W))
        img.alpha_composite(cb.crop((ox, 0, ox + W, cb.height)), (0, 120))
        # parallax layers (signed scroll, clamped to layer widths)
        lay = A.hills_layer(); ox_h = self._ox("hills", s_val, lay.width)
        img.alpha_composite(lay.crop((ox_h, 0, ox_h + W, H)))
        lay = A.village_layer(); ox_v = self._ox("village", s_val, lay.width)
        img.alpha_composite(lay.crop((ox_v, 0, ox_v + W, H)))
        d = ImageDraw.Draw(img, "RGBA")
        for (x0, y0, x1, y1, ph, inten) in A._WINDOWS:
            sx = x0 - ox_v
            if -40 < sx < W + 40:
                fl = 0.80 + 0.20 * math.sin(t * 5.3 + ph) * math.sin(t * 1.7 + ph * 2)
                d.rectangle((sx, y0, sx + (x1 - x0), y1), fill=(255, 196, 104, int(235 * fl * inten)))
        mc = getattr(A.village_layer, "mill_c", None)
        if mc:
            cx, cy, mr = mc[0] - ox_v, mc[1], mc[2]
            if -200 < cx < W + 200:
                rot = t * 1.15
                col = (9, 13, 21, 255)
                for k in range(8):
                    a = rot + k * math.pi / 4
                    d.line([(cx, cy), (cx + math.cos(a) * mr, cy + math.sin(a) * mr)], fill=col, width=7)
                    px_, py_ = cx + math.cos(a + 0.20) * mr * 0.86, cy + math.sin(a + 0.20) * mr * 0.86
                    qx_, qy_ = cx + math.cos(a - 0.16) * mr * 0.5, cy + math.sin(a - 0.16) * mr * 0.5
                    d.polygon([(cx + math.cos(a) * mr, cy + math.sin(a) * mr), (px_, py_), (qx_, qy_)], fill=col)
                d.ellipse((cx - mr, cy - mr, cx + mr, cy + mr), outline=col, width=9)
                d.ellipse((cx - 12, cy - 12, cx + 12, cy + 12), fill=col)
        # chimney smoke
        pts = [(cx0 - ox_v, cy0) for (cx0, cy0) in A._CHIMNEYS if -120 < cx0 - ox_v < W + 120]
        if pts:
            sm = Image.new("RGBA", (W, 520), (0, 0, 0, 0))
            ds = ImageDraw.Draw(sm, "RGBA")
            for (sx, sy) in pts:
                for k in range(10):
                    life = ((t * 0.30 + k / 10.0) % 1.0)
                    yy = sy - 20 - life * 250
                    xx = sx + 26 * life + 14 * math.sin(life * 6.0 + sx * 0.01 + t * 0.6)
                    rr = 9 + life * 40
                    aa = int((1 - life) ** 1.5 * 62 * min(1.0, life * 9))
                    ds.ellipse((xx - rr, yy - rr, xx + rr, yy + rr), fill=(150, 172, 200, aa))
            sm = sm.filter(ImageFilter.GaussianBlur(5))
            A._safe_composite(img, sm, 0, 0)
        lay = A.trees_layer(); ox_t = self._ox("trees", s_val, lay.width)
        img.alpha_composite(lay.crop((ox_t, 0, ox_t + W, H)))
        lay = A.ground_layer(); ox_g = self._ox("ground", s_val, lay.width)
        img.alpha_composite(lay.crop((ox_g, 0, ox_g + W, H)))
        # gallows stands in the two standing segments
        if i in (1, 3):
            draw_gallows(img, t, gx=1400.0)
        # ground fog
        fb = A.fog_band()
        ox = int((t * 26.0) % (fb.width - W))
        img.alpha_composite(fb.crop((ox, 0, ox + W, fb.height)), (0, 700))
        # --- Henker puppet (tracking camera: world scrolls, he stays) ---
        flip = sg["dir"] < 0
        px = 1160.0 if flip else 760.0
        px += 24.0 * math.sin(t * 0.45 + i)
        pup = draw_henker(t, sg["mode"], phase, raise_amt, bow, ss=2)
        if flip:
            pup = pup.transpose(Image.FLIP_LEFT_RIGHT)
        anchor_x = (PW - 300) * SCALE if flip else 300 * SCALE
        # soft ground shadow
        sh_im = Image.new("RGBA", (620, 70), (0, 0, 0, 0))
        ImageDraw.Draw(sh_im).ellipse([0, 0, 619, 69], fill=(3, 4, 8, 150))
        sh_im = sh_im.filter(ImageFilter.GaussianBlur(14))
        img.alpha_composite(sh_im, (int(px - 310), int(FEET_Y - 26)))
        A._safe_composite(img, pup, int(round(px - anchor_x)), int(round(FEET_Y - GROUND_Y * SCALE)))
        # foreground + snow + vignette
        lay = A.fore_layer(); ox_f = self._ox("fore", s_val, lay.width)
        img.alpha_composite(lay.crop((ox_f, 0, ox_f + W, H)))
        sf = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ds = ImageDraw.Draw(sf, "RGBA")
        for (x0, y0, vy, vx, r, a, ph) in A._SNOW:
            yy = (y0 + vy * t) % (H + 20) - 10
            xx = (x0 + vx * t + 12 * math.sin(t * 0.7 + ph)) % (W + 20) - 10
            ds.ellipse((xx - r, yy - r, xx + r, yy + r), fill=(232, 238, 248, a))
        img.alpha_composite(sf)
        img.alpha_composite(A.vignette_spr())
        return img.convert("RGB")

    def frame(self, t: float) -> Image.Image:
        i, sg = self._seg_at(t)
        frame = self._seg_frame(t, i)
        # crossfade at segment cuts
        if i > 0 and t < sg["t0"] + 0.45:
            p = max(0.0, min(1.0, (t - sg["t0"]) / 0.45))
            p = p * p * (3 - 2 * p)
            frame = Image.blend(self._seg_frame(t, i - 1), frame, p)
        frame = self._overlays(frame, t)
        if t > self.duration - 1.1:
            a = max(0.0, min(1.0, (self.duration - t) / 1.1))
            if a < 0.999:
                import numpy as np
                frame = Image.fromarray((np.asarray(frame, dtype=np.float32) * a).astype("uint8"), "RGB")
        return frame

    def _overlays(self, frame: Image.Image, t: float) -> Image.Image:
        # opening title (0–5.2 s, fades in/out)
        if t < 5.2:
            k = 1.0
            if t < 0.45:
                k = t / 0.45
            if 5.2 - t < 0.8:
                k = min(k, (5.2 - t) / 0.8)
            if k > 0.01:
                ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                d = ImageDraw.Draw(ov)
                d.rounded_rectangle([410, 150, 1510, 470], radius=18, fill=(8, 10, 16, int(165 * k)))
                d.text((960, 205), "V E R L O R E N E   B E R U F E", font=B._font("bold", 34),
                       fill=(245, 165, 36, int(255 * k)), anchor="ma")
                d.text((960, 258), "HENKER / SCHARFRICHTER", font=B._font("bold", 74),
                       fill=(240, 233, 216, int(255 * k)), anchor="ma")
                d.rectangle([760, 352, 1160, 357], fill=(245, 165, 36, int(255 * k)))
                d.text((960, 372), "Du hättest im Mittelalter kein Henker sein wollen",
                       font=B._font("reg", 34), fill=(240, 233, 216, int(235 * k)), anchor="ma")
                d.text((960, 420), "Episodenfilm · 1. Folge", font=B._font("reg", 28),
                       fill=(125, 211, 252, int(235 * k)), anchor="ma")
                frame.paste(ov, (0, 0), ov)
        elif t >= 5.2:
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            d.rounded_rectangle([56, 36, 560, 108], radius=10, fill=(6, 8, 13, 150))
            d.text((80, 50), "VERLORENE BERUFE", font=B._font("bold", 26), fill=(245, 165, 36, 255))
            d.text((80, 80), "00 · KALTSTART (Hook)", font=B._font("reg", 24), fill=(240, 233, 216, 235))
            frame.paste(ov, (0, 0), ov)
        self.subs.draw(frame, t)
        return frame


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--words", required=True)
    ap.add_argument("--audio", default=None)
    ap.add_argument("--out", default="out")
    ap.add_argument("--name", default="vb001_puppet_test")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--segments", type=int, default=0)
    ap.add_argument("--segment", type=int, default=0)
    ap.add_argument("--still", default="")
    ap.add_argument("--still-dir", default="/tmp/stills")
    ap.add_argument("--no-mux", action="store_true")
    a = ap.parse_args()

    words = json.loads(Path(a.words).read_text(encoding="utf-8"))
    r = PuppetRenderer(words)
    if a.still:
        od = Path(a.still_dir)
        od.mkdir(parents=True, exist_ok=True)
        for ts in a.still.split(","):
            t = float(ts)
            p = od / f"still_{t:07.2f}.png"
            r.frame(t).save(p)
            print("still", p, flush=True)
        return 0
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    if a.segments and a.segment:
        B.encode_segment(r, out_dir / f"{a.name}_part{a.segment:02d}.mp4", a.segment, a.segments)
        return 0
    nseg = max(1, a.workers)
    if nseg == 1:
        video_only = out_dir / f"{a.name}_video.mp4"
        B.encode_segment(r, video_only, 1, 1)
    else:
        procs, parts = [], []
        for k in range(1, nseg + 1):
            p = out_dir / f"{a.name}_part{k:02d}.mp4"
            parts.append(p)
            cmd = [sys.executable, str(Path(__file__).resolve()), "--words", str(a.words),
                   "--out", str(out_dir), "--name", a.name, "--segments", str(nseg), "--segment", str(k)]
            procs.append(subprocess.Popen(cmd))
        if any(p.wait() != 0 for p in procs):
            raise SystemExit("worker failed")
        lst = out_dir / "concat.txt"
        lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
        video_only = out_dir / f"{a.name}_video.mp4"
        subprocess.run([B._ffmpeg_bin(), "-v", "error", "-y", "-f", "concat", "-safe", "0",
                        "-i", str(lst), "-c", "copy", str(video_only)], check=True)
    if a.audio and not a.no_mux:
        audio = Path(a.audio)
        final = out_dir / f"{a.name}.mp4"
        subprocess.run([B._ffmpeg_bin(), "-v", "error", "-y", "-i", str(video_only), "-i", str(audio),
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                        "-map", "0:v:0", "-map", "1:a:0", "-shortest", "-movflags", "+faststart",
                        str(final)], check=True)
        print(f"final: {final} ({final.stat().st_size / 1e6:.1f} MB)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
