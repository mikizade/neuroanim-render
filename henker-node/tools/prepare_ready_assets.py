#!/usr/bin/env python3
"""Prepare ready-made Henker actor assets for the VB001 Node test (run on CI or locally).

Downloads the free CC0 Quaternius packs from itch.io (no login needed) and extracts only
what the renderer needs:

  Universal Animation Library  -> assets/anim/UAL1_Standard.glb          (mocap clips)
  Universal Base Characters    -> assets/ready/Superhero_Male_FullBody.* (head/face)
  Modular Character Outfits    -> assets/ready/Male_Ranger.*             (dark ranger outfit)

Textures are downscaled to 1024 px JPEG and the glTF image URIs rewritten, so the whole
asset set stays a few MB. Also copies the 2D background plates and DejaVu fonts.
"""
import argparse
import io
import json
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
import zipfile
import http.cookiejar
from PIL import Image

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
ITCH = "https://quaternius.itch.io"

PACKS = {
    "ual": ("universal-animation-library", "Universal Animation Library[Standard].zip"),
    "ubc": ("universal-base-characters", "Universal Base Characters[Standard].zip"),
    "outfits": ("modular-character-outfits-fantasy", "Modular Character Outfits - Fantasy[Standard].zip"),
}

UBC_DIR = "Universal Base Characters[Standard]/Base Characters/Godot - UE/"
OUT_DIR = "Modular Character Outfits - Fantasy[Standard]/Exports/glTF (Godot-Unreal)/Outfits/"
OUT_TEX = "Modular Character Outfits - Fantasy[Standard]/Textures/Ranger/"


def session():
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    op.addheaders = [("User-Agent", UA)]
    return op


def _get(op, url):
    return op.open(url, timeout=120).read().decode("utf-8", "replace")


def _post(op, url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(),
                                 headers={"X-Requested-With": "XMLHttpRequest", "Referer": url})
    return op.open(req, timeout=120).read().decode("utf-8", "replace")


def _csrf(html):
    m = re.search(r'name="csrf_token" value="([^"]+)"', html) or re.search(r'<meta name="csrf_token" value="([^"]+)"', html)
    return m.group(1) if m else None


def fetch_pack(slug, want_name, cache_dir):
    """Download a free 'name your own price' pack zip from itch.io; returns the local path."""
    dst = os.path.join(cache_dir, want_name)
    if os.path.exists(dst) and os.path.getsize(dst) > 100_000:
        print(f"[cache] {want_name} ({os.path.getsize(dst)/1e6:.1f} MB)")
        return dst
    os.makedirs(cache_dir, exist_ok=True)
    base = f"{ITCH}/{slug}"
    op = session()
    html = _get(op, base)
    tok = _csrf(html)
    if not tok:
        raise RuntimeError(f"no csrf token on {base}")
    j = json.loads(_post(op, base + "/download_url", {"csrf_token": tok}))
    url = j["url"]
    page = _get(op, url)
    tok2 = _csrf(page)
    ups = re.findall(r'data-upload_id="(\d+)"', page)
    names = re.findall(r'class="name" title="([^"]+)"', page)
    pick = None
    for uid, name in zip(ups, names):
        if name == want_name or (pick is None and name.lower().endswith(".zip")):
            pick = (uid, name)
            if name == want_name:
                break
    if not pick:
        raise RuntimeError(f"no upload found on {url}")
    uid, name = pick
    jj = json.loads(_post(op, f"{base}/file/{uid}?source=game_download", {"csrf_token": tok2}))
    if "url" not in jj:
        raise RuntimeError(f"itch download failed for {slug}: {jj}")
    tmp = dst + ".part"
    print(f"[dl] {name} ...")
    req = urllib.request.Request(jj["url"], headers={"User-Agent": UA})
    with op.open(req, timeout=900) as resp, open(tmp, "wb") as f:
        while True:
            b = resp.read(1 << 20)
            if not b:
                break
            f.write(b)
    os.replace(tmp, dst)
    print(f"[ok] {name} -> {os.path.getsize(dst)/1e6:.1f} MB")
    return dst


def save_jpeg(data, dst, max_side, quality=88):
    im = Image.open(io.BytesIO(data))
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGB")
    w, h = im.size
    if max(w, h) > max_side:
        s = max_side / max(w, h)
        im = im.resize((round(w * s), round(h * s)), Image.LANCZOS)
    im.save(dst, "JPEG", quality=quality, optimize=True)


