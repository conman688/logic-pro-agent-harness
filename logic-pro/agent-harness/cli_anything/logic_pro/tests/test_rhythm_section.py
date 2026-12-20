"""H4 step 1: one rhythm section. Kick, backbeat, hats and the 808 come from one plan per bar.

Codex's review (2026-12-15) of High Ground: the 808 covered 30.4 of the hook's 32 beats, the
kick and 808 came from two generators that never saw each other, and all 66 hook hats were
velocity 121-127. The Trap Drummer plays half-time: its snare is on beat 3 (2.0), not 2 and 4."""
import pytest

from cli_anything.logic_pro.core import drummer, song
from cli_anything.logic_pro.core.midi import Note
from cli_anything.logic_pro.tests import test_song

KICKS = (35, 36)


def trap_bar(bar: int) -> list[Note]:
    """Half-time trap, as the Trap Drummer plays it at 155 (cache trap-155.json): snare on 3."""
    notes = [Note(0.0, 0.25, 36, 120), Note(1.75, 0.25, 36, 110),   # 1.75: right before the snare
             Note(2.5, 0.25, 36, 115), Note(3.5, 0.25, 36, 100),
             Note(2.0, 0.25, 38, 120), Note(2.0, 0.25, 39, 110)]
    notes += [Note(i * 0.25, 0.1, 42, 121 + (i % 7)) for i in range(16)]   # flat, as measured
    if bar == 0:
        notes.append(Note(0.0, 1.0, 49, 115))                     # the Drummer's crash, on the kick
    return notes


def _fake(monkeypatch, bar_fn=trap_bar):
    notes = [[n.start + 4 * b, n.length, n.pitch, n.velocity] for b in range(8) for n in bar_fn(b)]
    monkeypatch.setattr(drummer, "performance", lambda style, tempo: {
        "style": style, "tempo": tempo, "bars": 8, "notes": notes})


def _brief(monkeypatch, text, bar_fn=trap_bar, **kw):
    _fake(monkeypatch, bar_fn)
    return test_song.TestSeed._brief(test_song.TestSeed(), monkeypatch, text, **kw)


def _part(spec, role):
    return next(p for p in spec["parts"] if p["role"] == role)


def _notes(spec, role):
    return song.part_notes(spec, _part(spec, role))


def _hook(spec):
    return next(s for s in song.timeline(spec) if s["name"] == "hook")


def _in(notes, sec, pitches=None, last_bar=False):
    hi = sec["start_beat"] + 4 * (sec["bars"] - (0 if last_bar else 1))
    return [n for n in notes if sec["start_beat"] <= n.start < hi
            and (pitches is None or n.pitch in pitches)]


class TestBrief:
    def test_hip_hop_profiles_get_the_rhythm_section(self, monkeypatch):
        t = _brief(monkeypatch, "trap", seed=1)
        assert t["rhythm_section"] is True and _part(t, "bass")["follow"] == "kick"
        song.validate(t)
        r = _brief(monkeypatch, "r&b", seed=1)
        assert r["rhythm_section"] is True and "follow" not in _part(r, "bass")   # R&B bass sings
        # house has no rhythm section: no crash is added (this source has none of its own)
        h = _brief(monkeypatch, "house", seed=1,
                   bar_fn=lambda b: [n for n in trap_bar(b) if n.pitch != song.LIFT_CRASH])
        assert "rhythm_section" not in h and "follow" not in _part(h, "bass")

    def test_validate_rejects_an_unknown_follow(self, monkeypatch):
        t = _brief(monkeypatch, "trap", seed=1)
        _part(t, "bass")["follow"] = "snare"
        with pytest.raises(ValueError, match="follow"):
            song.validate(t)


