"""Unit tests for Phase C3 (Apple Loops in songs). No Logic Pro or osascript needed.

Covers CAF/SMF extraction, loop MIDI building, region readback parsing, the file
panel confirmation, `audio import --track/--bar`, `sounds place` and the loop checks
of `audio verify` (synthetic audio, calibrated thresholds).
"""

from __future__ import annotations

import math
import os
import struct
import wave
from unittest import mock

import mido
import numpy as np
import pytest
from click.testing import CliRunner

from cli_anything.logic_pro import logic_pro_cli
from cli_anything.logic_pro.core import analysis, audio, loops, project, tracks
from cli_anything.logic_pro.core.session import Session
from cli_anything.logic_pro.utils import macos_bridge as bridge

@pytest.fixture(autouse=True)
def _no_track_stacks(monkeypatch):
    """Fake Logic shows no open Track Stack (collapse_track_stacks reads the AX tree)."""
    from cli_anything.logic_pro.utils import macos_bridge
    monkeypatch.setattr(macos_bridge, "collapse_track_stacks", lambda *a, **k: 0)



@pytest.fixture
def session(tmp_path):
    s = Session(tmp_path / "session.json")
    s.update("open", project_path="/p/Song.logicx", project_name="Song", tempo_bpm=70.0)
    return s


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path / "home"))


# ── fixtures: synthetic CAF / SMF / audio ──────────────────────────────


def smf_bytes(events, ppq=480, extra_meta=b""):
    """Type-0 SMF from raw (delta, bytes) events, with optional raw meta at the start."""
    body = extra_meta
    for delta, ev in events:
        body += loops._enc_vlq(delta) + ev
    body += b"\x00\xff\x2f\x00"
    return (b"MThd" + struct.pack(">IHHH", 6, 0, 1, ppq) +
            b"MTrk" + struct.pack(">I", len(body)) + body)


def caf_bytes(midi: bytes | None = None) -> bytes:
    def chunk(kind, data, size=None):
        return kind + struct.pack(">q", len(data) if size is None else size) + data
    out = b"caff\x00\x01\x00\x00" + chunk(b"desc", b"\x00" * 32)
    if midi is not None:
        out += chunk(b"midi", midi)
    return out + chunk(b"data", b"\x00" * 8, size=-1)


LOOP_SMF = smf_bytes([
    (0, b"\xff\x04\x0bTest Keys 1"),                 # instrument name (meta inside events)
    (0, b"\x90\x43\x64"), (240, b"\x80\x43\x40"),     # G4 on beat 1
    (240, b"\x90\x46\x64"), (480, b"\x80\x46\x40"),   # Bb4 beat 2, held to beat 3
    (480, b"\x90\x4a\x64"),                           # D5 at beat 4 ... held past the loop end
    (960, b"\x80\x4a\x40"),
    (0, b"\xb0\x07\x64"),                             # CC after the end: dropped
])


@pytest.fixture
def midi_caf(tmp_path):
    p = tmp_path / "Keys.caf"
    p.write_bytes(caf_bytes(LOOP_SMF))
    return str(p)


def write_wav(path, x, sr=44100):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return str(path)


G_MINOR = [55, 58, 62, 65, 60, 63, 67]     # G3 Bb3 D4 F4 C4 Eb4 G4
PATTERN = [0, 0.75, 1.5, 2, 3, 3.5, 4.25, 5, 6, 6.5, 7.25]  # beats in an 8-beat loop


def bursts(times, notes, total, sr=44100):
    """Plucked tones (5 harmonics, 0.15 s decay) at ``times``."""
    x = np.zeros(int(total * sr))
    t = np.arange(int(0.25 * sr)) / sr
    for i, at in enumerate(times):
        f = 440 * 2 ** ((notes[i % len(notes)] - 69) / 12)
        tone = sum(math.pow(0.6, h) * np.sin(2 * np.pi * f * (h + 1) * t) for h in range(5))
        tone *= np.exp(-t / 0.05) * 0.3
        s = int(at * sr)
        x[s:s + len(tone)] += tone[: len(x) - s]
    return x


@pytest.fixture
def audio_loop(tmp_path):
    """An 8-beat G-minor 'Apple Loop' at 90 BPM (WAV stands in for the CAF)."""
    spb = 60 / 90
    return write_wav(tmp_path / "loop90.wav", bursts([b * spb for b in PATTERN], G_MINOR, 8 * spb))


def stem_with_loop(tmp_path, bar, tempo=70, shift_beats=0.0, notes=G_MINOR, name="stem.wav"):
    spb = 60 / tempo
    t0 = (bar - 1) * 4 * spb
    times = [t0 + (b + shift_beats) * spb for b in PATTERN]
    return write_wav(tmp_path / name, bursts(times, notes, t0 + 10 * spb))


def loop_entry(path, bar=2, kind="audio", key="G minor", **kw):
    return {"id": "loop:1", "name": "Test Loop", "path": path, "kind": kind, "bar": bar,
            "beats": 8.0, "loop_tempo": 90.0, "key": key, "track": 3, "track_name": "Audio 1",
            "transpose": 0, "project": "/p/Song.logicx", **kw}


