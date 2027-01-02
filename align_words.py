#!/usr/bin/env python3
"""Word-level alignment for Gemini TTS (or any audio) → karaoke word timings.

Gemini TTS gives no WordBoundary events. This script transcribes the audio with
faster-whisper (CPU, word_timestamps) and maps the *script* words onto the
acoustic timings, so the output has the same format as Edge TTS vo_words.json:
    [["Im", 0.0, 0.22], ["Dorf", 0.22, 0.38], ...]   # word, offset_sec, duration_sec

Run (isolated uv env, no global install):
  uv run --with faster-whisper python tools/align_words.py \
      --audio /tmp/opencode/gem_test1.wav \
      --text "Bis 1817 galt dein Beruf als anrüchig. Der Abdecker holte die toten Tiere aus der Stadt." \
      --out /tmp/opencode/gem_test1_words.json

Model: faster-whisper "small" (int8 CPU) by default; cached in ~/.cache/verlorene-berufe/fw_models.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

WORD_RE = re.compile(r"[0-9A-Za-zÄÖÜäöüß]+(?:[’'\-–][0-9A-Za-zÄÖÜäöüß]+)*")
DEFAULT_MODEL = "small"
DEFAULT_CACHE = Path.home() / ".cache" / "verlorene-berufe" / "fw_models"


def norm(w: str) -> str:
    w = w.lower().replace("’", "'").replace("–", "-")
    w = re.sub(r"[^0-9a-zäöüß\-]", "", w)
    return w


def split_words(text: str) -> list[str]:
    return WORD_RE.findall(text)


def _decode16k(audio_path: str | Path) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(audio_path), "-ac", "1", "-ar", "16000",
         "-f", "f32le", "-"],
        check=True, capture_output=True,
    ).stdout
    return np.frombuffer(raw, np.float32).astype(np.float32)


def transcribe_words(audio_path: str | Path, model_name: str = DEFAULT_MODEL) -> list[dict]:
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device="cpu", compute_type="int8",
                         download_root=str(DEFAULT_CACHE))
    audio = _decode16k(audio_path)
    segments, _info = model.transcribe(audio, language="de", word_timestamps=True,
                                       vad_filter=True, condition_on_previous_text=False)
    out: list[dict] = []
    for seg in segments:
        for w in seg.words:
            out.append({"word": w.word.strip(), "start": float(w.start), "end": float(w.end)})
    return out


def _interp(tokens: list[str], t0: float, t1: float, i: int) -> tuple[float, float]:
    n = len(tokens)
    w = [max(1, len(t)) for t in tokens]
    tot = sum(w)
    a = sum(w[:i]) / tot
    b = sum(w[: i + 1]) / tot
    s = t0 + (t1 - t0) * a
    e = t0 + (t1 - t0) * b
    return s, e


def align_script_to_asr(script_words: list[str], asr: list[dict]) -> tuple[list[list], dict]:
    """Map script words to ASR word times using sequence alignment + fuzzy fallback."""
    asr_tokens = [norm(w["word"]) for w in asr]
    scr_tokens = [norm(w) for w in script_words]
    n, m = len(script_words), len(asr)
    spans: list[tuple[float, float] | None] = [None] * n

    if m == 0:
        return [[w, 0.0, 0.0] for w in script_words], {"asr_words": 0, "matched": 0, "ratio": 0.0}

    sm = difflib.SequenceMatcher(a=scr_tokens, b=asr_tokens, autojunk=False)
    matched = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                spans[i1 + k] = (asr[j1 + k]["start"], asr[j1 + k]["end"])
                matched += 1
        elif tag == "replace":
            # map each script token to the best remaining ASR token in this block
            used: set[int] = set()
            for i in range(i1, i2):
                best_j, best_r = None, 0.0
                for j in range(j1, j2):
                    if j in used:
                        continue
                    r = difflib.SequenceMatcher(a=scr_tokens[i], b=asr_tokens[j]).ratio()
                    if r > best_r:
                        best_j, best_r = j, r
                if best_j is not None and best_r >= 0.55:
                    used.add(best_j)
                    spans[i] = (asr[best_j]["start"], asr[best_j]["end"])
                    matched += 1

    # unmatched script words → interpolate between nearest matched neighbours
    matched_idx = [i for i, s in enumerate(spans) if s is not None]
    if matched_idx:
        # before first
        first = matched_idx[0]
        if first > 0:
            t0 = max(0.0, spans[first][0] - 0.12 * (spans[first][0] - 0.0))
            t_start = 0.0 if first == 0 else max(0.0, spans[first][0] - 0.25 * first)
            for i in range(0, first):
                spans[i] = _interp(script_words[:first], t_start, spans[first][0], i)
        # after last
        last = matched_idx[-1]
        if last < n - 1:
            end_audio = asr[-1]["end"] + 0.35 * (n - 1 - last)
            tail = script_words[last + 1:]
            for k, i in enumerate(range(last + 1, n)):
                spans[i] = _interp(tail, spans[last][1], max(end_audio, spans[last][1] + 0.25 * len(tail)), k)
        # gaps
        for a, b in zip(matched_idx, matched_idx[1:]):
            if b - a > 1:
                gap_tokens = script_words[a + 1:b]
                for k, i in enumerate(range(a + 1, b)):
                    spans[i] = _interp(gap_tokens, spans[a][1], spans[b][0], k)
    else:
        tot = max(0.1, asr[-1]["end"] - asr[0]["start"])
        for i in range(n):
            spans[i] = _interp(script_words, asr[0]["start"], asr[-1]["end"], i)

    # enforce monotonic, minimum duration
    out: list[list] = []
    prev = 0.0
    for i, w in enumerate(script_words):
        s, e = spans[i]  # type: ignore[misc]
        s = max(prev, s)
        e = max(e, s + 0.06)
        out.append([w, round(s, 3), round(e - s, 3)])
        prev = s + 0.02
    # trim overlaps
    for i in range(len(out) - 1):
        s, d = out[i][1], out[i][2]
        nxt = out[i + 1][1]
        if s + d > nxt - 0.01:
            out[i][2] = round(max(0.05, nxt - s - 0.01), 3)
    stats = {"script_words": n, "asr_words": m, "matched": matched,
             "ratio": round(matched / max(1, n), 3)}
    return out, stats


def align(audio_path: str | Path, text: str, out_path: str | Path | None = None,
          model_name: str = DEFAULT_MODEL) -> dict:
    script_words = split_words(text)
    asr = transcribe_words(audio_path, model_name)
    words, stats = align_script_to_asr(script_words, asr)
    res = {"audio": str(audio_path), "words": words, **stats}
    if out_path is not None:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
        res["out"] = str(p)
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--audio", required=True)
    ap.add_argument("--text")
    ap.add_argument("--text-file")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    a = ap.parse_args()
    text = a.text or (Path(a.text_file).read_text(encoding="utf-8") if a.text_file else "")
    if not text.strip():
        raise SystemExit("give --text or --text-file")
    res = align(a.audio, text, a.out, a.model)
    print(json.dumps({k: v for k, v in res.items() if k != "words"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
