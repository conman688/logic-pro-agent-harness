"""Unit tests for core/analysis.py and the stem-verification plumbing.

Synthetic audio only (numpy), no Logic. The key regression: a "kick-only kit"
(every drum note renders as a kick) must FAIL the snare/hat checks, and a real
kit rendered from the same MIDI must PASS. This is the bug that shipped a beat
with no audible snare or hi-hats.
"""

from __future__ import annotations

import json
import struct
import wave
from unittest import mock

import mido
import numpy as np
import pytest
from click.testing import CliRunner

from cli_anything.logic_pro import logic_pro_cli
from cli_anything.logic_pro.core import analysis as an
from cli_anything.logic_pro.core import audio
from cli_anything.logic_pro.core import midi

SR = 44100
RNG = np.random.default_rng(7)

@pytest.fixture(autouse=True)
def _no_track_stacks(monkeypatch):
    """Fake Logic shows no open Track Stack (collapse_track_stacks reads the AX tree)."""
    from cli_anything.logic_pro.utils import macos_bridge
    monkeypatch.setattr(macos_bridge, "collapse_track_stacks", lambda *a, **k: 0)



# ── synthesis helpers ──────────────────────────────────────────────────


def _env(n, tau):
    return np.exp(-np.arange(n) / (tau * SR))


def kick(n=int(0.25 * SR)):
    t = np.arange(n) / SR
    return 0.9 * np.sin(2 * np.pi * (55 + 60 * np.exp(-t * 30)) * t) * _env(n, 0.08)


def _bandnoise(n, lo, hi):
    spec = np.fft.rfft(RNG.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    spec[(f < lo) | (f > hi)] = 0
    x = np.fft.irfft(spec, n)
    return x / (np.max(np.abs(x)) + 1e-12)


def snare(n=int(0.2 * SR)):
    t = np.arange(n) / SR
    body = 0.4 * np.sin(2 * np.pi * 190 * t)
    return (body + 0.6 * _bandnoise(n, 1000, 8000)) * _env(n, 0.05)


def hat(n=int(0.08 * SR)):
    return 0.35 * _bandnoise(n, 6000, 16000) * _env(n, 0.02)


def crash(n=int(0.6 * SR)):
    return 0.4 * _bandnoise(n, 4000, 16000) * _env(n, 0.3)


def tone(freqs, n=int(0.4 * SR)):
    t = np.arange(n) / SR
    x = sum(np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * 2 * f * t) for f in freqs)
    return 0.3 * x / max(1, len(freqs)) * _env(n, 0.3)


def render(onsets, voice, seconds):
    out = np.zeros(int(seconds * SR) + SR)
    for t, note in onsets:
        s = voice(note)
        a = int(t * SR)
        out[a:a + len(s)] += s
    return np.clip(out, -1, 1)


def write_wav(path, x, width=3, channels=2):
    x = np.clip(x, -1, 1)
    full = 2 ** (8 * width - 1) - 1
    ints = np.round(x * full).astype(np.int64)
    inter = np.repeat(ints, channels)
    if width == 3:
        b = inter.astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    else:
        b = inter.astype({2: "<i2", 4: "<i4"}[width]).tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(SR)
        w.writeframes(b)


def write_aiff(path, x):
    ints = np.round(np.clip(x, -1, 1) * 32767).astype(">i2").tobytes()
    frames = len(x)
    # 80-bit extended float for 44100
    exp, mant = 16383 + 15, int(44100 / 2 ** 15 * 2 ** 63)
    comm = struct.pack(">hIh", 1, frames, 16) + struct.pack(">HQ", exp, mant)
    ssnd = struct.pack(">II", 0, 0) + ints
    body = b"AIFF" + b"COMM" + struct.pack(">I", len(comm)) + comm + b"SSND" + struct.pack(">I", len(ssnd)) + ssnd
    with open(path, "wb") as f:
        f.write(b"FORM" + struct.pack(">I", len(body)) + body)


BEAT = ("kick+hat:0.5 hat:0.5 snare+hat:0.5 hat:0.5 hat:0.5 kick+hat:0.5 snare+hat:0.5 hat:0.5 " * 4
        + "kick+crash:4")


@pytest.fixture
def beat_midi(tmp_path):
    path = tmp_path / "beat.mid"
    midi.create_midi(str(path), [], drums=BEAT, tempo_bpm=90)
    return an.midi_note_onsets(str(path))[0]


def real_kit(note):
    cls = an._classify(note)
    return {"kick": kick, "snare": snare, "hat": hat, "cymbal": crash}[cls]()


def kick_only_kit(note):  # what Logic's Tough Kit / Drum Synth Kit actually did
    return kick()


# ── I/O ────────────────────────────────────────────────────────────────


