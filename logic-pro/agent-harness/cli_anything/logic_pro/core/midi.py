"""Deterministic Standard MIDI File generation and inspection (mido).

Sequence grammar (tokens separated by spaces or commas)::

    TOKEN    := HEAD [":" BEATS [":" VELOCITY]]
    HEAD     := "r" | "rest" | PITCH ("+" PITCH)* | "@" CHORD | "@" ROMAN
    PITCH    := note name like C4, F#3, Bb2  |  MIDI number 0-127
    CHORD    := root + quality, e.g. @C, @Am, @G7, @Fmaj7, @Bdim, @Dsus4
    ROMAN    := Roman numeral in the sequence's key, e.g. @i @VI @ii7 @V7 @bVII (needs a key)

Examples: ``"C4:1 E4:1 G4:2"``, ``"C4+E4+G4:4"``, ``"@Am:2 @F:2 @C:2 @G:2"``.

Drum sequences (``drums=True``) also accept General MIDI drum names, written to
MIDI channel 10: ``"kick+hat:0.5 hat:0.5 snare+hat:0.5 hat:0.5"``. Names are in
``DRUM_NAMES``; plain note names/numbers still work for any other GM drum.

Pitch names use scientific pitch notation by default (C4 = MIDI 60). Logic Pro
displays MIDI 60 as "C3"; pass ``middle_c="C3"`` to use Logic's naming.
"""

from __future__ import annotations

import math
import os
import re
import tempfile
from dataclasses import dataclass

import mido

PPQ = 480
DRUM_CHANNEL = 9
_NOTE_RE = re.compile(r"^([A-Ga-g])([#b]?)(-?\d+)$")
_CHORD_RE = re.compile(r"^([A-Ga-g])([#b]?)(.*)$")
_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
CHORD_QUALITIES = {
    "": (0, 4, 7), "maj": (0, 4, 7), "M": (0, 4, 7),
    "m": (0, 3, 7), "min": (0, 3, 7),
    "dim": (0, 3, 6), "aug": (0, 4, 8),
    "sus2": (0, 2, 7), "sus4": (0, 5, 7),
    "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "M7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10), "min7": (0, 3, 7, 10),
    "dim7": (0, 3, 6, 9), "m7b5": (0, 3, 6, 10),
    "6": (0, 4, 7, 9), "m6": (0, 3, 7, 9), "add9": (0, 4, 7, 14), "madd9": (0, 3, 7, 14),
    # E1 colours: 9ths and the suspended dominant
    "9": (0, 4, 7, 10, 14), "maj9": (0, 4, 7, 11, 14), "m9": (0, 3, 7, 10, 14),
    "7sus4": (0, 5, 7, 10),
    # H1 colours: 11ths (the dominant 11 leaves out the 3rd it would clash with), 13ths and
    # the lydian major 7th
    "11": (0, 7, 10, 14, 17), "m11": (0, 3, 7, 10, 14, 17), "13": (0, 4, 7, 10, 14, 21),
    "m13": (0, 3, 7, 10, 14, 21), "maj7#11": (0, 4, 7, 11, 18),
}


# General MIDI percussion key map (channel 10).
DRUM_NAMES = {
    "kick": 36, "kick2": 35, "rim": 37, "snare": 38, "clap": 39, "snare2": 40,
    "hat": 42, "chh": 42, "pedalhat": 44, "ohat": 46, "ohh": 46,
    "tom_lo": 45, "tom_mid": 47, "tom_hi": 50, "floortom": 41,
    "crash": 49, "crash2": 57, "ride": 51, "ridebell": 53, "splash": 55, "china": 52,
    "tamb": 54, "cowbell": 56, "shaker": 70, "clave": 75,
}


# GM2 drum-kit programs (program change on channel 10) and what Logic Pro 11.2.2
# loads on MIDI import, measured by bouncing isolated hats/snare per kit (share of
# energy above 5 kHz for 8th-note hats):
#   0 standard -> SoCal         full kit   (hats 87 % >5 kHz)
#   8 room     -> Retro Rock    full kit   (hats 80 %)
#  16 power    -> "Kick 1 - Tough Kit"          KICK ONLY: every note plays the kick
#  24/25 808   -> "Sub Kick 1 - Drum Synth Kit" KICK ONLY: chromatic sub kick
#  26/32       -> Roots         hats do not sound like hats (0.1 % >5 kHz)
#  40 brush    -> Orchestral Kit (not measured)
# Use standard/room for snare and hats. The 808 sub kick is ~17 dB hotter than the
# SoCal snare, so layering it buries snare/hats.
FULL_KITS = (0, 8)
DRUM_KITS = {
    "standard": 0, "room": 8, "power": 16, "electronic": 24, "808": 25, "tr808": 25,
    "dance": 26, "jazz": 32, "brush": 40, "orchestra": 48,
}


