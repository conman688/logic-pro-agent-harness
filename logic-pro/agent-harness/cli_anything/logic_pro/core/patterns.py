"""Logic Pro Step Sequencer patterns (``.pattern``) -> notes (Phase C4).

Format (Logic Pro 11.2.2, XML plist), decoded from the 202 factory patterns under
``Logic Pro.app/Contents/Resources/Step Sequencer Settings/Patterns``::

    kSessionDataKey.kSequenceDataKey
      propertyNodeKey            sequence defaults: ClockPerStep, Swing node, scale + root, Legato
      kStepSequenceRowsKey[]     one row per pitch / kit piece
        Start/EndIndexKey        the row's loop range in steps (rows may loop independently)
        RowNameKey               optional ("Bassline", "Accents" ...)
        propertyNodeKey          row defaults: Note{Note, NoteTranspose, OctaveTranspose,
                                 NoteScaleQuantize}, ClockPerStep, NextStepMode, SwingNode
        StepsKey[]               StepEnabled, TieEnabled, propertyNodeKey: Note{...}, Velocity,
                                 NoteLength, StartOffset, NoteRepeats, Probability, ClockPerStep

Every step value falls back step -> row -> sequence -> default, field by field.
Pitch = Note + NoteTranspose + 12 * OctaveTranspose (Note 60 = C3 in Logic = MIDI 60):
"Deep Dembow Beat" rows give 36 kick, 38 snare, 40 snare 2, 42 hat.
ClockPerStep is 32.32 fixed point in Logic ticks (960 per quarter): 240 = 1/16,
480 = 1/8, 160 = 1/16 triplet. Steps may carry their own rate.

Values marked PROVISIONAL are not stored in the files and were not yet compared with
Logic's own "Convert to MIDI Region" output (needs the GUI; see ROADMAP C4).
"""

from __future__ import annotations

import math
import plistlib
import random
from dataclasses import dataclass, field, replace

from cli_anything.logic_pro.core.midi import DRUM_NAMES, Note, midi_to_note

LOGIC_PPQ = 960
DEFAULT_STEP_TICKS = 240      # 1/16 when no ClockPerStep is stored (stored values agree)
DEFAULT_NOTE = 60
DEFAULT_VELOCITY = 100        # PROVISIONAL: velocity of a step with none stored
DEFAULT_GATE = 1.0            # PROVISIONAL: NoteLength (fraction of the step) when none stored
STRAIGHT = 50.0               # swing percent: 50 = straight, 66.7 = triplet feel
MAX_SWING = 75.0
DIRECTIONS = {0: "forward", 1: "reverse", 2: "pingpong", 3: "random"}  # PROVISIONAL mapping
DRUM_CATEGORY = "Drums"

_K = "kStepSequence"


@dataclass(frozen=True)
class Step:
    enabled: bool
    tie: bool
    pitch: int
    quantize: bool
    velocity: int
    gate: float
    offset: float          # fraction of the step, may be negative
    repeats: int           # extra hits inside the step (0 = one hit)
    probability: int       # percent
    ticks: int             # step length in Logic ticks
    seeded: bool = False   # a ProbabilitySeed is stored (Logic rolls with its own generator)


@dataclass(frozen=True)
class Row:
    name: str | None
    start: int
    end: int
    ticks: int             # the row's base step length (swing grid)
    direction: str
    channel: int | None
    swing: float | None
    steps: tuple[Step, ...]

    @property
    def pitch(self) -> int | None:
        hits = [s.pitch for s in self.steps[self.start:self.end] if s.enabled]
        return max(set(hits), key=hits.count) if hits else None

    @property
    def cycle_ticks(self) -> int:
        return sum(s.ticks for s in self.steps[self.start:self.end])


@dataclass(frozen=True)
class Pattern:
    name: str
    path: str
    category: str
    rows: tuple[Row, ...]
    swing: float | None
    scale_name: str | None
    scale_root: int
    scale: tuple[int, ...] | None   # semitones above the root; None = off/chromatic
    legato: bool
    scale_mode_id: int | None = None   # stored ScaleMode: 1 major, 2 minor, 3 neither
    swing_grid: int = 240   # Logic ticks: SwingTiming 0 = 1/8 (480), 1 or absent = 1/16 (240)
    unsupported: tuple[str, ...] = field(default=())

    @property
    def is_drums(self) -> bool:
        return self.category.split("/")[0] == DRUM_CATEGORY

    @property
    def loop_beats(self) -> float:
        return max((r.cycle_ticks for r in self.rows), default=0) / LOGIC_PPQ


