"""X2, X3 (ROADMAP "Score correctness"): one reading of the key and of the kit for every part.

The expected notes are written out here and read back with mido from the exported file, so the
generator cannot vouch for itself."""
import mido
import pytest

from cli_anything.logic_pro.core import catalog, drummer, song

PLATINUM = {36: "Kick 1 - Platinum Cuts", 38: "Snare 1 - Platinum Cuts", 42: "Hi-Hat Closed 1",
            47: "Perc 2 - Platinum Cuts", 53: "Kick 2 - Platinum Cuts"}
RIDE_KIT = {36: "Kick 1 - Other", 38: "Snare 1 - Other", 53: "Ride Bell - Other"}


def onsets(path, track):
    """[(beat, pitch, velocity)] of the note-ons on ``track``."""
    mf = mido.MidiFile(str(path))
    t = next(t for t in mf.tracks if t.name == track)
    now, out = 0, []
    for m in t:
        now += m.time
        if m.type == "note_on" and m.velocity:
            out.append((now / mf.ticks_per_beat, m.note, m.velocity))
    return out


@pytest.fixture
def kits(monkeypatch):
    maps = {"Platinum Cuts": PLATINUM, "Ride Kit": RIDE_KIT}
    monkeypatch.setattr(catalog, "kit_pads", lambda name, db_path=None: maps.get(name))
    return maps


# ── X2: a key without a mode is major for every part ──────────────────────────────

class TestX2KeyMode:
    def _render(self, tmp_path, key, progression="I V vi IV"):
        spec = {"title": "x", "genre": "pop", "tempo": 90, "key": key, "seed": 1,
                "progression": progression, "sections": [{"name": "hook", "bars": 4}],
                "parts": [{"name": "Keys", "role": "keys", "sound": "Grand"},
                          {"name": "Motif", "role": "motif", "sound": "Bell"}]}
        out = tmp_path / f"{key}.mid"
        return out, song.render(spec, str(out))

    def test_a_bare_tonic_plays_the_major_third(self, tmp_path):
        bare, info = self._render(tmp_path, "C")
        major, _ = self._render(tmp_path, "C major")
        minor, _ = self._render(tmp_path, "C minor", "i v VI iv")
        at = lambda p: [n for b, n, _ in onsets(p, "Motif") if b == 0.75]
        assert at(major) == [76]         # E5
        assert at(bare) == [76]          # was 75, E flat, over a C major chord
        assert at(minor) == [75]
        assert bare.read_bytes() == major.read_bytes()
        assert any("'C'" in w and "C major" in w for w in info["warnings"])

    def test_a_named_mode_warns_of_nothing(self, tmp_path):
        assert self._render(tmp_path, "C major")[1]["warnings"] == []

    def test_borrowed_and_slash_chords_keep_their_notes(self, tmp_path):
        out, info = self._render(tmp_path, "C", "I/3 bVII iv V7")
        assert info["chords"] == ["C/E", "Bb", "Fm", "G7"]
        third = {n % 12 for b, n, _ in onsets(out, "Keys") if 8 <= b < 12}
        assert 8 in third                # the borrowed iv keeps its A flat


# ── X3: the kit says what a pad is, not General MIDI ──────────────────────────────

def _spec(kick=36, kit="Platinum Cuts", extra=(), bars=8, **drums):
    notes = [[b * 4 + s, 0.25, p, v] for b in range(8)
             for s, p, v in ((0.0, kick, 110), (2.0, 38, 110), (0.0, 42, 90), (1.0, 42, 90), *extra)]
    return {"title": "x", "genre": "trap", "tempo": 140, "key": "C minor", "seed": 1,
            "progression": "i VI", "rhythm_section": True, "sections": [{"name": "hook", "bars": bars}],
            "parts": [{"name": "Bass", "role": "bass", "sound": ["Deep 808 Bass"], "follow": "kick"},
                      {"name": "Drums", "role": "drums", "sound": [kit], "source": "drummer",
                       "style": "Modern Hip Hop", **drums,
                       "performance": {"style": "Modern Hip Hop", "tempo": 140.0, "bars": 8,
                                       "kit": kit, "notes": sorted(notes)}}]}


def _bass(tmp_path, spec, name="a"):
    song.render(spec, str(tmp_path / f"{name}.mid"))
    return [b for b, _, _ in onsets(tmp_path / f"{name}.mid", "Bass")]


