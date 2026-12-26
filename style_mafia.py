#!/usr/bin/env python3
"""Stil testi A — "MafiaMadeSimple" tipli: Flow illüstrasiyası + kamera hərəkəti + vurğu kartları.

1920x1080, 30 fps, səs (Edge TTS mp3) ilə. Serverdə (GitHub Actions) render üçün nəzərdə tutulub.
Lokal yalnız `--stills` ilə kadr yoxlamaq üçün istifadə olunur.

İstifadə:
  python3 style_mafia.py --out out/stil_A.mp4
  python3 style_mafia.py --stills previews --times 0.8,2.5,4.0 ...
"""
from __future__ import annotations

import argparse
import math
import subprocess
import sys
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets" / "style_test"
W, H = 1920, 1080
FPS = 30
BG = (11, 13, 18)
AMBER = (245, 165, 36)
ICE = (125, 211, 252)
WHITE = (244, 246, 250)
GREY = (150, 160, 175)
INK = (11, 13, 18)
SR = 44100


def _find(cands: list[str]) -> str:
    for c in cands:
        if Path(c).exists():
            return c
    raise FileNotFoundError(f"font not found: {cands}")


F_SANS = _find([
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
])
F_SERIF = _find([
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
])
F_BRUSH = str(ASSETS / "Kalam-Bold.ttf")
F_HAND = str(ASSETS / "PatrickHand-Regular.ttf")


@lru_cache(maxsize=None)
def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def ease_out(p: float) -> float:
    p = clamp01(p)
    return 1.0 - (1.0 - p) ** 3


def ease_in_out(p: float) -> float:
    p = clamp01(p)
    return 0.5 - 0.5 * math.cos(math.pi * p)


def ease_out_back(p: float, s: float = 1.70158) -> float:
    p = clamp01(p)
    return 1.0 + (s + 1.0) * (p - 1.0) ** 3 + s * (p - 1.0) ** 2


# ----------------------------------------------------------------------------
# text sprites
# ----------------------------------------------------------------------------
@lru_cache(maxsize=None)
def text_sprite(text: str, fpath: str, size: int, fill: tuple, stroke: int = 0,
                stroke_fill: tuple = BG) -> Image.Image:
    f = font(fpath, size)
    tmp = Image.new("RGBA", (10, 10))
    d = ImageDraw.Draw(tmp)
    box = d.textbbox((0, 0), text, font=f, stroke_width=stroke)
    pad = 8
    w = box[2] - box[0] + pad * 2
    h = box[3] - box[1] + pad * 2
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((pad - box[0], pad - box[1]), text, font=f, fill=fill,
                            stroke_width=stroke, stroke_fill=stroke_fill)
    return im


def with_alpha(im: Image.Image, alpha: float) -> Image.Image:
    if alpha >= 0.999:
        return im
    a = im.getchannel("A").point(lambda v: int(v * alpha))
    out = im.copy()
    out.putalpha(a)
    return out


def put(layer: Image.Image, sprite: Image.Image, cx: float, cy: float, scale: float = 1.0,
        angle: float = 0.0, alpha: float = 1.0) -> None:
    if alpha <= 0.003 or scale <= 0.01:
        return
    im = sprite
    if abs(scale - 1.0) > 0.004:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))),
                       Image.LANCZOS)
    if abs(angle) > 0.05:
        im = im.rotate(angle, resample=Image.BICUBIC, expand=True)
    im = with_alpha(im, min(1.0, alpha))
    x = int(round(cx - im.width / 2))
    y = int(round(cy - im.height / 2))
    layer.alpha_composite(im, (x, y))


def wrap_caption(text: str, fpath: str, size: int, max_w: int) -> list[str]:
    f = font(fpath, size)
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if d.textlength(trial, font=f) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