# ── parsing ───────────────────────────────────────────────────────────────

def _node(d: dict) -> dict:
    return d.get("propertyNodeKey", {}) or {}


def _ticks(value) -> int | None:
    return int(value) >> 32 if isinstance(value, int) and value > 0 else None


def _first(key: str, *dicts: dict, default=None):
    for d in dicts:
        if key in d:
            return d[key]
    return default


def _scale(seq_note: dict) -> tuple[str | None, tuple[int, ...] | None]:
    sc = seq_note.get(f"{_K}NoteScaleKey") or {}
    name = sc.get(f"{_K}ScaleNameKey")
    intervals = tuple(int(i) for i in sc.get(f"{_K}ScaleIntervalsKey") or ())
    if not name or name in ("Off", "Chromatic") or len(set(intervals)) >= 12 or not intervals:
        return name, None
    return name, tuple(sorted({i % 12 for i in intervals}))


def _swing(node: dict) -> float | None:
    pct = (node.get(f"{_K}SwingNodeKey") or {}).get("kStepSequencerSwingPercentKey")
    return float(pct) if pct is not None else None


def parse_pattern(path: str, category: str | None = None) -> Pattern:
    with open(path, "rb") as f:
        data = plistlib.load(f)
    seq = data["kSessionDataKey"]["kSequenceDataKey"]
    seq_node = _node(seq)
    seq_note = seq_node.get(f"{_K}NoteKey", {}) or {}
    scale_name, scale = _scale(seq_note)
    seq_ticks = _ticks(seq_node.get(f"{_K}ClockPerStepKey")) or DEFAULT_STEP_TICKS
    unsupported: set[str] = set()
    rows = []
    for r in seq.get(f"{_K}RowsKey", []):
        r_node = _node(r)
        r_note = r_node.get(f"{_K}NoteKey", {}) or {}
        r_ticks = _ticks(r_node.get(f"{_K}ClockPerStepKey")) or seq_ticks
        steps = []
        for s in r.get(f"{_K}StepsKey", []):
            s_node = _node(s)
            s_note = s_node.get(f"{_K}NoteKey", {}) or {}
            pitch = (_first(f"{_K}NoteKey", s_note, r_note, default=DEFAULT_NOTE)
                     + _first(f"{_K}NoteTransposeKey", s_note, r_note, default=0)
                     + 12 * _first(f"{_K}OctaveTransposeKey", s_note, r_note, default=0))
            if f"{_K}RecurrenceKey" in s and s.get(f"{_K}StepEnabledKey"):
                unsupported.add("step recurrence ignored: such steps play every loop")
            steps.append(Step(
                enabled=bool(s.get(f"{_K}StepEnabledKey")),
                tie=bool(s.get(f"{_K}TieEnabledKey")),
                pitch=int(pitch),
                quantize=bool(_first(f"{_K}NoteScaleQuantizeKey", s_note, r_note, default=False)),
                velocity=int(s_node.get(f"{_K}VelocityKey", DEFAULT_VELOCITY)),
                gate=float(s_node.get(f"{_K}NoteLengthKey", DEFAULT_GATE)),
                offset=float(s_node.get(f"{_K}StartOffsetKey", 0.0)),
                repeats=max(0, int(s_node.get(f"{_K}NoteRepeatsKey", 0))),
                probability=int(s_node.get(f"{_K}ProbabilityKey", 100)),
                ticks=_ticks(s_node.get(f"{_K}ClockPerStepKey")) or r_ticks,
                seeded=f"{_K}ProbabilitySeedKey" in s_node,
            ))
        start = int(r.get(f"{_K}StartIndexKey", 0))
        end = min(int(r.get(f"{_K}EndIndexKey", len(steps))), len(steps))
        if end <= start:
            continue
        mode = int(r_node.get(f"{_K}NextStepModeKey", seq_node.get(f"{_K}NextStepModeKey", 0)))
        rows.append(Row(
            name=r.get(f"{_K}RowNameKey"), start=start, end=end, ticks=r_ticks,
            direction=DIRECTIONS.get(mode, "forward"),
            channel=r_node.get(f"{_K}MidiChannelKey"),
            swing=_swing(r_node), steps=tuple(steps)))
    name = path.rsplit("/", 1)[-1].removesuffix(".pattern")
    if category is None:
        parts = path.split("/Patterns/", 1)
        category = parts[1].rsplit("/", 1)[0] if len(parts) == 2 and "/" in parts[1] else ""
    return Pattern(
        name=name, path=path, category=category.removeprefix("Patterns/"), rows=tuple(rows),
        swing=_swing(seq_node), scale_name=scale_name,
        scale_root=int(seq_note.get(f"{_K}NoteScaleRootKey", 0)) % 12, scale=scale,
        legato=bool(seq_node.get(f"{_K}LegatoKey", False)),
        scale_mode_id=(seq_note.get(f"{_K}NoteScaleKey") or {}).get(f"{_K}ScaleModeKey"),
        swing_grid=480 if (seq_node.get(f"{_K}SwingNodeKey") or {}).get("kStepSequencerSwingTimingKey") == 0 else 240,
        unsupported=tuple(sorted(unsupported)))


