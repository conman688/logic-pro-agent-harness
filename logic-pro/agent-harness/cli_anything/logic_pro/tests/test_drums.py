"""D18: drum sources per part (grid, pattern, drummer), more grids, section feel, beat stats."""

from __future__ import annotations

import copy

import mido
import pytest

from cli_anything.logic_pro.core import drummer, song, tracks
from cli_anything.logic_pro.core.analysis import DRUM_CLASSES
from cli_anything.logic_pro.core.midi import Note

NEW_GRIDS = ("uk-garage", "drill", "afrobeats", "drum-and-bass", "jersey-club", "dancehall",
             "neo-soul")

SPEC = {
    "title": "Drum Test", "genre": "rnb", "tempo": 90.0, "key": "A minor",
    "time_signature": "4/4", "swing": 50.0, "seed": 1, "progression": "i7 iv7",
    "sections": [{"name": "intro", "bars": 2}, {"name": "verse", "bars": 8},
                 {"name": "hook", "bars": 8}, {"name": "outro", "bars": 4}],
    "parts": [{"name": "Drums", "role": "drums", "sound": "Kit", "play": ["verse", "hook", "outro"]},
              {"name": "Bass", "role": "bass", "sound": "Bass", "play": ["verse", "hook"]},
              {"name": "Keys", "role": "keys", "sound": "Keys", "play": "all"}],
    "loops": [], "mix": {},
}


def spec(**drums):
    s = copy.deepcopy(SPEC)
    s["parts"][0].update(drums)
    return s


# A Drummer performance like the one measured on Logic 12.4 (Modern R&B, 2026-12-11): side stick
# (37) backbeat, ghost side sticks, 8th hats with soft offbeats, an open hat in even bars.
def fake_performance(style="Modern R&B", tempo=90.0) -> dict:
    notes = []
    for bar in range(8):
        at = bar * 4.0
        notes += [Note(at + 0.02, 0.25, 36, 112), Note(at + 1.77, 0.25, 36, 82),
                  Note(at + 2.5, 0.25, 36, 110), Note(at + 1.0, 0.25, 37, 110),
                  Note(at + 3.0, 0.25, 37, 116), Note(at + 0.27, 0.25, 37, 24)]
        notes += [Note(at + k * 0.5, 0.25, 42, 95 if k % 2 == 0 else 40) for k in range(8)]
        if bar % 2:
            notes.append(Note(at + 3.5, 0.25, 46, 100))
    return {"style": style, "tempo": tempo, "bars": 8, "kit": "Slow Jam",
            "notes": [[n.start, n.length, n.pitch, n.velocity] for n in notes]}


@pytest.fixture
def perf(monkeypatch):
    monkeypatch.setattr(drummer, "performance", lambda style, tempo: fake_performance(style, tempo))