def drum_kit_program(kit: str | int | None) -> int | None:
    if kit is None:
        return None
    key = str(kit).strip().lower()
    if key in DRUM_KITS:
        return DRUM_KITS[key]
    if key.isdigit() and 0 <= int(key) <= 127:
        return int(key)
    raise ValueError(f"Unknown drum kit {kit!r}; use a GM program 0-127 or one of {sorted(DRUM_KITS)}")


@dataclass(frozen=True)
class Note:
    """One placed note; times in quarter-note beats (patterns, groove, track writer)."""
    start: float
    length: float
    pitch: int
    velocity: int


@dataclass(frozen=True)
class Control:
    """One controller change; time in quarter-note beats (D6: CC11 expression, CC74 brightness)."""
    start: float
    control: int
    value: int


@dataclass(frozen=True)
class Bend:
    """One pitch-wheel value (-8192..8191, 0 = no bend); time in quarter-note beats (H4: 808
    glides). How many semitones the full wheel moves depends on the patch (song.BEND_RANGE)."""
    start: float
    value: int


@dataclass(frozen=True)
class NoteEvent:
    pitches: tuple[int, ...]  # empty tuple = rest
    beats: float
    velocity: int


def _octave_offset(middle_c: str) -> int:
    if middle_c not in ("C4", "C3"):
        raise ValueError("middle_c must be 'C4' (scientific) or 'C3' (Logic Pro display)")
    return 1 if middle_c == "C4" else 2


def note_to_midi(name: str, middle_c: str = "C4") -> int:
    """'C4' -> 60 (or 'C3' -> 60 with middle_c='C3'); plain numbers pass through."""
    text = name.strip()
    if text.isdigit():
        value = int(text)
    else:
        m = _NOTE_RE.match(text)
        if not m:
            raise ValueError(f"Invalid note {name!r}; use e.g. C4, F#3, Bb2 or 0-127")
        letter, accidental, octave = m.groups()
        value = (int(octave) + _octave_offset(middle_c)) * 12 + _SEMITONE[letter.upper()]
        value += {"#": 1, "b": -1, "": 0}[accidental]
    if not 0 <= value <= 127:
        raise ValueError(f"Note {name!r} -> {value} is outside MIDI range 0-127")
    return value


def midi_to_note(value: int, middle_c: str = "C4") -> str:
    """60 -> 'C4' (or 'C3' with middle_c='C3')."""
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    return f"{names[value % 12]}{value // 12 - _octave_offset(middle_c)}"


def split_slash(symbol: str) -> tuple[str, str | None]:
    """'E/G#' -> ('E', 'G#'); 'Am7' -> ('Am7', None)."""
    chord, _, bass = symbol.strip().partition("/")
    return chord, (bass or None)


def slash_bass_pc(symbol: str) -> int | None:
    """The pitch class of a slash chord's bass note ('E/G#' -> 8), else None."""
    bass = split_slash(symbol)[1]
    if bass is None:
        return None
    m = _CHORD_RE.match(bass)
    if not m or m.group(3) or m.group(1).upper() not in _SEMITONE:
        raise ValueError(f"Invalid slash bass {bass!r} in {symbol!r}; e.g. E/G# or Am7/G")
    return (_SEMITONE[m.group(1).upper()] + {"#": 1, "b": -1, "": 0}[m.group(2)]) % 12


def chord_to_midi(symbol: str, octave: int = 4, middle_c: str = "C4") -> tuple[int, ...]:
    """The chord's pitches from its root at ``octave``; a slash chord ('E/G#') adds its bass
    note just under the root."""
    chord, _ = split_slash(symbol)
    m = _CHORD_RE.match(chord)
    if not m or m.group(3) not in CHORD_QUALITIES:
        raise ValueError(
            f"Invalid chord {symbol!r}; qualities: {sorted(q for q in CHORD_QUALITIES if q)}")
    root = note_to_midi(f"{m.group(1)}{m.group(2)}{octave}", middle_c)
    pitches = tuple(root + i for i in CHORD_QUALITIES[m.group(3)])
    bass = slash_bass_pc(symbol)
    if bass is not None:
        pitches = (root - 1 - (root - 1 - bass) % 12,) + pitches
    if pitches[-1] > 127 or pitches[0] < 0:
        raise ValueError(f"Chord {symbol!r} at octave {octave} exceeds MIDI range")
    return pitches


def _drum_or_note(name: str, middle_c: str) -> int:
    key = name.strip().lower()
    if key in DRUM_NAMES:
        return DRUM_NAMES[key]
    try:
        return note_to_midi(name, middle_c)
    except ValueError as exc:
        raise ValueError(f"Unknown drum {name!r}; use one of {sorted(DRUM_NAMES)} "
                         "or a note name/number") from exc


