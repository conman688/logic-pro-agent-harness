"""D4: read a saved Logic project offline (``Alternatives/NNN/ProjectData``) and diff two saves.

``ProjectData`` is a flat list of chunks (measured on Logic 12.4, every project on this Mac
parses end to end; LOGIC.md §3 "ProjectData"):

* a 24-byte file header, then chunks of a 36-byte header + payload;
* chunk header: 4-byte tag stored reversed (``qeSM`` = ``MSeq``), u16 version, u16 group,
  u32 at 6 the object id (sequences, environment objects) and two u32 at 10/14 whose meaning
  depends on the tag (channel and slot for ``AuCU``; parent index for ``Trak``), u64 at 28
  the payload length.

What is decoded (every rule below was measured by saving the same project before and after
one change in Logic):

* **Arrange folder** = the ``MSeq`` in group 0x17 with id 4. Its ``Trak`` children are the
  tracks in order; ``Trak`` payload u32 at 8 = the track's environment object (``Envi`` id).
* **Regions** = the folder's ``EvSq``, 80-byte records: byte 0 = 0x20 MIDI region, 0x24 audio
  region; u32 at 4 = position in ticks (960 per quarter, bar 1 = 34560); u8 at 20 = track
  number (1-based); u32 at 32 = the region's ``MSeq`` id (MIDI). A MIDI region's ``MSeq``
  holds its name (u16 length at 16, text at 18, padded to an even length) and length (u32,
  ticks, 60 bytes after the padded name); its ``EvSq``
  holds the notes (16-byte records, status 0x9n: u32 at 4 = position, region start = 38400;
  velocity at 11, pitch at 12; the next record's u32 at 12 = length).
* **Channel strips** = ``Envi`` objects (name: u16 length at 158, text at 160, padded to an
  even length; the next byte = channel index + 1) and their ``AuCU`` chunks (channel = header u32 at 10, slot
  at 14). ``AuCU`` payload u16 at 4: 1 = plug-in (preset at 14, plug-in name at 120, byte 118:
  0 instrument, 2 audio effect), 5 = patch (name at 16, category at 80), 7 = settings blob.
* **Audio regions**: the region record's u32 at 44 = the ``AuRg`` chunk's id (header u32 at 6);
  ``AuRg`` name (u16 length at 74, text at 76), length in samples u32 at 22 (measured
  2026-12-10: two Apple Loops, 962,182 and 232,616 samples = the files' lengths).

Not decoded yet: tempo changes (MetaData's first tempo only), meter changes, markers, the
chord track, sends/buses, fader levels (use ``surface status`` live).
"""

from __future__ import annotations

import hashlib
import os
import struct
from dataclasses import dataclass
from pathlib import Path

TICKS_PER_QUARTER = 960
REGION_ORIGIN = 34560      # folder event position of bar 1 beat 1
NOTE_ORIGIN = 38400        # region-relative note position of the region start
SEQ_LENGTH_AFTER_NAME = 60  # MSeq: region length (u32 ticks) this far past the padded name
AUDIO_REGION_ID_AT = 44     # audio region record: u32 = its AuRg chunk's id
FOLDER_GROUP = 0x17
ARRANGE_FOLDER_ID = 4
FILE_HEADER = 24
CHUNK_HEADER = 36
REGION_RECORD = 80
EVENT_RECORD = 16
EVENT_END = 0xF1
PLUGIN_KINDS = {0: "instrument", 1: "midi_fx", 2: "audio_fx"}
CHANNEL_TYPES = {0x40: "audio", 0x42: "aux", 0x43: "instrument", 0x44: "output",
                 0x45: "bus", 0x46: "master", 0x4C: "output"}


@dataclass(frozen=True)
class Chunk:
    offset: int
    tag: str
    header: bytes      # the 24 bytes between tag and length
    data: bytes

    def u16(self, at: int) -> int:
        return struct.unpack_from("<H", self.header, at)[0]

    def u32(self, at: int) -> int:
        return struct.unpack_from("<I", self.header, at)[0]

    @property
    def group(self) -> int:
        return self.u16(2)

    @property
    def ident(self) -> int:
        return self.u32(6)


