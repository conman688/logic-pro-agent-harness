"""C6: brief -> song spec -> MIDI -> build (Logic faked)."""

from __future__ import annotations

import copy
import json
from unittest import mock

import mido
import pytest

from cli_anything.logic_pro.core import song
from cli_anything.logic_pro.core.analysis import DRUM_CLASSES

SPEC = {
    "title": "Test Song", "genre": "boom-bap", "tempo": 88.0, "key": "G minor",
    "time_signature": "4/4", "swing": 57.0, "seed": 1, "progression": "i7 iv7",
    "sections": [{"name": "intro", "bars": 2}, {"name": "verse", "bars": 4},
                 {"name": "hook", "bars": 4}],
    "parts": [{"name": "Drums", "role": "drums", "sound": ["Kit A", "Kit B"], "play": ["verse", "hook"]},
              {"name": "Bass", "role": "bass", "sound": "Bass A", "play": ["verse", "hook"]},
              {"name": "Keys", "role": "keys", "sound": ["Keys A"], "play": "all"}],
    "loops": [{"name": "Loop A", "id": "loop:1", "section": "hook"}],
    "mix": {"drums": 0, "bass": -3, "keys": -6, "loops": -8},
}


def spec(**kw):
    s = copy.deepcopy(SPEC)
    s.update(kw)
    return s


class TestBriefParsing:
    @pytest.mark.parametrize("text,genre,tempo,key", [
        ("dusty boom-bap, 88, G minor", "boom-bap", 88.0, "G minor"),
        ("dark trap 140 bpm in C#m", "trap", 140.0, "C# minor"),
        ("boom bap", "boom-bap", None, None),
        ("Lo-Fi, Bb major, 76", "lo-fi", 76.0, "Bb major"),
        ("deep house 124 F minor", "house", 124.0, "F minor"),
        # spelled-out accidentals (Bus Ride, 2026-12-10: both became the genre's E minor)
        ("neo-soul, 76, E flat major", "rnb", 76.0, "Eb major"),
        ("neo-soul, F sharp minor", "rnb", None, "F# minor"),
        ("lo-fi, B-flat minor, 80", "lo-fi", 80.0, "Bb minor"),
    ])
    def test_genre_tempo_key(self, text, genre, tempo, key):
        b = song.parse_brief(text)
        assert (b["genre"], b.get("tempo"), b.get("key")) == (genre, tempo, key)

    def test_no_genre_takes_one_that_fits_the_tempo(self):
        # 2026-12-16: "No genre" stopped the brief; now a focus genre that holds the tempo
        b = song.parse_brief("something nice, 100")
        assert b["genre_default"] is True and b["genre"] == "rnb"

    def test_unused_words_kept(self):
        assert song.parse_brief("dusty boom-bap, 88")["words"] == ["dusty"]


class TestSpec:
    def test_valid_and_timeline(self):
        song.validate(spec())
        assert [(t["name"], t["start_bar"]) for t in song.timeline(SPEC)] == [
            ("intro", 1), ("verse", 3), ("hook", 7)]
        assert song.total_bars(SPEC) == 10

    def test_chords_from_romans_and_names(self):
        assert song.chords(spec()) == ["Gm7", "Cm7"]
        assert song.chords(spec(progression="Am F C G")) == ["Am", "F", "C", "G"]

    @pytest.mark.parametrize("change,msg", [
        ({"time_signature": "6/8"}, "4/4"),
        ({"tempo": 10}, "tempo"),
        ({"progression": "i Q7"}, "Q7"),
        ({"loops": [{"name": "L", "section": "bridge"}]}, "section"),
    ])
    def test_rejects(self, change, msg):
        with pytest.raises(ValueError, match=msg):
            song.validate(spec(**change))

    def test_rejects_bad_parts(self):
        s = spec()
        s["parts"][1]["role"] = "lead"
        with pytest.raises(ValueError, match="role"):
            song.validate(s)
        s = spec()
        s["parts"][2]["play"] = ["chorus"]
        with pytest.raises(ValueError, match="unknown sections"):
            song.validate(s)


class TestParts:
    @pytest.mark.parametrize("genre", sorted(song.GROOVES))
    def test_every_groove_has_kick_backbeat_and_solo_hats(self, genre):
        for b in range(2):
            notes = song.drum_bar(genre, b, fill=False)
            by_start: dict = {}
            for n in notes:
                by_start.setdefault(round(n.start, 3), set()).add(n.pitch)
            assert any(n.pitch in DRUM_CLASSES["kick"] for n in notes)
            assert any(n.pitch in DRUM_CLASSES["snare"] for n in notes)
            solo_hats = [t for t, p in by_start.items()
                         if p & DRUM_CLASSES["hat"] and not p & (DRUM_CLASSES["kick"] | DRUM_CLASSES["snare"])]
            assert solo_hats, (genre, b)      # verify can isolate the hat
            assert all(0 <= n.start < 4 for n in notes)

    def test_fill_replaces_last_beat(self):
        notes = song.drum_bar("boom-bap", 3, fill=True)
        last = sorted((n.start, n.pitch) for n in notes if n.start >= 3.0)
        assert [s for s, p in last if p == 38] == [3.0, 3.25, 3.5, 3.75]
        assert not any(p == 42 for s, p in last)

    def test_bass_on_roots_in_range(self):
        notes = song.bass_bar("boom-bap", "Gm7", 0)
        assert notes and all(36 <= n.pitch <= 47 + 12 for n in notes)
        assert notes[0].pitch % 12 == 7 and notes[0].start == 0.0

    def test_voice_leading_stays_close_and_in_range(self):
        prev = None
        for c in ["Gm7", "Cm7", "Ebmaj7", "D7"] * 2:
            v = song.voice(c, prev)
            assert song.VOICE_LOW <= v[0] and v[-1] <= song.VOICE_TOP
            if prev:
                assert abs(sum(v) / len(v) - sum(prev) / len(prev)) <= 6
            prev = v

    def test_parts_play_only_their_sections(self):
        s = spec()
        drums = song.part_notes(s, s["parts"][0])
        keys = song.part_notes(s, s["parts"][2])
        assert min(n.start for n in drums) >= 8.0 - 0.01      # intro = bars 1-2 (beats 0-8)
        assert min(n.start for n in keys) < 1.0
        assert max(n.start for n in drums) < 40.0

    def test_render_is_reproducible_and_ordered(self, tmp_path):
        a = song.render(spec(), str(tmp_path / "a.mid"))
        b = song.render(spec(), str(tmp_path / "b.mid"))
        assert (tmp_path / "a.mid").read_bytes() == (tmp_path / "b.mid").read_bytes()
        assert a["track_order"] == ["Bass", "Keys", "Drums"]
        mf = mido.MidiFile(str(tmp_path / "a.mid"))
        names = [next(m.name for m in t if m.type == "track_name") for t in mf.tracks[1:]]
        assert names == ["Bass", "Keys", "Drums"]
        assert b["bars"] == 10 and b["chords"] == ["Gm7", "Cm7"]
        drum_ch = {m.channel for m in mf.tracks[3] if m.type == "note_on"}
        assert drum_ch == {9}
        c = song.render(spec(seed=2), str(tmp_path / "c.mid"))
        assert (tmp_path / "c.mid").read_bytes() != (tmp_path / "a.mid").read_bytes()
        assert c["track_order"] == a["track_order"]

    def test_swing_moves_offbeat_16ths(self):
        straight = song.part_notes(spec(swing=50), SPEC["parts"][0])
        swung = song.part_notes(spec(swing=60), SPEC["parts"][0])
        off = [n for n in straight if round(n.start / 0.25) % 2 == 1]
        assert off and len(swung) == len(straight)
        assert {round(n.start, 3) for n in swung} != {round(n.start, 3) for n in straight}