def parse_sequence(spec: str, default_beats: float = 1.0, default_velocity: int = 96,
                   chord_octave: int = 4, middle_c: str = "C4",
                   drums: bool = False, key: str | None = None) -> list[NoteEvent]:
    from cli_anything.logic_pro.core import theory

    events: list[NoteEvent] = []
    for token in re.split(r"[\s,]+", spec.strip()):
        if not token:
            continue
        parts = token.split(":")
        if len(parts) > 3:
            raise ValueError(f"Bad token {token!r}: expected HEAD[:BEATS[:VELOCITY]]")
        head = parts[0]
        try:
            beats = float(parts[1]) if len(parts) > 1 and parts[1] else default_beats
            velocity = int(parts[2]) if len(parts) > 2 and parts[2] else default_velocity
        except ValueError as exc:
            raise ValueError(f"Bad duration/velocity in {token!r}") from exc
        if beats <= 0:
            raise ValueError(f"Duration must be > 0 in {token!r}")
        if not 1 <= velocity <= 127:
            raise ValueError(f"Velocity must be 1-127 in {token!r}")
        if head.lower() in ("r", "rest"):
            pitches: tuple[int, ...] = ()
        elif head.startswith("@") and not drums:
            symbol = head[1:]
            if theory.is_roman(symbol):
                if not key:
                    raise ValueError(f"Roman numeral {head!r} needs a key (--key 'G minor')")
                symbol = theory.roman_to_chord(symbol, key)
            pitches = chord_to_midi(symbol, chord_octave, middle_c)
        elif drums:
            pitches = tuple(_drum_or_note(p, middle_c) for p in head.split("+"))
        else:
            pitches = tuple(note_to_midi(p, middle_c) for p in head.split("+"))
        events.append(NoteEvent(pitches, beats, velocity))
    if not events:
        raise ValueError("Sequence is empty")
    return events


def _parse_time_signature(ts: str) -> tuple[int, int]:
    try:
        num, den = (int(x) for x in ts.split("/"))
    except ValueError as exc:
        raise ValueError(f"Time signature must look like 4/4, got {ts!r}") from exc
    if num < 1 or den not in (1, 2, 4, 8, 16, 32):
        raise ValueError(f"Invalid time signature {ts!r}")
    return num, den


def sequence_notes(seq: list[NoteEvent]) -> list[Note]:
    """Lay a sequence end to end from beat 0 (rests advance time)."""
    notes, pos = [], 0.0
    for ev in seq:
        notes.extend(Note(pos, ev.beats, p, ev.velocity) for p in ev.pitches)
        pos += ev.beats
    return notes


PITCH_WHEEL = 128   # sorts with the controllers (after any CC number), before the note_on


def _note_track(notes: list[Note], channel: int, name: str, program: int | None,
                end_beats: float | None = None,
                controls: list[Control | Bend] | None = None) -> mido.MidiTrack:
    track = mido.MidiTrack()
    track.append(mido.MetaMessage("track_name", name=name, time=0))
    if program is not None:
        track.append(mido.Message("program_change", channel=channel, program=program, time=0))
    # absolute-tick events; at equal ticks note_off (0) sorts first, then controllers (1), so a
    # note starts with its controller values, then note_on (2)
    abs_events: list[tuple[int, int, int, int]] = []
    for n in notes:
        start = round(n.start * PPQ)
        end = max(start + 1, round((n.start + n.length) * PPQ))
        abs_events.append((start, 2, n.pitch, n.velocity))
        abs_events.append((end, 0, n.pitch, 0))
    for c in controls or []:
        if isinstance(c, Bend):
            if not -8192 <= c.value <= 8191:
                raise ValueError(f"pitch bend value {c.value} must be -8192..8191")
            abs_events.append((round(c.start * PPQ), 1, PITCH_WHEEL, c.value))
            continue
        if not (0 <= c.control <= 127 and 0 <= c.value <= 127):
            raise ValueError(f"controller {c.control} value {c.value} must be 0-127")
        abs_events.append((round(c.start * PPQ), 1, c.control, c.value))
    abs_events.sort()
    last = 0
    for tick, kind, number, value in abs_events:
        if kind == 1 and number == PITCH_WHEEL:
            msg = mido.Message("pitchwheel", channel=channel, pitch=value, time=tick - last)
        elif kind == 1:
            msg = mido.Message("control_change", channel=channel, control=number, value=value,
                               time=tick - last)
        else:
            msg = mido.Message("note_on" if kind == 2 else "note_off", channel=channel,
                               note=number, velocity=value, time=tick - last)
        track.append(msg)
        last = tick
    end_tick = max(last, round((end_beats or 0) * PPQ))
    track.append(mido.MetaMessage("end_of_track", time=end_tick - last))
    return track


