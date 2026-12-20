"""H4: 808 glides and octave hops (2026-12-16). Probed in Logic first: overlapping notes never
glide (no portamento in any trap 808 patch), but pitch bend does, over a range per patch: 808
Bass, 808 Mutation Bass and Crushed 808 Bass +-2 semitones, Deep 808 Bass +-12, Chrome 808 Bass
+-48. A glide is a slide into the next note: the note starts bent to the previous pitch and
bends home over GLIDE_BEATS."""
import mido
import pytest

from cli_anything.logic_pro.core import drummer, genres, midi, song
from cli_anything.logic_pro.core.midi import Bend, Note
from cli_anything.logic_pro.tests.test_rhythm_section import _fake, _hook, _in, _part, trap_bar

TRAP_BASS = ["808 Bass", "Deep 808 Bass", "Chrome 808 Bass", "808 Mutation Bass", "Crushed 808 Bass"]


def _brief(monkeypatch, text="trap", bass=TRAP_BASS, **kw):
    _fake(monkeypatch, trap_bar)
    resolved = {"drums": ["Trap Heat"], "bass": bass, "keys": ["Studio Grand"],
                "lead": ["Lead A"], "pad": ["Pad A"]}
    monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
        p: {"resolved": [{"name": n} for n in names]} for p, names in resolved.items()}})
    monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
    return song.brief(text, **kw)


class TestBendRange:
    def test_measured_ranges(self):
        assert song.BEND_RANGE["808 Bass"] == 2 and song.BEND_RANGE["Deep 808 Bass"] == 12
        assert song.BEND_RANGE["Chrome 808 Bass"] == 48


class TestMidiBend:
    def test_a_bend_is_written_as_pitchwheel_before_its_note(self, tmp_path):
        mf = midi.build_midi([[Note(1.0, 1.0, 36, 100)]], tempo_bpm=120,
                             controls=[[Bend(1.0, -4096), Bend(1.25, 0)]])
        path = tmp_path / "b.mid"
        mf.save(path)
        msgs, now = [], 0
        for m in mido.MidiFile(path).tracks[-1]:
            now += m.time
            if m.type in ("pitchwheel", "note_on"):
                msgs.append((now, m.type, getattr(m, "pitch", None)))
        assert msgs == [(midi.PPQ, "pitchwheel", -4096), (midi.PPQ, "note_on", None),
                        (round(1.25 * midi.PPQ), "pitchwheel", 0)]

    def test_a_bend_out_of_range_is_refused(self):
        with pytest.raises(ValueError, match="bend"):
            midi.build_midi([[Note(0, 1, 36, 100)]], controls=[[Bend(0.0, 9000)]])


class TestGlideBends:
    def test_a_note_slides_in_from_the_previous_pitch(self):
        notes = [Note(0.0, 0.9, 36, 100), Note(1.0, 0.9, 41, 100)]
        bends = song.glide_bends(notes, 12)
        assert bends[0] == Bend(1.0, round(-5 / 12 * 8192))
        assert bends[-1] == Bend(1.0 + song.GLIDE_BEATS, 0)
        values = [b.value for b in bends]
        assert values == sorted(values)          # up to the note, smoothly

    def test_no_glide_past_the_patch_range_or_across_a_gap(self):
        assert song.glide_bends([Note(0.0, 0.9, 36, 100), Note(1.0, 0.9, 41, 100)], 2) == []
        # Slide Away (2026-12-16): the trap 808 lets go before each clap, so most chord changes
        # come 2-3 beats after the last note; a slide reaches back a bar, not further
        assert song.glide_bends([Note(0.0, 0.5, 36, 100), Note(3.0, 0.9, 38, 100)], 12) != []
        assert song.glide_bends([Note(0.0, 0.5, 36, 100), Note(4.75, 0.9, 38, 100)], 12) == []
        assert song.glide_bends([Note(0.0, 0.9, 36, 100), Note(1.0, 0.9, 36, 100)], 12) == []

    def test_an_octave_slide_down_stays_in_the_wheel(self):
        bends = song.glide_bends([Note(0.0, 0.9, 48, 100), Note(1.0, 0.9, 36, 100)], 12)
        assert bends[0] == Bend(1.0, 8191)


class TestBrief:
    def test_trap_glides_on_an_808_with_room(self, monkeypatch):
        for seed in range(1, 11):
            s = _brief(monkeypatch, seed=seed)
            bass = _part(s, "bass")
            assert s["glides"] is True
            ranges = {song.BEND_RANGE[n] for n in bass["sound"]}
            # every fallback slides the same distance as the first choice
            assert len(ranges) == 1 and ranges.pop() >= song.GLIDE_MIN_RANGE, bass["sound"]
            song.validate(s)

    def test_no_glides_without_a_measured_808(self, monkeypatch):
        s = _brief(monkeypatch, bass=["Bass A", "Bass B"], seed=1)
        assert "glides" not in s and any("glide" in w for w in s["warnings"])

    def test_glides_need_a_rhythm_section(self, monkeypatch):
        s = _brief(monkeypatch, seed=1)
        s.pop("rhythm_section")
        with pytest.raises(ValueError, match="glides"):
            song.validate(s)


class TestPartBends:
    def test_the_hook_808_hops_an_octave_and_slides(self, monkeypatch):
        s = _brief(monkeypatch, seed=1)
        bass = _part(s, "bass")
        hook = _hook(s)
        notes = _in(song.part_notes(s, bass), hook)
        pitches = {n.pitch for n in notes}
        assert any(p + 12 in pitches for p in pitches), sorted(pitches)   # an octave hop
        bends = song.part_bends(s, bass)
        rng = song.BEND_RANGE[song._sounds(bass)[0]]
        assert bends and bends == song.glide_bends(song.part_notes(s, bass), rng)
        # every slide lands home: the wheel is at 0 at the end of each glide
        assert bends[-1].value == 0

    def test_no_bends_without_glides(self, monkeypatch):
        s = _brief(monkeypatch, seed=1)
        s.pop("glides")
        bass = _part(s, "bass")
        assert song.part_bends(s, bass) == []
        hook = _hook(s)
        pitches = {n.pitch for n in _in(song.part_notes(s, bass), hook)}
        assert not any(p + 12 in pitches for p in pitches)   # no hops either: as before
