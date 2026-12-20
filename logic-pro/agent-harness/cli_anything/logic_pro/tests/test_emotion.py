"""E1: emotion words -> harmony (mode, progression, tempo) and voice-led chord voicings."""

from __future__ import annotations

import itertools

import pytest

from cli_anything.logic_pro.core import emotion, theory
from cli_anything.logic_pro.core.midi import chord_to_midi


def pcs(pitches):
    return {p % 12 for p in pitches}


class TestChordColours:
    @pytest.mark.parametrize("roman,key,chord", [
        ("Imaj9", "C major", "Cmaj9"), ("ii9", "C major", "Dm9"), ("V9", "C major", "G9"),
        ("V7sus4", "C major", "G7sus4"), ("i9", "A minor", "Am9"), ("iadd9", "A minor", "Amadd9"),
        ("Iadd9", "C major", "Cadd9"), ("vi9", "C major", "Am9"), ("IVmaj9", "C major", "Fmaj9"),
        ("II7", "C major", "D7"), ("iv6", "C major", "Fm6"),
    ])
    def test_romans_spell_coloured_chords(self, roman, key, chord):
        assert theory.roman_to_chord(roman, key) == chord

    @pytest.mark.parametrize("chord,intervals", [
        ("Cmaj9", (0, 4, 7, 11, 14)), ("Cm9", (0, 3, 7, 10, 14)), ("C9", (0, 4, 7, 10, 14)),
        ("C7sus4", (0, 5, 7, 10)), ("Cmadd9", (0, 3, 7, 14)),
    ])
    def test_new_qualities(self, chord, intervals):
        root = chord_to_midi("C")[0]
        assert tuple(p - root for p in chord_to_midi(chord)) == intervals


class TestH1Chords:
    """H1 (HIPHOP_RNB.md §1.5, §3): 11ths, 13ths, the lydian maj7#11 and slash chords (an
    inversion on a chord tone, I/3 V/7) for stepwise bass lines such as the minor lament
    i9 V/3 i7/7 VImaj7 (bass A G# G F in A minor)."""

    @pytest.mark.parametrize("chord,intervals", [
        ("C11", (0, 7, 10, 14, 17)), ("Cm11", (0, 3, 7, 10, 14, 17)), ("C13", (0, 4, 7, 10, 14, 21)),
        ("Cm13", (0, 3, 7, 10, 14, 21)), ("Cmaj7#11", (0, 4, 7, 11, 18)),
    ])
    def test_extended_qualities(self, chord, intervals):
        root = chord_to_midi("C")[0]
        assert tuple(p - root for p in chord_to_midi(chord)) == intervals

    @pytest.mark.parametrize("roman,key,chord", [
        ("V/3", "A minor", "E/G#"), ("i7/7", "A minor", "Am7/G"), ("I7/3", "C major", "C7/E"),
        ("V7/7", "C major", "G7/F"), ("IV/5", "C major", "F/C"), ("ii11", "C major", "Dm11"),
        ("V13", "C major", "G13"), ("Imaj7#11", "C major", "Cmaj7#11"), ("bVImaj7", "C major", "Abmaj7"),
    ])
    def test_romans(self, roman, key, chord):
        assert theory.is_roman(roman)
        assert theory.roman_to_chord(roman, key) == chord

    def test_a_slash_chord_puts_its_bass_note_under_the_chord(self):
        assert chord_to_midi("E/G#") == (56, 64, 68, 71)          # G#3 under E4 G#4 B4
        assert chord_to_midi("Am7/G") == (67, 69, 72, 76, 79)     # G4 just under A4
        with pytest.raises(ValueError):
            chord_to_midi("C/H")

    def test_voicing_ignores_the_slash_bass_and_keeps_the_colour_tones(self):
        assert theory.chord_tones("E/G#") == theory.chord_tones("E")
        assert sorted(theory.chord_tones("C13")) == sorted({4, 10, 2, 9})    # 3 7 9 13: no root
        assert set(theory.chord_tones("Cmaj7#11")) == {0, 4, 11, 6}         # the #11 stays
        assert sorted(theory.chord_tones("Cm11")) == sorted({3, 10, 2, 5})
        assert theory.chord_tones("C9") == [0, 4, 10, 2]                      # unchanged

    def test_the_bass_walks_the_slash_notes(self):
        from cli_anything.logic_pro.core import song
        lament = theory.progression_chords("i9 V/3 i7/7 VImaj7", "A minor")
        assert lament == ["Am9", "E/G#", "Am7/G", "Fmaj7"]
        bass = [{n.pitch % 12 for n in song.bass_bar("rnb", c, 0)} for c in lament]
        assert bass[1] == {8} and bass[2] == {7}       # G# and G only: no 5th above a slash bass
        assert 9 in bass[0] and 5 in bass[3]


