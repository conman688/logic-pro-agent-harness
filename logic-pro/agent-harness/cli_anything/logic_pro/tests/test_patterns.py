"""Unit tests for Phase C4: Step Sequencer patterns, groove and theory (no Logic GUI).

Synthetic .pattern files pin the decoding rules exactly; the factory-pattern tests read
Logic's own files and skip when Logic Pro's resources are not installed.
"""

from __future__ import annotations

import glob
import json
import os
import plistlib

import pytest
from click.testing import CliRunner

from cli_anything.logic_pro import logic_pro_cli
from cli_anything.logic_pro.core import midi, theory
from cli_anything.logic_pro.core import patterns as P
from cli_anything.logic_pro.core.midi import Note

K = "kStepSequence"
FACTORY = "/Applications/Logic Pro.app/Contents/Resources/Step Sequencer Settings/Patterns"
needs_logic = pytest.mark.skipif(not os.path.isdir(FACTORY), reason="Logic Pro resources not installed")


def fixed(ticks: int) -> int:
    return ticks << 32


def step(on=False, tie=False, **node):
    note = {k: node.pop(k) for k in ("note", "tr", "oct", "q") if k in node}
    n = {}
    if "note" in note:
        n[f"{K}NoteKey"] = note["note"]
    if "tr" in note:
        n[f"{K}NoteTransposeKey"] = note["tr"]
    if "oct" in note:
        n[f"{K}OctaveTransposeKey"] = note["oct"]
    if "q" in note:
        n[f"{K}NoteScaleQuantizeKey"] = note["q"]
    names = {"vel": "Velocity", "gate": "NoteLength", "offset": "StartOffset",
             "repeats": "NoteRepeats", "prob": "Probability"}
    pn = {f"{K}{names[k]}Key": v for k, v in node.items() if k in names}
    if "ticks" in node:
        pn[f"{K}ClockPerStepKey"] = fixed(node["ticks"])
    if n:
        pn[f"{K}NoteKey"] = n
    return {f"{K}StepEnabledKey": on, f"{K}TieEnabledKey": tie, f"{K}SkipEnabledKey": False,
            "propertyNodeKey": pn}


def row(hits="x...", note=60, tr=0, octave=0, start=0, end=None, ticks=None, mode=None,
        swing=None, steps=None, name=None):
    steps = steps if steps is not None else [step(on=c == "x") for c in hits]
    pn = {f"{K}NoteKey": {f"{K}NoteKey": note, f"{K}NoteTransposeKey": tr,
                          f"{K}OctaveTransposeKey": octave}}
    if ticks:
        pn[f"{K}ClockPerStepKey"] = fixed(ticks)
    if mode is not None:
        pn[f"{K}NextStepModeKey"] = mode
    if swing is not None:
        pn[f"{K}SwingNodeKey"] = {"kStepSequencerSwingPercentKey": swing}
    r = {f"{K}StartIndexKey": start, f"{K}EndIndexKey": end if end is not None else len(steps),
         f"{K}StepsKey": steps, "propertyNodeKey": pn}
    if name:
        r[f"{K}RowNameKey"] = name
    return r


def write_pattern(tmp_path, rows, category="Drums", name="Test", swing=None, scale=None,
                  root=0, ticks=None, swing_timing=None, mode=None, scale_mode=None):
    seq_note = {f"{K}NoteScaleRootKey": root}
    if scale:
        seq_note[f"{K}NoteScaleKey"] = {f"{K}ScaleNameKey": scale[0],
                                        f"{K}ScaleIntervalsKey": list(scale[1])}
        if scale_mode is not None:
            seq_note[f"{K}NoteScaleKey"][f"{K}ScaleModeKey"] = scale_mode
    pn = {f"{K}NoteKey": seq_note}
    if swing is not None or swing_timing is not None:
        pn[f"{K}SwingNodeKey"] = {"kStepSequencerSwingPercentKey": swing if swing is not None else 50}
        if swing_timing is not None:
            pn[f"{K}SwingNodeKey"]["kStepSequencerSwingTimingKey"] = swing_timing
    if mode is not None:
        pn[f"{K}NextStepModeKey"] = mode
    if ticks:
        pn[f"{K}ClockPerStepKey"] = fixed(ticks)
    data = {"kSessionDataKey": {"kSequenceDataKey": {f"{K}RowsKey": rows, "propertyNodeKey": pn}}}
    folder = tmp_path / "Patterns" / category
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.pattern"
    with open(path, "wb") as f:
        plistlib.dump(data, f)
    return str(path)


