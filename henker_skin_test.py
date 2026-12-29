#!/usr/bin/env python3
"""VB001 Henker — soft-skinning articulated test (v2 of henker_rig_test.py).

Replaces rigid capsule pieces (visible seams/discs at joints) with linear
blend skinning: per-pixel weights from distance to the same skeleton bones,
spatially blurred so neighbouring bones blend across joints. Inverse warp per
frame in numpy: each output pixel samples every bone's inverse transform,
weights are re-sampled at the candidate source positions, and the source
position is the weighted blend. The sword stays a separate rigid prop
parented to the near wrist (drawn under a re-pasted hand patch so the fist
wraps the grip). Everything else (segments, poses, bg, branches, snow,
subtitles) is inherited from henker_rig_test.RigRenderer unchanged.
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

import anim_lab as A
import berufe_lang as B
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from henker_rig_test import J, SEG_GROUPS, SHADOW_SHAVE_Y, SWORD_GRIP_SRC, RigRenderer

PAD = 210  # half-resolution pad (was 420 at full res)


def _rot_apply(xs, ys, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return xs * c + ys * s, -xs * s + ys * c


def _bilinear(img, xs, ys):
    """img: (H,W) or (H,W,C) float32. xs/ys float arrays. Returns sampled values."""
    h, w = img.shape[:2]
    x0 = np.clip(np.floor(xs).astype(np.int32), 0, w - 2)
    y0 = np.clip(np.floor(ys).astype(np.int32), 0, h - 2)
    wx = np.clip(xs - x0, 0, 1)
    wy = np.clip(ys - y0, 0, 1)
    if img.ndim == 3:
        wx = wx[..., None]; wy = wy[..., None]
    return (img[y0, x0] * (1 - wx) * (1 - wy) + img[y0, x0 + 1] * wx * (1 - wy)
            + img[y0 + 1, x0] * (1 - wx) * wy + img[y0 + 1, x0 + 1] * wx * wy)


class SkinRig:
    # bones defined in _init (scaled coords), sigma halved with the geometry

    S = 0.5  # skinning is computed at half resolution (4x cheaper), upscaled by the renderer

    def __init__(self, assets_dir: Path):
        src = Image.open(assets_dir / "layered_henker_rig.png").convert("RGBA")
        src = src.resize((int(round(src.width * self.S)), int(round(src.height * self.S))), Image.LANCZOS)
        arr = np.asarray(src).astype(np.float32)
        arr[int(SHADOW_SHAVE_Y * self.S):, :, 3] = 0
        self.arr = arr
        h, w = arr.shape[:2]
        self.h, self.w = h, w
        self.J = {k: (v[0] * self.S, v[1] * self.S) for k, v in J.items()}
        ys, xs = np.mgrid[0:h, 0:w]
        pts_x, pts_y = xs.astype(np.float32), ys.astype(np.float32)
        self.BONES = [
            ("torso", (375, 315), (380, 700), 125),
            ("head", (370, 235), (370, 235), 105),
            ("up_n", J["sh_n"], J["el_n"], 60),
            ("fore_n", J["el_n"], (205, 760), 50),
            ("up_f", J["sh_f"], J["el_f"], 60),
            ("fore_f", J["el_f"], (555, 705), 50),
            ("shin_n", J["knee_n"], J["ank_n"], 56),
            ("shin_f", J["knee_f"], J["ank_f"], 58),
        ]
        self.BONES = [(n, (a[0] * self.S, a[1] * self.S), (b[0] * self.S, b[1] * self.S), s * self.S)
                      for n, a, b, s in self.BONES]
        scores = []
        for _name, a, b, sigma in self.BONES:
            ax, ay = float(a[0]), float(a[1])
            bx, by = float(b[0]), float(b[1])
            vx, vy = bx - ax, by - ay
            denom = vx * vx + vy * vy
            if denom < 1e-6:
                d2 = (pts_x - ax) ** 2 + (pts_y - ay) ** 2
            else:
                t = np.clip(((pts_x - ax) * vx + (pts_y - ay) * vy) / denom, 0, 1)
                d2 = (pts_x - (ax + t * vx)) ** 2 + (pts_y - (ay + t * vy)) ** 2
            scores.append(np.exp(-d2 / (sigma * sigma)).astype(np.float32))
        scores = np.stack(scores)
        scores /= np.maximum(scores.sum(axis=0, keepdims=True), 1e-6)
        # spatial blur -> smooth blend zones across joints (two passes)
        blurred = []
        for ch in scores:
            im = Image.fromarray((ch * 255).astype(np.uint8), "L")
            im = im.filter(ImageFilter.GaussianBlur(6)).filter(ImageFilter.GaussianBlur(5))
            blurred.append(np.asarray(im).astype(np.float32) / 255.0)
        Wm = np.stack(blurred)
        Wm /= np.maximum(Wm.sum(axis=0, keepdims=True), 1e-6)
        self.weights = Wm.astype(np.float32)          # (bones, H, W)
        alpha = arr[:, :, 3]
        ys2, xs2 = np.where(alpha > 20)
        m = 45
        self.region = (max(0, xs2.min() - m), max(0, ys2.min() - m),
                       min(w, xs2.max() + m), min(h, ys2.max() + m))
        # sword on a centre-pivot big canvas (same as rig test)
        sw = Image.open(assets_dir / "layered_sword.png").convert("RGBA")
        bbox = sw.getchannel("A").getbbox()
        sw = sw.crop(bbox)
        gx, gy = SWORD_GRIP_SRC[0] - bbox[0], SWORD_GRIP_SRC[1] - bbox[1]
        target_h = 660
        scale = target_h / sw.height
        sw = sw.resize((max(1, int(round(sw.width * scale))), target_h), Image.LANCZOS)
        SS = 1500
        self.sword = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
        self.sword.alpha_composite(sw, (SS // 2 - int(round(gx * scale)), SS // 2 - int(round(gy * scale))))
        self.sword_c = SS // 2

    def _bone_inverse(self, name, px, py, pose, fk):
        """Source position for output point (px,py) under bone `name`'s inverse."""
        def rot_about(qx, qy, cx, cy, deg):
            rx, ry = _rot_apply(qx - cx, qy - cy, deg)
            return rx + cx, ry + cy
        if name == "torso":
            return px, py
        Js = self.J
        if name == "head":
            return rot_about(px, py, Js["neck"][0], Js["neck"][1], -pose["head"])
        if name == "shin_n":
            return rot_about(px, py, Js["knee_n"][0], Js["knee_n"][1], -pose["shin_n"])
        if name == "shin_f":
            return rot_about(px, py, Js["knee_f"][0], Js["knee_f"][1], -pose["shin_f"])
        if name == "up_n":
            return rot_about(px, py, Js["sh_n"][0], Js["sh_n"][1], -pose["up_n"])
        if name == "up_f":
            return rot_about(px, py, Js["sh_f"][0], Js["sh_f"][1], -pose["up_f"])
        if name == "fore_n":
            ex, ey = fk["el_n_new"]
            sx, sy = rot_about(px, py, ex, ey, -(pose["up_n"] + pose["fore_n"]))
            return sx + (Js["el_n"][0] - ex), sy + (Js["el_n"][1] - ey)
        if name == "fore_f":
            ex, ey = fk["el_f_new"]
            sx, sy = rot_about(px, py, ex, ey, -(pose["up_f"] + pose["fore_f"]))
            return sx + (Js["el_f"][0] - ex), sy + (Js["el_f"][1] - ey)
        raise KeyError(name)

    def compose(self, pose: dict) -> Image.Image:
        # FK elbow/wrist positions (original coords) — mirrors rig test
        def rot_pt(p, c, deg):
            rx, ry = _rot_apply(np.array([p[0] - c[0]], dtype=np.float32),
                                np.array([p[1] - c[1]], dtype=np.float32), deg)
            return (c[0] + float(rx[0]), c[1] + float(ry[0]))
        Js = self.J
        el_n_new = rot_pt(Js["el_n"], Js["sh_n"], pose["up_n"])
        el_f_new = rot_pt(Js["el_f"], Js["sh_f"], pose["up_f"])
        wr_n = Js["wr_n"]
        wrist = rot_pt(wr_n, Js["el_n"], pose["up_n"] + pose["fore_n"])
        wrist = (wrist[0] + el_n_new[0] - Js["el_n"][0], wrist[1] + el_n_new[1] - Js["el_n"][1])
        fk = {"el_n_new": el_n_new, "el_f_new": el_f_new}

        x0, y0, x1, y1 = self.region
        gy, gx = np.mgrid[y0:y1, x0:x1]
        px = gx.astype(np.float32); py = gy.astype(np.float32)
        cands = []
        num_x = np.zeros_like(px); num_y = np.zeros_like(py); wsum = np.zeros_like(px)
        for bi, (name, _a, _b, _s) in enumerate(self.BONES):
            sx, sy = self._bone_inverse(name, px, py, pose, fk)
            cands.append((sx, sy))
            wgt = _bilinear(self.weights[bi], sx, sy)
            wsum += wgt
            num_x += wgt * sx
            num_y += wgt * sy
        ok = wsum > 1e-6
        src_x = np.where(ok, num_x / np.maximum(wsum, 1e-6), px)
        src_y = np.where(ok, num_y / np.maximum(wsum, 1e-6), py)
        # one refinement iteration: re-sample weights at the estimated source,
        # then re-blend the same per-bone candidate sources (helps large angles)
        num_x = np.zeros_like(px); num_y = np.zeros_like(py); wsum = np.zeros_like(px)
        for bi, (sx, sy) in enumerate(cands):
            wgt = _bilinear(self.weights[bi], src_x, src_y)
            wsum += wgt
            num_x += wgt * sx
            num_y += wgt * sy
        ok2 = wsum > 1e-6
        src_x = np.where(ok2, num_x / np.maximum(wsum, 1e-6), src_x)
        src_y = np.where(ok2, num_y / np.maximum(wsum, 1e-6), src_y)
        warped = _bilinear(self.arr, src_x, src_y)
        region_im = Image.fromarray(np.clip(warped, 0, 255).astype(np.uint8), "RGBA")
        # padded canvas (sword may extend past the sprite edge)
        canvas = Image.new("RGBA", (self.w + 2 * PAD, self.h), (0, 0, 0, 0))
        canvas.alpha_composite(region_im, (x0 + PAD, y0))
        # sword prop under a re-pasted hand patch (fist wraps the grip)
        sang = pose["up_n"] + pose["fore_n"]
        srot = self.sword.rotate(sang, resample=Image.BILINEAR, center=(self.sword_c, self.sword_c))
        A._safe_composite(canvas, srot, int(round(wrist[0] + PAD - self.sword_c)),
                          int(round(wrist[1] - self.sword_c)))
        # hand patch: circular feathered crop of the warped body at the wrist
        r = 26
        cx, cy = int(round(wrist[0] + PAD)), int(round(wrist[1]))
        patch = region_im.crop((int(round(wrist[0])) - r - x0, int(round(wrist[1])) - r - y0,
                                int(round(wrist[0])) + r - x0, int(round(wrist[1])) + r - y0))
        if patch.size == (2 * r, 2 * r):
            mask = Image.new("L", (2 * r, 2 * r), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, 2 * r - 1, 2 * r - 1], fill=255)
            mask = mask.filter(ImageFilter.GaussianBlur(4))
            patch.putalpha(mask)
            A._safe_composite(canvas, patch, cx - r, cy - r)
        return canvas