def resolve_pattern(item: str) -> Pattern:
    """Pattern by catalogue id or exact name, or a path to a .pattern file."""
    import os

    if item.endswith(".pattern") and os.path.exists(os.path.expanduser(item)):
        return parse_pattern(os.path.abspath(os.path.expanduser(item)))
    from cli_anything.logic_pro.core import catalog

    rec = catalog.info(item)
    if rec.get("ambiguous"):
        hits = [m for m in rec["matches"] if m["type"] == "pattern"]
        if not hits:
            raise ValueError(f"{item!r} names no step pattern")
        rec = catalog.info(hits[0]["id"])
    if rec["type"] != "pattern":
        raise ValueError(f"{rec['name']!r} is a {rec['type']}, not a step pattern "
                         "(list them: sounds search --type pattern)")
    return parse_pattern(rec["path"], rec.get("category"))


# ── pitch helpers ─────────────────────────────────────────────────────────

def snap_to_scale(pitch: int, root: int, scale: tuple[int, ...]) -> int:
    """Nearest scale tone; a tie resolves upwards (measured in Logic 12.4)."""
    for delta in (0, 1, -1, 2, -2, 3, -3):
        if (pitch + delta - root) % 12 in scale:
            return pitch + delta
    return pitch


MAJOR = (0, 2, 4, 5, 7, 9, 11)
NATURAL_MINOR = (0, 2, 3, 5, 7, 8, 10)


def scale_mode(scale_name: str | None) -> str | None:
    n = (scale_name or "").lower()
    if any(w in n for w in ("minor", "aeolian", "dorian", "phrygian", "locrian")):
        return "minor"
    if any(w in n for w in ("major", "ionian", "lydian", "mixolydian")):
        return "major"
    return None


def pattern_key(pattern: Pattern) -> tuple[int, str, str] | None:
    """(tonic pc, mode, 'stored'|'default'|'estimated') of a melodic pattern; None for drums.

    The stored ScaleMode (1 major, 2 minor) decides the mode, else the scale's name. A
    pattern with no stored scale acts as C major in Logic ('default'). Otherwise (scale
    Off, ScaleMode 3, modes without a major/minor reading) the key is estimated from the
    notes; Logic does not move such a pattern."""
    if pattern.is_drums:
        return None
    if pattern.scale_name is None:
        return 0, "major", "default"
    mode = {1: "major", 2: "minor", 3: None}.get(pattern.scale_mode_id, scale_mode(pattern.scale_name))
    if pattern.scale and mode:
        return pattern.scale_root, mode, "stored"
    from cli_anything.logic_pro.core.theory import estimate_key

    notes, _ = render_pattern(pattern, probability="all")
    weights = [0.0] * 12
    for n in notes:
        weights[n.pitch % 12] += n.length
    if not any(weights):
        return None
    pc, est_mode, _ = estimate_key(weights)
    return pc, est_mode, "estimated"


