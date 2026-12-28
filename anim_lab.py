#!/usr/bin/env python3
"""VB 001 — "Dein Leben als Abdecker" — ~62 s paper-cut animasiya (Verlorene Berufe).

4 səhnə + başlıq/end card:
  A (0–3.4)       kinetik kağız başlıq · B (3.95–27) gecə kəndi (paralaks, gəzən Abdecker)
  C (27.6–46.4)   Wasen: kənddən kənarda daxma, qazan, tonqal, qarğalar
  D (47.0–56.2)   Galgenberg: dar ağacı, yellənən kəndir, qarğalar
  E (56.8–son)    end card
Sırf kod (PIL + numpy + ffmpeg), xarici şəkil yoxdur. 1920x1080, 30 fps, ~62 s.
VO = assets/vb001/vo01..14.mp3 (Edge TTS draft, de-DE-ChristophNeural).
Ssenari: episodes/vb001-abdecker/script_60s.md · faktlar: research/episodes/vb001-abdecker.md

İstifadə:
  python3 anim_lab.py --stills /tmp/prev --times 0.08,0.25,0.48,0.62,0.8,0.95
  python3 anim_lab.py --out out/vb001_abdecker_kurz.mp4
"""
from __future__ import annotations

import argparse
import json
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

ASSETS = HERE / "assets" / "vb001"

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
# timeline (saniyə) — VO fayllarının ölçülmüş uzunluğundan avtomatik qurulur
# ----------------------------------------------------------------------------
# (fayl, başlıq, sətir mətni)  — 7 blok / 14 sətir
# Sətir mətni ekranda göstərilir; söz-söz vaxtlar assets/vb001/vo_words.json-dan gəlir
# (Edge TTS WordBoundary: [söz, offset, duration]).
VO_LINES = [
    ("vo01.mp3", "B1", "Im Dorf nannte dich niemand beim Namen."),
    ("vo02.mp3", "B1", "Man nannte dich nur: den Schinder."),
    ("vo03.mp3", "B2", "Dein Vater war Abdecker. Also warst auch du einer."),
    ("vo04.mp3", "B3", "Die Bauern mussten dir jedes tote Tier bringen."),
    ("vo05.mp3", "B3", "Du zogst die Haut ab, kochtest das Fett zu Lampentalg"),
    ("vo06.mp3", "B3", "und sammeltest Knochen für die Seifensieder."),
    ("vo07.mp3", "B4", "Arbeiten durftest du nur draußen vor dem Dorf."),
    ("vo08.mp3", "B4", "Wegen des Gestanks – und der Angst vor Seuchen."),
    ("vo09.mp3", "B5", "Bis 1817 galt dein Beruf als anrüchig."),
    ("vo10.mp3", "B5", "Du warst fast ausgeschlossen."),
    ("vo11.mp3", "B5", "Heiraten solltest du nur eine von deinesgleichen."),
    ("vo12.mp3", "B6", "Und das Verrückte: Der Henker des Dorfes war oft derselbe Mann."),
    ("vo13.mp3", "B6", "Denn von ein paar Hinrichtungen im Jahr konnte niemand leben."),
    ("vo14.mp3", "B7", "Das hier ist dein Leben als Abdecker."),
]
BLOCKS = [[0, 1], [2], [3, 4, 5], [6, 7], [8, 9, 10], [11, 12], [13]]

VO_WORDS_PATH = ASSETS / "vo_words.json"
VO_WORDS: dict = json.loads(VO_WORDS_PATH.read_text(encoding="utf-8")) if VO_WORDS_PATH.exists() else {}


def _word_spans(text: str, words) -> list[tuple[float, float, int]]:
    """Sətir mətnində hər sözün (offset, duration, başlanğıc simvol indeksi).

    Vaxtlar monotonlaşdırılır: heç bir söz əvvəlkinin başlanğıcından tez başlamır.
    """
    spans = []
    cur = 0
    prev = 0.0
    for w, off, dur in words:
        i = text.find(w, cur)
        if i < 0:
            i = text.lower().find(w.lower(), cur)
        if i < 0:
            i = cur
        off = max(float(off), prev)
        dur = max(0.0, float(dur))
        prev = off
        spans.append((off, dur, i))
        cur = i + len(w)
    return spans

TITLE_END = 3.40
WIPE_W = 0.55
INNER_GAP = 0.18
BLOCK_GAP = 0.38
LEAD_IN = 0.35
E_CARD_LEAD = 0.78
E_CARD_TAIL = 0.90
FADE_OUT = 0.55

VO_DUR: dict[str, float] = {}
for _n, _, _ in VO_LINES:
    _p = ASSETS / _n
    VO_DUR[_n] = probe_dur(_p) if _p.exists() else 3.2


def _build_schedule():
    vo_times: list[tuple[str, float]] = []
    # sub: (görünmə başlanğıcı, bitiş, sətir mətni, söz vaxtları [(offset, dur, char_idx)],
    #       sətrin səsdə başlama vaxtı)
    subs: list[tuple[float, float, str, list, float]] = []
    starts: dict[int, float] = {}
    ends: dict[int, float] = {}

    def run_block(bi: int, t0: float) -> float:
        t = t0
        blk = BLOCKS[bi]
        for k, li in enumerate(blk):
            name, _tag, text = VO_LINES[li]
            d = VO_DUR[name]
            vo_times.append((name, round(t, 3)))
            spans = _word_spans(text, VO_WORDS.get(name, []))
            subs.append((t - 0.08, t + d + 0.16, text, spans, t))
            t += d
            if k < len(blk) - 1:
                t += INNER_GAP
        return t

    t = TITLE_END + WIPE_W + LEAD_IN
    for bi in (0, 1, 2):
        starts[bi] = t
        t = run_block(bi, t)
        ends[bi] = t
        if bi < 2:
            t += BLOCK_GAP
    wipe2 = (ends[2] + 0.02, ends[2] + 0.02 + WIPE_W)
    t = wipe2[1] + LEAD_IN
    for bi in (3, 4):
        starts[bi] = t
        t = run_block(bi, t)
        ends[bi] = t
        if bi == 3:
            t += BLOCK_GAP
    wipe3 = (ends[4] + 0.02, ends[4] + 0.02 + WIPE_W)
    t = wipe3[1] + LEAD_IN
    starts[5] = t
    ends[5] = run_block(5, t)
    wipe4 = (ends[5] + 0.02, ends[5] + 0.02 + WIPE_W)
    t = wipe4[1] + E_CARD_LEAD
    starts[6] = t
    ends[6] = run_block(6, t)
    dur = ends[6] + E_CARD_TAIL + FADE_OUT
    dur = math.ceil(dur * 20) / 20.0
    return vo_times, subs, starts, ends, wipe2, wipe3, wipe4, dur


