#!/usr/bin/env python3
"""Animasiya testi — "Verlorene Berufe" kanalı üçün paper-cut / shadow-puppet animasiya.

Məqsəd: 20 dəqiqəlik hərəkətsiz şəkillər (stills) yerinə *animasiya* — hərəkət edən
fiqur, paralaks laylar, işıq/fənər, tüstü, qar, kağız keçidləri və kinetik başlıqlar.
Sırf kod (PIL + numpy + ffmpeg), xarici şəkil yoxdur. 1920x1080, 30 fps, 26.5 s.
VO = assets/anim_lab/vo1..4.mp3 (Edge TTS, de-DE-ChristophNeural).

İstifadə:
  python3 anim_lab.py --stills /tmp/prev --times 0.08,0.25,0.48,0.62,0.8,0.95
  python3 anim_lab.py --out out/anim_testi_abdecker.mp4
"""
from __future__ import annotations

import argparse
import math
import random
import subprocess
import sys
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from style_lab import (  # noqa: E402
    W, H, FPS, SR, PAPER, CREAM, NAVY, INK, AMBER, AMBER_L, VERM, GREY,
    F_SANS, F_SERIF, font, text_spr, spr_scaled, paste, camera_zoom, glow_spr, glow_at,
    gradient, with_shadow, add_grain, clamp01, lerp, ease_out, ease_in, ease_in_out,
    ease_out_back, popv, torn_strip, _safe_composite, _rgba, decode_audio, probe_dur, _thump,
    collage_bg,
)

ASSETS = HERE / "assets" / "anim_lab"

# ----------------------------------------------------------------------------
# palitrası (kanalın öz thumbnail dili: tünd gecə + amber + kağız)
# ----------------------------------------------------------------------------
PAPER_C = (240, 233, 216)
INK_NAVY = (19, 27, 46)
SIL = (8, 10, 16)          # silhouette (fiqur)
SIL_FAR = (13, 16, 26)     # uzaq əl-ayaq (bir az açıq)
COAT = (9, 11, 18)
AMBER_RIM = (255, 178, 78)
COOL_RIM = (150, 186, 226)

# ----------------------------------------------------------------------------
# timeline (saniyə)
# ----------------------------------------------------------------------------
DUR = 26.5
T_WIPE1 = (5.75, 6.30)     # A -> B
T_WIPE2 = (18.70, 19.25)   # B -> C
VO_TIMES = [("vo1.mp3", 0.95), ("vo2.mp3", 6.75), ("vo3.mp3", 11.95), ("vo4.mp3", 15.60)]
VO_DUR: dict[str, float] = {}

SUBS = [
    (0.95, 2.75, [("Dein Vater ist ", CREAM), ("Abdecker.", AMBER_L)]),
    (2.80, 5.55, [("Also wirst ", CREAM), ("auch du", AMBER_L), (" einer.", CREAM)]),
    (6.75, 9.15, [("Die Kinder gehen auf die ", CREAM), ("andere", AMBER_L)]),
    (9.20, 11.10, [("Straßenseite, wenn sie dich ", CREAM), ("sehen.", AMBER_L)]),
    (11.95, 14.95, [("Und trotzdem braucht dich ", CREAM), ("jedes Dorf.", AMBER_L)]),
    (15.60, 18.65, [("Das hier ist ", CREAM), ("dein Leben", AMBER_L), (" als Abdecker.", CREAM)]),
]

# ----------------------------------------------------------------------------
# kiçik köməkçilər
# ----------------------------------------------------------------------------
def _font_any(cands):
    for c in cands:
        if Path(c).exists():
            return c
    raise FileNotFoundError(cands)


F_COND = _font_any([
    "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSansCondensed-Bold.ttf",
    F_SANS,
])


def _ease_in_cubic(x: float) -> float:
    x = clamp01(x)
    return x * x * x


