#!/usr/bin/env python3
"""Render every clip in a NeuroNächte manifest using mechanism_anim.py.

Usage:
  python3 render_manifest.py manifests/ep001.json --out out
  python3 render_manifest.py manifests/ep001.json --out out --only ep001_s03_neuron

Manifest format (JSON):
{
  "episode": "ep001",
  "defaults": {"size": "1920x1080", "fps": 30, "duration": 6},
  "clips": [
    {"name": "ep001_s03_neuron", "preset": "neuron", "duration": 6,
     "label-a": "Reiz", "label-b": "Amygdala", "caption": "..."}
  ]
}
Any flag accepted by mechanism_anim.py can be given as a key (hyphens or underscores).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANIM = HERE / "mechanism_anim.py"
ALLOWED_PRESETS = {
    "neuron", "bars", "textcard", "ring", "timeline", "style_mafia", "style_crayon",
    "lab_collage", "lab_ui", "lab_gsap", "lab_noir", "lab_ink", "lab_haring", "lab_pixel", "lab_principles",
    "lab_anim",
}
# stil testi presetləri: öz skriptləri ilə render olunur.
# Dəyər: (skript adı, əlavə arqumentlər) və ya yalnız skript adı (köhnə format).
STYLE_SCRIPTS = {
    "style_mafia": ("style_mafia.py", []),
    "style_crayon": ("style_crayon.py", []),
    "lab_collage": ("style_lab.py", ["--style", "collage_explainer"]),
    "lab_ui": ("style_lab.py", ["--style", "emil_ui"]),
    "lab_gsap": ("style_lab.py", ["--style", "gsap_stagger"]),
    "lab_noir": ("style_lab.py", ["--style", "stickman_noir"]),
    "lab_ink": ("style_lab.py", ["--style", "ink_mindset"]),
    "lab_haring": ("style_lab.py", ["--style", "haring_pop"]),
    "lab_pixel": ("style_lab.py", ["--style", "pixel_ember"]),
    "lab_principles": ("style_lab.py", ["--style", "motion_principles"]),
    "lab_anim": ("anim_lab.py", []),
}
# keys consumed by the runner, not passed to mechanism_anim.py
RUNNER_KEYS = {"name", "preset"}


def to_flag(key: str) -> str:
    return "--" + key.replace("_", "-")


def build_cmd(clip: dict, defaults: dict, out_dir: Path, manifest_fps=None) -> list[str]:
    merged = {**defaults, **clip}
    name = str(merged.get("name", "")).strip()
    preset = str(merged.get("preset", "")).strip()
    if not name or "/" in name or "\\" in name or name.startswith("."):
        raise ValueError(f"invalid clip name: {name!r}")
    if preset not in ALLOWED_PRESETS:
        raise ValueError(f"{name}: preset must be one of {sorted(ALLOWED_PRESETS)}")
    if manifest_fps and "fps" not in clip and "fps" not in defaults:
        merged["fps"] = manifest_fps
    if preset in STYLE_SCRIPTS:
        spec = STYLE_SCRIPTS[preset]
        script, extra = (spec, []) if isinstance(spec, str) else spec
        return [sys.executable, str(HERE / script), *extra, "--out", str(out_dir / f"{name}.mp4")]
    cmd = [sys.executable, str(ANIM), preset, "--out", str(out_dir / f"{name}.mp4")]
    for k, v in merged.items():
        if k in RUNNER_KEYS or v is None or v == "":
            continue
        if isinstance(v, bool):
            if v:
                cmd.append(to_flag(k))
            continue
        cmd += [to_flag(k), str(v)]
    return cmd


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("--out", default="out")
    ap.add_argument("--only", action="append", default=[], help="render only this clip name (repeatable)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    src = Path(args.manifest)
    data = json.loads(src.read_text(encoding="utf-8"))
    defaults = dict(data.get("defaults") or {})
    clips = list(data.get("clips") or [])
    if not clips:
        print("manifest has no clips", file=sys.stderr)
        return 1
    names = [c.get("name") for c in clips]
    if len(set(names)) != len(names):
        print(f"duplicate clip names in manifest: {names}", file=sys.stderr)
        return 1
    if args.only:
        clips = [c for c in clips if c.get("name") in set(args.only)]
        if not clips:
            print(f"no clips matched --only {args.only}", file=sys.stderr)
            return 1

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    episode = data.get("episode", src.stem)
    results = []
    t_all = time.time()
    for clip in clips:
        try:
            cmd = build_cmd(clip, defaults, out_dir, data.get("fps"))
        except ValueError as e:
            print(f"ERROR {e}", file=sys.stderr)
            return 2
        if args.dry_run:
            print(" ".join(cmd))
            continue
        t0 = time.time()
        proc = subprocess.run(cmd, capture_output=True, text=True)
        dt = time.time() - t0
        if proc.returncode != 0:
            print(f"FAILED {clip.get('name')} after {dt:.1f}s\n{proc.stdout}\n{proc.stderr}", file=sys.stderr)
            return 3
        out_file = out_dir / f"{clip.get('name')}.mp4"
        size = out_file.stat().st_size if out_file.exists() else 0
        print(f"OK {clip.get('name')} ({dt:.1f}s, {size/1024:.0f} KB)")
        results.append({"name": clip.get("name"), "file": out_file.name, "bytes": size,
                        "seconds": round(dt, 1), "preset": clip.get("preset")})

    if args.dry_run:
        return 0
    summary = {"episode": episode, "rendered_at_unix": int(time.time()),
               "total_seconds": round(time.time() - t_all, 1), "clips": results}
    (out_dir / "render_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Done: {len(results)} clip(s) in {summary['total_seconds']}s -> {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