def read_chunks(blob: bytes) -> list[Chunk]:
    """Split ProjectData into chunks; raise ValueError if the layout does not hold."""
    if blob[:2] != b"#G":
        raise ValueError("not a Logic ProjectData file (no #G header)")
    out: list[Chunk] = []
    pos = FILE_HEADER
    while pos + CHUNK_HEADER <= len(blob):
        tag = blob[pos:pos + 4]
        if not all(32 <= c < 127 for c in tag):
            raise ValueError(f"ProjectData: no chunk tag at byte {pos}")
        length = struct.unpack_from("<Q", blob, pos + 28)[0]
        end = pos + CHUNK_HEADER + length
        if end > len(blob):
            raise ValueError(f"ProjectData: chunk {tag[::-1]!r} at {pos} runs past the end")
        out.append(Chunk(pos, tag[::-1].decode("latin-1"), blob[pos + 4:pos + 28],
                         blob[pos + CHUNK_HEADER:end]))
        pos = end
    if pos != len(blob):
        raise ValueError(f"ProjectData: {len(blob) - pos} trailing bytes")
    return out


def _cstr(data: bytes, at: int, size: int = 64) -> str:
    return data[at:at + size].split(b"\0", 1)[0].decode("utf-8", "replace")


def _pstr(data: bytes, at: int) -> str:
    """u16 length at ``at``, text after it."""
    if at + 2 > len(data):
        return ""
    n = struct.unpack_from("<H", data, at)[0]
    return data[at + 2:at + 2 + n].decode("utf-8", "replace")


def _after_pstr(data: bytes, at: int) -> int:
    """Offset just past a u16-length string at ``at``; Logic pads the text to an even length."""
    n = struct.unpack_from("<H", data, at)[0]
    return at + 2 + n + (n & 1)


def _u32(data: bytes, at: int) -> int:
    return struct.unpack_from("<I", data, at)[0]


def ticks_to_quarters(ticks: int) -> float:
    return round(ticks / TICKS_PER_QUARTER, 4)


