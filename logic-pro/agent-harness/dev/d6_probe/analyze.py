"""Offline analysis of the D6 probe stems (see probe.py). python3 analyze.py STEMS_DIR"""
import sys
from pathlib import Path

import numpy as np

from cli_anything.logic_pro.core import analysis

TEMPO = 88.0
BEAT = 60.0 / TEMPO
HOLDS = [(2, 1), (5, 2), (9, 4), (15, 8)]
WIN = 0.05


def env(x, sr):
    n = int(WIN * sr)
    frames = len(x) // n
    r = np.sqrt(np.mean(x[: frames * n].reshape(frames, n) ** 2, axis=1) + 1e-12)
    return 20 * np.log10(r)


def db_at(e, t0, t1):
    a, b = int(t0 / WIN), max(int(t0 / WIN) + 1, int(t1 / WIN))
    seg = e[a:b]
    return float(20 * np.log10(np.sqrt(np.mean((10 ** (seg / 20)) ** 2)))) if len(seg) else -120.0


def fx(path):
    a = analysis.load_audio(str(path))
    x = a.samples
    sr = a.sr
    if x.ndim > 1:
        x = x.mean(axis=1)
    e = env(x, sr)
    print(f"\n{path.stem}")
    for bar, held in HOLDS:
        on = (bar - 1) * 4 * BEAT
        off = on + held * 4 * BEAT
        first = db_at(e, on, on + BEAT)
        last = db_at(e, off - BEAT, off)
        last8 = db_at(e, off - BEAT / 2, off)
        seg = e[int(on / WIN): int((off + 4 * BEAT) / WIN)]
        peak_t = on + int(np.argmax(seg)) * WIN
        # quarters of the hold
        q = [round(db_at(e, on + k * held * BEAT, on + (k + 1) * held * BEAT), 1) for k in range(4)]
        after = db_at(e, off + BEAT, off + 2 * BEAT)
        print(f"  {held} bar(s): quarters {q} first beat {first:.1f} last beat {last:.1f} "
              f"last 8th {last8:.1f} | peak {peak_t - off:+.2f} s from note-off "
              f"({e[int(peak_t / WIN)]:.1f} dB) | beat 2 after off {after:.1f}")


def centroid(path):
    a = analysis.load_audio(str(path))
    x = a.samples
    sr = a.sr
    if x.ndim > 1:
        x = x.mean(axis=1)
    out = []
    for bar in range(8):
        s = x[int(bar * 4 * BEAT * sr): int((bar * 4 + 3.5) * BEAT * sr)]
        spec = np.abs(np.fft.rfft(s * np.hanning(len(s))))
        f = np.fft.rfftfreq(len(s), 1 / sr)
        out.append(round(float((spec * f).sum() / (spec.sum() + 1e-12))))
    rms = round(20 * np.log10(np.sqrt(np.mean(x[: int(32 * BEAT * sr)] ** 2)) + 1e-12), 1)
    print(f"  {path.stem:24s} centroid per bar {out}  rms {rms}")


def main(d):
    d = Path(d)
    for name in ["Cymbal Swell", "Noise Sweep", "Forever Riser", "Rise Above", "Gritty Riser",
                 "Zippy Build-Up"]:
        fx(d / f"{name}.wav")
    print("\nCC ramps (stem order: cc74, cc1, none)")
    for name in ["Classic Analog Pad", "House Chords", "Deep Techno Chords"]:
        for suffix in ("", "_1", "_2"):
            centroid(d / f"{name}{suffix}.wav")


if __name__ == "__main__":
    main(sys.argv[1])