# ----------------------------------------------------------------------------
# scene table
# ----------------------------------------------------------------------------
SCENES = [
    dict(key="s1", img="flow_hero_full.jpg", dur=4.0, vo="vo_a1.mp3", vo_start=0.35,
         cam=((0.50, 0.52, 1.04), (0.55, 0.50, 1.17)),
         caption="Du sagst Ja. Wieder einmal.", dim=0.0, blur=0.0, kind="plain"),
    dict(key="s2", img="flow_sheet_row.jpg", dur=5.7, vo="vo_a2.mp3", vo_start=0.35,
         cam=((0.27, 0.50, 1.12), (0.73, 0.50, 1.16)),
         caption="Du gibst anderen dein Licht. Und dein eigenes wird immer kleiner.",
         dim=0.12, blur=0.0, kind="giving"),
    dict(key="s3", img="flow_thumb_close.jpg", dur=4.9, vo="vo_a3.mp3", vo_start=0.35,
         cam=((0.55, 0.47, 1.05), (0.58, 0.43, 1.19)),
         caption="Am Ende leuchtet es für alle. Nur nicht für dich.",
         dim=0.06, blur=0.0, kind="plain"),
    dict(key="s4", img="flow_hero_close.jpg", dur=8.4, vo="vo_a4.mp3", vo_start=0.40,
         cam=((0.56, 0.47, 1.06), (0.51, 0.46, 1.11)),
         caption="1.340 Paare, 7 Jahre: Geben und Zufriedenheit verstärken sich gegenseitig.",
         dim=0.40, blur=2.2, kind="card"),
    dict(key="s5", img="flow_thumb_glow.jpg", dur=4.4, vo="vo_a5.mp3", vo_start=0.60,
         cam=((0.60, 0.48, 1.04), (0.63, 0.46, 1.11)),
         caption=None, dim=0.58, blur=2.6, kind="end"),
]


# ----------------------------------------------------------------------------
# static caches
# ----------------------------------------------------------------------------
@lru_cache(maxsize=None)
def load_src(name: str) -> Image.Image:
    im = Image.open(ASSETS / name).convert("RGB")
    if im.size != (W, H):
        im = im.resize((W, H), Image.LANCZOS)
    return im.resize((W * 2, H * 2), Image.LANCZOS)


def make_vignette() -> Image.Image:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    nx = (xx - W / 2) / (W / 2)
    ny = (yy - H / 2) / (H / 2)
    r = np.sqrt(nx * nx * 0.85 + ny * ny * 0.95)
    a = np.clip((r - 0.45) / 0.75, 0, 1) ** 1.7 * 165
    arr = np.zeros((H, W, 4), dtype=np.uint8)
    arr[..., 0] = 4
    arr[..., 1] = 5
    arr[..., 2] = 8
    arr[..., 3] = a.astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


VIGNETTE = make_vignette()


class Embers:
    """isti istiqamətlə yuxarı qalxan narıncı qığılcımlar (toz/embers)."""

    def __init__(self, seed: int, n: int = 44):
        rng = np.random.default_rng(seed)
        self.parts = []
        for _ in range(n):
            size = float(rng.uniform(5, 15))
            spr = self._sprite(size)
            self.parts.append(dict(
                x=float(rng.uniform(0, W)), y=float(rng.uniform(0, H + 200)),
                vy=float(rng.uniform(16, 52)), sway=float(rng.uniform(8, 34)),
                ph=float(rng.uniform(0, 6.28)), freq=float(rng.uniform(0.25, 0.7)),
                spr=spr, a=float(rng.uniform(0.35, 1.0)),
            ))

    @staticmethod
    def _sprite(size: float) -> Image.Image:
        r = int(size * 2.2) + 2
        yy, xx = np.mgrid[-r:r + 1, -r:r + 1].astype(np.float32)
        d = np.sqrt(xx * xx + yy * yy) / max(1.0, size)
        core = np.exp(-(d * 2.6) ** 2)
        halo = np.exp(-(d * 1.15) ** 2) * 0.35
        a = np.clip(core + halo, 0, 1)
        arr = np.zeros((2 * r + 1, 2 * r + 1, 4), dtype=np.uint8)
        arr[..., 0] = 255
        arr[..., 1] = 196
        arr[..., 2] = 110
        arr[..., 3] = (a * 215).astype(np.uint8)
        return Image.fromarray(arr, "RGBA")

    def draw(self, layer: Image.Image, t: float) -> None:
        span = H + 260
        for p in self.parts:
            y = (p["y"] - p["vy"] * t) % span - 130
            x = p["x"] + p["sway"] * math.sin(p["ph"] + t * p["freq"] * 6.283)
            spr = p["spr"]
            if p["a"] < 0.95:
                spr = with_alpha(spr, p["a"])
            layer.alpha_composite(spr, (int(x), int(y)))


_EMBERS = {i: Embers(1000 + i * 17) for i in range(len(SCENES))}