# ── build with Logic faked ─────────────────────────────────────────────


class TestSections:
    """D6: markers per section and transitions into lift sections (hook, chorus, drop)."""

    def test_markers_per_section_in_the_midi(self, tmp_path):
        s = spec(sections=[{"name": "intro", "bars": 2}, {"name": "verse", "bars": 4},
                           {"name": "hook", "bars": 4}, {"name": "verse", "bars": 4}])
        info = song.render(s, str(tmp_path / "m.mid"))
        assert info["markers"] == [{"beat": 0.0, "bar": 1, "text": "Intro"},
                                   {"beat": 8.0, "bar": 3, "text": "Verse"},
                                   {"beat": 24.0, "bar": 7, "text": "Hook"},
                                   {"beat": 40.0, "bar": 11, "text": "Verse 2"}]
        mf = mido.MidiFile(str(tmp_path / "m.mid"))
        found, tick = [], 0
        for m in mf.tracks[0]:
            tick += m.time
            if m.type == "marker":
                found.append((tick / mf.ticks_per_beat, m.text))
        assert found == [(0.0, "Intro"), (8.0, "Verse"), (24.0, "Hook"), (40.0, "Verse 2")]

    def test_bass_opens_up_in_lifts_and_no_layered_crash(self):
        s = spec(swing=50)
        bass = song.part_notes(s, s["parts"][1])
        verse = sum(n.length for n in bass if 8.0 <= n.start < 24.0)
        hook = sum(n.length for n in bass if n.start >= 24.0)
        assert verse < hook * 0.9            # same bars: long notes at half gate (floor: half a beat)
        drums = song.part_notes(s, s["parts"][0])
        assert not any(n.pitch in DRUM_CLASSES.get("cymbal", ()) for n in drums)

    def test_quiet_bass_never_shorter_than_half_a_beat(self):
        # techno's 1/8 bass at half gate was 55 ms at 130 BPM: shorter than verify's analysis
        # window, so the FM bass failed its pitch check (Logic 12.4, 2026-12-10)
        s = spec(genre="techno", swing=50)
        bass = song.part_notes(s, s["parts"][1])
        verse = [n for n in bass if 8.0 <= n.start < 24.0]
        hook = [n for n in bass if n.start >= 24.0]
        assert min(n.length for n in verse) >= min(song.BASS_MIN_BEATS, min(n.length for n in hook)) - 1e-9

    def test_build_bar_before_a_lift(self):
        s = spec(swing=50)
        drums = song.part_notes(s, s["parts"][0])
        snare = sorted((n.start, n.velocity) for n in drums
                       if 20.0 <= n.start < 24.0 and n.pitch == song.DRUM["snare"])
        assert [t for t, _ in snare] == [20.0, 20.5, 21.0, 21.5] + [22.0 + k * 0.25 for k in range(8)]
        vel = [v for _, v in snare]
        assert sum(vel[-4:]) / 4 > sum(vel[:4]) / 4 + 40         # a crescendo (humanized)
        assert not any(20.0 <= n.start < 24.0 and n.pitch in (42, 46) for n in drums)

    def test_lift_sections_are_louder_and_wider(self):
        s = spec(swing=50)
        keys = song.part_notes(s, s["parts"][2])
        verse = [n for n in keys if 8.0 <= n.start < 24.0]
        hook = [n for n in keys if n.start >= 24.0]
        mean = lambda ns: sum(n.velocity for n in ns) / len(ns)     # noqa: E731
        assert mean(hook) > mean(verse) * 1.15
        assert max(n.pitch for n in hook) >= max(n.pitch for n in verse) + 12   # octave doubling

    def test_lifts_double_only_the_top_voice(self):
        # H1 (HIPHOP_RNB.md §4.4): doubling every chord note +12 piled 6-8 note blocks into the
        # vocal's range; a lift adds the top voice an octave up (a shine above the vocal) only
        s = spec(swing=50)
        keys = song.part_notes(s, s["parts"][2])
        by_start = {}
        for n in keys:
            by_start.setdefault(round(n.start, 2), []).append(n.pitch)
        verse = [sorted(v) for t, v in by_start.items() if 8.0 <= t < 24.0]
        hook = [sorted(v) for t, v in by_start.items() if t >= 24.0]
        size = max(len(v) for v in verse)
        assert all(len(v) <= size + 1 for v in hook)
        assert all(v[-1] - v[-2] >= 12 for v in hook if len(v) == size + 1)

    def test_pre_chorus_thins_the_low_end(self):
        # H1 (HIPHOP_RNB.md §1.3): "thinning sub-bass ... in the pre-chorus makes the chorus 808
        # feel twice as heavy"; rnb's pre played every part (it was missing from DEFAULT_PLAY)
        assert "bass" not in song.DEFAULT_PLAY["pre"] and "drums" in song.DEFAULT_PLAY["pre"]

    def test_cut_before_a_drop(self):
        s = spec(sections=[{"name": "build", "bars": 2}, {"name": "drop", "bars": 2}],
                 parts=[{"name": "Drums", "role": "drums", "sound": "K", "play": "all"},
                        {"name": "Keys", "role": "keys", "sound": "P", "play": "all"}])
        for part in s["parts"]:
            notes = song.part_notes(s, part)
            assert not any(7.5 <= n.start < 8.0 for n in notes), part["name"]
            assert all(n.start + n.length <= 7.5 + 1e-6 for n in notes if n.start < 7.5)
            assert any(n.start == 8.0 for n in notes)

    def test_section_levels_and_rise(self):
        import numpy as np
        from cli_anything.logic_pro.core import analysis as an
        sr, tempo = 8000, 120.0                          # 2 s per bar
        quiet, loud = 0.1, 0.3
        x = np.concatenate([quiet * np.sin(np.arange(4 * sr) * 0.3),     # verse: 2 bars
                            loud * np.sin(np.arange(4 * sr) * 0.3)])     # hook: 2 bars
        sections = [{"name": "verse", "start_beat": 0.0, "bars": 2},
                    {"name": "hook", "start_beat": 8.0, "bars": 2}]
        e = an.section_energy(an.Audio(x, sr, 1, 16), tempo, sections)
        assert [s["name"] for s in e["sections"]] == ["verse", "hook"]
        assert e["rises"][0]["section"] == "hook"
        assert e["rises"][0]["rise_db"] == pytest.approx(20 * np.log10(3), abs=0.1)
        assert e["passed"] is True
        e = an.section_energy(an.Audio(x[::-1].copy(), sr, 1, 16), tempo, sections)
        assert e["passed"] is False


