"""D18: Session Player Drummer performances as a song's drum source.

Logic 12.4 (measured 2026-12-11, LOGIC.md "Drummer styles"): the Create New Track sheet's
"Drummer Style:" popup lists 30 Drummer styles (Acoustic and Electronic Drummer) and three
Percussionist styles; the new track loads the style's default kit (Modern R&B -> "Slow Jam") and
an 8-bar Session Player region. *Convert > To MIDI Region* and *Export > All MIDI Tracks* give the
performance as notes on a track named "Drummer - <style>" (GM pitches, channel 1, its own swing:
55 % on Modern R&B at 100 BPM).

A Drummer region plays one setting, and its editor (complexity, loudness, fills) has no AX
controls the harness can drive, so a song does not keep the live region: :func:`harvest` records
the 8 bars once per style and tempo in a scratch project (closed unsaved) and caches them; the
song renders its sections from that performance (``song.part_notes``), quieter verse and fuller
hook, a fill at section ends, with the kit loaded as the drum track's sound.

The cache only feeds a song's first build: the build copies the performance into song.yaml
(``song.pin_performances``), so a later build plays the same drums whatever the cache holds
(X1 C17).
"""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

import mido

PREFIX = "Drummer - "
HARVEST_BARS = 8
# The popup's Drummer items in order (Logic 12.4): 20 under the "Acoustic Drummer" heading, 10
# under "Electronic Drummer"; the Percussionist's (Latin, Pop, Songwriter) are left out.
DRUMMER_STYLES = (
    "Pop Rock", "Retro Rock", "Hard Rock", "Punk Rock", "Funk Rock", "Psychedelic Rock",
    "Funky Songwriter", "Pop Songwriter", "Experimental Songwriter", "Roots Songwriter",
    "60s Songwriter", "Roots Brush", "Pop Brush", "Indie Pop", "Indie Disco", "Indie Rock",
    "Garage Rock", "Modern R&B", "Neo Soul", "Modern Motown",
    "Big Room EDM", "Tech House", "Dubstep", "Electro Trap", "Modern House", "Trap",
    "Modern Hip Hop", "Boom Bap", "Modern 80s", "Synthpop",
)


def check_style(style: str) -> str:
    if style not in DRUMMER_STYLES:
        raise ValueError(f"{style!r} is not a Drummer style; one of {', '.join(DRUMMER_STYLES)}")
    return style


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def cache_dir() -> Path:
    from cli_anything.logic_pro.core.session import harness_home
    return harness_home() / "drummer"


def _path(style: str, tempo: float) -> Path:
    # repr keeps every digit: :g gave 120.0001 and 120.0002 one file (X1 C17)
    return cache_dir() / f"{_slug(style)}-{repr(float(tempo)).removesuffix('.0')}.json"


def cached(style: str, tempo: float) -> bool:
    return _path(style, tempo).exists()


def check_performance(perf, style: str, tempo: float) -> dict:
    """``perf`` when it is ``style`` at ``tempo`` with notes a drum part can play, else
    ValueError: a song must not play another style's or a damaged recording (X1 C17)."""
    if not isinstance(perf, dict):
        raise ValueError("the Drummer performance is not a mapping with notes")
    if perf.get("style") != style or perf.get("tempo") != float(tempo):
        raise ValueError(f"the Drummer performance is {perf.get('style')!r} at {perf.get('tempo')} "
                         f"BPM, not {style!r} at {float(tempo):g} BPM; delete the part's "
                         "performance to record a new one")
    bars, notes = perf.get("bars"), perf.get("notes")
    if type(bars) is not int or bars < 1:
        raise ValueError(f"the Drummer performance's bars must be a whole number >= 1, not {bars!r}")
    if not isinstance(notes, list) or not notes:
        raise ValueError("the Drummer performance has no notes")
    for n in notes:
        if not (isinstance(n, list) and len(n) == 4
                and all(type(x) in (int, float) and math.isfinite(x) for x in n)
                and n[0] >= 0 and n[1] > 0
                and type(n[2]) is int and 0 <= n[2] <= 127
                and type(n[3]) is int and 1 <= n[3] <= 127):
            raise ValueError(f"bad note in the Drummer performance: {n!r} "
                             "(want [start, length, pitch 0-127, velocity 1-127])")
    return perf