# Every melodic track gets an explicit program. Without one, Logic picks a default per MIDI
# channel (ch 1 Studio Grand, ch 2 "Epic Cloud Formation", an Alchemy patch). On Logic 12.4 with
# this library, 10 of that patch's samples are missing from "Logic Pro Library.bundle", and
# Logic searches the whole library for each one on its main thread: 3-6 minutes during which
# Logic answers neither AppleEvents nor Accessibility (LOGIC.md hazard 13).
DEFAULT_MELODIC_PROGRAM = 0  # GM Acoustic Grand Piano -> Studio Grand


def build_midi(sequences: list[list[Note]], tempo_bpm: float = 120.0,
               time_signature: str = "4/4", title: str = "cli-anything",
               program: int | None = None, track_names: list[str] | None = None,
               drums: list[list[Note]] | None = None,
               drum_names: list[str] | None = None,
               track_programs: list[int | None] | None = None,
               drum_kits: list[int | None] | None = None,
               key: str | None = None, end_beats: float | None = None,
               markers: list[tuple[float, str]] | None = None,
               controls: list[list[Control | Bend]] | None = None) -> mido.MidiFile:
    """Build a type-1 SMF: track 0 = conductor (tempo/meter), one track per
    sequence on channels 1-9/11-16, plus drum tracks on channel 10 (each one's
    program change, if any, selects its GM2 drum kit; Logic gives every MIDI track
    its own instrument, so several kits can be layered). ``track_programs``
    overrides ``program`` per sequence; a melodic track with neither gets
    ``DEFAULT_MELODIC_PROGRAM``. ``markers`` (beat, text) become marker meta events on the
    conductor track; Logic 12.4 imports them as arrangement markers and exports them again.
    ``controls`` (per sequence) are controller changes on that sequence's channel."""
    if not 20 <= tempo_bpm <= 999:
        raise ValueError("tempo_bpm must be between 20 and 999")
    for prog in [program, *(drum_kits or []), *(track_programs or [])]:
        if prog is not None and not 0 <= prog <= 127:
            raise ValueError("programs must be 0-127")
    num, den = _parse_time_signature(time_signature)
    mf = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    conductor = mido.MidiTrack()
    conductor.append(mido.MetaMessage("track_name", name=title, time=0))
    conductor.append(mido.MetaMessage("time_signature", numerator=num, denominator=den, time=0))
    conductor.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(tempo_bpm), time=0))
    if key:  # Logic 11.2.2 takes the project key from this (measured: 'Gm' -> "G minor")
        conductor.append(mido.MetaMessage("key_signature", key=smf_key(key), time=0))
    tick = 0
    for beat, text in sorted(markers or []):
        at = round(beat * PPQ)
        conductor.append(mido.MetaMessage("marker", text=text, time=at - tick))
        tick = at
    conductor.append(mido.MetaMessage("end_of_track", time=0))
    mf.tracks.append(conductor)

    channels = [c for c in range(16) if c != DRUM_CHANNEL]
    for idx, seq in enumerate(sequences):
        if idx >= len(channels):
            raise ValueError("At most 15 melodic tracks are supported")
        name = (track_names[idx] if track_names and idx < len(track_names) else f"Track {idx + 1}")
        prog = (track_programs[idx] if track_programs and idx < len(track_programs)
                and track_programs[idx] is not None else program)
        if prog is None:
            prog = DEFAULT_MELODIC_PROGRAM
        mf.tracks.append(_note_track(seq, channels[idx], name, prog, end_beats,
                                     controls[idx] if controls and idx < len(controls) else None))
    for idx, seq in enumerate(drums or []):
        name = (drum_names[idx] if drum_names and idx < len(drum_names)
                else ("Drums" if idx == 0 else f"Drums {idx + 1}"))
        kit = drum_kits[idx] if drum_kits and idx < len(drum_kits) else None
        mf.tracks.append(_note_track(seq, DRUM_CHANNEL, name, kit, end_beats))
    return mf


# Key-signature spellings an SMF can carry (mido names), by pitch class.
_SMF_MAJOR = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
_SMF_MINOR = ["Cm", "C#m", "Dm", "Ebm", "Em", "Fm", "F#m", "Gm", "G#m", "Am", "Bbm", "Bm"]


def smf_key(key: str) -> str:
    """'G minor' / 'Gm' / 'F# major' / 'Bb' -> mido key name ('Gm', 'F#', 'Bb')."""
    from cli_anything.logic_pro.core.catalog import parse_key

    pc, scale = parse_key(key)
    return (_SMF_MINOR if scale == "minor" else _SMF_MAJOR)[pc]