def render(tmp_path, rows, **kw):
    render_kw = {k: kw.pop(k) for k in ("beats", "swing", "seed", "probability", "key") if k in kw}
    return P.render_pattern(P.parse_pattern(write_pattern(tmp_path, rows, **kw)), **render_kw)


def starts(notes):
    return [round(n.start, 4) for n in notes]


# ── decoding ─────────────────────────────────────────────────────────────

class TestDecode:
    def test_pitch_from_row_note_transpose_octave(self, tmp_path):
        notes, _ = render(tmp_path, [row("x...", tr=2, octave=-2)])
        assert [n.pitch for n in notes] == [38]  # 60 + 2 - 24: snare

    def test_step_fields_override_row_field_by_field(self, tmp_path):
        steps = [step(on=True, oct=-1), step(on=True, tr=7), step(), step()]
        notes, _ = render(tmp_path, [row(steps=steps, tr=2)], category="Bass")
        assert [n.pitch for n in notes] == [50, 67]  # 60+2-12, 60+7+0

    def test_category_from_path_and_drums_flag(self, tmp_path):
        pat = P.parse_pattern(write_pattern(tmp_path, [row()], category="Drums/Kit Pieces"))
        assert pat.category == "Drums/Kit Pieces" and pat.is_drums
        assert not P.parse_pattern(write_pattern(tmp_path, [row()], category="Bass")).is_drums

    def test_default_rate_is_sixteenth_and_fixed_point_rates(self, tmp_path):
        notes, info = render(tmp_path, [row("xx")])
        assert starts(notes) == [0, 0.25] and info["loop_beats"] == 0.5
        notes, _ = render(tmp_path, [row("xx", ticks=480)])  # 1/8
        assert starts(notes) == [0, 0.5]
        notes, _ = render(tmp_path, [row("xx")], ticks=160)  # sequence default: 1/16 triplet
        assert starts(notes) == [0, round(1 / 6, 4)]

    def test_per_step_rate_moves_later_steps(self, tmp_path):
        steps = [step(on=True, ticks=480), step(on=True), step(on=True)]
        notes, info = render(tmp_path, [row(steps=steps)])
        assert starts(notes) == [0, 0.5, 0.75] and info["loop_beats"] == 1.0

    def test_velocity_gate_offset_defaults_and_values(self, tmp_path):
        steps = [step(on=True), step(on=True, vel=40, gate=0.5, offset=0.2), step(), step()]
        notes, _ = render(tmp_path, [row(steps=steps)])
        a, b = notes
        assert (a.velocity, a.length) == (P.DEFAULT_VELOCITY, 0.25 * P.DEFAULT_GATE)
        assert (b.velocity, b.length, round(b.start, 4)) == (40, 0.125, 0.3008)  # 0.2 -> 13/64

    def test_gate_and_offset_quantised_up_to_64ths(self, tmp_path):
        steps = [step(on=True, gate=0.3), step(on=True, gate=0.5, offset=0.25), step(), step()]
        a, b = render(tmp_path, [row(steps=steps)])[0]
        assert a.length == pytest.approx(0.25 * 20 / 64)       # 0.3 * 64 = 19.2 -> 20
        assert b.start == pytest.approx(0.25 + 0.25 * 0.25)    # exact 64ths stay

    def test_row_range_and_independent_loops(self, tmp_path):
        rows = [row("x" + "." * 15), row("x..x", end=3)]  # 16-step loop vs 3-step loop
        notes, info = render(tmp_path, rows)
        assert info["loop_beats"] == 4.0
        assert [n.start for n in notes if n.pitch == 60].count(0) == 2
        assert starts(notes)[1:] == [0, 0.75, 1.5, 2.25, 3.0, 3.75]

    def test_start_index_skips_leading_steps(self, tmp_path):
        notes, _ = render(tmp_path, [row("x.x.", start=1)])
        assert starts(notes) == [0.25]

    def test_tie_joins_by_index_and_head_gate_spans_the_run(self, tmp_path):
        # step 0 ties into 1, 1 ties into 2: one note over three steps at the head's gate
        steps = [step(on=True, tie=True, gate=0.5), step(tie=True), step(), step()]
        notes, _ = render(tmp_path, [row(steps=steps)], category="Bass")
        assert len(notes) == 1 and notes[0].length == pytest.approx(0.75 * 0.5)

    def test_tied_into_enabled_step_never_retriggers(self, tmp_path):
        steps = [step(on=True, tie=True, gate=0.5), step(on=True), step(on=True), step()]
        notes, _ = render(tmp_path, [row(steps=steps)], category="Bass")
        assert starts(notes) == [0, 0.5] and notes[0].length == pytest.approx(0.5 * 0.5)

    def test_disabled_tied_head_silences_its_run(self, tmp_path):
        steps = [step(tie=True), step(on=True), step(), step(on=True)]
        notes, _ = render(tmp_path, [row(steps=steps)], category="Bass")
        assert starts(notes) == [0.75]

    def test_repeats_subdivide_the_tied_span(self, tmp_path):
        steps = [step(on=True, tie=True, repeats=1), step(), step(), step()]
        notes, _ = render(tmp_path, [row(steps=steps)], category="Bass")
        assert starts(notes) == [0, 0.25]

    def test_tie_over_the_region_end_holds_to_the_end(self, tmp_path):
        steps = [step(), step(), step(), step(on=True, tie=True)]
        notes, _ = render(tmp_path, [row(steps=steps)], category="Bass", beats=1.0)
        assert starts(notes) == [0.75] and notes[0].length == pytest.approx(0.25)

    def test_same_pitch_notes_cut_within_a_row_only(self, tmp_path):
        steps = [step(on=True, gate=1.0), step(on=True, offset=-0.5), step(), step()]
        notes, _ = render(tmp_path, [row(steps=steps)], category="Bass")
        assert notes[0].length == pytest.approx(0.125)          # cut at the next same-pitch note
        steps = [step(on=True, gate=1.0), step(on=True, offset=-0.5, tr=2), step(), step()]
        notes, _ = render(tmp_path, [row(steps=steps)], category="Bass")
        assert notes[0].length == pytest.approx(0.25)           # other pitch: overlaps freely
        notes, _ = render(tmp_path, [row("x..."), row("x...")])  # same pitch, two rows
        assert [n.length for n in notes] == [0.25, 0.25]

    def test_repeats_split_the_step(self, tmp_path):
        notes, _ = render(tmp_path, [row(steps=[step(on=True, repeats=3), step()])])
        assert starts(notes) == [0, 0.0625, 0.125, 0.1875]

    def test_reverse_and_pingpong(self, tmp_path):
        steps = lambda: [step(on=True, tr=i) for i in range(3)]  # noqa: E731
        notes, _ = render(tmp_path, [row(steps=steps(), mode=1)], category="Bass", beats=0.75)
        assert [n.pitch for n in notes] == [62, 61, 60]
        notes, _ = render(tmp_path, [row(steps=steps(), mode=2)], category="Bass", beats=1.5)
        assert [n.pitch for n in notes] == [60, 61, 62, 62, 61, 60]   # both ends repeat

    def test_row_without_mode_uses_sequence_mode(self, tmp_path):
        steps = [step(on=True, tr=i) for i in range(3)]
        notes, _ = render(tmp_path, [row(steps=steps)], category="Bass", beats=0.75, mode=1)
        assert [n.pitch for n in notes] == [62, 61, 60]

    def test_render_longer_than_loop_repeats(self, tmp_path):
        notes, info = render(tmp_path, [row("x...")], beats=4)
        assert starts(notes) == [0, 1, 2, 3] and info["beats"] == 4

    def test_empty_rows_are_dropped(self, tmp_path):
        pat = P.parse_pattern(write_pattern(tmp_path, [row("x..."), row("x...", end=0)]))
        assert len(pat.rows) == 1


