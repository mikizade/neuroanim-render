#!/usr/bin/env python3
"""Verlorene Berufe — uzun video renderer (sırf kod: PIL + numpy + ffmpeg).

Plan (`plans/vb001_henker.json`) + TTS vaxtları (`vo/words.json`) + kilidli asset
kitabxanası (`assets/berufe/`) → 1920×1080 @ 30 fps səhnələr və söz-söz amber karaoke
subtitrları. Subtitrlar QEYRİ-ÜSTÜSTƏDİR: eyni anda ən çoxu bir cümlə göstərilir.

İstifadə (GitHub Actions):
  python3 berufe_lang.py --plan plans/vb001_henker.json --words vo/words.json \
      --audio vo/vb001_full.wav --out out --workers 4
  # test kadrları: --still 1.5,25,60 --still-dir /tmp/stills
  # tək seqment:  --segments 4 --segment 2
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

W, H = 1920, 1080
FPS = 30
SCALE = 1.1
BW, BH = int(round(W * SCALE)), int(round(H * SCALE))   # 2112 × 1188 (pan üçün)
FEET_Y = 1104.0

ASSETS_DIR = HERE / "assets" / "berufe"

PAL = {
    "bg": (11, 13, 18),
    "amber": (245, 165, 36),
    "amber_hi": (255, 178, 78),
    "ice": (125, 211, 252),
    "paper": (240, 233, 216),
    "ink": (6, 8, 13),
}

# ---------------------------------------------------------------------------
# motion layer (plan.motion.enabled) — cast bob/sway + push/pull zoom + pan,
# deterministic particles (snow outdoors / ember dust indoors) + ground fog.
# Deterministic: positions are pure functions of (shot index, particle, t),
# so parallel segment workers render identical frames.
# ---------------------------------------------------------------------------
OUTDOOR_BGS = {"bg_dorf_nacht", "bg_dorf_morgen", "bg_galgenberg", "bg_wasen",
               "bg_wald", "bg_fluss", "bg_markt", "bg_hof"}


def _hash01(n: float) -> float:
    x = math.sin(float(n) * 12.9898) * 43758.5453
    return x - math.floor(x)


def _smoothstep(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3.0 - 2.0 * u)


def _particle_kind(bg_id: str) -> str:
    return "snow" if bg_id in OUTDOOR_BGS else "ember"


def _make_fog_sprite(width=BW, height=240):
    """Soft horizontal fog band (RGBA) drifting near the ground line."""
    im = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i in range(30):
        cx = _hash01(i * 3.7 + 11) * width
        cy = height * (0.35 + 0.5 * _hash01(i * 9.1 + 4))
        rx = 220 + 420 * _hash01(i * 5.3 + 2)
        ry = 26 + 44 * _hash01(i * 7.9 + 6)
        a = int(16 + 30 * _hash01(i * 13.7 + 1))
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=(190, 205, 225, a))
    return im.filter(ImageFilter.GaussianBlur(16))

FONT_BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
]
FONT_REG_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
]


def _font_path(cands):
    for c in cands:
        if Path(c).exists():
            return c
    raise SystemExit(f"no usable font found in {cands}; install fonts-dejavu-core")


@lru_cache(maxsize=None)
def _font(kind: str, size: int):
    path = _font_path(FONT_BOLD_CANDIDATES if kind == "bold" else FONT_REG_CANDIDATES)
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        fallback = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if Path(fallback).exists():
            return ImageFont.truetype(fallback, size)
        return ImageFont.load_default()


# ---------------------------------------------------------------------------
# assets
# ---------------------------------------------------------------------------
def ensure_assets(assets_dir: Path) -> dict:
    """Kilidli kitabxananı yoxlayır; PNG-lər repoda yoxdursa kodla (deterministik) qurur."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    reg_path = assets_dir / "registry.json"
    root_copy = HERE / "berufe_registry.json"
    if not reg_path.exists() and root_copy.exists():
        shutil.copyfile(root_copy, reg_path)
    if not reg_path.exists():
        raise SystemExit(f"missing registry: {reg_path} (or {root_copy})")
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    need_bg = [b for b in reg["backgrounds"] if not (assets_dir / b["file"]).exists()]
    need_cast = [c for c in reg["cast"] if not (assets_dir / c["file"]).exists()]
    if need_bg:
        print(f"building {len(need_bg)} background PNGs from berufe_bg.py ...", flush=True)
        import berufe_bg
        berufe_bg.build_backgrounds(assets_dir / "bg")
    if need_cast:
        print(f"building {len(need_cast)} cast PNGs from berufe_cast.py ...", flush=True)
        import berufe_cast
        berufe_cast.build_cast(out_dir=assets_dir / "cast")
    return reg


# ---------------------------------------------------------------------------
# scene plan: shots (bg + cast), cards, chapter labels
# ---------------------------------------------------------------------------
CAST_SLOTS = {
    1: [0.62],
    2: [0.32, 0.68],
    3: [0.20, 0.50, 0.77],
    4: [0.15, 0.39, 0.62, 0.84],
    5: [0.12, 0.31, 0.50, 0.69, 0.87],
}


def _split_even(items, n):
    """Split list `items` into n contiguous chunks (some may be empty)."""
    k, m = divmod(len(items), n)
    out, i = [], 0
    for j in range(n):
        sz = k + (1 if j < m else 0)
        out.append(items[i:i + sz])
        i += sz
    return out


