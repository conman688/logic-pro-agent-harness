"""X1 batch 3 (Codex adversarial review, C20-C30): brief and song bugs. Each test reproduces
the finding's evidence; reviews/X1-adversarial-review.md has the full text."""
from __future__ import annotations

from cli_anything.logic_pro.core import song
from cli_anything.logic_pro.tests.test_brief_parts import ROLES, _brief


def _not_followed(spec: dict) -> str:
    return " ".join(w for w in spec["warnings"] if w.startswith("not followed"))


# ── C20: "808" took the tempo match; glides were reported as not followed ─────────

class TestC20TempoAndGlides:
    def test_an_explicit_bpm_wins_after_808(self):
        assert song.parse_brief("dark trap with 808 glides at 150 bpm")["tempo"] == 150.0

    def test_an_explicit_bpm_wins_before_808(self):
        assert song.parse_brief("150 bpm dark trap with 808 glides")["tempo"] == 150.0

    def test_a_number_marked_bpm_beats_an_earlier_bare_one(self):
        assert song.parse_brief("trap 90s vibe 150 bpm")["tempo"] == 150.0

    def test_glides_and_808_are_followed_when_the_spec_glides(self, monkeypatch):
        s = _brief(monkeypatch, "dark trap with 808 glides at 150 bpm", seed=1)
        assert s["tempo"] == 150.0 and s.get("glides") is True
        assert not _not_followed(s), s["warnings"]

    def test_no_glides_turns_them_off(self, monkeypatch):
        s = _brief(monkeypatch, "dark trap, no glides", seed=1)
        assert "glides" not in s and "bass" in ROLES(s)
        assert not _not_followed(s), s["warnings"]

    def test_glides_asked_where_none_can_be_written_say_why(self, monkeypatch):
        s = _brief(monkeypatch, "r&b with glides", seed=1)
        assert "glides" not in s
        assert any("glides" in w and "R&B" in w for w in s["warnings"]), s["warnings"]
        assert "glides" not in _not_followed(s)

    def test_no_808_leaves_the_bass_out(self, monkeypatch):
        s = _brief(monkeypatch, "trap, no 808", seed=1)
        assert "bass" not in ROLES(s) and "glides" not in s


# ── C21: negation of multi-word instruments; consumed words; clause boundaries ────

def _every_sound(monkeypatch, text, **kw):
    """A brief with every candidate sound installed (the profile's own lists)."""
    from cli_anything.logic_pro.core import drummer, genres
    from cli_anything.logic_pro.tests.test_rhythm_section import _fake, trap_bar
    _fake(monkeypatch, trap_bar)
    monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
        p: {"resolved": [{"name": n} for n in names or []]}
        for p, names in profile["parts"].items()}})
    monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
    return song.brief(text, **{"seed": 1, **kw})


def _sounds(spec, role):
    return [n for p in spec["parts"] if p["role"] == role for n in p["sound"]]


def _family(names, fam):
    return [n for n in names if n in song.INSTRUMENT_SOUNDS[fam]]


class TestC21Negation:
    def test_no_acoustic_guitar_keeps_guitars_out(self, monkeypatch):
        s = _every_sound(monkeypatch, "no acoustic guitar r&b")
        assert "keys" in ROLES(s)
        assert not _family([n for p in s["parts"] for n in p["sound"]], "Guitar"), s["parts"]
        assert not _not_followed(s), s["warnings"]

    def test_without_electric_piano_is_not_a_request_for_one(self, monkeypatch):
        s = _every_sound(monkeypatch, "r&b without electric piano")
        assert not _family(_sounds(s, "keys"), "Electric Piano"), _sounds(s, "keys")
        assert "keys" in ROLES(s) and not _not_followed(s), s["warnings"]

    def test_no_drum_beat_leaves_the_drums_out_only(self, monkeypatch):
        s = _every_sound(monkeypatch, "rnb no drum beat")
        assert "drums" not in ROLES(s) and {"bass", "keys"} <= ROLES(s)

    def test_a_comma_ends_the_negative_list(self, monkeypatch):
        s = _every_sound(monkeypatch, "rnb, no pads, guitar")
        assert "pad" not in ROLES(s)
        assert _family(_sounds(s, "keys"), "Guitar"), _sounds(s, "keys")

    def test_a_coordinated_negative_list_then_a_positive_clause(self, monkeypatch):
        s = _every_sound(monkeypatch, "rnb with no pads or strings, guitar")
        assert "pad" not in ROLES(s)
        assert not _family([n for p in s["parts"] for n in p["sound"]], "Strings")
        assert _family(_sounds(s, "keys"), "Guitar"), _sounds(s, "keys")