FX = [{"name": "Swell", "role": "fx", "effect": "swell", "sound": "Cymbal Swell"},
      {"name": "Riser", "role": "fx", "effect": "riser", "sound": "Zippy Build-Up"},
      {"name": "Sweep", "role": "fx", "effect": "sweep", "sound": "Classic Analog Pad"}]


def fx_spec(**kw):
    s = spec(swing=50, sections=[{"name": "intro", "bars": 2}, {"name": "verse", "bars": 4},
                                 {"name": "hook", "bars": 4}, {"name": "verse", "bars": 4},
                                 {"name": "hook", "bars": 4}])
    s["parts"] = s["parts"] + copy.deepcopy(FX)
    s.update(kw)
    return s


def fx_part(s, effect):
    return next(p for p in s["parts"] if p.get("effect") == effect)


class TestTransitions:
    """D6 open items (2026-12-12): reverse-cymbal swell, riser and filter sweep into each lift.
    Measured on Logic 12.4: Cymbal Swell peaks 2.00 beats after note-on at 88 and 128 BPM; CC11
    raises an Alchemy patch 18-22 dB; CC74 opens the genre synths' filters (LOGIC.md)."""

    def test_lifts_are_the_transition_points(self):
        assert song.transition_points(fx_spec()) == [
            {"beat": 24.0, "section": "hook", "before": 16.0},
            {"beat": 56.0, "section": "hook", "before": 16.0}]

    def test_swell_note_peaks_on_each_lift_downbeat(self):
        s = fx_spec()
        notes = song.part_notes(s, fx_part(s, "swell"))
        assert [(n.start, n.length) for n in notes] == [(22.0, 2.0), (54.0, 2.0)]

    def test_riser_holds_into_the_lift_and_its_controls_ramp(self):
        s = fx_spec()
        part = fx_part(s, "riser")
        notes = song.part_notes(s, part)
        assert [(n.start, n.length) for n in notes] == [(16.0, 8.0), (48.0, 8.0)]   # 2 bars
        ctl = [c for c in song.part_controls(s, part) if 16.0 <= c.start < 24.0]
        for number, lo, hi in ((11, *song.RISE_CC11), (74, *song.RISER_CC74)):
            vals = [c.value for c in ctl if c.control == number]
            assert vals[0] == lo and vals[-1] == hi and vals == sorted(vals), number
            assert len(vals) == 8 * 4                                    # 16th steps
        assert max(c.start for c in ctl) < 24.0

    def test_cc11_ramps_start_from_zero(self):
        # Rise Line (2026-12-12): CC11 40 -> 127 raised Zippy Build-Up only ~5 dB (-35 -> -30 dBFS)
        # and verify failed the riser (4.8 dB); probe 2's 0 -> 127 gave 18 dB
        s = fx_spec()
        for effect in ("riser", "sweep"):
            cc11 = [c.value for c in song.part_controls(s, fx_part(s, effect))
                    if c.control == 11 and c.start < 24.0]
            assert cc11[0] == 0 and cc11[-1] == 127, effect

    def test_sweep_plays_the_chords_and_opens_the_filter_to_home(self):
        s = fx_spec()
        part = fx_part(s, "sweep")
        notes = song.part_notes(s, part)
        assert {n.start for n in notes} == {16.0, 20.0, 48.0, 52.0}      # 2 bars, a chord per bar
        assert all(n.start + n.length <= 24.0 for n in notes if n.start < 24.0)
        pcs = {p % 12 for c in song.chords(s) for p in __import__(
            "cli_anything.logic_pro.core.midi", fromlist=["x"]).chord_to_midi(c)}
        assert {n.pitch % 12 for n in notes} <= pcs
        cc74 = [c.value for c in song.part_controls(s, part) if c.control == 74 and c.start < 24.0]
        assert cc74[0] == 0 and cc74[-1] == song.CC74_HOME["Classic Analog Pad"]
        assert cc74 == sorted(cc74)

    def test_short_section_before_a_lift_caps_the_build(self):
        s = fx_spec(sections=[{"name": "verse", "bars": 1}, {"name": "hook", "bars": 2}])
        riser = song.part_notes(s, fx_part(s, "riser"))
        assert [(n.start, n.length) for n in riser] == [(0.0, 4.0)]

    def test_fx_play_through_the_drop_cut(self):
        s = fx_spec(sections=[{"name": "build", "bars": 2}, {"name": "drop", "bars": 2}])
        for effect in ("swell", "riser"):
            notes = song.part_notes(s, fx_part(s, effect))
            assert max(n.start + n.length for n in notes) == 8.0, effect

    def test_render_writes_fx_tracks_with_controls(self, tmp_path):
        from cli_anything.logic_pro.core import analysis
        s = fx_spec()
        info = song.render(s, str(tmp_path / "m.mid"))
        assert info["track_order"] == ["Bass", "Keys", "Swell", "Riser", "Sweep", "Drums"]
        mf = mido.MidiFile(str(tmp_path / "m.mid"))
        names = [next(m.name for m in t if m.type == "track_name") for t in mf.tracks[1:]]
        assert names[2:5] == ["FX - Swell", "FX - Riser", "FX - Sweep"]
        riser = mf.tracks[4]
        tick, first_cc, first_on = 0, None, None
        for m in riser:
            tick += m.time
            if m.type == "control_change" and first_cc is None:
                first_cc = (tick, m.control)
            if m.type == "note_on" and first_on is None:
                first_on = tick
        assert first_cc[0] == first_on                     # the ramp starts with the note
        tracks = analysis.midi_note_onsets(str(tmp_path / "m.mid"))
        fx = [t for t in tracks if t["is_fx"]]
        assert [t["name"] for t in fx] == ["FX - Swell", "FX - Riser", "FX - Sweep"]
        assert fx[1]["spans"][0][1] - fx[1]["spans"][0][0] == pytest.approx(8 * 60 / 88.0, abs=1e-3)
        assert fx[1]["cc74"][0][1] == song.RISER_CC74[0] and fx[0]["cc74"] == []

    def test_brief_fx_parts_from_the_profile(self):
        res = {"parts": {"keys": {"resolved": [{"name": "Mellow Vibe Piano"}]},
                         "pad": {"resolved": [{"name": "Classic Analog Pad"}]}}}
        warnings = []
        parts = song._fx_parts({"name": "house", "title": "House",
                                "transitions": ["swell", "riser", "sweep"]}, res, warnings)
        assert [(p["effect"], p["sound"][0]) for p in parts] == [
            ("swell", "Cymbal Swell"), ("riser", "Zippy Build-Up"), ("sweep", "Classic Analog Pad")]
        assert all(p["role"] == "fx" for p in parts) and not warnings
        # no CC74-measured chord sound: no sweep, said so; no list: a swell only
        parts = song._fx_parts({"name": "rock", "title": "Rock", "transitions": ["sweep"]},
                               {"parts": {"keys": {"resolved": [{"name": "Mellow Vibe Piano"}]}}},
                               warnings)
        assert parts == [] and "no filter sweep" in warnings[0]
        assert [p["effect"] for p in song._fx_parts({"name": "x", "title": "X"}, res, [])] == ["swell"]
        with pytest.raises(ValueError, match="not one of"):
            song._fx_parts({"name": "x", "title": "X", "transitions": ["boom"]}, res, [])

    def test_no_fx_parts_when_no_lift_is_entered(self, monkeypatch):
        # E1 test song Room 214 (2026-12-12): lo-fi's full arrangement (intro a b a outro) has no
        # hook, chorus or drop, so the swell and sweep tracks stayed empty and verify failed.
        from cli_anything.logic_pro.core import genres
        resolved = {"drums": ["Kit A"], "bass": ["Bass A"], "keys": ["Keys A"]}
        monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
            p: {"resolved": [{"name": n} for n in names]} for p, names in resolved.items()}})
        monkeypatch.setattr(song, "_drum_choice", lambda *a, **k: {"source": "grid", "style": None})
        full = song.brief("lo-fi, 80, A minor", seed=1)
        assert not [p for p in full["parts"] if p["role"] == "fx"]
        assert any("no hook, chorus or drop" in w for w in full["warnings"])
        short = song.brief("lo-fi, 80, A minor", length="short", seed=1)   # has a hook
        assert [p["effect"] for p in short["parts"] if p["role"] == "fx"] == ["swell"]

    def test_every_genre_names_known_transitions(self):
        from cli_anything.logic_pro.core import genres
        for p in genres.all_profiles():
            assert set(p["transitions"]) <= set(song.TRANSITIONS), p["name"]
            assert "swell" in p["transitions"]

    def test_validate_fx_parts(self):
        bad = fx_spec()
        fx_part(bad, "riser")["effect"] = "explosion"
        with pytest.raises(ValueError, match="effect must be one of"):
            song.validate(bad)

    def test_fx_parts_get_the_fx_fader(self, tmp_path):
        fake = FakeLogic()
        fake.header_numbers = [1, 2, 3, 4, 5, 6, 7]
        fake.place_track = 7
        patches = fake.patches()
        for p in patches:
            p.start()
        try:
            s = fx_spec(mix={"drums": 0, "bass": -3, "keys": -6, "loops": -8, "fx": -10})
            song.build(mock.Mock(), s, str(tmp_path / "out"))
        finally:
            for p in patches:
                p.stop()
        loads = [c[1] for c in fake.calls if c[0] == "load"]
        assert loads[2:5] == [("Cymbal Swell", 3), ("Zippy Build-Up", 4), ("Classic Analog Pad", 5)]
        assert [c[1] for c in fake.calls if c[0] == "fader"][2:5] == [(3, -10.0), (4, -10.0), (5, -10.0)]