class TestDrummerStyles:
    def test_styles_measured_on_logic_12_4(self):
        assert len(drummer.DRUMMER_STYLES) == 30
        for s in ("Pop Rock", "Modern R&B", "Neo Soul", "Boom Bap", "Trap", "Tech House"):
            assert s in drummer.DRUMMER_STYLES
        for percussion in ("Latin", "Pop", "Songwriter"):      # Percussionist styles
            assert percussion not in drummer.DRUMMER_STYLES

    def test_add_drummer_with_style_picks_it_and_reads_it_back(self, monkeypatch):
        calls = []
        headers = [{"name": "Studio Grand", "index": 1}]
        state = {"style": "Pop Rock"}

        def sheet(op, arg=None):
            calls.append((op, arg))
            if op == "open":
                return True
            if op == "style":
                state["style"] = arg
            if op == "details":
                return {"style_label": "Drummer Style:", "style": state["style"], "default_chords": None}
            if op == "create":
                headers.insert(0, {"name": "Slow Jam", "index": 1})
                headers[1]["index"] = 2
            return None

        monkeypatch.setattr(tracks.project_mod, "_require_document", lambda s: {})
        monkeypatch.setattr(tracks, "ensure_menu_enabled", lambda *a: None)
        monkeypatch.setattr(tracks.bridge, "trigger_menu", lambda *a, **k: calls.append(("menu", a)))
        monkeypatch.setattr(tracks, "_sheet", sheet)
        monkeypatch.setattr(tracks.bridge, "logic_track_headers", lambda: list(headers))
        monkeypatch.setattr(tracks.time, "sleep", lambda s: None)
        session = type("S", (), {"state": {}, "update": lambda self, *a, **k: None})()
        out = tracks.add_session_player(session, "drummer", style="Modern R&B")
        assert ("style", "Modern R&B") in calls
        assert calls.index(("style", "Modern R&B")) < calls.index(("create", None))
        assert out["style"] == "Modern R&B" and out["track"]["name"] == "Slow Jam"

    def test_unknown_style_is_refused_before_logic_is_touched(self, monkeypatch):
        monkeypatch.setattr(tracks.bridge, "trigger_menu",
                            lambda *a, **k: pytest.fail("menu opened for a bad style"))
        monkeypatch.setattr(tracks.project_mod, "_require_document", lambda s: {})
        with pytest.raises(ValueError, match="Drummer style"):
            tracks.add_session_player(object(), "drummer", style="Polka Drummer")


class TestDrummerCache:
    def test_from_midi_reads_the_drummer_track_in_beats(self, tmp_path):
        mf = mido.MidiFile(ticks_per_beat=960)
        mf.tracks.append(mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=666667)]))
        t = mido.MidiTrack([mido.MetaMessage("track_name", name="Drummer - Modern R&B")])
        t += [mido.Message("note_on", note=36, velocity=114, time=19),
              mido.Message("note_off", note=36, velocity=0, time=240),
              mido.Message("note_on", note=37, velocity=106, time=701),
              mido.Message("note_off", note=37, velocity=0, time=240)]
        mf.tracks.append(t)
        other = mido.MidiTrack([mido.MetaMessage("track_name", name="Track 1"),
                                mido.Message("note_on", note=60, velocity=90, time=0),
                                mido.Message("note_off", note=60, velocity=0, time=960)])
        mf.tracks.append(other)
        path = tmp_path / "d.mid"
        mf.save(path)
        p = drummer.from_midi(str(path), "Modern R&B", 90.0)
        assert p["style"] == "Modern R&B" and p["bars"] == 8
        assert [(round(s, 2), pitch, v) for s, _l, pitch, v in p["notes"]] == [(0.02, 36, 114), (1.0, 37, 106)]

    def test_from_midi_without_a_drummer_track(self, tmp_path):
        mf = mido.MidiFile(ticks_per_beat=960)
        mf.tracks.append(mido.MidiTrack([mido.MetaMessage("track_name", name="Track 1")]))
        mf.save(tmp_path / "e.mid")
        with pytest.raises(LookupError, match="Drummer"):
            drummer.from_midi(str(tmp_path / "e.mid"), "Trap", 140.0)

    def test_cache_round_trip_and_miss(self, tmp_path, monkeypatch):
        monkeypatch.setattr(drummer, "cache_dir", lambda: tmp_path)
        with pytest.raises(LookupError, match="song drummer"):
            drummer.performance("Modern R&B", 90.0)
        drummer.save(fake_performance())
        p = drummer.performance("Modern R&B", 90.0)
        assert p["kit"] == "Slow Jam" and len(p["notes"]) == len(fake_performance()["notes"])
        assert drummer.cached("Modern R&B", 90.0) and not drummer.cached("Modern R&B", 91.0)

    def test_harvest_saves_the_scratch_project_before_the_export(self, tmp_path, monkeypatch):
        # E1 test songs (2026-12-12): with Logic's File menu stale (hazard 16) the MIDI export's
        # recovery relaunches Logic only for one *saved* document; the unsaved scratch project
        # made it refuse, so every song with an uncached Drummer style failed.
        from cli_anything.logic_pro.core import midi as midi_mod
        from cli_anything.logic_pro.core import project as project_mod
        calls = []
        monkeypatch.setattr(drummer, "cache_dir", lambda: tmp_path)
        monkeypatch.setattr(project_mod, "list_documents", lambda: [])
        monkeypatch.setattr(project_mod, "new_project", lambda s, p, t: calls.append("new"))
        monkeypatch.setattr(project_mod, "save_project", lambda s, *a, **k: calls.append("save"))
        monkeypatch.setattr(project_mod, "close_project",
                            lambda s, save=False, discard=False, path=None: calls.append(
                                f"close discard={discard} {path.endswith('harvest.logicx')}"))
        monkeypatch.setattr(tracks, "add_session_player",
                            lambda s, kind, style, timeout: {"track": {"logic_index": 1,
                                                                       "name": "Slow Jam"}})
        monkeypatch.setattr(tracks, "session_player_to_midi", lambda s, i, timeout: None)
        monkeypatch.setattr(midi_mod, "export_midi", lambda s, p, w: calls.append("export"))
        monkeypatch.setattr(drummer, "from_midi", lambda *a, **k: fake_performance())
        drummer.harvest(None, "Modern R&B", 90.0)
        assert calls == ["new", "save", "export", "close discard=True True"]


