#!/usr/bin/env python3
"""Flow planına məlumat kartlarını əlavə edir (script.md ON SCREEN-dən).

Əsas planda (vb001_henker_plan.json) yalnız 1,3,7,18,19 bloklarında cards var;
aşağıdakı blokların kartları ON SCREEN-də olsa da plana köçürülməmişdi.
Bu alət flow planını (flow_plan.py çıxışı) yerində yeniləyir — idempotentdir.

İstifadə: python3 tools/flow_patch_cards.py --plan vb001_henker_flow.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

CARDS = {
    5: ["SCHÄFER · MÜLLER · TÜRMER · BADER · LEINEWEBER",
        "DIE FAHRENDEN: LUMPENSAMMLER · SPIELLEUTE",
        "KESSELFICKER · HAUSIERER · GASSENKEHRER",
        "BÜTTEL · KÖHLER · ABDECKER · TOTENGRÄBER"],
    9: ["MEISTERBRIEF"],
    12: ["STADTRAT ✕", "RICHTER ✕", "VORMUND ✕", "SCHWEIZ", "DEUTSCHLAND"],
    13: ["15 TALER · ENTHAUPTUNG", "25 TALER · MIT VERBRENNUNG", "12. DEZEMBER 1792"],
    14: ["CHUR · 1575"],
    15: ["OBEN: MEISTER", "UNTEN: UNREIN"],
    17: ["18. JAHRHUNDERT · AUFHEBUNG", "1817"],
    20: ["ABDECKER · SCHINDER · WASENMEISTER", "NÄCHSTES VIDEO: ABDECKER"],
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", required=True, help="flow plan JSON (yerində yenilənir)")
    a = ap.parse_args()
    p = Path(a.plan)
    plan = json.loads(p.read_text(encoding="utf-8"))
    changed = 0
    for block in plan.get("blocks", []):
        bid = int(block.get("id", 0))
        if bid in CARDS and block.get("cards") != CARDS[bid]:
            block["cards"] = CARDS[bid]
            changed += 1
    p.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"cards yeniləndi: {changed} blok -> {a.plan}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