# ── CAF and SMF ────────────────────────────────────────────────────────


class TestCafMidi:
    def test_chunks_and_midi_extraction(self, midi_caf):
        kinds = [k for k, _, _ in loops.caf_chunks(midi_caf)]
        assert kinds == ["desc", "midi", "data"]
        assert loops.caf_midi(midi_caf) == LOOP_SMF

    def test_audio_loop_has_no_midi(self, tmp_path):
        p = tmp_path / "a.caf"
        p.write_bytes(caf_bytes(None))
        assert loops.caf_midi(str(p)) is None
        with pytest.raises(ValueError, match="no MIDI part"):
            loops.loop_midi(str(p), 8)

    def test_not_a_caf(self, tmp_path):
        p = tmp_path / "x.caf"
        p.write_bytes(b"RIFF....WAVE")
        with pytest.raises(ValueError, match="not a CAF"):
            list(loops.caf_chunks(str(p)))

    def test_bad_smpte_offset_is_stripped_keeping_times(self):
        # 22 Apple Loops carry FF 54 with seconds = 60, which mido rejects
        bad = smf_bytes([(470, b"\x90\x3c\x64"), (480, b"\x80\x3c\x40")],
                        extra_meta=b"\x0a\xff\x54\x05\x00\x00\x3c\x00\x00")
        with pytest.raises(ValueError):
            mido.MidiFile(file=__import__("io").BytesIO(bad))
        mf = loops.read_smf(bad)
        t, ons = 0, []
        for msg in mf.tracks[0]:
            t += msg.time
            if msg.type == "note_on":
                ons.append(t)
        assert ons == [480]  # the stripped meta's delta (10) carried into the note
        assert not any(m.type == "smpte_offset" for m in mf.tracks[0])

    def test_running_status_survives_stripping(self):
        smf = smf_bytes([(0, b"\x90\x3c\x64"), (240, b"\x3e\x64"), (240, b"\x3c\x00")],
                        extra_meta=b"\x00\xff\x54\x05\x00\x00\x3c\x00\x00")
        mf = loops.read_smf(smf)
        notes = [(m.note, m.velocity) for m in mf.tracks[0] if m.type == "note_on"]
        assert notes == [(60, 100), (62, 100), (60, 0)]


class TestLoopMidi:
    def test_anchored_trimmed_and_named(self, midi_caf):
        built = loops.loop_midi(midi_caf, beats=4, name="Keys Loop")
        assert built["instrument_name"] == "Test Keys 1" and built["notes"] == 3
        mf = built["midi"]
        assert mf.ticks_per_beat == 480 and len(mf.tracks) == 2
        t, events = 0, []
        for m in mf.tracks[1]:
            t += m.time
            events.append((t, m))
        assert events[0][1].type == "track_name" and events[0][1].name == "Keys Loop"
        anchors = [at for at, m in events if m.type == "control_change" and m.control == loops.ANCHOR_CC]
        assert anchors == [0, 4 * 480 - 1]
        offs = {m.note: at for at, m in events if m.type == "note_off"}
        assert offs[0x4A] == 4 * 480 - 1           # held past the end: clamped into the loop
        assert not any(m.type == "control_change" and m.control == 7 for _, m in events)
        assert events[-1][1].type == "end_of_track" and events[-1][0] == 4 * 480

    def test_melodic_loop_gets_an_explicit_program(self, midi_caf):
        """Logic 12.4 stalls minutes on its ch-2 default patch (LOGIC.md hazard 13)."""
        events = [m for m in loops.loop_midi(midi_caf, beats=4)["midi"].tracks[1]]
        progs = [m for m in events if m.type == "program_change"]
        assert len(progs) == 1 and progs[0].program == 0 and progs[0].time == 0

    def test_loop_in_a_later_window_starts_at_its_window(self, tmp_path):
        # notes from tick 7680 (bar 5 of the file), loop of 4 beats -> origin 7680
        p = tmp_path / "late.caf"
        p.write_bytes(caf_bytes(smf_bytes([(7680 + 240, b"\x90\x3c\x64"), (240, b"\x80\x3c\x40"),
                                           (480, b"\x90\x3e\x64"), (240, b"\x80\x3e\x40")])))
        built = loops.loop_midi(str(p), 4)
        assert built["origin_beats"] == 16
        t, ons = 0, []
        for m in built["midi"].tracks[1]:
            t += m.time
            if m.type == "note_on" and m.velocity:
                ons.append(t)
        assert ons == [240, 960]

    def test_transpose_and_range(self, midi_caf):
        mf = loops.loop_midi(midi_caf, 4, transpose=2)["midi"]
        assert sorted({m.note for m in mf.tracks[1] if m.type == "note_on"}) == [0x45, 0x48, 0x4C]
        with pytest.raises(ValueError, match="out of MIDI range"):
            loops.loop_midi(midi_caf, 4, transpose=60)

    def test_ppq_is_rescaled(self, tmp_path):
        p = tmp_path / "k.caf"
        p.write_bytes(caf_bytes(smf_bytes([(960, b"\x90\x3c\x64"), (960, b"\x80\x3c\x40")], ppq=960)))
        mf = loops.loop_midi(str(p), 4)["midi"]
        t, on = 0, None
        for m in mf.tracks[1]:
            t += m.time
            if m.type == "note_on" and m.velocity:
                on = t
        assert on == 480

    def test_drum_loops_cannot_be_transposed(self, tmp_path):
        p = tmp_path / "d.caf"
        p.write_bytes(caf_bytes(smf_bytes([(0, b"\x99\x24\x64"), (240, b"\x89\x24\x40")])))
        assert loops.loop_midi(str(p), 4)["drums"] is True
        with pytest.raises(ValueError, match="drum"):
            loops.loop_midi(str(p), 4, transpose=3)


