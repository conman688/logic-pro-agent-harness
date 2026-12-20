"""Probe 3 analysis: per sound, CC74 response and home value. python3 analyze3.py PROBE3_DIR

Per beat (a chord struck every beat at 120 BPM): spectral centroid of the beat's first 0.4 s.
Beats 0-7 have no CC (the patch's own sound: its median is the reference); beats 8-39 carry
CC74 0 -> 127 (value at beat b's start = 127 * (b - 8) * 4 / 127). Response = centroid at the
ramp's top beats / bottom beats. Home = the CC74 value of the ramp beat whose centroid is
closest (in log frequency) to the reference."""
import json
import sys
from pathlib import Path

import numpy as np

from cli_anything.logic_pro.core import analysis

TEMPO = 120.0
BEAT = 60 / TEMPO
RAMP_START, RAMP_BEATS = 8, 32


def centroid(x, sr):
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    f = np.fft.rfftfreq(len(x), 1 / sr)
    return float((spec * f).sum() / (spec.sum() + 1e-12))


def cc_at(beat):   # the 16th-step ramp: value of the first step in this beat
    k = (beat - RAMP_START) * 4
    return round(127 * k / (RAMP_BEATS * 4 - 1))


def main(d):
    rows = {}
    for batch in sorted(Path(d).glob("batch*")):
        log = json.loads((batch / "log.json").read_text())
        stems = {p.stem: p for p in (batch / "stems").glob("*.wav")}
        for name, loaded in zip(log["names"], log["loaded"]):
            if loaded.startswith("FAILED"):
                rows[name] = {"error": loaded}
                continue
            p = stems.get(name)
            if p is None:
                rows[name] = {"error": f"no stem (have {sorted(stems)[:3]}...)"}
                continue
            a = analysis.load_audio(str(p))
            c, lv = [], []
            for b in range(RAMP_START + RAMP_BEATS):
                seg = a.samples[int(b * BEAT * a.sr): int((b * BEAT + 0.4) * a.sr)]
                c.append(centroid(seg, a.sr))
                lv.append(10 * np.log10(np.mean(seg ** 2) + 1e-12))
            ref = float(np.median(c[2:RAMP_START]))
            ramp = c[RAMP_START:]
            low, high = float(np.median(ramp[:3])), float(np.median(ramp[-3:]))
            k = int(np.argmin([abs(np.log(x / ref)) for x in ramp]))
            rows[name] = {"ref_hz": round(ref), "cc0_hz": round(low), "cc127_hz": round(high),
                          "ratio": round(high / max(low, 1.0), 2),
                          "home": cc_at(RAMP_START + k), "home_hz": round(ramp[k]),
                          "level_db": round(float(np.median(lv[2:RAMP_START])), 1)}
    for name, r in sorted(rows.items(), key=lambda kv: -kv[1].get("ratio", 0)):
        print(f"{name:28s} {r}")
    Path(d, "cc74.json").write_text(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main(sys.argv[1])
