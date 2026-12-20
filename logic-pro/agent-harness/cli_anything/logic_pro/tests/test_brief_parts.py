"""Brief words that choose the parts (2026-12-16). The owner asked: would "make a song with no
drums" or "make a drums beat at 120 bpm" work? Neither did: no genre stopped the brief, and
"no drums" built drums anyway ("not followed: no"). "no X" / "without X" now leaves X out,
"drum beat" / "just drums" / "only drums" keeps only the drums, and a brief without a genre
takes one that fits its tempo (R&B when no tempo is given)."""
import pytest

from cli_anything.logic_pro.core import drummer, genres, song
from cli_anything.logic_pro.tests.test_rhythm_section import _fake, trap_bar


def _brief(monkeypatch, text, **kw):
    _fake(monkeypatch, trap_bar)
    resolved = {"drums": ["Trap Heat"], "bass": ["808 Bass", "Deep 808 Bass"],
                "keys": ["Studio Grand"], "lead": ["Lead A"], "pad": ["Pad A"]}
    monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
        p: {"resolved": [{"name": n} for n in names]} for p, names in resolved.items()}})
    monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
    return song.brief(text, **kw)

ROLES = lambda s: {p["role"] for p in s["parts"]}   # noqa: E731


class TestNoGenre:
    def test_a_tempo_picks_a_genre_that_fits_it(self):
        b = song.parse_brief("make a drums beat at 120 bpm")
        assert b["genre"] == "pop" and b["tempo"] == 120.0 and b["genre_default"] is True
        lo = song.parse_brief("something nice, 70")
        assert lo["genre"] == "rnb"

    def test_no_tempo_gives_rnb(self):
        assert song.parse_brief("make a song with no drums")["genre"] == "rnb"

    def test_the_brief_says_which_genre_it_took(self, monkeypatch):
        s = _brief(monkeypatch, "make a song", seed=1)
        assert s["genre"] == "rnb"
        assert any("no genre named" in w and "R&B" in w for w in s["warnings"]), s["warnings"]
        assert not any(w.startswith("not followed") for w in s["warnings"]), s["warnings"]


class TestLeaveOut:
    def test_no_drums(self, monkeypatch):
        s = _brief(monkeypatch, "make a song with no drums", seed=1)
        assert "drums" not in ROLES(s) and {"bass", "keys"} <= ROLES(s)
        assert not any(w.startswith("not followed") for w in s["warnings"]), s["warnings"]
        song.validate(s)

    def test_a_trap_song_without_drums_drops_what_needs_them(self, monkeypatch):
        s = _brief(monkeypatch, "trap without drums", seed=1)
        assert "drums" not in ROLES(s)
        assert "follow" not in next(p for p in s["parts"] if p["role"] == "bass")
        assert not s.get("rhythm_section") and not s.get("hat_rolls") and not s.get("glides")
        song.validate(s)

    def test_several_parts(self, monkeypatch):
        s = _brief(monkeypatch, "r&b with no drums or bass", seed=1)
        assert not ROLES(s) & {"drums", "bass"} and "keys" in ROLES(s)
        t = _brief(monkeypatch, "r&b, no melody, no pads", seed=1)
        assert not ROLES(t) & {"motif", "counter", "pad"} and "drums" in ROLES(t)

    def test_renders_without_drums(self, monkeypatch, tmp_path):
        s = _brief(monkeypatch, "r&b love song with no drums", seed=1)
        song.render(s, str(tmp_path / "s.mid"))


class TestOnlyDrums:
    @pytest.mark.parametrize("text", ["make a drums beat at 120 bpm", "trap drum beat",
                                      "just drums, boom bap", "boom bap, drums only",
                                      "only drums r&b"])
    def test_drums_alone(self, monkeypatch, text):
        s = _brief(monkeypatch, text, seed=1)
        assert ROLES(s) == {"drums"}, (text, ROLES(s))
        assert not any(w.startswith("not followed") for w in s["warnings"]), s["warnings"]
        song.validate(s)

    def test_the_drum_beat_keeps_its_tempo(self, monkeypatch, tmp_path):
        s = _brief(monkeypatch, "make a drums beat at 120 bpm", seed=1)
        assert s["tempo"] == 120.0
        song.render(s, str(tmp_path / "d.mid"))

    def test_a_beat_alone_is_still_a_whole_song(self, monkeypatch):
        # in hip hop "a beat" is the instrumental: only "drum beat" means the drums alone
        s = _brief(monkeypatch, "trap beat", seed=1)
        assert {"drums", "bass", "keys"} <= ROLES(s)


def test_a_trap_song_without_bass_has_no_glides(monkeypatch):
    """Self-review: trap's glides looked for the bass part and stopped a "no bass" brief."""
    s = _brief(monkeypatch, "trap, no bass", seed=1)
    assert "bass" not in ROLES(s) and "drums" in ROLES(s) and not s.get("glides")
    song.validate(s)