class TestLoad:
    @pytest.mark.parametrize("width", [2, 3, 4])
    def test_wav_widths(self, tmp_path, width):
        x = 0.5 * np.sin(2 * np.pi * 440 * np.arange(SR // 10) / SR)
        write_wav(tmp_path / "a.wav", x, width=width)
        a = an.load_audio(str(tmp_path / "a.wav"))
        assert a.sr == SR and a.channels == 2 and a.bit_depth == 8 * width
        assert np.max(np.abs(a.samples)) == pytest.approx(0.5, abs=1e-3)

    def test_aiff(self, tmp_path):
        x = 0.25 * np.sin(2 * np.pi * 220 * np.arange(SR // 10) / SR)
        write_aiff(tmp_path / "a.aif", x)
        a = an.load_audio(str(tmp_path / "a.aif"))
        assert a.sr == 44100 and a.bit_depth == 16
        assert np.max(np.abs(a.samples)) == pytest.approx(0.25, abs=1e-3)

    def test_profile_silent_and_bands(self, tmp_path):
        write_wav(tmp_path / "s.wav", np.zeros(SR))
        assert an.profile(an.load_audio(str(tmp_path / "s.wav")))["silent"] is True
        write_wav(tmp_path / "h.wav", _bandnoise(SR, 6000, 16000) * 0.3)
        p = an.profile(an.load_audio(str(tmp_path / "h.wav")))
        assert p["silent"] is False and p["band_share"]["air"] > 0.9


class TestMidiTiming:
    def test_onsets_follow_tempo_changes(self, tmp_path):
        mf = mido.MidiFile(type=1, ticks_per_beat=480)
        c = mido.MidiTrack()
        c += [mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(120), time=0),
              mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(60), time=960)]
        t = mido.MidiTrack()
        t += [mido.Message("note_on", note=60, velocity=90, time=0),
              mido.Message("note_off", note=60, velocity=0, time=480),
              mido.Message("note_on", note=62, velocity=90, time=960),   # tick 1440
              mido.Message("note_off", note=62, velocity=0, time=480)]
        mf.tracks += [c, t]
        mf.save(tmp_path / "t.mid")
        tracks = an.midi_note_onsets(str(tmp_path / "t.mid"))
        assert len(tracks) == 1 and not tracks[0]["is_drum"]
        # 960 ticks @120 = 1.0 s, then 480 ticks @60 = 1.0 s
        assert [round(s, 3) for s, _ in tracks[0]["onsets"]] == [0.0, 2.0]


# ── drum checks (the regression) ───────────────────────────────────────


class TestDrumChecks:
    def test_real_kit_passes(self, beat_midi):
        audio_ = an.Audio(render(beat_midi["onsets"], real_kit, 12), SR, 1, 24)
        checks = {c["piece"]: c for c in an.check_drums(audio_, beat_midi["onsets"])}
        assert set(checks) == {"kick", "snare", "hat", "cymbal"}
        assert all(checks[p]["passed"] for p in ("kick", "snare", "hat")), checks
        assert checks["hat"]["air_share"] > 0.5
        # the crash only ever plays with the kick: judged by its ring above 5 kHz after the hit,
        # against the same gap after kicks and snares (full suite 2026-12-15, c6 boom-bap: the H4
        # lift crash rang 27 dB above the loudest kick+hat, 38 dB above their median)
        assert checks["cymbal"]["passed"] is True, checks["cymbal"]
        assert checks["cymbal"]["ring_db"] >= an.CYMBAL_RING_MIN_DB

    def test_a_layered_crash_played_by_a_kick_fails(self, beat_midi):
        def kit(note):   # every crash note renders as a kick: no ring, so no crash was heard
            return kick() if an._classify(note) == "cymbal" else real_kit(note)
        audio_ = an.Audio(render(beat_midi["onsets"], kit, 12), SR, 1, 24)
        checks = {c["piece"]: c for c in an.check_drums(audio_, beat_midi["onsets"])}
        assert checks["cymbal"]["passed"] is False and "ring" in checks["cymbal"]["reason"]

    def test_a_layered_crash_with_nothing_to_compare_stays_inconclusive(self, tmp_path):
        path = tmp_path / "c.mid"
        midi.create_midi(str(path), [], drums="kick+crash:4", tempo_bpm=90)
        onsets = an.midi_note_onsets(str(path))[0]["onsets"]
        audio_ = an.Audio(render(onsets, real_kit, 4), SR, 1, 24)
        checks = {c["piece"]: c for c in an.check_drums(audio_, onsets)}
        assert checks["cymbal"]["passed"] is None and "inconclusive" in checks["cymbal"]["reason"]

    def test_humanized_timing_groups_near_simultaneous_hits(self):
        # measured 2026-12-10 (Session Drummer "Pop Rock"): hats within 30 ms of a kick or snare
        # had air share 0-0.12, solo hats 0.47-0.86; the drummer plays a hat 2 ms before its kick,
        # so exact-time grouping counted those hats as solo and failed a good kit
        onsets = []
        for k in range(32):                                   # 8th-note hats at 120 bpm
            t = k * 0.25
            onsets.append((t, 42))
            if k % 4 != 3:                                    # kick/snare under 3 of 4 hats
                onsets.append((t + 0.002, 36 if k % 2 == 0 else 38))
        audio_ = an.Audio(render(onsets, real_kit, 9), SR, 1, 24)
        checks = {c["piece"]: c for c in an.check_drums(audio_, onsets)}
        assert checks["hat"]["passed"] is True, checks["hat"]
        assert checks["hat"]["solo_hits"] == 8

    def test_kick_only_kit_fails_snare_and_hats(self, beat_midi):
        audio_ = an.Audio(render(beat_midi["onsets"], kick_only_kit, 12), SR, 1, 24)
        checks = {c["piece"]: c for c in an.check_drums(audio_, beat_midi["onsets"])}
        assert checks["kick"]["passed"] is True
        for piece in ("snare", "hat"):
            assert checks[piece]["passed"] is False, checks[piece]
            assert "kick" in checks[piece]["reason"]
        assert checks["cymbal"]["passed"] is False   # its crash is a kick: no ring

    def test_fat_snare_mostly_stacked_on_kicks_passes(self):
        # E1 test song Field Notes (2026-12-12, Drummer Synthpop, kit Hollywood Haze): 125 of 131
        # snare hits sat on a kick, so their 1-8 kHz share was the kick's; the 6 kick-free hits
        # measured a 133 Hz body and a 1-8 kHz share of 0.015 (the kit's own "Snare 1", a fat 80s
        # snare; kicks 0.003, the kick-only Tough kit 0.0003): a real snare, failed as "a kick".
        def fat_snare(n=int(0.2 * SR)):
            t = np.arange(n) / SR
            body = 0.4 * np.sin(2 * np.pi * 133 * t)              # ~7 dB under the kick, as measured
            return (body + 0.135 * _bandnoise(n, 1000, 8000)) * _env(n, 0.06)   # crack share ~0.016
        onsets = []
        for k in range(32):                                   # snare on 2 and 4 at 120 bpm
            t = k * 1.0 + 0.5
            onsets.append((t, 38))
            if k % 8:                                         # a kick under 7 of 8 snares
                onsets.append((t, 36))
            onsets.append((k * 1.0, 36))
        kit = lambda note: fat_snare() if note == 38 else kick()
        checks = {c["piece"]: c for c in an.check_drums(an.Audio(render(onsets, kit, 34), SR, 1, 24),
                                                        onsets)}
        assert checks["snare"]["passed"] is True, checks["snare"]
        # a kick playing the snare notes still fails, stacked or not
        bad = {c["piece"]: c for c in an.check_drums(
            an.Audio(render(onsets, kick_only_kit, 34), SR, 1, 24), onsets)}
        assert bad["snare"]["passed"] is False and "kick" in bad["snare"]["reason"]

    def test_soft_hats_over_a_booming_kick_tail_pass(self):
        # E1 test song Copper Wire (2026-12-12, Drummer Modern Motown, kit Motown Revisited): the
        # hats sit ~20 dB under a kick that rings for seconds; at kick-free hat hits 95 % of the
        # energy was that tail (< 120 Hz), so the air share (0.088) failed a real hat whose
        # 5-20 kHz band still rose 25 dB.
        def boom(n=int(1.5 * SR)):
            t = np.arange(n) / SR
            return 0.9 * np.sin(2 * np.pi * 45 * t) * _env(n, 0.6)
        soft_hat = lambda: 0.1 * hat()
        onsets = []
        for k in range(32):                                   # kick on 1, hats on the 8ths after
            onsets.append((k * 2.0, 36))
            onsets += [(k * 2.0 + 0.25 * j, 42) for j in range(1, 8)]
        kit = lambda note: boom() if note == 36 else soft_hat()
        checks = {c["piece"]: c for c in an.check_drums(an.Audio(render(onsets, kit, 66), SR, 1, 24),
                                                        onsets)}
        assert checks["hat"]["passed"] is True, checks["hat"]
        bad = {c["piece"]: c for c in an.check_drums(
            an.Audio(render(onsets, lambda note: boom() if note == 36 else 0.3 * kick(), 66),
                     SR, 1, 24), onsets)}
        assert bad["hat"]["passed"] is False and "kick" in bad["hat"]["reason"]

    def test_a_kit_pad_map_names_each_note(self):
        # Late Pocket (H3 test song, 2026-12-15, Drummer Modern Hip Hop, kit Platinum Cuts): the
        # Drummer plays note 53, which General MIDI calls a ride bell; the kit's pad 53 is
        # "Kick 2 - Platinum Cuts", measured at the 7 hits: +15 dB, peak 100 Hz, 0.1 % above
        # 5 kHz. Judged as a cymbal it failed a kit that plays as Logic means it to.
        onsets = []
        for k in range(16):
            onsets += [(k * 1.0, 36), (k * 1.0 + 0.5, 42)]
            if k % 4 == 1:
                onsets.append((k * 1.0 + 0.75, 53))
        kit = lambda note: kick() if note in (36, 53) else hat()
        audio_ = an.Audio(render(onsets, kit, 18), SR, 1, 24)
        gm = {c["piece"]: c for c in an.check_drums(audio_, onsets)}
        assert gm["cymbal"]["passed"] is False                    # the old, General MIDI reading
        pads = {36: "Kick 1 - Platinum Cuts", 42: "Hi-Hat 1 - Platinum Cuts",
                53: "Kick 2 - Platinum Cuts"}
        by_kit = {c["piece"]: c for c in an.check_drums(audio_, onsets, pads)}
        assert "cymbal" not in by_kit and by_kit["kick"]["passed"] is True
        assert by_kit["kick"]["hits"] == gm["kick"]["hits"] + 4
        # a real cymbal pad is still judged as one, and a kick on it still fails
        crash_kit = {c["piece"]: c for c in an.check_drums(
            audio_, onsets, {**pads, 53: "Crash - Platinum Cuts"})}
        assert crash_kit["cymbal"]["passed"] is False

    def test_unjudged_pad_cannot_prove_hat(self):
        # Codex C1 (H3 review): a mapped pad that is not judged (Snap) still layers the hat
        pairs = [(float(i), n) for i in range(1, 10) for n in (38, 42)]
        x = render([(t, n) for t, n in pairs if n == 38], lambda n: hat(), 11)
        checks = an.check_drums(an.Audio(x, SR, 1, 24), pairs, {38: "Snap", 42: "Hi-Hat"})
        assert next(c for c in checks if c["piece"] == "hat")["passed"] is None

    @pytest.mark.parametrize("name,cls", [
        ("Kick 2 - Platinum Cuts", "kick"), ("Clap - Platinum Cuts", "snare"),
        ("Rim - Platinum Cuts", "snare"), ("Snare 3 - Platinum Cuts", "snare"),
        ("Hi-Hat Open - Platinum Cuts", "hat"), ("Hi-Hat Pedal - Tight Trap", "hat"),
        ("Crash - Platinum Cuts", "cymbal"), ("Ride - Platinum Cuts", "cymbal"),
        ("Tom Low - Platinum Cuts", "tom"), ("Perc 1 - Platinum Cuts", None),
        ("Sublevel Bass", None), ("Snap - Platinum Cuts", None), ("Shaker 1 - Platinum Cuts", None),
    ])
    def test_pad_names_classify(self, name, cls):
        assert an.pad_class(name) == cls

    def test_silent_stem_fails(self, tmp_path, beat_midi):
        write_wav(tmp_path / "silent.wav", np.zeros(SR * 12))
        r = an.analyze_stem(str(tmp_path / "silent.wav"), beat_midi)
        assert r["passed"] is False and r["checks"][0]["reason"] == "stem is silent"


class TestSwingCheck:
    """Rendered swing vs MIDI swing (C4): a sampler that ignores the MIDI timing fails."""

    BEAT16 = "kick+hat:0.25 hat:0.25 snare+hat:0.25 hat:0.25 " * 8

    def _midi(self, tmp_path, swing=None):
        path = tmp_path / f"swing_{swing}.mid"
        midi.create_midi(str(path), [], drums=self.BEAT16, tempo_bpm=95, swing=swing)
        return an.midi_note_onsets(str(path))[0]

    def test_swing_survives_render(self, tmp_path):
        track = self._midi(tmp_path, 60)
        latency = 0.006  # a constant render delay must not count as swing
        audio_ = an.Audio(render([(t + latency, n) for t, n in track["onsets"]], real_kit, 6),
                          SR, 1, 24)
        check = an.check_swing(audio_, track)
        assert check["passed"] is True, check
        assert check["midi_swing"] == pytest.approx(60, abs=0.3)
        assert check["audio_swing"] == pytest.approx(60, abs=2)

    def test_straightened_render_fails(self, tmp_path):
        swung, straight = self._midi(tmp_path, 62), self._midi(tmp_path)
        audio_ = an.Audio(render(straight["onsets"], real_kit, 6), SR, 1, 24)
        check = an.check_swing(audio_, swung)
        assert check["passed"] is False and "rendered swing" in check["reason"]

    def test_two_points_off_fails(self, tmp_path):
        # SWING_TOL 1.5: real Logic renders stayed within 0.75 points of the MIDI's swing
        want, played = self._midi(tmp_path, 60), self._midi(tmp_path, 62)
        audio_ = an.Audio(render(played["onsets"], real_kit, 6), SR, 1, 24)
        check = an.check_swing(audio_, want)
        assert check["passed"] is False, check

    def test_straight_midi_is_not_checked(self, tmp_path):
        track = self._midi(tmp_path)
        audio_ = an.Audio(render(track["onsets"], real_kit, 6), SR, 1, 24)
        assert an.check_swing(audio_, track) is None
        assert track["tempo_bpm"] == 95

    def test_swing_from_times(self):
        beat = 60 / 120
        times = [i * beat / 2 + (0.08 * beat if i % 2 else 0) + 0.01 for i in range(16)]
        assert an.swing_from_times(times, 120, grid=0.5) == pytest.approx(58, abs=0.01)


# ── melodic checks ─────────────────────────────────────────────────────


def _f(note):
    return 440.0 * 2 ** ((note - 69) / 12)


class TestMelodicChecks:
    ONSETS = [(0.0, 60), (0.0, 64), (0.0, 67), (0.5, 62), (1.0, 65), (1.5, 69), (2.0, 48)]

    def _render(self, transpose=0):
        out = np.zeros(4 * SR)
        chords = {}
        for t, n in self.ONSETS:
            chords.setdefault(t, []).append(n + transpose)
        for t, notes in chords.items():
            s = tone([_f(n) for n in notes])
            a = int(t * SR)
            out[a:a + len(s)] += s
        return out

    def test_right_notes_pass(self):
        res = an.check_melodic(an.Audio(self._render(), SR, 1, 24), self.ONSETS)[0]
        assert res["passed"] is True and res["pitch_match"] > 0.8

    def test_wrong_notes_fail(self):
        res = an.check_melodic(an.Audio(self._render(transpose=6), SR, 1, 24), self.ONSETS)[0]
        assert res["passed"] is False and "harmonics" in res["reason"]

    def test_legato_without_attacks_passes(self):
        # one continuous tone across two note-ons of the same pitch: no energy rise
        x = 0.3 * np.sin(2 * np.pi * _f(60) * np.arange(2 * SR) / SR)
        res = an.check_melodic(an.Audio(x, SR, 1, 24), [(0.0, 60), (1.0, 60)])[0]
        assert res["passed"] is True

    def test_drum_noise_fails_pitch(self):
        x = render([(t, 38) for t in (0.0, 0.5, 1.0, 1.5)], lambda n: snare(), 2)
        res = an.check_melodic(an.Audio(x, SR, 1, 24), [(0.0, 60), (0.5, 62), (1.0, 64), (1.5, 65)])[0]
        assert res["passed"] is False


# ── stems plumbing ─────────────────────────────────────────────────────


class TestStems:
    def test_map_handles_suffixes_and_duplicates(self):
        stems = ["/x/Studio Grand_2.wav", "/x/SoCal_1.wav", "/x/Studio Grand_1.wav",
                 "/x/Pulse Bass.wav", "/x/Ghost.wav"]
        tracks = [{"index": 1, "name": "Studio Grand"}, {"index": 2, "name": "Studio Grand"},
                  {"index": 3, "name": "Pulse Bass"}, {"index": 4, "name": "SoCal"},
                  {"index": 5, "name": "Missing"}]
        mapped, leftover = audio.map_stems_to_tracks(stems, tracks)
        assert [m["stem"] for m in mapped] == ["/x/Studio Grand_1.wav", "/x/Studio Grand_2.wav",
                                               "/x/Pulse Bass.wav", "/x/SoCal_1.wav", None]
        assert leftover == ["/x/Ghost.wav"]

    def test_export_settings_exact_match(self):
        raw = ("Normalize:\nBit Depth:\nFile Type:\n---\nLogic\nTrim Silence at File End\nWAVE\n"
               "One File per Track\n24-bit\nOverload Protection Only")
        with mock.patch.object(audio.bridge, "run_applescript", return_value=raw):
            s = audio._export_settings()
        assert (s["file_type"], s["bit_depth"], s["normalize"]) == ("WAVE", "24-bit",
                                                                   "Overload Protection Only")

    def test_wait_stable_files_ignores_growing_file(self, tmp_path):
        f = tmp_path / "a_1.wav"
        sizes = iter([10, 20, 30, 30, 30, 30])

        def fake_getsize(p):
            return next(sizes, 30)
        f.write_bytes(b"x")
        with mock.patch("os.path.getsize", side_effect=fake_getsize), mock.patch("time.sleep"):
            assert audio._wait_stable_files(str(tmp_path), timeout=60) == [str(f)]

    @staticmethod
    def _float_wav(path, samples, channels=1, sr=44100):
        import struct as st
        import numpy as np
        data = np.asarray(samples, dtype="<f4").tobytes()
        fmt = st.pack("<HHIIHH", 3, channels, sr, sr * channels * 4, channels * 4, 32)
        body = b"WAVE" + b"fmt " + st.pack("<I", len(fmt)) + fmt + b"data" + st.pack("<I", len(data)) + data
        path.write_bytes(b"RIFF" + st.pack("<I", len(body)) + body)

    def test_float_wav_loads(self, tmp_path):
        from cli_anything.logic_pro.core import analysis
        f = tmp_path / "f.wav"
        self._float_wav(f, [0.0, 0.5, -0.25, 0.5, -0.5, 0.0], channels=2)
        a = analysis.load_audio(str(f))
        assert (a.sr, a.channels, a.bit_depth) == (44100, 2, 32)
        assert list(a.samples) == [0.25, 0.125, -0.25]
        assert audio._wav_float(str(f)) is True

    def test_pcm_export_waits_for_the_float_render_to_be_converted(self, tmp_path):
        f = tmp_path / "Bass.wav"
        self._float_wav(f, [0.1] * 8)
        polls = {"n": 0}

        def convert_later(_s):
            polls["n"] += 1
            if polls["n"] == 6:          # Logic rewrites it as 24-bit PCM after a pause
                import wave
                with wave.open(str(f), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(3)
                    w.setframerate(44100)
                    w.writeframes(b"\x00\x00\x01" * 8)
        with mock.patch("time.sleep", side_effect=convert_later):
            assert audio._wait_stable_files(str(tmp_path), timeout=60, pcm=True) == [str(f)]
        assert polls["n"] >= 8 and audio._wav_float(str(f)) is False

    def test_export_cancels_panel_on_bad_format(self, tmp_path, session_obj):
        with mock.patch.object(audio.project_mod, "_require_document", return_value={"index": 1}), \
                mock.patch.object(audio.bridge, "require_no_alert"), \
                mock.patch.object(audio.project_mod, "trigger_menu_recovering"), \
                mock.patch.object(audio.bridge, "wait_for_panel"), \
                mock.patch.object(audio.bridge, "open_dialog", return_value=""), \
                mock.patch.object(audio, "_export_settings", return_value={"file_type": "MP3"}), \
                mock.patch.object(audio.bridge, "run_applescript") as run, \
                mock.patch.object(audio.bridge, "fill_file_panel") as fill:
            with pytest.raises(RuntimeError, match="WAVE or"):
                audio.export_stems(session_obj, str(tmp_path / "stems"))
        assert 'click button "Cancel"' in run.call_args[0][0]
        fill.assert_not_called()

    def test_verify_end_to_end_with_fake_logic(self, tmp_path, session_obj):
        song = tmp_path / "song.mid"
        midi.create_midi(str(song), ["C4:1 E4:1 G4:1 C5:1"], drums=BEAT, tempo_bpm=90)
        tracks = an.midi_note_onsets(str(song))
        stems = tmp_path / "stems"
        stems.mkdir()
        keys = np.zeros(13 * SR)
        for t, n in tracks[0]["onsets"]:
            s = tone([_f(n)])
            keys[int(t * SR):int(t * SR) + len(s)] += s
        write_wav(stems / "Studio Grand_1.wav", keys)
        write_wav(stems / "Kick 1 - Tough Kit_1.wav", render(tracks[1]["onsets"], kick_only_kit, 12))
        live = [{"index": 1, "name": "Studio Grand"}, {"index": 2, "name": "Kick 1 - Tough Kit"}]
        exported = {"directory": str(stems), "stems": sorted(str(p) for p in stems.iterdir()),
                    "settings": {"normalize": "Overload Protection Only"}, "warnings": []}
        from cli_anything.logic_pro.core import catalog
        assert catalog.default_catalog_path().is_relative_to(tmp_path)   # Codex C2: never the real one
        with mock.patch.object(audio.bridge, "logic_track_headers", return_value=live), \
                mock.patch.object(audio, "export_stems", return_value=exported):
            res = audio.verify(session_obj, str(song), str(stems))
        assert res["passed"] is False
        assert res["tracks"][0]["passed"] is True
        assert any("Tough Kit: cymbal" in f for f in res["failures"])   # no ring: a kick
        assert any("Tough Kit: snare" in f for f in res["failures"])
        assert any("Tough Kit: hat" in f for f in res["failures"])


@pytest.fixture
def session_obj(tmp_path):
    from cli_anything.logic_pro.core.session import Session
    return Session(tmp_path / "session.json")


class TestCLIAnalyze:
    def test_analyze_with_midi(self, tmp_path):
        song = tmp_path / "beat.mid"
        midi.create_midi(str(song), [], drums=BEAT, tempo_bpm=90)
        onsets = an.midi_note_onsets(str(song))[0]["onsets"]
        write_wav(tmp_path / "kit.wav", render(onsets, real_kit, 12))
        res = CliRunner().invoke(logic_pro_cli.cli, ["--json", "audio", "analyze", str(tmp_path / "kit.wav"),
                                                     "--midi", str(song)], obj={})
        data = json.loads(res.output)
        assert res.exit_code == 0 and data["passed"] is True
        assert {c["piece"] for c in data["checks"]} == {"kick", "snare", "hat", "cymbal"}
        assert [c["passed"] for c in data["checks"] if c["piece"] == "cymbal"] == [True]   # judged by its ring

    def test_verify_strict_exit_code(self, tmp_path):
        failing = {"action": "verify", "state": "failed", "passed": False, "failures": ["Kit: hat: no air"], "tracks": [],
                   "stems_dir": str(tmp_path), "export_settings": {}, "warnings": []}
        with mock.patch.object(audio, "verify", return_value=failing):
            res = CliRunner().invoke(logic_pro_cli.cli, ["--json", "--session-file", str(tmp_path / "s.json"),
                                                         "audio", "verify", "--strict"], obj={})
        assert res.exit_code == 4 and json.loads(res.output)["passed"] is False


class TestOctaveShift:
    """Logic 12.4's Pulse Bass sounds an octave below the written notes."""

    def _tone(self, freqs, sr=44100, dur=1.0):
        import numpy as np
        t = np.arange(int(sr * dur)) / sr
        x = sum(a * np.sin(2 * np.pi * f * t) for f, a in freqs)
        return (0.3 * x / max(1e-9, np.max(np.abs(x)))).astype(np.float32)

    def _check(self, x, note):
        from cli_anything.logic_pro.core import analysis
        au = analysis.Audio(samples=x.astype("float64"), sr=44100, channels=1, bit_depth=24)
        return analysis.check_melodic(au, [(0.0, note)])[0]

    def test_octave_down_patch_passes_and_is_named(self):
        f0 = 440 * 2 ** ((43 - 69) / 12)          # G2 written
        x = self._tone([(f0 / 2, 1.0), (f0, 0.5), (1.5 * f0, 0.3), (2 * f0, 0.2)])
        c = self._check(x, 43)
        assert c["passed"] is True and c["octave_shift"] == -1 and "below" in c["note"]

    def test_slow_attack_pad_is_judged_later_in_the_note(self):
        import numpy as np
        from cli_anything.logic_pro.core import analysis
        sr, f0 = 44100, 440 * 2 ** ((57 - 69) / 12)
        t = np.arange(int(sr * 3.0)) / sr
        swell = np.clip(t / 0.8, 0, 1) ** 3                      # silent at first, in by 0.8 s
        x = 0.3 * swell * (np.sin(2 * np.pi * f0 * t) + 0.5 * np.sin(4 * np.pi * f0 * t))
        x += 0.003 * np.random.default_rng(1).standard_normal(len(t))   # room noise
        au = analysis.Audio(samples=x, sr=sr, channels=1, bit_depth=24)
        held = analysis.check_melodic(au, [(0.0, 57), (2.5, 57)])[0]
        assert held["passed"] is True
        short = analysis.check_melodic(au, [(0.0, 57), (0.4, 57), (0.8, 57)])[0]   # no late look
        assert short["pitch_match"] < held["pitch_match"]

    def test_two_octaves_down_patch_is_named(self):
        # "808 Bass" on 12.4: written C4 sounds C2
        f0 = 440 * 2 ** ((60 - 69) / 12)
        x = self._tone([(f0 / 4, 1.0), (f0 / 2, 0.4), (3 * f0 / 4, 0.2), (f0, 0.1)])
        c = self._check(x, 60)
        assert c["passed"] is True and c["octave_shift"] == -2 and "2 octaves below" in c["note"]

    def test_bright_fm_bass_two_octaves_down_is_named(self):
        # "Deep Techno FM Bass" on 12.4 (C6 run 2): written A3 sounds A1, with 22 % of its energy
        # above the 8th harmonic: 0.787 of it on the shifted harmonics, f0 0.227
        f0 = 55.0
        x = self._tone([(f0, 0.48), (5 * f0, 0.742), (11 * f0, 0.469)])
        c = self._check(x, 57)
        assert c["passed"] is True and c["octave_shift"] == -2, c

    def test_right_octave_has_no_shift(self):
        f0 = 440 * 2 ** ((57 - 69) / 12)
        c = self._check(self._tone([(f0, 1.0), (2 * f0, 0.5), (3 * f0, 0.3)]), 57)
        assert c["passed"] is True and "octave_shift" not in c

    def test_a_part_sounding_below_hearing_fails(self):
        # Hold On To Me (2026-12-16): Agile Synth Bass, written C2, sounded C0 (~16 Hz) with its
        # partials on the written note's harmonics (0.33, a pass); the user: "wayyyyy too low"
        f0 = 440 * 2 ** ((36 - 24 - 69) / 12)
        x = self._tone([(f0, 1.0), (2 * f0, 0.8), (3 * f0, 0.6), (4 * f0, 0.9), (8 * f0, 0.4)])
        c = self._check(x, 36)
        assert c["passed"] is False and c["sounding_note"] < 21 and "too low" in c["reason"], c

    def test_an_808_at_c1_is_low_but_fine(self):
        # every bass the user liked sounded at MIDI 24 or above (808s lowest, C1 = 32.7 Hz)
        f0 = 440 * 2 ** ((24 - 69) / 12)
        x = self._tone([(f0, 1.0), (2 * f0, 0.4), (3 * f0, 0.2)])
        c = self._check(x, 36)
        assert c["passed"] is True and c["sounding_note"] == 24, c

    def test_fifth_off_is_still_a_failure(self):
        f0 = 440 * 2 ** ((43 - 69) / 12)
        x = self._tone([(1.5 * f0, 1.0), (3 * f0, 0.5), (4.5 * f0, 0.3), (6 * f0, 0.2)])
        c = self._check(x, 43)
        assert c["passed"] is False


# ── notes held by the sustain pedal (D3: Session Keyboard Player) ──────


def _pedal_midi(path):
    """A2 held by the sustain pedal for 4 s under three short, quiet E4s (120 bpm, 960 ticks/s)."""
    mid = mido.MidiFile(ticks_per_beat=480)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("track_name", name="Keys", time=0))
    tr.append(mido.Message("control_change", control=64, value=127, time=0))
    tr.append(mido.Message("note_on", note=45, velocity=100, time=0))
    tr.append(mido.Message("note_off", note=45, velocity=0, time=96))     # key up at 0.1 s
    last = 96
    for s in (1, 2, 3):
        tr.append(mido.Message("note_on", note=64, velocity=40, time=s * 960 - last))
        tr.append(mido.Message("note_off", note=64, velocity=0, time=96))
        last = s * 960 + 96
    tr.append(mido.Message("control_change", control=64, value=0, time=4 * 960 - last))
    mid.save(path)
    return path


def test_pedalled_notes_count_as_sounding(tmp_path):
    track = an.midi_note_onsets(_pedal_midi(str(tmp_path / "pedal.mid")))[0]
    sounding = {round(t, 3): sorted(ns) for t, ns in track["sounding"].items()}
    assert sounding[1.0] == [45]                 # A2 rings on under the pedal
    assert sounding[3.0] == [45, 64]             # so do the earlier E4s
    assert 0.0 not in sounding or sounding[0.0] == []


def test_melodic_check_hears_pedalled_notes(tmp_path):
    track = an.midi_note_onsets(_pedal_midi(str(tmp_path / "pedal.mid")))[0]
    held = tone([440.0 * 2 ** ((45 - 69) / 12)], n=4 * SR) / np.maximum(_env(4 * SR, 0.3), 1e-9)
    x = np.zeros(5 * SR)
    x[:4 * SR] += 0.5 * held / np.max(np.abs(held))
    x = x + render([(t, n) for t, n in track["onsets"] if n == 64],
                   lambda n: 0.3 * tone([440.0 * 2 ** ((n - 69) / 12)]), 4)[:5 * SR]
    audio_ = an.Audio(np.clip(x, -1, 1), SR, 1, 24)
    [notes] = an.check_melodic(audio_, track["onsets"], track["sounding"])
    assert notes["passed"] is True, notes
    [old] = an.check_melodic(audio_, track["onsets"])            # onsets alone miss the A2
    assert old["pitch_match"] < notes["pitch_match"]


def test_session_drummer_export_counts_as_drums(tmp_path):
    # measured 2026-12-10: a converted Session Drummer region exports on channel 1 (not 10),
    # as a track named "Drummer - <style>"
    mid = mido.MidiFile(ticks_per_beat=480)
    for name, ch in (("Drummer - Pop Rock", 0), ("Keys", 0)):
        tr = mido.MidiTrack()
        mid.tracks.append(tr)
        tr.append(mido.MetaMessage("track_name", name=name, time=0))
        tr.append(mido.Message("note_on", channel=ch, note=36, velocity=100, time=0))
        tr.append(mido.Message("note_off", channel=ch, note=36, velocity=0, time=240))
    mid.save(str(tmp_path / "d.mid"))
    tracks = an.midi_note_onsets(str(tmp_path / "d.mid"))
    assert [t["is_drum"] for t in tracks] == [True, False]


# ── D6 transition effects (fx parts) ───────────────────────────────────


def _fx_track(spans, cc74=()):
    return {"name": "FX - Riser", "is_fx": True, "is_drum": False, "spans": list(spans),
            "cc74": list(cc74), "onsets": [(a, 60) for a, _ in spans]}


def _swell(seconds, on, length, rise_db=30.0, bright=True):
    """Noise that rises ``rise_db`` over [on, on+length) (and, if ``bright``, gets brighter)."""
    x = np.zeros(int(seconds * SR))
    n = int(length * SR)
    gain = 10 ** ((np.linspace(-rise_db, 0, n)) / 20) * 0.3
    low, high = _bandnoise(n, 100, 800), _bandnoise(n, 2000, 8000)
    mix = np.linspace(0, 1, n) if bright else np.zeros(n)
    x[int(on * SR):int(on * SR) + n] = gain * ((1 - mix) * low + mix * high)
    return an.Audio(x, SR, 1, 16)


class TestFxChecks:
    def test_rising_effect_passes(self):
        a = _swell(6.0, 1.0, 2.0)
        checks = {c["piece"]: c for c in an.check_fx(a, _fx_track([(1.0, 3.0)],
                                                                  [(1.0, 16), (2.9, 127)]))}
        assert checks["rise"]["passed"] is True and checks["rise"]["min_rise_db"] > 20
        assert checks["brightness"]["passed"] is True and checks["brightness"]["min_ratio"] > 2

    def test_flat_effect_fails_rise(self):
        a = _swell(6.0, 1.0, 2.0, rise_db=0.5)
        c = {c["piece"]: c for c in an.check_fx(a, _fx_track([(1.0, 3.0)]))}
        assert c["rise"]["passed"] is False and "does not rise" in c["rise"]["reason"]
        assert "brightness" not in c          # no CC74 ramp, nothing to check

    def test_filter_ramp_that_does_not_brighten_fails(self):
        a = _swell(6.0, 1.0, 2.0, bright=False)
        c = {c["piece"]: c for c in an.check_fx(a, _fx_track([(1.0, 3.0)], [(1.0, 0), (2.9, 64)]))}
        assert c["brightness"]["passed"] is False

    def test_silent_effect_fails_audible(self):
        a = an.Audio(np.zeros(6 * SR), SR, 1, 16)
        c = {c["piece"]: c for c in an.check_fx(a, _fx_track([(1.0, 3.0)]))}
        assert c["rise"]["passed"] is False and "not audible" in c["rise"]["reason"]

    def test_analyze_stem_routes_fx_tracks(self, tmp_path):
        a = _swell(6.0, 1.0, 2.0)
        p = tmp_path / "fx.wav"
        write_wav(str(p), a.samples)
        r = an.analyze_stem(str(p), _fx_track([(1.0, 3.0)]))
        assert [c["piece"] for c in r["checks"]] == ["rise"] and r["passed"] is True