def key_move(pattern: Pattern, key: str) -> tuple[int, int, tuple | None, dict]:
    """How to move a melodic pattern into ``key``: (semitones, source tonic, parallel-mode
    degree map or None, report). Measured in Logic 12.4: the shift is the raw root
    difference (C major -> A major = +9, A minor -> C major = -9), not the nearest way; an
    estimated key is reported but not moved."""
    from cli_anything.logic_pro.core.catalog import parse_key
    from cli_anything.logic_pro.core.theory import note_name

    found = pattern_key(pattern)
    if found is None:
        return 0, pattern.scale_root, None, {}
    src_pc, src_mode, source = found
    if source == "estimated":
        return 0, pattern.scale_root, None, {
            "source_key": f"{note_name(src_pc, f'{note_name(src_pc)} {src_mode}')} {src_mode}",
            "source_key_from": source, "key_moved": False}
    dst_pc, dst_mode = parse_key(key)
    shift = dst_pc - src_pc          # Logic: the raw root difference (A minor -> C major = -9)
    info = {"source_key": f"{note_name(src_pc, f'{note_name(src_pc)} {src_mode}')} {src_mode}",
            "source_key_from": source}
    mode_map = None
    if dst_mode and dst_mode != src_mode:
        mode_map = (MAJOR, NATURAL_MINOR) if src_mode == "major" else (NATURAL_MINOR, MAJOR)
        info["mode_mapped"] = f"{src_mode}->{dst_mode}"
    return shift, src_pc, mode_map, info


def map_mode(pitch: int, root: int, src: tuple[int, ...], dst: tuple[int, ...]) -> int:
    """Move a pitch between parallel modes by scale degree (C major E -> C minor Eb);
    notes outside ``src`` move with the scale degree below them."""
    pc = (pitch - root) % 12
    below = max(i for i, step in enumerate(src) if step <= pc)
    return pitch + (dst[below] - src[below])


# ── rendering ─────────────────────────────────────────────────────────────

def q64(fraction: float) -> float:
    """Logic quantises step fractions (gate, offset) up to 1/64 of the step."""
    return math.ceil(round(fraction * 64, 6)) / 64


def swing_delay(position: float, grid: float, percent: float) -> float:
    """Delay (same unit as ``grid``) for an event at ``position`` under MPC-style swing:
    the second of each pair of ``grid`` steps moves to ``percent`` % of the pair."""
    if percent == STRAIGHT or grid <= 0:
        return 0.0
    index = position / grid
    if abs(index - round(index)) > 1e-6 or round(index) % 2 == 0:
        return 0.0
    return 2 * grid * (percent - STRAIGHT) / 100.0


def _order(row: Row, rng: random.Random):
    """Step indices in play order, cycle after cycle (endless)."""
    forward = list(range(row.start, row.end))
    if row.direction == "reverse":
        cycle = forward[::-1]
    elif row.direction == "pingpong":
        cycle = forward + forward[::-1]   # Logic's ping-pong plays both end steps twice
    else:
        cycle = forward
    while True:
        if row.direction == "random":
            cycle = [rng.choice(forward) for _ in forward]
        yield from cycle


def tie_groups(row: Row) -> dict[int, int]:
    """Step index -> index of the tied step whose note it belongs to (silent if disabled).

    A tie joins step i to step i+1 (by index, whatever the play direction) and goes on
    while the joined step has its own tie set; joined steps never retrigger."""
    groups: dict[int, int] = {}
    for i in range(row.start, row.end):
        s = row.steps[i]
        if not s.tie or i in groups:      # a disabled tied step silences the steps it joins
            continue
        groups[i] = i
        j = i
        while row.steps[j].tie and j + 1 < row.end and (j + 1) not in groups:
            j += 1
            groups[j] = i
    return groups


def _check_swing(percent: float | None) -> None:
    if percent is not None and not STRAIGHT <= percent <= MAX_SWING:
        raise ValueError(f"swing must be {STRAIGHT:g}-{MAX_SWING:g} % (50 = straight), got {percent}")