class TestProbability:
    rows = staticmethod(lambda: [row(steps=[step(on=True, prob=50) for _ in range(64)])])

    def test_seeded_is_reproducible_and_drops_some(self, tmp_path):
        a, ia = render(tmp_path, self.rows(), seed=1)
        b, _ = render(tmp_path, self.rows(), seed=1)
        c, _ = render(tmp_path, self.rows(), seed=2)
        assert a == b and a != c
        assert 10 < len(a) < 54 and ia["dropped_by_probability"] == 64 - len(a)

    def test_all_plays_everything(self, tmp_path):
        notes, info = render(tmp_path, self.rows(), probability="all")
        assert len(notes) == 64 and info["dropped_by_probability"] == 0

    def test_bad_mode(self, tmp_path):
        with pytest.raises(ValueError):
            render(tmp_path, self.rows(), probability="some")


class TestSwing:
    def test_swing_delay_math(self):
        assert P.swing_delay(0.25, 0.25, 50) == 0
        assert P.swing_delay(0.5, 0.25, 66) == 0                      # even step
        assert P.swing_delay(0.25, 0.25, 66) == pytest.approx(0.08)  # 2 * 0.25 * 0.16
        assert P.swing_delay(0.3, 0.25, 66) == 0                      # off the grid

    def test_stored_swing_and_override(self, tmp_path):
        notes, _ = render(tmp_path, [row("xxxx")])
        assert starts(notes) == [0, 0.25, 0.5, 0.75]
        notes, _ = render(tmp_path, [row("xxxx", swing=60)])  # row swing
        assert starts(notes) == [0, 0.3, 0.5, 0.8]
        pat = P.parse_pattern(write_pattern(tmp_path, [row("xxxx")], swing=58))
        notes, info = P.render_pattern(pat, swing=54)
        assert starts(notes) == [0, 0.27, 0.5, 0.77] and info["swing"] == 54

    def test_swing_grid_is_pattern_level_from_swing_timing(self, tmp_path):
        # 1/8 steps on the default 1/16 swing grid sit on even grid lines: no swing
        notes, _ = render(tmp_path, [row("xx", ticks=480)], swing=60)
        assert starts(notes) == [0, 0.5]
        notes, _ = render(tmp_path, [row("xx", ticks=480)], swing=60, swing_timing=0)  # 1/8 grid
        assert starts(notes) == [0, 0.6]

    def test_swing_moves_the_first_hit_only_and_follows_the_offset(self, tmp_path):
        steps = [step(), step(on=True, repeats=1), step(on=True, offset=-1.0), step()]
        notes, _ = render(tmp_path, [row(steps=steps)], swing=60)
        # step 1: first hit swung (0.25 -> 0.3), its repeat at 0.375 is not; step 2 moved by
        # its offset onto grid line 1 (odd) is swung too
        assert starts(notes) == [0.3, 0.3, 0.375]

    def test_swing_range(self, tmp_path):
        for bad in (40, 80):
            with pytest.raises(ValueError):
                render(tmp_path, [row("xx")], swing=bad)


