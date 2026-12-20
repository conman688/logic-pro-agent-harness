"""Diff for patterns with random-order rows. Deterministic rows must match Logic exactly
(their events are a sub-multiset of Logic's); every leftover Logic note-on must be one a
random row can produce (union over many seeds of our random render)."""
import dataclasses, os, sys, json
import pv2 as P
from diff2 import safe_name, HERE
from diff3 import logic_events, match, TOL


def split(pat):
    det = dataclasses.replace(pat, rows=tuple(r for r in pat.rows if r.direction != "random"))
    rnd = dataclasses.replace(pat, rows=tuple(r for r in pat.rows if r.direction == "random"))
    return det, rnd


def compare(name, key="C major", seeds=300):
    pat = P.resolve_pattern(name)
    path = os.path.join(HERE, "exports", safe_name(name) + ".mid")
    meta = path + ".json"
    beats = json.load(open(meta))["beats"] if os.path.exists(meta) else 16
    det, rnd = split(pat)
    near = lambda a, b: abs(a - b) <= TOL
    trace = []
    notes, _ = P.render_pattern(det, beats=float(beats), probability="all", key=key, trace=trace) if det.rows else ([], {})
    prob = {(round(n.start * 960), n.pitch) for n, p in trace if p}
    isprob = lambda t, p: any(q[1] == p and near(q[0], t) for q in prob)
    o_on = [(round(n.start * 960), n.pitch, n.velocity) for n in notes if not isprob(round(n.start * 960), n.pitch)]
    o_off = [(round((n.start + n.length) * 960), n.pitch) for n in notes if not isprob(round(n.start * 960), n.pitch)]
    ons, offs = logic_events(path)
    miss_on, left_on = match(o_on, ons, lambda x, y: x[1] == y[1] and near(x[0], y[0]) and x[2] == y[2])
    miss_off, _ = match(o_off, offs, lambda x, y: x[1] == y[1] and near(x[0], y[0]))
    possible = set()
    if rnd.rows:
        for s in range(seeds):
            ns, _ = P.render_pattern(rnd, beats=float(beats), probability="all", key=key, seed=s)
            possible |= {(round(n.start * 960), n.pitch, n.velocity) for n in ns}
    poss = lambda e: any(q[1] == e[1] and q[2] == e[2] and near(q[0], e[0]) for q in possible)
    bad_left = [e for e in left_on if not poss(e) and not isprob(e[0], e[1])]
    return len(o_on), len(ons), miss_on, miss_off, len(left_on), bad_left


if __name__ == "__main__":
    for n in sys.argv[1:]:
        o, l, mo, mf, lo, bl = compare(n)
        print(f"{n:28} det ours {o:4} logic total {l:4} | det missing on {len(mo)} off {len(mf)} | "
              f"random-row leftovers {lo}, impossible {len(bl)}")
        if mo or mf or bl:
            print("   missing on", mo[:8]); print("   missing off", mf[:8]); print("   impossible", bl[:8])