class TestGrids:
    @pytest.mark.parametrize("genre", NEW_GRIDS)
    def test_new_grid_genres(self, genre):
        assert genre in song.GROOVES

    @pytest.mark.parametrize("genre", sorted(song.GROOVES))
    def test_every_grid_varies_within_four_bars(self, genre):
        bars = [sorted((n.start, n.pitch, n.velocity) for n in song.drum_bar(genre, b, fill=False))
                for b in range(4)]
        assert len({tuple(b) for b in bars}) >= 2, genre

    @pytest.mark.parametrize("genre", sorted(song.GROOVES))
    def test_every_grid_hook_is_busier_than_its_verse(self, genre):
        s = spec(source="grid", style=genre)
        st = song.drum_stats(s)["sections"]
        assert st["hook"]["hats_per_bar"] > st["verse"]["hats_per_bar"], genre

    def test_grids_differ_measurably(self):
        kicks = {g: tuple(song.drum_stats(spec(source="grid", style=g))["sections"]["hook"]["kick_steps"])
                 for g in song.GROOVES}
        assert len(set(kicks.values())) >= len(kicks) - 2     # house/techno may share four-on-the-floor

    def test_triplet_roll(self):
        notes = song.drum_bar("drill", 1, fill=False)
        hats = sorted(n.start for n in notes if n.pitch == 42)
        gaps = {round(b - a, 3) for a, b in zip(hats, hats[1:])}
        assert round(0.25 / 3, 3) in gaps          # 't' = three 1/48 hits in one 1/16 step