def write_seed_midi(output: str, tempo_bpm: float, time_signature: str, name: str) -> str:
    """Write the SMF used to seed ``project new``.

    Conductor track carries tempo + meter; one track holds a single GM program
    change. Logic ignores tracks without channel events (and then drops the
    tempo map too), so the program change is what makes the import happen.
    """
    mf = build_midi([], tempo_bpm, time_signature, title=name)
    track = mido.MidiTrack()
    track.append(mido.MetaMessage("track_name", name=name, time=0))
    track.append(mido.Message("program_change", channel=0, program=0, time=0))
    track.append(mido.MetaMessage("end_of_track", time=0))
    mf.tracks.append(track)
    _atomic_save(mf, output)
    return output


def _atomic_save(mf: mido.MidiFile, output: str, overwrite: bool = True) -> None:
    """Write via a private temp file in the same folder (X1 C3). Without ``overwrite`` the
    publication itself refuses an existing file (a hard link fails if the name is taken)."""
    directory = os.path.dirname(os.path.abspath(output))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=".mid", dir=directory)
    os.close(fd)
    try:
        mf.save(tmp)
        if overwrite:
            os.replace(tmp, output)
        else:
            os.link(tmp, output)        # FileExistsError if another writer got there first
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def create_midi(output: str, sequences: list[str], tempo_bpm: float = 120.0,
                time_signature: str = "4/4", program: int | None = None,
                title: str | None = None, track_names: list[str] | None = None,
                default_beats: float = 1.0, velocity: int = 96, chord_octave: int = 4,
                middle_c: str = "C4", overwrite: bool = False,
                drums: str | list[str] | None = None, track_programs: list[int] | None = None,
                drum_kit: str | int | list | None = None,
                drum_names: list[str] | None = None, key: str | None = None,
                patterns: list[str] | None = None, bars: float | None = None,
                swing: float | None = None, humanize_ms: float = 0.0,
                humanize_velocity: int = 0, ghost_notes: float = 0.0, seed: int = 0,
                probability: str = "seeded") -> dict:
    """Write a type-1 SMF from --notes/--drums sequences and Step Sequencer patterns.

    Patterns become one track each (drum patterns on channel 10, after --drums tracks;
    melodic ones after --notes tracks, moved to ``key`` when given). Groove applies in
    order: ghost notes (drum tracks), swing (sequences on the 1/16 grid; patterns on
    their step grid), humanize. Everything is reproducible for a ``seed``.
    """
    from cli_anything.logic_pro.core import patterns as pat_mod

    output = os.path.abspath(os.path.expanduser(output))
    if not output.lower().endswith((".mid", ".midi")):
        raise ValueError("Output must end in .mid or .midi")
    if os.path.exists(output) and not overwrite:
        raise FileExistsError(f"{output} exists; pass --overwrite to replace it")
    drum_specs = [drums] if isinstance(drums, str) else list(drums or [])
    if not sequences and not drum_specs and not patterns:
        raise ValueError("Give at least one --notes sequence, --drums or --pattern")
    if bars is not None and bars <= 0:
        raise ValueError("bars must be > 0")
    num, den = _parse_time_signature(time_signature)
    beats_per_bar = num * 4 / den

    parsed = [parse_sequence(s, default_beats, velocity, chord_octave, middle_c, key=key)
              for s in sequences]
    parsed_drums = [parse_sequence(d, default_beats, velocity, middle_c=middle_c, drums=True)
                    for d in drum_specs]
    seq_end = max([sum(e.beats for e in seq) for seq in parsed + parsed_drums], default=0.0)
    melodic = [sequence_notes(seq) for seq in parsed]
    drum_tracks = [sequence_notes(seq) for seq in parsed_drums]
    if ghost_notes:
        drum_tracks = [pat_mod.ghost_notes(t, ghost_notes, seed) for t in drum_tracks]
    if swing is not None:
        melodic = [pat_mod.apply_swing(t, swing) for t in melodic]
        drum_tracks = [pat_mod.apply_swing(t, swing) for t in drum_tracks]

    pattern_infos, mel_names, drum_pat_names = [], [], []
    for item in patterns or []:
        pattern = pat_mod.resolve_pattern(item)
        length = (bars * beats_per_bar if bars is not None
                  else math.ceil(pattern.loop_beats / beats_per_bar - 1e-9) * beats_per_bar)
        notes, info = pat_mod.render_pattern(pattern, length, swing, seed, probability, key)
        if pattern.is_drums:
            if ghost_notes:
                before = len(notes)
                notes = pat_mod.ghost_notes(notes, ghost_notes, seed,
                                            swing if swing is not None else (pattern.swing or 50.0))
                info["ghost_notes"] = len(notes) - before
            drum_tracks.append(notes)
            drum_pat_names.append(pattern.name)
        else:
            melodic.append(notes)
            mel_names.append(pattern.name)
        pattern_infos.append(info)
        seq_end = max(seq_end, length)

    if humanize_ms or humanize_velocity:
        jitter = humanize_ms / 1000.0 * tempo_bpm / 60.0
        melodic = [pat_mod.humanize(t, jitter, humanize_velocity, seed + i)
                   for i, t in enumerate(melodic)]
        drum_tracks = [pat_mod.humanize(t, jitter, humanize_velocity, seed + 100 + i)
                       for i, t in enumerate(drum_tracks)]

    # given names first; then defaults for sequences and the pattern name for patterns
    names = [(track_names[i] if track_names and i < len(track_names)
              else f"Track {i + 1}" if i < len(sequences) else mel_names[i - len(sequences)])
             for i in range(len(melodic))]
    dnames = [(drum_names[i] if drum_names and i < len(drum_names)
               else ("Drums" if i == 0 else f"Drums {i + 1}") if i < len(drum_specs)
               else drum_pat_names[i - len(drum_specs)])
              for i in range(len(drum_tracks))]
    kits = (list(drum_kit) if isinstance(drum_kit, (list, tuple))
            else [drum_kit] * max(1, len(drum_tracks)))
    mf = build_midi(melodic, tempo_bpm, time_signature,
                    title or os.path.splitext(os.path.basename(output))[0], program, names,
                    drums=drum_tracks, drum_names=dnames, track_programs=track_programs,
                    drum_kits=[drum_kit_program(k) for k in kits], key=key, end_beats=seq_end)
    _atomic_save(mf, output)
    result = inspect_midi(output)
    if pattern_infos:
        result["patterns"] = pattern_infos
    groove = {k: v for k, v in (("swing", swing), ("humanize_ms", humanize_ms),
                                ("humanize_velocity", humanize_velocity),
                                ("ghost_notes", ghost_notes)) if v}
    if groove:
        result["groove"] = {**groove, "seed": seed}
    return result


