#!/usr/bin/env python3
"""Xarici AI səs (mp3/wav) + plan → berufe_lang formatlı words.json (karaoke vaxtları).

İstifadəçi AI səsi özü hazırlayır (fəsil-fəsil və ya tək fayl); bu alət faster-whisper
ilə ssenari sözlərini səsə bağlayır (tools/align_words.py əsasında) və çıxışı
berufe_lang.py-nin gözlədiyi sxemə çevirir:
    {episode, voice, duration, blocks[{id, chapter, ..., sentences[{text,t0,t1,
     tokens[{w,t0,t1}]}]}]}

Nümunələr:
  # fəsil-fəsil (tövsiyə): audio/ch00.mp3 .. ch08.mp3
  python3 tools/align_to_words.py --plan render/free-server/plans/vb001_henker.json \
      --audio-dir episodes/vb001-henker/audio --out out/words.json
  # tək fayl
  python3 tools/align_to_words.py --plan ... --audio episodes/vb001-henker/audio/vb001_full.mp3 \
      --out out/words.json

Çap edir: hər fəsilin matched ratio-su və ümumi wpm (səsin faktiki tempi —
ssenari uzunluğu qərarı üçün ilk testdə bunu ölçmək vacibdir).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from align_words import align_script_to_asr, split_words, transcribe_words  # noqa: E402


def audio_duration(path: str | Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)], check=True, capture_output=True, text=True).stdout
    return float(json.loads(out)["format"]["duration"])


def align_stream(script_words: list[str], audio_path: Path, model: str):
    asr = transcribe_words(audio_path, model)
    words, stats = align_script_to_asr(script_words, asr)
    return words, stats  # [[word, offset, dur], ...], stats


def build_words(plan: dict, stream: list[list], total_duration: float) -> dict:
    """Düz söz axınını (word, offset, dur) plan blok/cümlə strukturuna bölür."""
    idx = 0
    blocks_out = []
    for b in plan["blocks"]:
        sents_out = []
        for text in b["sentences"]:
            toks = text.split()
            n = len(toks)
            chunk = stream[idx:idx + n]
            idx += n
            if len(chunk) < n:  # axın bitib — son vaxta yapışdır, boş buraxma
                last_end = chunk[-1][1] + chunk[-1][2] if chunk else total_duration
                chunk = chunk + [[w, last_end, 0.15] for w in toks[len(chunk):]]
            tokens = [{"w": chunk[i][0], "t0": round(chunk[i][1], 3),
                       "t1": round(chunk[i][1] + chunk[i][2], 3)} for i in range(n)]
            # ekranda ssenari sözü görünür (ASR hərf səhvi deyil, orijinal mətn)
            for i, t in enumerate(tokens):
                t["w"] = toks[i]
            sents_out.append({"text": text, "t0": tokens[0]["t0"], "t1": tokens[-1]["t1"],
                              "tokens": tokens})
        blocks_out.append({"id": b["id"], "chapter": b.get("chapter"),
                           "chapter_num": b.get("chapter_num"),
                           "chapter_title": b.get("chapter_title"),
                           "title": b.get("title"), "sentences": sents_out})
    return {
        "episode": plan.get("episode"), "voice": "external-ai",
        "length_scale": None, "sample_rate": None,
        "duration": round(total_duration, 3),
        "lead_in": blocks_out[0]["sentences"][0]["t0"] if blocks_out else 0.0,
        "gaps": {"sentence": 0.0, "block": 0.0, "chapter": 0.0},
        "blocks": blocks_out,
        "_consumed_words": idx, "_stream_words": len(stream),
    }


def chapter_script(plan: dict, chapter: str) -> list[str]:
    words: list[str] = []
    for b in plan["blocks"]:
        if b.get("chapter") == chapter:
            for s in b["sentences"]:
                words.extend(s.split())
    return words


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--audio", help="tək səs faylı (tam epizod)")
    ap.add_argument("--audio-dir", help="fəsil-fəsil səs qovluğu: ch00.mp3, ch01.mp3, ...")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="small")
    ap.add_argument("--strict", action="store_true", help="matched ratio < 0.90 olsa exit 2")
    a = ap.parse_args()
    if bool(a.audio) == bool(a.audio_dir):
        raise SystemExit("--audio və ya --audio-dir-dən yalnız birini ver")

    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    stream: list[list] = []
    total_dur = 0.0
    worst_ratio = 1.0

    if a.audio:
        apath = Path(a.audio)
        full_words = [w for b in plan["blocks"] for s in b["sentences"] for w in s.split()]
        words, stats = align_stream(full_words, apath, a.model)
        stream = words
        total_dur = audio_duration(apath)
        worst_ratio = stats["ratio"]
        print(f"[audio] matched={stats['matched']}/{stats['script_words']} ratio={stats['ratio']:.3f} "
              f"asr_words={stats['asr_words']}")
    else:
        adir = Path(a.audio_dir)
        chapters = sorted({b.get("chapter") for b in plan["blocks"]})
        offset = 0.0
        for ch in chapters:
            cands = sorted(adir.glob(f"{ch}.*"))
            if not cands:
                raise SystemExit(f"fəsil səsi tapılmadı: {adir / (ch + '.mp3')}")
            cpath = cands[0]
            d = audio_duration(cpath)
            words, stats = align_stream(chapter_script(plan, ch), cpath, a.model)
            worst_ratio = min(worst_ratio, stats["ratio"])
            print(f"[{ch}] {cpath.name} matched={stats['matched']}/{stats['script_words']} "
                  f"ratio={stats['ratio']:.3f} dur={d:.1f}s")
            stream.extend([[w, round(off + offset, 3), dur] for w, off, dur in words])
            offset += d
        total_dur = offset

    out = build_words(plan, stream, total_dur)
    total_script_words = sum(len(s.split()) for b in plan["blocks"] for s in b["sentences"])
    wpm = total_script_words / (total_dur / 60.0) if total_dur else 0.0
    print(f"ümumi: {total_script_words} söz / {total_dur/60:.2f} dəq = {wpm:.1f} wpm | "
          f"consumed={out['_consumed_words']}/{out['_stream_words']}")
    meta = {"_consumed_words": out.pop("_consumed_words"), "_stream_words": out.pop("_stream_words")}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"yazıldı: {a.out} (meta {meta})")
    if a.strict and worst_ratio < 0.90:
        print("XƏBƏRDARLIQ: matched ratio < 0.90 — səs ssenaridən yayınır, fəsil yenidən yazılmalıdır")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
