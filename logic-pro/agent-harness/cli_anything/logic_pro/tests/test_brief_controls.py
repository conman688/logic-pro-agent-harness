"""H3 step 1: words in a brief change the notes, or the brief says it cannot follow them.

Codex's baseline (2026-12-15): "hype trap", "hype trap with sparse hats and late claps" and
"hype trap with busy hats and early claps" gave identical MIDI at title "High Ground", and
"modern hip hop" became Boom Bap with "modern" thrown away."""
import pytest

from cli_anything.logic_pro.core import drummer, song
from cli_anything.logic_pro.core.midi import Note
from cli_anything.logic_pro.tests import test_song

TRAP_BAR = ([Note(0.0, 0.25, 36, 120), Note(2.5, 0.25, 36, 110)]
            + [Note(b, 0.25, 39, 115) for b in (1.0, 3.0)]
            + [Note(i * 0.25, 0.1, 42, 100) for i in range(16)])


def _fake_drummer(monkeypatch):
    notes = [[n.start + 4 * b, n.length, n.pitch, n.velocity] for b in range(8) for n in TRAP_BAR]
    monkeypatch.setattr(drummer, "performance", lambda style, tempo: {
        "style": style, "tempo": tempo, "bars": 8, "notes": notes})


def _brief(monkeypatch, text, **kw):
    _fake_drummer(monkeypatch)
    return test_song.TestSeed._brief(test_song.TestSeed(), monkeypatch, text, **kw)


def _drums(spec):
    return next(p for p in spec["parts"] if p["role"] == "drums")


def _notes(spec, role):
    return song.part_notes(spec, next(p for p in spec["parts"] if p["role"] == role))


def _hook(notes, spec, pitches):
    hook = next(s for s in song.timeline(spec) if s["name"] == "hook")
    lo, hi = hook["start_beat"], hook["start_beat"] + 4 * (hook["bars"] - 1)   # not the fill bar
    return [n for n in notes if lo <= n.start < hi and n.pitch in pitches]


class TestBriefWords:
    @pytest.mark.parametrize("text,hats,backbeat", [
        ("hype trap with sparse hats and late claps", "sparse", "late"),
        ("hype trap with busy hats and early claps", "busy", "early"),
        ("trap, rolling hi-hats, laid back snare", "busy", "late"),
        ("hype trap", None, None),
    ])
    def test_drum_words_reach_the_spec(self, monkeypatch, text, hats, backbeat):
        b = _brief(monkeypatch, text, title="High Ground")
        d = _drums(b)
        assert (d.get("hats"), d.get("backbeat")) == (hats, backbeat)
        song.validate(b)
        for w in ("sparse", "busy", "rolling", "hats", "late", "early", "claps", "snare"):
            assert w not in [x.lower() for x in b["brief"]["unused_words"]]

    def test_the_three_codex_briefs_now_differ_only_in_the_drums(self, monkeypatch):
        specs = [_brief(monkeypatch, t, title="High Ground") for t in (
            "hype trap", "hype trap with sparse hats and late claps",
            "hype trap with busy hats and early claps")]
        drums = [_notes(s, "drums") for s in specs]
        assert drums[0] != drums[1] and drums[0] != drums[2] and drums[1] != drums[2]
        for role in ("bass", "keys"):
            assert _notes(specs[0], role) == _notes(specs[1], role) == _notes(specs[2], role)

    def test_a_named_drummer_style_wins_over_the_genre_alias(self, monkeypatch):
        b = _brief(monkeypatch, "modern hip hop", seed=1)
        assert b["genre"] == "boom-bap"
        assert (_drums(b)["source"], _drums(b)["style"]) == ("drummer", "Modern Hip Hop")
        assert "modern" not in b["brief"]["unused_words"]
        assert _drums(_brief(monkeypatch, "boom bap", seed=1))["style"] == "Boom Bap"

    def test_a_style_from_another_genre_is_used_and_said(self, monkeypatch):
        b = _brief(monkeypatch, "dark trap with boom bap drums", seed=1)
        assert b["genre"] == "trap" and _drums(b)["style"] == "Boom Bap"
        assert any("Boom Bap" in w and "Trap" in w for w in b["warnings"])

    def test_words_with_no_control_are_named_before_the_build(self, monkeypatch):
        b = _brief(monkeypatch, "hype trap with crunchy 808s and a vocal chop", seed=1)
        warn = [w for w in b["warnings"] if w.startswith("not followed")]
        assert warn and all(x in warn[0] for x in ("crunchy", "vocal", "chop"))
        assert "808s" not in warn[0]    # X1 C20: trap's bass is an 808, so "808s" is followed
        assert not any(x in warn[0].split(":", 1)[1] for x in (" with", " and", " a,"))
        assert not [w for w in _brief(monkeypatch, "hype trap", seed=1)["warnings"]
                    if w.startswith("not followed")]