VO_TIMES, SUBS, B_STARTS, B_ENDS, T_WIPE2, T_WIPE3, T_WIPE4, DUR = _build_schedule()
B0 = TITLE_END + WIPE_W           # scene B start
T_WIPE1 = (TITLE_END, B0)         # A -> B
C0 = T_WIPE2[1]                   # scene C start
D0 = T_WIPE3[1]                   # scene D start
E0 = T_WIPE4[1]                   # end card start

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
        q = ease_out(clamp01((t - 0.08) / 0.42))
        paste(img, strip_title(), lerp(-340, 450, q), 132, angle=-2.4, alpha=clamp01(q * 2.5))
        # "Dein Leben als"
        q = ease_out(clamp01((t - 0.55) / 0.42))
        if q > 0:
            spr = text_spr("Dein Leben als", F_SERIF, 124, INK_NAVY, pad=6)
            paste(img, spr, 610, lerp(336, 300, q) + (1 - q) * 36, alpha=clamp01(q * 1.8))
        # "ABDECKER" amber lent
        sc, al = popv(t, 1.35, 0.40, 2.1)
        if al > 0:
            paste(img, strip_abdecker_big(), 610, 540, scale=0.62 + 0.38 * sc, angle=-2.2, alpha=al)
        # alt lent
        q = ease_out(clamp01((t - 2.20) / 0.40))
        if q > 0:
            paste(img, strip_sub("JEDE WOCHE EIN LEBEN", 2.7, INK_NAVY, CREAM, 42), lerp(250, 620, q), 742,
                  angle=1.4, alpha=clamp01(q * 2))
        # möhür
        sc, al = popv(t, 2.85, 0.32, 2.4)
        if al > 0:
            paste(img, stamp_folge(), 262, 902, scale=0.52 + 0.28 * sc, angle=-12, alpha=al)
        # sağ: çərçivəli siluet foto
        q = ease_out(clamp01((t - 0.90) / 0.52))
        if q > 0:
            px = lerp(1980, 1570, q)
            paste(img, puppet_photo(), px, 512 + math.sin(t * 0.9) * 4, scale=0.92 + 0.06 * q, angle=3.4, alpha=clamp01(q * 2.5))
        tq = popv(t, 1.52, 0.3)
        if tq[1] > 0:
            paste(img, tape_sprite(160, 36, 2.2), 1318, 180, scale=tq[0], angle=-33, alpha=tq[1] * 0.95)
            paste(img, tape_sprite(160, 36, 5.5), 1822, 198, scale=tq[0], angle=36, alpha=tq[1] * 0.95)
        # yüngül kamera hərəkəti
        p = clamp01(t / 3.4)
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
    lw = 2600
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
    lw = 3400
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
    lw = 4400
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

    for tx in [90, 420, 760, 1160, 1500, 1880, 2260, 2600, 2990, 3380, 3760, 4140]:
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
    lw = 5000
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
    lw = 6900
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
# SHOT C: Wasen — Abdeckerei draußen vor dem Dorf (daxma, qazan, tonqal, qarğalar)
# ----------------------------------------------------------------------------
_C_WINDOWS: list[tuple[float, float, float]] = []
_C_HUT_WINDOWS = [(256, 744, 322, 802), (486, 716, 528, 762)]
C_CHIMNEY = (521.0, 498.0)
C_FIRE_X = 930.0
C_FIRE_Y = 884.0
C_WENDE = (930.0, 764.0)


def _crow(d, x, y, size, flap, col=(10, 13, 20, 255)):
    w = size
    wy = size * 0.62 * flap
    lw = max(2, int(round(size * 0.30)))
    d.line([(x - w, y - wy), (x, y + size * 0.10), (x + w, y - wy)], fill=col, width=lw, joint="curve")
    d.ellipse((x - size * 0.28, y - size * 0.16, x + size * 0.28, y + size * 0.22), fill=col)


_C_FLOCK = [
    # cx, cy, rx, ry, speed, phase, size, dir
    (1330, 330, 300, 84, 0.50, 0.3, 15, 1),
    (1330, 330, 250, 70, 0.50, 2.5, 11, 1),
    (1330, 330, 340, 100, 0.50, 4.4, 9, 1),
    (1330, 330, 220, 60, 0.50, 5.6, 13, 1),
    (880, 430, 190, 54, -0.42, 1.1, 10, -1),
    (880, 430, 150, 40, -0.42, 3.9, 8, -1),
]


def _draw_flock(d, t, flock, cy_off=0.0):
    for (cx, cy, rx, ry, sp, ph, sz, dr) in flock:
        a = dr * sp * t + ph
        x = cx + rx * math.cos(a)
        y = cy + cy_off + ry * math.sin(a) + 6 * math.sin(t * 1.3 + ph * 2)
        flap = 0.55 + 0.45 * math.sin(t * 7.2 + ph * 3.1)
        _crow(d, x, y, sz, flap)