# ── Logic readback and file panels ─────────────────────────────────────

REGIONS_RAW = (
    "LANE\tTrack 1 “Studio Grand”\n"
    "REGION\tTrack 1\tRegion starts at 1 bar  and ends at 9 bars , MIDI region. Contains MIDI "
    "note and controller events. Drag the middle to move.\t8 bars \tfalse\n"
    "LANE\tTrack 2 “Audio 1”, input monitoring\n"
    "REGION\tCop Show Clav 04\tRegion starts at 5 bars  and ends at 7 bars , Audio region. An "
    "editable object.\t2 bars \ttrue\n"
    "REGION\tOdd\tRegion starts at 7 bars 3 beats  and ends at 9 bars 3 beats , Audio region.\t\tfalse\n"
    "LANE\tTrack Background\n"
)


class TestRegionReadback:
    def test_parse_regions(self):
        lanes = bridge.parse_regions(REGIONS_RAW)
        assert [(l["index"], l["name"]) for l in lanes] == [(1, "Studio Grand"), (2, "Audio 1")]
        cop = lanes[1]["regions"][0]
        assert cop == {"name": "Cop Show Clav 04", "kind": "audio", "start": "5 bars",
                       "end": "7 bars", "start_bar": 5, "end_bar": 7, "length": "2 bars",
                       "selected": True}
        odd = lanes[1]["regions"][1]
        assert odd["start_bar"] is None and odd["start"] == "7 bars 3 beats"
        assert lanes[0]["regions"][0]["kind"] == "midi" and lanes[0]["regions"][0]["start_bar"] == 1

    def test_position_words(self):
        assert bridge.parse_position_words("1 bar ") == {"bar": 1}
        assert bridge.parse_position_words("7 bars 3 beats") == {"bar": 7, "beat": 3}


class TestPanelConfirm:
    def test_press_repeats_until_panel_closes(self):
        answers = iter(["open", "open", "closed"])
        with mock.patch.object(bridge, "run_applescript", side_effect=lambda s, **k: next(answers)) as run, \
                mock.patch("time.sleep"):
            bridge.press_panel_button("Open File", "Open")
        assert run.call_count == 3
        assert 'click button "Open" of window "Open File"' in run.call_args_list[0].args[0]

    def test_cancels_and_raises_when_never_accepted(self):
        scripts = []

        def fake(script, **k):
            scripts.append(script)
            return "open"
        with mock.patch.object(bridge, "run_applescript", side_effect=fake), mock.patch("time.sleep"), \
                mock.patch("time.monotonic", side_effect=[0, 0, 1, 100]):
            with pytest.raises(RuntimeError, match="did not accept 'Open'"):
                bridge.press_panel_button("Open File", "Open")
        assert 'click button "Cancel"' in scripts[-1]

    @staticmethod
    def _fake_panel(scripts):
        """The Go-to-folder sheet opens after ⇧⌘G and closes after its Return."""
        def run(script, **k):
            scripts.append(script)
            if "exists window" in script:
                return "0"                      # sheet closed
            if "count of sheets" in script:
                return "1"                      # sheet open
            return ""
        return run

    def test_named_button_is_pressed_not_returned(self):
        scripts = []
        with mock.patch.object(bridge, "wait_for_panel", return_value="Open File"), \
                mock.patch.object(bridge, "run_applescript", side_effect=self._fake_panel(scripts)), \
                mock.patch.object(bridge, "press_panel_button") as press, mock.patch("time.sleep"):
            bridge.fill_file_panel("/x/loop.caf", button="Open")
        assert sum(s.count("key code 36") for s in scripts) == 1  # only the Go-to-Folder Return
        press.assert_called_once_with("Open File", "Open")

    def test_save_panels_still_confirm_with_return(self):
        scripts = []
        with mock.patch.object(bridge, "wait_for_panel", return_value="Save"), \
                mock.patch.object(bridge, "run_applescript", side_effect=self._fake_panel(scripts)), \
                mock.patch.object(bridge, "press_panel_button") as press, mock.patch("time.sleep"):
            bridge.fill_file_panel("/x", filename="mix")
        assert sum(s.count("key code 36") for s in scripts) == 2
        press.assert_not_called()

    def test_path_is_typed_only_once_the_go_to_sheet_is_open(self):
        """12.4: a late sheet kept an old path; the path is now typed after the sheet shows,
        over a select-all."""
        scripts = []
        with mock.patch.object(bridge, "wait_for_panel", return_value="Save"), \
                mock.patch.object(bridge, "run_applescript", side_effect=self._fake_panel(scripts)), \
                mock.patch("time.sleep"):
            bridge.fill_file_panel("/x/dir", filename="mix")
        first_sheet_check = next(i for i, s in enumerate(scripts) if "count of sheets" in s)
        typed = next(i for i, s in enumerate(scripts) if '"/x/dir"' in s)
        assert first_sheet_check < typed and 'keystroke "a" using {command down}' in scripts[typed]


