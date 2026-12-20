"""Apple Loops in songs (Phase C3): place a catalogue loop at bar N on a track.

Probe results (Logic 11.2.2, see LOGIC.md "Placing Apple Loops"):

* File > Import > Audio File… of an Apple Loop ``.caf`` puts a region on the
  selected audio track at the playhead, snapped to the bar. On 11.2.2 the region
  followed the project tempo (a 90 BPM 2-bar loop in a 70 BPM project rendered 6.83 s =
  2 bars at 70 BPM). **On 12.4 it plays at the loop's own tempo** (measured 2026-12-09:
  "Cop Show Clav 04" 90 BPM, "Tape Repeat Clavinet" 91 BPM and "Tenacious Piano 02"
  84 BPM in an 88 BPM project all matched their own tempo within 2 ms); ``place_loop``
  warns when the tempos differ. It is **not** transposed to the project key.
* MIDI Apple Loops are also CAF files with a rendered audio part, so the same
  import gives their exact sound (the loop's own embedded channel strip, which no
  library patch reproduces) as audio.
* Their notes are an SMF in the CAF ``midi`` chunk (PPQ 480). File > Import >
  MIDI File… puts it on a new track at the playhead bar and drops leading empty
  bars, so ``as_midi`` writes anchor events (CC 110 = 0, an undefined controller)
  at the loop's first and last tick to keep the region exactly the loop's length.
  The FF 04 instrument name is a library patch for only 703 of 6,466 MIDI loops
  (most say "AudioInst 1"), so the patch is chosen as: ``patch`` argument >
  embedded name if it is a library patch > first library patch matching the
  loop's sub-category.
"""

from __future__ import annotations

import io
import os
import re
import struct

import mido

from cli_anything.logic_pro.core import catalog
from cli_anything.logic_pro.core import project as project_mod
from cli_anything.logic_pro.core.session import Session, harness_home

PPQ = 480
ANCHOR_CC = 110  # undefined controller: keeps Logic's MIDI region at the loop's full length
MAX_BAR = 9999


# ── CAF / SMF parsing (no Logic needed) ────────────────────────────────


def caf_chunks(path: str):
    """Yield (type, offset, size) for each chunk of a CAF file (reads headers only)."""
    with open(path, "rb") as f:
        head = f.read(8)
        if head[:4] != b"caff":
            raise ValueError(f"{path} is not a CAF file")
        offset = 8
        while True:
            h = f.read(12)
            if len(h) < 12:
                return
            kind, size = h[:4].decode("latin-1"), struct.unpack(">q", h[4:])[0]
            yield kind, offset + 12, size
            if size < 0:  # 'data' may run to EOF
                return
            offset += 12 + size
            f.seek(offset)


def caf_midi(path: str) -> bytes | None:
    """The SMF stored in a MIDI Apple Loop's ``midi`` chunk, or None."""
    for kind, offset, size in caf_chunks(path):
        if kind == "midi" and size > 0:
            with open(path, "rb") as f:
                f.seek(offset)
                data = f.read(size)
            return data if data[:4] == b"MThd" else None
    return None


def _vlq(data: bytes, i: int) -> tuple[int, int]:
    value = 0
    while True:
        b = data[i]
        i += 1
        value = (value << 7) | (b & 0x7F)
        if not b & 0x80:
            return value, i


def _enc_vlq(value: int) -> bytes:
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.append(0x80 | (value & 0x7F))
        value >>= 7
    return bytes(reversed(out))