def extract_gltf(zf, gltf_path, bin_path, dst_dir, tex_map):
    """Extract a glTF (+bin) and its images as downscaled JPEGs; tex_map maps uri -> (zip path, size, q)."""
    g = json.loads(zf.read(gltf_path).decode("utf-8"))
    os.makedirs(dst_dir, exist_ok=True)
    for b in g.get("buffers", []):
        name = os.path.basename(b["uri"])
        open(os.path.join(dst_dir, name), "wb").write(zf.read(os.path.join(os.path.dirname(gltf_path), b["uri"])))
    for im in g.get("images", []):
        uri = im["uri"]
        if uri not in tex_map:
            continue
        zpath, side, q = tex_map[uri]
        new = os.path.splitext(os.path.basename(uri))[0] + ".jpg"
        save_jpeg(zf.read(zpath), os.path.join(dst_dir, new), side, q)
        im["uri"] = new
    name = os.path.basename(gltf_path)
    open(os.path.join(dst_dir, name), "w", encoding="utf-8").write(json.dumps(g, separators=(",", ":")))
    print(f"[gltf] {name}: {len(g.get('images', []))} images")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="henker-node/assets", help="henker-node/assets directory")
    ap.add_argument("--repo", default=".", help="repository root (for 2D plates / fonts)")
    ap.add_argument("--cache", default=os.path.expanduser("~/.cache/quat-packs"))
    ap.add_argument("--fonts", default="/usr/share/fonts/truetype/dejavu")
    args = ap.parse_args()

    out = os.path.abspath(args.out)
    repo = os.path.abspath(args.repo)
    anim = os.path.join(out, "anim")
    ready = os.path.join(out, "ready")
    os.makedirs(anim, exist_ok=True)
    os.makedirs(ready, exist_ok=True)

    # 1) mocap clips (UAL1 only; it already contains Idle_Loop / Walk_Loop / Sword_Attack)
    ual_glb = os.path.join(anim, "UAL1_Standard.glb")
    if not (os.path.exists(ual_glb) and os.path.getsize(ual_glb) > 1_000_000):
        z = fetch_pack(*PACKS["ual"], args.cache)
        with zipfile.ZipFile(z) as zf:
            member = next(n for n in zf.namelist() if n.endswith("/Unreal-Godot/UAL1_Standard.glb"))
            open(ual_glb, "wb").write(zf.read(member))
            lic = next((n for n in zf.namelist() if n.lower().endswith("license.txt")), None)
            if lic:
                open(os.path.join(anim, "LICENSE-quaternius-cc0.txt"), "wb").write(zf.read(lic))
        print(f"[ual] UAL1_Standard.glb {os.path.getsize(ual_glb)/1e6:.2f} MB")

    # 2) base character (head/face) + ranger outfit (dark palette) as compact glTF
    base_gltf = os.path.join(ready, "Superhero_Male_FullBody.gltf")
    outfit_gltf = os.path.join(ready, "Male_Ranger.gltf")
    if not (os.path.exists(base_gltf) and os.path.exists(outfit_gltf)):
        z = fetch_pack(*PACKS["ubc"], args.cache)
        with zipfile.ZipFile(z) as zf:
            names = set(zf.namelist())
            def pick(*cands):
                for c in cands:
                    if UBC_DIR + c in names:
                        return UBC_DIR + c
                raise KeyError(cands)
            tex = {
                "T_Superhero_Male_Dark.png": (pick("T_Superhero_Male_Dark.png"), 1024, 90),
                "T_Superhero_Male_Normal.png": (pick("T_Superhero_Male_Normal.png"), 1024, 90),
                "T_Superhero_Male_Roughness.png": (pick("T_Superhero_Male_Roughness.png"), 512, 88),
                "T_Eye_Brown.png": (pick("T_Eye_Brown.png"), 256, 90),
                "T_Eye_Normal_png.png": (pick("T_Eye_Normal.png", "T_Eye_Normal_png.png"), 256, 90),
                "T_Hair_1_BaseColor.png": (pick("T_Hair_1_BaseColor.png"), 512, 88),
                "T_Hair_1_Normal_png.png": (pick("T_Hair_1_Normal.png", "T_Hair_1_Normal_png.png"), 512, 88),
            }
            extract_gltf(zf, UBC_DIR + "Superhero_Male_FullBody.gltf", UBC_DIR + "Superhero_Male_FullBody.bin", ready, tex)
            lic = next((n for n in zf.namelist() if n.lower().endswith("license_standard.txt")), None)
            if lic:
                open(os.path.join(ready, "LICENSE-quaternius-cc0.txt"), "wb").write(zf.read(lic))

        z = fetch_pack(*PACKS["outfits"], args.cache)
        with zipfile.ZipFile(z) as zf:
            tex = {
                "T_Ranger_BaseColor.png": (OUT_TEX + "T_Ranger_2_BaseColor.png", 1024, 90),  # dark palette
                "T_Ranger_Normal.png": (OUT_DIR + "T_Ranger_Normal.png", 1024, 90),
                "T_Ranger_ORM.png": (OUT_DIR + "T_Ranger_ORM.png", 1024, 90),
            }
            extract_gltf(zf, OUT_DIR + "Male_Ranger.gltf", OUT_DIR + "Male_Ranger.bin", ready, tex)

    # 3) 2D plates + fonts (already in the repo / system)
    for f in ("layered_bg.jpg", "layered_branches.jpg"):
        dst = os.path.join(out, f)
        if not os.path.exists(dst):
            shutil.copyfile(os.path.join(repo, f), dst)
    os.makedirs(os.path.join(out, "fonts"), exist_ok=True)
    for f in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf"):
        dst = os.path.join(out, "fonts", f)
        if not os.path.exists(dst):
            shutil.copyfile(os.path.join(args.fonts, f), dst)
    print("[done] assets prepared in", out)


if __name__ == "__main__":
    sys.exit(main())