class TestSections:
    def test_fill_at_the_end_of_a_section_before_a_quiet_one(self):
        st = song.drum_stats(spec(source="grid", style="boom-bap"))
        assert st["sections"]["hook"]["fill_bars"] == [8]    # hook bar 8, then the outro

    def test_verse_drops_ghosts_and_open_hats(self, perf):
        s = spec(source="drummer", style="Modern R&B")
        notes = song.part_notes(s, s["parts"][0])
        verse = [n for n in notes if 8.0 <= n.start < 40.0]
        hook = [n for n in notes if 40.0 <= n.start < 72.0]
        assert not any(n.pitch == 46 for n in verse) and any(n.pitch == 46 for n in hook)
        assert min(n.velocity for n in hook if n.pitch == 37) < 40          # ghosts in the hook
        assert all(n.velocity >= 40 for n in verse if n.pitch == 37)

    def test_drummer_source_changes_between_verse_and_hook(self, perf):
        st = song.drum_stats(spec(source="drummer", style="Modern R&B"))
        v, h = st["sections"]["verse"], st["sections"]["hook"]
        assert st["source"] == "drummer" and st["style"] == "Modern R&B"
        assert h["hats_per_bar"] > v["hats_per_bar"] and h["ghosts_per_bar"] > v["ghosts_per_bar"]

    def test_drummer_keeps_its_own_timing(self, perf):
        s = spec(source="drummer", style="Modern R&B")
        s["swing"] = 60.0
        notes = song.part_notes(s, s["parts"][0])
        kicks = sorted(round(n.start - 40.0, 2) for n in notes if n.pitch == 36 and 40.0 <= n.start < 44.0)
        assert kicks == [0.02, 1.77, 2.5]

    def test_pattern_source_loops_the_pattern(self, monkeypatch):
        from cli_anything.logic_pro.core import patterns
        bar = [Note(0.0, 0.25, 36, 110), Note(1.0, 0.25, 38, 105), Note(0.5, 0.25, 42, 90),
               Note(1.5, 0.25, 42, 90), Note(2.5, 0.25, 42, 45), Note(3.0, 0.25, 38, 100),
               Note(4.0, 0.25, 36, 110), Note(5.0, 0.25, 38, 100), Note(6.5, 0.25, 46, 90)]
        monkeypatch.setattr(patterns, "resolve_pattern",
                            lambda name: type("P", (), {"loop_beats": 8.0, "is_drums": True})())
        monkeypatch.setattr(patterns, "render_pattern", lambda p, **k: (list(bar), {}))
        s = spec(source="pattern", style="Slow Jam")
        notes = song.part_notes(s, s["parts"][0])
        hook = sorted((round(n.start - 40.0, 2), n.pitch) for n in notes if 40.0 <= n.start < 48.0)
        assert (0.0, 36) in hook and (4.0, 36) in hook and (6.5, 46) in hook


class TestStats:
    def test_stats_shape(self):
        st = song.drum_stats(spec(source="grid", style="trap"))
        h = st["sections"]["hook"]
        assert set(h) >= {"bars", "kick_steps", "hats_per_bar", "ghosts_per_bar", "swing", "fill_bars"}
        assert all(0 <= k < 16 for k in h["kick_steps"])

    def test_swing_is_measured(self):
        s = spec(source="grid", style="boom-bap")
        s["swing"] = 60.0
        assert song.drum_stats(s)["sections"]["hook"]["swing"] >= 58


class TestValidate:
    def test_sources(self, perf):
        song.validate(spec(source="drummer", style="Neo Soul"))
        song.validate(spec(source="grid", style="drill"))
        song.validate(spec())                                   # grid of the genre by default
        with pytest.raises(ValueError, match="source"):
            song.validate(spec(source="loop"))
        with pytest.raises(ValueError, match="Drummer style"):
            song.validate(spec(source="drummer", style="Polka"))
        with pytest.raises(ValueError, match="grid style"):
            song.validate(spec(source="grid", style="polka"))
        with pytest.raises(ValueError, match="pattern"):
            song.validate(spec(source="pattern"))


class TestBriefChoosesSource:
    def _brief(self, monkeypatch, text):
        from cli_anything.logic_pro.core import genres
        monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
            p: {"resolved": [{"name": f"{p} A"}]} for p in ("drums", "bass", "keys")}})
        monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
        return next(p for p in song.brief(text, length="short", seed=1)["parts"] if p["role"] == "drums")

    def test_rnb_gets_the_drummer(self, monkeypatch):
        d = self._brief(monkeypatch, "r&b, 90, A minor")
        assert (d["source"], d["style"]) == ("drummer", "Modern R&B")
        assert d["sound"][0] == "Modern R&B Kit"

    def test_a_style_named_in_the_brief_wins(self, monkeypatch):
        d = self._brief(monkeypatch, "neo soul 88")
        assert (d["source"], d["style"]) == ("drummer", "Neo Soul")

    def test_hip_hop_and_electronic_are_genres(self, monkeypatch):
        assert self._brief(monkeypatch, "hip hop")["style"] == "Boom Bap"
        assert self._brief(monkeypatch, "electronic 124")["source"] == "drummer"

    def test_programmed_forces_the_grid(self, monkeypatch):
        d = self._brief(monkeypatch, "programmed r&b")
        assert (d["source"], d["style"]) == ("grid", "rnb")

    def test_new_genre_without_a_drummer_style_gets_its_grid(self, monkeypatch):
        d = self._brief(monkeypatch, "uk garage 132")
        assert (d["source"], d["style"]) == ("grid", "uk-garage")