def strip_meta(smf: bytes, meta_types: set[int]) -> bytes:
    """Remove meta events of ``meta_types`` from an SMF, keeping every other event's time.

    Some Apple Loops carry an out-of-range SMPTE offset (FF 54) that mido rejects.
    """
    out = bytearray(smf[:14])
    i = 8 + struct.unpack(">I", smf[4:8])[0]
    while i + 8 <= len(smf):
        kind, length = smf[i:i + 4], struct.unpack(">I", smf[i + 4:i + 8])[0]
        body, i = smf[i + 8:i + 8 + length], i + 8 + length
        if kind != b"MTrk":
            out += kind + struct.pack(">I", len(body)) + body
            continue
        track, j, carry, status = bytearray(), 0, 0, None
        while j < len(body):
            delta, j = _vlq(body, j)
            start = j
            b = body[j]
            if b == 0xFF:
                mtype = body[j + 1]
                n, k = _vlq(body, j + 2)
                j = k + n
                if mtype in meta_types:
                    carry += delta
                    continue
            elif b in (0xF0, 0xF7):
                n, k = _vlq(body, j + 1)
                j = k + n
            else:
                if b & 0x80:
                    status, j = b, j + 1
                if status is None:
                    raise ValueError("SMF track starts with running status")
                j += 1 if status & 0xF0 in (0xC0, 0xD0) else 2
            track += _enc_vlq(delta + carry) + body[start:j]
            carry = 0
        out += b"MTrk" + struct.pack(">I", len(track)) + track
    return bytes(out)


def read_smf(data: bytes) -> mido.MidiFile:
    try:
        return mido.MidiFile(file=io.BytesIO(data))
    except (ValueError, KeyError):
        return mido.MidiFile(file=io.BytesIO(strip_meta(data, {0x54})))