@lru_cache(maxsize=None)
def c_distant() -> Image.Image:
    """Uzaq təpələr + sağda uzaqdakı kənd silueti (pəncərə işıqları _C_WINDOWS-də)."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for base, amp, col, k in ((690, 30, (17, 26, 42, 255), 1.0), (722, 22, (13, 21, 34, 255), 1.6)):
        pts = [(x, base + amp * math.sin(x / 260 * k + 1.1 * k) + amp * 0.5 * math.sin(x / 105 * k + 0.4))
               for x in range(0, W + 1, 24)]
        d.polygon(pts + [(W, H), (0, H)], fill=col)
    # sağda uzaq kənd təpəsi
    d.polygon([(1080, 780), (1180, 716), (1330, 698), (1560, 692), (1760, 700), (W, 708), (W, 820), (1080, 820)],
              fill=(12, 19, 31, 255))
    rng = random.Random(77)
    yb = 700
    x = 1250
    while x < W - 30:
        w = rng.uniform(26, 52)
        h = rng.uniform(16, 30)
        roof = rng.uniform(12, 22)
        col = (9, 14, 24, 255)
        d.rectangle((x, yb - h, x + w, yb + 4), fill=col)
        d.polygon([(x - 5, yb - h), (x + w + 5, yb - h), (x + w * 0.5, yb - h - roof)], fill=col)
        if rng.random() < 0.78:
            _C_WINDOWS.append((x + w * rng.uniform(0.3, 0.7), yb - h * 0.45, rng.uniform(0, 6.28)))
        x += w + rng.uniform(5, 24)
    tx = 1452
    d.rectangle((tx, yb - 82, tx + 20, yb + 4), fill=(9, 14, 24, 255))
    d.polygon([(tx - 3, yb - 82), (tx + 23, yb - 82), (tx + 10, yb - 122)], fill=(9, 14, 24, 255))
    _C_WINDOWS.append((tx + 10, yb - 54, 2.0))
    return im


@lru_cache(maxsize=None)
def c_treeline() -> Image.Image:
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    rng = random.Random(303)
    base = 778
    col = (8, 12, 20, 255)

    def branch(x, y, ang, ln, wd, depth):
        x2 = x + math.cos(ang) * ln
        y2 = y - math.sin(ang) * ln
        d.line([(x, y), (x2, y2)], fill=col, width=max(1, int(wd)))
        if depth <= 0 or ln < 12:
            return
        for j in range(2 if rng.random() < 0.75 else 3):
            da = rng.uniform(0.30, 0.70) * (1 if j % 2 == 0 else -1)
            branch(x2, y2, ang + da * 0.7, ln * rng.uniform(0.6, 0.78), wd * 0.62, depth - 1)

    for tx in [60, 160, 610, 820, 1120, 1210, 1580, 1790, 1880]:
        tx += rng.uniform(-28, 28)
        th = rng.uniform(34, 54)
        d.polygon([(tx - th * 0.5, base), (tx - 8, base - 150), (tx + 8, base - 150), (tx + th * 0.5, base)], fill=col)
        branch(tx, base - 144, math.pi / 2 + rng.uniform(-0.15, 0.15), rng.uniform(58, 90), 9, 4)
        branch(tx, base - 120, math.pi / 2 + rng.uniform(0.5, 0.85), rng.uniform(34, 54), 6, 3)
    for _ in range(26):
        bx = rng.uniform(0, W)
        bh = rng.uniform(12, 30)
        d.ellipse((bx - bh * 1.6, base - bh, bx + bh * 1.6, base + 14), fill=col)
    return im


@lru_cache(maxsize=None)
def c_ground() -> Image.Image:
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    top = [(x, 784 + 6 * math.sin(x / 240) + 3 * math.sin(x / 71 + 0.8)) for x in range(0, W + 1, 24)]
    d.polygon(top + [(W, H), (0, H)], fill=(12, 17, 28, 255))
    # uzaq kənddən gələn yol
    d.polygon([(1510, 790), (1600, 790), (1960, 1080), (950, 1080)], fill=(22, 31, 48, 255))
    d.polygon([(1535, 792), (1578, 792), (1420, 1080), (1090, 1080)], fill=(30, 42, 62, 255))
    rng = random.Random(55)
    for _ in range(26):
        gx = rng.uniform(0, W)
        gy = rng.uniform(815, 1060)
        gw = rng.uniform(40, 150)
        d.ellipse((gx - gw, gy - gw * 0.10, gx + gw, gy + gw * 0.12), fill=(20, 28, 44, 110))
    for _ in range(12):
        gx = rng.uniform(60, 1180)
        gy = rng.uniform(870, 1050)
        gw = rng.uniform(50, 130)
        d.ellipse((gx - gw, gy - gw * 0.09, gx + gw, gy + gw * 0.10), fill=(9, 13, 23, 150))
    for _ in range(60):
        gx = rng.uniform(0, W)
        gy = rng.uniform(800, 900)
        gh = rng.uniform(8, 22)
        for _k in range(3):
            d.line([(gx, gy), (gx + rng.uniform(-6, 6), gy - gh * rng.uniform(0.6, 1.0))], fill=(20, 28, 42, 220), width=2)
    return im


@lru_cache(maxsize=None)
def c_props() -> Image.Image:
    """Şindhütte + üçayaqda qazan + ocaq daşları + dəri çərçivəsi + çəlləklər/araba."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    wood = (10, 14, 24, 255)
    # ---- daxma (Schindhütte) ----
    wall = (15, 21, 35, 255)
    d.polygon([(196, 892), (204, 664), (614, 644), (628, 888)], fill=wall)
    for i in range(1, 12):
        x = 204 + i * 34
        y_top = 664 - i * 1.9
        d.line([(x, y_top), (x + (i - 6) * 1.4, 890)], fill=(8, 12, 20, 235), width=3)
    d.polygon([(140, 686), (232, 570), (668, 540), (654, 566), (612, 642), (204, 662)], fill=(7, 10, 18, 255))
    d.line([(236, 572), (450, 556), (664, 542)], fill=(120, 146, 176, 185), width=4)
    d.line([(146, 684), (204, 660), (612, 640)], fill=(30, 42, 62, 220), width=4)
    # baca
    d.rectangle((506, 504, 546, 588), fill=(11, 16, 27, 255))
    d.rectangle((498, 496, 554, 514), fill=(14, 20, 33, 255))
    d.line([(498, 497), (554, 497)], fill=(120, 146, 176, 170), width=3)
    # qapı
    d.polygon([(430, 892), (432, 764), (512, 760), (516, 890)], fill=(5, 7, 12, 255))
    d.line([(432, 766), (512, 762)], fill=(34, 46, 66, 255), width=5)
    # pəncərə çərçivələri (işıq dinamik gəlir)
    for (x0, y0, x1, y1) in _C_HUT_WINDOWS:
        d.rectangle((x0 - 6, y0 - 6, x1 + 6, y1 + 6), fill=wood)
    # ---- qazan (Kessel) + üçayaq ----
    iron = (12, 16, 26, 255)
    d.line([(930, 918), (930, 640)], fill=(9, 12, 20, 255), width=11)
    d.line([(756, 916), (930, 642)], fill=iron, width=12)
    d.line([(1104, 916), (930, 642)], fill=iron, width=12)
    d.line([(759, 914), (931, 650)], fill=(68, 88, 118, 130), width=2)
    d.line([(1101, 914), (929, 650)], fill=(68, 88, 118, 130), width=2)
    d.line([(930, 644), (930, 742)], fill=(16, 21, 33, 255), width=7)
    d.ellipse((834, 748, 1026, 856), fill=(15, 19, 29, 255))
    d.rectangle((838, 760, 1022, 800), fill=(15, 19, 29, 255))
    d.ellipse((826, 734, 1034, 790), fill=(27, 33, 48, 255))
    d.ellipse((844, 744, 1016, 780), fill=(48, 33, 20, 255))
    d.arc((830, 737, 1030, 787), 185, 285, fill=(86, 110, 142, 170), width=3)
    # ocaq daşları
    rng = random.Random(8)
    for k in range(11):
        a = math.pi * (0.05 + 0.9 * k / 10)
        sx = 930 - 150 * math.cos(a)
        sy = 906 - 26 * math.sin(a)
        r_ = rng.uniform(16, 26)
        d.ellipse((sx - r_, sy - r_ * 0.72, sx + r_, sy + r_ * 0.72), fill=(17, 22, 34, 255))
        d.arc((sx - r_, sy - r_ * 0.72, sx + r_, sy + r_ * 0.72), 190, 300, fill=(64, 82, 110, 120), width=2)
    # odunlar
    d.line([(858, 892), (996, 872)], fill=(20, 14, 10, 255), width=15)
    d.line([(868, 872), (1002, 894)], fill=(16, 11, 8, 255), width=15)
    # ---- dəri çərçivəsi (Rahmen) ----
    d.line([(1242, 906), (1252, 636)], fill=(11, 15, 25, 255), width=13)
    d.line([(1478, 894), (1468, 632)], fill=(11, 15, 25, 255), width=13)
    d.line([(1248, 650), (1474, 646)], fill=(13, 18, 29, 255), width=12)
    d.line([(1250, 646), (1472, 642)], fill=(72, 94, 124, 130), width=2)
    # ---- çəlləklər + araba (sağ) ----
    for (bx, bw, bh, by) in ((1606, 86, 108, 902), (1712, 70, 86, 900)):
        d.rounded_rectangle((bx, by - bh, bx + bw, by), radius=10, fill=(11, 15, 25, 255))
        d.line([(bx + 2, by - bh + 22), (bx + bw - 2, by - bh + 22)], fill=(24, 32, 48, 255), width=6)
        d.line([(bx + 2, by - 24), (bx + bw - 2, by - 24)], fill=(24, 32, 48, 255), width=6)
        d.line([(bx + 10, by - bh), (bx + 10, by)], fill=(34, 46, 66, 120), width=3)
    wx, wy, wr = 1852, 884, 70
    d.ellipse((wx - wr, wy - wr, wx + wr, wy + wr), outline=(11, 15, 25, 255), width=12)
    for k in range(8):
        a = k * math.pi / 4 + 0.25
        d.line([(wx, wy), (wx + math.cos(a) * (wr - 8), wy + math.sin(a) * (wr - 8))], fill=(11, 15, 25, 255), width=6)
    d.ellipse((wx - 14, wy - 14, wx + 14, wy + 14), fill=(11, 15, 25, 255))
    return im


