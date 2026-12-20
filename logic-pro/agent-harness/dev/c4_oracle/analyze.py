"""Annotated render: every note our renderer would make, tagged with its step's raw values,
then matched to Logic's export (same pitch, nearest start within the step)."""
import glob
import json
import os
import sys

from cli_anything.logic_pro.core import patterns as P
import diffpat

HERE = os.path.dirname(os.path.abspath(__file__))


def visits(row, total, rng):
    out, t = [], 0
    for idx in P._order(row, rng):
        if t >= total:
            break
        out.append((idx, t, row.steps[idx].ticks))
        t += row.steps[idx].ticks
    return out


def annotated(pat, beats):
    import random
    total = round(beats * P.LOGIC_PPQ)
    res = []
    for r_idx, row in enumerate(pat.rows):
        rng = random.Random(0)
        pct = row.swing or pat.swing or P.STRAIGHT
        vs = visits(row, total, rng)
        for v, (idx, start, ticks) in enumerate(vs):
            s = row.steps[idx]
            if not s.enabled:
                continue
            res.append(dict(row=r_idx, step=idx, visit=v, start=start / 960, ticks=ticks, gate=s.gate,
                            off=s.offset, rep=s.repeats, prob=s.probability, tie=s.tie, pitch=s.pitch,
                            q=s.quantize, vel=s.velocity,
                            swing=P.swing_delay(start, row.ticks, pct) / 960, pct=pct))
    return res


def logic_for(name):
    safe = name.replace("/", "_").replace(" ", "_").replace("'", "")
    path = os.path.join(HERE, "exports", safe + ".mid")
    beats = json.load(open(path + ".json"))["beats"] if os.path.exists(path + ".json") else 16
    return diffpat.logic_notes(path), beats


if __name__ == "__main__":
    name = sys.argv[1]
    pat = P.resolve_pattern(name)
    logic, beats = logic_for(name)
    for a in annotated(pat, beats):
        if a["start"] >= float(sys.argv[2]) if len(sys.argv) > 2 else False:
            continue
        near = [n for n in logic if abs(n[0] - a["start"]) < a["ticks"] / 960 * 0.99]
        print({k: (round(v, 4) if isinstance(v, float) else v) for k, v in a.items()},
              "->", [tuple(round(x, 4) for x in n) for n in near])
