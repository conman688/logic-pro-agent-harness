"""H5: blind auditions. Two takes of one short section that differ in a single named decision.

Both takes come from one spec: same title seed, tempo, sounds and performances, so every part the
decision does not touch plays the same notes (checked, not assumed). Each is built in Logic, the
louder bounce is turned down to the quieter one, and the copies are named A and B in an order drawn
from the song's title. Which is which is written to the key file only, with the blanks for what the
listener said: a command that printed it would end the experiment."""
from __future__ import annotations

import copy
import os
import random
import wave
from pathlib import Path

import numpy as np
import yaml

# the decisions two takes may differ in: song.yaml fields that change notes, never the sounds
VARY = ("phrasing", "voicing")
NAMES = ("A", "B")


def _part_events(spec: dict, part: dict) -> tuple:
    from cli_anything.logic_pro.core import song
    return (song.part_notes(spec, part), song.part_controls(spec, part), song.part_bends(spec, part))


def takes(spec: dict, vary: str, values: list, section: str = "hook", bars: int = 8) -> dict:
    """{"takes": [{name, value, spec}], "changed": [part], "fixed": [part]} for two ``values`` of
    ``vary`` over ``bars`` bars of ``section``. Parts that do not play there are left out, and so
    are the fx parts (a lone section has no lift to lead into)."""
    from cli_anything.logic_pro.core import song

    if vary not in VARY:
        raise ValueError(f"vary must be one of {VARY}, not {vary!r}")
    if len(values) != 2 or values[0] == values[1]:
        raise ValueError(f"an audition compares two different values of {vary}, not {values}")
    if section not in [s["name"] for s in spec["sections"]]:
        raise ValueError(f"the song has no section {section!r}")
    base = copy.deepcopy({k: v for k, v in spec.items() if k != "warnings"})
    base["parts"] = [{k: v for k, v in p.items() if k != "play"} for p in base["parts"]
                     if p["role"] != song.FX_ROLE and song._plays(p, section)]
    base.update(sections=[{"name": section, "bars": int(bars)}], loops=[])
    order = sorted(values)       # the same takes whichever way round they were asked for
    title = spec.get("title") or "Audition"
    random.Random(f"audition:{title}:{spec.get('seed', 1)}:{vary}").shuffle(order)
    made = [{"name": f"{title} {n}", "value": v,
             "spec": song.validate({**copy.deepcopy(base), vary: v, "title": f"{title} {n}"})}
            for n, v in zip(NAMES, order)]
    a, b = (t["spec"] for t in made)
    same = [_part_events(a, p) == _part_events(b, q) for p, q in zip(a["parts"], b["parts"])]
    names = [p["name"] for p in a["parts"]]
    if all(same):
        raise ValueError(f"{vary} {values[0]} and {values[1]} play the same notes here: "
                         "nothing to compare")
    return {"takes": made, "changed": [n for n, eq in zip(names, same) if not eq],
            "fixed": [n for n, eq in zip(names, same) if eq]}


def rms_db(path) -> float:
    from cli_anything.logic_pro.core import analysis
    x = analysis.load_audio(str(path)).samples
    return analysis._db(float(np.mean(x * x)) if len(x) else 0.0)


def _write_scaled(src, dst, gain_db: float) -> None:
    """A copy of the 16- or 24-bit PCM WAV ``src`` at ``gain_db`` (never above 0)."""
    from cli_anything.logic_pro.core import analysis
    with wave.open(str(src), "rb") as w:
        params, raw = w.getparams(), w.readframes(w.getnframes())
    width = params.sampwidth
    if width not in (2, 3):
        raise ValueError(f"{src}: {8 * width}-bit; auditions need a 16- or 24-bit bounce")
    x = analysis._pcm_to_float(raw, width, False) * 10 ** (gain_db / 20)
    full = 2 ** (8 * width - 1)
    ints = np.clip(np.round(x * full), -full, full - 1).astype("<i4")
    with wave.open(str(dst), "wb") as w:
        w.setparams(params)
        w.writeframes(ints.reshape(-1, 1).view("u1")[:, :width].tobytes())


def match_levels(sources: list, outputs: list) -> list[float]:
    """Write each source to its output turned down to the quietest source's RMS; the gains (dB)."""
    levels = [rms_db(p) for p in sources]
    if min(levels) < -100:
        raise ValueError(f"a take is silent: {[round(x, 1) for x in levels]} dBFS")
    gains = [min(levels) - x for x in levels]
    for src, dst, g in zip(sources, outputs, gains):
        _write_scaled(src, dst, g)
    return gains


def run(session, spec: dict, out_dir: str, vary: str, values: list, section: str = "hook",
        bars: int = 8, verify: bool = True) -> dict:
    """Build both takes in Logic under ``out_dir`` and write ``<Title> A.wav`` and ``B.wav`` at one
    level, plus ``<Title> key.yaml``. The result never says which take is which."""
    from cli_anything.logic_pro.core import song

    out = Path(os.path.abspath(os.path.expanduser(out_dir)))
    if out.exists() and any(p.name != ".DS_Store" for p in out.iterdir()):
        raise FileExistsError(f"{out} is not empty; choose a new --out folder "
                              "(nothing in it was changed)")
    spec = song.record_performances(session, spec)      # one recording for both takes
    made = takes(spec, vary, values, section, bars)
    title = spec.get("title") or "Audition"
    built, problems = [], []
    for name, take in zip(NAMES, made["takes"]):
        r = song.build(session, take["spec"], str(out / f"take-{name.lower()}"), verify=verify,
                       close=True)
        built.append(r)
        problems += [f"take {name}: {p}" for p in r.get("problems", [])]
        if not r["ok"]:
            return {"ok": False, "title": title, "problems": problems, "reports": [r.get("report")]}
    waves = [str(out / f"{t['name']}.wav") for t in made["takes"]]
    gains = match_levels([r["bounce"]["path"] for r in built], waves)
    key = out / f"{title} key.yaml"
    with open(key, "w", encoding="utf-8") as f:
        yaml.safe_dump({
            "title": title, "brief": (spec.get("brief") or {}).get("text"), "section": section,
            "bars": int(bars), "tempo": spec["tempo"], "key": spec["key"], "decision": vary,
            "takes": {n: t["value"] for n, t in zip(NAMES, made["takes"])},
            "changed": made["changed"], "fixed": made["fixed"],
            "listener": {k: None for k in ("keep", "emotion", "where", "words", "next")},
        }, f, sort_keys=False, allow_unicode=True)
    return {"ok": True, "title": title, "takes": waves, "key": str(key),
            "changed": made["changed"], "fixed": made["fixed"],
            "gain_db": [round(g, 2) for g in gains], "problems": problems,
            "verification": [r.get("verification") for r in built],
            "reports": [r.get("report") for r in built]}