class SkinRenderer(RigRenderer):
    def __init__(self, words: dict, assets_dir: Path):
        super().__init__(words, assets_dir)
        self.rig = SkinRig(Path(assets_dir))

    def _pose(self, t, i, mode):
        # inverse-blend skinning degrades past ~70° total arm rotation:
        # tame the sword-raise segment to a moderate present-sword pose
        pose, dy, sc = super()._pose(t, i, mode)
        if i == 1:
            pose["up_n"] *= 45 / 62
            pose["fore_n"] *= 25 / 34
        return pose, dy, sc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--words", required=True)
    ap.add_argument("--audio", default=None)
    ap.add_argument("--assets", default=str(HERE))
    ap.add_argument("--out", default="out")
    ap.add_argument("--name", default="vb001_skin_test")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--segments", type=int, default=0)
    ap.add_argument("--segment", type=int, default=0)
    ap.add_argument("--still", default="")
    ap.add_argument("--still-dir", default="/tmp/stills")
    ap.add_argument("--no-mux", action="store_true")
    a = ap.parse_args()

    words = json.loads(Path(a.words).read_text(encoding="utf-8"))
    r = SkinRenderer(words, Path(a.assets))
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
                   "--assets", str(a.assets), "--out", str(out_dir), "--name", a.name,
                   "--segments", str(nseg), "--segment", str(k)]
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