def _split_by_weight(weights, n):
    """Split sentence indices into n contiguous groups with roughly equal weight."""
    total = sum(weights) or 1.0
    groups, cur, acc, gj = [], [], 0.0, 0
    for i, w in enumerate(weights):
        cur.append(i)
        acc += w
        target = total * (gj + 1) / n
        if gj < n - 1 and acc >= target - 1e-6:
            groups.append(cur)
            cur, gj = [], gj + 1
    if cur:
        groups.append(cur)
    while len(groups) < n:
        groups.append(groups[-1][-1:] if groups and groups[-1] else [])
    # merge empty groups into previous
    merged = []
    for g in groups:
        if not g and merged:
            merged[-1] += g
        else:
            merged.append(g)
    return merged


class Scene:
    def __init__(self, plan, words, reg, assets_dir: Path):
        self.plan = plan
        self.words = words
        self.reg = reg
        self.assets_dir = assets_dir
        self.cast_meta = {c["id"]: c for c in reg["cast"]}
        self.bg_ids = {b["id"] for b in reg["backgrounds"]}
        self.duration = float(words["duration"])
        self.motion = plan.get("motion") or {}
        self.blocks = words["blocks"]
        self.sentences = []           # flat, ordered
        self.block_spans = []         # (t0, t1, block_id, chapter)
        for b in self.blocks:
            s0 = b["sentences"][0]["t0"]
            s1 = b["sentences"][-1]["t1"]
            self.block_spans.append((s0, s1, b["id"], b["chapter"]))
            for s in b["sentences"]:
                self.sentences.append(s)
        self._build_shots()
        self._build_labels()
        self._build_cards()

    # -- shots ---------------------------------------------------------------
    def _shot_for(self, bg_id, cast_ids):
        key = (bg_id, tuple(cast_ids))
        if key in self._base_cache:
            return self._base_cache[key]
        base = self._compose_base(bg_id, cast_ids)
        self._base_cache[key] = base
        return base

    def _bg_layer(self, bg_id: str) -> Image.Image:
        if bg_id not in self.bg_ids:
            bg_id = next(iter(self.bg_ids))
        bg = Image.open(self.assets_dir / "bg" / f"{bg_id}.png").convert("RGB").resize((BW, BH), Image.LANCZOS)
        base = bg.convert("RGBA")
        # bottom vignette for subtitle readability + top-left text readability
        grad = Image.new("L", (1, BH), 0)
        gp = grad.load()
        for y in range(BH):
            k = max(0.0, (y - BH * 0.58) / (BH * 0.42))
            gp[0, y] = int(140 * (k ** 1.6))
        shade = Image.new("RGBA", (BW, BH), (4, 6, 11, 0))
        shade.putalpha(grad.resize((BW, BH)))
        base.alpha_composite(shade)
        return base

    def _cast_layers(self, cast_ids: list[str]):
        """[(shadow_img, (x, y)), ...], [(cast_img, px, py, phase), ...] in slot order."""
        shadows, casts = [], []
        cast_ids = [c for c in cast_ids if c in self.cast_meta][:5]
        n = len(cast_ids)
        if n:
            slots = CAST_SLOTS[n] if n in CAST_SLOTS else CAST_SLOTS[5]
            order = sorted(range(n), key=lambda i: slots[min(i, len(slots) - 1)])
            for j, (idx, xf) in enumerate(zip(order, slots)):
                cid = cast_ids[idx]
                meta = self.cast_meta[cid]
                im = Image.open(self.assets_dir / meta["file"]).convert("RGBA")
                fh = float(meta.get("figure_height") or 800.0)
                target = 690.0 if fh >= 620 else 440.0
                s = target / fh
                flip = xf < 0.5 and bool(meta.get("flip_allowed", True))
                if flip:
                    im = im.transpose(Image.FLIP_LEFT_RIGHT)
                    ax = im.width - float(meta["anchor"][0])
                else:
                    ax = float(meta["anchor"][0])
                ay = float(meta["anchor"][1])
                nw, nh = max(1, int(round(im.width * s))), max(1, int(round(im.height * s)))
                im2 = im.resize((nw, nh), Image.LANCZOS)
                px = int(round(xf * BW - ax * s))
                py = int(round(FEET_Y - ay * s))
                # soft ground shadow
                sw, sh = int(target * 0.95), int(target * 0.16)
                sh_im = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
                sd = ImageDraw.Draw(sh_im)
                sd.ellipse([0, 0, sw - 1, sh - 1], fill=(3, 4, 8, 165))
                sh_im = sh_im.filter(ImageFilter.GaussianBlur(max(2, sh // 5)))
                shadows.append((sh_im, (int(xf * BW - sw / 2), int(FEET_Y - sh * 0.55))))
                casts.append((im2, px, py, j * 1.7))
        return shadows, casts

    def _compose_base(self, bg_id: str, cast_ids: list[str]) -> Image.Image:
        base = self._bg_layer(bg_id)
        shadows, casts = self._cast_layers(cast_ids)
        for sh_im, pos in shadows:
            base.alpha_composite(sh_im, pos)
        for im2, px, py, _ph in casts:
            base.alpha_composite(im2, (px, py))
        return base.convert("RGB")

    def _shot_layers(self, bg_id, cast_ids):
        """Cached bg + separated cast layers for per-frame motion composition."""
        key = (bg_id, tuple(cast_ids))
        if key not in self._layer_cache:
            shadows, casts = self._cast_layers(cast_ids)
            self._layer_cache[key] = {"bg": self._bg_layer(bg_id),
                                      "shadows": shadows, "casts": casts}
        return self._layer_cache[key]

    def _build_shots(self):
        self._base_cache = {}
        self._layer_cache = {}
        self.shots = []   # dict t0,t1,bg,base,pan_phase
        plan_by_id = {b["id"]: b for b in self.plan["blocks"]}
        for bi, b in enumerate(self.blocks):
            pb = plan_by_id.get(b["id"], {})
            bgs = [x for x in pb.get("bgs", ["bg_galgenberg"]) if x in self.bg_ids] or ["bg_galgenberg"]
            cast_all = [x for x in pb.get("cast", []) if x in self.cast_meta]
            sents = b["sentences"]
            if len(cast_all) > 4:
                n_shots = max(len(bgs), int(math.ceil(len(cast_all) / 4)))
                cast_groups = _split_even(cast_all, n_shots)
                bg_for = [bgs[i % len(bgs)] for i in range(n_shots)]
            else:
                n_shots = max(1, len(bgs))
                cast_groups = [cast_all] * n_shots
                bg_for = bgs[:n_shots] if len(bgs) >= n_shots else (bgs + [bgs[-1]] * (n_shots - len(bgs)))
            n_shots = min(n_shots, len(sents))
            if self.motion.get("enabled"):
                # motion mode: cut/zoom-change roughly every `shot_seconds`
                shot_sec = max(3.0, float(self.motion.get("shot_seconds", 8.0) or 8.0))
                block_dur = float(sents[-1]["t1"] - sents[0]["t0"])
                n_shots = min(len(sents), max(n_shots, int(math.ceil(block_dur / shot_sec))))
            if n_shots > len(bgs) and len(cast_all) > 4:
                groups = _split_by_weight([max(1, len(s["tokens"])) for s in sents], n_shots)
                bg_for = [bgs[i % len(bgs)] for i in range(n_shots)]
                cast_groups = _split_even(cast_all, n_shots)
            else:
                groups = _split_by_weight([max(1, len(s["tokens"])) for s in sents], n_shots)
            if len(groups) != n_shots:
                n_shots = len(groups)
                bg_for = (bgs * n_shots)[:n_shots]
                cast_groups = _split_even(cast_all, n_shots) if len(cast_all) > 4 else [cast_all] * n_shots
            # normalize bg/cast assignments to the final shot count
            # (motion subdivision may exceed len(bgs))
            bg_for = (bgs * int(math.ceil(n_shots / max(1, len(bgs)))))[:n_shots]
            if len(cast_all) > 4:
                cast_groups = _split_even(cast_all, n_shots)
            else:
                cast_groups = [cast_all] * n_shots
            # boundaries between shots at midpoint of gaps
            for k in range(n_shots):
                g = groups[k]
                first, last = sents[g[0]], sents[g[-1]]
                if k == 0:
                    t0 = max(0.0, first["t0"] - 0.45)
                else:
                    prev_last = sents[groups[k - 1][-1]]
                    t0 = (prev_last["t1"] + first["t0"]) / 2.0
                if k == n_shots - 1:
                    t1 = min(self.duration, last["t1"] + 0.45)
                else:
                    nxt_first = sents[groups[k + 1][0]]
                    t1 = (last["t1"] + nxt_first["t0"]) / 2.0
                self.shots.append({
                    "t0": t0, "t1": t1,
                    "bg": bg_for[k], "cast": cast_groups[k] if k < len(cast_groups) else [],
                    "base": None, "layers": None, "phase": 0.7 * len(self.shots),
                })
        # fill gaps between blocks (shouldn't be gaps, but be safe) and normalize order
        self.shots.sort(key=lambda s: s["t0"])
        for i in range(1, len(self.shots)):
            if self.shots[i]["t0"] < self.shots[i - 1]["t1"]:
                mid = (self.shots[i]["t0"] + self.shots[i - 1]["t1"]) / 2.0
                self.shots[i - 1]["t1"] = mid
                self.shots[i]["t0"] = mid
        self.shot_starts = [s["t0"] for s in self.shots]
        for s in self.shots:
            if self.motion.get("enabled"):
                s["layers"] = self._shot_layers(s["bg"], s["cast"])
            else:
                s["base"] = self._shot_for(s["bg"], s["cast"])

    # -- cards / labels ------------------------------------------------------
    def _build_cards(self):
        self.cards = []   # dict img(RGBA), t0,t1, x,y
        plan_by_id = {b["id"]: b for b in self.plan["blocks"]}
        start_card = 0.35
        for bi, b in enumerate(self.blocks):
            pb = plan_by_id.get(b["id"], {})
            cards = pb.get("cards") or []
            if not cards:
                continue
            bt0 = b["sentences"][0]["t0"]
            bt1 = b["sentences"][-1]["t1"]
            n = len(cards)
            dur = 3.1
            if n == 1:
                times = [bt0 + 0.6]
            else:
                span = max(0.0, (bt1 - bt0) - dur - 0.6)
                times = [bt0 + 0.6 + span * i / (n - 1) for i in range(n)]
            # never draw a block display card on top of a chapter/title card
            cc_spans = [(c["t0"], c["t1"]) for c in getattr(self, "chapter_cards", [])]
            for txt, tt in zip(cards, times):
                tt = max(0.3, min(tt, self.duration - dur - 0.2))
                for c0, c1 in cc_spans:
                    if tt < c1 and tt + dur > c0:
                        tt = c1 + 0.25
                tt = max(0.3, min(tt, self.duration - dur - 0.2))
                img = self._render_card(txt)
                self.cards.append({"img": img, "t0": tt, "t1": tt + dur,
                                   "x": (W - img.width) // 2, "y": 250})
        self.cards.sort(key=lambda c: c["t0"])
        # avoid overlapping cards: trim previous end
        for i in range(len(self.cards) - 1):
            if self.cards[i]["t1"] > self.cards[i + 1]["t0"] - 0.05:
                self.cards[i]["t1"] = max(self.cards[i]["t0"] + 0.4, self.cards[i + 1]["t0"] - 0.05)

    def _render_card(self, text: str) -> Image.Image:
        """Center display card (uppercase for short German labels, letterspaced)."""
        size = 92
        if len(text) > 22:
            size = 58
        elif len(text) > 12:
            size = 70
        f = _font("bold", size)
        spaced = " ".join(list(text.replace(" ", "  "))) if len(text) <= 24 else text
        tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        tw = int(tmp.textlength(spaced, font=f))
        w = min(W - 160, tw + 180)
        h = size + 110
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=18, fill=(8, 10, 16, 120))
        # thin amber rules
        d.rectangle([70, 28, 70 + int((w - 140) * 0.42), 30], fill=(245, 165, 36, 200))
        d.rectangle([w - 70 - int((w - 140) * 0.42), h - 30, w - 70, h - 28], fill=(245, 165, 36, 200))
        tx = (w - tw) / 2.0
        d.text((tx, h / 2 - size * 0.68), spaced, font=f, fill=(240, 233, 216, 255),
               stroke_width=3, stroke_fill=(6, 8, 13, 220))
        return img

    def _build_labels(self):
        # chapter label strip top-left + chapter opening title card
        self.labels = []
        self.chapter_cards = []
        plan_ch = {c["id"]: c for c in self.plan["chapters"]}
        seen = set()
        for b in self.blocks:
            ch = b["chapter"]
            t0 = b["sentences"][0]["t0"]
            if ch in seen:
                continue
            seen.add(ch)
            c = plan_ch.get(ch, {"num": "00", "title": ""})
            txt = f"{c['num']} · {c['title']}"
            brand = "V E R L O R E N E   B E R U F E"
            f1, f2 = _font("bold", 22), _font("bold", 28)
            tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
            pad = 14
            tw = int(max(tmp.textlength(brand, font=f1), tmp.textlength(txt, font=f2))) + 2 * pad
            img = Image.new("RGBA", (tw, 82), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.rounded_rectangle([0, 0, tw - 1, 81], radius=10, fill=(6, 8, 13, 110))
            d.text((pad, 8), brand, font=f1, fill=(245, 165, 36, 235))
            d.text((pad, 40), txt, font=f2, fill=(240, 233, 216, 240))
            self.labels.append({"img": img, "t0": t0, "chapter": ch})
            # opening card
            if ch == self.blocks[0]["chapter"]:
                card = self._render_title_card()
            else:
                card = self._render_chapter_card(c)
            self.chapter_cards.append({"img": card, "t0": max(0.0, t0 - 0.55), "t1": t0 + 2.9,
                                       "x": (W - card.width) // 2, "y": 300})

    def _render_title_card(self) -> Image.Image:
        w, h = 1500, 430
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=22, fill=(8, 10, 16, 150))
        f1, f2, f3 = _font("bold", 40), _font("bold", 78), _font("reg", 34)
        d.text(((w - d.textlength("V E R L O R E N E   B E R U F E", font=f1)) / 2, 26),
               "V E R L O R E N E   B E R U F E", font=f1, fill=(245, 165, 36, 255))
        title = self.plan.get("subtitle", "HENKER / SCHARFRICHTER")
        d.text(((w - d.textlength(title, font=f2)) / 2, 112), title, font=f2,
               fill=(240, 233, 216, 255), stroke_width=4, stroke_fill=(6, 8, 13, 230))
        d.rectangle([w * 0.30, 228, w * 0.70, 231], fill=(245, 165, 36, 220))
        sub = "Du hättest im Mittelalter kein Henker sein wollen"
        f3s = f3
        while d.textlength(sub, font=f3s) > w - 120 and f3s.size > 22:
            f3s = _font("reg", f3s.size - 2)
        d.text(((w - d.textlength(sub, font=f3s)) / 2, 262), sub, font=f3s, fill=(240, 233, 216, 235))
        d.text(((w - d.textlength("Episodenfilm · 1. Folge", font=f3)) / 2, 340),
               "Episodenfilm · 1. Folge", font=f3, fill=(125, 211, 252, 210))
        return img

    def _render_chapter_card(self, c) -> Image.Image:
        w, h = 1300, 250
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=16, fill=(8, 10, 16, 140))
        f1, f2 = _font("bold", 34), _font("bold", 74)
        lab = f"KAPITEL {c['num']}"
        d.text(((w - d.textlength(lab, font=f1)) / 2, 36), lab, font=f1, fill=(245, 165, 36, 240))
        title = c["title"].upper()
        f2s = f2
        while d.textlength(title, font=f2s) > w - 90 and f2s.size > 40:
            f2s = _font("bold", f2s.size - 2)
        d.text(((w - d.textlength(title, font=f2s)) / 2, 92), title, font=f2s, fill=(240, 233, 216, 250),
               stroke_width=4, stroke_fill=(6, 8, 13, 230))
        return img


# ---------------------------------------------------------------------------
# subtitles: layout + single active sentence + word-by-word karaoke
# ---------------------------------------------------------------------------
SUB_MAXW = 1620
SUB_COL_DONE = PAL["amber"]
SUB_COL_CUR = PAL["amber_hi"]
SUB_COL_TODO = PAL["paper"]
SUB_TOLERANCE = 0.0


def layout_subtitle(text: str, tokens: list[dict]):
    """Returns dict(size, font, lines=[(y, [(token_idx, x, w)])], panel=(x0,y0,x1,y1))."""
    toks = [t["w"] for t in tokens]
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))

    def line_w(ws, font, space):
        return sum(probe.textlength(w, font=font) for w in ws) + space * max(0, len(ws) - 1)

    chosen = None
    for size in (54, 50, 46, 42, 38):
        font = _font("bold", size)
        space = probe.textlength(" ", font=font) + 2
        full = line_w(toks, font, space)
        if full <= SUB_MAXW:
            chosen = (size, font, space, [list(range(len(toks)))])
            break
        # try balanced 2-line split
        best = None
        for k in range(1, len(toks)):
            w1 = line_w(toks[:k], font, space)
            w2 = line_w(toks[k:], font, space)
            if w1 <= SUB_MAXW and w2 <= SUB_MAXW:
                score = abs(w1 - w2)
                if best is None or score < best[0]:
                    best = (score, [list(range(k)), list(range(k, len(toks)))])
        if best:
            chosen = (size, font, space, best[1])
            break
    if chosen is None:
        size = 36
        font = _font("bold", size)
        space = probe.textlength(" ", font=font) + 2
        lines, cur, cw = [], [], 0.0
        for i, w in enumerate(toks):
            tw = probe.textlength(w, font=font)
            if cur and cw + space + tw > SUB_MAXW:
                lines.append(cur)
                cur, cw = [i], tw
            else:
                cw = cw + (space if cur else 0) + tw
                cur.append(i)
        if cur:
            lines.append(cur)
        chosen = (size, font, space, lines)

    size, font, space, lines = chosen
    ascent, descent = font.getmetrics()
    line_h = int((ascent + descent) * 1.18)
    pad_x, pad_y = 34, 20
    # compute widths
    line_widths = [line_w([toks[i] for i in ln], font, space) for ln in lines]
    block_w = int(max(line_widths)) + 2 * pad_x
    block_h = line_h * len(lines) + 2 * pad_y
    x0 = int((W - block_w) / 2)
    y_bottom = H - 34
    y0 = y_bottom - block_h
    panel = (x0, y0, x0 + block_w, y_bottom)
    layout_lines = []
    for li, ln in enumerate(lines):
        lw = line_widths[li]
        x = x0 + (block_w - lw) / 2.0
        y = y0 + pad_y + li * line_h
        items = []
        for i in ln:
            tw = probe.textlength(toks[i], font=font)
            items.append((i, x, tw))
            x += tw + space
        layout_lines.append((y, items))
    return {"size": size, "font": font, "lines": layout_lines, "panel": panel}


def _fade_img(img: Image.Image, k: float) -> Image.Image:
    if k >= 0.999:
        return img
    a = img.getchannel("A").point(lambda v: int(v * k))
    out = img.copy()
    out.putalpha(a)
    return out


class Subtitles:
    def __init__(self, sentences: list[dict], duration: float):
        self.duration = duration
        self.items = []
        n = len(sentences)
        for i, s in enumerate(sentences):
            tokens = s["tokens"]
            if not tokens:
                continue
            nxt_t0 = sentences[i + 1]["t0"] if i + 1 < n else duration
            # strictly disjoint visibility window: never overlaps next sentence
            v0 = max(0.0, s["t0"] - 0.04)
            v1 = min(s["t1"] + 0.14, nxt_t0 - 0.04)
            if i > 0:
                pq1 = self.items[-1]["v1"]
                if v0 < pq1 + 0.02:
                    v0 = pq1 + 0.02
            if v1 <= v0:
                v1 = v0 + 0.01
            lay = layout_subtitle(s["text"], tokens)
            frags = []
            for (y, items) in lay["lines"]:
                for (ti, x, tw) in items:
                    frags.append((ti, x, y, tw))
            self.items.append({"v0": v0, "v1": v1, "tokens": tokens, "lay": lay, "frags": frags,
                               "t0": s["t0"], "last": i == n - 1})
        # verify strict non-overlap
        for a, b in zip(self.items, self.items[1:]):
            if a["v1"] > b["v0"] + 1e-9:
                raise SystemExit(f"subtitle overlap window: {a['v1']} > {b['v0']}")
        self.v0s = [it["v0"] for it in self.items]

    def active(self, t: float):
        i = bisect.bisect_right(self.v0s, t) - 1
        if i < 0:
            return None
        it = self.items[i]
        if t <= it["v1"]:
            return it
        return None

    def draw(self, frame: Image.Image, t: float):
        it = self.active(t)
        if it is None:
            return
        k_in = min(1.0, (t - it["v0"]) / 0.07) if t - it["v0"] < 0.07 else 1.0
        k_out = min(1.0, (it["v1"] - t) / 0.09) if it["v1"] - t < 0.09 else 1.0
        alpha = max(0.0, min(k_in, k_out))
        if alpha <= 0.01:
            return
        tokens = it["tokens"]
        # current word = last token whose t0 <= t+epsilon
        cur = -1
        for idx, tk in enumerate(tokens):
            if tk["t0"] <= t + 1e-4:
                cur = idx
            else:
                break
        x0, y0, x1, y1 = it["lay"]["panel"]
        box = (max(0, x0 - 12), max(0, y0 - 12), min(W, x1 + 12), min(H, y1 + 12))
        region = frame.crop(box).convert("RGBA")
        ov = Image.new("RGBA", region.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        d.rounded_rectangle([x0 - box[0], y0 - box[1], x1 - box[0], y1 - box[1]], radius=16,
                            fill=(7, 9, 15, int(160 * alpha)))
        font = it["lay"]["font"]
        stroke = max(4, int(round(it["lay"]["size"] * 0.09)))
        for (ti, x, y, tw) in it["frags"]:
            if ti < cur:
                col = SUB_COL_DONE
            elif ti == cur:
                col = SUB_COL_CUR
            else:
                col = SUB_COL_TODO
            d.text((x - box[0], y - box[1]), tokens[ti]["w"], font=font,
                   fill=(col[0], col[1], col[2], int(255 * alpha)),
                   stroke_width=stroke, stroke_fill=(5, 7, 11, int(238 * alpha)))
        frame.paste(Image.alpha_composite(region, ov).convert("RGB"), (box[0], box[1]))


# ---------------------------------------------------------------------------
# frame renderer
# ---------------------------------------------------------------------------
class Renderer:
    def __init__(self, plan_path: Path, words_path: Path, assets_dir: Path):
        self.plan = json.loads(plan_path.read_text(encoding="utf-8"))
        self.words = json.loads(words_path.read_text(encoding="utf-8"))
        self.reg = ensure_assets(assets_dir)
        self.scene = Scene(self.plan, self.words, self.reg, assets_dir)
        self.subs = Subtitles(self.scene.sentences, self.scene.duration)
        self.duration = self.scene.duration
        self.total_frames = int(round(self.duration * FPS))
        self.shot_starts = self.scene.shot_starts
        self._fade_cache = {}
        self.motion = self.scene.motion or {}
        self._fog = _make_fog_sprite() if self.motion.get("enabled") and self.motion.get("fog", True) else None

    def _draw_particles(self, frame: Image.Image, si: int, t: float, kind: str):
        """Deterministic snow (falling) / ember dust (rising) overlay."""
        n = 64 if kind == "snow" else 40
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        for i in range(n):
            h1 = _hash01(si * 7919 + i * 131 + 3)
            h2 = _hash01(si * 104729 + i * 137 + 7)
            h3 = _hash01(i * 17 + si * 31 + 99)
            if kind == "snow":
                x = (h1 * W + t * (6.0 + 12.0 * h2) + 14.0 * math.sin(t * 0.6 + i * 1.7)) % W
                y = (h2 * H + t * (22.0 + 30.0 * h3)) % H
                r = 1 + int(2.0 * h3)
                b = 175 + int(70 * h1)
                col = (min(255, b - 15), min(255, b + 5), 255, 150 + int(80 * h2))
            else:
                x = (h1 * W + t * (3.0 + 6.0 * h2) + 10.0 * math.sin(t * 0.8 + i * 2.1)) % W
                y = (h2 * H - t * (8.0 + 14.0 * h3)) % H
                r = 1 + int(1.5 * h3)
                fl = 0.55 + 0.45 * (0.5 + 0.5 * math.sin(t * 3.1 + i * 2.3))
                col = (int(245 * fl), int(165 * fl), int(60 * fl), int(200 * fl))
            d.ellipse([x - r, y - r, x + r, y + r], fill=col)
        frame.paste(ov, (0, 0), ov)

    def _shot_frame(self, si: int, t: float, s) -> Image.Image:
        u = (t - s["t0"]) / max(0.1, s["t1"] - s["t0"])
        u = max(0.0, min(1.0, u))
        ph = s["phase"]
        if not self.motion.get("enabled") or s.get("layers") is None:
            base = s["base"]
            # slow pan window inside BW×BH
            span_x = BW - W
            span_y = BH - H
            dx = span_x / 2.0 + (span_x / 2.0 - 12) * math.sin(ph + u * 1.3)
            dy = span_y / 2.0 + (span_y / 2.0 - 8) * math.sin(ph * 0.6 + u * 0.9)
            x = int(round(min(span_x, max(0.0, dx))))
            y = int(round(min(span_y, max(0.0, dy))))
            return base.crop((x, y, x + W, y + H))
        # --- motion composition: bg + ground shadows + bobbing/swaying cast ---
        layers = s["layers"]
        big = layers["bg"].copy()
        for sh_im, pos in layers["shadows"]:
            big.alpha_composite(sh_im, pos)
        bob_px = float(self.motion.get("bob_px", 3.0) or 3.0)
        for im2, px, py, cph in layers["casts"]:
            dy_b = int(round(bob_px * math.sin(2 * math.pi * t / 2.6 + cph)
                             + 0.4 * bob_px * math.sin(2 * math.pi * t / 0.9 + cph * 2.0)))
            dx_b = int(round(0.7 * bob_px * math.sin(2 * math.pi * t / 3.4 + cph * 1.3)))
            big.alpha_composite(im2, (px + dx_b, py + dy_b))
        if self._fog is not None:
            fy = int(BH * 0.60 + 12 * math.sin(t * 0.11 + si * 1.7))
            big.alpha_composite(self._fog, (0, fy))
        # --- alternating push-in / pull-out zoom with drifting pan center ---
        zoom_amt = float(self.motion.get("zoom", 0.10) or 0.10)
        e = _smoothstep(u)
        if si % 2 == 0:
            zoom = 1.0 + zoom_amt * e
        else:
            zoom = 1.0 + zoom_amt * (1.0 - e)
        cw = max(W, int(round(BW / zoom)))
        ch = max(H, int(round(BH / zoom)))
        cx = BW / 2.0 + 0.85 * ((BW - cw) / 2.0) * math.sin(ph + u * 1.3)
        cy = BH / 2.0 + 0.85 * ((BH - ch) / 2.0) * math.sin(ph * 0.6 + u * 0.9)
        x0 = int(round(min(BW - cw, max(0.0, cx - cw / 2.0))))
        y0 = int(round(min(BH - ch, max(0.0, cy - ch / 2.0))))
        frame = big.convert("RGB").crop((x0, y0, x0 + cw, y0 + ch))
        if frame.size != (W, H):
            frame = frame.resize((W, H), Image.BILINEAR)
        if self.motion.get("particles", True):
            self._draw_particles(frame, si, t, _particle_kind(s["bg"]))
        return frame

    def _scene_frame(self, t: float) -> Image.Image:
        shots = self.scene.shots
        i = bisect.bisect_right(self.shot_starts, t) - 1
        i = max(0, min(len(shots) - 1, i))
        s = shots[i]
        cur = self._shot_frame(i, t, s)
        # crossfade with previous shot right after boundary
        xf = 0.45
        if i > 0 and t < s["t0"] + xf:
            p = (t - s["t0"]) / xf
            p = max(0.0, min(1.0, p))
            p = p * p * (3 - 2 * p)
            prev = self._shot_frame(i - 1, t, shots[i - 1])
            cur = Image.blend(prev, cur, p)
        elif i + 1 < len(shots) and t > s["t1"] - xf / 2:
            p = (t - (s["t1"] - xf / 2)) / xf
            p = max(0.0, min(1.0, p * 0.5))
            nxt = self._shot_frame(i + 1, t, shots[i + 1])
            cur = Image.blend(cur, nxt, p)
        return cur

    def _overlay_strip(self, frame: Image.Image, img: Image.Image, x: int, y: int, k: float):
        if k <= 0.01:
            return
        im = _fade_img(img, min(1.0, k))
        frame.paste(im, (x, y), im)

    def frame(self, t: float) -> Image.Image:
        frame = self._scene_frame(t)
        # persistent chapter label (top-left) — hidden while an opening card is on screen
        in_card = any(c["t0"] <= t <= c["t1"] for c in self.scene.chapter_cards)
        lab = None
        if not in_card:
            for l in self.scene.labels:
                if l["t0"] - 0.3 <= t:
                    lab = l
        if lab is not None:
            self._overlay_strip(frame, lab["img"], 64, 44, 1.0)
        # chapter opening cards
        for c in self.scene.chapter_cards:
            if c["t0"] <= t <= c["t1"]:
                k = 1.0
                if t - c["t0"] < 0.45:
                    k = (t - c["t0"]) / 0.45
                if c["t1"] - t < 0.45:
                    k = min(k, (c["t1"] - t) / 0.45)
                self._overlay_strip(frame, c["img"], c["x"], c["y"], k)
        # block display cards
        for c in self.scene.cards:
            if c["t0"] <= t <= c["t1"]:
                k = 1.0
                if t - c["t0"] < 0.35:
                    k = (t - c["t0"]) / 0.35
                if c["t1"] - t < 0.35:
                    k = min(k, (c["t1"] - t) / 0.35)
                self._overlay_strip(frame, c["img"], c["x"], c["y"], k)
        # subtitles (max one active sentence)
        self.subs.draw(frame, t)
        # end card / fade out
        if t > self.duration - 1.1:
            a = max(0.0, min(1.0, (self.duration - t) / 1.1))
            if a < 0.999:
                arr = np.asarray(frame, dtype=np.float32) * a
                frame = Image.fromarray(arr.astype(np.uint8), "RGB")
        return frame


# ---------------------------------------------------------------------------
# encoding
# ---------------------------------------------------------------------------
def _ffmpeg_bin():
    p = shutil.which("ffmpeg")
    if not p:
        raise SystemExit("ffmpeg not found")
    return p


def encode_segment(renderer: Renderer, out_path: Path, seg: int, nseg: int, renderer_opts=None):
    total = renderer.total_frames
    f0 = total * (seg - 1) // nseg
    f1 = total * seg // nseg
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [_ffmpeg_bin(), "-v", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", "-an", str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    log_every = 600
    for fi in range(f0, f1):
        t = fi / FPS
        img = renderer.frame(t)
        proc.stdin.write(img.tobytes())
        if (fi - f0) % log_every == 0:
            print(f"  seg {seg}/{nseg}: frame {fi - f0}/{f1 - f0} (t={t:.1f}s)", flush=True)
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        raise SystemExit(f"ffmpeg failed for segment {seg} (rc={rc})")
    print(f"segment {seg}/{nseg} done: frames {f0}–{f1} -> {out_path}", flush=True)


def concat_and_mux(part_paths: list[Path], audio_path: Path, out_path: Path):
    work = out_path.parent
    lst = work / "concat.txt"
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in part_paths), encoding="utf-8")
    video = work / "video_only.mp4"
    subprocess.run([_ffmpeg_bin(), "-v", "error", "-y", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(video)], check=True)
    subprocess.run([_ffmpeg_bin(), "-v", "error", "-y", "-i", str(video), "-i", str(audio_path),
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    "-map", "0:v:0", "-map", "1:a:0", "-shortest", "-movflags", "+faststart",
                    str(out_path)], check=True)
    print(f"final: {out_path} ({out_path.stat().st_size / 1e6:.1f} MB)", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--words", required=True)
    ap.add_argument("--audio", default=None, help="full narration wav (needed for final mux)")
    ap.add_argument("--assets", default=str(ASSETS_DIR))
    ap.add_argument("--out", default="out")
    ap.add_argument("--name", default=None, help="output basename (default: episode)")
    ap.add_argument("--workers", type=int, default=1, help="parallel segment processes")
    ap.add_argument("--segments", type=int, default=0, help="render only segment k of N (for matrix jobs)")
    ap.add_argument("--segment", type=int, default=0, help="1-based segment index")
    ap.add_argument("--still", default="", help="comma separated times -> PNG stills, no video")
    ap.add_argument("--still-dir", default="/tmp/stills")
    ap.add_argument("--no-mux", action="store_true")
    a = ap.parse_args()

    plan_path = Path(a.plan)
    words_path = Path(a.words)
    assets_dir = Path(a.assets)
    if not plan_path.is_absolute():
        plan_path = HERE / plan_path
    if not words_path.is_absolute():
        words_path = HERE / words_path

    if a.still:
        r = Renderer(plan_path, words_path, assets_dir)
        od = Path(a.still_dir)
        od.mkdir(parents=True, exist_ok=True)
        for ts in a.still.split(","):
            t = float(ts)
            img = r.frame(t)
            p = od / f"still_{t:07.2f}.png"
            img.save(p)
            print("still", p, flush=True)
        return 0

    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    ep = json.loads(plan_path.read_text(encoding="utf-8")).get("episode", "ep")
    name = a.name or f"{ep}_henker"

    if a.segments and a.segment:
        r = Renderer(plan_path, words_path, assets_dir)
        seg_out = out_dir / f"{name}_part{a.segment:02d}.mp4"
        encode_segment(r, seg_out, a.segment, a.segments)
        return 0

    # full render, optionally in parallel workers
    nseg = max(1, a.workers)
    parts = []
    if nseg == 1:
        r = Renderer(plan_path, words_path, assets_dir)
        final = out_dir / f"{name}_video.mp4"
        encode_segment(r, final, 1, 1)
        video_only = final
    else:
        # build missing assets once in the parent before spawning workers (avoids 4 processes
        # writing the same PNG files at the same time)
        ensure_assets(assets_dir)
        procs = []
        for k in range(1, nseg + 1):
            p = out_dir / f"{name}_part{k:02d}.mp4"
            parts.append(p)
            cmd = [sys.executable, str(Path(__file__).resolve()), "--plan", str(plan_path),
                   "--words", str(words_path), "--assets", str(assets_dir), "--out", str(out_dir),
                   "--name", name, "--segments", str(nseg), "--segment", str(k)]
            procs.append(subprocess.Popen(cmd))
        rcs = [p.wait() for p in procs]
        if any(rc != 0 for rc in rcs):
            raise SystemExit(f"worker failed: {rcs}")
        lst = out_dir / "concat.txt"
        lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
        video_only = out_dir / f"{name}_video.mp4"
        subprocess.run([_ffmpeg_bin(), "-v", "error", "-y", "-f", "concat", "-safe", "0",
                        "-i", str(lst), "-c", "copy", str(video_only)], check=True)
        print(f"concat video: {video_only}", flush=True)
    if a.audio and not a.no_mux:
        audio = Path(a.audio)
        if not audio.is_absolute():
            audio = HERE / audio
        final_mp4 = out_dir / f"{name}.mp4"
        subprocess.run([_ffmpeg_bin(), "-v", "error", "-y", "-i", str(video_only), "-i", str(audio),
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                        "-map", "0:v:0", "-map", "1:a:0", "-shortest", "-movflags", "+faststart",
                        str(final_mp4)], check=True)
        print(f"final: {final_mp4} ({final_mp4.stat().st_size / 1e6:.1f} MB)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
