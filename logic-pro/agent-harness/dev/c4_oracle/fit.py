"""Collect (parameter, Logic result) pairs across every export for one rule at a time."""
import glob
import os
import sys

from cli_anything.logic_pro.core import patterns as P
import analyze

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = sorted({os.path.basename(p)[:-4].split("__")[0] for p in glob.glob(os.path.join(HERE, "exports", "*.mid"))})


def name_of(safe):
    from cli_anything.logic_pro.core import catalog
    return safe


def load(safe):
    path = os.path.join(HERE, "exports", safe + ".mid")
    for cand in (safe.replace("_", " "), safe.replace("_", " ").replace(" - ", " - ")):
        try:
            pat = P.resolve_pattern(cand)
            break
        except Exception:
            pat = None
    if pat is None:
        raise SystemExit(f"cannot resolve {safe}")
    logic, beats = analyze.logic_for(pat.name)
    return pat, logic, beats


def matches(pat, logic, beats):
    for a in analyze.annotated(pat, beats):
        win = a["ticks"] / 960
        cands = [n for n in logic if n[2] == a["pitch"] and -win / 2 < n[0] - a["start"] < win]
        yield a, cands


if __name__ == "__main__":
    what = sys.argv[1]
    for safe in NAMES:
        pat, logic, beats = load(safe)
        for a, c in matches(pat, logic, beats):
            if what == "offset" and a["rep"] == 0 and a["swing"] == 0 and len(c) == 1 and a["off"]:
                d = (c[0][0] - a["start"]) * 960
                print(f"{pat.name[:22]:22} ticks={a['ticks']:4} off={a['off']:+.4f} ours={a['off']*a['ticks']:+7.1f} logic={d:+6.0f} ratio={d/(a['off']*a['ticks']):.3f}")
            if what == "gate" and a["rep"] == 0 and len(c) == 1 and a["gate"] != 1 and not a["tie"]:
                print(f"{pat.name[:22]:22} ticks={a['ticks']:4} gate={a['gate']:.4f} swing={a['swing']*960:5.1f} ours={a['gate']*a['ticks']:7.1f} logic={c[0][1]*960:6.0f} ratio={c[0][1]*960/a['ticks']:.4f}")
            if what == "swing" and a["rep"] == 0 and a["off"] == 0 and a["pct"] != 50 and len(c) == 1:
                d = (c[0][0] - a["start"]) * 960
                print(f"{pat.name[:22]:22} ticks={a['ticks']:4} rowticks={pat.rows[a['row']].ticks} pct={a['pct']} start={a['start']:.3f} ours={a['swing']*960:6.1f} logic={d:6.0f}")