class FakeLogic:
    def __init__(self, fail_sounds=(), verify_passed=True, docs=(), markers=None, rise=3.0):
        self.calls = []
        self.markers = markers
        self.rise = rise
        self.fail_sounds = set(fail_sounds)
        self.verify_passed = verify_passed
        self.docs = list(docs)
        self.header_numbers = [1, 2, 3, 4]
        self.place_track = 4
        self.out_strip = 99            # St Out, found by name on the surface

    def patches(self):
        base = "cli_anything.logic_pro.core."
        return [
            mock.patch(base + "project.list_documents", lambda: self.docs),
            mock.patch(base + "midi.import_midi", self.rec("import")),
            mock.patch(base + "project.save_project", self.rec("save")),
            mock.patch(base + "library.load_sound", self.load),
            mock.patch(base + "loops.place_loop",
                       self.rec("place", {"track": self.place_track, "warnings": []})),
            mock.patch(base + "mcu.surface_session", self.session),
            mock.patch(base + "mcu.set_fader", self.fader),
            mock.patch(base + "mix.output_strip", lambda b: self.out_strip),
            mock.patch(base + "audio.verify", self.verify),
            mock.patch(base + "audio.bounce", self.rec("bounce", {"output": "x.wav",
                                                                   "analysis": {"silent": False}})),
            mock.patch(base + "projectdata.explain", self.rec("explain", {"summary": ["3 tracks"]})),
            mock.patch(base + "project.close_project", self.rec("close")),
            mock.patch(base + "midi.export_midi", self.export),
            mock.patch(base + "analysis.load_audio", lambda path: ("audio", path)),
            mock.patch(base + "analysis.section_energy", self.energy),
            mock.patch("cli_anything.logic_pro.utils.macos_bridge.logic_track_headers",
                       lambda: [{"index": i} for i in self.header_numbers]),
        ]

    def rec(self, name, result=None):
        def f(*a, **kw):
            self.calls.append((name, a[1:] if a and not isinstance(a[0], (str, int)) else a, kw))
            return dict(result or {})
        return f

    def load(self, session, sound, track):
        self.calls.append(("load", (sound, track), {}))
        if sound in self.fail_sounds:
            raise LookupError(f"no {sound}")
        return {"loaded": sound}

    def export(self, session, output, scope="all"):
        self.calls.append(("export", (output, scope), {}))
        found = self.markers if self.markers is not None else [
            {"beat": m["beat"], "text": m["text"]} for m in song.section_markers(spec())]
        return {"midi": {"path": output, "markers": found}}

    def energy(self, audio, tempo, sections):
        self.calls.append(("energy", (audio, tempo, [s["name"] for s in sections]), {}))
        ok = self.rise >= 1.0
        return {"sections": [], "rises": [{"section": "hook", "rise_db": self.rise, "passed": ok}],
                "passed": ok}

    def session(self, *a, **kw):
        import contextlib
        self.calls.append(("surface", (), {}))
        return contextlib.nullcontext(("bridge", {"connect_seconds": 0.5}))

    def fader(self, b, strip, db):
        assert b == "bridge"
        self.calls.append(("headroom" if strip == self.out_strip else "fader", (strip, db), {}))
        return {"db": db, "readback_db": db, "verified": True}

    def verify(self, session, midi, out_dir, key=None):
        self.calls.append(("verify", (midi, key), {}))
        return {"passed": self.verify_passed, "state": "verified" if self.verify_passed else "failed",
                "failures": [] if self.verify_passed else ["Bass: notes"],
                "inconclusive": [], "unverified": [], "tracks": [], "stems_dir": out_dir,
                "warnings": []}


