"""1.3 channel-strip basics by Logic track number: volume, pan, mute, solo; 1.4 sends to buses
and inserts (an Aux's reverb).

Everything goes through the Mackie Control bridge (core/mcu.py, LOGIC.md §6), which needs no
Accessibility and reads every value back from what Logic itself sends to the surface. The only
AX read is the track list, to map Logic's track numbers to mixer strips: Logic numbers a closed
Track Stack's members (a Drum Machine Designer kit's 24 pads make the next track 28), while the
surface's strips follow the mixer, i.e. the order of the visible tracks.
"""

from __future__ import annotations

import json

from cli_anything.logic_pro.core import mcu
from cli_anything.logic_pro.utils import macos_bridge as bridge


def track_strips(headers: list[dict] | None = None) -> dict[int, dict]:
    """Logic track number -> {"strip": global surface strip (1-based), "name": track name}."""
    headers = bridge.logic_track_headers() if headers is None else headers
    return {h["index"]: {"strip": n, "name": h.get("name")} for n, h in enumerate(headers, 1)}


def strip_for_track(track: int, strips: dict[int, dict] | None = None) -> dict:
    strips = track_strips() if strips is None else strips
    if track not in strips:
        raise LookupError(f"No track {track}; tracks are {sorted(strips)} (Logic's numbers, "
                          "as `track list` shows them).")
    return strips[track]


def mix_set(track: int, volume: float | None = None, pan: int | None = None,
            mute: bool | None = None, solo: bool | None = None, timeout: float = 45.0) -> dict:
    """Set any of volume (dB), pan (-64..63), mute and solo on Logic track ``track`` in one
    surface session; each value is read back from Logic and reported with ``verified``."""
    if volume is None and pan is None and mute is None and solo is None:
        raise ValueError("Nothing to set: give --volume, --pan, --mute/--unmute or --solo/--unsolo.")
    if pan is not None and not mcu.PAN_RANGE[0] <= pan <= mcu.PAN_RANGE[1]:
        raise ValueError(f"pan must be {mcu.PAN_RANGE[0]}..{mcu.PAN_RANGE[1]}")
    target = strip_for_track(track)
    b, info = mcu._open(timeout)
    try:
        slot = b.goto(target["strip"])
        out = {**info, "track": track, "track_name": target["name"], "strip": target["strip"],
               "lcd_name": b.state.cells(0)[slot], "set": {}}
        for kind, on in (("mute", mute), ("solo", solo)):
            if on is not None:
                after, before = b.set_button(slot, kind, on)
                out["set"][kind] = {"value": after, "was": before, "verified": after == on}
        if pan is not None:
            r = b.set_pan(slot, pan)
            out["set"]["pan"] = {"value": r["pan"], "was": r["was"], "verified": r["pan"] == pan}
        if volume is not None:
            r = b.set_db(slot, float(volume))
            back = b.read_db(slot)
            out["set"]["volume"] = {"value": back, "was": None, "fader": r["fader"],
                                    "verified": back is not None and abs(back - float(volume)) <= 0.05}
        out["verified"] = all(v["verified"] for v in out["set"].values())
        return out
    finally:
        b.close()


def mix_status(timeout: float = 45.0, levels: bool = True, sends: bool = True,
               inserts: bool = True) -> dict:
    """Every track (Logic's numbers) with its strip's volume, pan, mute, solo, used sends
    (slot, destination, level) and inserts (slot, Logic's LCD abbreviation), plus the strips
    that are not tracks (Aux N, St Out, Master, ...)."""
    strips = track_strips()
    by_strip = {v["strip"]: (track, v["name"]) for track, v in strips.items()}
    status = mcu.surface_status(timeout, levels=levels, sends=sends, inserts=inserts)
    tracks, others = [], []
    for s in status["strips"]:
        entry = {"strip": s["strip"], "lcd_name": s["name"], "volume": s.get("db"),
                 "pan": s.get("pan"), "mute": s["mute"], "solo": s["solo"]}
        if sends:
            entry["sends"] = s.get("sends", [])
        if inserts:
            entry["inserts"] = s.get("inserts", [])
        if s["strip"] in by_strip:
            track, name = by_strip[s["strip"]]
            tracks.append({"track": track, "name": name, **entry})
        else:
            others.append({**entry, "kind": strip_kind(s["name"])})
    return {"port": status.get("port"), "tracks": tracks, "other_strips": others}


def output_strip(b) -> int:
    """The St Out strip's global number on an open surface (found by its LCD name)."""
    names = [s["name"] for s in b.scan(levels=False)]
    hits = [n for n, name in enumerate(names, 1) if strip_kind(name) == "output"]
    if not hits:
        raise LookupError(f"No St Out strip; strips are {names}.")
    return hits[0]