class TestBuild:
    def _build(self, tmp_path, monkeypatch, cached):
        from unittest import mock

        from cli_anything.logic_pro.tests.test_song import FakeLogic
        fake = FakeLogic()
        harvested = []
        store = {}
        if cached:
            store[("Modern R&B", 88.0)] = fake_performance(tempo=88.0)

        def harvest(session, style, tempo, **kw):
            harvested.append((style, tempo))
            store[(style, tempo)] = fake_performance(style, tempo)
            return store[(style, tempo)]

        def performance(style, tempo):
            if (style, tempo) not in store:
                raise LookupError("no Drummer performance")
            return store[(style, tempo)]

        monkeypatch.setattr(drummer, "harvest", harvest)
        monkeypatch.setattr(drummer, "performance", performance)
        monkeypatch.setattr(drummer, "cached", lambda style, tempo: (style, tempo) in store)
        from cli_anything.logic_pro.tests.test_song import spec as song_spec
        s = song_spec()
        s["parts"][0].update(source="drummer", style="Modern R&B")
        patches = fake.patches()
        for p in patches:
            p.start()
        try:
            report = song.build(mock.Mock(), s, str(tmp_path / "out"))
        finally:
            for p in patches:
                p.stop()
        return report, harvested

    def test_an_uncached_drummer_is_recorded_before_the_song(self, tmp_path, monkeypatch):
        report, harvested = self._build(tmp_path, monkeypatch, cached=False)
        assert harvested == [("Modern R&B", 88.0)]
        # octave probes (fake: role norm) come first; see test_octave.py
        names = [s["step"] for s in report["steps"] if not s["step"].startswith("measure ")]
        assert names[0] == "record Drummer Modern R&B at 88 BPM" and names[1] == "render MIDI"
        assert report["drums"]["source"] == "drummer"
        assert report["drums"]["sections"]["hook"]["hats_per_bar"] > report["drums"]["sections"]["verse"]["hats_per_bar"]

    def test_a_cached_drummer_is_reused(self, tmp_path, monkeypatch):
        report, harvested = self._build(tmp_path, monkeypatch, cached=True)
        steps = [s["step"] for s in report["steps"] if not s["step"].startswith("measure ")]
        assert harvested == [] and steps[0] == "render MIDI"


class TestCli:
    def test_song_drums_prints_stats(self, tmp_path):
        import json

        import yaml
        from click.testing import CliRunner

        from cli_anything.logic_pro.logic_pro_cli import cli
        path = tmp_path / "song.yaml"
        path.write_text(yaml.safe_dump(spec(source="grid", style="drill")))
        r = CliRunner().invoke(cli, ["--json", "song", "drums", str(path)])
        assert r.exit_code == 0, r.output
        out = json.loads(r.output)
        assert out["style"] == "drill" and "hook" in out["sections"]

    def test_track_session_player_style_option(self, monkeypatch):
        import json

        from click.testing import CliRunner

        from cli_anything.logic_pro.logic_pro_cli import cli
        seen = {}
        monkeypatch.setattr(tracks, "add_session_player",
                            lambda session, player, default_chords=False, style=None:
                            seen.update(player=player, style=style) or {"player": player, "style": style,
                                                                       "track": {"logic_index": 1}})
        r = CliRunner().invoke(cli, ["--json", "track", "session-player", "drummer", "--style", "Trap"])
        assert r.exit_code == 0, r.output
        assert seen == {"player": "drummer", "style": "Trap"}
        assert json.loads(r.output)["style"] == "Trap"