# ── keys and scales ──────────────────────────────────────────────────────

C_MAJOR = ("Major (Ionian)", (0, 2, 4, 5, 7, 9, 11))


class TestKeys:
    def test_scale_quantize_snaps_out_of_scale_notes(self, tmp_path):
        steps = [step(on=True, tr=1, q=True), step(on=True, tr=1, q=False)]
        notes, info = render(tmp_path, [row(steps=steps)], category="Melodic", scale=C_MAJOR)
        assert [n.pitch for n in notes] == [62, 61] and info["snapped_to_scale"] == 1  # tie: up

    def test_stored_key_moves_by_the_raw_root_difference(self, tmp_path):
        # measured in Logic 12.4: C major pattern in an A major project = +9, A minor -> C = -9
        steps = [step(on=True, tr=0), step(on=True, tr=4), step(on=True, tr=7)]
        rows = [row(steps=steps)]
        notes, info = render(tmp_path, rows, category="Bass", scale=C_MAJOR, key="G major")
        assert [n.pitch for n in notes] == [67, 71, 74] and info["transpose"] == 7
        assert info["source_key"] == "C major" and info["source_key_from"] == "stored"
        notes, info = render(tmp_path, rows, category="Bass", scale=C_MAJOR, key="A major")
        assert info["transpose"] == 9 and "mode_mapped" not in info
        a_minor = ("Natural Minor", (0, 2, 3, 5, 7, 8, 10))
        notes, info = render(tmp_path, rows, category="Bass", scale=a_minor, root=9, key="C minor")
        assert info["transpose"] == -9

    def test_stored_scale_mode_decides_the_mode(self, tmp_path):
        rows = [row(steps=[step(on=True)])]
        _, info = render(tmp_path, rows, category="Bass", scale=C_MAJOR, scale_mode=3, key="A major")
        assert info["transpose"] == 0               # ScaleMode 3 (neither): Logic leaves it
        minor_named_major = ("Major", (0, 2, 3, 5, 7, 8, 10))
        _, info = render(tmp_path, rows, category="Bass", scale=minor_named_major, scale_mode=2,
                         key="C minor")
        assert "mode_mapped" not in info            # stored mode 2 = minor, whatever the name

    def test_no_stored_scale_acts_as_c_major(self, tmp_path):
        steps = [step(on=True, tr=1), step(on=True, tr=9)]   # C#4 snaps up to D4, A4 stays
        notes, _ = render(tmp_path, [row(steps=steps)], category="Chords", key="C major")
        assert [n.pitch for n in notes] == [62, 69]
        notes, info = render(tmp_path, [row(steps=steps)], category="Chords", key="A major")
        assert [n.pitch for n in notes] == [71, 78] and info["transpose"] == 9

    def test_parallel_mode_mapping(self, tmp_path):
        steps = [step(on=True, tr=t) for t in (0, 4, 7, 9, 11)]
        notes, info = render(tmp_path, [row(steps=steps)], category="Melodic", scale=C_MAJOR,
                             key="C minor")
        assert [n.pitch for n in notes] == [60, 63, 67, 68, 70]
        assert info["mode_mapped"] == "major->minor"

    def test_scale_off_key_is_estimated_but_not_moved(self, tmp_path):
        # an A minor triad, long A, scale Off: Logic leaves the notes where they are
        steps = [step(on=True, tr=-3, gate=1), step(on=True, tr=0), step(on=True, tr=4), step()]
        off = ("Off", ())
        pat = P.parse_pattern(write_pattern(tmp_path, [row(steps=steps)], category="Chords",
                                            scale=off, scale_mode=3))
        assert P.pattern_key(pat) == (9, "minor", "estimated")
        notes, info = P.render_pattern(pat, key="D minor")
        assert info["transpose"] == 0 and info["source_key"] == "A minor"
        assert info["source_key_from"] == "estimated"
        assert [n.pitch for n in notes] == [57, 60, 64]

    def test_drums_never_move(self, tmp_path):
        notes, info = render(tmp_path, [row("x", octave=-2)], key="F# minor")
        assert notes[0].pitch == 36 and info["transpose"] == 0
        assert P.pattern_key(P.parse_pattern(write_pattern(tmp_path, [row()]))) is None

    def test_map_mode_and_snap_helpers(self):
        assert P.map_mode(64, 60, P.MAJOR, P.NATURAL_MINOR) == 63
        assert P.map_mode(61, 60, P.MAJOR, P.NATURAL_MINOR) == 61   # chromatic: degree below
        assert P.snap_to_scale(61, 0, C_MAJOR[1]) == 62
        assert P.snap_to_scale(66, 0, C_MAJOR[1]) == 67              # tie resolves up