class TestVoiceLead:
    def test_tones_fit_the_range_and_the_chord(self):
        v = theory.voice_lead("Cmaj7", None)
        assert pcs(v) == {0, 4, 7, 11}
        assert all(theory.VOICE_RANGE[0] <= p <= theory.VOICE_RANGE[1] for p in v)
        assert list(v) == sorted(v)

    def test_five_note_chords_drop_the_fifth(self):
        v = theory.voice_lead("Cmaj9", None)
        assert len(v) == 4 and pcs(v) == {0, 4, 11, 2}       # no G: 3rd, 7th and 9th carry it

    def test_common_tones_are_held(self):
        c = theory.voice_lead("C", None)
        am = theory.voice_lead("Am", c)
        assert len(set(c) & set(am)) == 2                     # C and E stay where they were

    def test_voices_move_little(self):
        """I vi IV V in C: smooth (<= 2 semitones a voice on average, top voice <= 3)."""
        prev = None
        for ch in ["C", "Am", "F", "G", "C", "Am", "F", "G"]:
            v = theory.voice_lead(ch, prev)
            if prev:
                moves = theory.voice_motion(prev, v)
                assert moves / len(v) <= 2.0, (prev, v)
                assert abs(v[-1] - prev[-1]) <= 3, (prev, v)
            prev = v

    def test_the_line_does_not_drift_out_of_range(self):
        prev = None
        for ch in itertools.islice(itertools.cycle(["Dm9", "G9", "Cmaj9", "Fmaj9"]), 32):
            prev = theory.voice_lead(ch, prev)
            assert theory.VOICE_RANGE[0] <= prev[0] and prev[-1] <= theory.VOICE_RANGE[1]

    def test_open_voicing_spreads_wider_than_an_octave(self):
        close = theory.voice_lead("Cmaj7", None, style="close")
        wide = theory.voice_lead("Cmaj7", None, style="open")
        assert close[-1] - close[0] <= 12 < wide[-1] - wide[0]
        assert pcs(wide) == {0, 4, 7, 11}

    def test_no_seconds_in_the_low_voices(self):
        for ch, prev in [("Cmaj7", None), ("Am9", None), ("Fmaj9", None), ("G7sus4", None),
                         ("Dm7", None), ("Emadd9", None), ("Am7", (55, 60, 64, 74))]:
            v = theory.voice_lead(ch, prev, style="open" if prev else "close")
            low = [b - a for a, b in zip(v, v[1:]) if a < 60]
            assert all(i > 2 for i in low), (ch, v)       # low-interval limit: no 2nds under C4

    def test_semitone_rubs_are_avoided_when_a_voicing_without_one_exists(self):
        """Cmaj7 as E G B C puts the root a semitone over the 7th: harsh in close position."""
        prev = None
        for ch in ["Cmaj7", "Fmaj7", "Dm7", "G7", "Cmaj7", "Am7"]:
            prev = theory.voice_lead(ch, prev)
            assert all(b - a > 1 for a, b in zip(prev, prev[1:])), (ch, prev)

    def test_no_three_voices_bunched_within_a_major_third(self):
        """Hold On To Me (2026-12-16): Cmaj9 as C4 D4 E4 B4 made the user unsure the first chord
        was in key. A close voicing may stretch to a 9th (C4 E4 B4 D5) to avoid a cluster."""
        for ch, prev in [("Cmaj9", None), ("Fmaj9", None), ("Am9", None), ("Cmaj9", (60, 64, 67, 71)),
                         ("Dm9", None), ("G13", None)]:
            v = theory.voice_lead(ch, prev)
            assert all(c - a > 4 for a, c in zip(v, v[2:])), (ch, v)
            assert v[-1] - v[0] <= theory.CLOSE_SPAN + 2, (ch, v)

    @staticmethod
    def _rubs(v):
        return [(a, b) for i, a in enumerate(v) for b in v[i + 1:] if b - a in (1, 13)]

    def _every_bank_chord(self):
        from cli_anything.logic_pro.core import genres
        seen = set()
        for g in ("rnb", "pop", "trap", "boom bap", "lofi", "house", "hip hop", "jazz"):
            banks = [p["romans"] for p in theory.progressions(g)]
            banks += [p["romans"] for e in emotion.EMOTIONS.values() for p in e["progressions"]]
            for romans in banks:
                for key in ("C major", "Bb major", "A minor", "F minor"):
                    try:
                        chords = theory.progression_chords(romans, key)
                    except ValueError:
                        continue
                    if tuple(chords) + (key,) not in seen:
                        seen.add(tuple(chords) + (key,))
                        yield chords

    def test_no_semitone_or_minor_ninth_under_the_verse_ceiling(self):
        """Nylon Letter (2026-12-17): "sounds off key". Under C5 (VERSE_TOP, layers playing) Cm9,
        F13 and Ebmaj9 have no 4-note voicing without a semitone, and the voicer kept D4 under
        Eb4 in every bar; in the full range Ebmaj9 spanned D4..Eb5, a minor 9th. A tone is
        dropped first (the top extension, then the root the bass plays), the 3rd and 7th kept."""
        for top in (72, theory.VOICE_RANGE[1]):
            for chords in self._every_bank_chord():
                prev = None
                for ch in chords * 2:
                    prev = theory.voice_lead(ch, prev, low=theory.VOICE_RANGE[0], high=top)
                    assert not self._rubs(prev), (top, chords, ch, prev)

    def test_dropping_a_tone_keeps_the_third_and_seventh(self):
        prev = None
        for ch in ["Cm9", "F13", "Bbmaj9", "Ebmaj9"] * 2:
            prev = theory.voice_lead(ch, prev, high=72)
            from cli_anything.logic_pro.core.midi import chord_to_midi
            notes = chord_to_midi(ch)
            root = notes[0] % 12
            ivs = {(n - notes[0]) % 12 for n in notes}
            guide = {(root + i) % 12 for i in ivs & {3, 4, 10, 11}}     # its 3rd and 7th
            assert len(prev) >= 3 and {p % 12 for p in prev} <= {n % 12 for n in notes}, (ch, prev)
            assert guide <= {p % 12 for p in prev}, (ch, prev)

    def test_deterministic(self):
        assert theory.voice_lead("Am9", (60, 64, 67, 71)) == theory.voice_lead("Am9", (60, 64, 67, 71))