def measure_swing(starts: list[float], grid: float = 0.25) -> float | None:
    """Swing percent from note starts in beats: the median position of off-beat events
    inside their ``2 * grid`` pair (50 = straight, 66.7 = triplet). Events between 40 %
    and 85 % of a pair count as off-beats. None when there are none."""
    pair = 2 * grid
    offbeats = sorted(100 * (s % pair) / pair for s in starts if 0.40 <= (s % pair) / pair <= 0.85)
    if not offbeats:
        return None
    mid = len(offbeats) // 2
    value = offbeats[mid] if len(offbeats) % 2 else (offbeats[mid - 1] + offbeats[mid]) / 2
    return round(value, 2)


def inspect_midi(path: str) -> dict:
    path = os.path.abspath(os.path.expanduser(path))
    with open(path, "rb") as f:
        header = f.read(4)
    if header != b"MThd":
        raise ValueError(f"{path} is not a Standard MIDI File (header {header!r})")
    mf = mido.MidiFile(path)
    tempo_bpm = None
    time_sig = None
    key = None
    tracks = []
    markers = []
    note_count = 0
    for i, track in enumerate(mf.tracks):
        name = None
        notes = 0
        channels: set[int] = set()
        pitches: list[int] = []
        starts: list[float] = []
        tick = 0
        for msg in track:
            tick += msg.time
            if msg.type == "track_name" and name is None:
                name = msg.name
            elif msg.type == "key_signature" and key is None:
                key = msg.key
            elif msg.type == "set_tempo" and tempo_bpm is None:
                tempo_bpm = round(mido.tempo2bpm(msg.tempo), 3)
            elif msg.type == "time_signature" and time_sig is None:
                time_sig = f"{msg.numerator}/{msg.denominator}"
            elif msg.type == "marker":
                markers.append({"beat": round(tick / mf.ticks_per_beat, 4), "text": msg.text})
            elif msg.type == "note_on" and msg.velocity > 0:
                notes += 1
                channels.add(msg.channel)
                pitches.append(msg.note)
                starts.append(tick / mf.ticks_per_beat)
        note_count += notes
        tracks.append({
            "index": i, "name": name, "notes": notes, "channels": sorted(channels),
            "pitch_range": [min(pitches), max(pitches)] if pitches else None,
            # median position of off-beat 1/16 notes inside their 1/8 pair (50 = straight)
            "swing_16th": measure_swing(starts),
        })
    return {
        "path": path,
        "format": "smf",
        "type": mf.type,
        "ticks_per_beat": mf.ticks_per_beat,
        "tempo_bpm": tempo_bpm if tempo_bpm is not None else 120.0,
        "time_signature": time_sig or "4/4",
        "key": key,
        "track_count": len(mf.tracks),
        "note_count": note_count,
        "markers": sorted(markers, key=lambda m: m["beat"]),
        "duration_seconds": round(mf.length, 3),
        "file_size": os.path.getsize(path),
        "tracks": tracks,
    }


# ── Logic Pro integration ──────────────────────────────────────────────

EXPORT_MENU_ITEMS = {
    "all": "All MIDI Tracks as MIDI File…",
    "selection": "Selection as MIDI File…",
}