# ── groove helpers ───────────────────────────────────────────────────────

def grid_notes(pitches, step=0.25):
    return [Note(i * step, step, p, 90) for i, p in enumerate(pitches)]


class TestGroove:
    def test_apply_swing(self):
        out = P.apply_swing(grid_notes([42] * 4), 62.5)
        assert starts(out) == [0, 0.3125, 0.5, 0.8125]

    def test_humanize_is_bounded_and_reproducible(self):
        base = grid_notes([42] * 32)
        a = P.humanize(base, 0.02, 5, seed=3)
        assert a == P.humanize(base, 0.02, 5, seed=3) and a != P.humanize(base, 0.02, 5, seed=4)
        moved = sorted(a, key=lambda n: n.pitch)
        assert all(n.start >= 0 for n in a)
        assert max(abs(x.start - y.start) for x, y in zip(sorted(a, key=lambda n: n.start), base)) <= 0.04
        assert all(85 <= n.velocity <= 95 for n in moved)
        with pytest.raises(ValueError):
            P.humanize(base, -1)

    def test_ghost_notes_next_to_snares_on_free_steps(self):
        beat = grid_notes([36, None, None, None, 38, None, None, 42])
        beat = [n for n in beat if n.pitch]
        out = P.ghost_notes(beat, 100, seed=1)
        ghosts = [n for n in out if n not in beat]
        assert sorted(round(g.start / 0.25) for g in ghosts) == [3, 5]
        assert all(g.pitch == 38 and P.GHOST_VELOCITY[0] <= g.velocity <= P.GHOST_VELOCITY[1]
                   for g in ghosts)
        assert P.ghost_notes(beat, 0) == beat
        with pytest.raises(ValueError):
            P.ghost_notes(beat, 120)

    def test_measure_swing(self):
        assert midi.measure_swing([0, 0.25, 0.5, 0.75]) == 50
        assert midi.measure_swing([0, 0.3, 0.5, 0.8]) == 60
        assert midi.measure_swing([0, 0.5, 1.0]) is None


# ── theory ───────────────────────────────────────────────────────────────