class TestEmotionBank:
    def test_every_emotion_is_complete_and_parses(self):
        assert len(emotion.EMOTIONS) >= 10
        for name, e in emotion.EMOTIONS.items():
            assert e["mode"] in ("major", "minor"), name
            assert 0.0 <= e["tempo"] <= 1.0, name
            assert e["voicing"] in ("close", "open"), name
            assert len(e["progressions"]) >= 3, name
            key = "C major" if e["mode"] == "major" else "A minor"
            for p in e["progressions"]:
                assert theory.progression_chords(p["romans"], key), (name, p)
                assert p["why"], (name, p)

    def test_no_emotion_uses_the_generic_triad_loop(self):
        """The plain i VI III VII loop is what made Two Step Lights generic."""
        for e in emotion.EMOTIONS.values():
            assert all(p["romans"] != "i VI III VII" for p in e["progressions"])

    def test_tender_emotions_use_coloured_chords(self):
        for name in ("heartbroken", "nostalgic", "romantic", "peaceful", "dreamy", "hopeful"):
            for p in emotion.EMOTIONS[name]["progressions"]:
                assert any(c in p["romans"] for c in ("7", "9", "sus", "6")), (name, p)

    def test_aliases_are_unique(self):
        seen = {}
        for name, e in emotion.EMOTIONS.items():
            for w in [name, *e["aliases"]]:
                assert seen.setdefault(w, name) == name, f"{w!r} is in {seen[w]} and {name}"


