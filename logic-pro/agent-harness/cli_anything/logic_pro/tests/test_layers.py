"""H2: parts beyond one Keys track - motif, counter-melody and pad (offline)."""

from __future__ import annotations

import copy

import pytest

from cli_anything.logic_pro.core import genres, song, theory

LAYERED = {
    "title": "Layer Test", "genre": "trap", "tempo": 140.0, "key": "C minor",
    "time_signature": "4/4", "swing": 50.0, "seed": 3, "progression": "i VI iv VII",
    "sections": [{"name": "intro", "bars": 4}, {"name": "verse", "bars": 8},
                 {"name": "hook", "bars": 8}],
    "parts": [{"name": "Drums", "role": "drums", "sound": ["Kit"], "play": ["verse", "hook"]},
              {"name": "Bass", "role": "bass", "sound": ["Bass"], "play": ["verse", "hook"]},
              {"name": "Keys", "role": "keys", "sound": ["EP"], "play": "all"},
              {"name": "Motif", "role": "motif", "sound": ["Bells"], "play": ["intro", "verse", "hook"]},
              {"name": "Counter", "role": "counter", "sound": ["Flute"], "play": ["verse", "hook"]},
              {"name": "Pad", "role": "pad", "sound": ["Pad"], "play": ["hook"]}],
    "loops": [], "mix": {"drums": 0, "bass": 0, "keys": -7, "motif": -9, "counter": -10, "pad": -12},
}


def spec(**kw):
    s = copy.deepcopy(LAYERED)
    s.update(kw)
    return song.validate(s)


def part(s, role):
    return next(p for p in s["parts"] if p["role"] == role)


def scale_pcs(key):
    pc, mode = theory.parse_key(key)
    return {(pc + i) % 12 for i in (theory.MINOR_SCALE if mode == "minor" else theory.MAJOR_SCALE)}


class TestMotif:
    def test_two_bar_cell_in_key_above_the_chords(self):
        s = spec()
        cell = song.motif_cell(s)
        assert cell and all(0 <= n.start < 8 and n.length <= 2.0 for n in cell)
        assert {n.pitch % 12 for n in cell} <= scale_pcs("C minor")
        assert 2 <= len({n.pitch for n in cell}) <= 4
        assert min(n.pitch for n in cell) >= song.MOTIF_LOW - 6

    def test_ostinato_repeats_and_verses_leave_room(self):
        s = spec()
        notes = song.part_notes(s, part(s, "motif"))
        bars = {}
        for n in notes:
            bars.setdefault(int(n.start // 4), []).append(n)
        verse = range(4, 12)
        assert [b for b in verse if b in bars] == [4, 5, 8, 9]       # 2 on, 2 off: room for the vocal
        hook = range(12, 20)
        assert all(b in bars for b in hook)
        pitch_rows = [tuple(n.pitch for n in sorted(bars[b], key=lambda n: n.start)) for b in (12, 14, 16)]
        assert len(set(pitch_rows)) == 1                             # the same cell every 2 bars

    def test_seed_changes_the_motif(self):
        cells = {tuple((n.start, n.pitch) for n in song.motif_cell(spec(seed=k))) for k in range(1, 12)}
        assert len(cells) >= 4


class TestCounter:
    def test_answers_in_the_gaps(self):
        s = spec()
        notes = song.part_notes(s, part(s, "counter"))
        assert notes
        for n in notes:
            bar, beat = divmod(n.start, 4.0)
            assert int(bar) % 2 == 1, n                 # the second bar of each pair
            assert beat >= 1.9, n                       # second half (humanize: a few ms early)
        lo, hi = song.COUNTER_RANGE
        assert all(lo <= n.pitch <= hi for n in notes)

    def test_lands_on_the_next_chord(self):
        s = spec()
        for phrase in range(4):
            bar = song.counter_bar(s, "Cm", "Ab", phrase)
            assert 2 <= len(bar) <= 4
            assert bar[-1].pitch % 12 in theory.chord_tones("Ab")


class TestPadAndKeys:
    def test_pad_holds_open_chords_in_lifts_only(self):
        s = spec()
        notes = song.part_notes(s, part(s, "pad"))
        assert notes and all(n.start >= 12 * 4 - 0.1 for n in notes)
        lo, hi = song.PAD_RANGE
        assert all(lo <= n.pitch <= hi and n.length >= 3.5 for n in notes)

    def test_keys_stay_under_the_vocal_in_verses_and_lose_the_double(self):
        s = spec()
        keys = song.part_notes(s, part(s, "keys"))
        verse = [n for n in keys if 16 <= n.start < 48]
        assert max(n.pitch for n in verse) <= song.VERSE_TOP
        hook = [n for n in keys if n.start >= 48]
        assert max(n.pitch for n in hook) <= song.VOICE_TOP          # no +12 shine over the motif

    def test_unlayered_song_is_unchanged(self):
        s = spec(parts=copy.deepcopy(LAYERED["parts"][:3]))
        keys = song.part_notes(s, part(s, "keys"))
        assert max(n.pitch for n in keys if n.start >= 48) > song.VOICE_TOP - 12

    def test_each_layer_is_its_own_midi_track(self, tmp_path):
        info = song.render(spec(), str(tmp_path / "l.mid"))
        assert info["track_order"][:5] == ["Bass", "Keys", "Motif", "Counter", "Pad"]


class TestBriefLayers:
    def _fake(self, monkeypatch, resolved):
        from cli_anything.logic_pro.core import drummer
        monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
        monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
            p: {"resolved": [{"name": n} for n in names]} for p, names in resolved.items()}})

    def test_layered_profile_adds_three_parts(self, monkeypatch):
        self._fake(monkeypatch, {"drums": ["Kit"], "bass": ["808 Bass"], "keys": ["EP"],
                                 "motif": ["Bells A", "Bells B"], "counter": ["Flute"],
                                 "lead": ["Lead"], "pad": ["Pad A"]})
        b = song.brief("trap, 140, C minor", length="short", seed=1)   # seed 1: all three (LAYER_SETS)
        roles = [p["role"] for p in b["parts"] if p["role"] != "fx"]
        assert roles == ["drums", "bass", "keys", "motif", "counter", "pad"]
        assert part(b, "counter")["sound"][0] in ("Flute", "Lead")
        assert {"motif", "counter", "pad"} <= set(b["mix"])
        assert "hook" in part(b, "pad")["play"] and "verse" not in part(b, "pad")["play"]

    def test_missing_layer_sound_is_a_warning(self, monkeypatch):
        self._fake(monkeypatch, {"drums": ["Kit"], "bass": ["808 Bass"], "keys": ["EP"],
                                 "motif": ["Bells"], "pad": ["Pad"]})
        b = song.brief("trap, 140, C minor", length="short")
        assert "counter" not in [p["role"] for p in b["parts"]]
        assert any("counter layer" in w for w in b["warnings"])

    def test_frozen_genres_get_no_layers(self):
        for g in ("pop", "house", "rock"):
            assert not genres.load_profile(g).get("layers")
        for g in ("trap", "rnb", "boom-bap", "drill"):
            assert genres.load_profile(g)["layers"] == ["motif", "counter", "pad"]


def test_dark_abyss_pad_sounds_an_octave_down():
    """Full suite 2026-12-15, c6 trap (seed 1): the Dark Abyss pad stem fit the notes an octave
    down (harmonics 0.63, fundamental 0.49 at -12; 0.12 as written) and failed verify. Like
    Cinematic Suspense, it is transposed up an octave."""
    assert song.SOUNDING_SHIFT["Dark Abyss"] == -12
