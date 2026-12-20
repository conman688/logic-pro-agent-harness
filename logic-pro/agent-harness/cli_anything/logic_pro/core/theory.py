"""Keys, Roman-numeral chords and a chord-progression bank per genre (Phase C4).

Roman numerals are read against a key's own scale (natural minor for minor keys),
so in G minor ``VI`` is Eb major and ``V`` is D major (the harmonic-minor dominant).
Case gives the triad (``IV`` major, ``iv`` minor); suffixes add colour::

    I  ii  iii  IV  V  vi  vii°     bVII  #iv°   V7  ii7  Imaj7  iiø7  vii°7  Isus4  III+
    Imaj9  ii9 (minor 9th)  V9  V7sus4  Iadd9  iadd9 (minor add 9)
    ii11 (minor 11th)  V13  Imaj7#11 (lydian)  V/3  I7/3  i7/7 (a chord tone in the bass)

``voice_lead`` voices a chord near the previous one (E1): common tones held, each voice moving
as little as it can, the top line smooth.
"""

from __future__ import annotations

import itertools
import re

from cli_anything.logic_pro.core.catalog import canonical_genre, parse_key

MAJOR_SCALE = (0, 2, 4, 5, 7, 9, 11)
MINOR_SCALE = (0, 2, 3, 5, 7, 8, 10)
_SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_FLAT_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
# keys written with flats (major tonic pitch classes; minor keys use their relative major)
_FLAT_MAJORS = {5, 10, 3, 8, 1, 6}

_ROMAN = re.compile(r"^([b#]?)(VII|VI|IV|V|III|II|I|vii|vi|iv|v|iii|ii|i)(.*)$")
_DEGREE = {"i": 0, "ii": 1, "iii": 2, "iv": 3, "v": 4, "vi": 5, "vii": 6}
# suffix -> (quality when the numeral is upper case, quality when lower case)
_SUFFIX = {
    "": ("", "m"), "7": ("7", "m7"), "maj7": ("maj7", "maj7"), "M7": ("maj7", "maj7"),
    "6": ("6", "m6"), "add9": ("add9", "madd9"), "sus2": ("sus2", "sus2"), "sus4": ("sus4", "sus4"),
    "9": ("9", "m9"), "maj9": ("maj9", "maj9"), "M9": ("maj9", "maj9"), "7sus4": ("7sus4", "7sus4"),
    "°": ("dim", "dim"), "o": ("dim", "dim"), "dim": ("dim", "dim"),
    "°7": ("dim7", "dim7"), "o7": ("dim7", "dim7"), "dim7": ("dim7", "dim7"),
    "ø": ("m7b5", "m7b5"), "ø7": ("m7b5", "m7b5"), "m7b5": ("m7b5", "m7b5"),
    "+": ("aug", "aug"), "aug": ("aug", "aug"),
    "11": ("11", "m11"), "13": ("13", "m13"), "maj7#11": ("maj7#11", "maj7#11"),
}
# a slash on a chord tone: I/3 (first inversion), V/5, V7/7 (the 7th in the bass)
_INVERSION = re.compile(r"^(.*?)(?:/([357]))?$")
# X1 C26: the degree is found by its interval, never by its place in the chord's tuple (an 11th
# leaves out its 3rd, so the tuple's third entry is the 7th); a diminished 7th is 9 semitones up
_DEGREE_INTERVALS = {"3": (3, 4), "5": (7, 6, 8), "7": (10, 11)}


def _split_roman(symbol: str):
    m = _ROMAN.match(symbol.strip())
    if not m:
        return None
    accidental, numeral, rest = m.groups()
    suffix, inversion = _INVERSION.match(rest).groups()
    return (accidental, numeral, suffix, inversion) if suffix in _SUFFIX else None


def is_roman(symbol: str) -> bool:
    return _split_roman(symbol) is not None


def key_spelling(key: str) -> tuple[int, str]:
    """'G minor' -> (7, 'minor'); a key without a mode counts as major."""
    pc, mode = parse_key(key)
    return pc, mode or "major"


