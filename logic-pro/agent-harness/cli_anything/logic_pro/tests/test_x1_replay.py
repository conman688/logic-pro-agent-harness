"""X1 batch 4 (C17, C18): a song keeps its drum performance, and measured octaves survive."""
import copy
import hashlib
import json
import threading

import mido
import pytest
import yaml

from cli_anything.logic_pro.core import drummer, octave, song


def _perf(kick=36, style="Trap", tempo=140.0):
    notes = [[b * 4 + s, 0.25, p, v] for b in range(8)
             for s, p, v in ((0.0, kick, 90), (1.02, 42, 70), (2.0, 38, 100))]
    return {"style": style, "tempo": tempo, "bars": 8, "kit": "Trap Heat",
            "track": f"Drummer - {style}", "notes": notes}


def _spec():
    return {"title": "Recall", "genre": "trap", "tempo": 140, "key": "A minor", "seed": 1,
            "progression": "i VI", "rhythm_section": True,
            "sections": [{"name": "verse", "bars": 4}, {"name": "hook", "bars": 8}],
            "parts": [{"name": "Bass", "role": "bass", "sound": ["Deep 808 Bass"], "follow": "kick"},
                      {"name": "Drums", "role": "drums", "sound": ["Trap Heat"],
                       "source": "drummer", "style": "Trap"}]}


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(drummer, "cache_dir", lambda: tmp_path / "drummer")
    return tmp_path


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ── C17: the performance belongs to the song ──────────────────────────────────────

class TestC17PinnedPerformance:
    def test_a_saved_song_replays_after_the_cache_changes(self, cache):
        drummer.save(_perf(36))
        pinned = song.pin_performances(_spec())
        song.save_spec(pinned, str(cache / "song.yaml"))
        song.render(song.load_spec(str(cache / "song.yaml")), str(cache / "a.mid"))
        drummer.save(_perf(38))                                  # a re-recorded groove
        song.render(song.load_spec(str(cache / "song.yaml")), str(cache / "b.mid"))
        assert _sha(cache / "a.mid") == _sha(cache / "b.mid")
        song.render(_spec(), str(cache / "c.mid"))               # unpinned: the new groove
        assert _sha(cache / "c.mid") != _sha(cache / "a.mid")

    def test_a_saved_song_needs_no_cache(self, cache):
        drummer.save(_perf())
        pinned = song.pin_performances(_spec())
        drummer._path("Trap", 140.0).unlink()
        song.render(pinned, str(cache / "a.mid"))
        with pytest.raises(LookupError, match="record it first"):
            song.render(_spec(), str(cache / "b.mid"))

    def test_one_render_reads_the_performance_once(self, cache, monkeypatch):
        reads = []

        def changing(style, tempo):      # the cache is replaced between reads
            reads.append(style)
            return _perf(36 if len(reads) == 1 else 35)
        monkeypatch.setattr(drummer, "performance", changing)
        song.render(_spec(), str(cache / "a.mid"))
        assert len(reads) == 1

    def test_pinning_leaves_the_callers_spec_alone_and_keeps_a_pin(self, cache):
        drummer.save(_perf(36))
        s = _spec()
        pinned = song.pin_performances(s)
        assert "performance" not in s["parts"][1]
        drummer.save(_perf(38))
        assert song.pin_performances(pinned)["parts"][1]["performance"] == \
            pinned["parts"][1]["performance"]

    def test_the_build_writes_the_performance_into_song_yaml(self, cache):
        from unittest import mock
        from cli_anything.logic_pro.tests.test_song import FakeLogic
        drummer.save(_perf())
        s = _spec()
        fake = FakeLogic(markers=[{"beat": m["beat"], "text": m["text"]}
                                  for m in song.section_markers(s)])
        fake.header_numbers = [1, 2]
        patches = fake.patches()
        for p in patches:
            p.start()
        try:
            song.build(mock.Mock(), s, str(cache / "out"), bounce=False, verify=False, mix=False)
        finally:
            for p in patches:
                p.stop()
        text = (cache / "out" / "song.yaml").read_text()
        saved = yaml.safe_load(text)["parts"][1]["performance"]
        assert saved["notes"] == _perf()["notes"] and saved["style"] == "Trap"
        assert len(text.splitlines()) < 80                       # notes inline, not a line each

    @pytest.mark.parametrize("change,match", [
        ({"style": "Boom Bap"}, "Boom Bap"), ({"tempo": 150.0}, "150"), ({"notes": []}, "notes"),
        ({"bars": 0}, "bars"), ({"notes": [[0.0, 0.25, 200, 90]]}, "note"),
        ({"notes": [[0.0, 0.0, 36, 90]]}, "note"), ({"notes": [[0.0, 0.25, 36]]}, "note"),
        ({"notes": [[float("nan"), 0.25, 36, 90]]}, "note"), ({"notes": "x"}, "note"),
    ])
    def test_a_wrong_performance_is_refused(self, cache, change, match):
        s = _spec()
        s["parts"][1]["performance"] = {**_perf(), **change}
        with pytest.raises(ValueError, match=match):
            song.validate(s)
        path = drummer._path("Trap", 140.0)                      # and from the cache
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**_perf(), **change}))
        with pytest.raises(ValueError, match=match):
            drummer.performance("Trap", 140.0)

    def test_close_tempos_do_not_share_a_recording(self, cache):
        assert drummer._path("Trap", 120.0001) != drummer._path("Trap", 120.0002)
        assert drummer._path("Trap", 140.0).name == "trap-140.json"      # existing files found
        assert drummer._path("Trap", 92.5).name == "trap-92.5.json"

    def test_another_styles_track_is_refused(self, tmp_path):
        mf = mido.MidiFile(ticks_per_beat=480)
        mf.tracks.append(mido.MidiTrack([
            mido.MetaMessage("track_name", name="Drummer - Boom Bap"),
            mido.Message("note_on", note=36, velocity=90, time=0),
            mido.Message("note_off", note=36, velocity=0, time=120)]))
        mf.save(tmp_path / "d.mid")
        with pytest.raises(LookupError, match="Boom Bap"):
            drummer.from_midi(str(tmp_path / "d.mid"), "Trap", 140.0)