def camera_frame(src: Image.Image, cam: tuple, p: float) -> Image.Image:
    (cx0, cy0, z0), (cx1, cy1, z1) = cam
    q = 0.55 * p + 0.45 * ease_in_out(p)
    cx = cx0 + (cx1 - cx0) * q
    cy = cy0 + (cy1 - cy0) * q
    z = z0 + (z1 - z0) * q
    sw, sh = src.size
    bw, bh = sw / z, sh / z
    x0 = min(max(cx * sw - bw / 2, 0), sw - bw)
    y0 = min(max(cy * sh - bh / 2, 0), sh - bh)
    return src.resize((W, H), Image.BICUBIC, box=(x0, y0, x0 + bw, y0 + bh))


# ----------------------------------------------------------------------------
# overlays
# ----------------------------------------------------------------------------
def draw_caption(layer: Image.Image, text: str, alpha: float, dy: float = 0.0) -> None:
    size = 45
    lines = wrap_caption(text, F_SANS, size, 1560)
    while len(lines) > 2 and size > 30:
        size -= 3
        lines = wrap_caption(text, F_SANS, size, 1560)
    y0 = 1002 - (len(lines) - 1) * 29 + dy
    for i, ln in enumerate(lines):
        spr = text_sprite(ln, F_SANS, size, WHITE, 6, (5, 6, 9))
        put(layer, spr, W / 2, y0 + i * 58, alpha=alpha)


def plate_sprite(label: str) -> Image.Image:
    """MafiaMadeSimple tipli ad/rol lövhəsi."""
    f = font(F_SANS, 38)
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    tw = d.textlength(label, font=f)
    w, h = int(tw) + 74, 78
    im = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
    dd = ImageDraw.Draw(im)
    dd.rounded_rectangle((6, 6, w * 2 - 6, h * 2 - 6), radius=36, fill=(14, 16, 22, 238),
                         outline=AMBER + (255,), width=6)
    bb = dd.textbbox((0, 0), label, font=font(F_SANS, 76))
    dd.text(((w * 2 - (bb[2] - bb[0])) / 2 - bb[0], (h * 2 - (bb[3] - bb[1])) / 2 - bb[1]),
            label, font=font(F_SANS, 76), fill=AMBER + (255,))
    return im.resize((w, h), Image.LANCZOS)


@lru_cache(maxsize=None)
def plate(label: str) -> Image.Image:
    return plate_sprite(label)


def overlay_giving(layer: Image.Image, t: float) -> None:
    # ad/rol lövhələri
    for label, cx, cy, t0 in (("ANDERE", 320, 108, 0.95), ("DU", 1600, 108, 3.05)):
        p = clamp01((t - t0) / 0.34)
        if p > 0:
            s = 0.72 + 0.28 * ease_out_back(p)
            put(layer, plate(label), cx, cy, scale=s, angle=math.sin(t * 1.4 + cx) * 1.2, alpha=clamp01(p * 4))
    # nəhəng vurğu sözü
    t0 = 3.45
    p = clamp01((t - t0) / 0.42)
    if p > 0:
        spr = text_sprite("SELBSTAUFGABE", F_BRUSH, 168, AMBER, 12, (10, 11, 15))
        s = 1.28 - 0.28 * ease_out_back(p)
        put(layer, spr, W / 2, 232, scale=s, angle=-2.6, alpha=clamp01(p * 3))