# ── audio import --track/--bar ─────────────────────────────────────────


def _hdr(names):
    return [{"index": i + 1, "name": n, "flags": [], "frame": [0, 100 + 65 * i, 300, 65],
             "name_x": 60, "visible": True} for i, n in enumerate(names)]


def _lane(index, name, *regions):
    return {"index": index, "name": name, "regions": [
        {"name": r, "kind": "audio", "start": f"{s} bars", "end": f"{e} bars", "start_bar": s,
         "end_bar": e, "length": None, "selected": False} for r, s, e in regions]}


@pytest.fixture
def wav(tmp_path):
    return write_wav(tmp_path / "a.wav", np.zeros(100))


class TestImportPlacement:
    def test_goto_bar_refuses_clamped_playhead(self, session):
        with mock.patch("cli_anything.logic_pro.core.transport.goto",
                        return_value={"position": "3 1 1 1"}):
            with pytest.raises(ValueError, match="project ends earlier"):
                audio.goto_bar(session, 9)

    def test_track_and_bar(self, session, wav):
        regions = iter([[_lane(2, "Audio 1")], [_lane(2, "Audio 1", ("a", 5, 7))]])
        with mock.patch.object(project, "_require_document", return_value={"index": 1}), \
                mock.patch.object(audio, "goto_bar") as goto, \
                mock.patch.object(bridge, "logic_track_headers", return_value=_hdr(["Keys", "Audio 1"])), \
                mock.patch.object(bridge, "click_track_header") as click, \
                mock.patch.object(bridge, "logic_regions", side_effect=lambda: next(regions)), \
                mock.patch.object(bridge, "activate_logic"), mock.patch.object(bridge, "send_keystroke"), \
                mock.patch.object(bridge, "wait_for_panel", return_value="Open File"), \
                mock.patch.object(bridge, "fill_file_panel"), \
                mock.patch.object(bridge, "require_no_alert"), mock.patch("time.sleep"):
            res = audio.import_audio(session, wav, track=2, bar=5)
        goto.assert_called_once_with(session, 5)
        assert click.call_args.args[0]["name"] == "Audio 1"
        assert res["track"] == 2 and res["region"]["start_bar"] == 5 and not res["warnings"]

    def test_chosen_non_audio_track_is_refused_not_replaced(self, session, wav):
        with mock.patch.object(project, "_require_document", return_value={"index": 1}), \
                mock.patch.object(bridge, "logic_track_headers", return_value=_hdr(["Keys"])), \
                mock.patch.object(bridge, "click_track_header"), \
                mock.patch.object(bridge, "logic_regions", return_value=[]), \
                mock.patch.object(bridge, "trigger_menu"), \
                mock.patch.object(bridge, "wait_for_panel", side_effect=RuntimeError("No file panel")), \
                mock.patch.object(bridge, "activate_logic"), mock.patch.object(bridge, "send_keystroke"), \
                mock.patch.object(tracks, "add_track") as add, mock.patch("time.sleep"):
            with pytest.raises(LookupError, match="choose an audio track"):
                audio.import_audio(session, wav, track=1)
        add.assert_not_called()


# ── sounds place ───────────────────────────────────────────────────────


@pytest.fixture
def loop_rec(audio_loop):
    return {"id": "loop:7", "type": "loop", "name": "Test Loop", "path": audio_loop,
            "category": "Keyboards/Electric Piano", "instrument": "Keyboards", "key": "G minor",
            "tempo": 90.0, "beats": 8.0, "loop_kind": "audio"}