class TestSongBugs:
    """Found by the D18 test songs (2026-12-11)."""

    def test_a_crash_on_a_kick_is_kept_from_a_drummer_source(self, monkeypatch):
        # Trap's and SoCal's Drummer crash on each 8-bar loop's downbeat, on the kick. D18 dropped
        # them (verify cannot isolate such a cymbal); H4 keeps them: verify says "inconclusive",
        # the music is not changed for the check
        p = fake_performance("Trap", 146.0)
        p["notes"] += [[0.01, 0.5, 49, 120], [2.0, 0.5, 57, 110], [10.75, 0.5, 49, 100],
                       [0.02, 0.25, 51, 90]]
        monkeypatch.setattr(drummer, "performance", lambda style, tempo: p)
        bars = song.drum_source_bars(spec(source="drummer", style="Trap"), {"source": "drummer",
                                                                            "style": "Trap"})
        crashes = [(b, n.start) for b, bar in enumerate(bars) for n in bar if n.pitch in (49, 57)]
        assert crashes == [(0, 0.01), (0, 2.0), (2, 2.75)]
        assert any(n.pitch == 51 for n in bars[0])          # a ride keeps time: kept

    @pytest.mark.parametrize("genre", [g for g, rows in song.GROOVES.items() if "tom" in rows])
    def test_grid_toms_never_sit_on_a_fill_or_build_snare(self, genre):
        # cinematic's toms were in its 4th bar, which is always a fill or build bar: every tom hit
        # was buried in the snare roll, so verify heard no tom (full suite 2026-12-11)
        s = song.validate(spec(source="grid", style=genre))
        part = next(p for p in s["parts"] if p["role"] == "drums")
        notes = song.part_notes(s, part)
        snares = [n.start for n in notes if n.pitch in song.SNARE_PITCHES]
        toms = [n.start for n in notes if n.pitch == song.DRUM["tom"]]
        assert toms
        assert not [t for t in toms if any(abs(t - x) <= 0.05 for x in snares)]

    def test_verse_keeps_open_hats_as_closed_ones(self):
        # Modern House's Drummer plays its offbeat hats open (Night Shift's verse had 0 hats)
        bar = [Note(0.0, 0.25, 36, 110), Note(1.0, 0.25, 36, 110), Note(1.0, 0.25, 39, 100)]
        bar += [Note(k + 0.5, 0.25, 46, 95) for k in range(4)]
        verse = song.section_feel(bar, lift=False)
        assert sorted(n.start for n in verse if n.pitch == 42) == [0.5, 1.5, 2.5, 3.5]
        assert not any(n.pitch == 46 for n in verse)

    def test_deep_groove_synth_bass_is_written_two_octaves_up(self, monkeypatch):
        # Two Step Lights: every bass note sounded 24 semitones below the written one (measured)
        assert song.SOUNDING_SHIFT["Deep Groove Synth Bass"] == -24

        from cli_anything.logic_pro.core import genres
        monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
            "drums": {"resolved": [{"name": "House Heads"}]},
            "bass": {"resolved": [{"name": "Deep Groove Synth Bass"}, {"name": "Cloud Bass"}]},
            "keys": {"resolved": [{"name": "House Chords"}]}}})
        bass = next(p for p in song.brief("uk garage 132", length="short")["parts"] if p["role"] == "bass")
        assert bass["sound"] == ["Deep Groove Synth Bass"] and bass["transpose"] == 12

    def test_agile_synth_bass_is_written_two_octaves_up(self):
        # Hold On To Me (2026-12-16), the user: "wayyyyy too low". Written C2 sounded ~16 Hz;
        # energy on the harmonics 0.95 at -24, 0.71 at -12, 0.33 as written (60 notes)
        assert song.SOUNDING_SHIFT["Agile Synth Bass"] == -24