def strip_kind(lcd_name: str) -> str:
    """A strip that is not a track: "output" (St Out), "master", else "aux". Logic names an Aux
    it creates for a send "Aux N", but a patch's own reverb Aux after its plug-in ("LR/Lar")."""
    n = lcd_name.strip().lower()
    return "master" if n == "master" else "output" if n in ("st out", "stout", "output") else "aux"


def _created(before: list[str], after: list[str]) -> list[str]:
    """Strip names in ``after`` that ``before`` did not have (a multiset difference)."""
    left = list(before)
    out = []
    for n in after:
        if n in left:
            left.remove(n)
        else:
            out.append(n)
    return out


def _leave(b) -> str | None:
    """Put the V-Pots back in pan mode (what `mix status` and a user expect) and close.

    Closing during the "Pan/Surround parameter" text left the next connection with 0 strips or
    digits "EQ" (D19 trial, 2026-12-12; LOGIC.md hazard 19). When the names do not come back,
    pump LEAVE_RECOVERY s more, then close with LEAVE_EXTRA_GAP s added before the next
    connection, and return a warning (X1 C8)."""
    from cli_anything.logic_pro.core import mcu
    try:
        b.ensure_pan_mode()
        b.close()
        return None
    except Exception as exc:  # noqa: BLE001 - the port must close; the state is reported
        restored = False
        try:
            restored = b.wait_names(mcu.LEAVE_RECOVERY) and b.state.assignment() == "PN"
        except Exception:  # noqa: BLE001
            pass
        b.close(extra_gap=0.0 if restored else mcu.LEAVE_EXTRA_GAP)
        return None if restored else (
            f"the surface's pan view could not be restored before closing ({exc}); the next "
            f"connection waits {mcu.LEAVE_EXTRA_GAP:g} s longer")


def mix_send(track: int, bus: int | None = None, level: float | None = None, slot: int = 1,
             remove: bool = False, timeout: float = 45.0) -> dict:
    """Point send ``slot`` of Logic track ``track`` at Bus ``bus`` and/or set its level (dB,
    at most +6; -inf for off), or ``remove`` it, over the Mackie Control. Logic creates an
    "Aux N" strip for a bus that has none (no plug-in on it); ``created_strips`` names it, and
    ``aux_strips`` lists every Aux after the change (a patch may bring its own, e.g. "LR/Lar" on
    Bus 1). Each value is read back.

    A Drum Machine Designer kit keeps Auxes of its own on buses that are not mixer strips
    (measured 2026-12-10, LOGIC.md §6 "Sends"): a send to such a bus creates no strip and feeds the
    kit's sub-mix. So a new send that creates no strip, to a bus no other strip already sends to,
    is put back as it was and fails."""
    import math
    if remove and (bus is not None or level is not None):
        raise ValueError("--remove takes no --bus or --level")
    if bus is None and level is None and not remove:
        raise ValueError("Nothing to set: give --bus and/or --level (or --remove).")
    if not 1 <= int(slot) <= 8:
        raise ValueError("slot must be 1-8 (Logic's send slots in the surface view)")
    if bus is not None and int(bus) < 1:
        raise ValueError("bus must be 1 or more")
    if level is not None and (math.isnan(level) or level > 6.0):
        raise ValueError("level must be at most +6 dB (Logic's send knob), or -inf for off")
    tracks = track_strips()
    target = strip_for_track(track, tracks)
    b, info = mcu._open(timeout)
    try:
        before = [s["name"] for s in b.scan(levels=False)] if bus is not None else []
        i = b.goto(target["strip"])
        out = {**info, "track": track, "track_name": target["name"], "strip": target["strip"],
               "lcd_name": b.state.cells(0)[i], "slot": int(slot), "set": {}, "created_strips": []}
        b.ensure_mode("S", int(slot))
        if remove:
            r = b.set_send_dest(i, None)
            out["set"]["bus"] = {"value": r["dest"], "was": r["was"], "verified": r["verified"]}
        if bus is not None:
            r = b.set_send_dest(i, int(bus))
            out["set"]["bus"] = {"value": r["dest"], "was": r["was"], "verified": r["verified"]}
            names = [s["name"] for s in b.scan(levels=False)]
            out["created_strips"] = _created(before, names)
            out["aux_strips"] = [n for n in names[len(tracks):] if strip_kind(n) == "aux"]
            if r["was"] != r["dest"] and not out["created_strips"]:
                _check_bus_has_a_strip(b, target["strip"], int(slot), int(bus), r["was"])
            i = b.goto(target["strip"])
            b.ensure_mode("S", int(slot))
        if level is not None:
            r = b.set_send_level(i, float(level))
            out["set"]["level"] = {"value": r["level"], "was": r["was"], "tolerance": r["tolerance"],
                                   "verified": r["verified"]}
        out["verified"] = all(v["verified"] for v in out["set"].values())
        return out
    finally:
        _leave(b)