def bar_beat(quarters: float, time_signature: str) -> str:
    """Quarter-note position from bar 1 -> Logic's "bar beat" text (constant meter)."""
    num, den = (int(x) for x in time_signature.split("/"))
    beat_q = 4 / den
    bar_q = num * beat_q
    bar = int(quarters // bar_q)
    beat = (quarters - bar * bar_q) / beat_q
    beat_txt = f"{beat + 1:g}"
    return f"{bar + 1} {beat_txt}"


# ── decoding ───────────────────────────────────────────────────────────


def _notes(events: bytes) -> list[dict]:
    notes = []
    for i in range(0, len(events) - EVENT_RECORD + 1, EVENT_RECORD):
        status = events[i]
        if status == EVENT_END:
            break
        if status & 0xF0 == 0x90 and i + 2 * EVENT_RECORD <= len(events):
            notes.append({
                "start": ticks_to_quarters(_u32(events, i + 4) - NOTE_ORIGIN),
                "pitch": events[i + 12],
                "velocity": events[i + 11],
                "length": ticks_to_quarters(_u32(events, i + EVENT_RECORD + 12)),
                "channel": (status & 0x0F) + 1,
            })
    return notes


def _channel_strip(units: list[Chunk]) -> dict:
    strip: dict = {"instrument": None, "midi_fx": [], "inserts": [], "patch": None,
                   "category": None}
    for c in sorted(units, key=lambda c: c.u32(14)):
        kind = struct.unpack_from("<H", c.data, 4)[0] if len(c.data) >= 6 else None
        if kind == 1 and len(c.data) >= 152:
            plug = {"name": _cstr(c.data, 120, 32), "preset": _cstr(c.data, 14, 64),
                    "kind": PLUGIN_KINDS.get(c.data[118], f"type {c.data[118]}")}
            if plug["preset"] == "#Custom#":
                plug["preset"] = None
            elif plug["preset"].endswith(".pst"):
                plug["preset"] = plug["preset"][:-4]
            if plug["kind"] == "instrument" and strip["instrument"] is None:
                strip["instrument"] = plug
            elif plug["kind"] == "midi_fx":
                strip["midi_fx"].append(plug)
            else:
                strip["inserts"].append(plug)
        elif kind == 5 and len(c.data) >= 96:
            strip["patch"] = _cstr(c.data, 16, 64) or None
            strip["category"] = _cstr(c.data, 80, 64) or None
    return strip


def decode(blob: bytes, time_signature: str = "4/4", sample_rate: int = 44100,
           tempo_bpm: float = 120.0, with_notes: bool = True) -> dict:
    """Tracks (with channel strips) and regions of one ProjectData blob."""
    chunks = read_chunks(blob)
    sequences: dict[int, Chunk] = {}
    seq_events: dict[int, bytes] = {}
    envi: dict[int, Chunk] = {}
    units: dict[int, list[Chunk]] = {}
    channel_kind: dict[int, str] = {}
    audio_regions: list[Chunk] = []
    audio_by_id: dict[int, Chunk] = {}
    folder_tracks: list[Chunk] = []
    in_folder = False
    last_seq = None
    for c in chunks:
        if c.tag == "MSeq":
            in_folder = c.group == FOLDER_GROUP and c.ident == ARRANGE_FOLDER_ID
            last_seq = c
            if c.group == FOLDER_GROUP:
                sequences[c.ident] = c
        elif c.tag == "Trak" and in_folder and c.data and c.u32(10) == 0xFFFFFFFF:
            folder_tracks.append(c)
        elif c.tag == "EvSq" and last_seq is not None:
            if last_seq.group == FOLDER_GROUP:
                seq_events[last_seq.ident] = c.data
            last_seq = None
        elif c.tag == "Envi":
            envi[c.ident] = c
        elif c.tag == "AuCU":
            units.setdefault(c.u32(10), []).append(c)
        elif c.tag == "AuCO" and len(c.data) >= 8 and c.data[4] in CHANNEL_TYPES:
            channel_kind[c.u32(10)] = CHANNEL_TYPES[c.data[4]]
        elif c.tag == "AuRg":
            audio_regions.append(c)
            audio_by_id[c.ident] = c
    if ARRANGE_FOLDER_ID not in sequences:
        raise ValueError("ProjectData: no arrange folder (MSeq group 0x17, id 4)")

    tracks = []
    # Trak payload byte 0: 1 = a track in the Tracks area; 3 = Logic's hidden output track
    # (named after its "Stereo Out" object), listed last and never shown
    visible = [t for t in sorted(folder_tracks, key=lambda c: c.u32(14)) if t.data[0] == 1]
    for n, t in enumerate(visible, 1):
        obj = _u32(t.data, 8) if len(t.data) >= 12 else None
        e = envi.get(obj)
        name, channel = None, None
        if e is not None and len(e.data) > 160:
            name = _pstr(e.data, 158)
            after = _after_pstr(e.data, 158)
            if after < len(e.data) and e.data[after]:
                channel = e.data[after] - 1
        track = {"index": n, "name": name, "object": obj, "channel": channel,
                 "kind": channel_kind.get(channel) if channel is not None else None,
                 "type": t.data[0] if t.data else None}
        if channel is not None and channel in units:
            track.update(_channel_strip(units[channel]))
        track["regions"] = []
        tracks.append(track)

    by_number = {t["index"]: t for t in tracks}
    events = seq_events.get(ARRANGE_FOLDER_ID, b"")
    audio_i = 0
    for i in range(0, len(events) - REGION_RECORD + 1, REGION_RECORD):
        rec = events[i:i + REGION_RECORD]
        if rec[0] not in (0x20, 0x24):
            continue
        start = ticks_to_quarters(_u32(rec, 4) - REGION_ORIGIN)
        region: dict = {"start_beats": start, "start": bar_beat(start, time_signature)}
        if rec[0] == 0x20:
            seq = sequences.get(_u32(rec, 32))
            region["kind"] = "midi"
            region["name"] = _pstr(seq.data, 16) if seq else None
            at = _after_pstr(seq.data, 16) + SEQ_LENGTH_AFTER_NAME if seq else None
            region["length_beats"] = (ticks_to_quarters(_u32(seq.data, at))
                                      if seq and at + 4 <= len(seq.data) else None)
            notes = _notes(seq_events.get(_u32(rec, 32), b""))
            region["notes"] = len(notes)
            region["content"] = hashlib.sha1(repr(
                [(x["start"], x["pitch"], x["length"]) for x in notes]).encode()).hexdigest()[:12]
            if notes:
                region["pitch_range"] = [min(x["pitch"] for x in notes),
                                         max(x["pitch"] for x in notes)]
            if with_notes:
                region["note_list"] = notes
        else:
            # the record names its AuRg by id; file order is not region order
            rg = audio_by_id.get(_u32(rec, AUDIO_REGION_ID_AT))
            if rg is None and audio_i < len(audio_regions):
                rg = audio_regions[audio_i]
            audio_i += 1
            region["kind"] = "audio"
            region["name"] = _pstr(rg.data, 74) if rg else None
            samples = struct.unpack_from("<I", rg.data, 22)[0] if rg and len(rg.data) >= 26 else None
            region["length_beats"] = (round(samples / sample_rate * tempo_bpm / 60, 4)
                                      if samples and sample_rate and tempo_bpm else None)
            region["content"] = region["name"]
        if region.get("length_beats") is not None:
            region["end_beats"] = round(start + region["length_beats"], 4)
        track = by_number.get(rec[20])
        region["track"] = rec[20]
        if track is not None:
            track["regions"].append(region)
    for t in tracks:
        t["regions"].sort(key=lambda r: r["start_beats"])
    return {"tracks": tracks,
            "regions": sum(len(t["regions"]) for t in tracks),
            "chunks": len(chunks)}


# ── bundle level ───────────────────────────────────────────────────────


def project_data_path(bundle: str | os.PathLike, alternative: str | None = None) -> Path:
    from cli_anything.logic_pro.core.project import metadata_plist
    bundle = Path(bundle)
    if alternative is not None:
        path = bundle / "Alternatives" / alternative / "ProjectData"
    else:
        meta = metadata_plist(bundle)
        if meta is None:
            raise FileNotFoundError(f"{bundle} has no saved alternative (never saved?)")
        path = meta.parent / "ProjectData"
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found")
    return path


def explain(bundle: str | os.PathLike, alternative: str | None = None,
            with_notes: bool = False) -> dict:
    """Everything decodable about a saved project, without Logic."""
    from cli_anything.logic_pro.core.project import read_project_metadata
    bundle = Path(os.path.realpath(os.path.expanduser(str(bundle))))
    meta = read_project_metadata(bundle)
    if alternative is not None:
        import plistlib
        with open(bundle / "Alternatives" / alternative / "MetaData.plist", "rb") as f:
            m = plistlib.load(f)
        meta.update(tempo_bpm=m.get("BeatsPerMinute"), alternative=alternative,
                    time_signature=f"{m.get('SongSignatureNumerator')}/"
                                   f"{m.get('SongSignatureDenominator')}")
    meter = meta.get("time_signature") or "4/4"
    data = project_data_path(bundle, alternative).read_bytes()
    body = decode(data, meter, int(meta.get("sample_rate") or 44100),
                  float(meta.get("tempo_bpm") or 120), with_notes)
    result = {
        "project": str(bundle),
        "alternative": meta.get("alternative"),
        "tempo_bpm": meta.get("tempo_bpm"),
        "time_signature": meter,
        "key": meta.get("key"),
        "sample_rate": meta.get("sample_rate"),
        "last_saved_from": meta.get("last_saved_from"),
        "tracks": body["tracks"],
        "regions": body["regions"],
        "files": {"audio": meta.get("audio_files", []),
                  "unused_audio": meta.get("unused_audio_files", [])},
        "not_decoded": ["tempo and meter changes (first tempo only)", "markers", "chord track",
                        "sends and buses", "fader, pan and mute (use `surface status` live)"],
        "source": "offline: Alternatives/*/ProjectData + MetaData.plist (as of the last save)",
    }
    result["summary"] = summary(result)
    return result


def summary(e: dict) -> list[str]:
    """One line for the project, one per track (sound, plug-ins, regions)."""
    lines = [f"{e.get('tempo_bpm'):g} BPM, {e.get('time_signature')}, {e.get('key')}, "
             f"{len(e['tracks'])} tracks, {e['regions']} regions"]
    for t in e["tracks"]:
        sound = t.get("patch") or (t.get("instrument") or {}).get("name") or t.get("kind") or "?"
        fx = ", ".join(_plugins(t)[1 if t.get("instrument") else 0:]) or "no inserts"
        regs = "; ".join(
            f"{r.get('name')} @ {r['start']} ({r.get('length_beats')} beats"
            + (f", {r['notes']} notes" if r.get("notes") is not None else "") + ")"
            for r in t["regions"]) or "no regions"
        lines.append(f"{t['index']}. {t.get('name')}: {sound} | {fx} | {regs}")
    return lines


def _change_line(c: dict) -> str:
    w = c["what"]
    if w == "region moved":
        where = (f"track {c['from_track']} -> {c['to_track']}, " if c["from_track"] != c["to_track"]
                 else f"track {c['to_track']}, ")
        return f"region '{c['name']}' moved: {where}{c['from']} -> {c['to']}"
    if w in ("region added", "region removed"):
        return f"{w}: '{c['name']}' on track {c['track']} at {c['start']}"
    if w == "region resized":
        return f"region '{c['name']}' on track {c['track']} resized: {c['from_beats']} -> {c['to_beats']} beats"
    if w == "plug-ins":
        return (f"track {c['track']} plug-ins: " + ", ".join(
            [f"+{p}" for p in c["added"]] + [f"-{p}" for p in c["removed"]]))
    if w in ("track added", "track removed"):
        return f"{w}: {c['track']}. {c['name']} ({c.get('patch')})"
    if w == "track renumbered":
        return f"track {c['from']} is now track {c['to']}"
    if "track" in c:
        return f"track {c['track']} {w.split(' ', 1)[1]}: {c['from']} -> {c['to']}"
    return f"{w}: {c['from']} -> {c['to']}"


# ── diff ───────────────────────────────────────────────────────────────


_TRACK_FIELDS = ("name", "kind", "patch", "category")


def _plugins(t: dict) -> list[str]:
    def fmt(p):
        return p["name"] + (f" ({p['preset']})" if p.get("preset") else "")
    return [fmt(p) for p in ([t["instrument"]] if t.get("instrument") else [])
            + t.get("midi_fx", []) + t.get("inserts", [])]


def _summary(changes: list[dict]) -> list[str]:
    """One line per change; renumbered tracks (they only moved down) fold into one line."""
    moved = [c for c in changes if c["what"] == "track renumbered"]
    lines = [_change_line(c) for c in changes if c["what"] != "track renumbered"]
    if moved:
        lines.append(f"{len(moved)} track(s) renumbered by inserted/removed tracks: "
                     + ", ".join(f"{c['from']}->{c['to']}" for c in moved[:6])
                     + (", ..." if len(moved) > 6 else ""))
    return lines or ["no differences"]


def _pair_tracks(a: list[dict], b: list[dict]) -> list[tuple[dict | None, dict | None]]:
    """Pair the tracks of two projects in order (a global alignment). Track numbers shift when a
    track or a Drum Machine Designer stack (24 pad tracks) is inserted above, so pairing by
    number reported every later track as changed. Same name scores 2, a renamed track 0 (a sound
    load renames the track to its patch), an added or removed track -1."""
    n, m = len(a), len(b)
    score = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        score[i][0] = -i
    for j in range(1, m + 1):
        score[0][j] = -j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            pair = 2 if a[i - 1]["name"] == b[j - 1]["name"] else 0
            score[i][j] = max(score[i - 1][j - 1] + pair, score[i - 1][j] - 1, score[i][j - 1] - 1)
    out: list[tuple[dict | None, dict | None]] = []
    i, j = n, m
    while i or j:
        pair = 2 if i and j and a[i - 1]["name"] == b[j - 1]["name"] else 0
        if i and j and score[i][j] == score[i - 1][j - 1] + pair:
            out.append((a[i - 1], b[j - 1]))
            i, j = i - 1, j - 1
        elif j and score[i][j] == score[i][j - 1] - 1:
            out.append((None, b[j - 1]))
            j -= 1
        else:
            out.append((a[i - 1], None))
            i -= 1
    return out[::-1]


def _region_key(r: dict) -> tuple:
    return (r.get("kind"), r.get("name"), r.get("content"))


def diff(a: dict, b: dict) -> dict:
    """What changed from explain() result ``a`` to ``b``."""
    changes: list[dict] = []
    for field in ("tempo_bpm", "time_signature", "key", "sample_rate"):
        if a.get(field) != b.get(field):
            changes.append({"what": field, "from": a.get(field), "to": b.get(field)})
    pairs = _pair_tracks(a["tracks"], b["tracks"])
    same_track = {x["index"]: y["index"] for x, y in pairs if x is not None and y is not None}
    for x, y in pairs:
        if x is None:
            changes.append({"what": "track added", "track": y["index"], "name": y["name"],
                            "patch": y.get("patch")})
            continue
        if y is None:
            changes.append({"what": "track removed", "track": x["index"], "name": x["name"],
                            "patch": x.get("patch")})
            continue
        i = y["index"]
        if x["index"] != i:
            changes.append({"what": "track renumbered", "track": i, "from": x["index"], "to": i})
        for field in _TRACK_FIELDS:
            if x.get(field) != y.get(field):
                changes.append({"what": f"track {field}", "track": i, "from": x.get(field),
                                "to": y.get(field)})
        pa, pb = _plugins(x), _plugins(y)
        if pa != pb:
            changes.append({"what": "plug-ins", "track": i, "from": pa, "to": pb,
                            "added": [p for p in pb if p not in pa],
                            "removed": [p for p in pa if p not in pb]})
    # regions: pair the same content (kind, name, notes); what is left is added/removed
    ra = [(t["index"], r) for t in a["tracks"] for r in t["regions"]]
    rb = [(t["index"], r) for t in b["tracks"] for r in t["regions"]]
    unmatched_b = list(rb)
    for ti, r in ra:
        cands = [(tj, s) for tj, s in unmatched_b if _region_key(s) == _region_key(r)]
        if not cands:
            changes.append({"what": "region removed", "track": ti, "name": r.get("name"),
                            "start": r["start"], "start_beats": r["start_beats"]})
            continue
        # prefer the same track and the nearest position
        home = same_track.get(ti)
        tj, s = min(cands, key=lambda c: (c[0] != home, abs(c[1]["start_beats"] - r["start_beats"])))
        unmatched_b.remove((tj, s))
        if tj != home or s["start_beats"] != r["start_beats"]:
            changes.append({"what": "region moved", "name": r.get("name"),
                            "from_track": ti, "to_track": tj,
                            "from": r["start"], "to": s["start"],
                            "from_beats": r["start_beats"], "to_beats": s["start_beats"]})
        if s.get("length_beats") != r.get("length_beats"):
            changes.append({"what": "region resized", "track": tj, "name": r.get("name"),
                            "from_beats": r.get("length_beats"), "to_beats": s.get("length_beats")})
    for tj, s in unmatched_b:
        changes.append({"what": "region added", "track": tj, "name": s.get("name"),
                        "start": s["start"], "start_beats": s["start_beats"],
                        "length_beats": s.get("length_beats")})
    return {"a": a["project"], "b": b["project"], "identical": not changes,
            "summary": _summary(changes),
            "changes": changes,
            "note": "regions are paired by name and notes; an edited region shows as "
                    "removed + added; tracks are paired by name and order (an inserted track or "
                    "Drum Machine Designer stack renumbers the tracks below it)"}