def card_sprite() -> Image.Image:
    """4-cü səhnə üçün statik kart (2x supersampling ilə)."""
    S = 2
    cw, ch = 1400, 622
    im = Image.new("RGBA", (cw * S, ch * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    def ctext(txt, fpath, size, y, fill, cx=None):
        f = font(fpath, size)
        b = d.textbbox((0, 0), txt, font=f)
        x = (cw * S - (b[2] - b[0])) / 2 - b[0] if cx is None else cx * S - (b[2] - b[0]) / 2 - b[0]
        d.text((x, y * S), txt, font=f, fill=fill)
        return b

    d.rounded_rectangle((8, 8, cw * S - 8, ch * S - 8), radius=62,
                        fill=(10, 12, 17, 236), outline=AMBER + (235,), width=6)
    ctext("STUDIE  ·  HORNE ET AL. 2020", F_SANS, 56, 46, AMBER + (255,))
    d.line((150 * S, 124 * S, (cw - 150) * S, 124 * S), fill=(245, 165, 36, 95), width=4)
    ctext("Paare", F_SANS, 90, 292, WHITE + (255,), cx=500)
    ctext("Jahre", F_SANS, 90, 292, WHITE + (255,), cx=1040)
    ctext("Geben und Zufriedenheit", F_SANS, 62, 406, WHITE + (255,))
    ctext("verstärken sich gegenseitig.", F_SANS, 62, 468, WHITE + (255,))
    ctext("Längsschnittstudie · Deutschland · Journal of Family Psychology", F_HAND, 46, 552,
          (165, 175, 190, 255))
    return im.resize((cw, ch), Image.LANCZOS)


_CARD = card_sprite()


def overlay_card(layer: Image.Image, t: float) -> None:
    # kart sürüşərək gəlir
    p = ease_out(clamp01((t - 0.12) / 0.5))
    if p <= 0:
        return
    alpha = clamp01((t - 0.12) / 0.35)
    cy = 492 + (1 - p) * 34
    put(layer, _CARD, W / 2, cy, scale=0.965 + 0.035 * p, alpha=alpha)

    def count(target: int, t0: float) -> str:
        q = ease_out(clamp01((t - t0) / 0.85))
        v = int(round(target * q))
        return f"{v:,}".replace(",", ".")

    top_y = cy - _CARD.height / 2
    n1 = text_sprite(count(1340, 0.55), F_SERIF, 152, AMBER, 0, BG)
    n2 = text_sprite(count(7, 0.95), F_SERIF, 152, ICE, 0, BG)
    num_y = top_y + 198
    put(layer, n1, W / 2 - 200, num_y, alpha=alpha)   # card x=500  -> screen 760
    put(layer, n2, W / 2 + 340, num_y, alpha=alpha)   # card x=1040 -> screen 1300
    pa = clamp01((t - 1.35) / 0.4)
    if pa > 0:
        arrow = text_sprite("⇄", F_SANS, 96, AMBER, 0, BG)
        put(layer, arrow, W / 2 + 116, num_y + 8, scale=0.7 + 0.3 * ease_out_back(pa), alpha=pa)


def overlay_end(layer: Image.Image, t: float) -> None:
    fade = 1.0 if t < 3.9 else clamp01((4.3 - t) / 0.4)
    items = [
        ("Die Psychologie", F_SERIF, 112, WHITE, 296, 0.12),
        ("der Selbstaufgabe", F_SERIF, 112, WHITE, 420, 0.28),
    ]
    for txt, fp, size, col, cy, t0 in items:
        q = clamp01((t - t0) / 0.5)
        if q > 0:
            put(layer, text_sprite(txt, fp, size, col, 0, BG), W / 2, cy + (1 - ease_out(q)) * 22,
                alpha=ease_out(q) * fade)
    # amber xətt
    q = clamp01((t - 0.55) / 0.45)
    if q > 0:
        lw = int(230 * ease_out(q))
        ImageDraw.Draw(layer).rounded_rectangle((W // 2 - lw // 2, 510, W // 2 + lw // 2, 517),
                                                radius=4, fill=AMBER + (int(255 * fade),))
    # brend
    q = clamp01((t - 0.72) / 0.5)
    if q > 0:
        put(layer, text_sprite("NeuroNächte", F_SANS, 60, AMBER, 0, BG), W / 2, 592 + (1 - ease_out(q)) * 16,
            alpha=ease_out(q) * fade)
    # mənbə
    q = clamp01((t - 1.0) / 0.5)
    if q > 0:
        put(layer, text_sprite("Quelle: Horne et al. 2020 · Journal of Family Psychology", F_HAND, 42,
                               (176, 186, 200), 0, BG), W / 2, 672, alpha=ease_out(q) * 0.95 * fade)


# ----------------------------------------------------------------------------
# frame renderer
# ----------------------------------------------------------------------------
def render_frame(idx: int, t: float) -> Image.Image:
    sc = SCENES[idx]
    dur = sc["dur"]
    p = clamp01(t / dur)
    src = load_src(sc["img"])
    frame = camera_frame(src, sc["cam"], p)

    if sc["blur"] > 0:
        frame = frame.filter(ImageFilter.GaussianBlur(sc["blur"]))
    if sc["dim"] > 0:
        frame = Image.alpha_composite(frame.convert("RGBA"),
                                      Image.new("RGBA", (W, H), (6, 8, 12, int(255 * sc["dim"])))).convert("RGB")
    frame = frame.convert("RGBA")
    frame.alpha_composite(VIGNETTE)

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    kind = sc["kind"]
    if kind == "giving":
        overlay_giving(layer, t)
    elif kind == "card":
        overlay_card(layer, t)
    elif kind == "end":
        overlay_end(layer, t)

    # altyazı (kadrda yanan)
    if sc["caption"]:
        vo_end = sc["vo_start"] + sc["vo_dur"] - 0.25
        t_in = clamp01((t - sc["vo_start"] + 0.08) / 0.22)
        t_out = clamp01((min(dur - 0.18, vo_end) - t) / 0.22)
        a = min(t_in, t_out)
        if a > 0:
            draw_caption(layer, sc["caption"], a, dy=(1 - ease_out(t_in)) * 10)

    _EMBERS[idx].draw(layer, t)
    frame.alpha_composite(layer)
    return frame.convert("RGB")


# ----------------------------------------------------------------------------
# audio + encode
# ----------------------------------------------------------------------------
def decode_audio(path: Path, sr: int = SR) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", str(sr), "-"],
        check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def probe_dur(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True).stdout.strip()
    return float(out)


def build_audio(total_s: float, tmp_wav: Path) -> None:
    total = int(round(total_s * SR))
    track = np.zeros(total, dtype=np.float32)
    t0 = 0.0
    for sc in SCENES:
        pcm = decode_audio(ASSETS / sc["vo"])
        start = int(round((t0 + sc["vo_start"]) * SR))
        end = min(total, start + len(pcm))
        track[start:end] += pcm[: end - start]
        t0 += sc["dur"]
    # yumşaq giriş/çıxış (klip sərhədlərində cızıltı olmasın)
    n = int(0.05 * SR)
    track[:n] *= np.linspace(0, 1, n, dtype=np.float32)
    track[-n:] *= np.linspace(1, 0, n, dtype=np.float32)
    peak = float(np.max(np.abs(track))) or 1.0
    track = np.clip(track / peak * 0.89, -1, 1)
    pcm16 = (track * 32767).astype(np.int16)
    with wave.open(str(tmp_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm16.tobytes())


def render_video(out_path: Path) -> None:
    for sc in SCENES:
        sc["vo_dur"] = probe_dur(ASSETS / sc["vo"])
    total_s = sum(sc["dur"] for sc in SCENES)
    tmp_wav = out_path.with_suffix(".wav")
    build_audio(total_s, tmp_wav)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", str(tmp_wav),
        "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart", "-shortest", str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None
    # initialize vo_dur before frames loop is done in render_frame through SCENES
    done = 0
    for idx, sc in enumerate(SCENES):
        nf = int(round(sc["dur"] * FPS))
        for k in range(nf):
            t = k / FPS
            frame = render_frame(idx, t)
            arr = np.asarray(frame, dtype=np.float32)
            # səhnə keçidlərində qısa qaralma
            fin = clamp01(t / 0.22)
            fout = clamp01((sc["dur"] - t - 1.0 / FPS) / 0.22)
            g = min(fin, fout) if 0 < idx < len(SCENES) - 1 else (fin if idx == 0 else fout)
            if g < 0.999:
                arr = arr * (g * g * (3 - 2 * g))
            proc.stdin.write(arr.astype(np.uint8).tobytes())
            done += 1
    proc.stdin.close()
    rc = proc.wait()
    tmp_wav.unlink(missing_ok=True)
    if rc != 0:
        raise SystemExit(f"ffmpeg failed: {rc}")
    print(f"OK {out_path} — {done} frames ({done / FPS:.1f}s)")


def render_stills(out_dir: Path, times: list[float]) -> None:
    for sc in SCENES:
        sc["vo_dur"] = probe_dur(ASSETS / sc["vo"])
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = 0.0
    for idx, sc in enumerate(SCENES):
        for frac in times:
            t = frac * sc["dur"]
            img = render_frame(idx, t)
            fp = out_dir / f"A_{idx + 1}_{int(frac * 100):03d}.jpg"
            img.save(fp, quality=86)
        t0 += sc["dur"]
    print("stills ->", out_dir)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out/stil_A.mp4")
    ap.add_argument("--stills", default="", help="write preview JPG frames here instead of video")
    ap.add_argument("--times", default="0.25,0.6,0.9", help="fractions of each scene for --stills")
    args = ap.parse_args()
    if args.stills:
        render_stills(Path(args.stills), [float(x) for x in args.times.split(",") if x.strip()])
    else:
        render_video(Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
