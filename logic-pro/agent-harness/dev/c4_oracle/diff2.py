"""Diff Logic exports with the candidate renderer (pv2). Notes from seeded probability steps
are left out on both sides: Logic rolls them with its own generator."""
import glob
import json
import os
import sys

import pv2 as P
import diffpat

HERE = os.path.dirname(os.path.abspath(__file__))
TOL = 1 / 480 + 1e-6   # Logic's export is at PPQ 480


def safe_name(name):
    return name.replace("/", "_").replace(" ", "_").replace("'", "")


def compare(name, verbose=False, mod=P):
    pat = mod.resolve_pattern(name)
    path = os.path.join(HERE, "exports", safe_name(name) + ".mid")
    meta = path + ".json"
    beats = json.load(open(meta))["beats"] if os.path.exists(meta) else 16
    trace = []
    key = os.environ.get("PKEY") or None
    ours, info = mod.render_pattern(pat, beats=float(beats), probability="all", trace=trace, key=key)
    seeded = {(round(n.start * 960), n.pitch) for n, s in trace if s}
    logic = diffpat.logic_notes(path)

    def is_seeded(start, pitch):
        t = round(start * 960)
        return any((t + d, pitch) in seeded for d in range(-2, 3))

    o = [(n.start, n.length, n.pitch, n.velocity) for n in ours if not is_seeded(n.start, n.pitch)]
    l = [n for n in logic if not is_seeded(n[0], n[2])]
    rem = list(l)
    problems = []
    for n in o:
        cands = [i for i, m in enumerate(rem) if m[2] == n[2] and abs(m[0] - n[0]) <= TOL]
        k = min(cands, key=lambda i: (rem[i][3] != n[3], abs(rem[i][1] - n[1]))) if cands else None
        if k is None:
            problems.append(("only ours", n))
            continue
        m = rem.pop(k)
        d = []
        if abs(m[1] - n[1]) > TOL:
            d.append(f"len {n[1]:.4f}->{m[1]:.4f}")
        if m[3] != n[3]:
            d.append(f"vel {n[3]}->{m[3]}")
        if d:
            problems.append(("diff", n, ", ".join(d)))
    problems += [("only logic", m) for m in rem]
    # same start and pitch twice: an SMF cannot say which note-off ends which note, so
    # accept length/velocity swaps inside such a group
    def key(n):
        return (round(n[0] * 480), n[2])
    groups_l = {}
    for m in l:
        groups_l.setdefault(key(m), []).append(m)
    def swapped(p):
        if p[0] != "diff":
            return False
        g_o = sorted((round(n[1] * 480), n[3]) for n in o if key(n) == key(p[1]))
        g_l = sorted((round(m[1] * 480), m[3]) for m in groups_l.get(key(p[1]), []))
        return len(g_o) > 1 and sorted(x for x, _ in g_o) == sorted(x for x, _ in g_l) \
            and sorted(v for _, v in g_o) == sorted(v for _, v in g_l)
    problems = [p for p in problems if not swapped(p)]
    if verbose:
        for p in sorted(problems, key=lambda p: p[1][0]):
            print("  ", p[0], tuple(round(x, 4) for x in p[1]), *p[2:])
    return len(o), len(l), len(seeded), problems


if __name__ == "__main__":
    names = sys.argv[1:] or sorted({os.path.basename(p)[:-4].split("__")[0]
                                     for p in glob.glob(os.path.join(HERE, "exports", "*.mid"))})
    verbose = bool(sys.argv[1:])
    total_bad = 0
    for safe in names:
        cand = safe if " " in safe or not "_" in safe else safe.replace("_", " ")
        o, l, s, probs = compare(cand, verbose)
        total_bad += bool(probs)
        print(f"{cand:30} ours {o:4} logic {l:4} seeded {s:3} problems {len(probs)}")
    print("patterns with problems:", total_bad, "of", len(names))