def render_pattern(pattern: Pattern, beats: float | None = None, swing: float | None = None,
                   seed: int = 0, probability: str = "seeded",
                   key: str | None = None, trace: list | None = None) -> tuple[list[Note], dict]:
    """Render ``pattern`` for ``beats`` (default: one loop) into notes.

    ``swing`` overrides the stored swing (percent, on the pattern's swing grid: 1/16, or
    1/8 when SwingTiming is 0). ``probability``: "seeded" plays a step with its stored
    chance (deterministic for a ``seed``; Logic rolls its own dice, so the dropped steps
    differ from Logic's); "all" plays every step. With ``key``, a melodic pattern moves
    the way Logic 12.4 moves it in a project in that key: by the raw root difference and,
    when the modes differ, by scale degree (major <-> minor); see ``key_move``.
    ``trace`` (a list) receives ``(note, from_probability_step)`` pairs.
    """
    if probability not in ("seeded", "all"):
        raise ValueError("probability must be 'seeded' or 'all'")
    _check_swing(swing)
    total = round((beats if beats is not None else pattern.loop_beats) * LOGIC_PPQ)
    if total <= 0:
        raise ValueError(f"Pattern {pattern.name!r} has no steps to render")
    transpose, src_root, mode_map, key_info = 0, pattern.scale_root, None, {}
    snap_key = None
    if key and not pattern.is_drums:
        if pattern.scale_name is None:     # no stored scale: Logic snaps every note to C major
            snap_key = (0, MAJOR)          # and then moves it like a stored C major pattern
        transpose, src_root, mode_map, key_info = key_move(pattern, key)
    notes: list[Note] = []
    stats = {"dropped_by_probability": 0, "snapped_to_scale": 0}
    for r_idx, row in enumerate(pattern.rows):
        row_first = len(notes)
        rng = random.Random(f"{seed}:{pattern.name}:{r_idx}")
        pct = swing if swing is not None else (row.swing or pattern.swing or STRAIGHT)
        visits: list[tuple[int, int, int]] = []   # (step index, start tick, ticks)
        t = 0
        horizon = total + sum(row.steps[i].ticks for i in range(row.start, row.end))
        for idx in _order(row, rng):
            if t >= horizon:   # one cycle past the end: a tie running over the end holds on
                break
            visits.append((idx, t, row.steps[idx].ticks))
            t += row.steps[idx].ticks
        groups = tie_groups(row)
        consumed: set[int] = set()
        for v, (idx, start, ticks) in enumerate(visits):
            if start >= total:   # past the end: only a tie run that started before it sounds
                break
            if v in consumed:
                continue
            head = groups.get(idx)
            run = [v]
            if head is not None:
                # consecutive visits of one tie group sound as one note from the first of
                # them (in reverse play that is the step the head ties into)
                while run[-1] + 1 < len(visits) and groups.get(visits[run[-1] + 1][0]) == head \
                        and visits[run[-1] + 1][1] == visits[run[-1]][1] + visits[run[-1]][2]:
                    run.append(run[-1] + 1)
                consumed.update(run[1:])
                idx = head
            step = row.steps[idx]
            if not step.enabled:
                continue
            if probability == "seeded" and step.probability < 100 \
                    and rng.random() * 100 >= step.probability:
                stats["dropped_by_probability"] += 1
                continue
            pitch = step.pitch
            if not pattern.is_drums:
                if step.quantize and pattern.scale:
                    snapped = snap_to_scale(pitch, pattern.scale_root, pattern.scale)
                    stats["snapped_to_scale"] += snapped != pitch
                    pitch = snapped
                if snap_key:
                    pitch = snap_to_scale(pitch, *snap_key)
                if mode_map:
                    pitch = map_mode(pitch, src_root, *mode_map)
                pitch += transpose
            if not 0 <= pitch <= 127:
                continue
            gate = q64(step.gate)
            length = ticks * gate
            span = ticks
            if len(run) > 1:
                # a tie holds the note through the tied-into steps (enabled or not: they
                # never retrigger); the head step's gate applies to the whole tied span
                span = sum(visits[k][2] for k in run)
                length = span * gate
            delay = q64(step.offset) * ticks
            hits = step.repeats + 1
            for h in range(hits):
                at = start + delay + h * span / hits
                if h == 0:   # swing moves a step (on an odd grid line), not its repeat hits
                    at += swing_delay(at, pattern.swing_grid, pct)
                if at < 0 or at >= total:
                    continue
                dur = (span / hits) * gate if hits > 1 else length
                dur = max(1.0, min(dur, total - at))
                notes.append(Note(at / LOGIC_PPQ, dur / LOGIC_PPQ, pitch, max(1, min(127, step.velocity))))
                if trace is not None:
                    trace.append((notes[-1], step.probability < 100))
        notes[row_first:] = truncate_overlaps(notes[row_first:])
    notes.sort(key=lambda n: (n.start, n.pitch))
    info = {
        "pattern": pattern.name, "category": pattern.category, "drums": pattern.is_drums,
        "rows": len(pattern.rows), "loop_beats": round(pattern.loop_beats, 4),
        "beats": round(total / LOGIC_PPQ, 4), "notes": len(notes),
        "swing": swing if swing is not None else pattern.swing,
        "scale": pattern.scale_name, "scale_root": pattern.scale_root,
        "transpose": transpose, **key_info,
        "probability": probability, "seed": seed, **stats,
    }
    if pattern.unsupported:
        info["unsupported"] = list(pattern.unsupported)
    return notes, info


