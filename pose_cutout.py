#!/usr/bin/env python3
"""Prepare AI pose images for the stop-motion renderer (pose_series_test.py).

For each Flow t2i image (white background, whole figure WITH the sword in hand):
  1. rembg/U2Net cutout (keeps the full figure + sword; no scripted transforms),
  2. normalize onto the shared 756x1344 canvas: uniform scale (hat-to-feet
     height ~1150 px, width capped at 726 px so the whole sword fits), foot
     baseline at y=1248, bbox centred at x=380.
Run locally only (needs rembg, U2Net model); the server only consumes the PNGs:
  python3 pose_cutout.py --src /tmp/opencode/poses2 --out poses_norm
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image
from rembg import remove

CW, CH = 756, 1344
BASE_Y = 1248
TARGET_H = 1150
MAX_W = 726
CX = 380


def normalize(rgba: Image.Image) -> Image.Image:
    alpha = np.asarray(rgba.getchannel("A"))
    ys, xs = np.where(alpha > 40)
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    fig = rgba.crop(box)
    bw, bh = fig.size
    scale = min(TARGET_H / bh, MAX_W / bw)
    nw, nh = max(1, int(round(bw * scale))), max(1, int(round(bh * scale)))
    fig = fig.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))
    x0 = int(round(CX - nw / 2))
    y0 = BASE_Y - nh
    canvas.alpha_composite(fig, (x0, y0))
    return canvas


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--names", default="walk1,walk2,walk3,walk4,stand,present,bow")
    ap.add_argument("--prefix", default="pose_")
    args = ap.parse_args()
    src, out = Path(args.src), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name in args.names.split(","):
        name = name.strip()
        if not name:
            continue
        f = None
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            cand = src / f"{name}{ext}"
            if cand.exists():
                f = cand
                break
        if f is None:
            print(f"missing: {name}")
            continue
        rgba = remove(Image.open(f).convert("RGB"))
        norm = normalize(rgba)
        dst = out / f"{args.prefix}{name}.png"
        norm.save(dst)
        print(f"{f.name} -> {dst} {norm.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