def _ik2(a, b, l1, l2, prefer_front=True):
    """2-bəndli IK: a (kökcə) → b (ayaq/əl); diz/dirsək nöqtəsini qaytarır."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    d = math.hypot(dx, dy) or 1e-6
    d = min(max(d, abs(l1 - l2) + 0.5), l1 + l2 - 0.5)
    ux, uy = dx / d, dy / d
    aa = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    h = math.sqrt(max(0.0, l1 * l1 - aa * aa))
    mx, my = a[0] + ux * aa, a[1] + uy * aa
    k1 = (mx - uy * h, my + ux * h)
    k2 = (mx + uy * h, my - ux * h)
    if prefer_front:
        return k1 if k1[0] > k2[0] else k2
    return k1 if k1[0] < k2[0] else k2


# ----------------------------------------------------------------------------
# PUPPET: Abdecker (qoca, bükülmüş, yırğalanan, fənərli) — siluet + rim işığı
# ----------------------------------------------------------------------------
PW, PH = 640, 700
GROUND_Y = 646.0
WALK_T = 1.02            # kəlmə dövrü (saniyə)
WALK_A = 50.0            # addım yarısı (px, sprite lokal)
HIP_H = 250.0
TORSO = 152.0


def puppet_pose(phase: float, t_abs: float) -> dict:
    p = phase % 1.0
    bob = -5.0 + 4.0 * math.cos(4 * math.pi * p + 0.4)
    hipx = 300.0 + 6.0 * math.sin(2 * math.pi * p)
    hipy = GROUND_Y - HIP_H + bob
    lean = 0.36 + 0.035 * math.sin(4 * math.pi * p + 0.5)
    shx = hipx + math.sin(lean) * TORSO
    shy = hipy - math.cos(lean) * TORSO
    hcx = shx + 32.0 + 10.0 * math.sin(lean)
    hcy = shy - 30.0
    # ayaqlar
    stance = 0.62

    def foot(ph):
        ph %= 1.0
        if ph < stance:
            u = ph / stance
            return (hipx + WALK_A * (1 - 2 * u) + 10.0, GROUND_Y, 0.0)
        u = (ph - stance) / (1 - stance)
        lift = 30.0 * math.sin(math.pi * u) ** 1.15
        return (hipx - WALK_A + 2 * WALK_A * ease_in_out(u) + 10.0, GROUND_Y - lift, lift)

    fn = foot(p + 0.5)        # uzaq ayaq (fazada yarım addım irəlidə)
    nn = foot(p)              # yaxın ayaq
    hip = (hipx, hipy)
    kn_f = _ik2(hip, (fn[0], fn[1]), 128, 128, True)
    kn_n = _ik2(hip, (nn[0], nn[1]), 128, 128, True)
    # uzaq əl (arxada yellənir)
    sw = math.sin(2 * math.pi * p + math.pi)
    sh_f = (shx - 8, shy + 8)
    a1 = 0.16 + 0.26 * sw
    el_f = (sh_f[0] + math.sin(a1) * 78, sh_f[1] + math.cos(a1) * 78)
    a2 = a1 - 0.38 - 0.18 * sw
    hd_f = (el_f[0] + math.sin(a2) * 74, el_f[1] + math.cos(a2) * 74)
    # yaxın əl (fənəri tutur): əl hədəfi ombadan qabaqda
    hx_t = hipx + 84 + 9 * math.sin(4 * math.pi * p + 0.3)
    hy_t = hipy - 16 + 4 * math.sin(4 * math.pi * p)
    sh_n = (shx + 8, shy + 10)
    el_n = _ik2(sh_n, (hx_t, hy_t), 80, 80, prefer_front=False)
    hand = (hx_t, hy_t)
    # fənər kətir: asılı dirək kimi yellənir
    psi = 0.16 * math.sin(4 * math.pi * p - 0.6) + 0.06 * math.sin(2 * math.pi * p + 1.0)
    lx = hand[0] + math.sin(psi) * 46
    ly = hand[1] + math.cos(psi) * 46
    return dict(p=p, hip=(hipx, hipy), sh=(shx, shy), sh_f=sh_f, sh_n=sh_n, head=(hcx, hcy),
                lean=lean, kn_f=kn_f, ft_f=fn, kn_n=kn_n, ft_n=nn, el_f=el_f, hd_f=hd_f,
                el_n=el_n, hand=hand, lantern=(lx, ly), psi=psi)


def _poly(pts, s):
    return [(x * s, y * s) for x, y in pts]


def _limb(d, a, b, w, fill, s):
    w = max(1, int(round(w * s)))
    d.line([(a[0] * s, a[1] * s), (b[0] * s, b[1] * s)], fill=fill, width=w)
    r = w / 2.0
    for q in (a, b):
        d.ellipse((q[0] * s - r, q[1] * s - r, q[0] * s + r, q[1] * s + r), fill=fill)


def draw_puppet(phase: float, t_abs: float = 0.0, scale: float = 1.0, ss: int = 2) -> Image.Image:
    """Abdecker sprite-i (PW x PH, RGBA). ss = supersampling."""
    g = puppet_pose(phase, t_abs)
    s = ss
    im = Image.new("RGBA", (PW * s, PH * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    p = g["p"]
    hip, sh = g["hip"], g["sh"]
    hx, hy = g["head"]

    # --- arxa qat: uzaq əl, uzaq ayaq, kürək torbası
    _limb(d, g["sh_f"], g["el_f"], 27, SIL_FAR, s)
    _limb(d, g["el_f"], g["hd_f"], 22, SIL_FAR, s)
    _limb(d, hip, g["kn_f"], 46, SIL_FAR, s)
    _limb(d, g["kn_f"], (g["ft_f"][0], g["ft_f"][1] - 10), 32, SIL_FAR, s)
    # çəkmə (uzaq)
    fx, fy = g["ft_f"][0], g["ft_f"][1]
    _limb(d, (fx - 6, fy - 9), (fx + 26, fy - 5), 17, SIL_FAR, s)

    # kürəkdə kisə (palan) — əyilmiş, uzunsov bağlama
    sway = math.sin(2 * math.pi * p - 0.5)
    sa_pts = []
    cx_s, cy_s = hip[0] - 56 + 4 * sway, hip[1] - 62
    for i in range(14):
        a = 2 * math.pi * i / 14
        rx = 36 + 3 * sway
        ry = 82 - 4 * math.sin(a)
        px_ = cx_s + math.cos(a) * rx * 0.86 + math.sin(a) * ry * 0.42
        py_ = cy_s + math.sin(a) * ry * 0.92 - math.cos(a) * rx * 0.30
        sa_pts.append((px_, py_))
    d.polygon(_poly(sa_pts, s), fill=(15, 18, 28, 255))
    # kisənin boğazı (ip)
    d.line([(sh[0] - 22) * s, (sh[1] + 2) * s, (cx_s + 16) * s, (cy_s - 66) * s], fill=(11, 14, 22, 255),
           width=int(12 * s))
    d.line([(sh[0] - 18) * s, (sh[1] + 18) * s, (sh[0] + 26) * s, (sh[1] + 64) * s], fill=SIL, width=int(8 * s))

    # --- yaxın ayaq
    _limb(d, hip, g["kn_n"], 48, SIL, s)
    _limb(d, g["kn_n"], (g["ft_n"][0], g["ft_n"][1] - 10), 34, SIL, s)
    fx, fy = g["ft_n"][0], g["ft_n"][1]
    _limb(d, (fx - 6, fy - 9), (fx + 28, fy - 5), 18, SIL, s)

    # --- palto (cırıq ətək)
    hem = math.sin(2 * math.pi * p - 0.9)
    hl = 150 + 8 * hem
    coat = [
        (sh[0] - 34, sh[1] - 6),
        (sh[0] - 46, sh[1] + 54),
        (hip[0] - 62 + 6 * hem, hip[1] - 6),
        (hip[0] - 70 + 10 * hem, hip[1] + hl * 0.66),
        (hip[0] - 60 + 14 * hem, hip[1] + hl),
        (hip[0] - 40 + 8 * hem, hip[1] + hl - 22),
        (hip[0] - 26 + 12 * hem, hip[1] + hl + 6),
        (hip[0] - 4 + 8 * hem, hip[1] + hl - 16),
        (hip[0] + 14 + 8 * hem, hip[1] + hl + 4),
        (hip[0] + 36 + 4 * hem, hip[1] + hl * 0.72),
        (hip[0] + 44, hip[1] + 20),
        (sh[0] + 30, sh[1] + 62),
        (sh[0] + 22, sh[1] + 6),
        (sh[0] + 4, sh[1] - 14),
    ]
    d.polygon(_poly(coat, s), fill=COAT)
    # yaxa
    d.polygon(_poly([(sh[0] - 12, sh[1] - 16), (sh[0] + 28, sh[1] - 6), (sh[0] + 18, sh[1] + 34)], s),
              fill=(12, 15, 24, 255))

    # --- baş + papaq (geniş kənarlı)
    d.ellipse(((hx - 27) * s, (hy - 30) * s, (hx + 31) * s, (hy + 28) * s), fill=SIL)
    # burun profili (sağa baxır)
    d.polygon(_poly([(hx + 24, hy - 6), (hx + 40, hy + 6), (hx + 26, hy + 14)], s), fill=SIL)
    # papaq tacı
    crown = [(hx - 26, hy - 16), (hx - 20, hy - 46), (hx + 6, hy - 58), (hx + 30, hy - 44), (hx + 34, hy - 16)]
    d.polygon(_poly(crown, s), fill=(10, 12, 20, 255))
    # papaq kənarı (bir az maili)
    br = [(hx - 64, hy - 12), (hx - 30, hy - 22), (hx + 36, hy - 20), (hx + 62, hy - 8)]
    d.line(_poly([br[0], br[1]], s), fill=SIL, width=int(15 * s))
    d.line(_poly([br[1], br[2]], s), fill=SIL, width=int(17 * s))
    d.line(_poly([br[2], br[3]], s), fill=SIL, width=int(13 * s))
    for q in br:
        r = 7.0
        d.ellipse((q[0] * s - r * s, q[1] * s - r * s, q[0] * s + r * s, q[1] * s + r * s), fill=SIL)

    # --- yaxın əl
    _limb(d, g["sh_n"], g["el_n"], 29, SIL, s)
    _limb(d, g["el_n"], g["hand"], 23, SIL, s)

    # --- fənər (asılı, yırğalanan)
    lx, ly = g["lantern"]
    d.line([(g["hand"][0] * s, g["hand"][1] * s), (lx * s, (ly - 20) * s)], fill=(38, 30, 22, 255), width=int(4 * s))
    # fənər gövdəsi (qəfəs)
    d.rounded_rectangle(((lx - 15) * s, (ly - 20) * s, (lx + 15) * s, (ly + 22) * s), radius=5 * s,
                        fill=(46, 31, 16, 255))
    d.rectangle(((lx - 11) * s, (ly - 13) * s, (lx + 11) * s, (ly + 18) * s), fill=(255, 176, 70, 255))
    d.ellipse(((lx - 7) * s, (ly - 12) * s, (lx + 7) * s, (ly + 6) * s), fill=(255, 228, 150, 255))
    # qəfəs çubuqları
    for dx in (-6, 0, 6):
        d.line([((lx + dx) * s, (ly - 13) * s), ((lx + dx) * s, (ly + 18) * s)], fill=(46, 31, 16, 220), width=int(2.5 * s))
    d.line([((lx - 17) * s, (ly - 20) * s), ((lx + 17) * s, (ly - 20) * s)], fill=(10, 12, 20, 255), width=int(5 * s))
    d.line([((lx - 15) * s, (ly + 22) * s), ((lx + 15) * s, (ly + 22) * s)], fill=(10, 12, 20, 255), width=int(5 * s))

    # --- rim işığı (fənər tərəfi = isti amber; arxa = soyuq ay işığı)
    ar = (255, 172, 70, 150)
    cr = (150, 186, 226, 105)
    # soyuq: papaq təpəsi, kürək, kisə arxası
    d.line(_poly([(hx - 18, hy - 47), (hx + 6, hy - 57), (hx + 29, hy - 44)], s), fill=cr, width=int(4 * s))
    d.line(_poly([(hx - 46, hy - 16), (hx - 22, hy - 26)], s), fill=cr, width=int(3 * s))
    bk0 = (sh[0] - 36, sh[1] + 2)
    bk1 = (hip[0] - 58, hip[1] + 40)
    d.line(_poly([bk0, bk1], s), fill=cr, width=int(3 * s))
    d.line(_poly([(cx_s - 34, cy_s - 44), (cx_s - 10, cy_s - 68), (cx_s + 18, cy_s - 72)], s), fill=cr, width=int(3 * s))
    # isti: kənar, sinə, yaxın ayaq, fənərə yaxın əl
    d.line(_poly([(hx + 29, hy - 18), (hx + 33, hy - 2), (hx + 38, hy + 6)], s), fill=ar, width=int(4 * s))
    d.line(_poly([(hx + 26, hy + 12), (hx + 18, hy + 26)], s), fill=ar, width=int(3 * s))
    d.line(_poly([(sh[0] + 27, sh[1] + 64), (hip[0] + 38, hip[1] + 26), (hip[0] + 40, hip[1] + 96)], s),
           fill=ar, width=int(4 * s))
    d.line(_poly([(g["el_n"][0] + 10, g["el_n"][1] - 6), (g["hand"][0] + 6, g["hand"][1] - 10)], s), fill=ar,
           width=int(3 * s))
    kx, ky = g["kn_n"]
    nx, ny = g["ft_n"][0], g["ft_n"][1] - 30
    d.line(_poly([(kx + 16, ky + 6), (nx + 14, ny)], s), fill=ar, width=int(4 * s))
    d.line(_poly([(fx - 2, fy - 14), (fx + 24, fy - 10)], s), fill=ar, width=int(3 * s))

    if abs(scale - 1.0) > 0.003:
        im = im.resize((int(PW * scale * ss), int(PH * scale * ss)), Image.LANCZOS)
    if ss != 1:
        im = im.resize((im.width // ss, im.height // ss), Image.LANCZOS)
    return im


# ----------------------------------------------------------------------------
# KAĞIZ KOLLAЖ elementləri (Shot A və C)
# ----------------------------------------------------------------------------
@lru_cache(maxsize=None)
def strip_title() -> Image.Image:
    tw = 600
    st = torn_strip(tw, 76, NAVY, 1.3)
    txt = text_spr("VERLORENE BERUFE", F_SANS, 36, CREAM, pad=2)
    _safe_composite(st, txt, int((st.width - txt.width) / 2), int((st.height - txt.height) / 2))
    return with_shadow(st, 8, (4, 6), 80)


@lru_cache(maxsize=None)
def strip_abdecker_big(color=AMBER) -> Image.Image:
    txt = text_spr("ABDECKER", F_COND, 168, INK_NAVY, pad=2)
    tw, th = txt.width + 150, txt.height + 64
    st = torn_strip(tw, th, color, 4.1)
    _safe_composite(st, txt, int((st.width - txt.width) / 2), int((st.height - txt.height) / 2))
    return with_shadow(st, 12, (6, 9), 105)


@lru_cache(maxsize=None)
def strip_sub(text: str, seed: float, color=NAVY, tcol=CREAM, size=44) -> Image.Image:
    txt = text_spr(text, F_SANS, size, tcol, pad=2)
    tw, th = txt.width + 130, txt.height + 44
    st = torn_strip(tw, th, color, seed)
    _safe_composite(st, txt, int((st.width - txt.width) / 2), int((st.height - txt.height) / 2))
    return with_shadow(st, 8, (4, 6), 85)


@lru_cache(maxsize=None)
def stamp_folge() -> Image.Image:
    sz = 300
    im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    red = (186, 46, 40, 232)
    d.ellipse((14, 14, sz - 14, sz - 14), outline=red, width=12)
    d.ellipse((34, 34, sz - 34, sz - 34), outline=red, width=4)
    t1 = text_spr("FOLGE", F_SANS, 44, red, pad=2)
    t2 = text_spr("01", F_SANS, 92, red, pad=2)
    _safe_composite(im, t1, int(sz / 2 - t1.width / 2), 70)
    _safe_composite(im, t2, int(sz / 2 - t2.width / 2), 120)
    # qeyri-bərabər köhnə möhür effekti
    rng = np.random.default_rng(5)
    a = np.asarray(im).copy()
    noise = rng.random(a.shape[:2]) < 0.06
    a[..., 3][noise] = (a[..., 3][noise] * 0.35).astype(np.uint8)
    return Image.fromarray(a, "RGBA")


@lru_cache(maxsize=None)
def puppet_photo() -> Image.Image:
    """Kağız çərçivədə Abdecker silueti (ay işığı + fənər)."""
    iw, ih = 560, 660
    inner = Image.new("RGB", (iw, ih), (10, 16, 28))
    g = gradient((9, 15, 30), (34, 52, 80), (22, 34, 54), 0.62, w=iw, h=ih)
    inner = g.convert("RGB")
    # ulduzlar
    rng = random.Random(12)
    d = ImageDraw.Draw(inner, "RGBA")
    for _ in range(46):
        x, y = rng.uniform(8, iw - 8), rng.uniform(8, ih * 0.55)
        r = rng.uniform(0.8, 2.2)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(228, 234, 244, rng.randint(110, 220)))
    # ay
    mx, my, mr = 452, 82, 40
    gl = glow_spr(128, (150, 182, 222))
    inner_rgba = inner.convert("RGBA")
    paste(inner_rgba, gl, mx, my, scale=170 / 128, alpha=0.55)
    dr = ImageDraw.Draw(inner_rgba, "RGBA")
    dr.ellipse((mx - mr, my - mr, mx + mr, my + mr), fill=(226, 232, 240, 255))
    # ufuq və qar
    dr.rectangle((0, 548, iw, ih), fill=(15, 22, 36, 255))
    dr.rectangle((0, 548, iw, 566), fill=(44, 62, 90, 255))
    # fənər işığı (puppet arxasında)
    ph = 0.17
    gp = puppet_pose(ph, 0.0)
    lxs = (gp["lantern"][0] - 300.0 + 60) * 1.0
    glow_at(inner_rgba, 352, 388, 150, 0.5, (255, 170, 60))
    # siluet
    pup = draw_puppet(ph, 0.0, scale=0.92)
    feet_y = 566.0
    top = int(feet_y - GROUND_Y * 0.92)
    left = int(iw / 2 - 300 * 0.92 + 12)
    _safe_composite(inner_rgba, pup, left, top)
    inner = inner_rgba.convert("RGB")
    # kağız çərçivə
    frame = 26
    pol = Image.new("RGBA", (iw + frame * 2, ih + frame * 2 + 34), (238, 230, 212, 255))
    pol.paste(inner, (frame, frame))
    dp = ImageDraw.Draw(pol)
    dp.rectangle((frame - 2, frame - 2, frame + iw + 1, frame + ih + 1), outline=(20, 26, 40, 110), width=3)
    return with_shadow(pol, blur=18, offset=(12, 16), alpha=115)


@lru_cache(maxsize=None)
def tape_sprite(w: int, h: int, seed: float) -> Image.Image:
    return torn_strip(w, h, (226, 205, 150, 195), seed, edge=10)


def title_card(t: float, end_card: bool = False) -> Image.Image:
    """Shot A (0–6.2 s) və ya Shot C (end card) — kağız kollaj."""
    img = collage_bg().copy()
    if not end_card:
        # sol üst: kanal lenti
        q = ease_out(clamp01((t - 0.15) / 0.5))
        paste(img, strip_title(), lerp(-340, 450, q), 132, angle=-2.4, alpha=clamp01(q * 2.5))
        # "Dein Leben als"
        q = ease_out(clamp01((t - 0.85) / 0.5))
        if q > 0:
            spr = text_spr("Dein Leben als", F_SERIF, 124, INK_NAVY, pad=6)
            paste(img, spr, 610, lerp(336, 300, q) + (1 - q) * 36, alpha=clamp01(q * 1.8))
        # "ABDECKER" amber lent
        sc, al = popv(t, 2.05, 0.42, 2.1)
        if al > 0:
            paste(img, strip_abdecker_big(), 610, 540, scale=0.62 + 0.38 * sc, angle=-2.2, alpha=al)
        # alt lent
        q = ease_out(clamp01((t - 3.25) / 0.45))
        if q > 0:
            paste(img, strip_sub("JEDE WOCHE EIN LEBEN", 2.7, INK_NAVY, CREAM, 42), lerp(250, 620, q), 742,
                  angle=1.4, alpha=clamp01(q * 2))
        # möhür
        sc, al = popv(t, 4.45, 0.34, 2.4)
        if al > 0:
            paste(img, stamp_folge(), 262, 902, scale=0.52 + 0.28 * sc, angle=-12, alpha=al)
        # sağ: çərçivəli siluet foto
        q = ease_out(clamp01((t - 1.35) / 0.6))
        if q > 0:
            px = lerp(1980, 1570, q)
            paste(img, puppet_photo(), px, 512 + math.sin(t * 0.9) * 4, scale=0.92 + 0.06 * q, angle=3.4, alpha=clamp01(q * 2.5))
        tq = popv(t, 2.25, 0.3)
        if tq[1] > 0:
            paste(img, tape_sprite(160, 36, 2.2), 1318, 180, scale=tq[0], angle=-33, alpha=tq[1] * 0.95)
            paste(img, tape_sprite(160, 36, 5.5), 1822, 198, scale=tq[0], angle=36, alpha=tq[1] * 0.95)
        # yüngül kamera hərəkəti
        p = clamp01(t / 6.2)
        img = camera_zoom(img, zoom=1.0 + 0.035 * ease_in_out(p), pan=(lerp(-10, 12, p), 0))
        return img

    # ---------- end card ----------
    q = ease_out(clamp01((t - 0.20) / 0.5))
    if q > 0:
        spr = text_spr("Dein Leben als", F_SERIF, 122, INK_NAVY, pad=6)
        paste(img, spr, 610, lerp(250, 208, q) + (1 - q) * 30, alpha=clamp01(q * 2))
    sc, al = popv(t, 0.55, 0.42, 2.1)
    if al > 0:
        paste(img, strip_abdecker_big(), 610, 442, scale=0.62 + 0.38 * sc, angle=-2.0, alpha=al)
    q = ease_out(clamp01((t - 0.95) / 0.45))
    if q > 0:
        paste(img, strip_sub("JEDE WOCHE EIN LEBEN", 2.7, INK_NAVY, CREAM, 44), lerp(260, 618, q), 640,
              angle=1.3, alpha=clamp01(q * 2))
    q = ease_out(clamp01((t - 1.30) / 0.45))
    if q > 0:
        paste(img, strip_title(), lerp(-320, 420, q), 826, angle=-2.0, alpha=clamp01(q * 2))
    sc, al = popv(t, 1.70, 0.34, 2.4)
    if al > 0:
        paste(img, stamp_folge(), 940, 830, scale=0.50 + 0.28 * sc, angle=-11, alpha=al)
    q = ease_out(clamp01((t - 0.45) / 0.65))
    if q > 0:
        paste(img, puppet_photo(), lerp(2010, 1580, q), 496 + math.sin(t * 0.9) * 4, scale=0.92, angle=3.2,
              alpha=clamp01(q * 2.5))
    tq = popv(t, 1.05, 0.3)
    if tq[1] > 0:
        paste(img, tape_sprite(160, 36, 2.2), 1332, 162, scale=tq[0], angle=-33, alpha=tq[1] * 0.95)
        paste(img, tape_sprite(160, 36, 5.5), 1830, 180, scale=tq[0], angle=36, alpha=tq[1] * 0.95)
    p = clamp01(t / 7.8)
    img = camera_zoom(img, zoom=1.0 + 0.04 * ease_in_out(p), pan=(lerp(-8, 10, p), 0))
    return img


# ----------------------------------------------------------------------------
# SHOT B: gecə kəndi — paralaks laylar, fənərli Abdecker, qar, tüstü
# ----------------------------------------------------------------------------
BASE_SPEED = 130.0
PAR = dict(hills=0.15, village=0.42, trees=0.75, ground=1.0, fore=1.60)
B_TB0 = T_WIPE1[0]          # scene B starts at global t=5.75, tb = t - 5.75


@lru_cache(maxsize=None)
def sky_base() -> Image.Image:
    return gradient((5, 9, 19), (16, 25, 42), (40, 60, 88), 0.70, w=W, h=H)


_STARS = []
_rng = random.Random(42)
for _ in range(130):
    _STARS.append((_rng.uniform(0, W), _rng.uniform(0, H * 0.68), _rng.uniform(0.9, 2.4),
                   _rng.uniform(0, 6.28), _rng.uniform(1.2, 3.4), _rng.randint(110, 230)))


@lru_cache(maxsize=None)
def moon_spr() -> Image.Image:
    r = 60
    sz = 700
    c = sz // 2
    im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    glow = glow_spr(128, (150, 182, 222))
    paste(im, glow, c, c, scale=330 / 128, alpha=0.60)
    d = ImageDraw.Draw(im, "RGBA")
    d.ellipse((c - r, c - r, c + r, c + r), fill=(232, 236, 243, 255))
    return im


@lru_cache(maxsize=None)
def cloud_band() -> Image.Image:
    rng = np.random.default_rng(7)
    w, h = 2600, 520
    low = rng.normal(0, 1, (6, 26)).astype(np.float32)
    low = (low - low.min()) / (np.ptp(low) + 1e-6)
    band = np.asarray(Image.fromarray((low * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC), np.float32) / 255
    band = np.clip((band - 0.50) / 0.5, 0, 1)
    yy = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    band *= np.clip(np.sin(np.pi * np.clip(yy * 1.15, 0, 1)), 0, None) ** 1.5
    arr = np.zeros((h, w, 4), np.uint8)
    arr[..., 0], arr[..., 1], arr[..., 2] = 96, 124, 168
    arr[..., 3] = (band * 120).astype(np.uint8)
    im = Image.fromarray(arr, "RGBA").filter(ImageFilter.GaussianBlur(10))
    return im


@lru_cache(maxsize=None)
def hills_layer() -> Image.Image:
    lw = 2400
    im = Image.new("RGBA", (lw, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    xs = list(range(0, lw + 1, 24))
    for base, amp, col, k in ((700, 42, (19, 28, 44, 255), 1.0), (735, 30, (14, 22, 36, 255), 1.7)):
        pts = []
        for x in xs:
            y = base + amp * math.sin(x / (290 / k) + 1.3 * k) + (amp * 0.5) * math.sin(x / (120 / k) + 0.7)
            pts.append((x, y))
        pts += [(lw, H), (0, H)]
        d.polygon(pts, fill=col)
    return im


_CHIMNEYS: list[tuple] = []
_WINDOWS: list[tuple] = []


@lru_cache(maxsize=None)
def village_layer() -> Image.Image:
    lw = 2900
    im = Image.new("RGBA", (lw, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    rng = random.Random(2026)
    yb = 812

    def house(x, w, h, roof, col=(12, 18, 30, 255), wins=2, chimney=True):
        d.rectangle((x, yb - h, x + w, yb + 6), fill=col)
        d.polygon([(x - 16, yb - h), (x + w + 16, yb - h), (x + w * 0.5, yb - h - roof)], fill=col)
        if chimney:
            cxp = x + w * 0.72
            d.rectangle((cxp - 9, yb - h - roof * 0.78, cxp + 9, yb - h - roof * 0.3), fill=col)
            _CHIMNEYS.append((cxp, yb - h - roof * 0.80))
        for i in range(wins):
            wx = x + w * (0.24 + 0.36 * i)
            wy = yb - h * 0.55
            _WINDOWS.append((wx - 9, wy - 12, wx + 9, wy + 12, rng.uniform(0, 6.28), rng.uniform(0.75, 1.0)))

    def church(x):
        col = (12, 18, 30, 255)
        d.rectangle((x, yb - 150, x + 210, yb + 6), fill=col)
        d.polygon([(x - 14, yb - 150), (x + 224, yb - 150), (x + 105, yb - 232)], fill=col)
        # qüllə
        tx = x + 150
        d.rectangle((tx, yb - 300, tx + 78, yb + 6), fill=col)
        d.polygon([(tx - 10, yb - 300), (tx + 88, yb - 300), (tx + 39, yb - 436)], fill=col)
        d.line([(tx + 39, yb - 436), (tx + 39, yb - 474)], fill=col, width=6)
        _WINDOWS.append((tx + 30, yb - 268, tx + 48, yb - 236, 0.4, 1.0))
        _CHIMNEYS.append((x + 36, yb - 214))

    def mill(x):
        col = (11, 17, 28, 255)
        d.rectangle((x, yb - 150, x + 190, yb + 6), fill=col)
        d.polygon([(x - 14, yb - 150), (x + 204, yb - 150), (x + 95, yb - 238)], fill=col)
        _WINDOWS.append((x + 30, yb - 100, x + 66, yb - 62, 1.2, 0.95))
        _CHIMNEYS.append((x + 150, yb - 190))
        # dəyirman çarxı (fırlanan hissə ayrıca çəkilir)
        return (x + 236, yb - 78, 70)

    mill_c = None
    x = 60
    kinds = ["h", "h", "church", "h", "mill", "h", "h", "h", "church", "h", "h", "mill", "h", "h"]
    i = 0
    while x < lw - 260:
        k = kinds[i % len(kinds)]
        if k == "h":
            w = rng.uniform(120, 190)
            h = rng.uniform(78, 118)
            house(x, w, h, rng.uniform(52, 86), (rng.randint(11, 15), rng.randint(17, 21), rng.randint(28, 34), 255),
                  wins=rng.choice([1, 2, 2, 3]))
            x += w + rng.uniform(34, 90)
        elif k == "church":
            church(x)
            x += 260 + rng.uniform(20, 60)
        else:
            mc = mill(x)
            if mill_c is None:
                mill_c = mc
            x += 250 + rng.uniform(20, 60)
        i += 1
    # ikinci dəyirmanın çarxı üçün ayrıca qeyd (sadəlik: yalnız birinci dönür)
    village_layer.mill_c = mill_c  # type: ignore[attr-defined]
    # uzaq ağac sırası (kəndin arxasında)
    for _ in range(90):
        tx = rng.uniform(0, lw)
        th = rng.uniform(26, 60)
        d.polygon([(tx, yb - th), (tx - th * 0.28, yb), (tx + th * 0.28, yb)], fill=(10, 17, 29, 255))
    return im


@lru_cache(maxsize=None)
def trees_layer() -> Image.Image:
    lw = 3600
    im = Image.new("RGBA", (lw, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    rng = random.Random(77)
    base_y = 878

    def branch(x, y, ang, ln, wd, depth):
        x2 = x + math.cos(ang) * ln
        y2 = y - math.sin(ang) * ln
        d.line([(x, y), (x2, y2)], fill=(8, 12, 19, 255), width=max(1, int(wd)))
        if depth <= 0 or ln < 16:
            return
        n = 2 if rng.random() < 0.72 else 3
        for j in range(n):
            da = rng.uniform(0.32, 0.72) * (1 if j % 2 == 0 else -1) * rng.choice([1, 1, 0.8])
            branch(x2, y2, ang + da * 0.7, ln * rng.uniform(0.62, 0.78), wd * 0.62, depth - 1)

    for tx in [90, 420, 760, 1160, 1500, 1880, 2260, 2600, 2990, 3380]:
        tx += rng.uniform(-50, 50)
        th = rng.uniform(46, 70)
        d.polygon([(tx - th * 0.5, base_y), (tx - 10, base_y - 250), (tx + 10, base_y - 250), (tx + th * 0.5, base_y)],
                  fill=(8, 12, 19, 255))
        branch(tx, base_y - 240, math.pi / 2 + rng.uniform(-0.12, 0.12), rng.uniform(86, 120), 13, 4)
        branch(tx, base_y - 190, math.pi / 2 + rng.uniform(0.5, 0.9), rng.uniform(50, 76), 8, 3)
    # kollar
    for _ in range(40):
        bx = rng.uniform(0, lw)
        bh = rng.uniform(16, 40)
        d.ellipse((bx - bh * 1.4, base_y - bh, bx + bh * 1.4, base_y + 18), fill=(8, 12, 19, 255))
    return im


@lru_cache(maxsize=None)
def ground_layer() -> Image.Image:
    lw = 3900
    im = Image.new("RGBA", (lw, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    rng = random.Random(31)
    top = []
    for x in range(0, lw + 1, 30):
        top.append((x, 872 + 8 * math.sin(x / 210) + 4 * math.sin(x / 63 + 1.0)))
    # qar yolu (ay işığında)
    d.polygon(top + [(lw, H), (0, H)], fill=(15, 22, 36, 255))
    d.polygon([(x, y) for x, y in top] + [(lw, 905), (0, 905)], fill=(27, 38, 56, 255))
    d.polygon([(x, y + 18) for x, y in top] + [(lw, 925), (0, 925)], fill=(36, 50, 72, 255))
    d.polygon([(x, y + 60) for x, y in top] + [(lw, 968), (0, 968)], fill=(21, 31, 47, 255))
    d.polygon([(x, y + 160) for x, y in top] + [(lw, H), (0, H)], fill=(11, 16, 26, 255))
    for _ in range(160):
        gx = rng.uniform(0, lw)
        gy = rng.uniform(910, 1070)
        gw = rng.uniform(6, 24)
        d.ellipse((gx, gy, gx + gw, gy + 3), fill=(52, 70, 98, 70))
    for _ in range(46):
        gx = rng.uniform(0, lw)
        gh = rng.uniform(10, 26)
        for k in range(4):
            d.line([(gx, 905), (gx + rng.uniform(-9, 9), 905 - gh * rng.uniform(0.6, 1.0))], fill=(20, 28, 42, 220), width=2)
    return im


@lru_cache(maxsize=None)
def fore_layer() -> Image.Image:
    lw = 4900
    im = Image.new("RGBA", (lw, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    rng = random.Random(9)
    col = (4, 6, 11, 255)
    for fx in range(160, lw, 520):
        fx += rng.randint(-60, 60)
        tilt = rng.uniform(-10, 10)
        d.polygon([(fx - 20, 1080), (fx - 15 + tilt, 918), (fx + 13 + tilt, 918), (fx + 24, 1080)], fill=col)
        d.polygon([(fx - 20 + tilt, 924), (fx + 20 + tilt, 920), (fx + 22 + tilt, 938), (fx - 22 + tilt, 942)], fill=col)
        for _ in range(10):
            gx = fx + rng.uniform(30, 150)
            gh = rng.uniform(24, 66)
            d.line([(gx, 1080), (gx + rng.uniform(-26, 6), 1080 - gh)], fill=col, width=rng.randint(4, 7))
    return im


@lru_cache(maxsize=None)
def fog_band() -> Image.Image:
    rng = np.random.default_rng(3)
    w, h = 2800, 260
    low = rng.normal(0, 1, (4, 18)).astype(np.float32)
    low = (low - low.min()) / (np.ptp(low) + 1e-6)
    band = np.asarray(Image.fromarray((low * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC), np.float32) / 255
    band = np.clip((band - 0.42) / 0.5, 0, 1)
    yy = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    band *= np.clip(np.sin(np.pi * yy), 0, None) ** 1.3
    arr = np.zeros((h, w, 4), np.uint8)
    arr[..., 0], arr[..., 1], arr[..., 2] = 168, 196, 226
    arr[..., 3] = (band * 78).astype(np.uint8)
    return Image.fromarray(arr, "RGBA").filter(ImageFilter.GaussianBlur(14))


@lru_cache(maxsize=None)
def vignette_spr() -> Image.Image:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dx = (xx / W - 0.5) * 2
    dy = (yy / H - 0.5) * 2
    r = np.sqrt(dx * dx * 0.85 + dy * dy * 0.95)
    a = np.clip((r - 0.62) / 0.55, 0, 1) ** 1.7 * 150
    arr = np.zeros((H, W, 4), np.uint8)
    arr[..., 3] = a.astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


_SNOW = []
_rng = random.Random(5)
for _ in range(130):
    _SNOW.append((_rng.uniform(0, W), _rng.uniform(0, H), _rng.uniform(46, 120), _rng.uniform(-14, 24),
                  _rng.uniform(1.3, 3.4), _rng.randint(110, 205), _rng.uniform(0, 6.28)))

PUPPET_SCALE = 0.92
PUPPET_FEET_Y = 962.0
PUPPET_X0 = 690.0
PUPPET_VX = 27.0


def scene_b(tb: float) -> Image.Image:
    img = sky_base().copy()
    # ulduzlar (parıldayır)
    dsky = ImageDraw.Draw(img, "RGBA")
    for (x, y, r, ph, sp, a) in _STARS:
        tw = 0.55 + 0.45 * math.sin(tb * sp + ph)
        dsky.ellipse((x - r, y - r, x + r, y + r), fill=(228, 236, 248, int(a * tw)))
    # ay
    ms = moon_spr()
    _safe_composite(img, ms, 1510 - ms.width // 2, 196 - ms.height // 2)
    # bulud zolağı
    cb = cloud_band()
    ox = int((tb * 8.0) % (cb.width - W))
    img.alpha_composite(cb.crop((ox, 0, ox + W, cb.height)), (0, 120))

    # uzaq təpələr
    lay = hills_layer()
    ox = int(tb * BASE_SPEED * PAR["hills"])
    img.alpha_composite(lay.crop((ox, 0, ox + W, H)))
    # kənd
    lay = village_layer()
    ox = int(tb * BASE_SPEED * PAR["village"])
    img.alpha_composite(lay.crop((ox, 0, ox + W, H)))
    # pəncərə işıqları (yüngül titrəyir)
    d = ImageDraw.Draw(img, "RGBA")
    for (x0, y0, x1, y1, ph, inten) in _WINDOWS:
        sx = x0 - ox
        if -40 < sx < W + 40:
            fl = 0.80 + 0.20 * math.sin(tb * 5.3 + ph) * math.sin(tb * 1.7 + ph * 2)
            d.rectangle((sx, y0, sx + (x1 - x0), y1), fill=(255, 196, 104, int(235 * fl * inten)))
    # dəyirman çarxı (fırlanır)
    mc = getattr(village_layer, "mill_c", None)
    if mc:
        cx, cy, mr = mc[0] - ox, mc[1], mc[2]
        if -200 < cx < W + 200:
            rot = tb * 1.15
            col = (9, 13, 21, 255)
            for k in range(8):
                a = rot + k * math.pi / 4
                d.line([(cx, cy), (cx + math.cos(a) * mr, cy + math.sin(a) * mr)], fill=col, width=7)
                # çarx qanadı
                px_, py_ = cx + math.cos(a + 0.20) * mr * 0.86, cy + math.sin(a + 0.20) * mr * 0.86
                qx_, qy_ = cx + math.cos(a - 0.16) * mr * 0.5, cy + math.sin(a - 0.16) * mr * 0.5
                d.polygon([(cx + math.cos(a) * mr, cy + math.sin(a) * mr), (px_, py_), (qx_, qy_)], fill=col)
            d.ellipse((cx - mr, cy - mr, cx + mr, cy + mr), outline=col, width=9)
            d.ellipse((cx - 12, cy - 12, cx + 12, cy + 12), fill=col)

    # tüstü (bacalardan)
    pts = []
    for (cx0, cy0) in _CHIMNEYS:
        sx = cx0 - ox
        if -120 < sx < W + 120:
            pts.append((sx, cy0))
    if pts:
        sm = Image.new("RGBA", (W, 520), (0, 0, 0, 0))
        ds = ImageDraw.Draw(sm, "RGBA")
        for (sx, sy) in pts:
            for k in range(14):
                life = ((tb * 0.30 + k / 14.0) % 1.0)
                yy = sy - 20 - life * 250
                xx = sx + 26 * life + 14 * math.sin(life * 6.0 + sx * 0.01 + tb * 0.6)
                rr = 9 + life * 40
                aa = int((1 - life) ** 1.5 * 62 * min(1.0, life * 9))
                ds.ellipse((xx - rr, yy - rr, xx + rr, yy + rr), fill=(150, 172, 200, aa))
        sm = sm.filter(ImageFilter.GaussianBlur(5))
        _safe_composite(img, sm, 0, 0)

    # orta ağaclar
    lay = trees_layer()
    ox = int(tb * BASE_SPEED * PAR["trees"])
    img.alpha_composite(lay.crop((ox, 0, ox + W, H)))
    # torpaq / qar yolu
    lay = ground_layer()
    ox_g = int(tb * BASE_SPEED * PAR["ground"])
    img.alpha_composite(lay.crop((ox_g, 0, ox_g + W, H)))

    # aşağı duman (yerə yaxın)
    fb = fog_band()
    ox = int((tb * 26.0) % (fb.width - W))
    img.alpha_composite(fb.crop((ox, 0, ox + W, fb.height)), (0, 700))
    fb2 = fog_band()
    ox2 = int((tb * 14.0 + 600) % (fb2.width - W))
    img.alpha_composite(fb2.crop((ox2, 0, ox2 + W, fb2.height)).resize((W, 210), Image.BILINEAR), (0, 640))

    # --- Abdecker + fənər
    pp = tb / WALK_T
    g = puppet_pose(pp, tb)
    pxs = PUPPET_X0 + PUPPET_VX * tb + 8 * math.sin(tb * 0.9)
    # fənər ekran koordinatı
    l_sx = pxs - 300 * PUPPET_SCALE + g["lantern"][0] * PUPPET_SCALE
    l_sy = PUPPET_FEET_Y - GROUND_Y * PUPPET_SCALE + g["lantern"][1] * PUPPET_SCALE
    fl = 0.86 + 0.10 * math.sin(tb * 23.0) + 0.06 * math.sin(tb * 37.0 + 1.3)
    # yerə düşən işıq ləçəyi
    glow_at(img, l_sx, PUPPET_FEET_Y + 8, 230, 0.30 * fl, (255, 176, 70))
    glow_at(img, l_sx, l_sy, 270 * (0.96 + 0.06 * fl), 0.52 * fl, (255, 170, 60))
    glow_at(img, l_sx, l_sy, 96, 0.80 * fl, (255, 206, 120))
    glow_at(img, l_sx, l_sy + 2, 36, 0.95 * fl, (255, 240, 190))

    pup = draw_puppet(pp, tb, scale=PUPPET_SCALE)
    left = int(round(pxs - 300 * PUPPET_SCALE))
    top = int(round(PUPPET_FEET_Y - GROUND_Y * PUPPET_SCALE))
    _safe_composite(img, pup, left, top)

    # ön plan (hasar, otlar)
    lay = fore_layer()
    ox = int(tb * BASE_SPEED * PAR["fore"])
    img.alpha_composite(lay.crop((ox, 0, ox + W, H)))

    # qar dənələri
    sf = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ds = ImageDraw.Draw(sf, "RGBA")
    for (x0, y0, vy, vx, r, a, ph) in _SNOW:
        yy = (y0 + vy * tb) % (H + 20) - 10
        xx = (x0 + vx * tb + 12 * math.sin(tb * 0.7 + ph)) % (W + 20) - 10
        ds.ellipse((xx - r, yy - r, xx + r, yy + r), fill=(232, 238, 248, a))
    img.alpha_composite(sf)

    # vinyetka
    img.alpha_composite(vignette_spr())
    return img


# ----------------------------------------------------------------------------
# subtitrlar
# ----------------------------------------------------------------------------
@lru_cache(maxsize=None)
def _sub_font() -> ImageFont.FreeTypeFont:
    return font(F_SANS, 46)


def draw_subtitle(img: Image.Image, parts, alpha: float) -> None:
    if alpha <= 0.01:
        return
    d = ImageDraw.Draw(img, "RGBA")
    f = _sub_font()
    text = "".join(t for t, _ in parts)
    total_w = d.textlength(text, font=f)
    x = (W - total_w) / 2.0
    y = 1002
    for txt, col in parts:
        d.text((x, y), txt, font=f, fill=(col[0], col[1], col[2], int(255 * alpha)),
               stroke_width=5, stroke_fill=(6, 8, 13, int(235 * alpha)))
        x += d.textlength(txt, font=f)


def subtitles_at(t: float, img: Image.Image) -> None:
    for (t0, t1, parts) in SUBS:
        if t0 - 0.10 <= t <= t1 + 0.12:
            a = clamp01((t - (t0 - 0.10)) / 0.16) * clamp01(((t1 + 0.12) - t) / 0.16)
            draw_subtitle(img, parts, a)


# ----------------------------------------------------------------------------
# kağız keçidi (torn paper wipe)
# ----------------------------------------------------------------------------
_EDGE = (24.0 * np.sin(np.arange(H) * 0.047 + 0.3) + 13.0 * np.sin(np.arange(H) * 0.113 + 1.7)
         + 6.0 * np.sin(np.arange(H) * 0.231 + 0.9)).astype(np.float32)


def paper_wipe(a: Image.Image, b: Image.Image, p: float) -> Image.Image:
    ex = lerp(W + 120.0, -140.0, p)
    edge = ex + _EDGE
    xs = np.arange(W, dtype=np.float32)[None, :]
    mask = xs > edge[:, None]
    A = np.asarray(a.convert("RGB"), dtype=np.float32)
    B = np.asarray(b.convert("RGB"), dtype=np.float32)
    out = np.where(mask[..., None], B, A).astype(np.uint8)
    res = Image.fromarray(out, "RGB").convert("RGBA")
    # yırtıq kağız kənarı
    strip = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ds = ImageDraw.Draw(strip)
    ys = np.arange(0, H, 8)
    ys = list(range(0, H, 8)) + [H - 1]
    right = [(float(edge[y]) + 6.0, float(y)) for y in ys]
    left = [(float(edge[y]) - 86.0 + 10.0 * math.sin(y * 0.07), float(y)) for y in reversed(ys)]
    ds.polygon(right + left, fill=(236, 229, 211, 255))
    # kölgə xətti
    sh = [(float(edge[y]) - 86.0 + 10.0 * math.sin(y * 0.07), float(y)) for y in ys]
    ds.line(sh, fill=(150, 140, 120, 140), width=3)
    res.alpha_composite(strip)
    return res


# ----------------------------------------------------------------------------
# frame renderer
# ----------------------------------------------------------------------------
def render_frame(t: float) -> Image.Image:
    if t < T_WIPE1[0] + 0.02:
        img = title_card(t, end_card=False)
    elif t < T_WIPE1[1]:
        p = ease_in_out((t - T_WIPE1[0]) / (T_WIPE1[1] - T_WIPE1[0]))
        img = paper_wipe(title_card(t, False), scene_b(t - B_TB0), p)
    elif t < T_WIPE2[0]:
        img = scene_b(t - B_TB0)
    elif t < T_WIPE2[1]:
        p = ease_in_out((t - T_WIPE2[0]) / (T_WIPE2[1] - T_WIPE2[0]))
        img = paper_wipe(scene_b(t - B_TB0), title_card(t - T_WIPE2[0], end_card=True), p)
    else:
        img = title_card(t - T_WIPE2[0], end_card=True)

    img = img.convert("RGBA")
    subtitles_at(t, img)
    # kağız taxılı (film grain)
    img = add_grain(img.convert("RGB").convert("RGBA"), 2.6, int(t * FPS))
    # son fade-out
    if t > DUR - 0.55:
        a = clamp01((DUR - t) / 0.55)
        a = a * a * (3 - 2 * a)
        arr = np.asarray(img.convert("RGB"), np.float32) * a
        return Image.fromarray(arr.astype(np.uint8), "RGB")
    return img.convert("RGB")


# ----------------------------------------------------------------------------
# audio
# ----------------------------------------------------------------------------
def build_audio(dur: float, tmp_wav: Path) -> None:
    total = int(round(dur * SR))
    track = np.zeros(total, dtype=np.float32)

    # VO
    for name, t0 in VO_TIMES:
        p = ASSETS / name
        if not p.exists():
            continue
        pcm = decode_audio(p)
        s = int(round(t0 * SR))
        e = min(total, s + len(pcm))
        if e > s:
            track[s:e] += pcm[:e - s]

    # külək (yumşaq, aşağı tezlikli səs-küy) + aşağı dron
    t = np.arange(total, dtype=np.float32) / SR
    rng = np.random.default_rng(4)
    noise = rng.normal(0, 1, total).astype(np.float32)
    k = 2400
    cs = np.cumsum(np.concatenate([np.zeros(1, np.float32), noise]))
    wind = (cs[k:] - cs[:-k]) / k
    wind = np.concatenate([wind, np.zeros(k, np.float32)])[:total]
    wind_env = 0.55 + 0.45 * np.sin(2 * np.pi * 0.09 * t + 0.7) * np.sin(2 * np.pi * 0.031 * t + 0.2)
    track += wind * wind_env * 0.052
    drone = (0.50 * np.sin(2 * np.pi * 55.0 * t) + 0.30 * np.sin(2 * np.pi * 82.5 * t + 0.5)
             + 0.18 * np.sin(2 * np.pi * 110.0 * t + 1.1))
    drone_env = 0.55 + 0.45 * np.sin(2 * np.pi * 0.06 * t - 1.2)
    track += drone * drone_env * 0.030

    # effektlər: başlıq zərbələri + kağız keçid vışşı
    for (tt, gain) in ((2.12, 0.22), (4.50, 0.18), (T_WIPE2[0] + 0.55, 0.16)):
        w = _thump(gain=gain)
        s = int(tt * SR)
        e = min(total, s + len(w))
        if e > s:
            track[s:e] += w[:e - s]
    for (w0, w1) in (T_WIPE1, T_WIPE2):
        a, b = int(w0 * SR), int(w1 * SR)
        n = b - a
        if n > 0:
            ww = np.clip(np.sin(np.linspace(0, np.pi, n, dtype=np.float32)), 0.0, 1.0) ** 1.5
            hiss = rng.normal(0, 1, n).astype(np.float32)
            kk = 36
            cs2 = np.cumsum(np.concatenate([np.zeros(1, np.float32), hiss]))
            hp = (cs2[kk:] - cs2[:-kk]) / kk
            hp = np.concatenate([hp, np.zeros(kk, np.float32)])[:n]
            track[a:b] += hp * ww * 0.06

    n = int(0.04 * SR)
    track[:n] *= np.linspace(0, 1, n, dtype=np.float32)
    track[-int(0.6 * SR):] *= np.linspace(1, 0, int(0.6 * SR), dtype=np.float32)
    peak = float(np.max(np.abs(track))) or 1.0
    track = np.clip(track / peak * 0.89, -1, 1)
    with wave.open(str(tmp_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((track * 32767).astype(np.int16).tobytes())


# ----------------------------------------------------------------------------
# video
# ----------------------------------------------------------------------------
def render_video(out_path: Path, max_frames: int | None = None, audio: bool = True) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_wav = out_path.with_suffix(".wav")
    build_audio(DUR, tmp_wav)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", str(tmp_wav),
        "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart", "-shortest", str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None
    nf = int(round(DUR * FPS)) if max_frames is None else max_frames
    for k in range(nf):
        t = k / FPS
        frame = render_frame(t)
        arr = np.asarray(frame, dtype=np.float32)
        fin = clamp01(t / 0.16)
        g = fin
        if g < 0.999:
            arr = arr * (g * g * (3 - 2 * g))
        proc.stdin.write(arr.astype(np.uint8).tobytes())
    proc.stdin.close()
    rc = proc.wait()
    tmp_wav.unlink(missing_ok=True)
    if rc != 0:
        raise SystemExit(f"ffmpeg failed: {rc}")
    print(f"OK {out_path} — {nf} frames ({nf / FPS:.2f}s)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out/anim_testi_abdecker.mp4")
    ap.add_argument("--stills", default="")
    ap.add_argument("--times", default="0.08,0.25,0.48,0.62,0.8,0.95")
    ap.add_argument("--max-frames", type=int, default=0)
    args = ap.parse_args()
    for name, _ in VO_TIMES:
        p = ASSETS / name
        if p.exists():
            VO_DUR[name] = probe_dur(p)
    if args.stills:
        od = Path(args.stills)
        od.mkdir(parents=True, exist_ok=True)
        for frac in [float(x) for x in args.times.split(",") if x.strip()]:
            t = frac * DUR
            render_frame(t).save(od / f"anim_abdecker_{int(round(frac * 100)):03d}.jpg", quality=88)
        print("stills ->", od)
        return 0
    render_video(Path(args.out), max_frames=args.max_frames or None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
