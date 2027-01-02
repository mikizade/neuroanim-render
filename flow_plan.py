#!/usr/bin/env python3
"""Flow şəkilləri qovluğu → berufe_lang üçün flow planı + registry əlavələri.

Adlandırma: s<BB>_<NN>.png  (BB = blok id, 2 rəqəm; NN = blokdakı şəkil nömrəsi)
  episodes/vb001-henker/images/s01_01.png ... s20_04.png

Etdiyi: şəkilləri assets/berufe/bg/flow_<BB>_<NN>.png kimi köçürür (PNG-yə çevirir),
registry-yə bg qeydləri əlavə edir (mövcudları dəyişmir), planın surətində hər blokun
bgs-ini öz şəkilləri ilə əvəz edir, cast-ı boşaldır (Flow şəkli tam səhnədir),
plana motion bloku əlavə edir (7 san kəsim, push/pull zoom, hissəciklər, duman).

Nümunə:
  python3 tools/flow_plan.py --plan render/free-server/plans/vb001_henker.json \
      --images episodes/vb001-henker/images \
      --registry render/free-server/assets/berufe/registry.json \
      --assets-dir render/free-server/assets/berufe \
      --out-plan render/free-server/plans/vb001_henker_flow.json \
      --out-registry out/berufe_registry_flow.json
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path

from PIL import Image

NAME_RE = re.compile(r"^s(\d\d)_(\d\d)\.(png|jpe?g|webp)$", re.IGNORECASE)


def scan_images(images_dir: Path) -> dict[int, list[Path]]:
    grouped: dict[int, list[Path]] = {}
    for p in sorted(images_dir.iterdir()):
        m = NAME_RE.match(p.name)
        if not m:
            print(f"XƏBƏRDARLIQ: ad uyğun deyil, atlanır -> {p.name} (gözlənilən sBB_NN.png)")
            continue
        grouped.setdefault(int(m.group(1)), []).append(p)
    for v in grouped.values():
        v.sort(key=lambda p: p.name)
    return grouped


def build(image_groups: dict[int, list[Path]], plan: dict, episode_id: str,
          assets_dir: Path, shot_seconds: float = 7.0, zoom: float = 0.12) -> tuple[dict, dict, list[int]]:
    new_plan = copy.deepcopy(plan)
    new_plan["motion"] = {"enabled": True, "shot_seconds": shot_seconds, "zoom": zoom,
                          "bob_px": 2.0, "particles": True, "fog": True}
    bg_dir = assets_dir / "bg"
    bg_dir.mkdir(parents=True, exist_ok=True)
    entries: dict[str, dict] = {}
    missing: list[int] = []
    for b in new_plan["blocks"]:
        bid = int(b["id"])
        files = image_groups.get(bid, [])
        if not files:
            missing.append(bid)
            continue
        ids = []
        for p in files:
            seq = int(NAME_RE.match(p.name).group(2))
            fid = f"flow_{bid:02d}_{seq:02d}"
            im = Image.open(p).convert("RGB")
            im.save(bg_dir / f"{fid}.png", optimize=True)
            entries[fid] = {"id": fid, "name_de": p.name, "name_az": "Flow səhnə şəkli",
                            "file": f"bg/{fid}.png", "width": im.width, "height": im.height,
                            "used_in": [episode_id]}
            ids.append(fid)
        b["bgs"] = ids
        b["cast"] = []  # Flow şəkli tam kompozisiyadır; cast PNG üst-üstə qoyulmur
    return new_plan, entries, missing


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--images", required=True)
    ap.add_argument("--registry", required=True, help="mövcud berufe registry.json")
    ap.add_argument("--assets-dir", required=True, help="assets/berufe qovluğu (bg/ altına köçürür)")
    ap.add_argument("--out-plan", required=True)
    ap.add_argument("--out-registry", required=True)
    ap.add_argument("--episode-id", default=None)
    ap.add_argument("--shot-seconds", type=float, default=7.0)
    ap.add_argument("--zoom", type=float, default=0.12)
    ap.add_argument("--allow-missing", action="store_true")
    a = ap.parse_args()

    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    reg = json.loads(Path(a.registry).read_text(encoding="utf-8"))
    ep = a.episode_id or plan.get("episode") or "flow"
    groups = scan_images(Path(a.images))
    new_plan, entries, missing = build(groups, plan, ep, Path(a.assets_dir),
                                       a.shot_seconds, a.zoom)

    have = {e["id"] for e in reg.get("backgrounds", [])}
    added = 0
    for fid, e in entries.items():
        if fid not in have:
            reg.setdefault("backgrounds", []).append(e)
            added += 1

    Path(a.out_plan).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out_plan).write_text(json.dumps(new_plan, ensure_ascii=False, indent=1), encoding="utf-8")
    Path(a.out_registry).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out_registry).write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")

    n_img = len(entries)
    print(f"şəkil: {n_img} | yeni registry bg: +{added} | blok əhatəsi: "
          f"{len(new_plan['blocks']) - len(missing)}/{len(new_plan['blocks'])}")
    print(f"plan -> {a.out_plan}\nregistry -> {a.out_registry}")
    if missing:
        print(f"ŞƏKİLİ OLMAYAN BLOKLAR: {missing}")
        return 0 if a.allow_missing else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
