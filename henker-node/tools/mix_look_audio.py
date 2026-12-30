#!/usr/bin/env python3
"""Mix a Piper VO track with a subtle cold-wind ambience bed (ffmpeg only).

Output: 48 kHz stereo 16-bit WAV, exactly --duration seconds.
VO is placed at its natural time (t=0, its own lead-in stays untouched) at full
level. The wind bed is two decorrelated pink-noise channels (wide stereo),
low-passed ~340 Hz, slowly modulated, faded in 0.8 s / out 1.0 s and calibrated
to a target RMS (default -26 dBFS, inside the -24..-28 dBFS window).

Usage:
  python3 tools/mix_look_audio.py --vo out/vb001_look_test_full.mp3 \
      --out out/vb001_look_test_audio.wav --duration 10.0
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SR = 48000
FADE_IN = 0.8
FADE_OUT = 1.0


def run(cmd: list[str]) -> str:
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if p.returncode != 0:
        sys.stderr.write(p.stdout)
        raise SystemExit(f"ffmpeg failed ({p.returncode}): {' '.join(cmd)}")
    return p.stdout


def probe_volumedetect(path: Path) -> dict:
    """Return mean_volume, max_volume, n_samples (from volumedetect)."""
    out = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
               "-af", "volumedetect", "-f", "null", "-"])
    res = {}
    for key in ("mean_volume", "max_volume", "n_samples"):
        m = re.search(rf"{key}:\s*(-?[\d.]+|-inf)", out)
        if m:
            res[key] = float(m.group(1)) if m.group(1) != "-inf" else float("-inf")
    return res


def probe_ebur128(path: Path) -> dict:
    out = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
               "-filter_complex", "ebur128=peak=true", "-f", "null", "-"])
    # summary block is at the end; take the last I and true peak values
    i_vals = re.findall(r"I:\s*(-?[\d.]+)\s*LUFS", out)
    tp_vals = re.findall(r"Peak:\s*(-?[\d.]+|-inf)\s*dBFS", out)
    return {"integrated_lufs": float(i_vals[-1]) if i_vals else None,
            "true_peak_dbfs": float(tp_vals[-1]) if tp_vals else None}


def wind_graph(dur: float, seed: int = 0) -> str:
    """Two decorrelated pink-noise channels -> cold low-passed, slow-swell wind."""
    fo = max(0.0, dur - FADE_OUT)
    # slow swell: two sine LFOs per channel, phase-shifted for gentle stereo drift
    def chan(ch: int, ch_seed: int) -> str:
        ph = 0.9 if ch == 0 else 2.4
        return (
            f"anoisesrc=color=pink:r={SR}:amplitude=0.7:seed={ch_seed}:d={dur:.3f},"
            f"highpass=f=40,lowpass=f=340:poles=2,"
            f"volume='0.58+0.28*sin(2*PI*0.075*t+{ph})+0.14*sin(2*PI*0.21*t+{ph * 1.7:.2f})':eval=frame,"
            f"afade=t=in:st=0:d={FADE_IN}:curve=qsin,"
            f"afade=t=out:st={fo:.3f}:d={FADE_OUT}:curve=qsin"
        )
    return (
        f"{chan(0, 101 + seed)}[wl];{chan(1, 211 + seed)}[wr];"
        f"[wl][wr]join=inputs=2:channel_layout=stereo,"
        f"aformat=sample_fmts=fltp:sample_rates={SR}:channel_layouts=stereo[windraw]"
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vo", required=True, help="VO mp3/wav (starts at its natural time = t0)")
    ap.add_argument("--out", required=True, help="output WAV (48 kHz stereo, exact --duration)")
    ap.add_argument("--duration", type=float, default=10.0, help="total duration in seconds (default 10.0)")
    ap.add_argument("--wind-db", type=float, default=-26.0, help="target wind-bed RMS in dBFS (default -26)")
    ap.add_argument("--seed", type=int, default=0, help="offset added to noise seeds (default 0)")
    a = ap.parse_args()

    vo = Path(a.vo)
    out = Path(a.out)
    if not vo.exists():
        raise SystemExit(f"VO input not found: {vo}")
    out.parent.mkdir(parents=True, exist_ok=True)
    dur = a.duration

    with tempfile.TemporaryDirectory(prefix="look_audio_") as td:
        wind_wav = Path(td) / "wind.wav"
        # pass 1: render wind bed only, measure its RMS, then calibrate gain to target
        run(["ffmpeg", "-hide_banner", "-nostats", "-y", "-filter_complex", wind_graph(dur, a.seed),
             "-map", "[windraw]", "-t", f"{dur:.3f}", "-ar", str(SR), "-ac", "2",
             "-c:a", "pcm_f32le", str(wind_wav)])
        meas = probe_volumedetect(wind_wav)
        wind_raw_rms = meas.get("mean_volume", float("-inf"))
        if wind_raw_rms == float("-inf"):
            raise SystemExit("wind bed is silent?!")
        gain_db = a.wind_db - wind_raw_rms

        # pass 2: final mix (VO at full level + calibrated wind, safety limiter only for overs)
        fc = (
            f"[0:a]aresample={SR},aformat=sample_fmts=fltp:sample_rates={SR}:channel_layouts=stereo,"
            f"apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},asetpts=N/SR/TB[vo];"
            f"{wind_graph(dur, a.seed)};"
            f"[windraw]volume={gain_db:.2f}dB[wind];"
            f"[vo][wind]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
            f"alimiter=limit=0.891:level=false:attack=5:release=50[out]"
        )
        run(["ffmpeg", "-hide_banner", "-nostats", "-y", "-i", str(vo), "-filter_complex", fc,
             "-map", "[out]", "-t", f"{dur:.3f}", "-ar", str(SR), "-ac", "2",
             "-c:a", "pcm_s16le", str(out)])

    # -------- measurements / report --------
    fmt = json.loads(run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=sample_rate,channels,codec_name,duration,nb_frames:format=duration,size",
                          "-of", "json", str(out)]))
    st = fmt["streams"][0]
    ov = probe_volumedetect(out)
    loud = probe_ebur128(out)
    vo_info = json.loads(run(["ffprobe", "-v", "error", "-show_entries",
                              "format=duration:stream=sample_rate,channels", "-of", "json", str(vo)]))
    vo_dur = float(vo_info["format"]["duration"])

    print("=== mix_look_audio ===")
    print(f"VO        : {vo}  ({vo_dur:.3f} s, {vo_info['streams'][0]['sample_rate']} Hz, "
          f"{vo_info['streams'][0]['channels']} ch) -> starts at t=0")
    print(f"wind bed  : pink noise x2 (decorrelated L/R), highpass 40 Hz, lowpass 340 Hz, "
          f"slow LFO 0.075/0.21 Hz, fade in {FADE_IN:.1f}s / out {FADE_OUT:.1f}s")
    print(f"wind cal. : raw RMS {wind_raw_rms:.2f} dBFS, gain {gain_db:+.2f} dB -> target {a.wind_db:.1f} dBFS")
    print(f"output    : {out}")
    print(f"format    : {st['codec_name']} {st['sample_rate']} Hz {st['channels']} ch, "
          f"{float(fmt['format']['duration']):.3f} s, {int(fmt['format']['size'])} bytes")
    print(f"mixed     : mean_volume {ov.get('mean_volume')} dBFS, max_volume {ov.get('max_volume')} dBFS")
    print(f"loudness  : integrated {loud['integrated_lufs']} LUFS, true peak {loud['true_peak_dbfs']} dBFS")
    if vo_dur > dur + 1e-3:
        print(f"WARNING: VO is {vo_dur:.3f} s > {dur:.3f} s and was trimmed!", file=sys.stderr)
    elif vo_dur + 0.25 > dur:
        print(f"WARNING: VO ({vo_dur:.3f} s) leaves only {dur - vo_dur:.3f} s headroom in {dur:.3f} s!", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