class TestH1Banks:
    """H1: the brief's five emotions for hip hop and R&B (hype, sadness, hope, longing, love) and
    what the E1 listen taught (2026-12-12, LISTENING.md)."""

    @pytest.mark.parametrize("word,name", [
        ("hype", "hype"), ("turnt", "hype"), ("energetic", "hype"), ("longing", "longing"),
        ("yearning", "longing"), ("chill", "chill"), ("cruising", "chill"), ("love", "romantic"),
        ("sad", "heartbroken"), ("hope", "hopeful"), ("aggressive", "angry"),
    ])
    def test_words(self, word, name):
        assert emotion.find([word, "trap"])[0] == name

    def test_hype_is_its_own_emotion_not_anger(self):
        hype = emotion.EMOTIONS["hype"]
        assert "hype" not in emotion.EMOTIONS["angry"]["aliases"]
        assert hype["mode"] == "minor" and hype["tempo"] >= 0.8
        romans = [p["romans"] for p in hype["progressions"]]
        assert "i bII i VII" in romans                 # the brief's phrygian trap move
        assert all(r not in [p["romans"] for p in emotion.EMOTIONS["angry"]["progressions"]]
                   for r in romans if r != "i bII i VII")

    def test_longing_is_its_own_emotion(self):
        assert "longing" not in emotion.EMOTIONS["nostalgic"]["aliases"]
        romans = [p["romans"] for p in emotion.EMOTIONS["longing"]["progressions"]]
        assert any("iv6" in r for r in romans) and "IVmaj7 V7 iii7 vi7" in romans

    def test_the_jazz_ii_v_that_felt_chill_moved_from_heartbroken_to_chill(self):
        # Copper Wire was built heartbroken on iiø7 V7 i9 VImaj7 and felt "jazz club, chill,
        # driving down my favorite road" (loved): that progression is chill, not sad.
        assert "iiø7 V7 i9 VImaj7" in [p["romans"] for p in emotion.EMOTIONS["chill"]["progressions"]]
        sad = [p["romans"] for p in emotion.EMOTIONS["heartbroken"]["progressions"]]
        assert "iiø7 V7 i9 VImaj7" not in sad
        assert "i9 V/3 i7/7 VImaj7" in sad             # the descending lament bass (A G# G F)

    def test_love_and_hope_take_the_briefs_recipes(self):
        love = [p["romans"] for p in emotion.EMOTIONS["romantic"]["progressions"]]
        assert "ii9 V13 Imaj9 IVmaj9" in love and "Imaj9 I7/3 IVmaj7 iv6" in love
        assert "ii7 V7 Imaj7 IVmaj7" in love           # Slow Burn's, the user's favourite
        hope = [p["romans"] for p in emotion.EMOTIONS["hopeful"]["progressions"]]
        assert any("maj7#11" in r for r in hope)


class TestH1GenreBanks:
    def test_hip_hop_and_rnb_banks_drop_the_generic_triad_loop(self):
        # HIPHOP_RNB.md §1.5: "plain triads (i VI III VII) sound like stock loops"
        for genre in ("trap", "boom bap", "hip hop", "r&b"):
            romans = [p["romans"] for p in theory.progressions(genre)]
            assert romans and "i VI III VII" not in romans, genre

    def test_boom_bap_names_no_reggaeton_pattern(self):
        from cli_anything.logic_pro.core import genres
        assert "Deep Dembow Beat" not in genres.load_profile("boom-bap").get("patterns", [])


class TestFind:
    @pytest.mark.parametrize("words,found,rest", [
        (["sad", "trap"], "heartbroken", ["trap"]),
        (["dreamy"], "dreamy", []),
        (["nostalgic", "lo-fi", "beat"], "nostalgic", ["lo-fi", "beat"]),
        (["dusty"], None, ["dusty"]),
    ])
    def test_finds_one_emotion_word(self, words, found, rest):
        assert emotion.find(words) == (found, rest)