def run_build(tmp_path, fake, **kw):
    patches = fake.patches()
    for p in patches:
        p.start()
    try:
        return song.build(mock.Mock(), spec(), str(tmp_path / "out"), **kw)
    finally:
        for p in patches:
            p.stop()


class TestSoundingShift:
    def test_shifted_bass_is_written_up_and_keeps_same_register_fallbacks(self, monkeypatch):
        from cli_anything.logic_pro.core import genres
        from cli_anything.logic_pro.core import drummer
        monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
        monkeypatch.setattr(song, "SOUNDING_SHIFT", {"Sub A": -24, "Sub B": -24})
        resolved = {"drums": ["Kit A"], "bass": ["Sub A", "Plain C", "Sub B"], "keys": ["Keys A"]}
        monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
            p: {"resolved": [{"name": n} for n in names]} for p, names in resolved.items()}})
        b = song.brief("boom-bap, 90, G minor", length="short", seed=1)
        bp = next(p for p in b["parts"] if p["role"] == "bass")
        assert bp["sound"] == ["Sub A", "Sub B"] and bp["transpose"] == 12   # bass norm is -12
        kp = next(p for p in b["parts"] if p["role"] == "keys")
        assert "transpose" not in kp
        sp = spec()
        bass = next(p for p in sp["parts"] if p["role"] == "bass")
        plain = song.part_notes(sp, bass)
        bass2 = {**bass, "transpose": 24}
        shifted = song.part_notes(sp, bass2)
        assert [n.pitch + 24 for n in plain] == [n.pitch for n in shifted]

    def test_transpose_is_validated(self):
        sp = spec()
        sp["parts"][0]["transpose"] = 12          # drums
        with pytest.raises(ValueError, match="drums are not transposed"):
            song.validate(sp)