# ── C22: two instruments for one role; a family left out next to one asked for ────

class TestC22TwoInstruments:
    def _check_both(self, s):
        keys = [p for p in s["parts"] if p["role"] == "keys"]
        assert any(_family(p["sound"], "Guitar") for p in keys), keys
        assert any(_family(p["sound"], "Piano") for p in keys), keys
        assert not any("is installed" in w for w in s["warnings"]), s["warnings"]
        assert len({p["name"] for p in s["parts"]}) == len(s["parts"])
        song.validate(s)

    def test_guitar_and_piano_each_get_a_part(self, monkeypatch):
        self._check_both(_every_sound(monkeypatch, "guitar and piano r&b"))

    def test_the_word_order_does_not_matter(self, monkeypatch):
        self._check_both(_every_sound(monkeypatch, "piano and guitar r&b"))

    def test_asked_part_keys_resolve_in_the_real_library_lookup(self, monkeypatch):
        # Nylon Letter (live): "asked Guitar" raised KeyError in genres._resolve_part, which
        # reads the part type from the key's last word; the stubs above never called it
        from cli_anything.logic_pro.core import genres
        seen = []

        def resolve(profile, **k):
            for part in profile["parts"]:
                seen.append(part)
                assert genres.PART_TYPES.get(part) or genres.PART_TYPES[part.split()[-1]]
            return {"parts": {p: {"resolved": [{"name": n} for n in names or []]}
                              for p, names in profile["parts"].items()}}
        _every_sound(monkeypatch, "guitar and piano r&b")       # installs its own stub
        monkeypatch.setattr(genres, "resolve", resolve)
        s = song.brief("guitar and electric piano r&b", seed=1)
        assert any(x.startswith("asked") for x in seen)
        assert any(_family(p["sound"], "Guitar") for p in s["parts"])

    def test_guitar_with_no_piano_keeps_the_guitar(self, monkeypatch):
        s = _every_sound(monkeypatch, "guitar r&b no piano")
        assert _family(_sounds(s, "keys"), "Guitar"), _sounds(s, "keys")
        assert not _family([n for p in s["parts"] for n in p["sound"]], "Piano")


# ── C23: a role the brief leaves out does not need an installed sound ─────────────

class TestC23OmittedRoles:
    def _brief_missing(self, monkeypatch, text, missing):
        from cli_anything.logic_pro.core import drummer, genres
        from cli_anything.logic_pro.tests.test_rhythm_section import _fake, trap_bar
        _fake(monkeypatch, trap_bar)

        def resolve(profile, **k):
            parts = {p: {"resolved": [{"name": n} for n in names or []]}
                     for p, names in profile["parts"].items()}
            for p in missing:
                parts[p] = {"resolved": []}
            return {"parts": parts}
        monkeypatch.setattr(genres, "resolve", resolve)
        monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
        return song.brief(text, seed=1)

    import pytest

    @pytest.mark.parametrize("text,missing,role", [
        ("pop drums only", ["bass"], "bass"),
        ("rnb no bass", ["bass"], "bass"),
        ("rnb no drums", ["drums"], "drums"),
        ("rnb drum beat", list(song.CHORD_PARTS), "keys"),
    ])
    def test_a_missing_sound_for_a_left_out_role_is_fine(self, monkeypatch, text, missing, role):
        s = self._brief_missing(monkeypatch, text, missing)
        assert role not in ROLES(s) and s["parts"]

    def test_a_missing_sound_for_a_role_that_plays_still_fails(self, monkeypatch):
        import pytest
        with pytest.raises(LookupError, match="bass"):
            self._brief_missing(monkeypatch, "rnb", ["bass"])


# ── C24: a drums-only beat kept the arrangement's empty sections ──────────────────

