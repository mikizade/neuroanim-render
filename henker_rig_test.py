#!/usr/bin/env python3
"""VB001 Henker — articulated layered test: AI character segmented into
head / arms / shins with FK joint chains + separate sword prop layer.

Character source: Flow AI image (walking pose, empty hands, white bg) ->
rembg cutout (layered_henker_rig.png). Joints below were read off a grid
overlay of that exact image (756x1344). Segmentation is by nearest limb
capsule (numpy, deterministic); pieces are cropped to their bbox and rotated
around joint pivots with FK translation for forearm chains. The sword is a
separate prop sprite (layered_sword.png) parented to the near wrist.

Scene layers reuse layered_ai_test.py: Flow bg plate with drift, swaying
branch multiply layer, snow, fog, title/labels + berufe_lang karaoke subs.
Server render (GitHub Actions):
  python3 henker_rig_test.py --words out/vo/words.json --audio out/vo/x.wav \
      --out out --name vb001_rig_test --workers 4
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

W, H, FPS = A.W, A.H, A.FPS
FEET_Y = 965.0
DISPLAY_H = 880
SEG_GROUPS = [(0, 2, "walk", +1), (2, 5, "stand", 0), (5, 7, "walk", -1), (7, 8, "stand", 0)]

# Joints in source cutout coordinates (756x1344), read from grid overlay.
J = dict(
    neck=(375, 315),
    sh_n=(240, 435), el_n=(185, 615), wr_n=(200, 735),     # near (sword) arm
    sh_f=(475, 470), el_f=(520, 605), wr_f=(545, 685),     # far arm
    knee_n=(265, 985), ank_n=(225, 1170),                  # near shin
    knee_f=(480, 990), ank_f=(505, 1165),                  # far shin
)
HEAD_LINE = 338
SHADOW_SHAVE_Y = 1248       # drop rembg ground-shadow remnants below the boots
SWORD_GRIP_SRC = (222, 220)  # grip point in the 756x1344 sword source image


def _smooth(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def _rot_vec(v, deg: float):
    """Rotate vector v by deg the way PIL Image.rotate(deg) does (displayed CCW)."""
    a = math.radians(deg)
    x, y = v
    return (x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a))


class Rig:
    """Segmented character: base (torso+coat+thighs) + movable cropped pieces."""

    def __init__(self, cutout_path: Path, sword_path: Path):
        src = Image.open(cutout_path).convert("RGBA")
        arr = np.asarray(src).astype(np.float32)
        arr[SHADOW_SHAVE_Y:, :, 3] = 0
        alpha = arr[:, :, 3]
        h, w = alpha.shape
        mask = alpha > 20
        ys, xs = np.mgrid[0:h, 0:w]
        pts = np.stack([xs.ravel(), ys.ravel()], axis=1).astype(np.float32)

        def seg_dist(a, b):
            a = np.array(a, np.float32); b = np.array(b, np.float32)
            ab = b - a
            t = np.clip(((pts - a) * ab).sum(axis=1) / ((ab * ab).sum() or 1), 0, 1)
            proj = a + t[:, None] * ab
            return np.sqrt(((pts - proj) ** 2).sum(axis=1)).reshape(h, w)

        pieces = {"head": mask & (ys < HEAD_LINE)}

        def claim(name, a, b, radius):
            taken = np.zeros_like(mask)
            for p in pieces.values():
                taken |= p
            pieces[name] = mask & (seg_dist(a, b) <= radius) & ~taken

        claim("far_shin", J["knee_f"], J["ank_f"], 54)
        claim("near_shin", J["knee_n"], J["ank_n"], 52)
        claim("far_forearm", J["el_f"], (555, 705), 46)
        claim("near_forearm", J["el_n"], (205, 760), 48)
        claim("far_upperarm", J["sh_f"], J["el_f"], 56)
        claim("near_upperarm", J["sh_n"], J["el_n"], 58)

        base = arr.copy()
        for m in pieces.values():
            base[m] = [0, 0, 0, 0]
        self.base = Image.fromarray(base.astype(np.uint8), "RGBA")
        # joint fillers (sampled garment colour) under the moving pieces
        d = ImageDraw.Draw(self.base)
        for jname, r in (("knee_n", 22), ("knee_f", 24), ("neck", 16)):
            jx, jy = J[jname]
            patch = arr[max(0, jy - 12):jy + 13, max(0, jx - 12):jx + 13].reshape(-1, 4)
            sel = patch[patch[:, 3] > 20]
            col = tuple(int(v) for v in np.median(sel[:, :3], axis=0)) + (255,) if len(sel) else (35, 33, 30, 255)
            d.ellipse([jx - r, jy - r, jx + r, jy + r], fill=col)
        # cropped pieces padded onto a square canvas with the joint at its centre,
        # so rotation never clips the piece (PIL rotate does not expand by default)
        self.pieces = {}
        pivots = {"head": "neck", "far_shin": "knee_f", "near_shin": "knee_n",
                  "far_upperarm": "sh_f", "far_forearm": "el_f",
                  "near_upperarm": "sh_n", "near_forearm": "el_n"}
        for name, m in pieces.items():
            ys2, xs2 = np.where(m)
            if len(xs2) == 0:
                continue
            pad = 14
            x0, x1 = max(0, xs2.min() - pad), min(w, xs2.max() + pad)
            y0, y1 = max(0, ys2.min() - pad), min(h, ys2.max() + pad)
            sub = np.zeros_like(arr)
            sub[m] = arr[m]
            crop = Image.fromarray(sub.astype(np.uint8), "RGBA").crop((x0, y0, x1, y1))
            jx, jy = J[pivots[name]]
            S = 2 * int(math.ceil(max(crop.width, crop.height))) + 80
            canvas_sq = Image.new("RGBA", (S, S), (0, 0, 0, 0))
            canvas_sq.alpha_composite(crop, (S // 2 - (jx - x0), S // 2 - (jy - y0)))
            self.pieces[name] = (canvas_sq, S // 2)   # pivot = square centre

        # sword prop on a big centre-pivot canvas (grip at centre)
        sw = Image.open(sword_path).convert("RGBA")
        bbox = sw.getchannel("A").getbbox()
        sw = sw.crop(bbox)
        gx, gy = SWORD_GRIP_SRC[0] - bbox[0], SWORD_GRIP_SRC[1] - bbox[1]
        target_h = 660
        scale = target_h / sw.height
        sw = sw.resize((max(1, int(round(sw.width * scale))), target_h), Image.LANCZOS)
        gx, gy = gx * scale, gy * scale
        SS = 1500
        self.sword = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
        self.sword.alpha_composite(sw, (SS // 2 - int(round(gx)), SS // 2 - int(round(gy))))
        self.sword_c = SS // 2

    def _paste(self, canvas, name, angle, joint_world):
        sq, c = self.pieces[name]
        rot = sq.rotate(angle, resample=Image.BILINEAR, center=(c, c))
        A._safe_composite(canvas, rot, int(round(joint_world[0] - c)), int(round(joint_world[1] - c)))

    def compose(self, pose: dict) -> Image.Image:
        """pose: angles in degrees — head, up_n, fore_n, up_f, fore_f, shin_n, shin_f."""
        # padded canvas so a raised sword is never clipped by the sprite edge
        PAD = 420
        canvas = Image.new("RGBA", (self.base.width + 2 * PAD, self.base.height), (0, 0, 0, 0))
        canvas.alpha_composite(self.base, (PAD, 0))

        def JW(pt):
            return (pt[0] + PAD, pt[1])
        # far side first (behind torso), then near side, then head
        self._paste(canvas, "far_shin", pose["shin_f"], JW(J["knee_f"]))
        self._paste(canvas, "far_upperarm", pose["up_f"], JW(J["sh_f"]))
        # far forearm FK
        el_f = np.array(J["el_f"], float); sh_f = np.array(J["sh_f"], float)
        new_el_f = sh_f + np.array(_rot_vec(el_f - sh_f, pose["up_f"]))
        self._paste(canvas, "far_forearm", pose["up_f"] + pose["fore_f"], JW(tuple(new_el_f)))
        # near arm FK + sword parented to the wrist
        el_n = np.array(J["el_n"], float); sh_n = np.array(J["sh_n"], float)
        new_el_n = sh_n + np.array(_rot_vec(el_n - sh_n, pose["up_n"]))
        wr_n = np.array(J["wr_n"], float)
        wrist_world = new_el_n + np.array(_rot_vec(wr_n - el_n, pose["up_n"] + pose["fore_n"]))
        self._paste(canvas, "near_upperarm", pose["up_n"], JW(J["sh_n"]))
        # sword first (behind the gripping hand), grip at centre of its canvas
        sang = pose["up_n"] + pose["fore_n"]
        srot = self.sword.rotate(sang, resample=Image.BILINEAR, center=(self.sword_c, self.sword_c))
        A._safe_composite(canvas, srot, int(round(wrist_world[0] + PAD - self.sword_c)),
                          int(round(wrist_world[1] - self.sword_c)))
        self._paste(canvas, "near_forearm", pose["up_n"] + pose["fore_n"], JW(tuple(new_el_n)))
        self._paste(canvas, "near_shin", pose["shin_n"], JW(J["knee_n"]))
        self._paste(canvas, "head", pose["head"], JW(J["neck"]))
        return canvas


class RigRenderer:
    def __init__(self, words: dict, assets_dir: Path):
        self.words = words
        self.duration = float(words["duration"])
        self.total_frames = int(round(self.duration * FPS))
        sents = [s for b in words["blocks"] for s in b["sentences"]]
        self.subs = B.Subtitles(sents, self.duration)
        bounds = [0.0] + [sents[g[0]]["t0"] for g in SEG_GROUPS[1:]] + [self.duration]
        self.segs = [dict(t0=bounds[i], t1=bounds[i + 1], mode=SEG_GROUPS[i][2],
                          dir=SEG_GROUPS[i][3]) for i in range(len(SEG_GROUPS))]
        self.rig = Rig(assets_dir / "layered_henker_rig.png", assets_dir / "layered_sword.png")
        bg = Image.open(assets_dir / "layered_bg.jpg").convert("RGB")
        bw = 2120
        self.bg_canvas = bg.resize((bw, int(round(bw * bg.height / bg.width))), Image.LANCZOS)
        br = Image.open(assets_dir / "layered_branches.jpg").convert("RGB").resize(
            (W, H), Image.LANCZOS).crop((0, 0, W, 640))
        lum = np.asarray(br).astype(np.float32).mean(axis=2)
        fac = np.clip(lum / 30.0, 0.0, 1.0)
        taper = np.ones(fac.shape[0], dtype=np.float32)
        taper[520:] = np.linspace(1.0, 0.0, fac.shape[0] - 520)
        fac = 1.0 - (1.0 - fac) * taper[:, None]
        self.branch_fac = Image.fromarray((fac * 255).astype(np.uint8), "L").filter(
            ImageFilter.GaussianBlur(1.2))
        self.fog = B._make_fog_sprite()

    # -- pose keyframes -------------------------------------------------------
    def _pose(self, t: float, i: int, mode: str):
        """Return (pose_angles, x_center, bob_dy, lean_deg, breath_scale, flip)."""
        walk_ph = 2 * math.pi * 0.9 * t
        if mode == "walk":
            s = math.sin(walk_ph)
            pose = dict(
                shin_n=-13 * s - 2, shin_f=13 * s - 2,
                up_n=8 * s, fore_n=10 + 6 * math.sin(walk_ph - 0.6),
                up_f=-8 * s, fore_f=10 + 6 * math.sin(walk_ph + math.pi - 0.6),
                head=-2 + 1.5 * math.sin(walk_ph * 2),
            )
            dy = -6.0 * abs(math.sin(math.pi * 0.9 * t))
            return pose, dy, 1.0
        pose = dict(shin_n=0.0, shin_f=0.0, up_n=0.0, fore_n=0.0,
                    up_f=0.0, fore_f=0.0, head=0.0)
        if i == 1:  # stand by the gallows: raise the sword forward-up, hold
            r = _smooth((t - self.segs[1]["t0"]) / 2.5)
            pose["up_n"] = 62 * r + 2 * math.sin(t * 0.8)
            pose["fore_n"] = 34 * r
            pose["up_f"] = 4 * math.sin(t * 0.7)
            pose["fore_f"] = 6 + 3 * math.sin(t * 0.9)
            pose["head"] = -4 - 3 * r
            pose["shin_n"] = 10 * r      # feet settle toward standing
            pose["shin_f"] = -8 * r
            return pose, 1.2 * math.sin(2 * math.pi * t / 3.4), 1.0
        # seg 3: stand, bow the head, sword lowered
        b = _smooth((t - self.segs[3]["t0"]) / 2.0)
        pose["head"] = -14 * b + 1.5 * math.sin(t * 0.6)
        pose["up_n"] = 4 * math.sin(t * 0.7)
        pose["fore_n"] = 8 - 6 * b
        pose["up_f"] = 3 * math.sin(t * 0.8 + 1.0)
        pose["fore_f"] = 6
        pose["shin_n"] = 8
        pose["shin_f"] = -6
        return pose, 1.2 * math.sin(2 * math.pi * t / 3.4), 1.0

    def _state(self, t: float, i: int, sg: dict):
        pose, dy, _ = self._pose(t, i, sg["mode"])
        u = max(0.0, min(1.0, (t - sg["t0"]) / max(0.1, sg["t1"] - sg["t0"])))
        if i == 0:
            return pose, 430 + 690 * u, dy, -2.0, False
        if i == 1:
            return pose, 1120.0, dy, 0.7 * math.sin(t * 0.45), False
        if i == 2:
            return pose, 1120 - 650 * u, dy, 2.0, True
        return pose, 470.0, dy, 3.0 * _smooth((t - sg["t0"]) / 2.0), True

    def _bg_ox(self, t: float, i: int, sg: dict) -> int:
        base = [20.0, 110.0, 110.0, 30.0, 30.0]
        u = max(0.0, min(1.0, (t - sg["t0"]) / max(0.1, sg["t1"] - sg["t0"])))
        return int(round(base[i] + (base[i + 1] - base[i]) * u))

    def _seg_frame(self, t: float, i: int) -> Image.Image:
        sg = self.segs[i]
        ox = self._bg_ox(t, i, sg)
        oy = max(0, (self.bg_canvas.height - H) // 2)
        frame = self.bg_canvas.crop((ox, oy, ox + W, oy + H)).convert("RGBA")
        sway = 1.1 * math.sin(t * 0.45) + 0.5 * math.sin(t * 1.3 + 1.0)
        fac = self.branch_fac.rotate(sway, resample=Image.BILINEAR, center=(W // 2, 0), fillcolor=255)
        farr = np.asarray(fac).astype(np.float32) / 255.0
        mix = 1.0 - (1.0 - farr) * 0.9
        top = np.asarray(frame.crop((0, 0, W, 640))).astype(np.float32)
        top[:, :, :3] *= mix[:, :, None]
        frame.paste(Image.fromarray(np.clip(top, 0, 255).astype(np.uint8), "RGBA"), (0, 0))
        fox = int(96 + 96 * math.sin(t * 0.05 + i))
        if 0 <= fox <= self.fog.width - W:
            frame.alpha_composite(self.fog.crop((fox, 0, fox + W, self.fog.height)), (0, 790))
        # articulated character
        pose, x, dy, lean, flip = self._state(t, i, sg)
        spr = self.rig.compose(pose)
        bbox = spr.getchannel("A").getbbox()
        if bbox:
            spr = spr.crop(bbox)
        disp_h = DISPLAY_H
        disp_w = max(1, int(round(spr.width * disp_h / spr.height)))
        spr = spr.resize((disp_w, disp_h), Image.LANCZOS)
        if flip:
            spr = spr.transpose(Image.FLIP_LEFT_RIGHT)
        pivot = (spr.width * 0.48, spr.height - 6)
        if flip:
            pivot = (spr.width - 1 - pivot[0], pivot[1])
        rot = spr.rotate(lean, resample=Image.BILINEAR, center=pivot)
        sh_im = Image.new("RGBA", (380, 52), (0, 0, 0, 0))
        ImageDraw.Draw(sh_im).ellipse([0, 0, 379, 51], fill=(3, 4, 8, 155))
        sh_im = sh_im.filter(ImageFilter.GaussianBlur(12))
        frame.alpha_composite(sh_im, (int(x - 190), int(FEET_Y - 20)))
        A._safe_composite(frame, rot, int(round(x - pivot[0])), int(round(FEET_Y + dy - pivot[1])))
        sf = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ds = ImageDraw.Draw(sf, "RGBA")
        for (x0, y0, vy, vx, r, a, ph) in A._SNOW:
            yy = (y0 + vy * t) % (H + 20) - 10
            xx = (x0 + vx * t + 12 * math.sin(t * 0.7 + ph)) % (W + 20) - 10
            ds.ellipse((xx - r, yy - r, xx + r, yy + r), fill=(232, 238, 248, a))
        frame.alpha_composite(sf)
        return frame.convert("RGB")

    def _seg_at(self, t: float):
        for i, sg in enumerate(self.segs):
            if t < sg["t1"] or i == len(self.segs) - 1:
                return i, sg
        return len(self.segs) - 1, self.segs[-1]

    def frame(self, t: float) -> Image.Image:
        i, sg = self._seg_at(t)
        frame = self._seg_frame(t, i)
        if i > 0 and t < sg["t0"] + 0.45:
            p = max(0.0, min(1.0, (t - sg["t0"]) / 0.45))
            p = p * p * (3 - 2 * p)
            frame = Image.blend(self._seg_frame(t, i - 1), frame, p)
        frame = self._overlays(frame, t)
        if t > self.duration - 1.1:
            a = max(0.0, min(1.0, (self.duration - t) / 1.1))
            if a < 0.999:
                frame = Image.fromarray((np.asarray(frame, dtype=np.float32) * a).astype("uint8"), "RGB")
        return frame

    def _overlays(self, frame: Image.Image, t: float) -> Image.Image:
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
        else:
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
    ap.add_argument("--assets", default=str(HERE))
    ap.add_argument("--out", default="out")
    ap.add_argument("--name", default="vb001_rig_test")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--segments", type=int, default=0)
    ap.add_argument("--segment", type=int, default=0)
    ap.add_argument("--still", default="")
    ap.add_argument("--still-dir", default="/tmp/stills")
    ap.add_argument("--no-mux", action="store_true")
    a = ap.parse_args()

    words = json.loads(Path(a.words).read_text(encoding="utf-8"))
    r = RigRenderer(words, Path(a.assets))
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
