"""Instrument words in a brief, and more varied sounds (2026-12-16). The owner: "im hearing a lot of
vibraphone and keyboard songs ... a user should be able to say, 'make a guitar r&b song', or
'make a piano hip hop song'". Every profile's chords were keys, the R&B, trap and boom-bap
motif lists held Vibraphone, every song had the same three layers, and "guitar" was "not
followed"."""
from collections import Counter

import pytest

from cli_anything.logic_pro.core import drummer, genres, song
from cli_anything.logic_pro.tests.test_rhythm_section import _fake, trap_bar


def _brief(monkeypatch, text, **kw):
    """Every name a profile (or a brief's instrument word) asks for counts as installed."""
    _fake(monkeypatch, trap_bar)
    monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
        p: {"resolved": [{"name": n} for n in names or []]}
        for p, names in profile["parts"].items()}})
    monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
    return song.brief(text, **kw)


def _sound(s, role):
    return next((p["sound"] for p in s["parts"] if p["role"] == role), None)


class TestInstrumentWords:
    @pytest.mark.parametrize("text,role,family", [
        ("make a guitar r&b song", "keys", "Guitar"),
        ("make a piano hip hop song", "keys", "Piano"),
        ("trap with strings", "pad", "Strings"),
        ("boom bap, harp", "motif", "Harp"),
        ("r&b with bells", "motif", "Bells"),
    ])
    def test_the_word_picks_the_part_sound(self, monkeypatch, text, role, family):
        s = _brief(monkeypatch, text, seed=1)
        assert all(n in song.INSTRUMENT_SOUNDS[family] for n in _sound(s, role)), _sound(s, role)
        assert not any(w.startswith("not followed") for w in s["warnings"]), s["warnings"]
        song.validate(s)

    def test_hip_hop_means_boom_bap(self, monkeypatch):
        assert _brief(monkeypatch, "make a piano hip hop song", seed=1)["genre"] == "boom-bap"

    def test_a_word_for_a_layer_the_genre_lacks_adds_it(self, monkeypatch):
        s = _brief(monkeypatch, "pop with harp", seed=1)     # pop has no motif layer
        assert _sound(s, "motif") and _sound(s, "motif")[0] in song.INSTRUMENT_SOUNDS["Harp"]
        song.validate(s)

    def test_the_sound_is_written_in_its_register(self, monkeypatch):
        s = _brief(monkeypatch, "make a guitar r&b song", seed=1)
        keys = next(p for p in s["parts"] if p["role"] == "keys")
        shift = song._shift(keys["sound"][0], song.ROLE_SHIFT["keys"])
        assert keys.get("transpose", 0) == song.ROLE_SHIFT["keys"] - shift
        assert {song._shift(n, 0) for n in keys["sound"]} == {shift}   # fallbacks too

    def test_an_uninstalled_instrument_warns(self, monkeypatch):
        _fake(monkeypatch, trap_bar)
        monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
            p: {"resolved": [] if p.startswith("asked ") else [{"name": n} for n in names or []]}
            for p, names in profile["parts"].items()}})
        monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
        s = song.brief("guitar r&b", seed=1)
        assert any("guitar" in w.lower() and "installed" in w for w in s["warnings"]), s["warnings"]


class TestVariety:
    def test_rnb_chords_are_not_always_keys(self, monkeypatch):
        firsts = {_sound(_brief(monkeypatch, "r&b", seed=s), "keys")[0] for s in range(1, 41)}
        assert firsts & set(song.INSTRUMENT_SOUNDS["Guitar"]), firsts

    def test_vibraphone_is_rare(self, monkeypatch):
        motifs = Counter()
        for g in ("r&b", "trap", "boom bap"):
            for s in range(1, 21):
                m = _sound(_brief(monkeypatch, g, seed=s), "motif")
                motifs[m[0] if m else None] += 1
        assert motifs["Vibraphone"] <= 6, motifs          # of 60 (was 1 in 3 or more)
        assert len([k for k in motifs if k]) >= 6, motifs

    def test_layers_vary_by_seed(self, monkeypatch):
        sets = {frozenset(p["role"] for p in _brief(monkeypatch, "r&b", seed=s)["parts"]
                          if p["role"] in song.LAYER_ROLES) for s in range(1, 21)}
        assert len(sets) >= 2, sets


class TestNegated:
    """Self-review: the instrument word matched before "no", so "no strings" added strings."""

    def test_no_strings_adds_none(self, monkeypatch):
        s = _brief(monkeypatch, "pop, no strings", seed=1)
        assert not any(n in song.INSTRUMENT_SOUNDS["Strings"] for p in s["parts"] for n in p["sound"])
        assert not any(w.startswith("not followed") for w in s["warnings"]), s["warnings"]

    def test_no_guitar_keeps_guitars_off_the_chords(self, monkeypatch):
        for seed in range(1, 21):
            s = _brief(monkeypatch, "r&b without guitar", seed=seed)
            keys = _sound(s, "keys")
            assert keys and not set(keys) & set(song.INSTRUMENT_SOUNDS["Guitar"]), (seed, keys)