class TestC24DrumsOnly:
    import pytest

    @pytest.mark.parametrize("text", ["make a drums beat at 120 bpm grid",
                                      "make a drums beat at 120 bpm"])
    def test_every_section_has_a_part_and_the_beat_starts_at_bar_one(self, monkeypatch, text):
        s = _every_sound(monkeypatch, text)
        song.validate(s)
        assert ROLES(s) == {"drums"}
        silent = [x["name"] for x in s["sections"]
                  if not any(x["name"] in p.get("play", []) for p in s["parts"])]
        assert not silent, silent
        drums = next(p for p in s["parts"] if p["role"] == "drums")
        if drums["source"] == "grid":
            assert min(n.start for n in song.part_notes(s, drums)) < 1.0

    def test_sections_where_another_part_plays_are_kept(self, monkeypatch):
        s = _every_sound(monkeypatch, "rnb no drums")
        assert [x["name"] for x in s["sections"]][0] == "intro"   # the keys play it


# ── C25: pop's in-key filter put the rejected progressions back ───────────────────

class TestC25PopInKey:
    import pytest
    from cli_anything.logic_pro.core import emotion as _emotion

    @pytest.mark.parametrize("name", sorted(_emotion.EMOTIONS))
    @pytest.mark.parametrize("seed", [1, 2, 3, 4])
    def test_every_pop_chord_stays_in_the_key(self, name, seed):
        from cli_anything.logic_pro.core import emotion, genres, theory
        plan = emotion.plan(genres.load_profile("pop"), name, seed)
        scale = theory.scale_pcs(plan["key"])
        for c in theory.progression_chords(plan["progression"], plan["key"]):
            assert set(theory.chord_tones(c.split("/")[0])) <= scale, (name, seed, c, plan)

    def test_a_fallback_says_so(self):
        from cli_anything.logic_pro.core import emotion, genres
        plans = [emotion.plan(genres.load_profile("pop"), n, 1) for n in emotion.EMOTIONS]
        fell = [p for p in plans if p.get("note")]
        assert fell and all("key" in p["note"] for p in fell)

    def test_the_brief_reports_the_fallback(self, monkeypatch):
        s = _every_sound(monkeypatch, "pop dreamy ballad")
        assert any("stay in" in w for w in s["warnings"]) or "II7" not in s["progression"]


# ── C26: an inversion found the bass by tuple position, not by degree ─────────────

class TestC26Inversions:
    import pytest

    @pytest.mark.parametrize("symbol,key,want", [
        ("V11/5", "C major", "G11/D"),        # the 11th has no 3rd: position 2 was the 7th
        ("V11/7", "C major", "G11/F"),
        ("ii11/5", "C major", "Dm11/A"),
        ("ii11/7", "C major", "Dm11/C"),
        ("ii11/3", "C major", "Dm11/F"),
        ("vii°7/5", "C major", "Bdim7/F"),
        ("vii°7/7", "C major", "Bdim7/G#"),   # the diminished 7th, 9 semitones up
        ("I6/5", "C major", "C6/G"),
        ("Isus4/5", "C major", "Csus4/G"),
        ("V7/3", "C major", "G7/B"),
    ])
    def test_the_named_degree_is_in_the_bass(self, symbol, key, want):
        from cli_anything.logic_pro.core import theory
        assert theory.roman_to_chord(symbol, key) == want

    @pytest.mark.parametrize("symbol", ["I6/7", "V11/3", "Isus4/3", "Isus2/3", "I/7"])
    def test_an_absent_degree_is_refused(self, symbol):
        import pytest
        from cli_anything.logic_pro.core import theory
        with pytest.raises(ValueError, match="has no"):
            theory.roman_to_chord(symbol, "C major")


# ── C27: hand-edited glide specs validated with mixed or unmeasured bend ranges ───