def loop_midi(path: str, beats: float, transpose: int = 0, name: str | None = None) -> dict:
    """Build an importable SMF from a MIDI loop: channel events in [0, beats), anchored.

    Returns {"midi": MidiFile, "instrument_name", "notes", "drums", "origin_beats"}.
    """
    data = caf_midi(path)
    if data is None:
        raise ValueError(f"{path} has no MIDI part (it is an audio loop)")
    src = read_smf(data)
    scale = PPQ / src.ticks_per_beat
    end = int(round(beats * PPQ))
    timed = []
    for tr in src.tracks:
        t = 0
        for msg in tr:
            t += msg.time
            timed.append((t, msg))
    # Most loops start at tick 0, but ~3 % put their notes in a later loop-length
    # window (e.g. "Right Vibe Wah Clav 01" at tick 7680, "Neon Dreams Synth Bass 02"
    # at 15360, "Disco Heat Staccato Strings 01" at 249600). The loop is the
    # loop-length window that holds its first note.
    loop_len = beats * src.ticks_per_beat
    first = min((t for t, m in timed if m.type == "note_on" and m.velocity), default=0)
    origin = int(first // loop_len * loop_len) if loop_len else 0
    events, instrument, track_name = [], None, None
    for t, msg in timed:
        if msg.is_meta:
            if msg.type == "instrument_name" and instrument is None:
                instrument = msg.name.strip()
            elif msg.type == "track_name" and track_name is None:
                track_name = msg.name.strip()
            continue
        if t < origin:
            continue
        at = int(round((t - origin) * scale))
        if at >= end and msg.type != "note_off" and not (msg.type == "note_on" and msg.velocity == 0):
            continue
        events.append((min(at, end - 1), msg))
    notes = [m for _, m in events if m.type == "note_on" and m.velocity]
    if not notes:
        raise ValueError(f"{path}: the loop's MIDI part has no notes in its first {beats:g} beats")
    channels = {m.channel for _, m in events if hasattr(m, "channel")}
    drums = channels == {9}
    if transpose and drums:
        raise ValueError("Cannot transpose a drum loop (channel 10): its notes are drum pads.")
    channel = min(channels) if channels else 0
    out_events = [(0, mido.Message("control_change", channel=channel, control=ANCHOR_CC, value=0)),
                  (end - 1, mido.Message("control_change", channel=channel, control=ANCHOR_CC, value=0))]
    if not drums and not any(m.type == "program_change" for _, m in events):
        # never leave the patch to Logic's per-channel default (midi.DEFAULT_MELODIC_PROGRAM)
        from cli_anything.logic_pro.core.midi import DEFAULT_MELODIC_PROGRAM
        out_events.insert(1, (0, mido.Message("program_change", channel=channel,
                                              program=DEFAULT_MELODIC_PROGRAM)))
    for at, msg in events:
        if transpose and msg.type in ("note_on", "note_off", "polytouch"):
            note = msg.note + transpose
            if not 0 <= note <= 127:
                raise ValueError(f"Transposing by {transpose} puts note {msg.note} out of MIDI range")
            msg = msg.copy(note=note)
        out_events.append((at, msg))
    out_events.sort(key=lambda e: e[0])  # stable: anchors stay first at tick 0
    mf = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    mf.tracks.append(mido.MidiTrack([mido.MetaMessage("end_of_track", time=0)]))
    tr = mido.MidiTrack([mido.MetaMessage("track_name", name=name or track_name or "Loop", time=0)])
    last = 0
    for at, msg in out_events:
        tr.append(msg.copy(time=at - last))
        last = at
    tr.append(mido.MetaMessage("end_of_track", time=max(0, end - last)))
    mf.tracks.append(tr)
    return {"midi": mf, "instrument_name": instrument, "notes": len(notes), "drums": drums,
            "origin_beats": origin / src.ticks_per_beat}


# ── catalogue ──────────────────────────────────────────────────────────


def resolve_loop(item: str) -> dict:
    """Catalogue loop record for an id or exact name."""
    rec = catalog.info(item)
    if rec.get("ambiguous"):
        loops = [m for m in rec["matches"] if m["type"] == "loop"]
        if not loops:
            raise ValueError(f"{item!r} names no loop: {sorted({m['type'] for m in rec['matches']})}")
        rec = catalog.info(loops[0]["id"])
    if rec["type"] != "loop":
        raise ValueError(f"{rec['name']!r} is a {rec['type']}, not a loop "
                         "(kits and patches: `sounds load`).")
    if not rec.get("path") or not os.path.isfile(rec["path"]):
        raise FileNotFoundError(f"Loop file missing: {rec.get('path')} (is /Volumes/External mounted?)")
    return rec


FX_WORDS = re.compile(r"\b(echo|delay|dub|reverb|verb|distort\w*|fuzz|wah|wah-wah|lo-?fi|"
                      r"crushed|bitcrush\w*|processed|scream|glitch\w*|tape|haz[ey])\b", re.I)


def choose_patch(rec: dict, embedded: str | None) -> tuple[str | None, str]:
    """(patch name, source) for a MIDI loop: embedded library patch, else sub-category match."""
    def instrument_patch(name: str) -> bool:
        try:
            r = catalog.info(name)
        except LookupError:
            return False
        matches = r["matches"] if r.get("ambiguous") else [r]
        return any(m["type"] == "patch" and (m.get("category") or "").startswith("Instrument/")
                   and m.get("complete", True) for m in matches)

    if embedded and instrument_patch(embedded):
        return embedded, "embedded"
    sub = (rec.get("category") or "").split("/")[-1]
    for query in (sub, rec.get("instrument") or ""):
        if not query:
            continue
        hits = catalog.search(query, ["patch"], limit=20)["results"]
        # incomplete patches (samples missing) are refused by `sounds load` and stall Logic 12
        hits = [h for h in hits if (h.get("category") or "").startswith("Instrument/")
                and h.get("complete", True)]
        # prefer a plain patch: directly in the matching folder (not "…/Processed") and with no
        # effect in its name. Logic 12.4's first "Clavinet" hit, "Smooth Echo Clav", smeared the
        # loop's attacks by 339 ms and failed `audio verify`'s grid and key checks.
        hits.sort(key=lambda h: (not (h.get("category") or "").endswith("/" + query),
                                 bool(FX_WORDS.search(h["name"]))))
        if hits:
            return hits[0]["name"], f"category match ({query!r})"
    return None, "none"


# ── project facts ──────────────────────────────────────────────────────


def project_timing(session: Session) -> dict:
    """Tempo, meter and key from the project's last save (else the session's values)."""
    path = session.state.get("project_path")
    meta = None
    if path and os.path.isdir(path) and project_mod.metadata_plist(path):
        meta = project_mod.read_project_metadata(path)
    tempo = (meta or {}).get("tempo_bpm") or session.state.get("tempo_bpm") or 120.0
    sig = (meta or {}).get("time_signature") or session.state.get("time_signature") or "4/4"
    num, den = (int(x) for x in sig.split("/"))
    return {"tempo_bpm": float(tempo), "time_signature": sig,
            "beats_per_bar": num * 4 / den,  # quarter-note beats (Apple Loop beat counts)
            "key": (meta or {}).get("key"), "source": "saved project" if meta else "session"}


def placed_loops(session: Session) -> list[dict]:
    """Loops `sounds place` put into the session's current project."""
    project = session.state.get("project_path")
    return [l for l in session.state.get("loops", []) if l.get("project") == project]


def same_key(a: str | None, b: str | None) -> bool | None:
    if not a or not b:
        return None
    try:
        (pa, sa), (pb, sb) = catalog.parse_key(a), catalog.parse_key(b)
    except ValueError:
        return None
    return pa == pb and (sa is None or sb is None or sa == sb)


# ── placing ────────────────────────────────────────────────────────────


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "loop"


def place_loop(session: Session, item: str, bar: int, track: int | None = None,
               as_midi: bool = False, patch: str | None = None, transpose: int = 0) -> dict:
    """Put catalogue loop ``item`` on the song at ``bar``.

    Audio (default, any loop): imported as the loop's CAF onto track ``track``
    (an audio track; default: a new audio track), at the loop's own tempo on Logic 12.4
    (a warning says so when it differs from the project's).
    ``as_midi`` (MIDI loops): the loop's notes on a new instrument track plus a patch.
    """
    from cli_anything.logic_pro.core import audio as audio_mod

    if not isinstance(bar, int) or not 1 <= bar <= MAX_BAR:
        raise ValueError(f"--bar must be a whole bar number 1..{MAX_BAR} (Logic snaps imports to bars)")
    project_mod._require_document(session)
    rec = resolve_loop(item)
    if rec.get("loop_kind") == "step":
        raise ValueError(f"{rec['name']!r} is a Step Sequencer pattern loop; it cannot be placed yet.")
    timing = project_timing(session)
    beats = float(rec.get("beats") or 0)
    bars = beats / timing["beats_per_bar"] if beats else None
    warnings: list[str] = []
    if transpose and not as_midi:
        raise ValueError("--transpose needs --as-midi (Logic does not transpose imported audio loops).")

    if as_midi:
        if rec.get("loop_kind") != "midi":
            raise ValueError(f"{rec['name']!r} is an audio loop; --as-midi needs a MIDI loop.")
        if track is not None:
            raise ValueError("--as-midi always adds a new instrument track; omit --track.")
        built = loop_midi(rec["path"], beats, transpose, name=rec["name"])
        out_dir = harness_home() / "loops"
        out_dir.mkdir(parents=True, exist_ok=True)
        mid_path = str(out_dir / f"{_safe(rec['name'])}-t{transpose:+d}.mid")
        built["midi"].save(mid_path)
        placed = _import_midi_at(session, mid_path, bar)
        chosen, source = (patch, "argument") if patch else choose_patch(rec, built["instrument_name"])
        loaded = None
        if chosen:
            from cli_anything.logic_pro.core import library
            loaded = library.load_sound(session, chosen, track=placed["track"])
            warnings += loaded.get("warnings", [])
            placed["track_name"] = loaded.get("track_name") or placed["track_name"]
        else:
            warnings.append(f"No library patch found for {rec['name']!r}; the track keeps Logic's "
                            "default. Pass --patch NAME.")
        if source != "embedded" and not patch:
            warnings.append(f"The loop's own sound ({built['instrument_name'] or 'embedded channel strip'}) "
                            f"is not a library patch; using {chosen!r} ({source}). Place it without "
                            "--as-midi for the loop's exact sound.")
        result_extra = {"midi_file": mid_path, "notes": built["notes"], "transpose": transpose,
                        "patch": chosen, "patch_source": source if not patch else "argument",
                        "embedded_instrument": built["instrument_name"]}
        kind = "midi"
    else:
        if patch:
            raise ValueError("--patch only applies with --as-midi.")
        imported = audio_mod.import_audio(session, rec["path"], track=track, bar=bar)
        placed = {"track": imported["track"], "track_name": imported["track_name"],
                  "region": imported["region"]}
        warnings += imported.get("warnings", [])
        result_extra = {"created_audio_track": imported["created_audio_track"]}
        kind = "audio"

    region = placed["region"] or {}
    expected_end = bar + bars if bars and float(bars).is_integer() else None
    if region.get("start_bar") is not None and region["start_bar"] != bar:
        warnings.append(f"Region starts at bar {region['start_bar']}, not {bar}.")
    if expected_end is not None and region.get("end_bar") not in (None, int(expected_end)):
        warnings.append(f"Region ends at bar {region['end_bar']}, expected {int(expected_end)} "
                        f"({beats:g} beats at the project tempo): did it follow the tempo?")
    if kind == "audio" and rec.get("tempo") and timing.get("tempo_bpm") and \
            abs(float(rec["tempo"]) - float(timing["tempo_bpm"])) > 0.01:
        warnings.append(f"The loop is {rec['tempo']:g} BPM and the project {timing['tempo_bpm']:g} BPM: "
                        "Logic 12.4 plays an imported audio loop at its own tempo, so it drifts off "
                        "the grid. Choose a loop at the project tempo (`sounds search --bpm`), or "
                        "a MIDI loop with --as-midi.")
    loop_key = rec.get("key")
    if transpose and loop_key:
        pc, scale = catalog.parse_key(loop_key)
        loop_key = f"{catalog.PITCH_NAMES[(pc + transpose) % 12]} {scale or ''}".strip()
    if same_key(loop_key, timing["key"]) is False:
        warnings.append(f"Loop key {loop_key} differs from the project key {timing['key']} "
                        f"({timing['source']}); "
                        + ("pass --transpose N." if as_midi else
                           "Logic does not transpose imported audio loops (choose a loop in the "
                           "song's key, or place a MIDI loop with --as-midi --transpose N)."))

    entry = {"id": rec["id"], "name": rec["name"], "path": rec["path"], "kind": kind,
             "bar": bar, "beats": beats, "loop_tempo": rec.get("tempo"), "key": loop_key,
             "track": placed["track"], "track_name": placed["track_name"],
             "transpose": transpose if as_midi else 0,
             "project": session.state.get("project_path")}
    loops = [l for l in session.state.get("loops", [])
             if l.get("project") == entry["project"] and (l["track"], l["bar"]) != (entry["track"], bar)]
    session.update(f"sounds place {rec['name']} @ bar {bar}", loops=loops + [entry], dirty=True)
    return {"action": "place", "loop": rec["name"], "id": rec["id"], "kind": kind, "bar": bar,
            "track": placed["track"], "track_name": placed["track_name"], "region": placed["region"],
            "loop_tempo": rec.get("tempo"), "project_tempo": timing["tempo_bpm"],
            "loop_key": loop_key, "project_key": timing["key"], "beats": beats,
            "expected_bars": bars, **result_extra, "warnings": warnings}


def _import_midi_at(session: Session, mid_path: str, bar: int) -> dict:
    """File > Import > MIDI File… with the playhead at ``bar``; returns the new track + region."""
    from cli_anything.logic_pro.core import audio as audio_mod
    from cli_anything.logic_pro.core import midi as midi_mod
    from cli_anything.logic_pro.utils import macos_bridge as bridge

    audio_mod.goto_bar(session, bar)
    before = bridge.logic_regions()
    imported = midi_mod.import_midi(session, mid_path)
    track = imported["new_track"]   # Logic's number (pads of a Drum Machine Designer kit count)
    region = audio_mod.wait_new_region(before, track)
    headers = bridge.logic_track_headers()
    return {"track": track, "track_name": next((h["name"] for h in headers if h["index"] == track), None),
            "region": region}