class TestSeed:
    """Without --seed a brief takes its seed from the title (else the brief text), so two songs
    of one genre differ; seed 1 is the genre's defaults; the seed varies key, chords, tempo,
    Drummer style and the first bass and chord sound."""

    def _brief(self, monkeypatch, text="house", **kw):
        from cli_anything.logic_pro.core import drummer, genres
        resolved = {"drums": ["Kit A", "Kit B", "Kit C"], "bass": ["Bass A", "Bass B", "Bass C"],
                    "keys": ["Keys A", "Keys B", "Keys C"]}
        monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
            p: {"resolved": [{"name": n} for n in names]} for p, names in resolved.items()}})
        monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
        return song.brief(text, length="short", **kw)

    @staticmethod
    def _sound(b, role):
        return next(p for p in b["parts"] if p["role"] == role)["sound"][0]

    def test_seed_comes_from_the_title_else_the_text(self, monkeypatch):
        a = self._brief(monkeypatch, title="Night Shift")
        assert a["seed"] == song.seed_for("Night Shift") == song.seed_for("night shift!")
        assert self._brief(monkeypatch, title="Night Shift")["seed"] == a["seed"]   # reproducible
        assert self._brief(monkeypatch, title="Rise Line")["seed"] != a["seed"]
        assert self._brief(monkeypatch, "deep house")["seed"] == song.seed_for("deep house")
        assert 1 <= song.seed_for("anything") <= song.SEED_RANGE

    def test_an_explicit_seed_wins(self, monkeypatch):
        assert self._brief(monkeypatch, title="Night Shift", seed=7)["seed"] == 7

    def test_seed_1_is_the_genres_defaults(self, monkeypatch):
        from cli_anything.logic_pro.core import genres, theory
        profile = genres.load_profile("house")
        b = self._brief(monkeypatch, seed=1)
        assert b["key"] == profile["key"]["common"][0]
        assert b["tempo"] == profile["tempo"]["default"]
        bank = [p for p in theory.progressions(profile["progressions"]) if p["mode"] == "minor"]
        assert b["progression"] == bank[0]["romans"]
        assert next(p for p in b["parts"] if p["role"] == "drums")["style"] == "Modern House"
        assert (self._sound(b, "bass"), self._sound(b, "keys")) == ("Bass A", "Keys A")

    def test_seeds_vary_every_choice_within_the_genre(self, monkeypatch):
        from cli_anything.logic_pro.core import genres
        profile = genres.load_profile("house")
        bs = [self._brief(monkeypatch, seed=s) for s in range(1, 41)]
        for field in ("key", "progression", "tempo"):
            assert len({b[field] for b in bs}) >= 3, field
        assert {next(p for p in b["parts"] if p["role"] == "drums")["style"] for b in bs} \
            == {"Modern House", "Tech House"}
        assert {self._sound(b, "bass") for b in bs} == {"Bass A", "Bass B", "Bass C"}
        assert {self._sound(b, "keys") for b in bs} == {"Keys A", "Keys B", "Keys C"}
        assert all(profile["tempo"]["min"] <= b["tempo"] <= profile["tempo"]["max"] for b in bs)
        assert all(b["key"] in profile["key"]["common"] for b in bs)
        # the fallbacks stay: a rotated sound list still holds all three
        assert all(sorted(next(p for p in b["parts"] if p["role"] == "keys")["sound"])
                   == ["Keys A", "Keys B", "Keys C"] for b in bs)

    def test_three_drummer_styles_are_all_reached(self, monkeypatch):
        # a seed * 3 index over rnb's 3 styles always gave the first (Modern R&B)
        styles = {next(p for p in self._brief(monkeypatch, "rnb", seed=s)["parts"]
                       if p["role"] == "drums")["style"] for s in range(1, 41)}
        assert styles == {"Modern R&B", "Neo Soul", "Modern Motown"}

    def test_choices_are_not_tied_to_each_other(self, monkeypatch):
        bs = [self._brief(monkeypatch, seed=s) for s in range(1, 41)]
        pairs = {(b["key"], self._sound(b, "keys")) for b in bs}
        assert len(pairs) >= 8      # 4 keys x 3 chord sounds: not one key per sound

    def test_two_titles_make_different_songs(self, monkeypatch):
        a, b = (self._brief(monkeypatch, title=t) for t in ("Night Shift", "Rise Line"))
        pick = lambda s: (s["key"], s["progression"], s["tempo"], self._sound(s, "keys"),
                          self._sound(s, "bass"))
        assert pick(a) != pick(b)

    def test_a_brief_places_no_loop(self, monkeypatch):
        # E1 listen (2026-12-12): the one Apple Loop a brief placed played once for its own
        # length and vanished; in Room 214 it was a detuned tape EP (A#, C# over A minor chords)
        # that the user found "absolutely horrendous". The user: drop them. A loop written into
        # song.yaml by hand is still placed by `song build`.
        from cli_anything.logic_pro.core import catalog, drummer, genres
        resolved = {"drums": ["Kit A"], "bass": ["Bass A"], "keys": ["Keys A"]}
        monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
            p: {"resolved": [{"name": n} for n in names]} for p, names in resolved.items()}})
        monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
        loop = {"name": "Tines", "id": "loop:1", "key": None, "tempo": None, "beats": 32,
                "loop_kind": "audio", "category": "Keyboards/Electric Piano", "descriptors": []}
        searched = []

        def search(*a, **k):    # every tempo and key matches: any loop search would find it
            searched.append(k.get("types"))
            return {"results": [{**loop, "key": k.get("key"), "tempo": t} for t in range(60, 181)]}
        monkeypatch.setattr(catalog, "search", search)
        for kw in ({"seed": 1}, {"seed": 7}, {"title": "Room 214"}):
            assert song.brief("dark house", length="short", **kw)["loops"] == [], kw
        assert ["loop"] not in searched

    def test_a_given_tempo_is_kept(self, monkeypatch):
        assert {self._brief(monkeypatch, "house 121", seed=s)["tempo"] for s in range(1, 10)} == {121}