class TestTheory:
    @pytest.mark.parametrize("roman,key,chord", [
        ("i", "G minor", "Gm"), ("VI", "G minor", "Eb"), ("V", "G minor", "D"),
        ("iv", "G minor", "Cm"), ("ii7", "C", "Dm7"), ("V7", "C major", "G7"),
        ("Imaj7", "F", "Fmaj7"), ("bVII", "C", "Bb"), ("vii°", "C", "Bdim"),
        ("iiø7", "A minor", "Bm7b5"), ("#iv°", "C", "F#dim"), ("III+", "A minor", "Caug"),
        ("Isus4", "D", "Dsus4"), ("VI", "F# minor", "D"), ("III", "E minor", "G"),
    ])
    def test_roman_to_chord(self, roman, key, chord):
        assert theory.roman_to_chord(roman, key) == chord

    def test_bad_roman(self):
        for bad in ("VIII", "x", "Iblah"):
            with pytest.raises(ValueError):
                theory.roman_to_chord(bad, "C")

    def test_roman_in_sequences_needs_key(self):
        ev = midi.parse_sequence("@i:2 @VI:2", key="A minor")
        assert [e.pitches for e in ev] == [(69, 72, 76), (65, 69, 72)]
        with pytest.raises(ValueError, match="needs a key"):
            midi.parse_sequence("@i:2")
        assert midi.parse_sequence("@Bb:1")[0].pitches == (70, 74, 77)  # chord names unchanged

    def test_estimate_key(self):
        c_major = [1 if pc in (0, 2, 4, 5, 7, 9, 11) else 0 for pc in range(12)]
        c_major[0] += 2
        c_major[7] += 1
        assert theory.estimate_key(c_major)[:2] == (0, "major")
        a_minor = [0.0] * 12
        for pc, w in ((9, 4), (0, 2), (4, 2), (2, 1), (11, 1)):
            a_minor[pc] = w
        assert theory.estimate_key(a_minor)[:2] == (9, "minor")
        with pytest.raises(ValueError):
            theory.estimate_key([0] * 12)

    def test_progression_bank_resolves_in_every_key(self):
        for pc in range(12):
            for mode in ("major", "minor"):
                key = f"{midi.midi_to_note(60 + pc)[:-1]} {mode}"
                for entry in theory.progressions(key=key):
                    assert entry["chords"] and all(isinstance(c, str) for c in entry["chords"])
                    for chord in entry["chords"]:
                        midi.chord_to_midi(chord)  # every name is playable

    def test_progressions_filter_and_spelling(self):
        trap = theory.progressions("trap", "G minor")
        assert {e["genre"] for e in trap} == {"trap"}
        assert trap[0]["chords"] == ["Gm", "Eb"]                 # H1: two-chord first
        assert trap[1]["chords"] == ["Gm", "Cm", "Eb", "D"]      # i iv VI V (harmonic-minor V)
        pop = theory.progressions("pop", "Eb")  # no mode: each progression's own
        assert pop[0]["key"] == "Eb major" and pop[0]["chords"] == ["Eb", "Bb", "Cm", "Ab"]
        with pytest.raises(ValueError):
            theory.progressions("polka")


# ── midi create integration ──────────────────────────────────────────────