def note_name(pc: int, key: str | None = None) -> str:
    flats = False
    if key:
        tonic, mode = key_spelling(key)
        major_tonic = (tonic + 3) % 12 if mode == "minor" else tonic
        flats = major_tonic in _FLAT_MAJORS
    return (_FLAT_NAMES if flats else _SHARP_NAMES)[pc % 12]


def roman_to_chord(symbol: str, key: str) -> str:
    """'VI' in 'G minor' -> 'Eb'; 'ii7' in 'C' -> 'Dm7'; 'bVII' in 'C' -> 'Bb'."""
    parts = _split_roman(symbol)
    if not parts:
        raise ValueError(f"Bad Roman numeral {symbol!r}; e.g. I ii V7 bVII vii° Imaj7 iiø7 V/3")
    accidental, numeral, suffix, inversion = parts
    tonic, mode = key_spelling(key)
    scale = MINOR_SCALE if mode == "minor" else MAJOR_SCALE
    root = (tonic + scale[_DEGREE[numeral.lower()]] + {"b": -1, "#": 1, "": 0}[accidental]) % 12
    quality = _SUFFIX[suffix][0 if numeral.isupper() else 1]
    name = (_FLAT_NAMES[root] if accidental == "b" else _SHARP_NAMES[root] if accidental == "#"
            else note_name(root, key))
    if not inversion:
        return name + quality
    from cli_anything.logic_pro.core.midi import CHORD_QUALITIES
    want = _DEGREE_INTERVALS[inversion] + ((9,) if inversion == "7" and quality == "dim7" else ())
    hit = next((iv for iv in CHORD_QUALITIES[quality] if iv < 12 and iv in want), None)
    if hit is None:
        raise ValueError(f"{symbol!r}: {name + quality} has no {inversion}th to put in the bass")
    bass = (root + hit) % 12
    # spell the bass in the chord's own direction: E/G#, G7/F, Am7/G
    flats = "b" in name[1:] or ("#" not in name and _flat_key(key))
    return f"{name}{quality}/{(_FLAT_NAMES if flats else _SHARP_NAMES)[bass]}"


def _flat_key(key: str) -> bool:
    tonic, mode = key_spelling(key)
    return ((tonic + 3) % 12 if mode == "minor" else tonic) in _FLAT_MAJORS


# Krumhansl-Kessler key profiles (probe-tone ratings), used by Krumhansl-Schmuckler key finding.
_KK_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
_KK_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)


def _corr(a, b) -> float:
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = (sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b)) ** 0.5
    return num / den if den else 0.0


def estimate_key(weights: list[float]) -> tuple[int, str, float]:
    """(tonic pitch class, 'major'|'minor', correlation) for 12 pitch-class weights
    (e.g. note durations), by Krumhansl-Schmuckler profile correlation."""
    if len(weights) != 12 or not any(weights):
        raise ValueError("need 12 pitch-class weights, not all zero")
    best = max(((_corr(weights[pc:] + weights[:pc], prof), pc, mode)
                for pc in range(12) for mode, prof in (("major", _KK_MAJOR), ("minor", _KK_MINOR))))
    return best[1], best[2], round(best[0], 3)


def progression_chords(romans: str, key: str) -> list[str]:
    return [roman_to_chord(r, key) for r in re.split(r"[\s,\-–]+", romans.strip()) if r]


