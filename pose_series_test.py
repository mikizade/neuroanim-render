#!/usr/bin/env python3
"""VB001 Henker — layered AI-image animation test (user direction 2026-12-29).

Character + background are AI images (Flow), prepared as separate layers:
  layered_bg.jpg        background plate (gallows hill, village, moon)
  layered_henker.jpg    walking Henker on pure white -> connected-white key cutout
  layered_branches.jpg  bare branches on black -> multiply darkness layer
Motion: character walk translation + bob + lean/sway/breathing (feet pivot),
background drift opposite the walk, swaying foreground branches, snow, fog.
Subtitles/title/labels reuse berufe_lang. Server render (GitHub Actions):
  python3 layered_ai_test.py --words out/vo/words.json --audio out/vo/x.wav \
      --out out --name vb001_layered_test --workers 4
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import anim_lab as A          # snow list only
import berufe_lang as B       # Subtitles, encode, fog sprite, fonts
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H, FPS = A.W, A.H, A.FPS
FEET_Y = 965.0
SWORD_GRIP_SRC_LOCAL = (222, 220)   # grip point in the 756x1344 sword source image
SEG_GROUPS = [(0, 2, "walk", +1), (2, 5, "stand", 0), (5, 7, "walk", -1), (7, 8, "stand", 0)]


def _smooth(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def white_key_cutout(src: Image.Image) -> Image.Image:
    """Connected-white keying: flood-fill the white background from the borders
    (interior light pixels like the silver sword stay opaque), feather + erode."""
    arr = np.asarray(src.convert("RGB")).astype(np.int16)
    h, w = arr.shape[:2]
    cand = (arr.min(axis=2) > 205).ravel()
    seen = bytearray(h * w)
    dq = deque()
    seeds = list(range(w)) + list(range((h - 1) * w, h * w)) + \
        [y * w for y in range(h)] + [y * w + w - 1 for y in range(h)]
    for s0 in seeds:
        if cand[s0] and not seen[s0]:
            seen[s0] = 1
            dq.append(s0)
    while dq:
        i = dq.popleft()
        x = i % w
        y = i // w
        for j in (i - 1 if x > 0 else -1, i + 1 if x < w - 1 else -1,
                  i - w if y > 0 else -1, i + w if y < h - 1 else -1):
            if j >= 0 and cand[j] and not seen[j]:
                seen[j] = 1
                dq.append(j)
    alpha = np.where(np.frombuffer(bytes(seen), dtype=np.uint8).reshape(h, w), 0, 255).astype(np.uint8)
    a_im = Image.fromarray(alpha, "L").filter(ImageFilter.GaussianBlur(1.1))
    a_im = a_im.point(lambda v: 0 if v < 70 else 255 if v > 205 else (v - 70) * 255 // 135)
    a_im = a_im.filter(ImageFilter.MinFilter(3))          # kill white fringe
    out = src.convert("RGBA")
    out.putalpha(a_im)
    bbox = a_im.getbbox()
    if bbox:
        pad = 8
        box = (max(0, bbox[0] - pad), max(0, bbox[1] - pad),
               min(w, bbox[2] + pad), min(h, bbox[3] + pad))
        out = out.crop(box)
    return out


class LayeredRenderer:
    def __init__(self, words: dict, assets_dir: Path):
        self.words = words
        self.duration = float(words["duration"])
        self.total_frames = int(round(self.duration * FPS))
        sents = [s for b in words["blocks"] for s in b["sentences"]]
        self.subs = B.Subtitles(sents, self.duration)
        bounds = [0.0] + [sents[g[0]]["t0"] for g in SEG_GROUPS[1:]] + [self.duration]
        self.segs = [dict(t0=bounds[i], t1=bounds[i + 1], mode=SEG_GROUPS[i][2],
                          dir=SEG_GROUPS[i][3]) for i in range(len(SEG_GROUPS))]
        # --- background plate on a wide canvas for tracking drift ---
        bg = Image.open(assets_dir / "layered_bg.jpg").convert("RGB")
        bw = 3620
        self.bg_canvas = bg.resize((bw, int(round(bw * bg.height / bg.width))), Image.LANCZOS)
        # --- stop-motion pose series: 4 walk poses + 1 stand pose (full-canvas
        # scaled to 496x880 so feet/grips stay registered across poses) ---
        self.pose_sprites = []
        for k in range(1, 5):
            im = Image.open(assets_dir / f"pose_walk{k}.png").convert("RGBA")
            self.pose_sprites.append(im.resize((496, 880), Image.LANCZOS))
        self.pose_stand = Image.open(assets_dir / "pose_stand.png").convert("RGBA").resize(
            (496, 880), Image.LANCZOS)
        # sword prop on a centre-pivot big canvas (grip at centre)
        sw = Image.open(assets_dir / "layered_sword.png").convert("RGBA")
        bbox = sw.getchannel("A").getbbox()
        sw = sw.crop(bbox)
        gx, gy = SWORD_GRIP_SRC_LOCAL[0] - bbox[0], SWORD_GRIP_SRC_LOCAL[1] - bbox[1]
        th = 470
        scale = th / sw.height
        sw = sw.resize((max(1, int(round(sw.width * scale))), th), Image.LANCZOS)
        SS = 1200
        self.sword = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
        self.sword.alpha_composite(sw, (SS // 2 - int(round(gx * scale)), SS // 2 - int(round(gy * scale))))
        self.sword_c = SS // 2
        # cumulative ground distance (char travel + bg travel) per segment
        self.CHAR_X = [430.0, 1120.0, 1120.0, 470.0, 470.0]
        self.BG_V = [80.0, 0.0, -80.0, 0.0]
        self.seg_cum = []
        dist_abs = 0.0
        bgcum = 0.0
        for i, sg in enumerate(self.segs):
            self.seg_cum.append((dist_abs, bgcum))
            dur = max(0.1, sg["t1"] - sg["t0"])
            dist_abs += abs((self.CHAR_X[i + 1] - self.CHAR_X[i]) / dur + self.BG_V[i]) * dur
            bgcum += self.BG_V[i] * dur
        # --- foreground branches as a darkness (multiply) factor, top band ---
        br = Image.open(assets_dir / "layered_branches.jpg").convert("RGB").resize(
            (W, H), Image.LANCZOS).crop((0, 0, W, 640))
        lum = np.asarray(br).astype(np.float32).mean(axis=2)
        fac = np.clip(lum / 30.0, 0.0, 1.0)
        taper = np.ones(fac.shape[0], dtype=np.float32)
        taper[520:] = np.linspace(1.0, 0.0, fac.shape[0] - 520)
        fac = 1.0 - (1.0 - fac) * taper[:, None]     # fade band bottom into the scene
        fac_im = Image.fromarray((fac * 255).astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(1.2))
        self.branch_fac = fac_im
        self.fog = B._make_fog_sprite()

    # -- per-segment character state ----------------------------------------
    # Pose grips (source 756x1344 coords) + sword swing offset per walk pose.
    POSE_GRIPS = [(150, 720), (175, 750), (165, 720), (170, 745), (615, 385)]
    SWORD_POSE_OFF = [0.0, -6.0, 8.0, -2.0]
    STRIDE_PX = 108.0      # screen ground travel per pose (half stride)

    def _state(self, t: float, sg: dict, i: int):
        """Returns dict(pose, next_pose, blend, x, dy, lean, flip, sword_rot, grip_idx)."""
        u = max(0.0, min(1.0, (t - sg["t0"]) / max(0.1, sg["t1"] - sg["t0"])))
        x = self.CHAR_X[i] + (self.CHAR_X[i + 1] - self.CHAR_X[i]) * u
        dur = max(0.1, sg["t1"] - sg["t0"])
        char_v = (self.CHAR_X[i + 1] - self.CHAR_X[i]) / dur
        dist_abs0, _ = self.seg_cum[i]
        dist = dist_abs0 + abs(char_v + self.BG_V[i]) * (t - sg["t0"])
        phase = dist / self.STRIDE_PX
        idx = int(math.floor(phase)) % 4
        frac = phase - math.floor(phase)
        blend = _smooth((frac - 0.82) / 0.18) if frac > 0.82 else 0.0
        dy = -5.0 * abs(math.sin(math.pi * phase))
        if i == 0:
            return dict(pose=idx, next_pose=(idx + 1) % 4, blend=blend, x=x, dy=dy,
                        lean=-2.0, flip=False, sword_rot=self.SWORD_POSE_OFF[idx], grip=idx)
        if i == 1:  # stand by the gallows: present/raised sword (prop rotation)
            r = _smooth((t - sg["t0"]) / 2.5)
            return dict(pose=4, next_pose=4, blend=0.0, x=x,
                        dy=1.2 * math.sin(2 * math.pi * t / 3.4),
                        lean=0.7 * math.sin(t * 0.45), flip=False,
                        sword_rot=68.0 * r, grip=4)
        if i == 2:
            return dict(pose=idx, next_pose=(idx + 1) % 4, blend=blend, x=x, dy=dy,
                        lean=2.0, flip=True, sword_rot=self.SWORD_POSE_OFF[idx], grip=idx)
        bow = _smooth((t - sg["t0"]) / 2.0)
        return dict(pose=1, next_pose=1, blend=0.0, x=x,
                    dy=1.2 * math.sin(2 * math.pi * t / 3.4),
                    lean=3.0 * bow + 0.6 * math.sin(t * 0.5), flip=True,
                    sword_rot=0.0, grip=1)

    def _bg_ox(self, t: float, i: int, sg: dict) -> int:
        _, bg0 = self.seg_cum[i]
        return int(round(200 + bg0 + self.BG_V[i] * (t - sg["t0"])))

    def _seg_frame(self, t: float, i: int) -> Image.Image:
        sg = self.segs[i]
        ox = self._bg_ox(t, i, sg)
        oy = max(0, (self.bg_canvas.height - H) // 2)
        frame = self.bg_canvas.crop((ox, oy, ox + W, oy + H)).convert("RGBA")
        # swaying foreground branches (multiply darkness, top band)
        sway = 1.1 * math.sin(t * 0.45) + 0.5 * math.sin(t * 1.3 + 1.0)
        fac = self.branch_fac.rotate(sway, resample=Image.BILINEAR, center=(W // 2, 0), fillcolor=255)
        farr = np.asarray(fac).astype(np.float32) / 255.0
        mix = 1.0 - (1.0 - farr) * 0.9
        top = np.asarray(frame.crop((0, 0, W, 640))).astype(np.float32)
        top[:, :, :3] *= mix[:, :, None]
        frame.paste(Image.fromarray(np.clip(top, 0, 255).astype(np.uint8), "RGBA"), (0, 0))
        # ground fog drift
        fox = int(96 + 96 * math.sin(t * 0.05 + i))
        if 0 <= fox <= self.fog.width - W:
            frame.alpha_composite(self.fog.crop((fox, 0, fox + W, self.fog.height)), (0, 790))
        # character: stop-motion pose sprite + sword prop (hand patch over grip)
        st = self._state(t, sg, i)
        x, dy, lean, flip = st["x"], st["dy"], st["lean"], st["flip"]
        sh_im = Image.new("RGBA", (380, 52), (0, 0, 0, 0))
        ImageDraw.Draw(sh_im).ellipse([0, 0, 379, 51], fill=(3, 4, 8, 155))
        sh_im = sh_im.filter(ImageFilter.GaussianBlur(12))
        frame.alpha_composite(sh_im, (int(x - 190), int(FEET_Y - 20)))
        spr = self.pose_stand if st["pose"] == 4 else self.pose_sprites[st["pose"]]
        if st["blend"] > 0.01:
            nxt = self.pose_stand if st["next_pose"] == 4 else self.pose_sprites[st["next_pose"]]
            spr = Image.blend(spr, nxt, st["blend"])
        if flip:
            spr = spr.transpose(Image.FLIP_LEFT_RIGHT)
        pivot = (spr.width * 0.48, 815)
        if flip:
            pivot = (spr.width - 1 - pivot[0], pivot[1])
        rot = spr.rotate(lean, resample=Image.BILINEAR, center=pivot)
        left = int(round(x - pivot[0]))
        top_i = int(round(FEET_Y + dy - pivot[1]))
        A._safe_composite(frame, rot, left, top_i)
        # sword prop at the pose's grip point (drawn over the hand area, then
        # a feathered hand patch from the sprite is pasted back over the grip)
        gs = self.POSE_GRIPS[st["grip"]]
        gx, gy = gs[0] * (880 / 1344), gs[1] * (880 / 1344)
        if flip:
            gx = spr.width - 1 - gx
        grip_screen = (left + gx, top_i + gy)
        srot = self.sword.rotate(st["sword_rot"], resample=Image.BILINEAR,
                                 center=(self.sword_c, self.sword_c))
        A._safe_composite(frame, srot, int(round(grip_screen[0] - self.sword_c)),
                          int(round(grip_screen[1] - self.sword_c)))
        r = 30
        cx, cy = int(round(grip_screen[0])), int(round(grip_screen[1]))
        patch = rot.crop((int(round(gx)) - r, int(round(gy)) - r, int(round(gx)) + r, int(round(gy)) + r))
        if patch.size == (2 * r, 2 * r):
            mask = Image.new("L", (2 * r, 2 * r), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, 2 * r - 1, 2 * r - 1], fill=255)
            mask = mask.filter(ImageFilter.GaussianBlur(5))
            patch.putalpha(mask)
            A._safe_composite(frame, patch, cx - r, cy - r)
        # falling snow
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
    ap.add_argument("--name", default="vb001_layered_test")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--segments", type=int, default=0)
    ap.add_argument("--segment", type=int, default=0)
    ap.add_argument("--still", default="")
    ap.add_argument("--still-dir", default="/tmp/stills")
    ap.add_argument("--no-mux", action="store_true")
    a = ap.parse_args()

    words = json.loads(Path(a.words).read_text(encoding="utf-8"))
    r = LayeredRenderer(words, Path(a.assets))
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