def scene_c(tc: float) -> Image.Image:
    img = sky_base().copy()
    dsky = ImageDraw.Draw(img, "RGBA")
    for (x, y, r, ph, sp, a) in _STARS:
        tw = 0.55 + 0.45 * math.sin(tc * sp + ph)
        dsky.ellipse((x - r, y - r, x + r, y + r), fill=(228, 236, 248, int(a * tw)))
    # ay (solda)
    ms = moon_spr()
    _safe_composite(img, ms, 420 - ms.width // 2, 214 - ms.height // 2)
    # buludlar
    cb = cloud_band()
    ox = int((tc * 7.0 + 420) % (cb.width - W))
    img.alpha_composite(cb.crop((ox, 0, ox + W, cb.height)), (0, 96))
    # uzaq təpələr + uzaqdakı kənd
    img.alpha_composite(c_distant())
    d = ImageDraw.Draw(img, "RGBA")
    for (x, y, ph) in _C_WINDOWS:
        fl = 0.72 + 0.28 * math.sin(tc * 4.6 + ph) * math.sin(tc * 1.4 + ph * 2.1)
        d.rectangle((x - 3, y - 4, x + 3, y + 4), fill=(255, 196, 104, int(235 * fl)))
    for (x, y, ph) in _C_WINDOWS[::3]:
        glow_at(img, x, y, 34, 0.30, (255, 178, 78))
    # ağac sırası, torpaq, duman
    img.alpha_composite(c_treeline())
    img.alpha_composite(c_ground())
    fb = fog_band()
    ox = int((tc * 18.0 + 200) % (fb.width - W))
    img.alpha_composite(fb.crop((ox, 0, ox + W, fb.height)).resize((W, 220), Image.BILINEAR), (0, 700))
    # daxma + qazan + çərçivə + çəlləklər
    _safe_composite(img, c_props(), 0, 0)
    # --- daxmanın pəncərələri + bacadan tüstü
    for k, (x0, y0, x1, y1) in enumerate(_C_HUT_WINDOWS):
        fl = 0.82 + 0.18 * math.sin(tc * 5.1 + k * 1.7) * math.sin(tc * 1.9 + k)
        glow_at(img, (x0 + x1) / 2, (y0 + y1) / 2, 78, 0.32 * fl, (255, 170, 66))
    d = ImageDraw.Draw(img, "RGBA")
    for k, (x0, y0, x1, y1) in enumerate(_C_HUT_WINDOWS):
        fl = 0.82 + 0.18 * math.sin(tc * 5.1 + k * 1.7) * math.sin(tc * 1.9 + k)
        d.rectangle((x0, y0, x1, y1), fill=(255, 188, 96, int(232 * fl)))
        d.line([((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1)], fill=(10, 14, 24, 255), width=5)
        d.line([(x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)], fill=(10, 14, 24, 255), width=5)
    sm = Image.new("RGBA", (W, 520), (0, 0, 0, 0))
    ds = ImageDraw.Draw(sm, "RGBA")
    for k in range(14):
        life = (tc * 0.26 + k / 14.0) % 1.0
        yy = C_CHIMNEY[1] - 10 - life * 250
        xx = C_CHIMNEY[0] + 34 * life + 18 * math.sin(life * 5.5 + tc * 0.5)
        rr = 10 + life * 44
        aa = int((1 - life) ** 1.5 * 64 * min(1.0, life * 8))
        ds.ellipse((xx - rr, yy - rr, xx + rr, yy + rr), fill=(146, 168, 196, aa))
    _safe_composite(img, sm.filter(ImageFilter.GaussianBlur(5)), 0, 0)
    # --- ocaq alovu + qazan altı işıq
    fl1 = 0.80 + 0.12 * math.sin(tc * 17.0) + 0.08 * math.sin(tc * 29.0 + 1.1)
    glow_at(img, C_FIRE_X, C_FIRE_Y - 6, 250, 0.42 * fl1, (255, 150, 52))
    glow_at(img, C_FIRE_X, C_FIRE_Y - 18, 120, 0.55 * fl1, (255, 178, 70))
    d = ImageDraw.Draw(img, "RGBA")
    for k in range(7):
        ph = k * 1.31
        bx = C_FIRE_X - 66 + k * 22 + 4 * math.sin(tc * 3.1 + ph)
        hgt = 46 + 20 * math.sin(tc * 9.0 + ph) + 10 * math.sin(tc * 15.0 + ph * 2)
        sway = 9 * math.sin(tc * 6.0 + ph * 1.7)
        d.polygon([(bx - 12, 884), (bx + sway, 884 - hgt), (bx + 12, 884)], fill=(255, 150, 48, 205))
        d.polygon([(bx - 6, 884), (bx + sway * 0.6, 884 - hgt * 0.62), (bx + 6, 884)], fill=(255, 214, 120, 215))
    # qazanın içi (qaynar) + qabarcıqlar
    d.ellipse((848, 748, 1012, 778), fill=(104, 64, 26, 255))
    for k in range(9):
        life = (tc * 0.85 + k * 0.113) % 1.0
        bx = 878 + (k * 37 % 110) + 6 * math.sin(tc * 2.0 + k * 0.9)
        by = 766 - life * 8
        br = 2.5 + life * 6.5
        if life < 0.82:
            d.ellipse((bx - br, by - br * 0.7, bx + br, by + br * 0.7), outline=(255, 196, 104, 190), width=2)
    # buxar
    st = Image.new("RGBA", (W, 520), (0, 0, 0, 0))
    dst = ImageDraw.Draw(st, "RGBA")
    for k in range(22):
        life = (tc * 0.36 + k / 22.0) % 1.0
        yy = 762 - 30 - life * 300
        xx = C_FIRE_X + 40 * math.sin(k * 2.1) * life + 26 * math.sin(life * 5.0 + k * 0.7 + tc * 0.6)
        rr = 10 + life * 46
        aa = int((1 - life) ** 1.4 * 70 * min(1.0, life * 8))
        dst.ellipse((xx - rr, yy - rr, xx + rr, yy + rr), fill=(206, 218, 234, aa))
    _safe_composite(img, st.filter(ImageFilter.GaussianBlur(7)), 0, 0)
    # --- dəri çərçivədə yellənir
    d = ImageDraw.Draw(img, "RGBA")
    hide_top = [(1268, 656), (1330, 662), (1392, 652), (1454, 654)]
    hide_bot = [(1450, 830), (1408, 812), (1374, 842), (1338, 814), (1304, 840), (1270, 820)]
    shear = 10.0 * math.sin(tc * 1.5) + 4.0 * math.sin(tc * 2.7 + 1.0)

    def _sh(p):
        return (p[0] + shear * (p[1] - 650) / 190.0, p[1])

    pts = [_sh(p) for p in hide_top] + [_sh(p) for p in hide_bot]
    d.polygon(pts, fill=(38, 31, 30, 255))
    d.line([_sh((1268, 656)), _sh((1268, 760)), _sh((1304, 840))], fill=(120, 146, 176, 110), width=3)
    d.line([_sh((1268, 656)), _sh((1454, 654))], fill=(86, 108, 138, 150), width=3)
    # --- qarğalar
    _draw_flock(d, tc, _C_FLOCK, cy_off=-20)
    # --- Abdecker qazanın yanında: dayanıb qarışdırır
    pp = 0.27 + 0.012 * math.sin(tc * 1.1)
    scale = 0.95
    feet_y = 952.0
    px = 742.0 + 2.0 * math.sin(tc * 0.8)
    g = puppet_pose(pp, tc)
    l_sx = px - 300 * scale + g["lantern"][0] * scale
    l_sy = feet_y - GROUND_Y * scale + g["lantern"][1] * scale
    fl = 0.86 + 0.10 * math.sin(tc * 23.0) + 0.06 * math.sin(tc * 37.0 + 1.3)
    glow_at(img, l_sx, l_sy, 250 * (0.96 + 0.06 * fl), 0.46 * fl, (255, 170, 60))
    glow_at(img, l_sx, l_sy, 92, 0.78 * fl, (255, 206, 120))
    glow_at(img, l_sx, l_sy, 34, 0.94 * fl, (255, 240, 190))
    hand_sx = px - 300 * scale + g["hand"][0] * scale
    hand_sy = feet_y - GROUND_Y * scale + g["hand"][1] * scale
    stir = tc * 2.1
    tip_x = C_FIRE_X - 12 + 30 * math.sin(stir)
    tip_y = C_WENDE[1] - 2 + 7 * math.sin(stir * 2.0)
    pup = draw_puppet(pp, tc, scale=scale)
    left = int(round(px - 300 * scale))
    top = int(round(feet_y - GROUND_Y * scale + 2.5 * math.sin(tc * 1.6)))
    _safe_composite(img, pup, left, top)
    d = ImageDraw.Draw(img, "RGBA")
    d.line([(hand_sx, hand_sy), (tip_x, tip_y)], fill=(38, 27, 17, 255), width=9)
    d.line([(hand_sx + 1, hand_sy - 2), (tip_x, tip_y - 2)], fill=(92, 66, 40, 150), width=2)
    d.ellipse((tip_x - 7, tip_y - 7, tip_x + 7, tip_y + 7), fill=(30, 21, 13, 255))
    # qığılcımlar
    rng = np.random.default_rng(int(tc * 12) % 100000)

    for _ in range(7):
        sx = C_FIRE_X + rng.uniform(-60, 60)
        sy = 876 - rng.uniform(0, 70)
        rr = rng.uniform(1.2, 2.6)
        d.ellipse((sx - rr, sy - rr, sx + rr, sy + rr), fill=(255, 208, 120, int(rng.uniform(140, 230))))
    # --- qar
    sf = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ds = ImageDraw.Draw(sf, "RGBA")
    for (x0, y0, vy, vx, r, a, ph) in _SNOW:
        yy = (y0 + vy * tc) % (H + 20) - 10
        xx = (x0 + vx * tc + 12 * math.sin(tc * 0.7 + ph)) % (W + 20) - 10
        ds.ellipse((xx - r, yy - r, xx + r, yy + r), fill=(232, 238, 248, a))
    img.alpha_composite(sf)
    img.alpha_composite(vignette_spr())
    # yüngül kamera hərəkəti
    p = clamp01(tc / max(0.1, T_WIPE3[0] - C0))
    img = camera_zoom(img, zoom=1.0 + 0.05 * ease_in_out(p), pan=(lerp(18, -18, p), 0))
    return img


# ----------------------------------------------------------------------------
# SHOT D: Galgenberg — dar ağacı, yellənən kəndir, qarğalar, böyük ay
# ----------------------------------------------------------------------------
_D_CROWS = [
    (520, 300, 260, 72, 0.55, 0.8, 13, 1),
    (520, 300, 210, 58, 0.55, 2.9, 10, 1),
    (1540, 360, 240, 66, -0.48, 1.6, 12, -1),
    (1540, 360, 180, 48, -0.48, 4.0, 9, -1),
]
GALLOWS_X = 1060.0


def _hill_y(x: float) -> float:
    return 780 - 180 * math.exp(-((x - 1060) / 430.0) ** 2) - 26 * math.exp(-((x - 640) / 220.0) ** 2) + 9 * math.sin(x / 90)


@lru_cache(maxsize=None)
def d_hill() -> Image.Image:
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pts = [(x, _hill_y(x)) for x in range(0, W + 1, 20)]
    d.polygon(pts + [(W, H), (0, H)], fill=(15, 21, 35, 255))
    d.line(pts, fill=(104, 128, 160, 170), width=4)
    d.line([(x, y + 5) for x, y in pts], fill=(24, 33, 50, 220), width=3)
    pts2 = []
    for x in range(0, W + 1, 24):
        y = 910 - 130 * math.exp(-((x - 900) / 520.0) ** 2) + 10 * math.sin(x / 70 + 0.5)
        pts2.append((x, y))
    d.polygon(pts2 + [(W, H), (0, H)], fill=(9, 13, 22, 255))
    d.line(pts2, fill=(52, 70, 98, 150), width=3)
    rng = random.Random(21)
    for _ in range(40):
        gx = rng.uniform(0, W)
        gy = rng.uniform(890, 1010)
        gh = rng.uniform(12, 30)
        for _k in range(3):
            d.line([(gx, gy), (gx + rng.uniform(-8, 8), gy - gh * rng.uniform(0.6, 1.0))], fill=(7, 10, 17, 230), width=2)
    return im


@lru_cache(maxsize=None)
def d_moon() -> Image.Image:
    return spr_scaled(moon_spr(), 1.45)


def scene_d(td: float) -> Image.Image:
    img = sky_base().copy()
    dsky = ImageDraw.Draw(img, "RGBA")
    for (x, y, r, ph, sp, a) in _STARS:
        tw = 0.55 + 0.45 * math.sin(td * sp + ph * 1.2)
        dsky.ellipse((x - r, y - r, x + r, y + r), fill=(228, 236, 248, int(a * tw)))
    # böyük ay təpənin arxasında
    dm = d_moon()
    _safe_composite(img, dm, 1240 - dm.width // 2, 330 - dm.height // 2)
    glow_at(img, 1240, 330, 360, 0.30, (150, 182, 222))
    cb = cloud_band()
    ox = int((td * 9.0 + 80) % (cb.width - W))
    img.alpha_composite(cb.crop((ox, 0, ox + W, cb.height)), (0, 150))
    lay = hills_layer()
    ox = int((td * 6.0 + 120) % (lay.width - W))
    img.alpha_composite(lay.crop((ox, 0, ox + W, H)))
    img.alpha_composite(d_hill())
    d = ImageDraw.Draw(img, "RGBA")
    # --- dar ağacı
    wood = (6, 9, 15, 255)
    gx = GALLOWS_X
    top_y = 252.0
    base_y = _hill_y(gx) + 12
    d.polygon([(gx - 15, base_y), (gx - 11, top_y), (gx + 11, top_y), (gx + 15, base_y)], fill=wood)
    d.polygon([(gx - 150, top_y - 6), (gx + 150, top_y - 6), (gx + 150, top_y + 20), (gx - 150, top_y + 20)], fill=wood)
    d.polygon([(gx + 150, top_y - 10), (gx + 176, top_y + 2), (gx + 150, top_y + 24)], fill=wood)
    d.line([(gx, top_y + 96), (gx + 106, top_y + 22)], fill=wood, width=15)
    d.line([(gx, top_y + 80), (gx - 80, top_y + 20)], fill=wood, width=12)
    d.line([(gx + 11, top_y + 3), (gx + 14, base_y)], fill=(104, 128, 160, 150), width=3)
    d.line([(gx - 148, top_y - 4), (gx + 150, top_y - 4)], fill=(120, 146, 180, 165), width=3)
    # --- yellənən kəndir + ilgək
    piv_x, piv_y = gx + 58.0, top_y + 20.0
    ang = 0.10 * math.sin(td * 1.35) + 0.035 * math.sin(td * 2.1 + 1.0)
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
    # --- tirdə iki qarğa
    for (bx, by, sz, ph) in ((gx - 92, top_y - 8, 22, 0.3), (gx + 112, top_y - 8, 20, 2.2)):
        py = by - 2 * math.sin(td * 0.9 + ph)
        d.ellipse((bx - sz * 0.82, py - sz * 0.52, bx + sz * 0.62, py + sz * 0.42), fill=(5, 8, 14, 255))
        d.polygon([(bx - sz * 0.8, py - sz * 0.1), (bx - sz * 1.5, py + sz * 0.08), (bx - sz * 0.7, py + sz * 0.18)],
                  fill=(5, 8, 14, 255))
        hx = bx + sz * 0.62 + 2 * math.sin(td * 2.1 + ph)
        hy = py - sz * 0.42 + 2.5 * math.sin(td * 1.7 + ph)
        d.ellipse((hx - sz * 0.34, hy - sz * 0.32, hx + sz * 0.34, hy + sz * 0.32), fill=(5, 8, 14, 255))
        d.polygon([(hx + sz * 0.28, hy - sz * 0.05), (hx + sz * 0.86, hy + sz * 0.10), (hx + sz * 0.24, hy + sz * 0.20)],
                  fill=(5, 8, 14, 255))
    # --- uçan qarğalar
    _draw_flock(d, td, _D_CROWS, cy_off=0)
    # --- Abdecker təpədə (solda, dar ağacına baxır)
    pp = 0.27 + 0.010 * math.sin(td * 1.0 + 0.6)
    scale = 0.88
    px = 650.0
    feet_y = _hill_y(px) + 16
    g = puppet_pose(pp, td)
    l_sx = px - 300 * scale + g["lantern"][0] * scale
    l_sy = feet_y - GROUND_Y * scale + g["lantern"][1] * scale
    fl = 0.86 + 0.10 * math.sin(td * 23.0) + 0.06 * math.sin(td * 37.0 + 1.3)
    glow_at(img, l_sx, feet_y + 6, 210, 0.26 * fl, (255, 176, 70))
    glow_at(img, l_sx, l_sy, 250 * (0.96 + 0.06 * fl), 0.48 * fl, (255, 170, 60))
    glow_at(img, l_sx, l_sy, 92, 0.78 * fl, (255, 206, 120))
    glow_at(img, l_sx, l_sy, 34, 0.94 * fl, (255, 240, 190))
    pup = draw_puppet(pp, td, scale=scale)
    left = int(round(px - 300 * scale))
    top = int(round(feet_y - GROUND_Y * scale))
    _safe_composite(img, pup, left, top)
    # --- aşağı duman + qar + vinyetka
    fb = fog_band()
    ox = int((td * 22.0 + 500) % (fb.width - W))
    img.alpha_composite(fb.crop((ox, 0, ox + W, fb.height)).resize((W, 200), Image.BILINEAR), (0, 780))
    sf = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ds = ImageDraw.Draw(sf, "RGBA")
    for (x0, y0, vy, vx, r, a, ph) in _SNOW:
        yy = (y0 + vy * td) % (H + 20) - 10
        xx = (x0 + vx * td + 12 * math.sin(td * 0.7 + ph)) % (W + 20) - 10
        ds.ellipse((xx - r, yy - r, xx + r, yy + r), fill=(232, 238, 248, a))
    img.alpha_composite(sf)
    img.alpha_composite(vignette_spr())
    p = clamp01(td / max(0.1, T_WIPE4[0] - D0))
    img = camera_zoom(img, zoom=1.0 + 0.075 * ease_in_out(p), pan=(lerp(24, -26, p), lerp(6, -10, p)))
    return img


# ----------------------------------------------------------------------------
# subtitrlar
# ----------------------------------------------------------------------------
@lru_cache(maxsize=None)
def _sub_font() -> ImageFont.FreeTypeFont:
    return font(F_SANS, 46)


SUB_CUR = AMBER_RIM          # hazırda deyilən söz — parlaq amber
SUB_DONE = AMBER             # artıq deyilmiş sözlər — brend amberi
SUB_TODO = CREAM             # hələ deyilməmiş sözlər — kağız rəngi


def _karaoke_colors(text: str, spans, t_line: float, t: float):
    """Sətri hissələrə bölür: (mətn, rəng). Cari söz danışıldıqca amber dolur."""
    n = len(text)
    if not spans:
        return [(text, SUB_TODO)]
    # hansı söz hazırda oxunur: başlanğıcı keçmiş sonuncu söz
    cur_i = -1
    for i, (off, _dur, _ci) in enumerate(spans):
        if t_line + off <= t:
            cur_i = i
    segs = []
    for i, (_off, _dur, ci) in enumerate(spans):
        seg_end = spans[i + 1][2] if i + 1 < len(spans) else n
        if ci >= seg_end:
            continue
        if i < cur_i:
            col = SUB_DONE
        elif i == cur_i:
            col = SUB_CUR
        else:
            col = SUB_TODO
        segs.append((text[ci:seg_end], col))
    if spans[0][2] > 0:
        segs.insert(0, (text[:spans[0][2]], SUB_TODO if cur_i < 0 else SUB_DONE))
    return segs


def draw_subtitle(img: Image.Image, text: str, spans, t_line: float, t: float, alpha: float) -> None:
    if alpha <= 0.01:
        return
    d = ImageDraw.Draw(img, "RGBA")
    size = 46
    f = font(F_SANS, size)
    total_w = d.textlength(text, font=f)
    if total_w > W - 150:
        size = max(30, int(size * (W - 150) / total_w))
        f = font(F_SANS, size)
        total_w = d.textlength(text, font=f)
    x = (W - total_w) / 2.0
    y = 1002
    for txt, col in _karaoke_colors(text, spans, t_line, t):
        d.text((x, y), txt, font=f, fill=(col[0], col[1], col[2], int(255 * alpha)),
               stroke_width=5, stroke_fill=(6, 8, 13, int(235 * alpha)))
        x += d.textlength(txt, font=f)


def _build_sub_windows():
    """Hər cümlə üçün QEYRİ-ÜSTÜSTƏ pəncərə: növbəti cümlə başlamazdan ən azı 0.05 s əvvəl bitir."""
    order = sorted(SUBS, key=lambda s: s[0])
    wins = []
    for i, (t0, t1, text, spans, t_line) in enumerate(order):
        a0 = max(0.0, t0 - 0.10)
        if i + 1 < len(order):
            nxt = max(0.0, order[i + 1][0] - 0.10)
        else:
            nxt = 1e9
        a1 = min(t1 + 0.12, nxt - 0.05)
        if a1 <= a0:
            a1 = max(a0 + 0.01, min(t1, nxt - 0.01))
        wins.append((a0, a1, text, spans, t_line))
    return wins


SUB_WINDOWS = _build_sub_windows()


def subtitles_at(t: float, img: Image.Image) -> None:
    """Ekranda ən çoxu BİR subtitr sətri — üst-üstə düşmə mümkün deyil."""
    active = None
    for (a0, a1, text, spans, t_line) in SUB_WINDOWS:
        if a0 <= t <= a1:
            active = (a0, a1, text, spans, t_line)
            break
    if active is None:
        return
    a0, a1, text, spans, t_line = active
    fade_in = clamp01((t - a0) / 0.10)
    fade_out = clamp01((a1 - t) / 0.10)
    a = min(fade_in, fade_out)
    if a > 0.01:
        draw_subtitle(img, text, spans, t_line, t, a)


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
def _wipe(a: Image.Image, b: Image.Image, t: float, w: tuple) -> Image.Image:
    p = ease_in_out(clamp01((t - w[0]) / (w[1] - w[0])))
    return paper_wipe(a, b, p)


def render_frame(t: float) -> Image.Image:
    if t < T_WIPE1[0] + 0.02:
        img = title_card(t, end_card=False)
    elif t < T_WIPE1[1]:
        img = _wipe(title_card(t, False), scene_b(t - B0), t, T_WIPE1)
    elif t < T_WIPE2[0]:
        img = scene_b(t - B0)
    elif t < T_WIPE2[1]:
        img = _wipe(scene_b(t - B0), scene_c(t - C0), t, T_WIPE2)
    elif t < T_WIPE3[0]:
        img = scene_c(t - C0)
    elif t < T_WIPE3[1]:
        img = _wipe(scene_c(t - C0), scene_d(t - D0), t, T_WIPE3)
    elif t < T_WIPE4[0]:
        img = scene_d(t - D0)
    elif t < T_WIPE4[1]:
        img = _wipe(scene_d(t - D0), title_card(max(0.0, t - E0), end_card=True), t, T_WIPE4)
    else:
        img = title_card(t - E0, end_card=True)

    img = img.convert("RGBA")
    subtitles_at(t, img)
    # kağız taxılı (film grain)
    img = add_grain(img.convert("RGB").convert("RGBA"), 2.6, int(t * FPS))
    # son fade-out
    if t > DUR - FADE_OUT:
        a = clamp01((DUR - t) / FADE_OUT)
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

    # effektlər: başlıq/səhnə zərbələri + kağız keçid vışşı
    beats = ((1.62, 0.22), (3.00, 0.18), (T_WIPE2[0] + 0.28, 0.16), (T_WIPE3[0] + 0.28, 0.16),
             (T_WIPE4[0] + 0.28, 0.16), (E0 + 0.58, 0.18), (E0 + 1.72, 0.18))
    for (tt, gain) in beats:
        w = _thump(gain=gain)
        s = int(tt * SR)
        e = min(total, s + len(w))
        if e > s:
            track[s:e] += w[:e - s]
    for (w0, w1) in (T_WIPE1, T_WIPE2, T_WIPE3, T_WIPE4):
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
    ap.add_argument("--out", default="out/vb001_abdecker_kurz.mp4")
    ap.add_argument("--stills", default="")
    ap.add_argument("--times", default="0.08,0.25,0.48,0.62,0.8,0.95")
    ap.add_argument("--max-frames", type=int, default=0)
    args = ap.parse_args()
    if args.stills:
        od = Path(args.stills)
        od.mkdir(parents=True, exist_ok=True)
        for frac in [float(x) for x in args.times.split(",") if x.strip()]:
            t = frac * DUR
            render_frame(t).save(od / f"vb001_{int(round(frac * 100)):03d}.jpg", quality=88)
        print("stills ->", od)
        return 0
    render_video(Path(args.out), max_frames=args.max_frames or None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