class TestBackbeat:
    def test_backbeats_come_from_the_source(self):
        assert song.backbeats([trap_bar(b) for b in range(8)]) == (2.0,)
        two_four = [[Note(0.0, 0.25, 36, 110), Note(1.0, 0.25, 38, 110), Note(3.01, 0.25, 38, 110)]]
        assert song.backbeats(two_four * 4) == (1.0, 3.0)
        assert song.backbeats([[Note(0.0, 0.25, 36, 110)]]) == (1.0, 3.0)    # none: 2 and 4

    def test_late_claps_move_a_half_time_snare(self, monkeypatch):
        # H3's move_backbeat only knew beats 2 and 4: on the real Trap Drummer it moved nothing
        base = _brief(monkeypatch, "trap", seed=1)
        late = _brief(monkeypatch, "trap with late claps", seed=1)
        shift = song.BACKBEAT_MS / 1000 * late["tempo"] / 60
        b0 = sorted(n.start for n in _in(_notes(base, "drums"), _hook(base), (38, 39)))
        b1 = sorted(n.start for n in _in(_notes(late, "drums"), _hook(late), (38, 39)))
        assert b0 and [round(x, 6) for x in b1] == [round(x + shift, 6) for x in b0]


class TestEightOhEight:
    def test_808_starts_only_on_kicks_and_lets_go_before_each_backbeat(self, monkeypatch):
        s = _brief(monkeypatch, "trap", seed=1)
        hook = _hook(s)
        drums, bass = _notes(s, "drums"), _in(_notes(s, "bass"), hook)
        kicks = {round(n.start, 3) for n in _in(drums, hook, KICKS)}
        stops = [n.start for n in _in(drums, hook, song.SNARE_PITCHES)
                 if n.velocity >= song.GHOST_MAX * song.QUIET_VELOCITY]
        assert bass and {round(n.start, 3) for n in bass} <= kicks
        for n in bass:
            for t in stops:
                assert not (n.start < t < n.start + n.length + song.RELEASE_BEATS - 1e-6), (n, t)

    def test_a_kick_just_before_the_backbeat_stands_alone(self, monkeypatch):
        s = _brief(monkeypatch, "trap", seed=1)
        hook = _hook(s)
        starts = {round(n.start - hook["start_beat"], 3) % 4 for n in _in(_notes(s, "bass"), hook)}
        assert 1.75 not in starts and 0.0 in starts and 2.5 in starts

    def test_808_leaves_room(self, monkeypatch):
        s = _brief(monkeypatch, "trap", seed=1)
        hook = _hook(s)
        bass = _in(_notes(s, "bass"), hook)
        covered = sum(n.length for n in bass) / (4 * (hook["bars"] - 1))
        # High Ground's 808: 30.4 of 32 beats (0.95). This bar's four kicks give 0.77: beat 1
        # rings to just before the snare, the kick before it stands alone, the rest are short
        assert covered <= 0.8

    def test_a_bass_that_does_not_follow_keeps_its_pattern(self, monkeypatch):
        s = _brief(monkeypatch, "r&b", seed=1)
        hook = _hook(s)
        plain = {k: v for k, v in s.items() if k != "rhythm_section"}
        assert _in(_notes(s, "bass"), hook) == _in(_notes(plain, "bass"), hook)


