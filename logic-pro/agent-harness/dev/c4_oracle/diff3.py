"""Event-level diff: note-ons (time, pitch, velocity) and note-offs (time, pitch) compared as
multisets, so overlapping same-pitch notes need no pairing. Probability steps left out."""
import collections, glob, json, os, sys
import mido
import pv2 as P
from diff2 import safe_name, HERE

TOL = 2  # ticks at 960 PPQ (Logic exports at 480)


def logic_events(path):
    m = mido.MidiFile(path)
    k = 960 / m.ticks_per_beat
    ons, offs = [], []
    for t in m.tracks:
        now = 0
        for msg in t:
            now += msg.time
            if msg.type == "note_on" and msg.velocity > 0:
                ons.append((round(now * k), msg.note, msg.velocity))
            elif msg.type in ("note_off", "note_on"):
                offs.append((round(now * k), msg.note))
    return ons, offs


def match(a, b, eq):
    rem = list(b)
    left = []
    for x in a:
        i = next((i for i, y in enumerate(rem) if eq(x, y)), None)
        if i is None:
            left.append(x)
        else:
            rem.pop(i)
    return left, rem


def compare(name, mod=P, key="C major", beats=None, exports="exports"):
    pat = mod.resolve_pattern(name)
    path = os.path.join(HERE, exports, safe_name(name) + ".mid")
    meta = path + ".json"
    beats = beats or (json.load(open(meta))["beats"] if os.path.exists(meta) else 16)
    trace = []
    notes, _ = mod.render_pattern(pat, beats=float(beats), probability="all", key=key, trace=trace)
    prob = [(round(n.start * 960), n.pitch, round((n.start + n.length) * 960)) for n, p in trace if p]
    ons, offs = logic_events(path)
    near = lambda a, b: abs(a - b) <= TOL
    is_prob_on = lambda t, p: any(q[1] == p and near(q[0], t) for q in prob)
    o_on = [(round(n.start * 960), n.pitch, n.velocity) for n in notes if not is_prob_on(round(n.start * 960), n.pitch)]
    o_off = [(round((n.start + n.length) * 960), n.pitch) for n in notes if not is_prob_on(round(n.start * 960), n.pitch)]
    l_on = [e for e in ons if not is_prob_on(e[0], e[1])]
    # Logic offs of probability notes: drop one off per Logic probability note-on (its end is unknown;
    # take the off of that pitch nearest after the on)
    l_off = list(offs)
    for e in ons:
        if is_prob_on(e[0], e[1]):
            c = [i for i, f in enumerate(l_off) if f[1] == e[1] and f[0] > e[0]]
            if c:
                l_off.pop(min(c, key=lambda i: l_off[i][0]))
    a1, b1 = match(o_on, l_on, lambda x, y: x[1] == y[1] and near(x[0], y[0]) and x[2] == y[2])
    a2, b2 = match(o_off, l_off, lambda x, y: x[1] == y[1] and near(x[0], y[0]))
    return len(o_on), len(l_on), a1, b1, a2, b2


if __name__ == "__main__":
    names = sys.argv[1:] or sorted({os.path.basename(p)[:-4].split("__")[0].replace("_", " ")
                                     for p in glob.glob(os.path.join(HERE, "exports", "*.mid"))})
    exact = 0
    for n in names:
        o, l, a1, b1, a2, b2 = compare(n)
        bad = len(a1) + len(b1) + len(a2) + len(b2)
        exact += bad == 0
        print(f"{n:30} notes ours {o:4} logic {l:4}  on-diff {len(a1)}/{len(b1)}  off-diff {len(a2)}/{len(b2)}")
        if sys.argv[1:]:
            print("   ons only ours ", a1[:12]); print("   ons only logic", b1[:12])
            print("   offs only ours ", a2[:12]); print("   offs only logic", b2[:12])
    print(f"exact: {exact} of {len(names)}")
