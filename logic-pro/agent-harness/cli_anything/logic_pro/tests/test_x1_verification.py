"""X1 batch 2 (verification): Codex adversarial review findings C10-C16 and C33.

Each test reproduces the finding's evidence first (reviews/X1-adversarial-review.md); the
thresholds the fixes use were checked against the songs already built in ~/Music/Logic
(X1_FINDINGS.md, "Calibration")."""
from __future__ import annotations

import json
from unittest import mock

import numpy as np
import pytest
from click.testing import CliRunner

from cli_anything.logic_pro import logic_pro_cli
from cli_anything.logic_pro.core import analysis as an
from cli_anything.logic_pro.core import audio
from cli_anything.logic_pro.core import octave as _octave
from cli_anything.logic_pro.core import song
from cli_anything.logic_pro.tests.test_song import FakeLogic, run_build

SR = 44100
RNG = np.random.default_rng(11)
_REAL_MEASURE = _octave.measure      # conftest stubs it per test; captured at import


def A(x):
    return an.Audio(samples=np.asarray(x, dtype=float), sr=SR, channels=1, bit_depth=24)


def tone(hz, seconds, amp=0.3):
    t = np.arange(int(seconds * SR)) / SR
    return amp * np.sin(2 * np.pi * hz * t)


def burst(seconds, lo, hi, amp):
    n = int(seconds * SR)
    spec = np.fft.rfft(RNG.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    spec[(f < lo) | (f > hi)] = 0
    x = np.fft.irfft(spec, n)
    return amp * x / np.max(np.abs(x)) * np.exp(-np.arange(n) / (0.05 * SR))


def place(total, *parts):
    out = np.zeros(int(total * SR))
    for t, x in parts:
        a = int(t * SR)
        out[a:a + len(x)] += x[:len(out) - a]
    return out


def piece(checks, name):
    return next(c for c in checks if c["piece"] == name)


# ── C11: truncated melodic and FX stems ──────────────────────────────────

class TestC11Truncated:
    def test_notes_past_the_end_of_the_stem_fail(self):
        [item] = an.check_melodic(A(tone(440, 1)), [(0, 69), (2, 60), (3, 62), (4, 64)])
        assert item["passed"] is False
        assert item["missing_notes"] == 3
        assert "end" in item["reason"]

    def test_a_silent_final_section_fails(self):
        # eight notes; the last four (the final hook) never sound
        x = place(8.5, *[(t, tone(440, 0.8)) for t in range(4)])
        [item] = an.check_melodic(A(x), [(t, 69) for t in range(8)])
        assert item["passed"] is False
        assert item["silent_notes"] == 4

    def test_a_whole_stem_still_passes(self):
        x = place(4.5, *[(t, tone(440, 0.8)) for t in range(4)])
        [item] = an.check_melodic(A(x), [(t, 69) for t in range(4)])
        assert item["passed"] is True
        assert item["missing_notes"] == 0 and item["silent_notes"] == 0

    def test_fx_span_past_the_end_fails(self):
        ramp = 0.3 * np.arange(SR) / SR
        out = an.check_fx(A(ramp), {"spans": [(0, 1), (5, 6)]})
        rise = piece(out, "rise")
        assert rise["passed"] is False
        assert rise["missing_spans"] == 1


# ── C12: a sustained tone is not a kick ─────────────────────────────────

class TestC12SustainedKick:
    def test_a_continuous_sine_fails_the_kick(self):
        checks = an.check_drums(A(tone(80, 1)), [(t, 36) for t in (.2, .4, .6, .8)])
        assert piece(checks, "kick")["passed"] is False

    def test_real_kicks_with_long_tails_pass(self):
        t = np.arange(int(0.45 * SR)) / SR
        k = 0.9 * np.sin(2 * np.pi * (50 + 60 * np.exp(-t * 30)) * t) * np.exp(-t / 0.3)
        x = place(2.5, *[(s, k) for s in (0, .5, 1, 1.5)])
        checks = an.check_drums(A(x), [(s, 36) for s in (0, .5, 1, 1.5)])
        assert piece(checks, "kick")["passed"] is True


# ── C13: a hat alone cannot certify a crash ─────────────────────────────

def _kick(seconds=0.25, amp=0.4):
    return tone(80, seconds, amp) * np.exp(-np.arange(int(seconds * SR)) / (0.08 * SR))


class TestC13CrashEvidence:
    def test_one_burst_under_hat_and_crash_proves_neither(self):
        x = place(1.5, (0.5, burst(0.05, 7500, 8500, 0.3)))
        checks = an.check_drums(A(x), [(0.5, 42), (0.5, 49)])
        assert piece(checks, "cymbal")["passed"] is not True
        assert piece(checks, "hat")["passed"] is not True

    def test_open_hat_ring_does_not_certify_a_layered_crash(self):
        x = place(2.0, (0.25, _kick()), (1.25, _kick()),
                  (0.25, 0.12 * burst(0.25, 7500, 8500, 1.0) / 0.3 * 0.3))
        onsets = [(0.25, 36), (0.25, 46), (0.25, 49), (1.25, 36)]
        assert piece(an.check_drums(A(x), onsets), "cymbal")["passed"] is not True

    def test_a_ringing_crash_over_matched_kicks_passes(self):
        crash = 0.3 * burst(0.6, 4000, 16000, 1.0) * np.exp(-np.arange(int(0.6 * SR)) / (0.3 * SR)) \
            / np.exp(-np.arange(int(0.6 * SR)) / (0.05 * SR)).clip(1e-3)
        crash = np.clip(crash, -0.4, 0.4)
        x = place(3.0, (0.25, _kick()), (1.25, _kick()), (2.25, _kick()), (0.25, crash))
        onsets = [(0.25, 36), (0.25, 49), (1.25, 36), (2.25, 36)]
        assert piece(an.check_drums(A(x), onsets), "cymbal")["passed"] is True


# ── C14: the octave estimator needs real evidence ───────────────────────

def _probe(hz, amp=0.3, notes=4):
    return place(2 * notes, *[(s, tone(hz, 0.5, amp)) for s in range(0, 2 * notes, 2)])


PROBE = {float(s): [60] for s in range(0, 8, 2)}


class TestC14Sounding:
    def test_inaudible_probe_has_no_sounding_note(self):
        assert an._sounding_note(_probe(130.8, amp=0.3e-9), SR, PROBE) is None

    def test_wrong_pitch_has_no_sounding_note(self):
        assert an._sounding_note(_probe(1000.0), SR, PROBE) is None

    def test_noise_has_no_sounding_note(self):
        x = place(8, *[(s, burst(0.5, 30, 15000, 0.3)) for s in range(0, 8, 2)])
        assert an._sounding_note(x, SR, PROBE) is None

    @pytest.mark.parametrize("shift", [-24, -12, 0, 12, 24])
    def test_whole_octaves_are_measured(self, shift):
        hz = 440 * 2 ** ((60 + shift - 69) / 12)
        assert an._sounding_note(_probe(hz), SR, PROBE) == 60 + shift

    def test_mixed_octaves_are_unresolved(self):
        x = place(8, (0, tone(261.6, 0.5)), (2, tone(261.6, 0.5)),
                  (4, tone(523.3, 0.5)), (6, tone(523.3, 0.5)))
        assert an._sounding_note(x, SR, PROBE) is None

    def test_an_octave_up_stem_is_not_reported_at_the_written_pitch(self):
        x = place(4.5, *[(t, tone(880, 0.8)) for t in range(4)])
        [item] = an.check_melodic(A(x), [(t, 69) for t in range(4)])
        assert item.get("sounding_note") != 69
        assert item.get("octave_shift") == 1

    def test_probe_refuses_to_cache_an_unresolved_shift(self, tmp_path, monkeypatch):
        from cli_anything.logic_pro.core import octave
        monkeypatch.setattr(octave, "cache_path", lambda: tmp_path / "shifts.json")
        saved = []
        monkeypatch.setattr(octave, "save", lambda *a, **k: saved.append(a))
        monkeypatch.setattr(an, "load_audio", lambda p: A(_probe(1000.0)))
        base = "cli_anything.logic_pro.core."
        with mock.patch(base + "project.list_documents", return_value=[]), \
                mock.patch(base + "midi.import_midi"), mock.patch(base + "project.save_project"), \
                mock.patch(base + "library.load_sound"), mock.patch(base + "project.close_project"), \
                mock.patch(base + "audio.export_stems", return_value={"stems": ["p.wav"]}), \
                mock.patch("cli_anything.logic_pro.utils.macos_bridge.logic_track_headers",
                           return_value=[{"index": 1}]):
            with pytest.raises(RuntimeError, match="could not be measured"):
                _REAL_MEASURE(mock.Mock(), "Odd Synth", "keys")
        assert saved == []


# ── C33: the bounce must hold what the stems played ─────────────────────

SECTIONS = [{"name": "verse", "start_beat": 0, "bars": 1, "start_bar": 1},
            {"name": "hook", "start_beat": 4, "bars": 1, "start_bar": 2}]


class TestC33MixContribution:
    def _stems(self):
        bass = np.concatenate([tone(80, 2, 0.2), tone(80, 2, 0.3)])
        keys = np.concatenate([tone(523.3, 2, 0.1), tone(523.3, 2, 0.15)])
        hats = np.concatenate([burst(2, 6000, 12000, 0.05), burst(2, 6000, 12000, 0.08)])
        return [A(bass), A(keys), A(hats)]

    def test_silent_verse_and_lone_tone_do_not_match_the_stems(self):
        bounce = A(np.concatenate([np.zeros(2 * SR), tone(80, 2)]))
        mc = an.mix_contribution(bounce, self._stems(), 120.0, SECTIONS)
        assert mc["passed"] is False
        assert {s["name"] for s in mc["sections"] if not s["passed"]} >= {"verse"}

    def test_the_sum_of_the_stems_matches(self):
        stems = self._stems()
        bounce = A(0.7 * sum(s.samples for s in stems))
        mc = an.mix_contribution(bounce, stems, 120.0, SECTIONS)
        assert mc["passed"] is True

    def test_a_loud_stem_missing_from_the_bounce_fails(self):
        stems = self._stems()
        bounce = A(0.7 * (stems[0].samples + stems[2].samples))          # the keys are gone
        mc = an.mix_contribution(bounce, stems, 120.0, SECTIONS)
        assert mc["stems"][1]["passed"] is False
        assert mc["passed"] is False

    def test_a_faint_stem_is_not_judged(self):
        stems = self._stems() + [A(tone(3000, 4, 0.002))]
        bounce = A(0.7 * sum(s.samples for s in stems[:3]))
        mc = an.mix_contribution(bounce, stems, 120.0, SECTIONS)
        assert mc["stems"][3]["passed"] is not False and mc["passed"] is True

    def test_levels_are_dbfs_and_results_plain_json(self):
        stems = [A(tone(440, 4, 1.0))]
        mc = an.mix_contribution(A(0.5 * stems[0].samples), stems, 120.0, SECTIONS)
        assert abs(mc["sections"][0]["bounce_db"] - (-9.0)) < 0.2     # 0.5 x full-scale sine
        assert all(type(x["passed"]) is bool for x in mc["sections"] + mc["stems"])
        json.dumps(mc)

    def test_a_deliberately_empty_bar_is_not_a_mismatch(self):
        stems = [A(np.concatenate([np.zeros(2 * SR), tone(80, 2)]))]
        bounce = A(0.5 * stems[0].samples)
        assert an.mix_contribution(bounce, stems, 120.0, SECTIONS)["passed"] is True

    # Missing Eight (live): 8 silent bars inside a 16-bar verse passed, because the section's
    # average hid them (worst band 2.9 dB). Each bar is judged, not only the section.
    LONG = [{"name": "verse", "start_beat": 0, "bars": 4, "start_bar": 1}]

    def _long(self):
        return [A(tone(80, 8, 0.25)), A(tone(523.3, 8, 0.12)), A(burst(8, 6000, 12000, 0.06))]

    def test_a_silent_bar_inside_a_section_fails(self):
        stems = self._long()
        mix = 0.7 * sum(s.samples for s in stems)
        mix[6 * SR:] = 0                                                 # bar 4 dropped
        mc = an.mix_contribution(A(mix), stems, 120.0, self.LONG)
        assert mc["passed"] is False
        assert [b["bar"] for b in mc["sections"][0]["failed_bars"]] == [4]

    def test_a_dropped_bar_is_blamed_on_itself_only(self):
        # a riser that plays in bar 1 and the dropped bar 4: fitted on the silent bar 4 its
        # weight fell to 0 and bar 1 was blamed (+22 dB on Missing Eight's intro)
        fx = np.zeros(8 * SR)
        fx[:2 * SR] = burst(2, 2000, 6000, 1.0)
        fx[6 * SR:] = burst(2, 2000, 6000, 3.0)          # louder, as a riser near its end
        stems = self._long() + [A(fx)]
        mix = 0.7 * sum(s.samples for s in stems)
        mix[6 * SR:] = 0
        mc = an.mix_contribution(A(mix), stems, 120.0, self.LONG)
        assert [b["bar"] for b in mc["sections"][0]["failed_bars"]] == [4]

    def test_a_loud_part_missing_for_one_bar_fails(self):
        stems = self._long()
        mix = 0.7 * sum(s.samples for s in stems)
        mix[6 * SR:] -= 0.7 * stems[0].samples[6 * SR:]                  # bass gone in bar 4
        mc = an.mix_contribution(A(mix), stems, 120.0, self.LONG)
        assert mc["passed"] is False
        assert [b["bar"] for b in mc["sections"][0]["failed_bars"]] == [4]

    def test_a_bar_holding_more_than_the_stems_is_not_a_dropped_bar(self):
        # Fast Lane's intro bar 3 read +16 dB in one band: a faint riser fitted to weight 0.
        # Per bar only a shortfall is judged; the section still judges both ways.
        stems = self._long()
        mix = 0.7 * sum(s.samples for s in stems)
        mix[4 * SR:6 * SR] += burst(2, 2500, 5000, 0.8)                  # not in any stem: +23 dB
        mc = an.mix_contribution(A(mix), stems, 120.0, self.LONG)
        assert "failed_bars" not in mc["sections"][0] and mc["passed"] is True

    def test_steady_bars_all_pass(self):
        stems = self._long()
        mc = an.mix_contribution(A(0.7 * sum(s.samples for s in stems)), stems, 120.0, self.LONG)
        assert mc["passed"] is True and "failed_bars" not in mc["sections"][0]

    # Missing Eight (live): with the 808 muted the fit still gave it -31 dB (its stem shares
    # the kick's low band), above the -40 dB floor, and the build passed. A stem is judged
    # against its own fader once the build knows it.
    def test_a_muted_loud_stem_fails_against_its_fader(self):
        stems = self._stems()
        mix = 0.7 * (stems[1].samples + stems[2].samples) + 0.02 * stems[0].samples   # bleed
        assert an.mix_contribution(A(mix), stems, 120.0, SECTIONS)["stems"][0]["passed"] is True
        mc = an.mix_contribution(A(mix), stems, 120.0, SECTIONS, expected_db=[-3.1] * 3)
        assert mc["stems"][0]["passed"] is False and mc["passed"] is False
        assert mc["stems"][0]["expected_db"] == -3.1

    def test_stems_at_their_faders_pass(self):
        stems = self._stems()
        mix = 0.7 * sum(s.samples for s in stems)                        # 0.7 = -3.1 dB
        mc = an.mix_contribution(A(mix), stems, 120.0, SECTIONS, expected_db=[-3.1, -3.1, None])
        assert mc["passed"] is True

    def test_a_faint_muted_stem_is_named_unverified(self):
        stems = self._stems() + [A(tone(3000, 4, 0.002))]
        mix = 0.7 * sum(s.samples for s in stems[:3])
        mc = an.mix_contribution(A(mix), stems, 120.0, SECTIONS, expected_db=[-3.1] * 4)
        assert mc["stems"][3]["passed"] is None and "not judged" in mc["stems"][3]["reason"]

    def test_build_passes_each_stems_fader_and_warns_on_unjudged(self, tmp_path):
        fake = FakeLogic()
        fake.verify = lambda *a, **k: {
            "passed": True, "state": "verified", "failures": [], "inconclusive": [],
            "unverified": [], "stems_dir": "s", "warnings": [],
            "tracks": [{"index": 1, "name": "Drums", "stem": "a.wav", "passed": True, "checks": []},
                       {"index": 2, "name": "Bass", "stem": "b.wav", "passed": True, "checks": []}]}
        result = {"passed": True, "sections": [], "stems": [
            {"stem": 0, "passed": True}, {"stem": 1, "passed": None,
                                          "reason": "too quiet among the stems; not judged"}]}
        with mock.patch.object(an, "mix_contribution", return_value=result) as mc:
            r = run_build(tmp_path, fake)
        expected = mc.call_args.kwargs["expected_db"]
        assert len(expected) == 2 and all(isinstance(x, float) for x in expected)
        assert any("b.wav" in w and "not judged" in w for w in r["warnings"])

    def test_set_level_is_fader_plus_st_out(self):
        rep = {"headroom": {"db": -6.0, "readback_db": -6.0, "applied": True},
               "mix": [{"track": 2, "db": -7, "readback_db": -7.1, "applied": True},
                       {"track": 3, "db": -9, "readback_db": -4.0, "applied": False}]}
        assert song.set_level(rep, 1) == -6.0            # a fader left at 0 dB
        assert song.set_level(rep, 2) == -13.1           # its readback, not its target
        assert song.set_level(rep, 3) is None            # a move that did not take
        old = {"headroom": {"db": -6.0, "readback_db": -6.0, "verified": True}, "mix": []}
        assert song.set_level(old, 1) == -6.0            # a report from before C16

    def test_build_fails_when_the_bounce_does_not_hold_the_stems(self, tmp_path):
        fake = FakeLogic()
        fake.verify = lambda *a, **k: {
            "passed": True, "state": "verified", "failures": [], "inconclusive": [],
            "unverified": [], "stems_dir": "s", "warnings": [],
            "tracks": [{"index": 1, "name": "Bass", "stem": "a.wav", "passed": True, "checks": []}]}
        with mock.patch.object(an, "mix_contribution",
                               return_value={"passed": False, "sections": [], "stems": []}) as mc:
            r = run_build(tmp_path, fake)
        assert mc.called
        assert r["ok"] is False
        assert r["mix_contribution"]["passed"] is False


# ── C10: incomplete coverage is not "All parts verified" ────────────────

def _verify_with(monkeypatch, tmp_path, live, midi_tracks, checks_for):
    from cli_anything.logic_pro.core import loops as loops_mod
    from cli_anything.logic_pro.utils import macos_bridge as bridge
    monkeypatch.setattr(bridge, "collapse_track_stacks", lambda *a, **k: 0)
    monkeypatch.setattr(bridge, "logic_track_headers", lambda: live)
    monkeypatch.setattr(loops_mod, "placed_loops", lambda s: [])
    stems = [str(tmp_path / f"{t['name']}.wav") for t in live]
    monkeypatch.setattr(audio, "export_stems", lambda *a, **k: {
        "stems": stems, "warnings": [], "settings": {}, "directory": str(tmp_path)})
    monkeypatch.setattr(an, "midi_note_onsets", lambda p: midi_tracks)

    def analyze(path, mt=None, pads=None):
        checks = checks_for(path, mt)
        return {"stem": path, "profile": {"silent": False}, "checks": checks,
                "passed": all(c["passed"] is not False for c in checks)}
    monkeypatch.setattr(an, "analyze_stem", analyze)
    return audio.verify(mock.Mock(), "song.mid" if midi_tracks is not None else None,
                        str(tmp_path))


def _mt(name, drum=False):
    return {"name": name, "is_drum": drum, "onsets": [(0.0, 36 if drum else 60)]}


class TestC10Coverage:
    def test_track_count_mismatch_is_incomplete(self, monkeypatch, tmp_path):
        r = _verify_with(monkeypatch, tmp_path, [{"index": 1, "name": "Bass"}],
                         [_mt("Bass"), _mt("Keys")],
                         lambda p, mt: [{"piece": "stem", "passed": True}])
        assert r["passed"] is False
        assert r["state"] == "incomplete"
        assert any("not checked" in m for m in r["unverified"])

    def test_no_tracks_is_incomplete(self, monkeypatch, tmp_path):
        r = _verify_with(monkeypatch, tmp_path, [], [_mt("Bass")], lambda p, mt: [])
        assert (r["passed"], r["state"]) == (False, "incomplete")

    def test_inconclusive_hat_is_incomplete(self, monkeypatch, tmp_path):
        r = _verify_with(monkeypatch, tmp_path, [{"index": 1, "name": "Kit"}], [_mt("Drums", True)],
                         lambda p, mt: [{"piece": "kick", "passed": True},
                                        {"piece": "hat", "passed": None, "reason": "layered"}])
        assert (r["passed"], r["state"]) == (False, "incomplete")
        assert r["failures"] == []

    def test_every_check_passing_is_verified(self, monkeypatch, tmp_path):
        r = _verify_with(monkeypatch, tmp_path, [{"index": 1, "name": "Kit"}], [_mt("Drums", True)],
                         lambda p, mt: [{"piece": "kick", "passed": True}])
        assert (r["passed"], r["state"]) == (True, "verified")

    def test_level_only_is_labelled_as_such(self, monkeypatch, tmp_path):
        r = _verify_with(monkeypatch, tmp_path, [{"index": 1, "name": "Kit"}], None,
                         lambda p, mt: [])
        assert r["state"] == "audible only"
        assert r["passed"] is True

    def test_unjudged_drum_notes_heard_alone_are_audible_not_judged(self):
        x = place(2, (0.5, burst(0.1, 200, 4000, 0.3)))
        other = piece(an.check_drums(A(x), [(0.5, 60)]), "other")   # GM 60: hi bongo, no class
        assert other["passed"] is True and other["notes"] == [60]
        assert "not judged" in other["note"]

    def test_unjudged_drum_notes_never_heard_alone_are_not_verified(self):
        x = place(2, (0.5, _kick()))
        checks = an.check_drums(A(x), [(0.5, 36), (0.5, 60)])
        other = piece(checks, "other")
        assert other["passed"] is None and other["notes"] == [60]

    def test_incomplete_build_is_labelled_not_failed(self, tmp_path):
        fake = FakeLogic()
        fake.verify = lambda *a, **k: {
            "passed": False, "state": "incomplete", "failures": [], "unverified": [],
            "inconclusive": ["Kit: other: notes [34]"], "stems_dir": "s", "warnings": [],
            "tracks": []}
        r = run_build(tmp_path, fake)
        assert r["verification"] == "incomplete"
        assert r["ok"] is True

    @pytest.mark.parametrize("state,code,text", [
        ("incomplete", 4, "INCOMPLETE"), ("failed", 4, "FAILED"), ("verified", 0, "All parts verified")])
    def test_cli_message_and_strict_exit(self, state, code, text):
        res = {"action": "verify", "passed": state == "verified", "state": state, "failures": [],
               "inconclusive": [], "unverified": [], "tracks": [], "warnings": []}
        with mock.patch.object(audio, "verify", return_value=res), \
                mock.patch.object(logic_pro_cli, "_session", return_value=mock.Mock()):
            out = CliRunner().invoke(logic_pro_cli.cli, ["audio", "verify", "--strict"])
        assert out.exit_code == code, out.output
        assert text in out.output


# ── C15: --no-verify is labelled ────────────────────────────────────────

class TestC15NotVerified:
    def test_build_without_verify_says_not_verified(self, tmp_path):
        r = run_build(tmp_path, FakeLogic(), verify=False)
        assert r["verification"] == "not verified"
        saved = json.loads((tmp_path / "out" / "report.json").read_text())
        assert saved["verification"] == "not verified"

    def test_build_without_bounce_or_verify_says_not_verified(self, tmp_path):
        r = run_build(tmp_path, FakeLogic(), verify=False, bounce=False)
        assert r["verification"] == "not verified"

    def test_verified_build_says_verified(self, tmp_path):
        assert run_build(tmp_path, FakeLogic())["verification"] == "verified"

    def test_cli_prints_the_label(self, tmp_path):
        res = {"ok": True, "verification": "not verified", "steps": [], "warnings": []}
        with mock.patch.object(song, "build", return_value=res), \
                mock.patch.object(song, "load_spec", return_value={}), \
                mock.patch.object(logic_pro_cli, "_session", return_value=mock.Mock()):
            out = CliRunner().invoke(logic_pro_cli.cli, ["song", "build", "s.yaml", "--out",
                                                         str(tmp_path / "o"), "--no-verify"])
        assert "NOT verified" in out.output


# ── C16: failed fader readback and bounce warnings ──────────────────────

class TestC16Readback:
    def test_failed_fader_readback_is_a_warning_and_not_ok(self, tmp_path):
        fake = FakeLogic()
        real = fake.fader

        def fader(b, strip, db):
            r = real(b, strip, db)
            return {**r, "readback_db": 0.0, "verified": False} if strip != fake.out_strip else r
        fake.fader = fader
        r = run_build(tmp_path, fake)
        assert r["ok"] is False
        assert any("fader" in w and "0" in w for w in r["warnings"])
        assert all(f["applied"] is False for f in r["mix"])

    def test_failed_headroom_readback_is_a_warning(self, tmp_path):
        fake = FakeLogic()
        real = fake.fader

        def fader(b, strip, db):
            r = real(b, strip, db)
            return {**r, "readback_db": 0.0, "verified": False} if strip == fake.out_strip else r
        fake.fader = fader
        r = run_build(tmp_path, fake)
        assert r["ok"] is False
        assert any("St Out" in w for w in r["warnings"])

    def test_bounce_warnings_reach_the_report(self, tmp_path):
        fake = FakeLogic()
        warn = "Rendered file differs from the request: 16-bit"
        with mock.patch("cli_anything.logic_pro.core.audio.bounce",
                        lambda *a, **k: {"output": "x.wav", "analysis": {"silent": False},
                                         "warnings": [warn]}):
            patches = fake.patches()
            patches = [p for p in patches if getattr(p, "attribute", "") != "bounce"]
            for p in patches:
                p.start()
            try:
                r = song.build(mock.Mock(), __import__(
                    "cli_anything.logic_pro.tests.test_song", fromlist=["spec"]).spec(),
                    str(tmp_path / "out"))
            finally:
                for p in patches:
                    p.stop()
        assert warn in r["bounce"]["warnings"]
        assert any(warn in w for w in r["warnings"])

    def test_loop_warnings_reach_the_top_level(self, tmp_path):
        fake = FakeLogic()
        fake.rec_place = fake.rec("place", {"track": fake.place_track,
                                            "warnings": ["loop is 2 bars short"]})
        patches = [p for p in fake.patches() if getattr(p, "attribute", "") != "place_loop"]
        patches.append(mock.patch("cli_anything.logic_pro.core.loops.place_loop", fake.rec_place))
        for p in patches:
            p.start()
        try:
            from cli_anything.logic_pro.tests.test_song import spec
            r = song.build(mock.Mock(), spec(), str(tmp_path / "out"))
        finally:
            for p in patches:
                p.stop()
        assert "loop Loop A: loop is 2 bars short" in r["warnings"]