class TestHatsAndCrashes:
    def test_hats_are_accented(self, monkeypatch):
        s = _brief(monkeypatch, "trap", seed=1)
        hats = sorted((n.start, n.velocity) for n in _in(_notes(s, "drums"), _hook(s), song.HAT_PITCHES))
        assert len({v for _, v in hats}) >= 3
        quarters = [v for t, v in hats if abs(t - round(t)) < 0.02]
        offs = [v for t, v in hats if abs(t * 2 - round(t * 2)) < 0.02 and abs(t - round(t)) >= 0.02]
        assert sorted(quarters)[len(quarters) // 2] > sorted(offs)[len(offs) // 2]
        eighth = None
        for t, v in hats:
            if abs(t * 2 - round(t * 2)) < 0.02:
                eighth = v
            elif eighth is not None:
                assert v < eighth, (t, v, eighth)

    def test_a_drummer_crash_on_a_kick_is_kept(self, monkeypatch):
        _fake(monkeypatch)
        bars = song.drum_source_bars({"tempo": 155.0, "genre": "trap"},
                                     {"source": "drummer", "style": "Trap"})
        assert any(n.pitch == 49 and n.start == 0.0 for n in bars[0])

    def test_each_lift_opens_with_a_crash(self, monkeypatch):
        s = _brief(monkeypatch, "trap", seed=1)
        drums = _notes(s, "drums")
        for sec in song.timeline(s):
            if sec["name"] in song.LIFT_SECTIONS:
                assert any(n.pitch == song.LIFT_CRASH and abs(n.start - sec["start_beat"]) < 0.01
                           for n in drums), sec
        # house has no rhythm section: no crash is added (this source has none of its own)
        h = _brief(monkeypatch, "house", seed=1,
                   bar_fn=lambda b: [n for n in trap_bar(b) if n.pitch != song.LIFT_CRASH])
        hook = _hook(h)
        assert not [n for n in _notes(h, "drums") if n.pitch == song.LIFT_CRASH
                    and abs(n.start - hook["start_beat"]) < 0.01]


class TestEightOhEightTail:
    def test_cc11_closes_each_808_note(self, monkeypatch):
        # Let Go (2026-12-15): the 808 Bass patch rang ~300 ms past note-off, 3.5 dB under its
        # body at the clap. CC11 (expression) closes it at note-off and opens it at the next note
        s = _brief(monkeypatch, "trap", seed=1)
        bass = _part(s, "bass")
        notes, cc = _notes(s, "bass"), song.part_controls(s, bass)
        assert notes and all(c.control == 11 for c in cc)
        at = {round(c.start, 6): c.value for c in cc}
        for n in notes:
            assert at[round(n.start, 6)] == 127
            end = n.start + n.length
            assert at[round(end, 6)] == 0 or any(abs(m.start - end) < 1e-6 for m in notes)
            # a fade, not a step (a step clicked: +20 dB above 1 kHz at note-off)
            fade = [c.value for c in cc if end - song.EIGHT08_FADE_BEATS - 1e-6 < c.start < end - 1e-6]
            assert fade == sorted(fade, reverse=True) and len(fade) >= 3 and 0 < fade[-1] < 127

    def test_a_bass_that_does_not_follow_has_no_controls(self, monkeypatch):
        s = _brief(monkeypatch, "r&b", seed=1)
        assert song.part_controls(s, _part(s, "bass")) == []


class TestReviewRound1:
    """Codex's H4 review, round 1 (C1-C6)."""

    def test_flam_starts_one_808(self):
        notes = song.eight_oh_eight([0.0, 0.02, 1.0], [], 0.0, "Cm")
        assert [n.start for n in notes] == [0.0, 1.0]

    @pytest.mark.parametrize("velocity, start", [(44, 48.0), (50, 16.0)])
    def test_stops_preserve_source_snare_class(self, monkeypatch, velocity, start):
        def bar(i):
            return [Note(0, .1, 36, 100), Note(1, .1, 38, velocity), Note(2, .1, 39, 120)]
        s = _brief(monkeypatch, "trap", bar_fn=bar, seed=1)
        n = next(n for n in _notes(s, "bass") if n.start == start)
        if velocity < song.GHOST_MAX:
            assert n.length > 1
        else:
            assert n.length <= 1 - song.RELEASE_BEATS

    def test_lift_has_one_downbeat_crash(self, monkeypatch):
        s = _brief(monkeypatch, "trap", seed=1)
        t = _hook(s)["start_beat"]
        assert len([n for n in _notes(s, "drums")
                    if n.pitch == song.LIFT_CRASH and n.start == t]) == 1

    def test_follow_has_no_onsets_without_drums(self, monkeypatch):
        s = _brief(monkeypatch, "trap", seed=1)
        _part(s, "drums")["play"] = ["hook"]
        song.validate(s)
        assert not [n for n in _notes(s, "bass") if 16 <= n.start < _hook(s)["start_beat"]]

    def test_busy_verse_keeps_the_accent_after_jitter(self, monkeypatch):
        def bar(i):
            return [Note(j * .5, .1, 42, 55) for j in range(8)]
        s = _brief(monkeypatch, "trap with busy hats", bar_fn=bar, seed=1)
        hats = {n.start: n.velocity for n in _notes(s, "drums") if n.pitch == 42}
        assert hats[30.75] < hats[30.5]

    def test_recurring_downbeat_snare_is_detected(self):
        bars = [[Note(0.0, .25, 38, 110)]] * 4
        assert song.backbeats(bars) == (0.0,)


class TestReviewRound2:
    """Codex's H4 review, round 2 (C8-C10)."""

    @pytest.mark.parametrize("t", [0.10, 0.15])
    def test_flam_at_layer_boundary(self, t):
        ns = song.eight_oh_eight([t, round(t + song.LAYER_BEATS, 4)], [], 0.0, "Cm")
        assert [n.start for n in ns] == [t]

    def test_soft_busy_hook_keeps_sixteenth_below_eighth(self, monkeypatch):
        def bar(i):
            return [Note(j * .5, .1, 42, 26) for j in range(8)]
        s = _brief(monkeypatch, "trap with busy hats", bar_fn=bar, seed=1)
        hats = {n.start: n.velocity for n in _notes(s, "drums") if n.pitch == 42}
        assert hats[55.75] < hats[55.5]

    def test_soft_busy_hats_without_a_rhythm_section(self):
        # the same floor in H3's busy hats: an 8th too soft for the gap is raised to hold it
        src = [Note(j * .5, .1, 42, 10) for j in range(8)]
        hats = sorted((n.start, n.velocity) for n in song.hat_density(src, "busy", True))
        eighth = None
        for t, v in hats:
            if abs(t * 2 - round(t * 2)) < 0.02:
                eighth = v
            else:
                assert v + song.BUSY_ACCENT_GAP <= eighth, (t, v, eighth)

    def test_early_drop_downbeat_survives_cut(self, monkeypatch):
        def bar(i):
            return [Note(0., .25, 38, 110), Note(.5, .25, 36, 100)]
        s = _brief(monkeypatch, "trap with early claps", bar_fn=bar, seed=1)
        s["sections"] = [dict(name="verse", bars=4), dict(name="drop", bars=4)]
        for part in s["parts"]:
            part["play"] = "all"
        song.validate(s)
        drums = _notes(s, "drums")
        assert not any(16 - song.CUT_BEATS <= n.start < 16 for n in drums)
        assert any(n.pitch == 38 and n.start == 16 for n in drums)


class TestReviewRound3:
    """Codex's H4 review, round 3 (C11)."""

    def test_soft_busy_hook_preserves_both_hat_accents(self, monkeypatch):
        def bar(i):
            return [Note(j * .5, .1, 42, 26) for j in range(8)]
        s = _brief(monkeypatch, "trap with busy hats", bar_fn=bar, seed=1)
        hats = {n.start: n.velocity for n in _notes(s, "drums") if n.pitch == 42}
        for t in range(48, 76):
            assert hats[t] > hats[t + .5] > hats[t + .75], t


def _rolls(notes, sec):
    """The section's rolls: each 8th with a hat off the 16th grid, and the hats inside it (a
    1/32 roll's middle hit is on the 16th)."""
    hats = sorted(_in(notes, sec, song.HAT_PITCHES, last_bar=True), key=lambda n: n.start)
    eighths = {int(n.start * 2) / 2 for n in hats if abs(n.start * 4 - round(n.start * 4)) > 0.02}
    return {at: [n for n in hats if at + 1e-6 < n.start < at + 0.5 - 1e-6] for at in sorted(eighths)}


class TestHatRolls:
    """H4 step 2: 1/32 and triplet hat rolls with velocity ramps, planned per bar. The Trap
    Drummer plays 4 32nd hats in 8 bars (cache trap-155.json, all velocity 127): rolls come
    from the plan, not the source."""

    def test_trap_gets_rolls_and_rnb_and_boom_bap_do_not(self, monkeypatch):
        t = _brief(monkeypatch, "trap", seed=1)
        assert t["hat_rolls"] is True
        song.validate(t)
        for text in ("r&b", "boom bap"):
            assert "hat_rolls" not in _brief(monkeypatch, text, seed=1)

    def test_validate_checks_hat_rolls(self, monkeypatch):
        t = _brief(monkeypatch, "trap", seed=1)
        with pytest.raises(ValueError, match="hat_rolls"):
            song.validate({**t, "hat_rolls": "yes"})
        with pytest.raises(ValueError, match="hat_rolls"):
            song.validate({k: v for k, v in t.items() if k != "rhythm_section"})

    @pytest.mark.parametrize("seed", range(1, 25))
    def test_rolls_sit_on_the_32nd_or_triplet_grid_and_ramp(self, monkeypatch, seed):
        s = _brief(monkeypatch, "trap", seed=seed)
        drums = _notes(s, "drums")
        found = 0
        for sec in song.timeline(s):
            for at, run in _rolls(drums, sec).items():
                found += 1
                gaps = {round(b.start - a.start, 4) for a, b in zip(run, run[1:])}
                assert gaps in ({0.125}, {round(1 / 6, 4)}), (at, run)
                assert all(at < n.start < at + song.ROLL_BEATS for n in run)
                v = [n.velocity for n in run]   # after the jitter and a verse's scaling
                assert len(v) >= 2 and (v == sorted(set(v)) or v == sorted(set(v), reverse=True)), v
        assert found

    def test_the_hook_rolls_more_than_the_verse(self, monkeypatch):
        s = _brief(monkeypatch, "trap", seed=1)
        drums = _notes(s, "drums")
        per_bar = {}
        for sec in song.timeline(s):
            if sec["name"] in ("hook", "verse") and song._plays(_part(s, "drums"), sec["name"]):
                per_bar.setdefault(sec["name"], []).append(len(_rolls(drums, sec)) / sec["bars"])
        assert min(per_bar["hook"]) > max(per_bar["verse"]) > 0

    def test_rolls_change_only_the_hats(self, monkeypatch):
        s = _brief(monkeypatch, "trap", seed=3)
        plain = {k: v for k, v in s.items() if k != "hat_rolls"}
        assert _notes(s, "bass") == _notes(plain, "bass")
        rolled = [n for n in _notes(s, "drums") if n.pitch not in song.HAT_PITCHES]
        base = [n for n in _notes(plain, "drums") if n.pitch not in song.HAT_PITCHES]
        # the jitter is one seeded stream over the bar's notes: more hats move its draws, so
        # the other pieces keep their place and pitch, and their velocity within the jitter
        assert [(n.start, n.length, n.pitch) for n in rolled] == \
            [(n.start, n.length, n.pitch) for n in base]
        assert all(abs(a.velocity - b.velocity) <= 2 * song.DRUM_HUMANIZE_VEL
                   for a, b in zip(rolled, base))
        assert _notes(s, "drums") == _notes(s, "drums")    # the same seed, the same plan

    def test_a_roll_ramps_from_the_8th_it_follows(self):
        bar = song.accent_hats([Note(i * 0.5, 0.1, 42, 110) for i in range(8)])
        up = song.hat_rolls(bar, [(3.5, 0.125, True)])
        run = sorted((n for n in up if 3.5 < n.start < 4.0), key=lambda n: n.start)
        lead = next(n.velocity for n in up if n.start == 3.5)
        assert [n.velocity for n in run] == [song._between_cap(lead) - song.BUSY_ACCENT_GAP * k
                                             for k in (2, 1, 0)]
        down = song.hat_rolls(bar, [(1.5, 1 / 6, False)])
        run = sorted((n for n in down if 1.5 < n.start < 2.0), key=lambda n: n.start)
        assert len(run) == 2 and run[0].velocity - run[1].velocity == song.BUSY_ACCENT_GAP

    def test_no_roll_without_its_8th_or_room_for_the_ramp(self):
        bar = song.accent_hats([Note(i * 0.5, 0.1, 42, 110) for i in range(7)])   # no 3.5
        assert song.hat_rolls(bar, [(3.5, 0.125, True)]) == bar
        soft = song.accent_hats([Note(i * 0.5, 0.1, 42, 40) for i in range(8)])
        assert song.hat_rolls(soft, [(3.5, 0.125, True)]) == soft    # 3 steps of 17 do not fit

    def test_the_plan_owns_the_rolls(self, monkeypatch):
        # the source's own 32nds (the Trap Drummer's 2.125 and 2.375) give way to the plan
        def bar(i):
            return trap_bar(i) + [Note(2.125, 0.1, 42, 127), Note(2.375, 0.1, 42, 127)]
        s = _brief(monkeypatch, "trap", bar_fn=bar, seed=1)
        drums = _notes(s, "drums")
        for sec in song.timeline(s):   # half time (a clap on 3): rolls lead into 3 or the next 1
            assert {(at - sec["start_beat"]) % 4 for at in _rolls(drums, sec)} <= {1.5, 3.5}

    @pytest.mark.parametrize("seed", (7, 12, 5359))
    def test_hook_rolls_vary(self, monkeypatch, seed):
        # crc32 % 2 (song._index) gave every hook bar of seed 7 the same place, step and ramp
        s = _brief(monkeypatch, "trap", seed=seed)
        drums, kinds = _notes(s, "drums"), set()
        for sec in song.timeline(s):
            if sec["name"] == "hook":
                for at, run in _rolls(drums, sec).items():
                    kinds.add(((at - sec["start_beat"]) % 4, len(run), run[0].velocity < run[-1].velocity))
        assert len(kinds) >= 3, kinds


class TestHatRollsSelfReview:
    """Self review of H4 step 2 (Codex out): swing and swung sources."""

    def test_swing_keeps_rolls_even(self, monkeypatch):
        # swing moves the odd 16ths: a 1/32 roll's middle hit went 1.75 -> 1.79 at swing 58
        s = _brief(monkeypatch, "trap", seed=7)
        s["swing"] = 58.0
        _part(s, "drums")["source"] = "grid"
        _part(s, "drums").pop("style", None)
        drums = _notes(s, "drums")
        found = 0
        for sec in song.timeline(s):
            for at, run in _rolls(drums, sec).items():
                if len(run) < 2:
                    continue    # a swung 16th (x.79), not a roll
                found += 1
                gaps = [round(b.start - a.start, 4) for a, b in zip(run, run[1:])]
                assert len(set(gaps)) == 1, (at, run)
        assert found

    def test_a_swung_source_keeps_its_hats(self, monkeypatch):
        # a boom-bap Drummer's 16ths sit 0.02-0.08 off the grid: an off-the-16th strip deleted
        # them all; only the 8ths a roll fills give theirs way (Codex C2 found the same)
        def swung(b):
            return [Note(0.0, .1, 36, 110), Note(2.0, .1, 38, 110)] + \
                [Note(i * 0.5, .1, 42, 90) for i in range(8)] + \
                [Note(i * 0.5 + 0.29, .1, 42, 60) for i in range(8)]
        s = _brief(monkeypatch, "trap", bar_fn=swung, seed=7)
        plain = {k: v for k, v in s.items() if k != "hat_rolls"}
        rolled, base = _notes(s, "drums"), _notes(plain, "drums")
        windows = [(sec, at) for sec in song.timeline(s) for at in _rolls(rolled, sec)
                   if any(abs(n.start - at - 0.125) < 1e-6 or abs(n.start - at - 1 / 6) < 1e-6
                          for n in rolled)]
        assert windows
        starts = {round(n.start, 6) for n in rolled if n.pitch == 42}
        for n in base:
            if n.pitch == 42 and not any(at < n.start < at + 0.5 for _, at in windows):
                assert round(n.start, 6) in starts, n


class TestRollsReviewRound1:
    """Codex's review of H4 step 2, round 1 (C1-C5), its tests as written."""

    @pytest.mark.parametrize("swing", [60, 75])
    def test_programmed_roll_keeps_its_grid(self, monkeypatch, swing):   # C1
        s = _brief(monkeypatch, "programmed trap", seed=1)
        s["swing"] = swing
        song.validate(s)
        hits = [n.start for n in _notes(s, "drums") if n.pitch == 42 and 31.5 < n.start < 32]
        assert hits == [31.625, 31.75, 31.875]

    def test_mixed_trap_keeps_swung_eighths_in_unrolled_bar(self, monkeypatch):   # C2
        def bar(i):
            return [Note(2, .1, 38, 120), Note(0, .1, 36, 100)] + [
                Note(j * .5 + (.04 if j % 2 else 0), .1, 42, 120) for j in range(8)]
        s = _brief(monkeypatch, "trap with boom bap drums", bar_fn=bar, seed=1)
        assert _part(s, "drums")["style"] == "Boom Bap"
        t = _hook(s)["start_beat"]
        hats = [n.start - t for n in _notes(s, "drums") if n.pitch == 42 and t <= n.start < t + 4]
        assert hats == pytest.approx([0, .54, 1, 1.54, 2, 2.54, 3, 3.54])

    def test_roll_keeps_early_next_quarter(self):   # C3
        bar = song.accent_hats([Note(t, .1, 42, 120) for t in (1.5, 1.75, 1.99)])
        out = song.hat_rolls(bar, [(1.5, 1 / 6, True)])
        assert any(n.start == 1.99 for n in out)
        assert not any(n.start == 1.75 for n in out)

    @pytest.mark.parametrize("step", song.ROLL_STEPS)
    def test_same_pitch_lead_ends_by_first_roll_hit(self, step):   # C4
        out = song.hat_rolls([Note(1.5, .25, 42, 100)], [(1.5, step, True)])
        lead, first = sorted(out, key=lambda n: n.start)[:2]
        assert lead.start + lead.length <= first.start + 1e-6

    def test_roll_recognizes_slightly_late_eighth(self):   # C5
        bar = song.accent_hats([Note(t, .1, 42, 120) for t in (1.51, 3.51)])
        plan = song.roll_plan(bar, (2.0,), True, 1, 4., 1, "hook")
        assert plan
        out = song.hat_rolls(bar, plan)
        assert len(out) > len(bar)
        assert {1.51, 3.51} <= {n.start for n in out}


class TestRollsReviewFollowUp:
    """Codex's follow-up after PR #25 (C6, C7), its tests as written."""

    @pytest.mark.parametrize("step", song.ROLL_STEPS)
    def test_roll_ends_by_early_next_hat(self, step):   # C6
        bar = song.accent_hats([Note(t, .1, 42, 120) for t in (1.5, 1.75, 1.99)])
        hats = sorted(song.hat_rolls(bar, [(1.5, step, True)]), key=lambda n: n.start)
        assert hats[-1].start == 1.99
        assert hats[-2].start + hats[-2].length <= hats[-1].start + 1e-6

    def test_source_roll_keeps_late_anchors(self):   # C7
        notes = [Note(t, .1, 42, 100) for t in (1.54, 1.665, 1.79, 1.915, 2.04)]
        kept = song.source_rolls(notes)
        assert {1.54, 2.04} <= {n.start for n in kept}