class TestPlaceLoop:
    def _timing(self, key=None, tempo=90.0):
        return {"tempo_bpm": tempo, "time_signature": "4/4", "beats_per_bar": 4.0, "key": key,
                "source": "saved project"}

    def test_audio_loop_is_imported_and_recorded(self, session, loop_rec):
        imported = {"track": 3, "track_name": "Audio 1", "created_audio_track": {"name": "Audio 1"},
                    "region": {"start_bar": 5, "end_bar": 7}, "warnings": []}
        with mock.patch.object(project, "_require_document"), \
                mock.patch.object(loops.catalog, "info", return_value=loop_rec), \
                mock.patch.object(loops, "project_timing", return_value=self._timing("G minor")), \
                mock.patch.object(audio, "import_audio", return_value=imported) as imp:
            res = loops.place_loop(session, "Test Loop", 5)
            again = loops.place_loop(session, "Test Loop", 5)  # same track+bar replaces the entry
        imp.assert_called_with(session, loop_rec["path"], track=None, bar=5)
        assert res["kind"] == "audio" and res["track"] == 3 and res["expected_bars"] == 2
        assert res["warnings"] == [] and again["warnings"] == []
        assert [(l["track"], l["bar"], l["project"]) for l in session.state["loops"]] == \
            [(3, 5, "/p/Song.logicx")]

    def test_warns_on_key_and_tempo_mismatch(self, session, loop_rec):
        imported = {"track": 3, "track_name": "Audio 1", "created_audio_track": None,
                    "region": {"start_bar": 5, "end_bar": 6}, "warnings": []}
        with mock.patch.object(project, "_require_document"), \
                mock.patch.object(loops.catalog, "info", return_value=loop_rec), \
                mock.patch.object(loops, "project_timing", return_value=self._timing("C major", 70.0)), \
                mock.patch.object(audio, "import_audio", return_value=imported):
            res = loops.place_loop(session, "Test Loop", 5, track=3)
        text = " ".join(res["warnings"])
        assert "ends at bar 6, expected 7" in text and "differs from the project key C major" in text
        assert "90 BPM and the project 70 BPM" in text and "its own tempo" in text

    @pytest.mark.parametrize("kwargs, match", [
        ({"bar": 0}, "whole bar"),
        ({"bar": 2, "transpose": 2}, "needs --as-midi"),
        ({"bar": 2, "as_midi": True}, "audio loop"),
        ({"bar": 2, "patch": "Byte Bass"}, "only applies with --as-midi"),
    ])
    def test_refusals(self, session, loop_rec, kwargs, match):
        with mock.patch.object(project, "_require_document"), \
                mock.patch.object(loops.catalog, "info", return_value=loop_rec), \
                mock.patch.object(loops, "project_timing", return_value=self._timing()), \
                mock.patch.object(audio, "import_audio", return_value={}):
            bar = kwargs.pop("bar")
            with pytest.raises(ValueError, match=match):
                loops.place_loop(session, "Test Loop", bar, **kwargs)

    def test_non_loop_is_refused(self, session):
        with mock.patch.object(loops.catalog, "info",
                               return_value={"type": "kit", "name": "Dusty Fingers"}):
            with pytest.raises(ValueError, match="not a loop"):
                loops.resolve_loop("Dusty Fingers")

    def test_midi_loop_gets_notes_and_a_patch(self, session, midi_caf):
        rec = {"id": "loop:9", "type": "loop", "name": "Keys", "path": midi_caf,
               "category": "Keyboards/Clavinet", "instrument": "Keyboards", "key": "G minor",
               "tempo": 91.0, "beats": 4.0, "loop_kind": "midi"}
        placed = {"track": 4, "track_name": "Studio Grand",
                  "region": {"start_bar": 5, "end_bar": 6}}
        with mock.patch.object(project, "_require_document"), \
                mock.patch.object(loops.catalog, "info", return_value=rec), \
                mock.patch.object(loops, "project_timing", return_value=self._timing("A minor")), \
                mock.patch.object(loops, "_import_midi_at", return_value=placed) as imp, \
                mock.patch.object(loops, "choose_patch", return_value=("Solid Clav", "category match")), \
                mock.patch("cli_anything.logic_pro.core.library.load_sound",
                           return_value={"track_name": "Solid Clav", "warnings": []}) as load:
            res = loops.place_loop(session, "Keys", 5, as_midi=True, transpose=2)
        mid = mido.MidiFile(imp.call_args.args[1])
        assert sorted({m.note for m in mid.tracks[1] if m.type == "note_on"}) == [0x45, 0x48, 0x4C]
        load.assert_called_once_with(session, "Solid Clav", track=4)
        assert res["kind"] == "midi" and res["track_name"] == "Solid Clav"
        assert res["loop_key"] == "A minor" and res["patch_source"] == "category match"
        assert not any("differs" in w for w in res["warnings"])  # transposed into the song key
        assert session.state["loops"][0]["transpose"] == 2

    def test_choose_patch(self):
        def info(name):
            if name == "Test Keys 1":
                return {"type": "patch", "name": name, "category": "Instrument/Keyboards"}
            raise LookupError(name)
        rec = {"category": "Keyboards/Clavinet", "instrument": "Keyboards"}
        with mock.patch.object(loops.catalog, "info", side_effect=info):
            assert loops.choose_patch(rec, "Test Keys 1") == ("Test Keys 1", "embedded")
        hits = {"results": [{"name": "Lead Gtr", "category": "Audio/Guitar"},
                            {"name": "Solid Clav", "category": "Instrument/Vintage Clav"}]}
        with mock.patch.object(loops.catalog, "info", side_effect=info), \
                mock.patch.object(loops.catalog, "search", return_value=hits) as search:
            assert loops.choose_patch(rec, "AudioInst  1") == ("Solid Clav", "category match ('Clavinet')")
        assert search.call_args.args[0] == "Clavinet"
        with mock.patch.object(loops.catalog, "info", side_effect=info), \
                mock.patch.object(loops.catalog, "search", return_value={"results": []}):
            assert loops.choose_patch(rec, None) == (None, "none")

    def test_placed_loops_belong_to_the_project(self, session):
        session.update("x", loops=[loop_entry("/a"), {**loop_entry("/b"), "project": "/other.logicx"}])
        assert [l["path"] for l in loops.placed_loops(session)] == ["/a"]

    def test_save_as_moves_loops_to_the_copy(self, session, tmp_path):
        session.update("x", loops=[loop_entry("/a")])
        dest = tmp_path / "Copy.logicx"
        copy = {"index": 1, "name": "Copy", "path": str(dest), "modified": False}
        with mock.patch.object(project, "_require_document",
                               return_value={"index": 1, "path": None, "modified": True}), \
                mock.patch.object(project, "_save_copy_and_reopen", return_value=copy), \
                mock.patch.object(project, "metadata_plist", return_value=tmp_path), \
                mock.patch.object(project, "read_project_metadata",
                                  return_value={"tempo_bpm": 70, "time_signature": "4/4"}), \
                mock.patch.object(project, "find_document", return_value=copy):
            project.save_project(session, str(dest))
        assert session.state["loops"][0]["project"] == str(dest.resolve())
        assert loops.placed_loops(session)