class TestPlan:
    PROFILE = {"name": "house", "tempo": {"min": 118, "max": 128, "default": 124},
               "key": {"mode": "minor", "common": ["A minor", "F minor", "G minor", "C major"]}}

    def test_mode_key_and_progression_follow_the_emotion(self):
        p = emotion.plan(self.PROFILE, "hopeful", seed=1)
        assert p["key"] == "C major"                        # the genre's own major key
        assert p["progression"] == emotion.EMOTIONS["hopeful"]["progressions"][0]["romans"]
        assert p["voicing"] == emotion.EMOTIONS["hopeful"]["voicing"]
        sad = emotion.plan(self.PROFILE, "heartbroken", seed=1)
        assert sad["key"] == "A minor"

    def test_a_genre_without_the_mode_takes_the_relative_key(self):
        trap = {**self.PROFILE, "key": {"mode": "minor", "common": ["C minor", "F minor"]}}
        assert emotion.plan(trap, "hopeful", seed=1)["key"] == "Eb major"
        pop = {**self.PROFILE, "key": {"mode": "major", "common": ["G major"]}}
        assert emotion.plan(pop, "heartbroken", seed=1)["key"] == "E minor"

    def test_tempo_sits_in_the_genre_range_slow_for_sad_fast_for_euphoric(self):
        lo, hi = self.PROFILE["tempo"]["min"], self.PROFILE["tempo"]["max"]
        for s in range(1, 30):
            sad = emotion.plan(self.PROFILE, "heartbroken", seed=s)["tempo"]
            up = emotion.plan(self.PROFILE, "euphoric", seed=s)["tempo"]
            assert lo <= sad < up <= hi

    def test_seeds_vary_the_progression(self):
        got = {emotion.plan(self.PROFILE, "romantic", seed=s)["progression"] for s in range(1, 20)}
        assert len(got) >= 3

    def test_unknown_emotion(self):
        with pytest.raises(ValueError, match="emotion"):
            emotion.plan(self.PROFILE, "hungry", seed=1)


class TestLoveSongKeys:
    """Stay Close (2026-12-15): "the chords with the organ sound off ... maybe it's just that
    instrument choice". A romantic brief plays its chords on Rhodes or Wurli, never an organ."""

    # X1 C30: the shipped palette, not a hand-made one (the old list put the organ third; rnb.yaml
    # has it fifth, past the seed's three, so the old positive control proved nothing)
    from cli_anything.logic_pro.core import genres as _genres
    RNB_KEYS = list(_genres.load_profile("rnb")["parts"]["keys"])
    # a smaller library where the organ is among the first three and so in contention
    REDUCED_KEYS = [n for n in RNB_KEYS if n not in ("Classic Suitcase Mk IV",
                                                       "Classical Acoustic Guitar")]

    def _brief(self, monkeypatch, text, keys=None, **kw):
        from cli_anything.logic_pro.core import drummer, genres, song
        resolved = {"drums": ["Neo Soul"], "bass": ["Solid Soul Electric Bass"],
                    "keys": self.RNB_KEYS if keys is None else keys,
                    "asked Organ keys": ["Soul Organ"]}
        monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
            p: {"resolved": [{"name": n} for n in names]} for p, names in resolved.items()}})
        monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
        return song.brief(text, **kw)

    @staticmethod
    def _keys(b):
        return next(p for p in b["parts"] if p["role"] == "keys")["sound"]

    def test_romantic_avoids_organ(self):
        from cli_anything.logic_pro.core import genres
        assert any("Organ" in s for s in emotion.plan(genres.load_profile("rnb"), "romantic")["avoid_sounds"])

    def test_stay_close_brief_plays_no_organ(self, monkeypatch):
        b = self._brief(monkeypatch, "heartfelt r&b love song", title="Stay Close")
        assert not any("Organ" in s for s in self._keys(b)), self._keys(b)

    def test_no_seed_gives_a_love_song_an_organ(self, monkeypatch):
        for seed in range(1, 41):
            keys = self._keys(self._brief(monkeypatch, "r&b love song", seed=seed))
            assert keys and not any("Organ" in s for s in keys), (seed, keys)

    def test_the_shipped_palette_keeps_the_organ_past_the_seeds_three(self, monkeypatch):
        assert self.RNB_KEYS.index("Soul Organ") >= 3, self.RNB_KEYS
        firsts = {self._keys(self._brief(monkeypatch, "r&b", seed=s))[0] for s in range(1, 41)}
        assert "Soul Organ" not in firsts      # truncation, not avoidance: see the next test

    def test_romantic_filtering_changes_what_is_eligible(self, monkeypatch):
        assert self.REDUCED_KEYS.index("Soul Organ") < 3, self.REDUCED_KEYS
        plain = {self._keys(self._brief(monkeypatch, "r&b", keys=self.REDUCED_KEYS, seed=s))[0]
                 for s in range(1, 41)}
        love = {n for s in range(1, 41) for n in self._keys(
            self._brief(monkeypatch, "r&b love song", keys=self.REDUCED_KEYS, seed=s))}
        assert "Soul Organ" in plain and "Soul Organ" not in love, (plain, love)

    def test_an_organ_asked_for_is_played(self, monkeypatch):
        keys = self._keys(self._brief(monkeypatch, "organ r&b", seed=1))
        assert keys and keys[0] == "Soul Organ", keys

    def test_organic_sounds_are_not_organs(self):
        """Self-review of PR #27: "Organ" as a substring also dropped Organic Bells, Organic Chain
        Bass and the like (catalogue). Only the word Organ is avoided."""
        from cli_anything.logic_pro.core import song
        mood = {"avoid_sounds": ["Organ"]}
        assert song._without_avoided(["Soul Organ", "Organic Bells", "Organ Pad", "Deluxe Modern"],
                                     mood) == ["Organic Bells", "Deluxe Modern"]