# Common progressions per genre (Roman numerals in the genre's usual mode). Curated from
# widely used patterns; a starting point for C5 genre profiles, not a rulebook.
PROGRESSIONS: dict[str, list[dict]] = {
    "trap": [   # H1: no plain i VI III VII (HIPHOP_RNB.md: "sounds like stock loops")
        {"name": "two-chord", "mode": "minor", "romans": "i VI"},
        {"name": "minor plagal", "mode": "minor", "romans": "i iv VI V"},
        {"name": "phrygian", "mode": "minor", "romans": "i bII i VII"},
        {"name": "dark 9ths", "mode": "minor", "romans": "i9 VImaj7 i9 V7"},
    ],
    "boom bap": [
        {"name": "jazzy minor", "mode": "minor", "romans": "i7 iv7"},
        {"name": "soul turnaround", "mode": "minor", "romans": "i7 VImaj7 iv7 V7"},
        {"name": "ii-V-I", "mode": "major", "romans": "ii7 V7 Imaj7 vi7"},
    ],
    "hip hop": [
        {"name": "jazzy minor", "mode": "minor", "romans": "i7 iv7"},
        {"name": "soul turnaround", "mode": "minor", "romans": "i7 VImaj7 iv7 V7"},
        {"name": "minor 9ths", "mode": "minor", "romans": "i9 iv9"},
    ],
    "lofi": [
        {"name": "ii-V-I-vi", "mode": "major", "romans": "ii7 V7 Imaj7 vi7"},
        {"name": "royal road", "mode": "major", "romans": "IVmaj7 V7 iii7 vi7"},
        {"name": "minor drift", "mode": "minor", "romans": "i7 iv7 VImaj7 V7"},
    ],
    "r&b": [
        {"name": "neo-soul ii-V", "mode": "major", "romans": "ii7 V7 Imaj7 IVmaj7"},
        {"name": "royal road", "mode": "major", "romans": "IVmaj7 V7 iii7 vi7"},
        {"name": "slow jam", "mode": "major", "romans": "Imaj7 vi7 ii7 V7"},
    ],
    "house": [
        {"name": "classic minor", "mode": "minor", "romans": "i VI III VII"},
        {"name": "deep minor 7ths", "mode": "minor", "romans": "i7 iv7"},
        {"name": "piano anthem", "mode": "major", "romans": "vi IV I V"},
    ],
    "techno": [
        {"name": "one-chord", "mode": "minor", "romans": "i"},
        {"name": "minor two-step", "mode": "minor", "romans": "i VII"},
        {"name": "phrygian shift", "mode": "minor", "romans": "i bII"},
    ],
    "edm": [
        {"name": "anthem", "mode": "major", "romans": "vi IV I V"},
        {"name": "epic minor", "mode": "minor", "romans": "i VI III VII"},
    ],
    "electronic": [
        {"name": "synthpop", "mode": "major", "romans": "I V vi IV"},
        {"name": "epic minor", "mode": "minor", "romans": "i VI III VII"},
    ],
    "pop": [
        {"name": "axis", "mode": "major", "romans": "I V vi IV"},
        {"name": "axis from vi", "mode": "major", "romans": "vi IV I V"},
        {"name": "50s", "mode": "major", "romans": "I vi IV V"},
    ],
    "rock": [
        {"name": "three-chord", "mode": "major", "romans": "I IV V"},
        {"name": "mixolydian", "mode": "major", "romans": "I bVII IV I"},
        {"name": "minor rock", "mode": "minor", "romans": "i VII VI VII"},
    ],
    "funk": [
        {"name": "dominant vamp", "mode": "major", "romans": "I7 IV7"},
        {"name": "minor vamp", "mode": "minor", "romans": "i7 IV7"},
    ],
    "jazz": [
        {"name": "ii-V-I", "mode": "major", "romans": "ii7 V7 Imaj7"},
        {"name": "rhythm turnaround", "mode": "major", "romans": "Imaj7 vi7 ii7 V7"},
        {"name": "minor ii-V-i", "mode": "minor", "romans": "iiø7 V7 i7"},
    ],
    "reggaeton": [
        {"name": "dembow minor", "mode": "minor", "romans": "i VI III VII"},
        {"name": "dembow axis", "mode": "major", "romans": "vi IV I V"},
    ],
    "cinematic": [
        {"name": "epic minor", "mode": "minor", "romans": "i VI III VII"},
        {"name": "heroic", "mode": "minor", "romans": "VI VII i"},
        {"name": "lament", "mode": "minor", "romans": "i VI iv V"},
    ],
    "ambient": [
        {"name": "floating", "mode": "major", "romans": "Imaj7 IVmaj7"},
        {"name": "suspended", "mode": "major", "romans": "Isus2 vi7 IVmaj7"},
    ],
    "country": [
        {"name": "three-chord", "mode": "major", "romans": "I IV V I"},
        {"name": "country turnaround", "mode": "major", "romans": "I IV I V"},
    ],
    "songwriter": [
        {"name": "axis", "mode": "major", "romans": "I V vi IV"},
        {"name": "ballad", "mode": "major", "romans": "I iii IV V"},
    ],
    "world": [
        {"name": "andalusian", "mode": "minor", "romans": "i VII VI V"},
    ],
}