COMPARE_TOL_TICKS = 2   # at LOGIC_PPQ: Logic exports at 480 PPQ, and rounds a few repeat hits


def compare_with_export(pattern: Pattern, path: str, beats: float | None = None,
                        key: str | None = None, start_beat: float = 0.0) -> dict:
    """Diff ``render_pattern`` against a MIDI file Logic exported from a pattern region.

    Note-ons (time, pitch, velocity) and note-offs (time, pitch) are compared as multisets,
    so overlapping notes need no pairing. Only Logic notes inside the region
    (``start_beat`` .. + ``beats``) count. Steps with a probability below 100 % are left out
    on both sides (Logic rolls its own dice). Rows in random order cannot match note for note:
    ``random_rows`` says so."""
    import mido

    beats = beats if beats is not None else pattern.loop_beats
    trace: list = []
    notes, _ = render_pattern(pattern, beats=beats, probability="all", key=key, trace=trace)
    prob = [(round(n.start * LOGIC_PPQ), n.pitch) for n, p in trace if p]
    near = lambda a, b: abs(a - b) <= COMPARE_TOL_TICKS          # noqa: E731
    is_prob = lambda t, p: any(q[1] == p and near(q[0], t) for q in prob)   # noqa: E731

    mf = mido.MidiFile(path)
    k, origin, end = LOGIC_PPQ / mf.ticks_per_beat, round(start_beat * LOGIC_PPQ), beats * LOGIC_PPQ
    l_on, l_off, open_on = [], [], {}
    for track in mf.tracks:
        now = 0
        for msg in track:
            now += msg.time
            t = round(now * k) - origin
            if msg.type == "note_on" and msg.velocity > 0:
                open_on.setdefault(msg.note, []).append(t)
                if 0 <= t < end:
                    l_on.append((t, msg.note, msg.velocity))
            elif msg.type in ("note_off", "note_on") and open_on.get(msg.note):
                if 0 <= open_on[msg.note].pop(0) < end:
                    l_off.append((t, msg.note))
    # a probability step's note-off is unknown on Logic's side: drop the off of each such on
    for t, p, _ in [e for e in l_on if is_prob(e[0], e[1])]:
        after = [i for i, f in enumerate(l_off) if f[1] == p and f[0] > t]
        if after:
            l_off.pop(min(after, key=lambda i: l_off[i][0]))
    l_on = [e for e in l_on if not is_prob(e[0], e[1])]
    ours = [n for n in notes if not is_prob(round(n.start * LOGIC_PPQ), n.pitch)]
    o_on = [(round(n.start * LOGIC_PPQ), n.pitch, n.velocity) for n in ours]
    o_off = [(round((n.start + n.length) * LOGIC_PPQ), n.pitch) for n in ours]

    def unmatched(a, b, eq):
        rest, left = list(b), []
        for x in a:
            i = next((i for i, y in enumerate(rest) if eq(x, y)), None)
            left.append(x) if i is None else rest.pop(i)
        return left, rest

    on_ours, on_logic = unmatched(o_on, l_on, lambda x, y: x[1] == y[1] and x[2] == y[2] and near(x[0], y[0]))
    off_ours, off_logic = unmatched(o_off, l_off, lambda x, y: x[1] == y[1] and near(x[0], y[0]))
    to_beats = lambda evs: [(round(e[0] / LOGIC_PPQ, 4), *e[1:]) for e in evs]   # noqa: E731
    return {"pattern": pattern.name, "beats": beats, "key": key, "notes_ours": len(o_on),
            "notes_logic": len(l_on), "exact": not (on_ours or on_logic or off_ours or off_logic),
            "random_rows": any(r.direction == "random" for r in pattern.rows),
            "skipped_probability_notes": len(notes) - len(ours),
            "note_ons_only_ours": to_beats(on_ours), "note_ons_only_logic": to_beats(on_logic),
            "note_offs_only_ours": to_beats(off_ours), "note_offs_only_logic": to_beats(off_logic)}


