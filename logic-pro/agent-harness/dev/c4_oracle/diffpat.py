"""Diff a Logic MIDI export (one pattern region from bar 1) with render_pattern."""
import sys
import mido
from cli_anything.logic_pro.core import patterns as P


def logic_notes(path, track_name=None):
    m = mido.MidiFile(path)
    ppq = m.ticks_per_beat
    out = []
    for t in m.tracks:
        if track_name and t.name != track_name:
            continue
        now, on = 0, {}
        for msg in t:
            now += msg.time
            if msg.type == "note_on" and msg.velocity > 0:
                on.setdefault(msg.note, []).append((now, msg.velocity))
            elif msg.type in ("note_off", "note_on"):
                if on.get(msg.note):
                    s, v = on[msg.note].pop(0)
                    out.append((s / ppq, (now - s) / ppq, msg.note, v))
    return sorted(out, key=lambda n: (n[0], n[2]))


def main(mid, name, beats, track=None):
    pat = P.resolve_pattern(name)
    ours, info = P.render_pattern(pat, beats=float(beats), probability="all")
    ours = sorted([(n.start, n.length, n.pitch, n.velocity) for n in ours], key=lambda n: (n[0], n[2]))
    theirs = logic_notes(mid, track)
    print(f"{name}: ours {len(ours)} logic {len(theirs)} swing={info['swing']}")
    tol = 1 / 480 + 1e-9
    i = j = 0
    bad = 0
    pairs = []
    rem = list(theirs)
    for o in ours:
        match = None
        for k, t in enumerate(rem):
            if t[2] == o[2] and abs(t[0] - o[0]) <= 0.13:
                match = k
                break
        if match is None:
            print("  only ours ", o); bad += 1
            continue
        t = rem.pop(match)
        diffs = []
        if abs(t[0] - o[0]) > tol: diffs.append(f"start {o[0]:.4f}->{t[0]:.4f}")
        if abs(t[1] - o[1]) > tol: diffs.append(f"len {o[1]:.4f}->{t[1]:.4f}")
        if t[3] != o[3]: diffs.append(f"vel {o[3]}->{t[3]}")
        if diffs:
            bad += 1
            print("  diff", o[2], f"@{o[0]:.4f}", ", ".join(diffs))
    for t in rem:
        print("  only logic", t); bad += 1
    print("  mismatches:", bad)


if __name__ == "__main__":
    main(*sys.argv[1:])