def progressions(genre: str | None = None, key: str | None = None) -> list[dict]:
    """Bank entries (optionally for one genre), with chord names when ``key`` is given.

    A key without a mode ('G') takes each progression's own mode ('G minor' / 'G major').
    """
    genres = [canonical_genre(genre)] if genre else sorted(PROGRESSIONS)
    out = []
    for g in genres:
        for entry in PROGRESSIONS.get(g, []):
            row = {"genre": g, **entry}
            if key:
                pc, mode = parse_key(key)
                k = f"{note_name(pc, f'{_SHARP_NAMES[pc]} {mode or entry['mode']}')} {mode or entry['mode']}"
                row["key"] = k
                row["chords"] = progression_chords(entry["romans"], k)
            out.append(row)
    return out


# ── voice leading (E1) ─────────────────────────────────────────────────

VOICE_RANGE = (55, 77)          # G3..F5: above the bass, below a lead
VOICE_MAX_NOTES = 4             # a 9th chord drops its 5th (the 3rd, 7th and 9th carry it)
TOP_WEIGHT = 1.5                # the top voice is the line a listener follows
MUD_BELOW = 60                  # no 2nd between adjacent voices below middle C (low-interval limit)
OPEN_SPAN = (13, 22)            # an open voicing spans more than an octave
CLOSE_SPAN = 12


def chord_tones(chord: str) -> list[int]:
    """Pitch classes of ``chord`` in chord order (root, 3rd, 5th, 7th, 9th), at most
    VOICE_MAX_NOTES: the perfect 5th goes first when there are too many."""
    from cli_anything.logic_pro.core.midi import chord_to_midi, split_slash

    notes = chord_to_midi(split_slash(chord)[0])     # a slash bass is the bass part's note
    root = notes[0]
    ivs = [p - root for p in notes]
    if len(ivs) > VOICE_MAX_NOTES and 7 in ivs:
        ivs.remove(7)
    if len(ivs) > VOICE_MAX_NOTES:                   # 11ths, 13ths: the bass has the root
        ivs.remove(0)
    return [(root + i) % 12 for i in ivs[:VOICE_MAX_NOTES]]


def voice_motion(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    """Semitones the voices move from ``a`` to ``b``: sorted pairing for equal sizes (the least
    total motion), else each note to its nearest note in the other chord, both ways, halved."""
    if len(a) == len(b):
        return sum(abs(x - y) for x, y in zip(sorted(a), sorted(b)))
    near = lambda xs, ys: sum(min(abs(x - y) for y in ys) for x in xs)
    return round((near(a, b) + near(b, a)) / 2)


SCALE_STEPS = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}   # natural minor
CLUSTER = 4   # three adjacent voices within a major 3rd (C4 D4 E4) blur the chord


def scale_pcs(key: str) -> set[int]:
    """The pitch classes of ``key``'s scale (major, or natural minor)."""
    tonic, mode = key_spelling(key)
    return {(tonic + s) % 12 for s in SCALE_STEPS[mode or "minor"]}


def _clustered(v: tuple[int, ...]) -> bool:
    return any(c - a <= CLUSTER for a, c in zip(v, v[2:]))


def _muddy(v: tuple[int, ...]) -> bool:
    return any(lo < MUD_BELOW and hi - lo <= 2 for lo, hi in zip(v, v[1:]))


def _rubs(v: tuple[int, ...]) -> bool:
    """A semitone between adjacent voices (Cmaj7 as E G B C), or a minor 9th between any two
    (Ebmaj9 as D4 F4 G4 Eb5): the intervals a listener hears as a wrong note."""
    return (any(b - a == 1 for a, b in zip(v, v[1:]))
            or any(b - a == 13 for i, a in enumerate(v) for b in v[i + 1:]))