class TestC27GlideSpecs:
    def _trap(self, monkeypatch):
        s = _brief(monkeypatch, "trap grid", seed=1)
        assert s.get("glides") is True
        return s

    def _bass(self, s):
        return next(p for p in s["parts"] if p["role"] == "bass")

    def test_the_brief_spec_validates(self, monkeypatch):
        song.validate(self._trap(monkeypatch))

    def test_mixed_bend_ranges_are_refused(self, monkeypatch):
        import pytest
        s = self._trap(monkeypatch)
        self._bass(s)["sound"] = ["Deep 808 Bass", "Chrome 808 Bass"]    # 12 and 48 semitones
        with pytest.raises(ValueError, match="bend range"):
            song.validate(s)

    def test_an_unmeasured_808_is_refused(self, monkeypatch):
        import pytest
        s = self._trap(monkeypatch)
        self._bass(s)["sound"] = ["Mystery"]
        with pytest.raises(ValueError, match="bend range"):
            song.validate(s)

    def test_a_narrow_808_is_refused(self, monkeypatch):
        import pytest
        s = self._trap(monkeypatch)
        self._bass(s)["sound"] = ["808 Bass"]                             # 2 semitones
        with pytest.raises(ValueError, match="bend range"):
            song.validate(s)

    def test_glides_need_a_bass_on_the_kick(self, monkeypatch):
        import pytest
        s = self._trap(monkeypatch)
        self._bass(s).pop("follow")
        with pytest.raises(ValueError, match="follow"):
            song.validate(s)


# ── C28: FX parts ignored validated play and transpose ────────────────────────────

class TestC28FxControls:
    def _spec(self, monkeypatch):
        s = _every_sound(monkeypatch, "trap grid")     # swell, riser and sweep
        assert song.transition_points(s), "the arrangement needs a lift"
        return s

    def _fx(self, s, effect):
        return next(p for p in s["parts"] if p.get("effect") == effect)

    def test_play_nothing_writes_no_notes_and_no_ramps(self, monkeypatch):
        s = self._spec(monkeypatch)
        effects = [p["effect"] for p in s["parts"] if p["role"] == "fx"]
        assert len(effects) >= 2, effects
        for effect in effects:
            fx = self._fx(s, effect)
            fx["play"] = []
            song.validate(s)
            assert song.part_notes(s, fx) == [] and song.part_controls(s, fx) == [], effect

    def test_play_names_the_lifts_led_into(self, monkeypatch):
        s = self._spec(monkeypatch)
        fx = next(p for p in s["parts"] if p["role"] == "fx" and p["effect"] != "swell")
        before = (song.part_notes(s, fx), song.part_controls(s, fx))
        assert before[0] and before[1]
        fx["play"] = sorted({p["section"] for p in song.transition_points(s)})
        assert (song.part_notes(s, fx), song.part_controls(s, fx)) == before

    def test_transpose_moves_the_notes(self, monkeypatch):
        s = self._spec(monkeypatch)
        fx = self._fx(s, "swell")
        before = [n.pitch for n in song.part_notes(s, fx)]
        fx["transpose"] = 12
        song.validate(s)
        assert [n.pitch for n in song.part_notes(s, fx)] == [p + 12 for p in before]


# ── C29: an empty progression validated, then divided by zero ─────────────────────

class TestC29EmptySpec:
    import pytest

    @pytest.mark.parametrize("field,value,match", [
        ("progression", [], "progression"), ("progression", "", "progression"),
        ("progression", "  ", "progression"), ("sections", [], "section"), ("parts", [], "part"),
    ])
    def test_an_empty_field_is_refused_by_validate(self, monkeypatch, field, value, match):
        import pytest
        s = _brief(monkeypatch, "rnb grid", seed=1)
        s[field] = value
        with pytest.raises(ValueError, match=match):
            song.validate(s)

    def test_build_refuses_before_any_output(self, monkeypatch, tmp_path):
        import pytest
        from unittest import mock
        s = _brief(monkeypatch, "rnb grid", seed=1)
        s["progression"] = []
        with pytest.raises(ValueError, match="progression"):
            song.build(mock.Mock(), s, str(tmp_path / "out"))
        assert not (tmp_path / "out").exists()


# ── Found building One Twenty: `song build --close` refused its own modified project ──

class TestBuildClose:
    def test_close_saves_the_built_project(self, tmp_path):
        # X1 C1 made close_project refuse a modified document without save or discard; the
        # build still called it with neither, and the bounce leaves the project modified
        from cli_anything.logic_pro.tests.test_song import FakeLogic, run_build
        fake = FakeLogic()
        run_build(tmp_path, fake, close=True)
        closes = [c for c in fake.calls if c[0] == "close"]
        assert len(closes) == 1
        _, args, kw = closes[0]
        assert kw.get("save") is True or (len(args) > 0 and args[0] is True), closes