# ── loop checks (analysis) ─────────────────────────────────────────────


class TestLoopChecks:
    def test_onsets_and_alignment(self):
        sr = 44100
        x = bursts([0.5, 1.25, 2.0, 3.1], [60], 4.0)
        found = analysis.onset_times(x, sr)
        assert np.allclose(found, [0.5, 1.25, 2.0, 3.1], atol=0.012)
        lag, recall = analysis.align_onsets(found, np.array([0.0, 0.75, 1.5, 2.6]), 0.45, 3.0, 0.5)
        assert abs(lag - 0.05) <= 0.012 and recall == 1.0

    def test_key_measures(self):
        sr = 44100
        x = bursts(np.arange(7) * 0.3, G_MINOR, 2.5)
        c = analysis.chroma(x, sr)
        assert analysis.scale_share(c, 7, "minor") > 0.8
        assert analysis.best_key(c)[0] in ("G minor", "A# major")  # relative keys tie
        assert analysis.scale_share(c, 6, "major") < 0.5

    def test_placed_loop_passes(self, tmp_path, audio_loop):
        stem = analysis.load_audio(stem_with_loop(tmp_path, bar=2))
        checks = analysis.check_loop(stem, loop_entry(audio_loop, bar=2), 70, 4)
        assert [c["passed"] for c in checks] == [True, True], checks
        assert abs(checks[0]["offset_ms"]) <= 15 and checks[0]["onsets_found"] >= 0.9
        assert checks[1]["scale_share"] >= 0.8

    def test_loop_a_beat_late_fails(self, tmp_path, audio_loop):
        stem = analysis.load_audio(stem_with_loop(tmp_path, bar=2, shift_beats=1))
        checks = analysis.check_loop(stem, loop_entry(audio_loop, bar=2), 70, 4)
        assert checks[0]["passed"] is False and "not on the grid" in checks[0]["reason"]
        assert abs(checks[0]["offset_ms"] - 857) <= 20

    def test_loop_not_stretched_to_tempo_fails(self, tmp_path, audio_loop):
        stem = analysis.load_audio(stem_with_loop(tmp_path, bar=2, tempo=90))  # played at 90, song 70
        checks = analysis.check_loop(stem, loop_entry(audio_loop, bar=2), 70, 4)
        assert checks[0]["passed"] is False

    def test_wrong_key_and_silence_fail(self, tmp_path, audio_loop):
        stem = analysis.load_audio(stem_with_loop(tmp_path, bar=2))
        checks = analysis.check_loop(stem, loop_entry(audio_loop, bar=2), 70, 4, key="F# major")
        assert checks[1]["passed"] is False and "sounds like" in checks[1]["reason"]
        silent = analysis.load_audio(write_wav(tmp_path / "s.wav", np.zeros(44100 * 12)))
        checks = analysis.check_loop(silent, loop_entry(audio_loop, bar=2), 70, 4)
        assert checks == [{"piece": "loop Test Loop @ bar 2", "passed": False, "level_dbfs": float("-inf"),
                           "reason": "silent where the loop should play (-inf dBFS)"}]

    def test_midi_loop_reference_comes_from_its_notes(self, midi_caf):
        ref = analysis.loop_reference_onsets(loop_entry(midi_caf, kind="midi", beats=4.0), 0.5)
        assert np.allclose(ref, [0.0, 0.5, 1.5])  # beats 0, 1, 3 at 120 BPM

    def test_xcorr_offset_is_exact_and_rejects_a_stretched_copy(self):
        sr = 44100
        rng = np.random.default_rng(1)
        ref = bursts([0, 0.4, 0.9, 1.3], G_MINOR, 2.0) + rng.normal(0, 0.01, 2 * sr)
        stem = np.zeros(6 * sr)
        at = 2.0 + 0.0123
        stem[int(round(at * sr)):int(round(at * sr)) + len(ref)] = ref
        lag, match = analysis.xcorr_offset(stem, ref, sr, 2.0, search=0.5)
        assert abs(lag - 0.0123) < 0.0001 and match > 0.99
        stretched = np.interp(np.arange(0, len(ref), 1.02), np.arange(len(ref)), ref)
        assert analysis.xcorr_offset(stem, stretched, sr, 2.0, search=0.5)[1] < analysis.LOOP_MATCH_MIN
        assert analysis.xcorr_offset(np.zeros(6 * sr), ref, sr, 2.0, search=0.5) == (0.0, 0.0)

    def test_loop_at_its_own_tempo_is_matched_by_its_audio(self, tmp_path):
        """12.4 plays an imported loop at its own tempo: the stem holds a copy of the file, so the
        check correlates the audio (onset detection on two contexts disagreed, C6 run 2)."""
        spb = 60 / 90
        src = bursts([b * spb for b in PATTERN], G_MINOR, 8 * spb)
        path = write_wav(tmp_path / "loop.wav", src)
        t0 = 4 * spb                                     # bar 2
        for shift, passed in ((0.0, True), (0.5, False)):  # on the bar; half a beat late
            stem = np.zeros(int((t0 + 12 * spb) * 44100))
            s = int(round((t0 + shift * spb) * 44100))
            stem[s:s + len(src)] = src
            checks = analysis.check_loop(analysis.load_audio(write_wav(tmp_path / "s.wav", stem)),
                                         loop_entry(path, bar=2), 90, 4)
            c = checks[0]
            assert c["method"] == "audio match" and c["passed"] is passed, c
            assert abs(c["offset_ms"] - shift * spb * 1000) <= 1 and c["match"] > 0.95
            if not passed:
                assert "not on the grid" in c["reason"]