# ── C18: measured octaves survive a second writer and a damaged file ──────────────

@pytest.fixture
def shifts(tmp_path, monkeypatch):
    path = tmp_path / "sound_shifts.json"
    monkeypatch.setattr(octave, "cache_path", lambda: path)
    return path


class TestC18SoundShifts:
    def test_two_writers_keep_both_measurements(self, shifts, monkeypatch):
        real, gate = octave._read, threading.Barrier(2)

        def slow_read():
            data = real()
            try:
                gate.wait(timeout=0.4)       # both writers hold what they read, if they can
            except threading.BrokenBarrierError:
                pass
            return data
        monkeypatch.setattr(octave, "_read", slow_read)
        errors = []

        def write(name):
            try:
                octave.save(name, -12, 36, 24.0)
            except Exception as exc:
                errors.append(exc)
        ts = [threading.Thread(target=write, args=(n,)) for n in ("Patch A", "Patch B")]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert not errors and set(json.loads(shifts.read_text())) == {"Patch A", "Patch B"}

    @pytest.mark.parametrize("text", [
        '{"Cloud Bass": {"shi', "[]", '{"Cloud Bass": {}}', '{"Cloud Bass": 5}',
        '{"Cloud Bass": {"shift": 7}}', '{"Cloud Bass": {"shift": -120}}',
        '{"Cloud Bass": {"shift": "x"}}', '{"Cloud Bass": {"shift": true}}',
        '{"Cloud Bass": {"shift": -24, "written": 36, "sounding": 24.0}}',
    ])
    def test_a_bad_entry_is_measured_again_with_a_warning(self, shifts, text):
        shifts.write_text(text)
        assert octave.known_shift("Cloud Bass") is None
        spec = {"parts": [{"name": "Bass", "role": "bass", "sound": ["Cloud Bass"]}]}
        measured = []
        w = octave.prepare(spec, lambda sound, role: (
            measured.append(sound), octave.save(sound, -24, 36, 12.0)))
        assert measured == ["Cloud Bass"] and spec["parts"][0]["transpose"] == 12
        assert any("sound_shifts.json" in x for x in w), w
        assert octave.known_shift("Cloud Bass") == -24 and octave.cache_problems() == []

    def test_good_entries_survive_a_bad_neighbour(self, shifts):
        shifts.write_text(json.dumps({"Bad": {}, "Good Pad": {"shift": -12, "written": 60,
                                                             "sounding": 48.0}}))
        assert octave.known_shift("Good Pad") == -12
        octave.save("New", 0, 60, 60.0)
        assert set(json.loads(shifts.read_text())) == {"Good Pad", "New"}

    def test_an_unreadable_file_is_kept_aside(self, shifts):
        shifts.write_text('{"Cloud Bass": {"shi')
        octave.save("New", 0, 60, 60.0)
        kept = list(shifts.parent.glob("sound_shifts.json.corrupt-*"))
        assert len(kept) == 1 and kept[0].read_text() == '{"Cloud Bass": {"shi'

    def test_a_brief_survives_and_says_so(self, shifts, monkeypatch):
        from cli_anything.logic_pro.tests.test_x1_briefs import _brief
        shifts.write_text('{"Cloud Bass": {"shi')
        s = _brief(monkeypatch, "trap grid", seed=1)
        assert any("sound_shifts.json" in w for w in s["warnings"])
