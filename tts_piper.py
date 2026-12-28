#!/usr/bin/env python3
"""Open-source TTS on the server — Piper (CC0 German voice) + word timing.

Reads a render plan (`plans/vb001_henker.json`), synthesizes every sentence with
Piper's Python API (with phoneme alignments via `onnx`), places sentences on the
video timeline (lead-in, sentence/block/chapter gaps) and writes:

  out/vo/<episode>_full.wav / .mp3   full narration track
  out/vo/words.json                  sentence + word timings (absolute, seconds)
  out/vo/summary.json                durations / WPM per chapter

Usage:
  python3 tts_piper.py --plan plans/vb001_henker.json --out out/vo
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import urllib.request
import wave
from pathlib import Path

import numpy as np

HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


def voice_paths(voice: str) -> tuple[str, str]:
    """de_DE-thorsten-high -> ('de/de_DE/thorsten/high/...onnx', ...json)"""
    m = re.match(r"^([a-z]{2}_[A-Z]{2})-([A-Za-z0-9_]+)-(x_low|low|medium|high)$", voice)
    if not m:
        raise SystemExit(f"Unsupported voice id: {voice}")
    lang, name, quality = m.groups()
    fam = lang.split("_")[0]
    base = f"{fam}/{lang}/{name}/{quality}/{voice}"
    return f"{base}.onnx", f"{base}.onnx.json"


def download_voice(voice: str, models_dir: Path) -> tuple[Path, Path]:
    models_dir.mkdir(parents=True, exist_ok=True)
    onnx_rel, json_rel = voice_paths(voice)
    onnx = models_dir / f"{voice}.onnx"
    cfg = models_dir / f"{voice}.onnx.json"
    for rel, dst in ((onnx_rel, onnx), (json_rel, cfg)):
        if dst.exists() and dst.stat().st_size > 0:
            continue
        print(f"download {rel} -> {dst}", flush=True)
        tmp = dst.with_suffix(dst.suffix + ".part")
        req = urllib.request.Request(f"{HF_BASE}/{rel}", headers={"User-Agent": "verlorene-berufe-tts"})
        with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f, length=1 << 20)
        tmp.replace(dst)
    return onnx, cfg


# ---------------------------------------------------------------------------
# word timing from Piper phoneme alignments
# ---------------------------------------------------------------------------
def _groups_from_alignments(chunk_alignments, sr: int):
    """Split phoneme alignments (per synthesized chunk) into spoken word groups: [(t0, t1)]."""
    groups: list[list] = []
    cur = None
    t = 0.0
    for alignments in chunk_alignments:
        for al in alignments:
            dur = al.num_samples / float(sr)
            ch = al.phoneme
            if ch == " ":
                if cur is not None:
                    cur["end"] = t
                    cur = None
            else:
                if cur is None:
                    cur = {"start": t, "end": t + dur, "ph": [], "lead": 0.0, "tail": 0.0}
                    groups.append(cur)
                if ch in ("^",) and not cur["ph"]:
                    cur["lead"] += dur
                elif ch in ("$",):
                    cur["tail"] += dur
                else:
                    cur["ph"].append(ch)
                cur["end"] = t + dur
            t += dur
        # chunk boundary == word boundary
        if cur is not None:
            cur["end"] = t
            cur = None
    out = []
    for g in groups:
        t0 = g["start"] + g["lead"]
        t1 = g["end"] - g["tail"]
        if t1 < t0:
            t1 = t0
        if g["ph"]:
            out.append((t0, t1))
    return out


def _token_group_count(voice, token: str) -> int:
    try:
        ph = voice.phonemize(token)
    except Exception:
        return 1
    s = "".join("".join(x) for x in ph)
    return len([g for g in s.split(" ") if g.strip()])


def _map_tokens(voice, tokens: list[str], groups, dur: float, debug: bool = False):
    """Map display tokens (text.split()) onto spoken phoneme groups."""
    counts = [_token_group_count(voice, t) for t in tokens]
    total = sum(counts)
    if debug and total != len(groups):
        print(f"    [align mismatch] tokens={len(tokens)} expected_groups={total} got={len(groups)} "
              f"counts={list(zip(tokens, counts))}", flush=True)
    if total != len(groups) or total == 0:
        # fallback: proportional to character weight, monotonic
        weights = [max(1, len(re.sub(r"[^\wÄÖÜäöüß0-9]", "", t)) or 1) for t in tokens]
        acc = 0
        spans = []
        for w in weights:
            a = dur * acc / sum(weights)
            acc += w
            b = dur * acc / sum(weights)
            spans.append([a, b])
        return [[round(a, 3), round(b, 3)] for a, b in spans], False
    spans = []
    gi = 0
    for tok, n in zip(tokens, counts):
        if n == 0:
            t = groups[min(gi, len(groups) - 1)][0] if groups else 0.0
            spans.append([t, t])
            continue
        a = groups[gi][0]
        b = groups[gi + n - 1][1]
        spans.append([a, max(a, b)])
        gi += n
    return [[round(a, 3), round(b, 3)] for a, b in spans], True


def _synth_sentence(voice, text: str, syn_config):
    """Returns (float32 mono audio, sample_rate, [alignment list per chunk], ok)."""
    chunks = []
    sr = None
    aligns_per_chunk = []
    for chunk in voice.synthesize(text, syn_config, include_alignments=True):
        if sr is None:
            sr = chunk.sample_rate
        chunks.append(chunk.audio_float_array.astype(np.float32))
        if chunk.phoneme_alignments:
            aligns_per_chunk.append(chunk.phoneme_alignments)
        else:
            aligns_per_chunk.append(None)
    if not chunks:
        return np.zeros(1, dtype=np.float32), sr or 22050, [], False
    audio = np.concatenate(chunks) if len(chunks) > 1 else chunks[0]
    ok = all(a is not None for a in aligns_per_chunk)
    return audio, sr, aligns_per_chunk, ok


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True, help="render plan JSON (plans/vb001_henker.json)")
    ap.add_argument("--voice", default=None, help="override Piper voice id (default: plan.voice.voice)")
    ap.add_argument("--length-scale", type=float, default=None, help="override phoneme length scale")
    ap.add_argument("--models-dir", default="models_piper")
    ap.add_argument("--out", default="out/vo")
    ap.add_argument("--only-block", type=int, default=0, help="test only one block id (0 = full)")
    ap.add_argument("--no-mp3", action="store_true")
    a = ap.parse_args()

    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    vcfg = plan.get("voice") or {}
    voice_id = a.voice or vcfg.get("voice", "de_DE-thorsten-high")
    length_scale = a.length_scale if a.length_scale is not None else float(vcfg.get("length_scale", 1.55))
    gaps = plan.get("gaps") or {}
    g_lead = float(gaps.get("lead_in", 0.9))
    g_sent = float(gaps.get("sentence", 0.16))
    g_block = float(gaps.get("block", 0.55))
    g_chap = float(gaps.get("chapter", 0.9))
    g_tail = float(gaps.get("tail", 2.2))

    onnx, cfg_path = download_voice(voice_id, Path(a.models_dir))

    # piper-tts >= 1.9 exposes PiperVoice/SynthesisConfig at package root
    from piper_tts import PiperVoice, SynthesisConfig

    voice = PiperVoice.load(str(onnx), config_path=str(cfg_path), include_alignments=True)
    syn_config = SynthesisConfig(length_scale=length_scale, noise_scale=0.667, noise_w_scale=0.8,
                                 normalize_audio=True)

    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    blocks = plan["blocks"]
    if a.only_block:
        blocks = [b for b in blocks if b["id"] == a.only_block]

    # --- pass 1: synthesize sentences, collect audio chunks + timings -------------
    t = g_lead
    sr_global = None
    placed: list[tuple[float, np.ndarray]] = []
    timed_blocks = []
    prev_chapter = None
    prev_block = None
    n_fallback = 0
    for bi, blk in enumerate(blocks):
        ch = blk["chapter"]
        if prev_block is not None:
            t += g_chap if ch != prev_chapter else g_block
        prev_chapter, prev_block = ch, blk["id"]
        sents_out = []
        for si, text in enumerate(blk["sentences"]):
            if si > 0:
                t += g_sent
            text = re.sub(r"\s+", " ", text).strip()
            audio, sr, aligns, ok = _synth_sentence(voice, text, syn_config)
            if sr_global is None:
                sr_global = sr
            if sr != sr_global:
                raise SystemExit(f"sample rate mismatch {sr} vs {sr_global}")
            dur = len(audio) / float(sr)
            tokens = text.split()
            if ok:
                groups = _groups_from_alignments(aligns, sr)
                spans, matched = _map_tokens(voice, tokens, groups, dur, debug=True)
                if not matched:
                    n_fallback += 1
            else:
                spans, matched = _map_tokens(voice, tokens, [], dur)
                n_fallback += 1
            toks = [{"w": w, "t0": round(t + a0, 3), "t1": round(t + a1, 3)}
                    for w, (a0, a1) in zip(tokens, spans)]
            # keep token times monotonic and inside the sentence
            prev = t
            for tk in toks:
                if tk["t0"] < prev:
                    tk["t0"] = round(prev, 3)
                if tk["t1"] < tk["t0"]:
                    tk["t1"] = tk["t0"]
                prev = tk["t0"]
            placed.append((t, audio))
            sents_out.append({"text": text, "t0": round(t, 3), "t1": round(t + dur, 3),
                              "tokens": toks, "aligned": bool(matched and ok)})
            print(f"  b{blk['id']:02d} s{si + 1:02d} {t:7.2f}–{t + dur:7.2f}  {len(tokens):2d}w  {text[:60]}",
                  flush=True)
            t += dur
        timed_blocks.append({"id": blk["id"], "chapter": ch, "chapter_num": blk.get("chapter_num"),
                             "chapter_title": blk.get("chapter_title"), "title": blk.get("title"),
                             "sentences": sents_out})

    total_dur = t + g_tail
    sr = sr_global or 22050
    full = np.zeros(int(math.ceil(total_dur * sr)), dtype=np.float32)
    for start, audio in placed:
        i0 = int(round(start * sr))
        i1 = min(len(full), i0 + len(audio))
        full[i0:i1] += audio[: i1 - i0]

    ep = plan.get("episode", "ep")
    wav_path = out_dir / f"{ep}_full.wav"
    peak = float(np.max(np.abs(full))) if len(full) else 1.0
    gain = (10 ** (-1.0 / 20.0)) / peak if peak > 0 else 1.0
    pcm = np.clip(full * gain, -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype(np.int16)
    with wave.open(str(wav_path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm16.tobytes())
    mp3_path = out_dir / f"{ep}_full.mp3"
    if not a.no_mp3 and shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav_path),
                        "-codec:a", "libmp3lame", "-q:a", "3", str(mp3_path)], check=True)

    words = {"episode": ep, "voice": voice_id, "length_scale": length_scale,
             "sample_rate": sr, "duration": round(total_dur, 3), "lead_in": g_lead,
             "gaps": {"sentence": g_sent, "block": g_block, "chapter": g_chap, "tail": g_tail},
             "blocks": timed_blocks}
    (out_dir / "words.json").write_text(json.dumps(words, ensure_ascii=False, indent=1) + "\n",
                                        encoding="utf-8")

    # summary per chapter
    chap_rows = {}
    order = []
    for b in timed_blocks:
        key = b["chapter"]
        if key not in chap_rows:
            chap_rows[key] = {"name": key, "chapter_title": b.get("chapter_title"),
                              "sentences": 0, "words": 0, "t0": 1e9, "t1": 0.0}
            order.append(key)
        r = chap_rows[key]
        for s in b["sentences"]:
            r["sentences"] += 1
            r["words"] += len(s["tokens"])
            r["t0"] = min(r["t0"], s["t0"])
            r["t1"] = max(r["t1"], s["t1"])
    rows = []
    for k in order:
        r = chap_rows[k]
        dur = r["t1"] - r["t0"]
        rows.append({"name": r["name"], "chapter_title": r["chapter_title"], "sentences": r["sentences"],
                     "words": r["words"], "t0": round(r["t0"], 2), "duration_s": round(dur, 2),
                     "wpm": round(r["words"] / (dur / 60), 1) if dur > 0 else 0})
    nsent = sum(r["sentences"] for r in rows)
    nwords = sum(r["words"] for r in rows)
    report = {"engine": "piper", "voice": voice_id, "length_scale": length_scale,
              "episode": ep, "chapters": rows, "sentences": nsent, "total_words": nwords,
              "total_duration_s": round(total_dur, 2),
              "total_min": f"{int(total_dur // 60)}:{int(total_dur % 60):02d}",
              "wpm": round(nwords / (total_dur / 60), 1) if total_dur else 0,
              "sentence_gaps": {"sentence": g_sent, "block": g_block, "chapter": g_chap,
                                "lead_in": g_lead, "tail": g_tail},
              "unaligned_sentences": n_fallback,
              "audio_wav": wav_path.name, "audio_mp3": mp3_path.name if mp3_path.exists() else None}
    (out_dir / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                          encoding="utf-8")
    print(f"TOTAL: {nsent} sentences · {nwords} words · {report['total_min']} ({total_dur:.1f} s) · "
          f"{report['wpm']} wpm · unaligned {n_fallback}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