class TestX3KitRoles:
    DOWNBEATS = [4.0 * b for b in range(8)]

    def test_the_808_follows_the_kits_second_kick(self, tmp_path, kits):
        assert _bass(tmp_path, _spec(36), "a") == self.DOWNBEATS
        assert _bass(tmp_path, _spec(53), "b") == self.DOWNBEATS     # was silent
        assert song.drum_stats(_spec(53))["sections"]["hook"]["kick_steps"] == [0]

    def test_a_kit_that_plays_no_kick_leaves_a_warning_not_a_silent_bass(self, tmp_path, kits):
        info = song.render(_spec(53, kit="Ride Kit"), str(tmp_path / "a.mid"))
        assert any("Bass" in w and "no kick" in w and "Ride Kit" in w for w in info["warnings"])
        assert song.render(_spec(53), str(tmp_path / "b.mid"))["warnings"] == []

    def test_the_same_pad_on_another_kit_is_a_ride(self, tmp_path, kits):
        assert _bass(tmp_path, _spec(53, kit="Ride Kit")) == []

    def test_without_a_pad_map_general_midi_decides(self, tmp_path, kits):
        assert _bass(tmp_path, _spec(36, kit="Portland"), "a") == self.DOWNBEATS
        assert _bass(tmp_path, _spec(53, kit="Portland"), "b") == []

    def test_a_kick_right_before_a_backbeat_stays_alone(self, tmp_path, kits):
        # 1.75 is closer to the snare at 2.0 than the 808 can let go: the kick plays, no 808
        assert _bass(tmp_path, _spec(53, extra=((1.75, 53, 100),))) == self.DOWNBEATS

    def test_the_808_lets_go_before_the_kits_second_snare(self, tmp_path, kits):
        kits["Platinum Cuts"] = {**PLATINUM, 52: "Snare 3 - Platinum Cuts"}
        spec = _spec(36)
        perf = spec["parts"][1]["performance"]
        perf["notes"] = [[s, l, 52 if p == 38 else p, v] for s, l, p, v in perf["notes"]]
        bass = song.part_notes(song.pin_performances(spec), spec["parts"][0])
        assert all(n.start % 4 + n.length <= 1.75 for n in bass)

    def test_a_side_stick_is_a_backbeat(self, tmp_path, kits):
        spec = _spec(36)
        perf = spec["parts"][1]["performance"]
        perf["notes"] = [[s, l, 37 if p == 38 else p, v] for s, l, p, v in perf["notes"]]
        bass = song.part_notes(spec, spec["parts"][0])
        assert all(n.start % 4 + n.length <= 1.75 for n in bass)

    def test_a_kick_only_break_keeps_the_second_kick(self, kits):
        spec = song.pin_performances(_spec(53))
        notes = [song.Note(0.0, 0.25, 53, 100), song.Note(1.0, 0.25, 42, 90)]
        kept = song._breaks(notes, {(0, 0): ("kick", 0.0)}, song.timeline(spec), True,
                            song.kit_roles(spec["parts"][1]))
        assert [n.pitch for n in kept] == [53]

    def test_the_song_keeps_its_kits_roles(self, tmp_path, kits):
        pinned = song.pin_performances(_spec(53))
        assert "pads" not in _spec(53)["parts"][1]
        song.save_spec(pinned, str(tmp_path / "song.yaml"))
        kits.clear()                                    # another Mac, or no catalogue
        assert _bass(tmp_path, song.load_spec(str(tmp_path / "song.yaml"))) == self.DOWNBEATS

    def test_another_kit_in_the_spec_is_read_again(self, kits):
        pinned = song.pin_performances(_spec(53))
        pinned["parts"][1]["sound"] = ["Ride Kit"]
        assert 53 not in song.kit_roles(song.pin_performances(pinned)["parts"][1]).kick

    def test_a_pad_with_no_role_is_reported(self, kits):
        assert song.drum_stats(_spec(36, extra=((3.0, 47, 80),)))["no_role"] == \
            {47: "Perc 2 - Platinum Cuts"}
        assert song.drum_stats(_spec(36))["no_role"] == {}

    def test_bad_pads_are_refused(self, kits):
        for bad in ({"kit": "Platinum Cuts", "names": {"x": "Kick"}}, [53],
                    {"kit": "Platinum Cuts", "names": {300: "Kick"}}):
            with pytest.raises(ValueError, match="pads"):
                song.validate(_spec(36, pads=bad))

    def test_a_fallback_kit_that_reads_a_pad_otherwise_is_named(self, kits):
        part = song.pin_performances(_spec(53))["parts"][1]
        assert song.pad_conflicts(part, "Ride Kit", {36, 38, 53}) == [
            "pad 53 is a kick on Platinum Cuts, a cymbal on Ride Kit"]
        assert song.pad_conflicts(part, "Platinum Cuts", {36, 38, 53}) == []