@pytest.mark.library
class TestLoopChecksReal:
    """A perfect copy of a real Apple Loop at bar 13 must pass. The onset check failed these three
    (36-49 % found) on Logic's own stems, which were sample-identical to the files (C6 run 2)."""

    @pytest.fixture(autouse=True)
    def real_catalog(self, monkeypatch):
        """Use the user's catalogue cache: isolated_home would rebuild it (~150 s on the ExFAT drive)."""
        from pathlib import Path
        cached = Path.home() / ".cli-anything-logic-pro" / "catalog.db"
        if cached.exists() and "CLI_ANYTHING_LOGIC_PRO_CATALOG" not in os.environ:
            monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_CATALOG", str(cached))

    @pytest.mark.parametrize("name,tempo", [("Bluesy Guitar Chords 01", 120), ("Trust Me Piano", 85),
                                            ("Dusty Springs Wobbly Tines", 80)])
    def test_exact_copy_passes(self, name, tempo):
        rec = loops.resolve_loop(name)
        src = analysis.decode_audio(rec["path"])
        t0 = 12 * 4 * 60 / tempo
        stem = np.zeros(int((t0 + rec["beats"] * 60 / tempo + 4) * src.sr))
        s = int(round(t0 * src.sr))
        stem[s:s + len(src.samples)] = src.samples
        audio = analysis.Audio(stem, src.sr, 1, 24)
        entry = {"name": name, "path": rec["path"], "kind": "audio", "bar": 13, "beats": rec["beats"],
                 "loop_tempo": rec["tempo"], "key": rec["key"]}
        checks = analysis.check_loop(audio, entry, tempo, 4)
        assert all(c["passed"] for c in checks), checks
        assert abs(checks[0]["offset_ms"]) <= 1


# ── audio verify with placed loops ─────────────────────────────────────