def truncate_overlaps(notes: list[Note]) -> list[Note]:
    """Within one row a note ends where the next note of the same pitch starts (measured:
    notes of other pitches, and notes in other rows, overlap freely)."""
    out = []
    by_pitch: dict[int, list[Note]] = {}
    for n in sorted(notes, key=lambda n: (n.start, -n.length)):
        by_pitch.setdefault(n.pitch, []).append(n)
    for pitch, ns in by_pitch.items():
        for i, n in enumerate(ns):
            nxt = next((m.start for m in ns[i + 1:] if m.start > n.start + 1e-9), None)
            if nxt is not None and n.start + n.length > nxt:
                n = Note(n.start, nxt - n.start, n.pitch, n.velocity)
            out.append(n)
    return out


# ── groove on any note list ───────────────────────────────────────────────

def apply_swing(notes: list[Note], percent: float, grid: float = 0.25) -> list[Note]:
    """Delay notes that start on odd ``grid`` positions (beats; 0.25 = 1/16)."""
    _check_swing(percent)
    return [replace(n, start=n.start + swing_delay(n.start, grid, percent)) for n in notes]


def humanize(notes: list[Note], timing_beats: float = 0.0, velocity: int = 0,
             seed: int = 0) -> list[Note]:
    """Uniform random timing (±beats) and velocity (±) offsets, reproducible per seed."""
    if timing_beats < 0 or velocity < 0:
        raise ValueError("humanize amounts must be >= 0")
    rng = random.Random(f"humanize:{seed}")
    out = []
    for n in notes:
        dt = rng.uniform(-timing_beats, timing_beats) if timing_beats else 0.0
        dv = rng.randint(-velocity, velocity) if velocity else 0
        out.append(replace(n, start=max(0.0, n.start + dt), velocity=max(1, min(127, n.velocity + dv))))
    return sorted(out, key=lambda n: (n.start, n.pitch))


SNARES = (38, 40)
GHOST_VELOCITY = (24, 42)


def ghost_notes(notes: list[Note], percent: float, seed: int = 0, swing: float = STRAIGHT,
                grid: float = 0.25, pitch: int = 38) -> list[Note]:
    """Add quiet snare hits on free ``grid`` steps next to each snare hit, each with
    ``percent`` % chance (seeded). Ghosts follow ``swing`` like the grid they sit on."""
    if not 0 <= percent <= 100:
        raise ValueError("ghost-note chance must be 0-100 %")
    if not percent:
        return notes
    rng = random.Random(f"ghosts:{seed}")
    taken = {round(n.start / grid) for n in notes}
    snare_steps = sorted({round(n.start / grid) for n in notes if n.pitch in SNARES})
    added = []
    for s in snare_steps:
        for cand in (s - 1, s + 1):
            if cand < 0 or cand in taken or rng.random() * 100 >= percent:
                continue
            taken.add(cand)
            pos = cand * grid
            added.append(Note(pos + swing_delay(pos, grid, swing), grid * 0.5, pitch,
                              rng.randint(*GHOST_VELOCITY)))
    return sorted([*notes, *added], key=lambda n: (n.start, n.pitch))


# ── description ───────────────────────────────────────────────────────────

def describe(pattern: Pattern, middle_c: str = "C4") -> dict:
    """Rows, pitches and a step grid per row ('x' hit, '-' tie, '.' rest)."""
    drum_names = {v: k for k, v in reversed(list(DRUM_NAMES.items()))}
    rows = []
    for row in pattern.rows:
        cells = []
        for i in range(row.start, row.end):
            st = row.steps[i]
            cells.append("x" if st.enabled else "-" if i > row.start and row.steps[i - 1].tie else ".")
        pitches = sorted({s.pitch for s in row.steps[row.start:row.end] if s.enabled})
        label = [drum_names.get(p, midi_to_note(p, middle_c)) if pattern.is_drums
                 else midi_to_note(p, middle_c) for p in pitches]
        rows.append({
            "name": row.name, "pitches": pitches, "notes": label,
            "step": f"1/{round(4 * LOGIC_PPQ / row.ticks, 2):g}", "steps": row.end - row.start,
            "grid": "".join(cells), "direction": row.direction,
            "swing": row.swing, "hits": sum(s.enabled for s in row.steps[row.start:row.end]),
        })
    return {
        "name": pattern.name, "category": pattern.category, "path": pattern.path,
        "drums": pattern.is_drums, "loop_beats": round(pattern.loop_beats, 4),
        "swing": pattern.swing, "scale": pattern.scale_name, "scale_root": pattern.scale_root,
        "legato": pattern.legato, "rows": rows, "unsupported": list(pattern.unsupported),
    }
