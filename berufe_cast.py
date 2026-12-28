#!/usr/bin/env python3
"""Verlorene Berufe — kilidli personaj kitabxanası (fixed cast), sırf kod: PIL + numpy.

Hər personaj bir dəfə deterministik çəkilir, `assets/berufe/cast/<id>.png` kimi saxlanır
və bütün epizodlarda TƏKRAR İSTİFADƏ olunur. Registry: `assets/berufe/registry.json`.

Üslub: tünd siluet + isti amber rim (sağ) + soyuq buz rim (sol); hamı sağa baxır (səhnədə
lazım olsa üfüqi çevrilir). Kanvas 760×1040, ayaq xətti GY=1010, ox CX=360.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
OUT = HERE / "assets" / "berufe"
CAST_DIR = OUT / "cast"
CAST_DIR.mkdir(parents=True, exist_ok=True)

CW, CH = 760, 1040
GY = 1010.0
CX = 360.0

SIL = (8, 10, 17, 255)
SIL2 = (14, 17, 27, 255)        # paltarın orta tonu
SIL_FAR = (11, 13, 22, 255)     # uzaq əl/ayaq
HAIR = (5, 7, 12, 255)
APRON = (26, 30, 40, 255)
ACC = (104, 72, 30, 255)        # tutqun amber qurşaq/kəmər
ACC2 = (168, 122, 58, 255)      # parlaq amber detallar (zəncir, toqqa)
CREAM_DIM = (150, 142, 124, 255)
STEEL = (74, 88, 110, 255)
WOOD = (32, 24, 16, 255)
ROPE = (156, 134, 96, 255)
LANTERN = (255, 184, 88, 255)
LANTERN_HI = (255, 230, 158, 255)


# ----------------------------------------------------------------------------
# rim light (numpy, sprite-in alpha üzərindən)
# ----------------------------------------------------------------------------
def _shift(m: np.ndarray, dx: int, dy: int) -> np.ndarray:
    out = np.zeros_like(m)
    h, w = m.shape
    xs, xd = slice(max(0, -dx), min(w, w - dx)), slice(max(0, dx), min(w, w + dx))
    ys, yd = slice(max(0, -dy), min(h, h - dy)), slice(max(0, dy), min(h, h + dy))
    out[yd, xd] = m[ys, xs]
    return out


def add_rim(im: Image.Image, k: int = 3, warm=(255, 176, 78, 200), cool=(150, 186, 226, 140),
            top_cool=(160, 190, 224, 95), axis: float = CX) -> Image.Image:
    a = np.asarray(im)[..., 3]
    m = a > 110
    if not m.any():
        return im
    h, w = m.shape
    ov = np.zeros((h, w, 4), dtype=np.float32)
    r1 = m & ~_shift(m, -k, 0)
    l1 = m & ~_shift(m, k, 0)
    t1 = m & ~_shift(m, 0, k)
    ov[r1] = warm
    ov[l1] = cool
    xx = np.arange(w)[None, :]
    tc = t1 & (xx < axis + 14) & ~r1
    ov[tc] = top_cool
    out = im.copy()
    out.alpha_composite(Image.fromarray(ov.astype(np.uint8), "RGBA"))
    # softer wider halo band
    ov2 = np.zeros((h, w, 4), dtype=np.float32)
    r2 = m & ~_shift(m, -(k + 4), 0)
    l2 = m & ~_shift(m, k + 4, 0)
    ov2[r2] = (warm[0], warm[1], warm[2], 44)
    ov2[l2] = (cool[0], cool[1], cool[2], 32)
    out.alpha_composite(Image.fromarray(ov2.astype(np.uint8), "RGBA"))
    return out


# ----------------------------------------------------------------------------
# drawing helper
# ----------------------------------------------------------------------------
class Pen:
    def __init__(self, ss: int):
        self.s = ss
        self.im = Image.new("RGBA", (CW * ss, CH * ss), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)

    def P(self, pts):
        return [(x * self.s, y * self.s) for x, y in pts]

    def poly(self, pts, fill):
        self.d.polygon(self.P(pts), fill=fill)

    def line(self, pts, fill, w):
        self.d.line(self.P(pts), fill=fill, width=max(1, int(round(w * self.s))), joint="curve")

    def ell(self, cx, cy, rx, ry, fill, outline=None, ow=0):
        s = self.s
        self.d.ellipse(((cx - rx) * s, (cy - ry) * s, (cx + rx) * s, (cy + ry) * s), fill=fill,
                       outline=outline, width=max(1, int(round(ow * s))) if outline else 0)

    def rect(self, x0, y0, x1, y1, fill):
        s = self.s
        self.d.rectangle((x0 * s, y0 * s, x1 * s, y1 * s), fill=fill)

    def rrect(self, x0, y0, x1, y1, r, fill):
        s = self.s
        self.d.rounded_rectangle((x0 * s, y0 * s, x1 * s, y1 * s), radius=r * s, fill=fill)

    def limb(self, a, b, w, fill):
        s = self.s
        ww = max(1, int(round(w * s)))
        self.d.line([(a[0] * s, a[1] * s), (b[0] * s, b[1] * s)], fill=fill, width=ww)
        r = ww / 2.0
        for q in (a, b):
            self.d.ellipse((q[0] * s - r, q[1] * s - r, q[0] * s + r, q[1] * s + r), fill=fill)

    def glow(self, cx, cy, r, col=(255, 176, 70), a_max=110, power=2.2):
        """Radial yumşaq işıq ləkəsi (şəffaf kanvasa)."""
        s = self.s
        n = max(4, int(round(2 * r * s)))
        yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
        d = np.sqrt((xx - n / 2 + 0.5) ** 2 + (yy - n / 2 + 0.5) ** 2) / (n / 2)
        a = np.clip(1 - d, 0, 1) ** power * a_max
        layer = np.zeros((n, n, 4), dtype=np.uint8)
        layer[..., 0], layer[..., 1], layer[..., 2] = col
        layer[..., 3] = a.astype(np.uint8)
        self.im.alpha_composite(Image.fromarray(layer, "RGBA"), (int(round((cx - r) * s)), int(round((cy - r) * s))))


# ----------------------------------------------------------------------------
# props
# ----------------------------------------------------------------------------
def _shaft_prop(f: Pen, prop: str, hx: float, H: float, L):
    """Yerdən yuxarı qalxan uzun əşyalar: hellebarde, stab, mistgabel, besen, stange."""
    top = GY - (1.04 * H if prop != "stange" else 1.02 * H)
    f.line([(hx, GY), (hx, top)], WOOD, L(0.017))
    if prop == "hellebarde":
        f.poly([(hx - L(0.012), top + L(0.02)), (hx + L(0.028), top + L(0.03)), (hx + L(0.004), top - L(0.10)),
                (hx - L(0.006), top - L(0.07))], STEEL)
        f.poly([(hx + L(0.004), top + L(0.105)), (hx + L(0.075), top + L(0.075)), (hx + L(0.085), top + L(0.135)),
                (hx + L(0.055), top + L(0.185)), (hx + L(0.004), top + L(0.165))], STEEL)
        f.line([(hx + L(0.004), top + L(0.105)), (hx + L(0.004), top + L(0.165))], WOOD, L(0.022))
    elif prop == "mistgabel":
        for dx in (-0.028, -0.009, 0.010, 0.029):
            f.line([(hx + L(dx), top + L(0.02)), (hx + L(dx * 0.9), top - L(0.055))], STEEL, L(0.009))
        f.line([(hx - L(0.030), top + L(0.022)), (hx + L(0.031), top + L(0.022))], STEEL, L(0.012))
    elif prop == "besen":
        f.poly([(hx - L(0.012), top + L(0.03)), (hx + L(0.012), top + L(0.03)), (hx + L(0.062), top - L(0.05)),
                (hx - L(0.048), top - L(0.045))], (44, 36, 26, 255))
        for k in range(5):
            f.line([(hx + L(-0.012 + k * 0.006), top + L(0.01)), (hx + L(-0.042 + k * 0.024), top - L(0.045))],
                   (70, 58, 40, 255), L(0.006))
        f.line([(hx - L(0.016), top + L(0.035)), (hx + L(0.016), top + L(0.035))], ACC2, L(0.012))
    elif prop == "stange":
        f.ell(hx, top, L(0.020), L(0.020), WOOD)


def _hand_prop(f: Pen, prop: str, hand, H: float, L):
    """Əldə tutulan qısa əşyalar."""
    hx, hy = hand
    if prop == "schwert":
        # Richtschwert — ucu aşağı, dik
        f.line([(hx, hy - L(0.05)), (hx, hy + L(0.022))], WOOD, L(0.020))
        f.line([(hx - L(0.048), hy + L(0.022)), (hx + L(0.050), hy + L(0.026))], STEEL, L(0.016))
        f.ell(hx, hy - L(0.052), L(0.013), L(0.013), ACC2)
        f.poly([(hx - L(0.026), hy + L(0.032)), (hx + L(0.030), hy + L(0.034)), (hx + L(0.032), hy + L(0.33)),
                (hx + L(0.014), hy + L(0.40)), (hx + L(-0.004), hy + L(0.33))], (96, 112, 138, 255))
        f.line([(hx - L(0.006), hy + L(0.045)), (hx - L(0.004), hy + L(0.325))], (176, 194, 220, 200), L(0.007))
        f.line([(hx + L(0.028), hy + L(0.04)), (hx + L(0.030), hy + L(0.33))], (214, 226, 244, 190), L(0.005))
    elif prop == "beil":
        # Richtbeil — sap qalxır, baş yuxarıda
        f.line([(hx - L(0.012), hy + L(0.075)), (hx + L(0.020), hy - L(0.255))], WOOD, L(0.019))
        f.poly([(hx + L(0.012), hy - L(0.262)), (hx + L(0.028), hy - L(0.292)), (hx + L(0.108), hy - L(0.305)),
                (hx + L(0.116), hy - L(0.215)), (hx + L(0.034), hy - L(0.205)), (hx + L(0.014), hy - L(0.215))], STEEL)
        f.line([(hx + L(0.108), hy - L(0.305)), (hx + L(0.116), hy - L(0.215))], (206, 220, 240, 170), L(0.006))
    elif prop == "hammer":
        f.line([(hx, hy + L(0.04)), (hx + L(0.022), hy - L(0.17))], WOOD, L(0.016))
        f.poly([(hx - L(0.02), hy - L(0.205)), (hx + L(0.082), hy - L(0.19)), (hx + L(0.078), hy - L(0.135)),
                (hx - L(0.024), hy - L(0.15))], STEEL)
    elif prop == "axt":
        f.line([(hx, hy + L(0.055)), (hx - L(0.035), hy - L(0.225))], WOOD, L(0.018))
        f.poly([(hx - L(0.040), hy - L(0.232)), (hx + L(0.048), hy - L(0.242)), (hx + L(0.058), hy - L(0.150)),
                (hx - L(0.028), hy - L(0.152))], STEEL)
    elif prop == "schaufel":
        f.line([(hx, hy), (hx + L(0.105), GY - L(0.04))], WOOD, L(0.015))
        f.poly([(hx + L(0.085), GY - L(0.085)), (hx + L(0.152), GY - L(0.068)), (hx + L(0.158), GY - L(0.004)),
                (hx + L(0.094), GY)], STEEL)
    elif prop == "laterne":
        lx, ly = hx + L(0.045), hy + L(0.115)
        # yumşaq işıq haləsi (radial)
        f.glow(lx, ly, L(0.230), col=(255, 168, 66), a_max=52, power=2.4)
        f.glow(lx, ly, L(0.105), col=(255, 190, 90), a_max=120, power=2.0)
        f.line([(hx, hy), (lx, ly - L(0.055))], SIL, L(0.007))
        f.rrect(lx - L(0.034), ly - L(0.055), lx + L(0.034), ly + L(0.050), L(0.008), (48, 32, 16, 255))
        f.rect(lx - L(0.024), ly - L(0.040), lx + L(0.024), ly + L(0.038), LANTERN)
        f.ell(lx, ly - L(0.004), L(0.016), L(0.020), LANTERN_HI)
        f.line([(lx - L(0.034), ly - L(0.055)), (lx + L(0.034), ly - L(0.055))], SIL, L(0.012))
        f.line([(lx - L(0.034), ly + L(0.050)), (lx + L(0.034), ly + L(0.050))], SIL, L(0.012))
    elif prop == "strick":
        rx, ry = L(0.048), L(0.068)
        cx0, cy0 = hx + L(0.048), hy + L(0.115)
        f.ell(cx0, cy0, rx, ry, None, outline=ROPE, ow=L(0.014))
        f.line([(hx + L(0.012), hy + L(0.02)), (cx0 - rx * 0.8, cy0 - ry * 0.6)], ROPE, L(0.012))
        f.line([(cx0 + rx * 0.2, cy0 + ry), (cx0 + rx * 0.5, cy0 + ry * 1.9)], ROPE, L(0.011))
    elif prop == "buch":
        f.poly([(hx + L(0.000), hy + L(0.018)), (hx + L(0.092), hy + L(0.024)), (hx + L(0.104), hy + L(0.135)),
                (hx + L(0.010), hy + L(0.128))], (42, 30, 22, 255))
        f.line([(hx + L(0.092), hy + L(0.024)), (hx + L(0.104), hy + L(0.135))], CREAM_DIM, L(0.008))
        f.line([(hx + L(0.003), hy + L(0.03)), (hx + L(0.012), hy + L(0.128))], ACC, L(0.008))
    elif prop == "korb":
        f.line([(hx, hy), (hx + L(0.015), hy + L(0.055))], WOOD, L(0.012))
        f.ell(hx + L(0.060), hy + L(0.065), L(0.052), L(0.034), None, outline=(36, 28, 20, 255), ow=L(0.011))
        f.poly([(hx + L(0.004), hy + L(0.055)), (hx + L(0.118), hy + L(0.060)), (hx + L(0.100), hy + L(0.175)),
                (hx + L(0.020), hy + L(0.170))], (36, 28, 20, 255))
        for k in range(3):
            f.line([(hx + L(0.010 + k * 0.034), hy + L(0.065)), (hx + L(0.026 + k * 0.030), hy + L(0.170))],
                   (72, 56, 38, 255), L(0.006))
    elif prop == "becken":
        bx, by = hx + L(0.058), hy + L(0.075)
        f.ell(bx, by, L(0.060), L(0.020), STEEL)
        f.ell(bx, by - L(0.004), L(0.046), L(0.012), (10, 13, 20, 255))
        f.line([(hx, hy), (bx - L(0.050), by - L(0.004))], STEEL, L(0.012))
        f.poly([(bx + L(0.048), by - L(0.012)), (bx + L(0.085), by - L(0.030)), (bx + L(0.088), by + L(0.004)),
                (bx + L(0.050), by + L(0.010))], STEEL)
    elif prop == "beutel":
        bx, by = hx + L(0.045), hy + L(0.105)
        f.ell(bx, by, L(0.046), L(0.060), (34, 27, 20, 255))
        f.line([(hx, hy), (bx - L(0.014), by - L(0.055))], ROPE, L(0.010))
        f.line([(bx - L(0.030), by - L(0.046)), (bx + L(0.030), by - L(0.050))], ROPE, L(0.012))


# ----------------------------------------------------------------------------
# main figure
# ----------------------------------------------------------------------------
def draw_cast(spec: dict, ss: int = 2) -> Image.Image:
    H = float(spec.get("height", 820))
    L = lambda v: v * H  # noqa: E731
    f = Pen(ss)
    cx, gy = CX, GY
    bend = spec.get("bend", 0.0) * H / 820.0
    frame = spec.get("frame", 1.0)
    female = spec.get("female", False)
    coat = spec.get("coat", "knee")
    apron = spec.get("apron", 0)
    cloak = spec.get("cloak", False)
    prop = spec.get("prop")
    accent = spec.get("accent", False)
    sash = spec.get("sash", False)
    belt = spec.get("belt", not female or bool(spec.get("belt", False)))
    collar = spec.get("collar")
    chain = spec.get("chain", False)
    beard = spec.get("beard", 0)
    hair = spec.get("hair", "short")
    hat = spec.get("hat")
    hat2 = spec.get("hat2")          # optional second hat layer / veil under hat

    y_sh = gy - L(0.800)
    y_wa = gy - L(0.580)
    y_hi = gy - L(0.500)
    sw = L(0.102) * frame * (0.93 if female else 1.0)
    ww = L(0.080) * frame * (1 + (0.10 if female else 0.0)) * (1 + 0.45 * (spec.get("belly", 1.0) - 1))
    hw = L(0.090) * frame * (1.06 if female else 1.0) * (1 + 0.25 * (spec.get("belly", 1.0) - 1))
    hem_frac = {"short": 0.52, "knee": 0.365, "long": 0.285, "gown": 0.035, "dress": 0.02}[coat]
    hem_y = gy - L(hem_frac)
    if coat == "dress":
        hemw = L(0.165) * frame
    elif coat == "gown":
        hemw = hw + L(0.060)
    else:
        hemw = hw + L(0.040)

    hscale = spec.get("head", 1.0)
    rx = L(0.056) * hscale * (0.94 if female else 1.0)
    ry = L(0.070) * hscale
    hx = cx + bend + L(0.008)
    hy = gy - H + ry

    # ---------------- arxa qat: cloak, uzaq əl, ayaqlar, saç/sərt örtük
    if cloak:
        f.poly([(cx + bend - sw * 0.95, y_sh + 0.02 * H), (cx + bend - sw * 1.45, y_sh + 0.22 * H),
                (cx - hw * 1.35, hem_y + 0.05 * H), (cx - hw * 1.15, hem_y - 0.015 * H), (cx - hw * 0.30, hem_y + 0.02 * H),
                (cx + bend - sw * 0.40, y_sh + 0.12 * H)], (10, 12, 20, 255))
    # uzaq əl (arxada, solda)
    sh_f = (cx + bend - sw * 0.86, y_sh + 0.050 * H)
    el_f = (cx + bend - sw * 1.00 - L(0.008), y_sh + 0.205 * H)
    hd_f = (cx + bend - sw * 0.80, y_sh + 0.325 * H)
    f.limb(sh_f, el_f, L(0.046) * frame, SIL_FAR)
    f.limb(el_f, hd_f, L(0.040) * frame, SIL_FAR)
    f.ell(hd_f[0], hd_f[1], L(0.026), L(0.030), SIL_FAR)

    # ayaqlar
    for back, xoff in ((True, -0.040), (False, 0.044)):
        fill = SIL_FAR if back else SIL
        ax = cx + L(xoff) * frame
        kx = ax + (L(-0.010) if back else L(0.006))
        ank_x = ax + (L(-0.012) if back else L(0.008))
        f.limb((ax, y_hi + L(0.02)), (kx, gy - L(0.265)), L(0.082) * frame, fill)
        f.limb((kx, gy - L(0.265)), (ank_x, gy - L(0.050)), L(0.060) * frame, fill)
        # çəkmə
        f.poly([(ank_x - L(0.030), gy - L(0.062)), (ank_x + L(0.030), gy - L(0.062)),
                (ank_x + L(0.088), gy - L(0.016)), (ank_x + L(0.092), gy), (ank_x - L(0.034), gy)], fill)
        f.ell(ank_x + L(0.085), gy - L(0.016), L(0.012), L(0.016), fill)

    # saç / örtük arxası (başdan əvvəl)
    if hair == "long":
        f.poly([(hx - rx * 1.05, hy - ry * 0.55), (hx - rx * 0.3, hy - ry * 1.12), (hx + rx * 0.65, hy - ry * 0.92),
                (hx + rx * 0.90, hy - ry * 0.35), (hx - rx * 0.05, hy - ry * 0.45), (hx - rx * 0.30, hy + ry * 0.7),
                (hx - rx * 0.45, hy + ry * 2.0), (hx - rx * 1.55, hy + ry * 2.15), (hx - rx * 1.80, hy + ry * 0.8),
                (hx - rx * 1.45, hy - ry * 0.1)], HAIR)
    elif hair == "bun":
        f.ell(hx - rx * 1.08, hy - ry * 0.05, rx * 0.52, rx * 0.46, HAIR)
        f.ell(hx - rx * 0.12, hy - ry * 0.24, rx * 1.06, ry * 0.90, HAIR)
    elif hair == "short":
        f.ell(hx - rx * 0.14, hy - ry * 0.22, rx * 1.05, ry * 0.92, HAIR)
    elif hair == "wild":
        f.ell(hx - rx * 0.35, hy - ry * 0.30, rx * 1.22, ry * 1.00, HAIR)
        f.ell(hx - rx * 1.05, hy + ry * 0.30, rx * 0.55, ry * 0.62, HAIR)

    if hat == "hood":
        f.poly([(hx - rx * 0.70, hy + ry * 1.35), (hx - rx * 1.72, hy + ry * 0.15), (hx - rx * 1.40, hy - ry * 1.45),
                (hx - rx * 0.25, hy - ry * 2.15), (hx + rx * 0.90, hy - ry * 1.72), (hx + rx * 1.32, hy - ry * 0.68),
                (hx + rx * 0.88, hy - ry * 0.62), (hx + rx * 0.52, hy - ry * 1.42), (hx - rx * 0.50, hy - ry * 1.18),
                (hx - rx * 0.66, hy - ry * 0.05), (hx + rx * 0.25, hy + ry * 0.55), (hx + rx * 0.52, hy + ry * 1.28)], (11, 13, 21, 255))
    elif hat == "veil" or hat2 == "veil":
        f.poly([(hx - rx * 0.95, hy - ry * 0.45), (hx - rx * 0.10, hy - ry * 1.20), (hx + rx * 0.88, hy - ry * 0.82),
                (hx + rx * 0.95, hy - ry * 0.38), (hx - rx * 0.25, hy - ry * 0.58), (hx - rx * 0.55, hy + ry * 0.5),
                (hx - rx * 0.70, hy + ry * 2.0), (hx - rx * 1.70, hy + ry * 2.25), (hx - rx * 1.85, hy + ry * 0.55),
                (hx - rx * 1.45, hy - ry * 0.15)], (14, 16, 25, 255))

    # baş
    f.ell(hx, hy, rx, ry, SIL)
    if not female:
        nose_k = 1.0
    else:
        nose_k = 0.82
    f.poly([(hx + rx * 0.72, hy - ry * 0.18), (hx + rx * (0.72 + 0.64 * nose_k), hy + ry * 0.20),
            (hx + rx * 0.74, hy + ry * 0.40)], SIL)
    if beard:
        bl = 0.50 + 0.62 * beard
        f.poly([(hx + rx * 0.58, hy + ry * 0.14), (hx + rx * 1.06, hy + ry * 0.40), (hx + rx * 0.96, hy + ry * (0.86 + 0.22 * bl)),
                (hx + rx * 0.66, hy + ry * (1.02 + bl)), (hx + rx * 0.44, hy + ry * (0.88 + 0.22 * bl)),
                (hx + rx * 0.10, hy + ry * 0.95), (hx + rx * 0.04, hy + ry * 0.50)], SIL)
    # boyun
    f.poly([(hx - rx * 0.50, hy + ry * 0.68), (hx + rx * 0.42, hy + ry * 0.78),
            (cx + bend + sw * 0.20, y_sh + 0.005 * H), (cx + bend - sw * 0.26, y_sh + 0.005 * H)], SIL)

    # ---------------- geyim
    upper_l = (cx + bend - sw * 0.92, y_sh - 0.010 * H)
    upper_l2 = (cx + bend - sw, y_sh + 0.036 * H)
    waist_l = (cx + bend * 0.65 - ww * 1.02, y_wa)
    hip_l = (cx - hw * 1.02, y_hi + 0.015 * H)

    if coat == "dress":
        # bodice + skirt
        f.poly([upper_l, upper_l2, waist_l, (cx - ww * 0.95, y_wa + 0.045 * H),
                (cx - hemw * 1.02, hem_y - 0.022 * H), (cx - hemw * 0.55, hem_y + 0.004 * H),
                (cx - hemw * 0.1, hem_y - 0.010 * H), (cx + hemw * 0.40, hem_y + 0.006 * H),
                (cx + hemw * 0.80, hem_y - 0.008 * H), (cx + hemw * 1.00, hem_y - 0.026 * H),
                (cx + ww * 1.25 + 0.01 * H, y_wa + 0.05 * H),
                (cx + bend * 0.65 + ww * 1.04, y_wa), (cx + bend + sw, y_sh + 0.048 * H),
                (cx + bend + sw * 0.72, y_sh - 0.010 * H), (cx + bend + 0.035 * H, y_sh - 0.020 * H),
                (cx + bend - 0.035 * H, y_sh - 0.020 * H)], SIL2)
    else:
        f.poly([upper_l, upper_l2, waist_l, hip_l,
                (cx - hemw * 1.07, hem_y - 0.006 * H), (cx - hemw * 0.55, hem_y + 0.014 * H),
                (cx - hemw * 0.08, hem_y - 0.002 * H), (cx + hemw * 0.42, hem_y + 0.016 * H),
                (cx + hemw * 0.82, hem_y + 0.002 * H), (cx + hemw, hem_y - 0.014 * H),
                (cx + hw * 1.36, y_hi + 0.030 * H), (cx + bend * 0.65 + ww * 1.05, y_wa),
                (cx + bend + sw, y_sh + 0.050 * H), (cx + bend + sw * 0.72, y_sh - 0.010 * H),
                (cx + bend + 0.035 * H, y_sh - 0.020 * H), (cx + bend - 0.035 * H, y_sh - 0.020 * H)], SIL2)

    # önlük (apron 0.3..1.0 → uzunluq)
    if apron:
        ay = y_wa + L(0.01)
        bh = y_wa + (hem_y + L(0.02) - y_wa) * min(1.0, apron + 0.35)
        f.poly([(cx - L(0.012), ay), (cx + hw * 1.05, ay), (cx + hw * 1.30 + L(0.012), bh),
                (cx + hw * 0.55, bh + L(0.012)), (cx - L(0.018), bh - L(0.004))], APRON)

    # xaç / yaxa
    if collar == "tabs":
        f.poly([(cx + bend + L(0.004), y_sh - 0.012 * H), (cx + bend + L(0.060), y_sh - 0.004 * H),
                (cx + bend + L(0.050), y_sh + 0.030 * H), (cx + bend + L(0.004), y_sh + 0.016 * H)], CREAM_DIM)
        f.poly([(cx + bend - L(0.014), y_sh - 0.014 * H), (cx + bend + L(0.004), y_sh - 0.012 * H),
                (cx + bend + L(0.004), y_sh + 0.018 * H), (cx + bend - L(0.016), y_sh + 0.010 * H)], CREAM_DIM)
    elif collar == "fur":
        f.poly([(cx + bend - sw * 1.02, y_sh + 0.055 * H), (cx + bend - sw * 0.78, y_sh - 0.030 * H),
                (cx + bend + L(0.02), y_sh - 0.040 * H), (cx + bend + sw * 0.86, y_sh - 0.010 * H),
                (cx + bend + sw * 1.06, y_sh + 0.060 * H), (cx + bend + L(0.045), y_sh + 0.105 * H),
                (cx + bend - sw * 0.90, y_sh + 0.105 * H)], (40, 36, 34, 255))
        f.line([(cx + bend - sw * 0.92, y_sh + 0.096 * H), (cx + bend + L(0.03), y_sh + 0.092 * H),
                (cx + bend + sw * 0.98, y_sh + 0.050 * H)], ACC2, L(0.010))

    # kəmər
    if belt:
        by = y_wa - L(0.004)
        f.poly([(cx + bend * 0.5 - ww * 1.04, by - L(0.018)), (cx + bend * 0.5 + ww * 1.10, by - L(0.014)),
                (cx + bend * 0.5 + ww * 1.10, by + L(0.018)), (cx + bend * 0.5 - ww * 1.04, by + L(0.015))], ACC)
        f.rect(cx + bend * 0.5 + ww * 0.50, by - L(0.022), cx + bend * 0.5 + ww * 0.78, by + L(0.022), ACC2)
    # çarpaz kəmər (sash)
    if sash:
        f.poly([(cx + bend + sw * 0.45, y_sh + 0.01 * H), (cx + bend + sw * 0.88, y_sh + 0.075 * H),
                (cx - ww * 1.06, y_wa + 0.035 * H), (cx - ww * 1.02, y_wa - 0.030 * H)], ACC)
    # boyun zənciri (vəzifə)
    if chain:
        n = 9
        px0, py0 = cx + bend - sw * 0.50, y_sh + 0.020 * H
        px1, py1 = cx + bend + sw * 0.62, y_sh + 0.030 * H
        midy = y_sh + 0.155 * H
        for k in range(n + 1):
            t = k / n
            xx = px0 + (px1 - px0) * t - 0.030 * H * math.sin(math.pi * t)
            yy = (1 - t) ** 2 * (py0 - 0.0) + 2 * (1 - t) * t * midy + t * t * py1
            f.ell(xx, yy, L(0.011), L(0.011), ACC2)
        f.ell(cx + bend - sw * 0.10, y_sh + 0.165 * H, L(0.030), L(0.032), ACC2)
        f.ell(cx + bend - sw * 0.10, y_sh + 0.165 * H, L(0.018), L(0.020), (60, 42, 20, 255))

    # ---------------- başlıq / saç ön hissəsi
    if hat == "wide":
        f.poly([(hx - rx * 0.92, hy - ry * 0.42), (hx - rx * 0.74, hy - ry * 1.52), (hx - rx * 0.10, hy - ry * 1.82),
                (hx + rx * 0.52, hy - ry * 1.64), (hx + rx * 0.84, hy - ry * 0.46)], (10, 12, 20, 255))
        f.poly([(hx - rx * 2.05, hy - ry * 0.30), (hx - rx * 1.2, hy - ry * 0.55), (hx + rx * 1.15, hy - ry * 0.63),
                (hx + rx * 2.02, hy - ry * 0.36), (hx + rx * 1.92, hy - ry * 0.20), (hx + rx * 1.1, hy - ry * 0.42),
                (hx - rx * 1.1, hy - ry * 0.34), (hx - rx * 1.95, hy - ry * 0.14)], (10, 12, 20, 255))
    elif hat == "cap":
        f.poly([(hx - rx * 1.14, hy - ry * 0.34), (hx - rx * 1.02, hy - ry * 1.15), (hx - rx * 0.22, hy - ry * 1.56),
                (hx + rx * 0.78, hy - ry * 1.36), (hx + rx * 1.28, hy - ry * 0.48), (hx + rx * 0.62, hy - ry * 0.56),
                (hx - rx * 0.52, hy - ry * 0.64)], (10, 12, 20, 255))
    elif hat == "straw":
        f.poly([(hx - rx * 0.85, hy - ry * 0.52), (hx - rx * 0.40, hy - ry * 1.28), (hx + rx * 0.35, hy - ry * 1.32),
                (hx + rx * 0.80, hy - ry * 0.52)], (16, 16, 22, 255))
        f.poly([(hx - rx * 1.85, hy - ry * 0.44), (hx - rx * 1.0, hy - ry * 0.60), (hx + rx * 1.0, hy - ry * 0.68),
                (hx + rx * 1.88, hy - ry * 0.46), (hx + rx * 1.78, hy - ry * 0.30), (hx + rx * 1.0, hy - ry * 0.47),
                (hx - rx * 1.0, hy - ry * 0.40), (hx - rx * 1.78, hy - ry * 0.28)], (16, 16, 22, 255))
        f.line([(hx - rx * 0.85, hy - ry * 0.56), (hx + rx * 0.82, hy - ry * 0.60)], ACC, L(0.008))
    elif hat == "hood":
        # alın xətti (hood-un ön kənarı)
        f.poly([(hx - rx * 0.95, hy - ry * 0.92), (hx - rx * 0.10, hy - ry * 1.42), (hx + rx * 0.70, hy - ry * 1.22),
                (hx + rx * 0.94, hy - ry * 0.66), (hx + rx * 0.55, hy - ry * 0.60), (hx - rx * 0.10, hy - ry * 1.12),
                (hx - rx * 0.72, hy - ry * 0.72)], (11, 13, 21, 255))
    elif hat == "veil":
        f.poly([(hx - rx * 0.92, hy - ry * 0.42), (hx - rx * 0.10, hy - ry * 1.20), (hx + rx * 0.88, hy - ry * 0.80),
                (hx + rx * 0.95, hy - ry * 0.38), (hx - rx * 0.25, hy - ry * 0.58), (hx - rx * 0.80, hy - ry * 0.32)], (14, 16, 25, 255))
    elif hat == "zylinder":
        f.poly([(hx - rx * 0.82, hy - ry * 0.66), (hx - rx * 0.86, hy - ry * 2.35), (hx + rx * 0.72, hy - ry * 2.38),
                (hx + rx * 0.80, hy - ry * 0.68)], (10, 12, 20, 255))
        f.poly([(hx - rx * 1.65, hy - ry * 0.62), (hx + rx * 1.62, hy - ry * 0.72), (hx + rx * 1.60, hy - ry * 0.56),
                (hx - rx * 1.64, hy - ry * 0.48)], (10, 12, 20, 255))
        f.line([(hx - rx * 0.84, hy - ry * 0.84), (hx + rx * 0.79, hy - ry * 0.86)], ACC, L(0.014))
    elif hat == "barrette":
        f.poly([(hx - rx * 1.30, hy - ry * 0.36), (hx - rx * 1.18, hy - ry * 1.22), (hx - rx * 0.2, hy - ry * 1.62),
                (hx + rx * 0.90, hy - ry * 1.42), (hx + rx * 1.50, hy - ry * 0.52), (hx + rx * 0.7, hy - ry * 0.58),
                (hx - rx * 0.6, hy - ry * 0.66)], (10, 12, 20, 255))
        f.poly([(hx - rx * 1.36, hy - ry * 0.30), (hx + rx * 1.54, hy - ry * 0.48), (hx + rx * 1.46, hy - ry * 0.74),
                (hx - rx * 1.34, hy - ry * 0.52)], (44, 36, 28, 255))
        f.line([(hx - rx * 1.34, hy - ry * 0.50), (hx + rx * 1.50, hy - ry * 0.70)], ACC2, L(0.010))
    elif hat == "feather":
        f.poly([(hx - rx * 1.10, hy - ry * 0.30), (hx - rx * 0.95, hy - ry * 1.10), (hx - rx * 0.10, hy - ry * 1.48),
                (hx + rx * 0.80, hy - ry * 1.26), (hx + rx * 1.15, hy - ry * 0.50), (hx - rx * 0.30, hy - ry * 0.60)], (10, 12, 20, 255))
        f.poly([(hx - rx * 0.80, hy - ry * 1.15), (hx - rx * 2.10, hy - ry * 2.30), (hx - rx * 1.45, hy - ry * 2.35),
                (hx - rx * 0.45, hy - ry * 1.35)], ACC)
        f.line([(hx - rx * 0.62, hy - ry * 1.25), (hx - rx * 1.70, hy - ry * 2.22)], (36, 28, 18, 255), L(0.006))
    elif hat is None and hair == "short":
        # saç xətti üçün kiçik ön kəsim (alın)
        f.poly([(hx - rx * 0.98, hy - ry * 0.30), (hx - rx * 0.50, hy - ry * 0.98), (hx + rx * 0.42, hy - ry * 1.06),
                (hx + rx * 0.86, hy - ry * 0.68), (hx + rx * 0.55, hy - ry * 0.62), (hx - rx * 0.20, hy - ry * 0.82),
                (hx - rx * 0.62, hy - ry * 0.36)], HAIR)

    # ---------------- yaxın əl + əşya
    sh_n = (cx + bend + sw * 0.86, y_sh + 0.048 * H)
    vertical = prop in ("hellebarde", "stab", "mistgabel", "besen", "stange")
    if vertical:
        hand = (cx + L(0.100) * frame, y_sh + 0.265 * H)
        elbow = (sh_n[0] + L(0.045) * frame, sh_n[1] + L(0.145))
    elif prop in ("schwert", "beil", "hammer", "axt", "schaufel"):
        hand = (cx + L(0.118) * frame, y_sh + 0.272 * H)
        elbow = (sh_n[0] + L(0.052) * frame, sh_n[1] + L(0.150))
    elif prop in ("strick", "laterne", "buch", "korb", "becken", "beutel"):
        hand = (cx + L(0.100) * frame, y_sh + 0.280 * H)
        elbow = (sh_n[0] + L(0.042) * frame, sh_n[1] + L(0.152))
    else:
        hand = (cx + L(0.055) * frame, y_sh + 0.305 * H)
        elbow = (sh_n[0] + L(0.034) * frame, sh_n[1] + L(0.152))
    if prop in ("hellebarde", "stab", "mistgabel", "besen", "stange"):
        _shaft_prop(f, prop, hand[0], H, L)
    f.limb(sh_n, elbow, L(0.052) * frame, SIL)
    f.limb(elbow, hand, L(0.044) * frame, SIL)
    f.ell(hand[0], hand[1], L(0.029), L(0.032), SIL)
    if prop and not vertical:
        _hand_prop(f, prop, hand, H, L)

    # ---------------- kiçiltmə + rim
    im = f.im
    if ss != 1:
        im = im.resize((CW, CH), Image.LANCZOS)
    if spec.get("rim", True):
        im = add_rim(im, axis=cx + bend)
    return im


# ----------------------------------------------------------------------------
# CAST SPECS — bir dəfə təyin olunur, bütün epizodlarda dəyişməz
# ----------------------------------------------------------------------------
def C(cid, de, az, role, **kw):
    d = dict(id=cid, name_de=de, name_az=az, role=role)
    d.update(kw)
    return d


CAST_SPECS = [
    C("henker", "Henker / Scharfrichter", "Cəllad (Scharfrichter)", "Hauptfigur · 40–50 yaş",
      height=845, frame=1.07, belly=1.08, coat="long", hat="wide", beard=1.1, prop="schwert", belt=True),
    C("henker_beil", "Henker mit Richtbeil", "Cəllad əlində cəza baltası (Richtbeil)", "Hauptfigur · edam səhnəsi",
      height=845, frame=1.07, belly=1.08, coat="long", hat="wide", beard=1.1, prop="beil", belt=True),
    C("henker_vater", "Alter Henker (Vater)", "Qoca cəllad (ata)", "Ata · 60–70 yaş",
      height=800, bend=15, frame=0.98, coat="long", hat="wide", beard=2.4, hair="short", belt=True),
    C("henker_junge", "Henkerssohn (14)", "Cəlladın oğlu (14 yaş)", "Oğul / şagird",
      height=600, frame=0.88, coat="knee", hair="short", hat=None, belt=True),
    C("henker_frau", "Henkersfrau", "Cəlladın arvadı", "Ana · 35–45 yaş",
      female=True, height=780, frame=0.95, coat="dress", hat="veil", apron=0.5, prop="korb", belt=False),
    C("henker_tochter", "Henkerstochter (16)", "Cəlladın qızı (16 yaş)", "Qız / gəlin",
      female=True, height=730, frame=0.93, coat="dress", hat="veil", belt=False),
    C("henker_gehilfe", "Henkersknecht", "Cəllad köməkçisi (Henkersknecht)", "Köməkçi · 20–30 yaş",
      height=820, frame=0.97, coat="knee", hat="cap", hair="short", beard=0.5, prop="strick", belt=True),
    C("gefangener", "Gefangener (Delinquent)", "Məhbus (Delinquent)", "Hökm olunmuş adam",
      height=820, frame=0.95, coat="short", hair="wild", beard=0.9, hat=None, belt=False),
    C("buettel", "Büttel (Gerichtsdiener)", "Məhkəmə nökəri (Büttel)", "İcraçı / keşikçi",
      height=830, frame=1.0, coat="knee", hat="cap", beard=0.6, sash=True, prop="hellebarde"),
    C("schultheiss", "Schultheiß / Amtmann", "Schultheiß — şəhər/kənd rəisi", "Hakim / rəis",
      height=840, frame=1.05, belly=1.13, coat="gown", hat="barrette", collar="fur", chain=True, beard=1.2, prop="buch", belt=False),
    C("pfarrer", "Pfarrer", "Keşiş (Pfarrer)", "Ruhani",
      height=840, frame=0.96, coat="gown", hair="bald", collar="tabs", hat=None, belt=False),
    C("bauer", "Bauer", "Kəndli", "Sakin",
      height=830, frame=1.06, belly=1.10, coat="knee", hat="straw", beard=0.8, prop="mistgabel", belt=True),
    C("baeuerin", "Bäuerin", "Kəndli qadın", "Sakin",
      female=True, height=770, frame=0.98, coat="dress", hat="veil", apron=0.7, prop="korb", belt=False),
    C("kind", "Dorfkind (8)", "Kənd uşağı (8 yaş)", "Uşaq",
      height=470, frame=0.9, coat="knee", hair="short", hat=None, belt=True),
    C("bader", "Bader", "Bader — bərbər-cərrah", "Rəqib / həkim",
      height=820, frame=1.0, coat="knee", apron=0.7, hat="cap", beard=0.6, prop="becken"),
    C("koehler", "Köhler", "Köhler — kömürçü", "Növbəti peşə",
      height=830, bend=4, frame=1.05, coat="knee", apron=0.95, hat="cap", beard=1.5, prop="axt"),
    C("salzsieder", "Salzsieder", "Salzsieder — duzçu", "Növbəti peşə",
      height=820, frame=1.02, coat="short", apron=0.9, hat="cap", beard=0.6, prop="schaufel"),
    C("gerber", "Gerber", "Gerber — dəri aşılayan", "Növbəti peşə",
      height=825, frame=1.05, coat="knee", apron=0.95, hat="cap", beard=0.8, belt=False),
    C("gaukler", "Gaukler", "Gaukler — küçə oyunçusu", "Növbəti peşə",
      height=800, frame=0.92, coat="short", hat="feather", hair="long", prop="beutel", sash=True, belt=True),
    C("kesselflicker", "Kesselflicker", "Kesselflicker — qazan lehimçisi", "Növbəti peşə",
      height=800, frame=0.96, coat="long", hat="cap", beard=1.2, prop="hammer", apron=0.5),
    C("nachtwaechter", "Nachtwächter", "Nachtwächter — gecə keşikçisi", "Növbəti peşə",
      height=830, frame=1.02, coat="long", cloak=True, hat="wide", beard=1.6, prop="laterne"),
    C("kupferschmied", "Kupferschmied", "Kupferschmied — misgər", "Növbəti peşə",
      height=830, frame=1.0, coat="knee", apron=0.7, hat="cap", beard=0.8, prop="hammer"),
    C("schornsteinfeger", "Schornsteinfeger", "Schornsteinfeger — baca təmizləyən", "Növbəti peşə",
      height=810, frame=0.94, coat="knee", hat="zylinder", beard=0.4, prop="besen"),
    C("floesser", "Flößer", "Flößer — ağac axıdan (salçı)", "Növbəti peşə",
      height=830, frame=1.0, coat="short", hat="cap", beard=0.8, prop="stange"),
    C("abdecker_junge", "Abdeckerjunge (12)", "Abdecker oğlanı (12 yaş)", "Abdecker epizodu",
      height=560, frame=0.88, coat="knee", hat="cap", hair="short", belt=True),
    C("abdecker_alt", "Alter Abdecker", "Qoca Abdecker (qayğıkeş)", "Abdecker epizodu",
      height=790, bend=15, frame=1.0, coat="long", hat="wide", beard=2.2, prop="laterne"),
]


def _abdecker_sprite() -> Image.Image:
    """Anim lab-ın kanonik Abdecker kuklası (640×700), şəffaf PNG kimi."""
    import anim_lab as A
    sp = A.draw_puppet(0.125, 0.0)
    return sp


def build_cast(out_dir: str | Path | None = None, only: list[str] | None = None) -> list[dict]:
    out = Path(out_dir) if out_dir else CAST_DIR
    out.mkdir(parents=True, exist_ok=True)
    items = []
    for spec in CAST_SPECS:
        if only and spec["id"] not in only:
            continue
        im = draw_cast(spec)
        alpha = np.asarray(im)[..., 3]
        ys, xs = np.where(alpha > 24)
        bbox = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if len(xs) else [0, 0, 0, 0]
        path = out / f"{spec['id']}.png"
        im.save(path, optimize=True)
        items.append({
            "id": spec["id"], "name_de": spec["name_de"], "name_az": spec["name_az"], "role": spec["role"],
            "file": f"cast/{spec['id']}.png", "width": CW, "height": CH,
            "anchor": [int(round(CX)), int(round(GY))], "figure_height": spec.get("height", 820),
            "bbox": bbox, "facing": "right", "flip_allowed": True,
            "props": spec.get("prop"), "age_group": ("kind" if spec.get("height", 820) < 620 else "erwachsen"),
        })
        print(f"cast {spec['id']:20s} {path.stat().st_size // 1024:4d} KB  bbox={bbox}", flush=True)
    # kanonik Abdecker (anim_lab)
    if not only or "abdecker" in only:
        sp = _abdecker_sprite()
        path = out / "abdecker.png"
        sp.save(path, optimize=True)
        items.append({
            "id": "abdecker", "name_de": "Abdecker (Schinder)", "name_az": "Abdecker — leşdatan (Schinder)",
            "role": "Hauptfigur Abdecker-Episode (kanonik kukla, anim_lab)",
            "file": "cast/abdecker.png", "width": sp.width, "height": sp.height,
            "anchor": [300, 646], "figure_height": 590, "bbox": [0, 0, sp.width, sp.height],
            "facing": "right", "flip_allowed": True, "props": "laterne", "age_group": "erwachsen",
        })
        print(f"cast {'abdecker':20s} {path.stat().st_size // 1024:4d} KB (anim_lab.draw_puppet)", flush=True)
    return items


def contact_sheet(items: list[dict], out_path: Path, cols: int = 7, cell_w: int = 292, cell_h: int = 400, ss: int = 1) -> None:
    from PIL import ImageFont
    rows = (len(items) + cols - 1) // cols
    pad = 12
    lab = 44
    sheet = Image.new("RGB", (cols * cell_w + (cols + 1) * pad, rows * (cell_h + lab) + (rows + 1) * pad), (11, 13, 18))
    d = ImageDraw.Draw(sheet)
    try:
        f1 = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16)
        f2 = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 12)
    except Exception:
        f1 = f2 = ImageFont.load_default()
    for i, it in enumerate(items):
        r, c = divmod(i, cols)
        x0 = pad + c * (cell_w + pad)
        y0 = pad + r * (cell_h + lab + pad)
        # cell bg (tünd gradient + zəif işıq)
        for yy in range(cell_h):
            t = yy / cell_h
            col = (int(22 + 10 * t), int(26 + 10 * t), int(36 + 8 * t))
            d.line([(x0, y0 + yy), (x0 + cell_w, y0 + yy)], fill=col)
        im = Image.open(OUT / it["file"]).convert("RGBA")
        sc = min((cell_w - 20) / im.width, (cell_h - 16) / im.height)
        im2 = im.resize((int(im.width * sc), int(im.height * sc)), Image.LANCZOS)
        sheet.paste(im2, (x0 + (cell_w - im2.width) // 2, y0 + cell_h - im2.height - 4), im2)
        d.text((x0 + 2, y0 + cell_h + 4), it["id"], font=f1, fill=(240, 233, 216))
        d.text((x0 + 2, y0 + cell_h + 24), it["name_de"][:34], font=f2, fill=(245, 165, 36))
    sheet.save(out_path, quality=88)


def _cli():
    import argparse
    import berufe_bg
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None, help="comma separated cast ids")
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--registry", action="store_true")
    a = ap.parse_args()
    if a.sheet:
        items = [dict(id=s["id"], name_de=s["name_de"], name_az=s["name_az"], file=f"cast/{s['id']}.png") for s in CAST_SPECS]
        items.append(dict(id="abdecker", name_de="Abdecker (Schinder)", name_az="Abdecker", file="cast/abdecker.png"))
        contact_sheet(items, Path("/tmp/opencode/cast_sheet.jpg"))
        print("sheet ok")
        return
    only = a.only.split(",") if a.only else None
    cast = build_cast(only=only)
    if a.registry:
        bg_items = json.loads((OUT / "bg_items.json").read_text()) if (OUT / "bg_items.json").exists() else berufe_bg.build_backgrounds()
        all_cast = [dict(id=s["id"], name_de=s["name_de"], name_az=s["name_az"], role=s["role"], file=f"cast/{s['id']}.png")
                    for s in CAST_SPECS]
        reg = {
            "version": 1, "locked": True, "updated": "2026-12-28",
            "palette": {"bg": "#0B0D12", "amber": "#F5A524", "ice": "#7DD3FC", "paper": "#F0E9D8"},
            "cast_canvas": [CW, CH], "cast_anchor": [int(CX), int(GY)], "facing": "right",
            "discipline": "Kilidli kitabxana: faylları dəyişmək olmaz; yeni personaj/fon yalnız əlavə olunur (yeni id).",
            "cast": cast, "backgrounds": bg_items,
        }
        (OUT / "registry.json").write_text(json.dumps(reg, ensure_ascii=False, indent=2))
        (OUT / "bg_items.json").write_text(json.dumps(bg_items, ensure_ascii=False, indent=2))
        print("registry ok", len(cast), "cast,", len(bg_items), "bg")


if __name__ == "__main__":
    _cli()
