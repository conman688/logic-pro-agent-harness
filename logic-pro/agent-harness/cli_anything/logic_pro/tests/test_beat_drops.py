"""Beat drops (2026-12-15): the beat stops and comes back strong.

The user, after Fast Lane and High Ground: "there's hardly a single break in the beat. The best
parts of hip hop and r&b ... are when the beat drops and comes back strong." Hip hop and R&B
profiles set `breaks: true`: the drums and bass stop before each lift (the build bar cut at
beat 3 or 4), and every 8th bar inside a verse or pre breaks (no drums and bass, a half bar, or
the kick alone); keys, pads and the motif play on."""
import pytest

from cli_anything.logic_pro.core import song
from cli_anything.logic_pro.tests.test_rhythm_section import _brief, _part, trap_bar

SECTIONS = [{"name": "intro", "bars": 4}, {"name": "verse", "bars": 16},
            {"name": "hook", "bars": 8}, {"name": "verse", "bars": 8}, {"name": "hook", "bars": 8}]


def _spec(monkeypatch, text="trap", seed=1, **kw):
    s = _brief(monkeypatch, text, seed=seed, **kw)
    s["sections"] = [dict(x) for x in SECTIONS]
    names = {x["name"] for x in SECTIONS}
    for p in s["parts"]:
        if p["role"] in ("drums", "bass"):
            p["play"] = ["verse", "hook"]
        elif p.get("play", "all") != "all":
            p["play"] = [x for x in p["play"] if x in names] or "all"
    return song.validate(s)


def _bar(notes, spec, k, b):
    sec = song.timeline(spec)[k]
    at = sec["start_beat"] + 4 * b
    return [n for n in notes if at - 1e-6 <= n.start < at + 4 - 1e-6], at


def _sounding(notes, lo, hi):
    return [n for n in notes if n.start < hi - 1e-6 and n.start + n.length > lo + 1e-6]


class TestBreaksBrief:
    def test_hip_hop_and_rnb_profiles_break(self, monkeypatch):
        for text in ("trap", "r&b", "boom bap"):
            assert _brief(monkeypatch, text, seed=1)["breaks"] is True
        house = _brief(monkeypatch, "house", seed=1,
                       bar_fn=lambda b: [n for n in trap_bar(b) if n.pitch != song.LIFT_CRASH])
        assert "breaks" not in house

    def test_validate_checks_breaks(self, monkeypatch):
        s = _brief(monkeypatch, "trap", seed=1)
        with pytest.raises(ValueError, match="breaks"):
            song.validate({**s, "breaks": "yes"})


