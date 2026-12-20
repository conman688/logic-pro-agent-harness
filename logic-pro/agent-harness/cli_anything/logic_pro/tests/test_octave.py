"""Probe a sound's octave before placing it (2026-12-16). Hold On To Me's Agile Synth Bass was
never measured, was taken as a normal bass (an octave down) and sounded two octaves down,
~16 Hz: "wayyyyy too low". An unmeasured first sound is now played once in a scratch project,
its sounding octave cached, and the part transposed before the MIDI is written."""

from __future__ import annotations

import pytest

from cli_anything.logic_pro.core import octave, song


def test_shift_rounds_to_whole_octaves():
    assert octave.shift_from_sounding(36, 16) == -24
    assert octave.shift_from_sounding(36, 24.5) == -12
    assert octave.shift_from_sounding(60, 60) == 0
    assert octave.shift_from_sounding(60, 71) == 12


def test_cache_round_trip_in_the_harness_home():
    assert octave.known_shift("Cloud Bass") is None
    octave.save("Cloud Bass", -24, written=36, sounding=12.0)
    assert octave.known_shift("Cloud Bass") == -24
    assert octave.known_shift("Agile Synth Bass") == -24   # the measured table wins too


def test_brief_uses_a_cached_shift(monkeypatch):
    from cli_anything.logic_pro.core import drummer, genres
    octave.save("Cloud Bass", -24, written=36, sounding=12.0)
    monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
        "drums": {"resolved": [{"name": "House Heads"}]},
        "bass": {"resolved": [{"name": "Cloud Bass"}]},
        "keys": {"resolved": [{"name": "House Chords"}]}}})
    monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
    bass = next(p for p in song.brief("house", length="short", seed=1)["parts"] if p["role"] == "bass")
    assert bass["sound"] == ["Cloud Bass"] and bass["transpose"] == 12


def _spec(bass_sound, **bass):
    return {"parts": [{"name": "Drums", "role": "drums", "sound": ["Kit"]},
                      {"name": "Bass", "role": "bass", "sound": [bass_sound], **bass},
                      {"name": "Keys", "role": "keys", "sound": ["Studio Grand"]},
                      {"name": "Swell", "role": "fx", "sound": ["Cymbal Swell"]}]}


def test_an_unmeasured_first_sound_is_probed_and_transposed():
    probed = []

    def measure(sound, role):
        probed.append((sound, role))
        octave.save(sound, -24, written=36, sounding=12.0)

    spec = _spec("Cloud Bass")
    warnings = octave.prepare(spec, measure, known=lambda n: octave.known_shift(n)
                              if n == "Cloud Bass" else 0 if n == "Studio Grand" else None)
    assert probed == [("Cloud Bass", "bass")]
    assert spec["parts"][1]["transpose"] == 12 and any("Cloud Bass" in w for w in warnings)
    assert "transpose" not in spec["parts"][2]


def test_known_sounds_and_explicit_transposes_are_not_probed():
    def measure(sound, role):
        raise AssertionError(f"probed {sound}")

    known = lambda n: song.SOUNDING_SHIFT.get(n, 0 if n == "Studio Grand" else None)
    spec = _spec("Vintage Soul")                       # in SOUNDING_SHIFT
    assert octave.prepare(spec, measure, known=known) == []
    spec = _spec("Cloud Bass", transpose=12)           # the spec decided
    spec["parts"][2]["sound"] = ["Vintage Soul"]
    spec["parts"][2]["role"] = "bass"
    assert octave.prepare(spec, measure) == []
    assert spec["parts"][1]["transpose"] == 12


def test_a_norm_shift_adds_no_transpose():
    def measure(sound, role):
        octave.save(sound, -12, written=36, sounding=24.0)

    spec = _spec("Cloud Bass")
    octave.prepare(spec, measure, known=lambda n: octave.known_shift(n) if n == "Cloud Bass" else 0)
    assert "transpose" not in spec["parts"][1]


def test_a_failed_probe_warns_and_keeps_the_norm():
    """Self-review of PR #29: a probe that fails (sound not found, export timeout, silent notes)
    stopped the whole build, which used to go ahead with the role's norm. It warns and goes on;
    verify still fails a part that sounds under A0."""
    def measure(sound, role):
        raise RuntimeError("Cloud Bass: the probe notes were silent")

    spec = _spec("Cloud Bass")
    warnings = octave.prepare(spec, measure, known=lambda n: 0 if n == "Studio Grand" else None)
    assert "transpose" not in spec["parts"][1]
    assert any("Cloud Bass" in w and "silent" in w for w in warnings), warnings