def _droppable(chord: str, tones: list[int]) -> list[int]:
    """The tones a voicing may leave out to escape a rub, in order: the extensions from the top
    down, then the root (the bass part plays it); never the 3rd or the 7th."""
    from cli_anything.logic_pro.core.midi import chord_to_midi, split_slash

    notes = chord_to_midi(split_slash(chord)[0])
    root = notes[0] % 12
    guide = {p % 12 for p in notes if (p - notes[0]) % 12 in (3, 4, 10, 11)}
    return [t for t in reversed(tones) if t not in guide and t != root] + \
        ([root] if root in tones and root not in guide else [])


def _voicings(tones: list[int], low: int, high: int, style: str) -> list[tuple[int, ...]]:
    choices = [[p for p in range(low, high + 1) if p % 12 == pc] for pc in tones]
    lo_span, hi_span = (0, CLOSE_SPAN + 2) if style == "close" else OPEN_SPAN
    out = []
    for combo in itertools.product(*choices):
        v = tuple(sorted(combo))
        if len(set(v)) == len(v) and lo_span <= v[-1] - v[0] <= hi_span:
            out.append(v)
    return out


def _preferred(candidates: list[tuple[int, ...]], style: str) -> list[tuple[int, ...]]:
    """Each rule narrows the candidates only while some survive it."""
    clean = [v for v in candidates if not _muddy(v)] or candidates
    clean = [v for v in clean if not _rubs(v)] or clean
    clean = [v for v in clean if not _clustered(v)] or clean
    if style == "close":   # within an octave when that is clean; a 9th only to escape a cluster
        clean = [v for v in clean if v[-1] - v[0] <= CLOSE_SPAN] or clean
    return clean


def voice_lead(chord: str, previous: tuple[int, ...] | None, style: str = "close",
               low: int = VOICE_RANGE[0], high: int = VOICE_RANGE[1]) -> tuple[int, ...]:
    """A voicing of ``chord`` (every tone once, in ``low``..``high``) chosen for the least voice
    motion from ``previous``, the top voice weighted TOP_WEIGHT; ``close`` keeps it within an
    octave, ``open`` spreads it over OPEN_SPAN. Without ``previous`` it centres the top voice
    near the range's upper third. No 2nd between adjacent voices below MUD_BELOW; no rub (a
    semitone, or a minor 9th) and no three voices within a major 3rd (CLUSTER) when a voicing
    without one exists; for that, ``close`` may stretch to a 9th (Cmaj9 as C4 E4 B4 D5, not
    C4 D4 E4 B4). When every voicing of every tone rubs or clusters in the range, one tone is
    left out (``_droppable``) rather than keep it: Nylon Letter (2026-12-17) voiced Cm9, F13
    and Ebmaj9 under C5 with D4 against Eb4 in every bar, and the user heard it as off key."""
    if style not in ("close", "open"):
        raise ValueError("style must be 'close' or 'open'")
    tones = chord_tones(chord)
    candidates = _voicings(tones, low, high, style)
    if not candidates:
        raise ValueError(f"no {style} voicing of {chord} in {low}..{high}")
    clean = _preferred(candidates, style)
    harsh = lambda v: _rubs(v) or _clustered(v)
    if all(harsh(v) for v in clean) and len(tones) > 3:
        for t in _droppable(chord, tones):
            fewer = [v for v in _preferred(_voicings([x for x in tones if x != t], low, high,
                                                     style), style) if not harsh(v)]
            if fewer:
                clean = fewer
                break
    if previous:
        cost = lambda v: (voice_motion(previous, v) + TOP_WEIGHT * abs(v[-1] - previous[-1]), v)
    else:
        target = low + 2 * (high - low) // 3 + 3
        cost = lambda v: (abs(v[-1] - target) + 0.25 * (v[-1] - v[0]), v)
    return min(clean, key=cost)