class TestBreakPlan:
    def test_two_drops_one_after_the_first_build_one_before_the_last_lift(self, monkeypatch):
        # the user: "two drops: one after the first main build and a second one later in the
        # song (often slightly longer or with a twist)"
        twists = set()
        for seed in range(1, 25):
            s = _spec(monkeypatch, seed=seed)
            plan = song.break_plan(s)
            kind, cut = plan[(1, 15)]                    # the first build: verse 1's last bar
            assert kind == "stop" and cut in song.STOP_BEATS
            if plan[(3, 7)] == ("stop", 0.0):            # the second: a whole bar
                twists.add("long")
                assert (3, 6) not in plan
            else:                                        # or the kick alone, then a stop
                assert plan[(3, 6)][0] == "kick" and plan[(3, 7)] == ("stop", 2.0)
                twists.add("twist")
            for (k, b), (kind, cut) in plan.items():
                if kind != "stop":
                    continue
                for role in ("drums", "bass"):
                    notes = song.part_notes(s, _part(s, role))
                    _, at = _bar(notes, s, k, b)
                    assert not _sounding(notes, at + cut, at + 4), (seed, role, k, b)
        assert twists == {"long", "twist"}

    def test_a_lift_between_the_two_drops_keeps_its_build(self, monkeypatch):
        s = _spec(monkeypatch)
        s["sections"] = SECTIONS[:4] + [{"name": "hook", "bars": 8}, {"name": "verse", "bars": 8},
                                        {"name": "hook", "bars": 8}]
        plan = song.break_plan(song.validate(s))
        assert plan[(1, 15)][0] == "stop" and (3, 7) not in plan and (5, 7) in plan

    def test_a_drumless_section_before_the_last_lift_is_the_second_drop(self, monkeypatch):
        s = _spec(monkeypatch)
        s["sections"] = SECTIONS[:3] + [{"name": "bridge", "bars": 8}, {"name": "hook", "bars": 8}]
        plan = song.break_plan(song.validate(s))
        assert [key for key, v in plan.items() if v[0] == "stop"] == [(1, 15)]

    def test_every_8th_bar_inside_a_verse_breaks(self, monkeypatch):
        s = _spec(monkeypatch)
        plan = song.break_plan(s)
        assert plan[(1, 7)][0] in song.BREAK_KINDS
        assert (1, 3) not in plan and (2, 3) not in plan    # hooks keep going until the drop
        assert all(kind in song.BREAK_KINDS + ("stop",) for kind, _ in plan.values())

    @pytest.mark.parametrize("seed", range(1, 13))
    def test_a_break_silences_what_it_says(self, monkeypatch, seed):
        s = _spec(monkeypatch, seed=seed)
        kind, cut = song.break_plan(s)[(1, 7)]
        drums_all = song.part_notes(s, _part(s, "drums"))
        bass_all = song.part_notes(s, _part(s, "bass"))
        drums, at = _bar(drums_all, s, 1, 7)
        if kind == "kick":
            assert drums and all(n.pitch in song.KICK_PITCHES for n in drums)
        else:
            assert not _sounding(drums_all, at + cut, at + 4)
            assert not _sounding(bass_all, at + cut, at + 4)
        nxt, _ = _bar(drums_all, s, 1, 8)
        assert any(n.pitch in song.KICK_PITCHES for n in nxt)    # the beat comes back

    def test_kinds_vary_by_seed(self, monkeypatch):
        kinds = {song.break_plan(_spec(monkeypatch, seed=seed))[(1, 7)][0] for seed in range(1, 25)}
        assert kinds == set(song.BREAK_KINDS)

    def test_an_rnb_bass_drops_with_the_drums(self, monkeypatch):
        s = _spec(monkeypatch, "r&b", seed=3)
        bass = song.part_notes(s, _part(s, "bass"))
        for (k, b), (kind, cut) in song.break_plan(s).items():
            if kind != "kick":
                _, at = _bar(bass, s, k, b)
                assert not _sounding(bass, at + cut, at + 4), (k, b, kind)

    def test_keys_play_through(self, monkeypatch):
        s = _spec(monkeypatch)
        plain = {k: v for k, v in s.items() if k != "breaks"}
        assert song.part_notes(s, _part(s, "keys")) == song.part_notes(plain, _part(plain, "keys"))

    def test_without_breaks_nothing_changes(self, monkeypatch):
        s = _spec(monkeypatch)
        plain = {k: v for k, v in s.items() if k != "breaks"}
        assert song.break_plan(plain) == {}
        drums = song.part_notes(plain, _part(plain, "drums"))
        notes, at = _bar(drums, plain, 1, 7)
        assert _sounding(drums, at + 2.0, at + 4)


class TestBreaksReviewRound1:
    """Codex's review of the beat drops, round 1 (C1, C2), its tests as written."""

    def test_early_snare_returns_after_verse_break_and_build_stop(self, monkeypatch):   # C1
        from cli_anything.logic_pro.core.midi import Note

        def bar(i):
            return [Note(0, .1, 38, 110), Note(0, .1, 36, 120)]
        s = _spec(monkeypatch, "trap with early claps", seed=4, bar_fn=bar)
        drums = song.part_notes(s, _part(s, "drums"))
        for lo, hi in [(44, 48), (79, 80)]:
            assert not _sounding(drums, lo, hi)
            assert any(n.pitch == 38 and n.start == hi for n in drums)

    def test_kick_break_cuts_incoming_non_kick(self):   # C2
        from cli_anything.logic_pro.core.midi import Note

        kick = Note(4., .25, 36, 100)
        notes = [Note(3.5, 1., 42, 90), kick]
        out = song._breaks(notes, {(0, 1): ("kick", 0.)}, [{"start_beat": 0}], True)
        assert _sounding(out, 4, 8) == [kick]