def import_midi(session, path: str, new_project: bool = False, import_tempo: bool = False,
                timeout: float = 120.0) -> dict:
    """Bring a .mid into Logic.

    ``new_project=True`` (or no document open) uses AppleScript ``open``: Logic
    builds a new project from the file (Automation permission only). Otherwise
    File > Import > MIDI File… adds it to the current project (Accessibility);
    Logic then asks whether to import the file's tempo, answered by ``import_tempo``.
    """
    from cli_anything.logic_pro.core import project as project_mod
    from cli_anything.logic_pro.utils import macos_bridge as bridge

    info = inspect_midi(path)
    if new_project or project_mod.find_document(None) is None:
        opened = project_mod.open_project(session, info["path"], timeout=timeout)
        return {"action": "import", "mode": "new-project", "midi": info, "document": opened["document"]}
    project_mod._require_document(session)
    heads = bridge.logic_track_headers()
    before = len(heads)
    bridge.trigger_menu("File", "Import", "MIDI File…")
    bridge.fill_file_panel(info["path"], button="Import")  # Logic's MIDI panel: "Import"
    # a track without a program change gets Logic's channel default, which can block Logic
    # for minutes on 12.4 (hazard 13): wait that out instead of timing out on the alert check
    busy_seconds = bridge.wait_logic_responsive()
    answered = bridge.answer_alert(["Import Tempo"] if import_tempo else ["No"], timeout=8)
    after = bridge.wait_until(
        lambda: (lambda n: n if n > before else None)(len(bridge.logic_track_headers())),
        timeout, what="the imported MIDI tracks to appear in Logic")
    from cli_anything.logic_pro.core.tracks import _new_track_index
    now = bridge.logic_track_headers()
    position = _new_track_index(heads, now)
    changes = {"dirty": True}
    if import_tempo and answered == "Import Tempo":
        changes["tempo_bpm"] = info["tempo_bpm"]
    session.update(f"midi import {os.path.basename(info['path'])}", **changes)
    return {"action": "import", "mode": "into-current-project", "midi": info,
            "tempo_alert": answered, "tracks_before": before, "tracks_after": after,
            # the first imported track: Logic's number, and its position among the headers
            "new_track": now[position - 1]["index"], "new_track_position": position,
            "logic_busy_seconds": busy_seconds}


def export_midi(session, output: str, scope: str = "all", timeout: float = 120.0) -> dict:
    """File > Export > (All MIDI Tracks | Selection) as MIDI File…, then verify the SMF."""
    import time

    from cli_anything.logic_pro.core import project as project_mod
    from cli_anything.logic_pro.utils import macos_bridge as bridge

    if scope not in EXPORT_MENU_ITEMS:
        raise ValueError(f"scope must be one of {sorted(EXPORT_MENU_ITEMS)}")
    out = os.path.abspath(os.path.expanduser(output))
    if not out.lower().endswith((".mid", ".midi")):
        raise ValueError("Output must end in .mid or .midi")
    if os.path.exists(out):
        raise FileExistsError(f"{out} exists; choose another path")
    directory, filename = os.path.split(out)
    stem = os.path.splitext(filename)[0]
    os.makedirs(directory, exist_ok=True)
    project_mod._require_document(session)
    started = time.time()
    how = project_mod.trigger_menu_recovering(session, "File", "Export", EXPORT_MENU_ITEMS[scope])
    bridge.fill_file_panel(directory, filename=stem)
    written = bridge.wait_for_new_file(directory, stem, ("mid", "midi"), started, timeout)
    out_ = {"action": "export", "scope": scope, "midi": inspect_midi(written)}
    if how != "menu":
        out_["warnings"] = [f"File > Export read disabled (LOGIC.md hazard 16): {how}."]
    return out_