class TestCreateWithPatterns:
    def test_pattern_track_kinds_names_and_length(self, tmp_path):
        drums = write_pattern(tmp_path, [row("x...x...", octave=-2), row("..x...x.", tr=6, octave=-2)],
                              name="Beat")
        bass = write_pattern(tmp_path, [row(steps=[step(on=True, tr=0, oct=-1), step()], ticks=480)],
                             category="Bass", name="Line", scale=C_MAJOR)
        info = midi.create_midi(str(tmp_path / "p.mid"), ["C4:4"], patterns=[drums, bass],
                                key="A minor", tempo_bpm=100)
        tracks = {t["name"]: t for t in info["tracks"]}
        assert tracks["Beat"]["channels"] == [midi.DRUM_CHANNEL] and tracks["Beat"]["notes"] == 8
        assert tracks["Line"]["notes"] == 4 and tracks["Line"]["pitch_range"] == [57, 57]
        assert tracks["Track 1"]["notes"] == 1
        assert info["duration_seconds"] == pytest.approx(4 * 60 / 100, abs=0.01)  # one bar
        line = next(p for p in info["patterns"] if p["pattern"] == "Line")
        assert line["transpose"] == 9 and line["mode_mapped"] == "major->minor"

    def test_bars_swing_measured_in_output(self, tmp_path):
        beat = write_pattern(tmp_path, [row("x" * 16, tr=6, octave=-2)], name="Hats")
        info = midi.create_midi(str(tmp_path / "s.mid"), [], patterns=[beat], bars=2, swing=56)
        hats = next(t for t in info["tracks"] if t["name"] == "Hats")
        assert hats["notes"] == 32 and hats["swing_16th"] == pytest.approx(56, abs=0.3)
        straight = midi.create_midi(str(tmp_path / "t.mid"), [], drums="hat:0.25 " * 8)
        assert straight["tracks"][1]["swing_16th"] == 50

    def test_groove_on_sequences_is_reproducible(self, tmp_path):
        kw = dict(drums="kick:0.25 hat:0.25 snare:0.25 hat:0.25 " * 2, swing=60, humanize_ms=8,
                  humanize_velocity=6, ghost_notes=50, seed=7, title="same")
        a = midi.create_midi(str(tmp_path / "a.mid"), [], **kw)
        b = midi.create_midi(str(tmp_path / "b.mid"), [], **kw)
        assert open(tmp_path / "a.mid", "rb").read() == open(tmp_path / "b.mid", "rb").read()
        assert a["groove"] == {"swing": 60, "humanize_ms": 8, "humanize_velocity": 6,
                               "ghost_notes": 50, "seed": 7}
        assert a["tracks"][1]["notes"] >= 8 and b["note_count"] == a["note_count"]

    def test_track_names_cover_pattern_tracks(self, tmp_path):
        beat = write_pattern(tmp_path, [row("x...")], name="Beat")
        info = midi.create_midi(str(tmp_path / "n.mid"), [], patterns=[beat], drum_names=["Kit"])
        assert [t["name"] for t in info["tracks"]][1:] == ["Kit"]

    def test_requires_some_content_and_valid_bars(self, tmp_path):
        with pytest.raises(ValueError):
            midi.create_midi(str(tmp_path / "x.mid"), [])
        beat = write_pattern(tmp_path, [row("x...")], name="Beat")
        with pytest.raises(ValueError):
            midi.create_midi(str(tmp_path / "y.mid"), [], patterns=[beat], bars=0)

    def test_cli(self, tmp_path):
        beat = write_pattern(tmp_path, [row("x.x.", octave=-2)], name="Beat")
        runner = CliRunner()
        sess = str(tmp_path / "s.json")
        res = runner.invoke(logic_pro_cli.cli, ["--session-file", sess, "--json", "midi", "create",
                                                str(tmp_path / "c.mid"), "--pattern", beat,
                                                "--swing", "58", "--bars", "1"], obj={})
        data = json.loads(res.output)
        assert res.exit_code == 0 and data["patterns"][0]["swing"] == 58
        res = runner.invoke(logic_pro_cli.cli, ["--session-file", sess, "--json", "midi", "pattern",
                                                beat], obj={})
        assert json.loads(res.output)["rows"][0]["grid"] == "x.x."
        res = runner.invoke(logic_pro_cli.cli, ["--session-file", sess, "--json", "midi",
                                                "progressions", "--genre", "lofi", "--key", "D"], obj={})
        assert json.loads(res.output)["progressions"][0]["chords"] == ["Em7", "A7", "Dmaj7", "Bm7"]


# ── Logic's own factory patterns ─────────────────────────────────────────

@needs_logic
class TestFactoryPatterns:
    def test_every_factory_pattern_parses_and_renders(self):
        files = glob.glob(FACTORY + "/**/*.pattern", recursive=True)
        assert len(files) >= 200
        for f in files:
            pat = P.parse_pattern(f)
            notes, info = P.render_pattern(pat, key="E minor")
            assert notes, f
            assert all(0 <= n.pitch <= 127 and 1 <= n.velocity <= 127 and n.length > 0
                       for n in notes), f

    def test_deep_dembow_beat(self):
        pat = P.parse_pattern(f"{FACTORY}/Drums/Deep Dembow Beat.pattern")
        d = P.describe(pat)
        assert [r["notes"] for r in d["rows"]] == [["kick"], ["snare"], ["snare2"], ["hat"]]
        assert d["rows"][0]["grid"] == "x...x...x...x...x...x...x...x..."
        assert d["rows"][1]["grid"] == "...x..x....x..x....x..x....x..x."
        assert pat.loop_beats == 8.0 and pat.is_drums

    def test_808_bass_into_g_minor(self):
        pat = P.parse_pattern(f"{FACTORY}/Bass/808 Bass Machine 01.pattern")
        notes, info = P.render_pattern(pat, key="G minor")
        assert info["source_key"] == "C major" and info["transpose"] == 7
        assert notes[0].pitch == 55 and notes[0].start == 0  # G3: Logic moves up (raw +7)


# ── Logic oracle: render_pattern against Logic's own exports ─────────────

ORACLE = os.path.join(os.path.dirname(__file__), "fixtures", "c4_oracle")