def _check_bus_has_a_strip(b, strip: int, slot: int, bus: int, was: str | None) -> None:
    """No strip was created for Bus ``bus``: fine if another strip already sends there (its Aux
    is a strip, e.g. a patch's "LR/Lar"); otherwise the bus belongs to an Aux the mixer does not
    show (a Drum Machine Designer kit's), so put the send back and fail."""
    want = f"Bus {bus}"
    scanned = b.scan(levels=False, sends=True)
    for s in scanned:
        for snd in s.get("sends", []):
            if snd["dest"] == want and not (s["strip"] == strip and snd["slot"] == slot):
                return
    i = b.goto(strip)
    b.ensure_mode("S", slot)
    import re
    m = re.fullmatch(r"Bus (\d+)", was or "")
    b.set_send_dest(i, int(m.group(1)) if m else None)
    raise RuntimeError(
        f"{want} already feeds an Aux that is not a mixer strip (Logic created none for it, and no "
        f"other strip sends there): typically a Drum Machine Designer kit's own sub-mix. The send was "
        f"put back to {was or 'none'}. Use a bus no kit uses (e.g. a higher number).")


FX_PAGES_FILE = "fx_pages.json"   # D19 (5): plug-in page maps, kept between CLI calls


def _load_page_cache() -> dict:
    from cli_anything.logic_pro.core.session import harness_home
    try:
        data = json.loads((harness_home() / FX_PAGES_FILE).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_page_cache(cache: dict) -> None:
    from cli_anything.logic_pro.core.session import harness_home
    path = harness_home() / FX_PAGES_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, indent=1))
        tmp.replace(path)
    except OSError:
        pass                      # a cache: losing it costs only time


def _on_strip(target: str | int, slot: int, timeout: float, fn) -> dict:
    """Open the surface, bring TARGET's strip into view and return ``fn(bridge, slot in view)``
    with the track and strip added. TARGET: a track number (Logic's) or a strip's LCD name as
    `mix status` lists it ("Aux 1")."""
    if not 1 <= int(slot) <= 8:
        raise ValueError("slot must be 1-8")
    text = str(target).strip()
    track = int(text) if text.isdigit() else None
    found = strip_for_track(track) if track is not None else None   # fails before the surface
    b, info = mcu._open(timeout)
    try:
        if found is None:
            names = [s["name"] for s in b.scan(levels=False)]
            hits = [n for n, name in enumerate(names, 1) if name.lower() == text.lower()]
            if not hits:
                raise LookupError(f"No strip named {text!r}; strips are {names}.")
            strip = hits[0]
        else:
            strip = found["strip"]
        i = b.goto(strip)
        name = b.state.cells(0)[i]
        b.page_cache = _load_page_cache()
        before = json.dumps(b.page_cache, sort_keys=True)
        try:
            r = fn(b, i)
        finally:
            if json.dumps(b.page_cache, sort_keys=True) != before:
                _save_page_cache(b.page_cache)
        return {**info, "track": track, "track_name": found["name"] if found else None,
                "strip": strip, "lcd_name": name, **r}
    finally:
        _leave(b)


def mix_insert(target: str | int, plugin: str, slot: int = 1, timeout: float = 45.0) -> dict:
    """Insert ``plugin`` (Logic's insert-list name, e.g. "ChromaVerb") into empty insert
    ``slot`` of a track (Logic's number) or of a strip by its LCD name (e.g. "Aux 1", as
    `mix status` lists it). Refuses an occupied slot."""
    return _on_strip(target, slot, timeout, lambda b, i: b.insert_plugin(i, plugin, int(slot)))


def fx_params(target: str | int, slot: int = 1, timeout: float = 45.0) -> dict:
    """Every parameter (index, page, LCD name, value) of the plug-in on insert ``slot`` of a
    track or strip, read from its pages on the Mackie Control (no plug-in window)."""
    return _on_strip(target, slot, timeout, lambda b, i: b.plugin_params(i, int(slot)))


def fx_set(target: str | int, param: str, value: str, slot: int = 1, timeout: float = 45.0) -> dict:
    """Set parameter ``param`` (LCD name or index from `fx params`) of the plug-in on insert
    ``slot`` to ``value`` (a number in Logic's unit, or a text value such as "Off")."""
    return _on_strip(target, slot, timeout,
                     lambda b, i: b.set_plugin_param(i, int(slot), param, str(value)))


def fx_set_many(target: str | int, pairs: list[tuple[str, str]], slot: int = 1,
                timeout: float = 45.0) -> dict:
    """Set several (param, value) pairs of the plug-in on insert ``slot`` in one surface session
    and one opening of its pages (D19); ``set`` holds one `fx_set`-like entry per pair."""
    return _on_strip(target, slot, timeout,
                     lambda b, i: b.set_plugin_params(i, int(slot), [(p, str(v)) for p, v in pairs]))