class TestEmotionBrief:
    """E1: an emotion word in the brief sets the harmony (key, progression, tempo, voicing)."""

    def _brief(self, monkeypatch, text, **kw):
        return TestSeed._brief(TestSeed(), monkeypatch, text, **kw)

    def test_an_emotion_word_sets_the_harmony(self, monkeypatch):
        from cli_anything.logic_pro.core import emotion, genres
        b = self._brief(monkeypatch, "heartbroken house", seed=1)
        plan = emotion.plan(genres.load_profile("house"), "heartbroken", seed=1)
        assert b["emotion"] == "heartbroken" and b["voicing"] == "open"
        assert (b["key"], b["progression"], b["tempo"]) == (plan["key"], plan["progression"],
                                                           plan["tempo"])
        assert b["progression_why"] == plan["why"]
        assert "heartbroken" not in b["brief"]["unused_words"]
        song.validate(b)

    def test_no_bank_warning_when_the_emotion_brings_the_chords(self, monkeypatch):
        b = self._brief(monkeypatch, "heartbroken r&b", seed=1)      # r&b's bank is all major
        assert b["key"].endswith("minor")
        assert not [w for w in b["warnings"] if "progression" in w]

    def test_aliases_count(self, monkeypatch):
        assert self._brief(monkeypatch, "sad house", seed=1)["emotion"] == "heartbroken"

    def test_a_given_key_of_the_other_mode_keeps_the_genre_chords(self, monkeypatch):
        b = self._brief(monkeypatch, "hopeful house, A minor", seed=1)
        assert b["key"] == "A minor" and b["emotion"] == "hopeful"
        from cli_anything.logic_pro.core import theory
        assert b["progression"] in [p["romans"] for p in theory.progressions("house")
                                    if p["mode"] == "minor"]
        assert any("hopeful" in w for w in b["warnings"])

    def test_a_given_tempo_is_kept(self, monkeypatch):
        assert self._brief(monkeypatch, "euphoric house 119", seed=1)["tempo"] == 119

    def test_no_emotion_no_keys(self, monkeypatch):
        b = self._brief(monkeypatch, "house", seed=1)
        assert "emotion" not in b and "voicing" not in b

    def test_validate_checks_voicing_and_emotion(self):
        song.validate(spec(voicing="open", emotion="nostalgic"))
        with pytest.raises(ValueError, match="voicing"):
            song.validate(spec(voicing="wide"))
        with pytest.raises(ValueError, match="emotion"):
            song.validate(spec(emotion="hungry"))