def place_midi(session, path: str, bar: int, track: int | None = None, timeout: float = 120.0) -> dict:
    """Import ``path`` into the current project with its region starting at ``bar`` (2.2).

    Logic's MIDI import always adds new track(s) at the playhead. With ``track`` the new region
    is moved onto that existing track: *Edit > Cut* (the imported region is selected), select the
    track, *Edit > Paste* at the playhead. The emptied import track stays (12.4 ignores *Track >
    Delete Track* pressed over AX and ⌘⌫ for it; reported in ``warnings``). Every step is
    confirmed by the region readback (``project regions``)."""
    import time

    from cli_anything.logic_pro.core import audio as audio_mod
    from cli_anything.logic_pro.utils import macos_bridge as bridge

    if bar < 1:
        raise ValueError("bar must be >= 1")
    audio_mod.goto_bar(session, bar)
    before = bridge.logic_regions()
    target_pos = None
    if track is not None:
        # ``track`` is Logic's number; remember its position, since the import inserts a track
        # and every track below the insertion is renumbered
        heads = bridge.logic_track_headers()
        target_pos = heads.index(bridge.track_header(heads, track)) + 1
    imported = import_midi(session, path, timeout=timeout)
    new_track = imported["new_track"]
    region = audio_mod.wait_new_region(before, new_track)
    warnings = []
    if region is None:
        raise RuntimeError("The imported region could not be read back from Logic's Tracks area.")
    if region.get("start_bar") != bar:
        warnings.append(f"Logic placed the region at {region['start']}, not bar {bar}.")
    result = {"action": "place", "midi": imported["midi"], "bar": bar, "track": new_track,
              "region": region, "import_track": new_track}
    if track is None:
        result["warnings"] = warnings
        return result
    if imported["new_track_position"] <= target_pos:
        target_pos += 1
    target = bridge.logic_track_headers()[target_pos - 1]
    if target["index"] != track:
        warnings.append(f"Track {track} is now track {target['index']}: the import inserted a "
                        "track above it.")
    track = target["index"]
    # Key focus can sit elsewhere (the Library's search field after `sounds load`), and then
    # Edit > Cut is disabled (Concrete Proof, 2026-12-10). Clicking the import track's header
    # gives the Tracks area focus and selects its regions, which here is only the new one.
    bridge.click_track_header(bridge.track_header(bridge.logic_track_headers(), new_track))
    time.sleep(0.4)
    region = next((r for r in _lane(bridge.logic_regions(), new_track)["regions"]
                   if r["name"] == region["name"] and r["start"] == region["start"]), region)
    if not region.get("selected"):
        raise RuntimeError("The imported region is not selected; not moving it (nothing was cut).")
    clash = _overlapping(session, _lane(bridge.logic_regions(), track)["regions"], region)
    if clash:
        raise RuntimeError(
            f"Track {track} already has {clash['name']!r} ({clash['start']} to {clash['end']}) where the "
            f"new region would go; Logic would split it (drag mode No Overlap). Choose another bar or "
            f"track. The new region stays on track {new_track}.")
    bridge.trigger_menu("Edit", "Cut")
    time.sleep(0.8)
    if _lane(bridge.logic_regions(), new_track)["regions"]:
        raise RuntimeError("Edit > Cut did not remove the imported region; it stays on the new track.")
    bridge.click_track_header(target)
    time.sleep(0.6)
    audio_mod.goto_bar(session, bar)
    bridge.trigger_menu("Edit", "Paste")
    time.sleep(0.8)
    if SPLIT_DIALOG in bridge.run_applescript(
            f'tell application "System Events" to tell {bridge.LOGIC_PROCESS} to get name of windows'):
        bridge.run_applescript(f'tell application "System Events" to tell {bridge.LOGIC_PROCESS} to '
                               f'click button "Cancel" of window "{SPLIT_DIALOG}"')
        raise RuntimeError(f"Logic asked '{SPLIT_DIALOG}' (the paste would split a region on track "
                           f"{track}); cancelled. Check track {track} in Logic.")
    moved = bridge.wait_until(
        lambda: next((r for r in _lane(bridge.logic_regions(), track)["regions"]
                      if r.get("start_bar") == bar and r["name"] == region["name"]), None),
        10, what=f"the region to appear on track {track} at bar {bar}")
    warnings.append(f"Track {new_track} (created by the import) is now empty; Logic 12.4 ignores "
                    "Delete Track over AX, so it stays. Delete it in Logic if unwanted.")
    result.update(track=track, region=moved, warnings=warnings)
    session.update(f"midi place {os.path.basename(path)} @ {bar}", dirty=True)
    return result


SPLIT_DIALOG = "Notes Crossing Split Point"   # Logic 12.4 asks this when a paste splits a region


def _lane(lanes: list[dict], number: int) -> dict:
    """The region lane of Logic's track ``number`` (``logic_regions`` lists them in order)."""
    for lane in lanes:
        if lane["index"] == number:
            return lane
    raise LookupError(f"Track {number} has no lane in Logic's Tracks area "
                      f"(lanes: {[l['index'] for l in lanes]})")


def _overlapping(session, regions: list[dict], new: dict) -> dict | None:
    """The first region in ``regions`` whose span overlaps ``new``'s (positions from readback)."""
    from cli_anything.logic_pro.core import project as project_mod
    from cli_anything.logic_pro.utils.macos_bridge import parse_position_words

    meter = session.state.get("time_signature") if hasattr(session, "state") else None
    meter = meter or "4/4"

    def span(r):
        if not (r.get("start") and r.get("end")):
            return None
        return (project_mod.position_beats(parse_position_words(r["start"]), meter),
                project_mod.position_beats(parse_position_words(r["end"]), meter))
    new_span = span(new)
    if new_span is None:
        return None
    for r in regions:
        s = span(r)
        if s and s[0] < new_span[1] - 1e-6 and s[1] > new_span[0] + 1e-6:
            return r
    return None