def _oracle_cases():
    """(pattern name, key, file): fixtures are `midi export` of a 4-bar pattern region in
    Logic 12.4, in a C major project unless the file name ends in __A_major. They are renders of
    Apple's factory patterns, so a public checkout may not have them: the oracle tests then skip."""
    if not os.path.isdir(ORACLE):
        return
    for f in sorted(os.listdir(ORACLE)):
        stem, key = f[:-4], "C major"
        if stem.endswith("__A_major"):
            stem, key = stem[:-len("__A_major")], "A major"
        yield stem.replace("_", " "), key, os.path.join(ORACLE, f)


@needs_logic
@pytest.mark.library      # resolves Apple's patterns from the installed library (H3 review C2)
@pytest.mark.skipif(not os.path.isdir(ORACLE), reason="Logic oracle fixtures not in this checkout")
class TestLogicOracle:
    @pytest.mark.parametrize("name,key,path", list(_oracle_cases()),
                             ids=[f"{n} ({k})" for n, k, _ in _oracle_cases()])
    def test_render_matches_logic_export(self, name, key, path):
        result = P.compare_with_export(P.resolve_pattern(name), path, beats=16, key=key)
        assert result["notes_logic"] > 0
        assert result["exact"], {k: v[:8] if isinstance(v, list) else v for k, v in result.items()}

    def test_compare_reports_differences(self):
        # the A major export does not match a render in C major
        path = os.path.join(ORACLE, "Running_Wild_Bass__A_major.mid")
        result = P.compare_with_export(P.resolve_pattern("Running Wild Bass"), path, 16, "C major")
        assert not result["exact"] and result["note_ons_only_ours"] and result["note_ons_only_logic"]

    def test_cli_pattern_diff(self, tmp_path):
        path = os.path.join(ORACLE, "Lightly_Swung.mid")
        res = CliRunner().invoke(logic_pro_cli.cli, ["--json", "midi", "pattern-diff", "Lightly Swung",
                                                     path, "--beats", "16", "--key", "C major"])
        assert res.exit_code == 0, res.output
        assert json.loads(res.output)["exact"] is True


class TestStepSequencerInLogic:
    """core/stepseq with the Logic bridge faked."""

    @pytest.fixture
    def fake(self, monkeypatch):
        from cli_anything.logic_pro.core import stepseq
        calls = {"keys": [], "regions": [[]]}
        monkeypatch.setattr(stepseq.project_mod, "_require_document", lambda s: {})
        monkeypatch.setattr(stepseq.tracks_mod, "select_track", lambda s, i: calls.setdefault("track", i))
        monkeypatch.setattr(stepseq.transport_mod, "goto", lambda s, p: calls.setdefault("goto", p))
        monkeypatch.setattr(stepseq.bridge, "send_shortcut", lambda k, m: calls["keys"].append((k, m)))
        monkeypatch.setattr(stepseq.bridge, "logic_regions",
                            lambda: calls["regions"].pop(0) if len(calls["regions"]) > 1 else calls["regions"][0])
        monkeypatch.setattr(stepseq.time, "sleep", lambda s: None)
        return stepseq, calls

    def test_create_region_confirms_by_readback(self, fake):
        stepseq, calls = fake
        lane = {"name": "Inst", "regions": [{"kind": "pattern", "start": "1 1 1 1", "start_bar": 1, "end_bar": 5}]}
        calls["regions"] = [[{"name": "A", "regions": []}, {"name": "Inst", "regions": []}],
                            [{"name": "A", "regions": []}, lane]]
        out = stepseq.create_region(object(), 2, 3)
        assert out["track"] == 2 and out["region"]["kind"] == "pattern"
        assert calls["goto"] == "3 1 1 1" and calls["keys"] == [(35, ("control", "option", "shift", "command"))]

    def test_create_region_explains_the_key_command(self, fake):
        stepseq, calls = fake
        with pytest.raises(RuntimeError, match="Create Pattern Region/Cell"):
            stepseq.create_region(object(), 1, timeout=0)

    def test_unknown_pattern_fails_before_any_ax(self, fake, monkeypatch):
        stepseq, _ = fake
        monkeypatch.setattr(stepseq.pat_mod, "resolve_pattern", lambda name: (_ for _ in ()).throw(
            LookupError(f"no Apple pattern named {name!r}")))   # not the real library (H3 C2)
        monkeypatch.setattr(stepseq, "_editor", lambda body: pytest.fail("AX used"))
        with pytest.raises(Exception, match="(?i)pattern"):
            stepseq.load_pattern(object(), "No Such Pattern 999")