class TestVerifyWithLoops:
    def test_a_drum_track_is_judged_by_its_kits_pad_map(self, session, tmp_path):
        # Late Pocket (2026-12-15): the stem of track "Platinum Cuts" is checked with that kit's
        # pads (catalogue), the melodic track without
        from cli_anything.logic_pro.core import catalog
        mid = tmp_path / "song.mid"
        mf = mido.MidiFile(type=1)
        for note, ch in ((60, 0), (53, 9)):
            mf.tracks.append(mido.MidiTrack([mido.Message("note_on", note=note, velocity=90, channel=ch),
                                             mido.Message("note_off", note=note, time=480, channel=ch)]))
        mf.save(mid)
        stems = [str(tmp_path / f"{n}.wav") for n in ("Keys", "Platinum Cuts")]
        got = {}

        def analyze(path, mt, pads=None):
            got[path.split("/")[-1]] = pads
            return {"stem": path, "profile": {"silent": False}, "checks": [], "passed": True}
        pads = {53: "Kick 2 - Platinum Cuts"}
        with mock.patch.object(bridge, "logic_track_headers", return_value=_hdr(["Keys", "Platinum Cuts"])), \
                mock.patch.object(bridge, "logic_regions", return_value=[]), \
                mock.patch.object(audio, "export_stems", return_value={
                    "stems": stems, "warnings": [], "settings": {}, "directory": str(tmp_path)}), \
                mock.patch.object(catalog, "kit_pads", side_effect=lambda n: pads if n == "Platinum Cuts" else None), \
                mock.patch.object(analysis, "analyze_stem", side_effect=analyze):
            res = audio.verify(session, str(mid), str(tmp_path / "out"))
        assert got == {"Keys.wav": None, "Platinum Cuts.wav": pads}
        assert [t.get("pad_map") for t in res["tracks"]] == [None, "Platinum Cuts"]

    def test_midi_maps_around_loop_tracks_and_loops_are_checked(self, session, tmp_path):
        mid = tmp_path / "song.mid"
        mf = mido.MidiFile(type=1)
        for note in (60, 64):
            mf.tracks.append(mido.MidiTrack([mido.Message("note_on", note=note, velocity=90),
                                             mido.Message("note_off", note=note, time=480)]))
        mf.save(mid)
        session.update("loops", loops=[loop_entry("/l.caf", bar=5, track=2)])
        stems = [str(tmp_path / f"{n}.wav") for n in ("Keys", "Audio 1", "Bass")]
        analyzed = []

        def analyze(path, mt, pads=None):
            analyzed.append((path.split("/")[-1], mt))
            return {"stem": path, "profile": {"silent": False}, "checks": [], "passed": True}
        with mock.patch.object(bridge, "logic_track_headers", return_value=_hdr(["Keys", "Audio 1", "Bass"])), \
                mock.patch.object(bridge, "logic_regions",
                                  return_value=[_lane(2, "Audio 1", ("Test Loop", 4, 6))]), \
                mock.patch.object(audio, "export_stems", return_value={
                    "stems": stems, "warnings": [], "settings": {}, "directory": str(tmp_path)}), \
                mock.patch.object(loops, "project_timing", return_value={
                    "tempo_bpm": 70.0, "beats_per_bar": 4.0, "key": None}), \
                mock.patch.object(analysis, "analyze_stem", side_effect=analyze), \
                mock.patch.object(analysis, "load_audio", return_value="AUDIO"), \
                mock.patch.object(analysis, "check_loop", return_value=[
                    {"piece": "loop Test Loop @ bar 5", "passed": True}]) as check:
            res = audio.verify(session, str(mid), str(tmp_path / "out"), key="G minor")
        names = [n for n, _ in analyzed]
        assert names == ["Keys.wav", "Audio 1.wav", "Bass.wav"]
        assert [mt["onsets"][0][1] if mt else None for _, mt in analyzed] == [60, None, 64]
        check.assert_called_once()
        assert check.call_args.args[2:] == (70.0, 4.0, "G minor")
        assert res["passed"] is False  # Logic's region starts at bar 4, not 5
        assert res["failures"] == ["Audio 1: loop Test Loop @ bar 5 region: Logic shows no 'Test Loop' "
                                   "region starting at bar 5 on this track (found starts: [4])"]


# ── song key (midi create --key) ───────────────────────────────────────


class TestSongKey:
    @pytest.mark.parametrize("text, smf", [("G minor", "Gm"), ("Gm", "Gm"), ("F# major", "F#"),
                                           ("Bb", "Bb"), ("A# minor", "Bbm"), ("C#", "Db")])
    def test_smf_key(self, text, smf):
        from cli_anything.logic_pro.core import midi
        assert midi.smf_key(text) == smf

    def test_create_writes_key_signature(self, tmp_path):
        from cli_anything.logic_pro.core import midi
        info = midi.create_midi(str(tmp_path / "k.mid"), ["G3:4"], tempo_bpm=90, key="G minor")
        assert info["key"] == "Gm"
        assert midi.create_midi(str(tmp_path / "n.mid"), ["G3:4"])["key"] is None
        with pytest.raises(ValueError, match="Bad key"):
            midi.create_midi(str(tmp_path / "b.mid"), ["G3:4"], key="H minor")


# ── CLI ────────────────────────────────────────────────────────────────


class TestCLI:
    def test_place_help_and_import_options(self):
        r = CliRunner().invoke(logic_pro_cli.cli, ["sounds", "place", "--help"])
        assert r.exit_code == 0 and "--bar" in r.output and "--as-midi" in r.output
        r = CliRunner().invoke(logic_pro_cli.cli, ["audio", "import", "--help"])
        assert "--track" in r.output and "--bar" in r.output
        r = CliRunner().invoke(logic_pro_cli.cli, ["audio", "verify", "--help"])
        assert "--key" in r.output

    def test_place_requires_bar(self):
        r = CliRunner().invoke(logic_pro_cli.cli, ["--json", "sounds", "place", "X"])
        assert r.exit_code == 2 and "--bar" in r.output


def test_choose_patch_prefers_a_plain_patch_in_the_matching_folder():
    """12.4: "Smooth Echo Clav" (…/Clavinet/Processed) smeared a loop's attacks by 339 ms."""
    from cli_anything.logic_pro.core import catalog
    hits = {"results": [
        {"name": "Smooth Echo Clav", "category": "Instrument/Keyboard/Clavinet/Processed", "complete": True},
        {"name": "Distorted Clav", "category": "Instrument/Keyboard/Clavinet", "complete": True},
        {"name": "Broken Clav", "category": "Instrument/Keyboard/Clavinet", "complete": False},
        {"name": "Seventies Clav", "category": "Instrument/Keyboard/Clavinet", "complete": True},
    ]}
    with mock.patch.object(catalog, "info", side_effect=LookupError("gone")), \
            mock.patch.object(catalog, "search", return_value=hits):
        name, source = loops.choose_patch({"category": "Keyboards/Clavinet", "instrument": "Keyboards"},
                                          "Throaty Clavinet")
    assert name == "Seventies Clav" and source == "category match ('Clavinet')"