class TestDrumsAloneLift:
    """One Twenty (2026-12-17): a drums-only chorus rose 0.9 dB, the verse's beat played harder.
    In a song the bass and chords open up in the lift; drums alone open the hats, crash and
    add a kick."""

    @staticmethod
    def _spec(**drums):
        return {"genre": "pop", "tempo": 120, "key": "C major", "seed": 1, "progression": "I V",
                "sections": [{"name": "verse", "bars": 8}, {"name": "chorus", "bars": 8}],
                "parts": [{"name": "Drums", "role": "drums", "sound": ["SoCal"], **drums}]}

    @staticmethod
    def _count(spec, pitch, lo, hi):
        from cli_anything.logic_pro.core import song
        notes = song.part_notes(song.validate(spec), spec["parts"][0])
        return sorted(round(n.start, 2) for n in notes if n.pitch == pitch and lo <= n.start < hi)

    def test_the_chorus_opens_the_hats_and_crashes(self):
        s = self._spec()
        assert self._count(s, 49, 0, 32) == [] and self._count(s, 49, 32, 64) == [32.0, 48.0]
        assert len(self._count(s, 46, 32, 64)) >= 24 > 4 >= len(self._count(s, 46, 0, 28))
        opened = self._count(s, 46, 32, 64)
        assert not set(opened) & set(self._count(s, 42, 32, 64))     # in place of the closed hat

    def test_the_chorus_kicks_once_more_in_every_bar(self):
        """One Twenty 2 (2026-12-19): open hats and crashes added 1.9 dB above 6 kHz and nothing
        to the level, which the kick sets: the chorus still rose 0.95 and 0.91 dB."""
        s = self._spec()
        for b in range(7):      # the 8th bar ends in a fill
            verse = self._count(s, 36, 4 * b, 4 * b + 4)
            chorus = [k - 32 for k in self._count(s, 36, 32 + 4 * b, 36 + 4 * b)]
            added = sorted(set(chorus) - set(verse))
            assert len(chorus) == len(verse) + 1 and set(verse) < set(chorus)
            assert added[0] % 0.5 == 0                                  # on an 8th of its own
            assert all(abs(added[0] - k) > 0.25 for k in verse)
            assert added[0] not in {x for p in (37, 38, 39, 40) for x in self._count(s, p, 0, 32)}

    def test_a_bar_with_no_room_keeps_its_kicks(self):
        from cli_anything.logic_pro.core import song
        full = [song.Note(k / 2, 0.1, 36, 100) for k in range(8)]
        assert [n.start for n in song.alone_lift(full, 1, None) if n.pitch == 36] == \
            [n.start for n in full]
        assert not [n for n in song.alone_lift([song.Note(1.0, 0.1, 38, 100)], 1, None)
                    if n.pitch == 36]       # a bar without a kick stays without one

    def test_with_another_part_playing_the_drums_are_unchanged(self):
        s = self._spec()
        s["parts"].append({"name": "Keys", "role": "keys", "sound": ["Studio Grand"]})
        assert self._count(s, 49, 0, 64) == [] and len(self._count(s, 46, 32, 64)) <= 4

    def test_an_fx_part_is_no_company(self):
        s = self._spec()
        s["parts"].append({"name": "Swell", "role": "fx", "effect": "swell", "sound": ["Cymbal Swell"]})
        assert self._count(s, 49, 32, 64) == [32.0, 48.0]

    def test_sparse_hats_stay_sparse(self):
        s = self._spec(hats="sparse")
        assert len(self._count(s, 46, 32, 64)) <= 4 and self._count(s, 49, 32, 64) == [32.0, 48.0]