def save(perf: dict) -> str:
    from cli_anything.logic_pro.core.session import _atomic_save_json
    path = _path(perf["style"], perf["tempo"])
    _atomic_save_json(path, perf, indent=1)
    return str(path)


def performance(style: str, tempo: float) -> dict:
    """The cached performance: {style, tempo, bars, kit, notes: [[start, length, pitch, vel]]}."""
    path = _path(style, tempo)
    if not path.exists():
        raise LookupError(f"no Drummer performance for {style!r} at {float(tempo):g} BPM; "
                          f"record it first: song drummer {style!r} --tempo {float(tempo):g}")
    try:
        return check_performance(json.loads(path.read_text(encoding="utf-8")), style, tempo)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}. Record it again: song drummer {style!r} "
                         f"--tempo {float(tempo):g} --force") from None


def from_midi(path: str, style: str, tempo: float, kit: str | None = None) -> dict:
    """The "Drummer - <style>" track of an exported SMF, in beats."""
    mf = mido.MidiFile(path)
    tpb = mf.ticks_per_beat
    others = []
    for track in mf.tracks:
        name = next((m.name for m in track if m.type == "track_name"), "") or ""
        if name != PREFIX + style:     # another style's take is not this one (X1 C17)
            others += [name] if name.startswith(PREFIX) else []
            continue
        now, open_, notes = 0, {}, []
        for m in track:
            now += m.time
            if m.type == "note_on" and m.velocity:
                open_.setdefault(m.note, []).append((now, m.velocity))
            elif m.type in ("note_off", "note_on") and open_.get(m.note):
                on, vel = open_[m.note].pop(0)
                notes.append([round(on / tpb, 4), round((now - on) / tpb, 4), m.note, vel])
        notes.sort()
        return {"style": style, "tempo": float(tempo), "bars": HARVEST_BARS, "kit": kit,
                "track": name, "notes": notes}
    raise LookupError(f"{path}: no {PREFIX + style!r} track "
                      + (f"(found {others})" if others else "(Drummer region not converted?)"))


def default_kit(style: str, db_path=None) -> str | None:
    """The style's default kit from the catalogue (Modern R&B -> "Slow Jam")."""
    from cli_anything.logic_pro.core import catalog
    hits = catalog.search(style, types=["session_player"], limit=50, db_path=db_path)["results"]
    for h in hits:
        if h["name"] == style and "Drummer" in (h.get("instrument") or ""):
            patch = h.get("default_patch") or ""
            return Path(patch).stem or None
    return None


def harvest(session, style: str, tempo: float, timeout: float = 60.0) -> dict:
    """Record ``style``'s 8 bars at ``tempo`` in a scratch project (saved before the export, then
    closed) and cache them.

    Needs Logic with no document open (the scratch project is created and closed here)."""
    from cli_anything.logic_pro.core import midi as midi_mod
    from cli_anything.logic_pro.core import project as project_mod
    from cli_anything.logic_pro.core import tracks

    check_style(style)
    if project_mod.list_documents():
        raise RuntimeError("Close the open Logic project(s) first: the Drummer is recorded in a "
                           "scratch project")
    work = cache_dir() / "work" / f"{_slug(style)}-{float(tempo):g}-{time.strftime('%Y%m%d-%H%M%S')}"
    t0 = time.monotonic()
    project_mod.new_project(session, str(work / "harvest.logicx"), float(tempo))
    try:
        added = tracks.add_session_player(session, "drummer", style=style, timeout=timeout)
        tracks.session_player_to_midi(session, added["track"]["logic_index"], timeout=timeout)
        # Saved, so a stale File menu (LOGIC.md hazard 16) can relaunch Logic and reopen it.
        project_mod.save_project(session)
        midi_mod.export_midi(session, str(work / "drummer.mid"), "all")
    finally:
        project_mod.close_project(session, discard=True, path=str(work / "harvest.logicx"))
    perf = from_midi(str(work / "drummer.mid"), style, tempo, kit=added["track"]["name"])
    perf["seconds"] = round(time.monotonic() - t0, 1)
    perf["cache"] = save(perf)
    return perf