class TestBallad:
    """Pop love ballad test song (2026-12-16): "ballad" was not followed and pop gave 106 BPM
    with no drops. A ballad brief is slow (BALLAD_TEMPO +- 2 by seed) and its beat drops out."""

    def _brief(self, monkeypatch, text, **kw):
        from cli_anything.logic_pro.core import drummer, genres, song
        resolved = {"drums": ["SoCal"], "bass": ["Simple Foundation"], "keys": ["Studio Grand"]}
        monkeypatch.setattr(genres, "resolve", lambda profile, **k: {"parts": {
            p: {"resolved": [{"name": n} for n in names]} for p, names in resolved.items()}})
        monkeypatch.setattr(drummer, "default_kit", lambda style, db_path=None: f"{style} Kit")
        return song.brief(text, **kw)

    def test_a_ballad_is_slow_and_drops(self, monkeypatch):
        from cli_anything.logic_pro.core import song
        for seed in range(1, 21):
            b = self._brief(monkeypatch, "heartfelt pop love ballad", seed=seed)
            assert abs(b["tempo"] - song.BALLAD_TEMPO) <= 2, (seed, b["tempo"])
            assert b["breaks"] is True
            assert not any("ballad" in w for w in b["warnings"]), b["warnings"]

    def test_an_explicit_tempo_wins(self, monkeypatch):
        assert self._brief(monkeypatch, "pop ballad, 84", seed=3)["tempo"] == 84

    def test_without_the_word_pop_is_unchanged(self, monkeypatch):
        b = self._brief(monkeypatch, "pop love song", seed=1)
        assert b["tempo"] >= 95 and "breaks" not in b


class TestPopStaysInKey:
    """Hold On To Me (2026-12-16): the walk-up's C7 (Bb) and Fm6 (Ab) sounded odd in a pop
    ballad. Profiles with `diatonic: true` (pop) take only an emotion's in-key progressions."""

    def test_pop_romantic_progressions_are_diatonic(self):
        from cli_anything.logic_pro.core import genres
        profile = genres.load_profile("pop")
        for seed in range(1, 41):
            m = emotion.plan(profile, "romantic", seed)
            scale = theory.scale_pcs(m["key"])
            for ch in theory.progression_chords(m["progression"], m["key"]):
                assert set(theory.chord_tones(ch.split("/")[0])) <= scale, (seed, m["progression"], ch)

    def test_rnb_keeps_the_walk_up(self):
        from cli_anything.logic_pro.core import genres
        names = {emotion.plan(genres.load_profile("rnb"), "romantic", s)["progression_name"]
                 for s in range(1, 11)}
        assert "walk-up" in names