class TestDrumControls:
    def _spec(self, monkeypatch, **drums):
        b = _brief(monkeypatch, "trap", seed=1)
        _drums(b).update(drums)
        return b

    def test_sparse_hats_play_fewer_and_only_on_the_8ths(self, monkeypatch):
        base = self._spec(monkeypatch)
        sparse = self._spec(monkeypatch, hats="sparse")
        h0 = _hook(_notes(base, "drums"), base, song.HAT_PITCHES)
        h1 = _hook(_notes(sparse, "drums"), sparse, song.HAT_PITCHES)
        assert 0 < len(h1) < len(h0)
        assert all(abs(n.start * 2 - round(n.start * 2)) < 1e-6 for n in h1)

    def test_busy_hats_add_soft_16ths_in_quiet_sections_too(self, monkeypatch):
        base = self._spec(monkeypatch)
        busy = self._spec(monkeypatch, hats="busy")
        verse = next(s for s in song.timeline(busy) if s["name"] == "verse")
        in_verse = lambda ns: [n for n in ns if n.pitch in song.HAT_PITCHES
                               and verse["start_beat"] <= n.start < verse["start_beat"] + 4]
        v0, v1 = in_verse(_notes(base, "drums")), in_verse(_notes(busy, "drums"))
        assert len(v1) > len(v0)                                  # the verse kept its 16ths
        off = [n for n in v1 if abs(n.start * 2 - round(n.start * 2)) > 0.1]
        on = [n for n in v1 if abs(n.start * 2 - round(n.start * 2)) <= 0.1]
        assert off and max(n.velocity for n in off) < min(n.velocity for n in on)   # an accent

    @pytest.mark.parametrize("feel,sign", [("late", 1), ("early", -1)])
    def test_backbeat_moves_by_the_set_ms_and_nothing_else_moves(self, monkeypatch, feel, sign):
        base = self._spec(monkeypatch)
        moved = self._spec(monkeypatch, backbeat=feel)
        b0 = _hook(_notes(base, "drums"), base, song.SNARE_PITCHES)
        b1 = _hook(_notes(moved, "drums"), moved, song.SNARE_PITCHES)
        shift = song.BACKBEAT_MS / 1000 * moved["tempo"] / 60
        assert [round(n.start, 6) for n in b1] == [round(n.start + sign * shift, 6) for n in b0]
        rest = lambda s: _hook(_notes(s, "drums"), s, {36} | set(song.HAT_PITCHES))
        assert rest(base) == rest(moved)

    @pytest.mark.parametrize("change", [{"hats": "loud"}, {"backbeat": "sideways"}])
    def test_validate_rejects_unknown_values(self, monkeypatch, change):
        with pytest.raises(ValueError, match="hats|backbeat"):
            song.validate(self._spec(monkeypatch, **change))


class TestReviewRound1:
    """Codex's H3 review, round 1 (C3-C6)."""

    def test_early_does_not_duplicate_fill(self, monkeypatch):
        b = TestDrumControls._spec(TestDrumControls(), monkeypatch, backbeat="early")
        h = next(s for s in song.timeline(b) if s["name"] == "hook")
        end = h["start_beat"] + 4 * h["bars"]
        assert len([n for n in _notes(b, "drums") if n.pitch == 39 and end - 1.1 <= n.start < end]) == 4

    @pytest.mark.parametrize("genre", ["rnb", "house"])
    def test_busy_completes_grid(self, genre):
        src = song.section_feel(song.drum_bar(genre, 0, False), False, keep_16ths=True)
        hits = song.hat_density(src, "busy", False)
        assert {i / 4 for i in range(16)} <= {n.start for n in hits if n.pitch in song.HAT_PITCHES}
        on = [n.velocity for n in hits if n.pitch in song.HAT_PITCHES and n.start * 2 % 1 == 0]
        off = [n.velocity for n in hits if n.pitch in song.HAT_PITCHES and n.start * 2 % 1 != 0]
        assert max(off) < min(on)                                   # still accented 8ths

    def test_snare_spelling_preserves_song(self, monkeypatch):
        a, b = [_brief(monkeypatch, "trap with " + w + " snares", seed=1)
                for w in ("laid-back", "laid back")]
        assert _drums(a)["backbeat"] == _drums(b)["backbeat"] == "late"
        assert _notes(a, "keys") == _notes(b, "keys") and a["tempo"] == b["tempo"]
        assert _brief(monkeypatch, "laid-back trap", seed=1).get("emotion") == "chill"   # alone: a mood

    def test_only_matched_words_consumed(self, monkeypatch):
        b = _brief(monkeypatch, "trap with modern R&B drums and busy hats and a busy bass", seed=1)
        assert _drums(b)["style"] == "Modern R&B"
        assert "R&B" not in b["brief"]["unused_words"]
        assert b["brief"]["unused_words"].count("busy") == 1
        c = _brief(monkeypatch, "trap with boom-bap drums", seed=1)
        assert _drums(c)["style"] == "Boom Bap"
        assert not [w for w in c["warnings"] if w.startswith("not followed")]


class TestReviewRound2:
    """Codex's H3 review, round 2 (C7, C8)."""

    @pytest.mark.parametrize("text,style", [
        ("trap with electro trap drums", "Electro Trap"),
        ("pop with indie pop drums", "Indie Pop"),
        ("r&b with modern r&b drums", "Modern R&B"),
        ("hip hop with modern hip hop drums", "Modern Hip Hop"),
    ])
    def test_separate_genre_and_style(self, monkeypatch, text, style):
        b = _brief(monkeypatch, text, seed=1)
        assert _drums(b)["style"] == style
        assert not any(w.startswith("not followed") for w in b["warnings"])

    def test_busy_hook_preserves_eighth_accent(self):
        src = song.drum_bar("rnb", 0, False)
        hats = {n.start: n.velocity for n in song.hat_density(src, "busy", True)
                if n.pitch in song.HAT_PITCHES}
        assert hats[0.75] < hats[0.5]

    def test_busy_accent_survives_swing_and_humanize(self, monkeypatch):
        b = _brief(monkeypatch, "rnb programmed busy hats", seed=1)
        hook = next(s for s in song.timeline(b) if s["name"] == "hook")
        hats = sorted((n.start, n.velocity) for n in _notes(b, "drums") if n.pitch in song.HAT_PITCHES
                      and hook["start_beat"] <= n.start < hook["start_beat"] + 4 * (hook["bars"] - 1))
        eighth = None
        for start, vel in hats:
            if abs(start * 2 - round(start * 2)) < 0.02:
                eighth = vel
            elif eighth is not None:
                assert vel < eighth, (start, vel, eighth)