class TestVoicing:
    """Chord parts are voice-led (theory.voice_lead) in the spec's voicing style."""

    def _keys_bars(self, **kw):
        s = spec(progression="i9 VImaj7 iv7 V7", **kw)
        keys = next(p for p in s["parts"] if p["role"] == "keys")
        notes = [n for n in song.part_notes(s, keys) if n.start < 8.0]     # the intro: no lift
        bars = {}
        for n in notes:
            bars.setdefault(int(n.start // 4), set()).add(n.pitch)
        return [sorted(v) for _, v in sorted(bars.items())]

    def test_close_by_default(self):
        # within an octave, or a 9th to escape a cluster (Hold On To Me, 2026-12-16)
        assert all(v[-1] - v[0] <= 14 for v in self._keys_bars())

    def test_open_spreads_past_an_octave(self):
        assert all(v[-1] - v[0] > 12 for v in self._keys_bars(voicing="open"))

    def test_nine_chords_keep_four_voices(self):
        assert all(len(v) <= 4 for v in self._keys_bars())


class TestBuild:
    def test_order_fallback_mix_and_report(self, tmp_path):
        fake = FakeLogic(fail_sounds={"Kit A"})
        r = run_build(tmp_path, fake)
        loads = [c[1] for c in fake.calls if c[0] == "load"]
        assert loads == [("Bass A", 1), ("Keys A", 2), ("Kit A", 3), ("Kit B", 3)]
        assert [c[1] for c in fake.calls if c[0] == "place"][0][-1] == 7      # hook starts at bar 7
        assert [c[1] for c in fake.calls if c[0] == "fader"] == [(1, -3.0), (2, -6.0), (4, -8.0)]
        assert [c[0] for c in fake.calls].count("surface") == 1     # D19: one connection for all
        assert [c[1][1] for c in fake.calls if c[0] == "verify"] == ["G minor"]
        bounce = next(c for c in fake.calls if c[0] == "bounce")
        assert bounce[2] == {"start_bar": 1, "end_bar": 11}
        assert r["ok"] is True and any("fell back" in w for w in r["warnings"])
        saved = json.loads((tmp_path / "out" / "report.json").read_text())
        assert saved["sounds"][2] == {"part": "Drums", "track": 3, "sound": "Kit B",
                                      "tried": ["Kit A: no Kit A"]}
        assert (tmp_path / "out" / "song.yaml").exists() and (tmp_path / "out" / "test-song.mid").exists()

    def test_faders_follow_visible_order_not_logic_numbers(self, tmp_path):
        # a closed DMD kit stack: Logic numbers the next track 28; it is the 4th mixer strip
        fake = FakeLogic()
        fake.header_numbers = [1, 2, 3, 28]
        fake.place_track = 28
        r = run_build(tmp_path, fake)
        assert [c[1] for c in fake.calls if c[0] == "fader"] == [(1, -3.0), (2, -6.0), (4, -8.0)]
        assert r["mix"][-1] == {"track": 28, "strip": 4, "db": -8, "shown_db": -8.0,
                                "readback_db": -8.0, "verified": True,
                                "applied": True, "retried": False}

    def test_faders_reach_strips_past_eight(self, tmp_path):
        # D0 banks: the surface reaches every strip, so a loop track on strip 10 gets its level
        fake = FakeLogic()
        fake.header_numbers = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        fake.place_track = 10
        r = run_build(tmp_path, fake)
        assert [c[1] for c in fake.calls if c[0] == "fader"][-1] == (10, -8.0)
        assert r["mix"][-1]["strip"] == 10
        assert not any("first 8 strips" in w for w in r["warnings"])

    def test_st_out_leaves_headroom_before_the_bounce(self, tmp_path):
        # rnb (Drummer Modern R&B) bounced at 0.0 dBFS and the other songs at -3.7 to -0.2: the
        # mix had no headroom (full suite 2026-12-11). One St Out move, in the same connection.
        fake = FakeLogic()
        r = run_build(tmp_path, fake)
        names = [c[0] for c in fake.calls]
        assert [c[1] for c in fake.calls if c[0] == "headroom"] == [(99, song.HEADROOM_DB)]
        assert song.HEADROOM_DB == -6.0
        assert names.count("surface") == 1
        assert names.index("headroom") > max(i for i, n in enumerate(names) if n == "fader")
        assert names.index("headroom") < names.index("bounce")
        assert r["headroom"] == {"strip": 99, "db": -6.0, "readback_db": -6.0, "verified": True,
                                 "applied": True}

    def test_markers_read_back_and_energy_rise_reported(self, tmp_path):
        fake = FakeLogic()
        r = run_build(tmp_path, fake)
        assert r["markers"]["passed"] is True
        assert [m["text"] for m in r["markers"]["expected"]] == ["Intro", "Verse", "Hook"]
        assert next(c for c in fake.calls if c[0] == "export")[1][1] == "all"
        energy = next(c for c in fake.calls if c[0] == "energy")
        assert energy[1][0] == ("audio", "x.wav") and energy[1][2] == ["intro", "verse", "hook"]
        assert r["energy"]["passed"] is True and r["ok"] is True

    def test_missing_marker_or_flat_hook_is_not_ok(self, tmp_path):
        r = run_build(tmp_path, FakeLogic(markers=[{"beat": 0.0, "text": "Intro"}]))
        assert r["markers"]["passed"] is False and r["markers"]["missing"] == ["Verse", "Hook"]
        assert r["ok"] is False
        r = run_build(tmp_path / "b", FakeLogic(rise=0.2))
        assert r["energy"]["passed"] is False and r["ok"] is False

    def test_failed_verify_is_not_ok(self, tmp_path):
        r = run_build(tmp_path, FakeLogic(verify_passed=False), mix=False, loops=False)
        assert r["ok"] is False and r["verify"]["failures"] == ["Bass: notes"]

    def test_refuses_with_open_documents(self, tmp_path):
        with pytest.raises(RuntimeError, match="Close the open"):
            run_build(tmp_path, FakeLogic(docs=[{"name": "Other"}]))

    def test_no_sound_loads_raises_with_reasons(self, tmp_path):
        with pytest.raises(RuntimeError, match="no sound loaded for Drums"):
            run_build(tmp_path, FakeLogic(fail_sounds={"Kit A", "Kit B"}))
        report = json.loads((tmp_path / "out" / "report.json").read_text())
        assert report["ok"] is False and "no sound loaded for Drums" in report["error"]
        assert [s["ok"] for s in report["steps"]][:3] == [True, True, True]


@pytest.mark.library
class TestBriefReal:
    """Every starter genre briefs to a valid spec with installed sounds (and no loop)."""

    @pytest.mark.parametrize("genre", ["boom-bap", "trap", "house", "techno", "lo-fi", "pop",
                                       "rock", "reggaeton", "rnb", "cinematic", "uk-garage", "drill",
                                       "afrobeats", "drum-and-bass", "jersey-club", "dancehall"])
    def test_brief(self, genre, tmp_path, monkeypatch):
        from cli_anything.logic_pro.core import drummer, genres
        from cli_anything.logic_pro.tests.test_drums import fake_performance
        monkeypatch.setattr(drummer, "performance", lambda style, tempo: fake_performance(style, tempo))
        s = song.brief(genre, length="short", seed=1)      # seed 1: every layer (LAYER_SETS)
        d = s["parts"][0]
        if d["source"] == "drummer":       # its kit is the style's own (catalogue)
            assert d["sound"][0] == drummer.default_kit(d["style"])
        song.validate(s)
        assert [p["role"] for p in s["parts"]][:3] == ["drums", "bass", "keys"]
        layers = [p["role"] for p in s["parts"][3:] if p["role"] in song.LAYER_ROLES]
        want = genres.load_profile(genre).get("layers", [])
        assert layers == want                                                         # H2
        fx = [p for p in s["parts"][3:] if p["role"] not in song.LAYER_ROLES]
        assert {p["role"] for p in fx} == {"fx"} and fx[0]["effect"] == "swell"     # D6
        assert all(p["sound"] for p in s["parts"])
        assert s["loops"] == []
        info = song.render(s, str(tmp_path / "s.mid"))
        assert info["bars"] == 24


class TestCollapseStacks:
    """bridge.collapse_track_stacks: scroll to the top, click each open stack's triangle."""

    def test_clicks_each_open_stack_until_none(self, monkeypatch):
        from cli_anything.logic_pro.utils import macos_bridge as bridge
        open_stacks = [["3\t941\t333\t22\t32"]]
        clicks, scripts = [], []

        def fake_run(script, *a, **k):
            scripts.append(script)
            if "AXDisclosureTriangle" in script:
                return "\n".join(open_stacks[0])
            return ""

        def fake_click(x, y):
            clicks.append((x, y))
            open_stacks[0] = []

        monkeypatch.setattr(bridge, "run_applescript", fake_run)
        monkeypatch.setattr(bridge, "logic_track_headers",
                            lambda: [{"index": i, "visible": True} for i in (1, 2, 3)])
        monkeypatch.setattr(bridge, "post_click", fake_click)
        monkeypatch.setattr(bridge, "require_no_alert", lambda: None)
        monkeypatch.setattr(bridge, "activate_logic", lambda: None)
        monkeypatch.setattr(bridge.time, "sleep", lambda s: None)
        assert bridge.collapse_track_stacks() == 1
        assert clicks == [(952.0, 349.0)]
        assert any("AXVerticalOrientation" in s for s in scripts)       # scrolled to the top first

    def test_nothing_open_touches_nothing(self, monkeypatch):
        from cli_anything.logic_pro.utils import macos_bridge as bridge
        monkeypatch.setattr(bridge, "run_applescript", lambda *a, **k: "")
        monkeypatch.setattr(bridge, "post_click", lambda *a: pytest.fail("clicked"))
        assert bridge.collapse_track_stacks() == 0

    def test_open_stack_out_of_view_refuses(self, monkeypatch):
        from cli_anything.logic_pro.utils import macos_bridge as bridge
        monkeypatch.setattr(bridge, "run_applescript",
                            lambda s, *a, **k: "40\t941\t2000\t22\t32" if "AXDisclosure" in s else "")
        monkeypatch.setattr(bridge, "logic_track_headers", lambda: [{"index": 40, "visible": False}])
        monkeypatch.setattr(bridge, "post_click", lambda *a: pytest.fail("clicked"))
        monkeypatch.setattr(bridge.time, "sleep", lambda s: None)
        with pytest.raises(RuntimeError, match="out of view"):
            bridge.collapse_track_stacks()
