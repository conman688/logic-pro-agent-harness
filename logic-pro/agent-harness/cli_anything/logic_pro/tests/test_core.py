"""Unit tests for cli-anything-logic-pro. No Logic Pro or osascript needed."""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import struct
import subprocess
import wave
from unittest import mock

import mido
import pytest
from click.testing import CliRunner

from cli_anything.logic_pro import logic_pro_cli
from cli_anything.logic_pro.core import audio, midi, project, tracks, transport
from cli_anything.logic_pro.core.session import MAX_UNDO, Session
from cli_anything.logic_pro.utils import macos_bridge as bridge


@pytest.fixture(autouse=True)
def _no_track_stacks(monkeypatch):
    """Fake Logic shows no open Track Stack (collapse_track_stacks reads the AX tree)."""
    monkeypatch.setattr(bridge, "collapse_track_stacks", lambda *a, **k: 0)


@pytest.fixture
def session(tmp_path):
    return Session(tmp_path / "session.json")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path / "home"))


# ── session ────────────────────────────────────────────────────────────


class TestSession:
    def test_defaults(self, session):
        assert session.state["transport"] == "stopped"
        assert session.state["tempo_bpm"] == 120.0
        assert session.state["tracks"] == []
        assert session.undo_stack == [] and session.redo_stack == []

    def test_update_persists_and_reloads(self, session):
        session.update("set tempo", tempo_bpm=98.5, project_name="Song")
        again = Session(session.path)
        assert again.state["tempo_bpm"] == 98.5
        assert again.state["project_name"] == "Song"
        assert again.history()["undo"] == ["set tempo"]

    def test_undo_redo_round_trip(self, session):
        session.update("a", tempo_bpm=100)
        session.update("b", tempo_bpm=110)
        assert session.undo() == "b"
        assert session.state["tempo_bpm"] == 100
        assert session.undo() == "a"
        assert session.state["tempo_bpm"] == 120.0
        assert session.redo() == "a"
        assert session.redo() == "b"
        assert session.state["tempo_bpm"] == 110
        assert Session(session.path).state["tempo_bpm"] == 110

    def test_new_change_clears_redo(self, session):
        session.update("a", tempo_bpm=100)
        session.undo()
        session.update("c", tempo_bpm=130)
        assert session.redo_stack == []
        with pytest.raises(IndexError):
            session.redo()

    def test_undo_depth_capped_at_50(self, session):
        for i in range(MAX_UNDO + 10):
            session.update(f"step {i}", tempo_bpm=60 + i)
        assert len(session.undo_stack) == MAX_UNDO
        assert session.undo_stack[0]["label"] == "step 10"
        assert len(Session(session.path).undo_stack) == MAX_UNDO

    def test_snapshots_are_deep_copies(self, session):
        tracks_in = [{"id": 1, "name": "Bass"}]
        session.update("track", tracks=tracks_in)
        session.update("tempo", tempo_bpm=99)
        tracks_in[0]["name"] = "CALLER-MUTATED"          # caller's list not aliased
        session.state["tracks"][0]["name"] = "LIVE-MUTATED"  # live state not aliased into snapshot
        session.undo()
        assert session.state["tracks"][0]["name"] == "Bass"

    def test_unknown_field_rejected(self, session):
        with pytest.raises(KeyError):
            session.update("bad", nonsense=1)

    def test_invalid_transport_rejected(self, session):
        with pytest.raises(ValueError):
            session.update("bad", transport="flying")

    def test_empty_undo_raises(self, session):
        with pytest.raises(IndexError):
            session.undo()

    def test_corrupt_file_moved_aside(self, tmp_path):
        path = tmp_path / "session.json"
        path.write_text("{not json")
        s = Session(path)
        assert s.warning and "corrupt" in s.warning
        assert list(tmp_path.glob("session.json.corrupt-*"))
        assert s.state["transport"] == "stopped"

    def test_reset_is_undoable(self, session):
        session.update("a", project_name="X")
        session.reset()
        assert session.state["project_name"] is None
        session.undo()
        assert session.state["project_name"] == "X"

    def test_saved_file_is_valid_json(self, session):
        session.update("a", tempo_bpm=101)
        data = json.loads(session.path.read_text())
        assert data["version"] == 1 and data["state"]["tempo_bpm"] == 101


# ── midi ───────────────────────────────────────────────────────────────


class TestMidiNotes:
    @pytest.mark.parametrize("name,value", [
        ("C4", 60), ("A4", 69), ("C#4", 61), ("Db4", 61), ("B3", 59),
        ("C-1", 0), ("G9", 127), ("60", 60), ("0", 0),
    ])
    def test_scientific(self, name, value):
        assert midi.note_to_midi(name) == value

    def test_logic_naming(self):
        assert midi.note_to_midi("C3", middle_c="C3") == 60
        assert midi.note_to_midi("A3", middle_c="C3") == 69

    @pytest.mark.parametrize("bad", ["H4", "C", "G#9", "128", "C4.5", ""])
    def test_invalid(self, bad):
        with pytest.raises(ValueError):
            midi.note_to_midi(bad)

    def test_bad_middle_c(self):
        with pytest.raises(ValueError):
            midi.note_to_midi("C4", middle_c="C5")

    def test_chords(self):
        assert midi.chord_to_midi("C") == (60, 64, 67)
        assert midi.chord_to_midi("Am") == (69, 72, 76)
        assert midi.chord_to_midi("G7", octave=3) == (55, 59, 62, 65)
        assert midi.chord_to_midi("F#m7b5") == (66, 69, 72, 76)
        with pytest.raises(ValueError):
            midi.chord_to_midi("Cwhatever")

    def test_parse_sequence(self):
        ev = midi.parse_sequence("C4:1 E4+G4:2:80, r:0.5 @Am")
        assert ev[0] == midi.NoteEvent((60,), 1.0, 96)
        assert ev[1] == midi.NoteEvent((64, 67), 2.0, 80)
        assert ev[2] == midi.NoteEvent((), 0.5, 96)
        assert ev[3].pitches == (69, 72, 76)

    @pytest.mark.parametrize("bad", ["C4:0", "C4:1:0", "C4:1:200", "C4:x", "C4:1:2:3", "   "])
    def test_parse_errors(self, bad):
        with pytest.raises(ValueError):
            midi.parse_sequence(bad)


class TestMidiFile:
    def test_create_writes_valid_smf(self, tmp_path):
        out = tmp_path / "song.mid"
        info = midi.create_midi(str(out), ["C4:1 E4:1 G4:2", "C3:4"], tempo_bpm=90,
                                time_signature="3/4", program=33, track_names=["Lead", "Bass"])
        raw = out.read_bytes()
        assert raw[:4] == b"MThd" and b"MTrk" in raw
        assert struct.unpack(">HHH", raw[8:14]) == (1, 3, 480)
        assert info["tempo_bpm"] == 90.0 and info["time_signature"] == "3/4"
        assert info["note_count"] == 4
        assert [t["name"] for t in info["tracks"]] == ["song", "Lead", "Bass"]
        assert info["duration_seconds"] == pytest.approx(4 * 60 / 90, abs=0.01)
        progs = [m for m in mido.MidiFile(out).tracks[1] if m.type == "program_change"]
        assert progs[0].program == 33

    def test_note_off_before_note_on_at_same_tick(self, tmp_path):
        out = tmp_path / "rep.mid"
        midi.create_midi(str(out), ["C4:1 C4:1"])
        msgs = [m for m in mido.MidiFile(out).tracks[1] if m.type.startswith("note")]
        assert [m.type for m in msgs] == ["note_on", "note_off", "note_on", "note_off"]

    def test_deterministic_bytes(self, tmp_path):
        a, b = tmp_path / "a.mid", tmp_path / "b.mid"
        for p in (a, b):
            midi.create_midi(str(p), ["@Am:2 @F:2 @C:2 @G:2"], tempo_bpm=92, title="same")
        assert hashlib.sha256(a.read_bytes()).hexdigest() == hashlib.sha256(b.read_bytes()).hexdigest()

    def test_overwrite_guard(self, tmp_path):
        out = tmp_path / "x.mid"
        midi.create_midi(str(out), ["C4"])
        with pytest.raises(FileExistsError):
            midi.create_midi(str(out), ["D4"])
        midi.create_midi(str(out), ["D4"], overwrite=True)
        assert midi.inspect_midi(str(out))["tracks"][1]["pitch_range"] == [62, 62]

    def test_extension_and_tempo_guards(self, tmp_path):
        with pytest.raises(ValueError):
            midi.create_midi(str(tmp_path / "x.wav"), ["C4"])
        with pytest.raises(ValueError):
            midi.create_midi(str(tmp_path / "x.mid"), ["C4"], tempo_bpm=5)
        with pytest.raises(ValueError):
            midi.create_midi(str(tmp_path / "x.mid"), ["C4"], time_signature="4/3")

    def test_seed_has_tempo_meter_and_channel_event(self, tmp_path):
        out = tmp_path / "seed.mid"
        midi.write_seed_midi(str(out), 134, "6/8", "seed")
        info = midi.inspect_midi(str(out))
        assert info["tempo_bpm"] == 134.0 and info["time_signature"] == "6/8"
        assert info["note_count"] == 0
        assert any(m.type == "program_change" for m in mido.MidiFile(out).tracks[1])

    def test_drum_track_on_channel_10(self, tmp_path):
        out = tmp_path / "beat.mid"
        info = midi.create_midi(str(out), ["C4:4"], program=4,
                                drums="kick+hat:0.5 hat:0.5:60 snare+hat:0.5 ohat:0.5 r:1 crash:1")
        mf = mido.MidiFile(out)
        drum_track = mf.tracks[-1]
        notes = [m for m in drum_track if m.type == "note_on"]
        assert {m.channel for m in notes} == {9}
        assert [m.note for m in notes] == [36, 42, 42, 38, 42, 46, 49]
        assert not any(m.type == "program_change" for m in drum_track)  # no kit requested
        assert info["tracks"][-1]["name"] == "Drums" and info["tracks"][-1]["channels"] == [9]
        assert info["tracks"][1]["channels"] == [0]

    def test_drums_only_and_errors(self, tmp_path):
        info = midi.create_midi(str(tmp_path / "d.mid"), [], drums="kick:1 36:1 snare")
        assert info["note_count"] == 3
        with pytest.raises(ValueError, match="Unknown drum"):
            midi.create_midi(str(tmp_path / "e.mid"), [], drums="kick:1 cymbalz:1")
        with pytest.raises(ValueError, match="at least one"):
            midi.create_midi(str(tmp_path / "f.mid"), [])

    def test_track_programs_and_drum_kit(self, tmp_path):
        out = tmp_path / "hh.mid"
        midi.create_midi(str(out), ["C4", "C2", "G5"], program=0, track_programs=[4, 38],
                         drums="kick:1", drum_kit="808")
        progs = [[(m.channel, m.program) for m in t if m.type == "program_change"]
                 for t in mido.MidiFile(out).tracks[1:]]
        assert progs == [[(0, 4)], [(1, 38)], [(2, 0)], [(9, 25)]]
        assert midi.drum_kit_program("Power") == 16 and midi.drum_kit_program("40") == 40
        with pytest.raises(ValueError):
            midi.drum_kit_program("lofi")

    def test_layered_drum_tracks(self, tmp_path):
        out = tmp_path / "layer.mid"
        info = midi.create_midi(str(out), [], drums=["kick:1 r:1", "r:1 snare+hat:1"],
                                drum_kit=["808", "power"], drum_names=["808", "Kit"])
        tracks = mido.MidiFile(out).tracks[1:]
        progs = [[m.program for m in t if m.type == "program_change"] for t in tracks]
        assert progs == [[25], [16]]
        assert [t["name"] for t in info["tracks"][1:]] == ["808", "Kit"]
        assert all(t["channels"] == [9] for t in info["tracks"][1:])

    def test_inspect_rejects_non_midi(self, tmp_path):
        bad = tmp_path / "x.mid"
        bad.write_bytes(b"RIFF0000WAVE")
        with pytest.raises(ValueError):
            midi.inspect_midi(str(bad))


# ── bridge ─────────────────────────────────────────────────────────────


def _proc(rc=0, out="", err=""):
    return subprocess.CompletedProcess(["osascript", "-"], rc, out, err)


class TestBridge:
    def test_script_goes_to_stdin(self):
        with mock.patch("subprocess.run", return_value=_proc(out="hello\n")) as run:
            assert bridge.run_applescript('return "hello"') == "hello"
        args, kwargs = run.call_args
        assert args[0][-1] == "-" and kwargs["input"] == 'return "hello"'

    @pytest.mark.parametrize("err", [
        "execution error: System Events got an error: osascript is not allowed assistive access. (-1719)",
        "execution error: System Events got an error: osascript is not allowed to send keystrokes. (1002)",
        "execution error: The operation couldn't be completed. (-25211)",
    ])
    def test_accessibility_errors(self, err):
        with mock.patch("subprocess.run", return_value=_proc(1, err=err)):
            with pytest.raises(PermissionError, match="Accessibility"):
                bridge.run_applescript("x")

    def test_automation_error(self):
        err = "execution error: Not authorized to send Apple events to Logic Pro. (-1743)"
        with mock.patch("subprocess.run", return_value=_proc(1, err=err)):
            with pytest.raises(PermissionError, match="Automation"):
                bridge.run_applescript("x")

    @pytest.mark.parametrize("code,exc", [
        (-1712, TimeoutError), (-1728, bridge.MenuItemNotFoundError), (-2753, bridge.AppleScriptError)])
    def test_other_errors(self, code, exc):
        with mock.patch("subprocess.run", return_value=_proc(1, err=f"execution error: boom ({code})")):
            with pytest.raises(exc):
                bridge.run_applescript("x")

    def test_subprocess_timeout(self):
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("osascript", 1)):
            with pytest.raises(TimeoutError):
                bridge.run_applescript("x", timeout=1)

    def test_as_quote(self):
        assert bridge.as_quote('a "b" \\c') == '"a \\"b\\" \\\\c"'

    def test_send_shortcut_script(self):
        with mock.patch.object(bridge, "run_applescript") as run:
            bridge.send_shortcut(1, ["cmd", "Shift", "command"], repeat=3)
        script = run.call_args[0][0]
        assert "key code 1 using {command down, shift down}" in script
        assert "repeat 3 times" in script and "activate" in script

    @pytest.mark.parametrize("kwargs", [{"key_code": 200}, {"key_code": 1, "modifiers": ["hyper"]},
                                        {"key_code": 1, "repeat": 0}])
    def test_send_shortcut_validation(self, kwargs):
        with mock.patch.object(bridge, "run_applescript"):
            with pytest.raises(ValueError):
                bridge.send_shortcut(**kwargs)

    def test_trigger_menu_script(self):
        with mock.patch.object(bridge, "require_no_alert"), \
                mock.patch.object(bridge, "run_applescript") as run:
            bridge.trigger_menu("File", "Bounce", "Project or Section…")
        script = run.call_args[0][0]
        assert ('click menu item "Project or Section…" of menu 1 of menu item "Bounce" '
                'of menu 1 of menu bar item "File" of menu bar 1') in script
        assert bridge.LOGIC_BUNDLE_ID in script
        assert "if not (enabled of" in script and "number 9001" in script
        # never open the menu itself (AX menu tracking + dismissal crashed Logic)
        assert "click menu bar item" not in script and "key code 53" not in script

    def test_answer_alert_script(self):
        with mock.patch.object(bridge, "run_applescript", return_value="No") as run:
            assert bridge.answer_alert(["No"], timeout=2) == "No"
        assert 'click button "No" of w' in run.call_args[0][0]
        with mock.patch.object(bridge, "run_applescript", return_value=""):
            assert bridge.answer_alert(["No"], timeout=1) is None

    def test_parse_track_headers(self):
        raw = ("VIEW\t237\t180\t325\t300\n"
               "Track 1 “Studio Grand”\t237\t187\t325\t65\t297\n"
               "Track 2 “Audio 1”, input monitoring, muted\t237\t252\t325\t65\t297\n"
               "Track 3 “Off, “screen””\t237\t900\t325\t65\t297\n"
               "garbage line\n")
        t = bridge.parse_track_headers(raw)
        assert [x["name"] for x in t] == ["Studio Grand", "Audio 1", "Off, “screen”"]
        assert t[1]["flags"] == ["input monitoring", "muted"]
        assert t[0]["frame"] == [237, 187, 325, 65] and t[0]["visible"] is True
        assert t[2]["visible"] is False

    def test_launch_closes_settings_and_ok_notices(self):
        script_out = iter([
            "Settings\tmissing value|missing value|missing value\tSettings\n",
            "\tOK\tThe audio device was changed.\n",
            "", "", "", "", "", "",
        ])
        calls = []

        def fake(script, timeout=30):
            calls.append(script)
            if "is running" in script:
                return "false"
            if 'subrole of w is "AXDialog" then\n        set AppleScript' in script:
                return next(script_out)
            if "UserNotificationCenter" in script:
                return ""
            return "1"
        with mock.patch.object(bridge, "run_applescript", side_effect=fake), \
                mock.patch.object(bridge, "dismiss_alert") as ok, mock.patch("time.sleep"):
            res = bridge.launch_logic(timeout=60)
        assert res["launched"] is True
        assert [h["action"] for h in res["handled"]] == ["closed Settings window", "clicked OK"]
        ok.assert_called_once_with("OK")
        assert any("AXCloseButton" in c for c in calls)

    def test_running_logic_after_a_crash_is_cleaned_up(self):
        calls = []

        def fake(script, timeout=30):
            calls.append(script)
            if "is running" in script:
                return "true"
            if "UserNotificationCenter" in script:
                return "Logic Pro quit unexpectedly."
            if "name of every window" in script:
                return "Choose a Project"
            return ""
        with mock.patch.object(bridge, "run_applescript", side_effect=fake), \
                mock.patch.object(bridge, "is_logic_running", return_value=True):
            res = bridge.launch_logic(timeout=60)
        assert res["launched"] is False
        assert [h["action"] for h in res["handled"]] == ["clicked Ignore on the crash notice",
                                                         "closed project chooser"]
        assert any("AXCloseButton" in c and "Choose a Project" in c for c in calls)

    def test_launch_refuses_real_questions(self):
        def fake(script, timeout=30):
            if "is running" in script:
                return "false"
            if 'subrole of w is "AXDialog" then\n        set AppleScript' in script:
                return "\tDon\u2019t Save|Cancel|Save\tSave changes?\n"
            return ""
        with mock.patch.object(bridge, "run_applescript", side_effect=fake), \
                mock.patch.object(bridge, "dismiss_alert") as ok, mock.patch("time.sleep"):
            with pytest.raises(bridge.LogicAlertError, match="needs a decision"):
                bridge.launch_logic(timeout=60)
        ok.assert_not_called()

    def test_settings_window_is_not_an_alert(self):
        raw = ("missing value|missing value|missing value\tSettings\n"
               "No|Import Tempo|Cancel\tImport tempo information from the MIDI file?\n")
        with mock.patch.object(bridge, "run_applescript", return_value=raw):
            assert bridge.pending_alert() == "Import tempo information from the MIDI file?"
        with mock.patch.object(bridge, "run_applescript",
                               return_value="missing value|missing value|missing value\tSettings\n"):
            assert bridge.pending_alert() is None

    def test_plugin_window_is_closed_not_reported(self):
        # Shelf Life song (2026-12-11): a plug-in window the surface opened ("View: Bitcrusher
        # Dusty Fingers", an AXDialog) was left open and blocked `audio bounce` as an alert
        calls = []
        def osa(script, **kw):
            calls.append(script)
            return "Dusty Fingers\n" if "View:" in script else ""
        with mock.patch.object(bridge, "run_applescript", side_effect=osa):
            bridge.require_no_alert()
        assert 'is "View:"' in calls[0] and 'description is "close"' in calls[0]
        assert len(calls) == 2                       # then the alert check, which finds none

    def test_benign_alert_is_dismissed(self):
        texts = iter(["No input source selected!", None])
        with mock.patch.object(bridge, "pending_alert", side_effect=lambda: next(texts)), \
                mock.patch.object(bridge, "close_plugin_windows", return_value=[]), \
                mock.patch.object(bridge, "dismiss_alert") as dismiss, mock.patch("time.sleep"):
            bridge.require_no_alert()
        dismiss.assert_called_once_with("OK")

    def test_unknown_alert_raises(self):
        with mock.patch.object(bridge, "pending_alert", return_value="Save changes?"), \
                mock.patch.object(bridge, "close_plugin_windows", return_value=[]), \
                mock.patch.object(bridge, "dismiss_alert") as dismiss:
            with pytest.raises(bridge.LogicAlertError, match="Save changes"):
                bridge.require_no_alert()
        dismiss.assert_not_called()

    def test_click_scrolls_offscreen_track_into_view(self):
        """Concrete Proof 2026-12-10: track 33's header was half under the Tracks area's bottom
        edge; the click selected track 32 and the vibraphone loaded there instead."""
        view = [914, 187, 325, 371]
        below = {"index": 48, "name": "V", "frame": [914, 707, 325, 65], "name_x": 974,
                 "visible": False, "view": view}
        shown = {**below, "frame": [914, 450, 325, 65], "visible": True}
        reads = iter([[below], [shown]])
        with mock.patch.object(bridge, "logic_track_headers", side_effect=lambda: next(reads)), \
                mock.patch.object(bridge, "post_scroll") as scroll, \
                mock.patch.object(bridge, "post_click") as click, \
                mock.patch.object(bridge, "require_no_alert"), \
                mock.patch.object(bridge, "activate_logic"), mock.patch("time.sleep"):
            bridge.click_track_header(below)
        # 707 + 65 - (187 + 371 - 20) = 234 px down
        assert scroll.call_args.args[2] == 234
        assert click.call_args.args == (914 + 12, 450 + 32)

    def test_reveal_gives_up(self):
        h = {"index": 9, "name": "x", "frame": [0, 900, 10, 65], "visible": False,
             "view": [0, 0, 10, 300]}
        with mock.patch.object(bridge, "logic_track_headers", return_value=[h]), \
                mock.patch.object(bridge, "post_scroll"), mock.patch.object(bridge, "activate_logic"), \
                mock.patch("time.sleep"):
            with pytest.raises(RuntimeError, match="scrolled into view"):
                bridge.reveal_track_header(9, attempts=3)

    def test_track_header_by_logic_number(self):
        heads = [{"index": 1, "name": "a"}, {"index": 26, "name": "b"}]
        assert bridge.track_header(heads, 26)["name"] == "b"
        with pytest.raises(LookupError, match=r"\[1, 26\]"):
            bridge.track_header(heads, 2)

    def test_header_half_under_bottom_edge_is_not_visible(self):
        raw = ("VIEW\t914\t187\t325\t371\n"
               "Track 21 “Dusty Fingers”\t914\t512\t325\t65\t974\n"
               "Track 46 “Audio 1”\t914\t450\t325\t65\t974\n")
        t = bridge.parse_track_headers(raw)
        assert t[0]["visible"] is False      # 512 + 65 > 558 - 20
        assert t[1]["visible"] is True and t[1]["view"] == [914, 187, 325, 371]

    def test_click_targets_track_number_column(self):
        """Not the icon area: on a Track Stack header the disclosure triangle sits there (measured
        on 12.4: header x 914, triangle 941-963, the old point 954), and a click on it opens the
        stack (24 pad lanes, every AX walk ~23 s) without selecting it. x+12 selects any track."""
        with mock.patch.object(bridge, "require_no_alert"), mock.patch.object(bridge, "activate_logic"), \
                mock.patch.object(bridge, "post_click") as click, mock.patch("time.sleep"):
            bridge.click_track_header({"index": 3, "frame": [914, 317, 325, 65], "name_x": 974,
                                       "visible": True})
        x, y = click.call_args.args
        assert x < 941 and (x, y) == (926, 349)

    def test_disabled_menu_code(self):
        err = "execution error: Menu item is disabled: Track > New Audio Track (9001)"
        with mock.patch("subprocess.run", return_value=_proc(1, err=err)):
            with pytest.raises(bridge.MenuItemDisabledError, match="disabled"):
                bridge.run_applescript("x")

    def test_find_new_files_preference_order(self, tmp_path):
        import time as _t
        start = _t.time()
        for name in ("mix.mp3", "mix.wav", "other.wav", "mix.txt"):
            (tmp_path / name).write_bytes(b"x")
        found = bridge.find_new_files(str(tmp_path), "mix", ["wav", "mp3"], start)
        assert [p.rsplit("/", 1)[1] for p in found] == ["mix.wav", "mix.mp3"]

    def test_trigger_menu_not_found_lists_items(self):
        calls = [bridge.MenuItemNotFoundError("Can't get menu item (-1728)"),
                 "New Tracks…\nNew Audio Track"]

        def fake(script, timeout=30):
            result = calls.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        with mock.patch.object(bridge, "require_no_alert"), \
                mock.patch.object(bridge, "run_applescript", side_effect=fake):
            with pytest.raises(bridge.MenuItemNotFoundError, match="New Audio Track"):
                bridge.trigger_menu("Track", "New Drummer Track")

    def test_check_environment_flags(self):
        def fake(script, timeout=30):
            if "is running" in script:
                return "true"
            if "count documents" in script:
                return "1"
            raise PermissionError("Accessibility denied")
        with mock.patch.object(bridge, "run_applescript", side_effect=fake), \
                mock.patch.object(bridge, "find_logic", return_value="/Applications/Logic Pro.app"), \
                mock.patch.object(bridge, "logic_version", return_value="11.2.2"), \
                mock.patch("platform.system", return_value="Darwin"), \
                mock.patch("shutil.which", return_value="/usr/bin/osascript"):
            env = bridge.check_environment()
        assert env["automation_ok"] is True and env["accessibility_ok"] is False
        assert env["ready_project_ops"] is True and env["ready_gui_ops"] is False

    def test_find_logic_missing(self, monkeypatch):
        monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_APP", "/nonexistent/Logic.app")
        with pytest.raises(RuntimeError, match="App Store"):
            bridge.find_logic()


# ── transport / tracks ─────────────────────────────────────────────────


class TestScreenLock:
    @staticmethod
    def _ioreg(locked, uid=None):
        user = {"kCGSSessionUserIDKey": os.getuid() if uid is None else uid,
                "kCGSSessionOnConsoleKey": True}
        if locked is not None:
            user["CGSSessionScreenIsLocked"] = locked
        out = plistlib.dumps({"IOConsoleUsers": [user]})
        return subprocess.CompletedProcess(["ioreg"], 0, out, b"")

    @pytest.mark.parametrize("locked,expected", [(True, True), (False, False), (None, False)])
    def test_screen_locked_reads_console_user(self, locked, expected):
        with mock.patch.object(bridge.subprocess, "run", return_value=self._ioreg(locked)):
            assert bridge.screen_locked() is expected

    def test_screen_locked_unknown_for_other_user(self):
        with mock.patch.object(bridge.subprocess, "run",
                               return_value=self._ioreg(True, uid=os.getuid() + 1)):
            assert bridge.screen_locked() is None

    def test_screen_locked_unknown_when_ioreg_fails(self):
        with mock.patch.object(bridge.subprocess, "run", side_effect=OSError("no ioreg")):
            assert bridge.screen_locked() is None

    def test_ax_denial_while_locked_becomes_screen_locked_error(self):
        failed = subprocess.CompletedProcess(
            ["osascript"], 1, "", "execution error: Can’t get window 1. Invalid index. (-1719)")
        with mock.patch.object(bridge.shutil, "which", return_value="/usr/bin/osascript"), \
                mock.patch.object(bridge.subprocess, "run", return_value=failed), \
                mock.patch.object(bridge, "screen_locked", return_value=True):
            with pytest.raises(bridge.ScreenLockedError, match="screen is locked"):
                bridge.run_applescript("x")
        with mock.patch.object(bridge.shutil, "which", return_value="/usr/bin/osascript"), \
                mock.patch.object(bridge.subprocess, "run", return_value=failed), \
                mock.patch.object(bridge, "screen_locked", return_value=False), \
                mock.patch.object(bridge, "logic_ax_busy", return_value=False), \
                mock.patch.object(bridge, "accessibility_trusted", return_value=False):
            with pytest.raises(PermissionError):
                bridge.run_applescript("x")

    def test_missing_element_while_trusted_is_not_a_permission_error(self):
        """Song build 2026-12-10: the bounce dialog's range group was not laid out yet (-1719
        "Invalid index"); the harness told the user to grant Accessibility it already had."""
        failed = subprocess.CompletedProcess(["osascript"], 1, "", (
            "183:187: execution error: System Events got an error: Can’t get group 3 of window "
            "\"Bounce “x”\" of process 1. Invalid index. (-1719)"))
        with mock.patch.object(bridge.shutil, "which", return_value="/usr/bin/osascript"), \
                mock.patch.object(bridge.subprocess, "run", return_value=failed), \
                mock.patch.object(bridge, "screen_locked", return_value=False), \
                mock.patch.object(bridge, "logic_ax_busy", return_value=False), \
                mock.patch.object(bridge, "accessibility_trusted", return_value=True):
            with pytest.raises(bridge.UIElementNotFoundError, match="group 3") as exc:
                bridge.run_applescript("x")
        assert not isinstance(exc.value, PermissionError)
        denied = subprocess.CompletedProcess(["osascript"], 1, "", (
            "execution error: System Events got an error: osascript is not allowed assistive "
            "access. (-1719)"))
        with mock.patch.object(bridge.shutil, "which", return_value="/usr/bin/osascript"), \
                mock.patch.object(bridge.subprocess, "run", return_value=denied), \
                mock.patch.object(bridge, "screen_locked", return_value=False), \
                mock.patch.object(bridge, "logic_ax_busy", return_value=False), \
                mock.patch.object(bridge, "accessibility_trusted", return_value=True):
            with pytest.raises(PermissionError):
                bridge.run_applescript("x")


class TestTransport:
    def test_state_changes(self, session):
        with mock.patch.object(bridge, "send_shortcut") as key:
            assert transport.play(session)["transport"] == "playing"
            assert transport.toggle(session)["transport"] == "stopped"
            assert transport.record(session)["transport"] == "recording"
            assert transport.stop(session)["transport"] == "stopped"
        assert [c.args[0] for c in key.call_args_list] == [76, 49, 15, 82]

    @pytest.mark.parametrize("raw,norm", [("9", "9 1 1 1"), ("9.3", "9 3 1 1"), ("2 2 2 2", "2 2 2 2")])
    def test_normalize_position(self, raw, norm):
        assert transport.normalize_position(raw) == norm

    @pytest.mark.parametrize("bad", ["0", "a", "1 1 1 1 1", "-2"])
    def test_bad_position(self, bad):
        with pytest.raises(ValueError):
            transport.normalize_position(bad)

    def test_goto_key_sequence_and_readback(self, session):
        live = iter([{"position": "17 1 1 1", "smpte": "00:00:32:00.00"},
                     {"position": "1 1 1 1", "smpte": "00:00:00:00.00"}])
        with mock.patch.object(bridge, "send_shortcut") as key, \
                mock.patch.object(bridge, "send_keystroke") as typed, \
                mock.patch.object(transport, "read_position", side_effect=lambda: next(live)):
            r = transport.goto(session, "17")
            assert r["source"] == "logic" and "warnings" not in r
            transport.goto(session, "1")
        assert [c.args[0] for c in key.call_args_list] == [44, 36, 36]
        typed.assert_called_once_with("17 1 1 1")
        assert session.state["position"] == "1 1 1 1"

    def test_goto_reports_clamping(self, session):
        with mock.patch.object(bridge, "send_shortcut"), mock.patch.object(bridge, "send_keystroke"), \
                mock.patch.object(transport, "read_position",
                                  return_value={"position": "3 1 1 1", "smpte": "x"}):
            r = transport.goto(session, "5")
        assert r["position"] == "3 1 1 1" and "clamped" in r["warnings"][0]

    def test_read_position_waits_for_previous_window(self):
        states = iter(["true", "true", "false"])
        raw = "00:00:03:22.66\n\t2\t3\t1\t1\n00:00:00:00.00\n\t1\t1\t1\t1\n"

        def fake(script, timeout=30):
            return next(states) if "return exists window" in script else raw
        with mock.patch.object(bridge, "run_applescript", side_effect=fake), mock.patch("time.sleep"):
            assert transport.read_position()["position"] == "2 3 1 1"

    def test_parse_position_fields(self):
        vals = ["00:00:03:22.66", "\t2\t3\t1\t1", "00:00:00:00.00", "\t1\t1\t1\t1"]
        assert transport.parse_position_fields(vals) == {"position": "2 3 1 1",
                                                          "smpte": "00:00:03:22.66"}
        with pytest.raises(RuntimeError):
            transport.parse_position_fields(["nothing"])

    def test_permission_error_leaves_state(self, session):
        with mock.patch.object(bridge, "send_shortcut", side_effect=PermissionError("denied")):
            with pytest.raises(PermissionError):
                transport.play(session)
        assert session.state["transport"] == "stopped" and session.undo_stack == []


def _hdr(names):
    return [{"index": i + 1, "name": n, "flags": [], "frame": [0, 100 + 65 * i, 300, 65],
             "name_x": 60, "visible": True} for i, n in enumerate(names)]


def _regions_after(track_name, region_name, index=2, start_bar=1, end_bar=2):
    """logic_regions() fake: nothing before the import, one new region after it."""
    lane = {"index": index, "name": track_name, "regions": [
        {"name": region_name, "kind": "audio", "start": f"{start_bar} bars", "end": f"{end_bar} bars",
         "start_bar": start_bar, "end_bar": end_bar, "length": None, "selected": True}]}
    calls = iter([[]])
    return lambda: next(calls, [lane])


class TestTracks:
    @pytest.fixture
    def logic(self):
        """Fake Logic: New Audio Track inserts below the selection; rename edits selection."""
        state = {"tracks": ["Piano", "Bass"], "selected": None}

        def headers():
            return _hdr(state["tracks"])

        def click(track):
            state["selected"] = track["index"]

        def menu(bar, item, sub=None):
            if item == "New Audio Track":
                pos = state["selected"] or len(state["tracks"])
                state["tracks"].insert(pos, f"Audio {len(state['tracks'])}")
                state["selected"] = pos + 1
            elif item == "Rename Track":
                state["renaming"] = state["selected"]

        def typed(text):
            state["tracks"][state["renaming"] - 1] = text

        with mock.patch.object(project, "_require_document", return_value={"index": 1}), \
                mock.patch.object(bridge, "logic_track_headers", side_effect=headers), \
                mock.patch.object(bridge, "click_track_header", side_effect=click), \
                mock.patch.object(bridge, "trigger_menu", side_effect=menu) as trig, \
                mock.patch.object(bridge, "send_keystroke", side_effect=typed), \
                mock.patch.object(bridge, "send_shortcut"), \
                mock.patch.object(bridge, "menu_item_enabled",
                                  side_effect=lambda *a: state["selected"] is not None), \
                mock.patch("time.sleep"):
            state["trigger"] = trig
            yield state

    def test_add_selects_creates_and_renames(self, session, logic):
        res = tracks.add_track(session, "audio", name="Keys")
        assert logic["tracks"] == ["Piano", "Bass", "Keys"]  # last track selected first
        assert res["added"] == [{"id": 1, "kind": "audio", "name": "Keys", "logic_index": 3}]
        assert res["warnings"] == []
        assert [c.args[1] for c in logic["trigger"].call_args_list] == ["New Audio Track", "Rename Track"]
        assert session.state["dirty"] is True and session.state["selected_track"] == "Keys"

    def test_add_many_named(self, session, logic):
        tracks.add_track(session, "audio", name="Vox", count=2)
        assert logic["tracks"] == ["Piano", "Bass", "Vox 1", "Vox 2"]

    def test_rename_mismatch_is_reported(self, session, logic):
        with mock.patch.object(bridge, "send_keystroke"):  # rename silently ignored by Logic
            res = tracks.add_track(session, "audio", name="Keys")
        assert res["warnings"] and "not 'Keys'" in res["warnings"][0]

    def test_no_tracks_is_loud(self, session, logic):
        logic["tracks"].clear()
        with pytest.raises(bridge.MenuItemDisabledError, match="New Tracks"):
            tracks.add_track(session, "audio")
        assert session.state["tracks"] == []

    def test_bad_kind(self, session):
        with pytest.raises(ValueError):
            tracks.add_track(session, "drummer")

    def test_select_clicks_header(self, session, logic):
        res = tracks.select_track(session, 2)
        assert logic["selected"] == 2 and res["selected_track"] == "Bass"
        with pytest.raises(LookupError, match="does not exist"):
            tracks.select_track(session, 7)

    def test_list_reports_live_tracks(self, session, logic):
        with mock.patch.object(bridge, "is_logic_running", return_value=True):
            res = tracks.list_tracks(session)
        assert [t["name"] for t in res["live_tracks"]] == ["Piano", "Bass"]


# ── project ────────────────────────────────────────────────────────────


def _fake_bundle(root, name="Song", bpm=97.0, tracks_n=3):
    bundle = root / f"{name}.logicx"
    (bundle / "Alternatives" / "000").mkdir(parents=True)
    (bundle / "Alternatives" / "4294967295").mkdir(parents=True)  # undo stub, no metadata
    (bundle / "Resources").mkdir()
    with open(bundle / "Alternatives" / "000" / "MetaData.plist", "wb") as f:
        plistlib.dump({"BeatsPerMinute": bpm, "SongSignatureNumerator": 7,
                       "SongSignatureDenominator": 8, "SampleRate": 48000, "SongKey": "D",
                       "SongGenderKey": "minor", "NumberOfTracks": tracks_n,
                       "AudioFiles": ["a.wav"]}, f)
    with open(bundle / "Resources" / "ProjectInformation.plist", "wb") as f:
        plistlib.dump({"LastSavedFrom": "Logic Pro 11.2.2 (6387)"}, f)
    return bundle


class TestProject:
    def test_remove_empty_shell_only_when_no_files(self, tmp_path):
        shell = tmp_path / "Untitled 7.logicx"
        (shell / "Alternatives" / "4294967295" / "Undo Data.nosync").mkdir(parents=True)
        assert project.remove_empty_shell(str(shell)) is True and not shell.exists()
        real = tmp_path / "Song.logicx"
        (real / "Alternatives" / "000").mkdir(parents=True)
        (real / "Alternatives" / "000" / "ProjectData").write_bytes(b"x")
        assert project.remove_empty_shell(str(real)) is False and real.exists()
        assert project.remove_empty_shell(str(tmp_path / "missing.logicx")) is False
        assert project.remove_empty_shell(None) is False

    def test_read_metadata(self, tmp_path):
        meta = project.read_project_metadata(_fake_bundle(tmp_path))
        assert meta["tempo_bpm"] == 97.0 and meta["time_signature"] == "7/8"
        assert meta["key"] == "D minor" and meta["num_tracks"] == 3
        assert meta["sample_rate"] == 48000 and meta["alternative"] == "000"
        assert meta["last_saved_from"].startswith("Logic Pro")

    def test_missing_metadata(self, tmp_path):
        (tmp_path / "Empty.logicx" / "Alternatives" / "4294967295").mkdir(parents=True)
        with pytest.raises(FileNotFoundError):
            project.read_project_metadata(tmp_path / "Empty.logicx")

    def test_list_documents_parsing(self):
        out = "Song.logicx\t/tmp/Song.logicx\tfalse\nUntitled 2\t\ttrue\n"
        with mock.patch.object(bridge, "is_logic_running", return_value=True), \
                mock.patch.object(bridge, "run_applescript", return_value=out):
            docs = project.list_documents()
        assert docs == [
            {"index": 1, "name": "Song.logicx", "path": "/tmp/Song.logicx", "modified": False},
            {"index": 2, "name": "Untitled 2", "path": None, "modified": True},
        ]

    def test_list_documents_never_launches(self):
        with mock.patch.object(bridge, "is_logic_running", return_value=False), \
                mock.patch.object(bridge, "run_applescript") as run:
            assert project.list_documents() == []
        run.assert_not_called()

    def test_find_document_realpath(self, tmp_path):
        bundle = _fake_bundle(tmp_path)
        docs = [{"index": 1, "name": "x", "path": str(bundle), "modified": False}]
        with mock.patch.object(project, "list_documents", return_value=docs):
            assert project.find_document(str(bundle) + "/../Song.logicx")["index"] == 1
            assert project.find_document(str(tmp_path / "Other.logicx")) is None

    def test_close_open_documents_refuses_unsaved(self):
        docs = [{"index": 1, "name": "Song", "path": "/x/Song.logicx", "modified": True}]
        with mock.patch.object(project, "list_documents", return_value=docs), \
                mock.patch.object(project, "_close_document") as close:
            with pytest.raises(RuntimeError, match="unsaved changes"):
                project._close_open_documents()
        close.assert_not_called()

    def test_close_open_documents_closes_saved(self):
        docs = [{"index": 1, "name": "A", "path": "/a", "modified": False},
                {"index": 2, "name": "B", "path": "/b", "modified": False}]
        with mock.patch.object(project, "list_documents", return_value=docs), \
                mock.patch.object(project, "_close_document") as close:
            assert project._close_open_documents() == ["B", "A"]
        assert [c.args[0]["index"] for c in close.call_args_list] == [2, 1]

    def test_new_refuses_existing(self, tmp_path, session):
        _fake_bundle(tmp_path)
        with pytest.raises(FileExistsError):
            project.new_project(session, str(tmp_path / "Song"))


# ── audio ──────────────────────────────────────────────────────────────


class TestAudio:
    def test_sniff_wav(self, tmp_path):
        p = tmp_path / "a.wav"
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(b"\x00\x00" * 10)
        assert audio.sniff_audio(str(p)) == "wav"

    @pytest.mark.parametrize("width", [2, 3])
    def test_analyze_wav_levels(self, tmp_path, width):
        import math as _m
        p = tmp_path / f"tone{width}.wav"
        amp = 0.5  # -6.02 dBFS peak, sine RMS = peak - 3.01 dB
        full = 2 ** (8 * width - 1)
        frames = bytearray()
        for i in range(4410):
            v = int(amp * (full - 1) * _m.sin(2 * _m.pi * 441 * i / 44100))
            frames += v.to_bytes(width, "little", signed=True)
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(width)
            w.setframerate(44100)
            w.writeframes(bytes(frames))
        a = audio.analyze_wav(str(p))
        assert a["bit_depth"] == width * 8 and a["duration_seconds"] == 0.1
        assert a["peak_dbfs"] == pytest.approx(-6.02, abs=0.05)
        assert a["rms_dbfs"] == pytest.approx(-9.03, abs=0.05)
        assert a["silent"] is False

    def test_analyze_silence(self, tmp_path):
        p = tmp_path / "silence.wav"
        with wave.open(str(p), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(b"\x00" * 4 * 480)
        assert audio.analyze_wav(str(p))["silent"] is True

    @pytest.mark.parametrize("head,fmt", [
        (b"FORM\x00\x00\x00\x10AIFF", "aiff"), (b"FORM\x00\x00\x00\x10AIFC", "aifc"),
        (b"caff\x00\x01\x00\x00", "caf"), (b"ID3\x04", "mp3"), (b"hello world!", None)])
    def test_sniff_headers(self, tmp_path, head, fmt):
        p = tmp_path / "x.bin"
        p.write_bytes(head + b"\x00" * 8)
        assert audio.sniff_audio(str(p)) == fmt

    def test_import_rejects_non_audio(self, tmp_path, session):
        p = tmp_path / "x.wav"
        p.write_bytes(b"not audio at all")
        with pytest.raises(ValueError):
            audio.import_audio(session, str(p))

    def test_import_creates_audio_track_when_needed(self, tmp_path, session):
        src = tmp_path / "a.wav"
        with wave.open(str(src), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(b"\x00\x00" * 10)
        panel_results = iter([bridge.LogicAlertError("alert: 'No input source selected!'"), "Open File"])

        def panel(*a, **k):
            r = next(panel_results)
            if isinstance(r, Exception):
                raise r
            return r
        with mock.patch.object(project, "_require_document", return_value={"index": 1}), \
                mock.patch.object(tracks, "add_track",
                                  return_value={"added": [{"name": "Audio 1"}]}) as add, \
                mock.patch.object(bridge, "activate_logic"), \
                mock.patch.object(bridge, "send_keystroke") as key, \
                mock.patch.object(bridge, "wait_for_panel", side_effect=panel), \
                mock.patch.object(bridge, "dismiss_alert") as dismiss, \
                mock.patch.object(bridge, "fill_file_panel") as fill, \
                mock.patch.object(bridge, "require_no_alert"), mock.patch("time.sleep"), \
                mock.patch.object(bridge, "logic_track_headers", return_value=_hdr(["Piano"])), \
                mock.patch.object(bridge, "logic_regions", side_effect=_regions_after("Audio 1", "a")), \
                mock.patch.object(bridge, "click_track_header") as click:
            res = audio.import_audio(session, str(src))
        click.assert_called_once()
        assert key.call_count == 2      # X1 C5: by the key command, no unchecked menu press
        dismiss.assert_called_once_with("OK")
        add.assert_called_once_with(session, "audio")
        fill.assert_called_once_with(os.path.realpath(src), button="Open")
        assert res["created_audio_track"] == {"name": "Audio 1"}
        assert res["region"]["name"] == "a" and res["track"] == 2 and res["track_name"] == "Audio 1"

    def test_import_retries_when_press_is_silent(self, tmp_path, session):
        src = tmp_path / "b.wav"
        with wave.open(str(src), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(b"\x00\x00" * 10)
        # key command silent (instrument track) -> new audio track -> panel
        results = iter([RuntimeError("No file panel"), "Open File"])

        def panel(*a, **k):
            r = next(results)
            if isinstance(r, Exception):
                raise r
            return r
        with mock.patch.object(project, "_require_document", return_value={"index": 1}), \
                mock.patch.object(tracks, "add_track", return_value={"added": [{"name": "Audio 1"}]}) as add, \
                mock.patch.object(bridge, "trigger_menu"), \
                mock.patch.object(bridge, "wait_for_panel", side_effect=panel), \
                mock.patch.object(bridge, "dismiss_alert") as dismiss, \
                mock.patch.object(bridge, "fill_file_panel"), \
                mock.patch.object(bridge, "require_no_alert"), mock.patch("time.sleep"), \
                mock.patch.object(bridge, "logic_track_headers", return_value=_hdr(["Synth"])), \
                mock.patch.object(bridge, "logic_regions", side_effect=_regions_after("Audio 1", "b")), \
                mock.patch.object(bridge, "click_track_header"), \
                mock.patch.object(bridge, "activate_logic"), \
                mock.patch.object(bridge, "send_keystroke") as key:
            audio.import_audio(session, str(src))
        add.assert_called_once()
        dismiss.assert_not_called()
        assert key.call_count == 2 and key.call_args.args == ("i", ("command", "shift"))

    def test_import_uses_the_key_command_only(self):
        """Logic 12.4: the AX press of Import > Audio File… opens nothing; ⇧⌘I does (X1 C5:
        the unchecked press is gone)."""
        results = iter(["Open File"])

        def panel(*a, **k):
            r = next(results)
            if isinstance(r, Exception):
                raise r
            return r
        with mock.patch.object(bridge, "trigger_menu") as menu, \
                mock.patch.object(bridge, "wait_for_panel", side_effect=panel), \
                mock.patch.object(bridge, "activate_logic"), \
                mock.patch.object(bridge, "send_keystroke") as key:
            assert audio._open_audio_import_panel() == "Open File"
        menu.assert_not_called()
        key.assert_called_once_with("i", ("command", "shift"))

    def test_fill_file_panel_never_types_without_panel(self):
        with mock.patch.object(bridge, "run_applescript", return_value="") as run, \
                mock.patch.object(bridge, "pending_alert", return_value=None), \
                mock.patch("time.sleep"), \
                mock.patch("time.monotonic", side_effect=[0, 0, 100]):
            with pytest.raises(RuntimeError, match="nothing was typed"):
                bridge.fill_file_panel("/tmp/x.wav", button="Open")
        assert not any("keystroke" in c.args[0] for c in run.call_args_list)

    def test_song_range_from_region_readback(self):
        lanes = [{"index": 1, "regions": [{"end": "53 bars"}]},
                 {"index": 46, "regions": [{"end": "2 bars 4 beats 3 divisions 227 ticks"},
                                           {"end": "57 bars"}]},
                 {"index": 47, "regions": []}]
        with mock.patch.object(bridge, "logic_regions", return_value=lanes):
            assert audio.song_range() == (1, 57)     # Logic's range stops at the project end
        with mock.patch.object(bridge, "logic_regions", return_value=[{"index": 1, "regions": []}]):
            assert audio.song_range() is None

    def test_default_bounce_range_is_the_whole_song(self, tmp_path, session):
        """Concrete Proof 2026-12-10: Logic's proposal followed a selected 2-bar loop (5 s)."""
        with mock.patch.object(project, "_require_document", return_value={"index": 1}), \
                mock.patch.object(bridge, "menu_item_enabled", return_value=True), \
                mock.patch.object(audio, "song_range", return_value=(1, 58)), \
                mock.patch.object(bridge, "metronome_click", return_value=None), \
                mock.patch.object(bridge, "require_no_alert"), \
                mock.patch.object(audio, "_bounce_with_dialog",
                                  return_value={"warnings": []}) as dialog:
            res = audio.bounce(session, str(tmp_path / "a.wav"))
            assert dialog.call_args.args[2]["start_bar"] == 1 and dialog.call_args.args[2]["end_bar"] == 58
            assert res["range_source"] == "song"
            res = audio.bounce(session, str(tmp_path / "b.wav"), logic_range=True)
            assert dialog.call_args.args[2]["end_bar"] is None and res["range_source"] == "logic"
            res = audio.bounce(session, str(tmp_path / "c.wav"), end_bar=9)
            assert dialog.call_args.args[2]["end_bar"] == 9 and res["range_source"] == "requested"

    def test_bounce_dialog_read_waits_for_layout(self):
        calls = iter([bridge.UIElementNotFoundError("group 3"), {"range": {}}])

        def read(_w):
            v = next(calls)
            if isinstance(v, Exception):
                raise v
            return v
        with mock.patch.object(audio, "read_bounce_dialog", side_effect=read), mock.patch("time.sleep"):
            assert audio._read_bounce_dialog_ready("Bounce “x”") == {"range": {}}

    def test_bounce_refuses_existing_stem(self, tmp_path, session):
        (tmp_path / "mix.aif").write_bytes(b"FORM")
        with pytest.raises(FileExistsError):
            audio.bounce(session, str(tmp_path / "mix.wav"))


# ── 1.6 deterministic bounces (fakes only) ─────────────────────────────

BAR1_RAW = 1.649267441664e14      # probe: Start "1 1 1 1"
BAR3_RAW = 1.979120929997e14      # probe: End "3 1 1 1" (4/4)


def _dialog_raw(mp3="1", file_type="WAVE", bits="24-bit", rate="44.1 kHz", normalize="Off",
                add_to_project="0", start=("1", BAR1_RAW), end=("3", BAR3_RAW)):
    """What _READ_BOUNCE_DIALOG returns for Logic 11.2.2 (shape taken from the AX probe)."""
    rows = [("Uncompressed", "1"), ("MP3", mp3), ("M4A: AAC", "0"), ("Burn to CD / DVD", "0")]
    lines = [f"dest\t{n}\t{v}" for n, v in rows]
    lines += [f"pcm\tFormat:\tInterleaved", f"pcm\tFile Type:\t{file_type}", "pcm\tDithering:\tNone",
              f"pcm\tSample Rate:\t{rate}", f"pcm\tBit Depth:\t{bits}"]
    lines += ["check\tSurround Bounce\t0", f"check\tAdd to Project\t{add_to_project}",
              "check\tAdd to Music\t0"]
    lines += ["popup\tmissing value\tAutomatic", f"popup\tNormalize:\t{normalize}"]
    lines += ["check\tBounce 2nd Cycle Pass\t0", "check\tInclude Audio Tail\t0",
              "check\tInclude Tempo Information\t1"]
    lines += [f"range\tstart\t{start[1]:.12E}\t{start[0]}\t1\t1\t1",
              f"range\tend\t{end[1]:.12E}\t{end[0]}\t1\t1\t1"]
    return "\n".join(lines)


def _wanted(**kw):
    base = {"file_type": "wav", "bit_depth": 24, "sample_rate": None, "normalize": "off",
            "mp3": False, "start_bar": None, "end_bar": None}
    return {**base, **kw}


def _float_wav(path, rate=48000, channels=2, frames=100):
    body = struct.pack("<" + "f" * (frames * channels), *([0.25] * frames * channels))
    fmt = struct.pack("<HHIIHH", 3, channels, rate, rate * channels * 4, channels * 4, 32)
    data = (b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(body)) + b"WAVE"
            + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(body)) + body)
    path.write_bytes(data)


def _ext80(value: float) -> bytes:
    import math
    m, e = math.frexp(value)  # value = m * 2**e, 0.5 <= m < 1
    return struct.pack(">HQ", e - 1 + 16383, int(m * 2 ** 64))


class TestBounceDialog:
    def test_parse_probe_shape(self):
        d = audio.parse_bounce_dialog(_dialog_raw())
        assert [x["name"] for x in d["destinations"]] == ["Uncompressed", "MP3", "M4A: AAC", "Burn to CD / DVD"]
        assert d["destinations"][1] == {"name": "MP3", "row": 2, "on": True}
        assert d["pcm"]["File Type"] == "WAVE" and d["popups"] == {"Mode": "Automatic", "Normalize": "Off"}
        assert d["range"]["end"]["position"] == [3, 1, 1, 1]
        s = audio.summarize_bounce_settings(d)
        assert s["destinations"] == ["Uncompressed", "MP3"]
        assert (s["file_type"], s["bit_depth"], s["sample_rate"], s["normalize"]) == ("wav", 24, 44100, "off")
        assert s["range"] == {"start": "1 1 1 1", "end": "3 1 1 1"} and s["add_to_project"] is False

    def test_default_request_only_unticks_mp3(self):
        # The incident: the dialog's leftover state wrote WAV + MP3.
        steps = audio.plan_bounce_changes(audio.parse_bounce_dialog(_dialog_raw()), _wanted())
        assert steps == [("dest", 2, False, "MP3")]

    def test_matching_dialog_needs_no_steps(self):
        d = audio.parse_bounce_dialog(_dialog_raw(mp3="0"))
        assert audio.plan_bounce_changes(d, _wanted()) == []
        assert audio.check_bounce_settings(d, _wanted()) == []

    def test_labels_for_every_setting(self):
        d = audio.parse_bounce_dialog(_dialog_raw(mp3="0", normalize="On", add_to_project="1"))
        steps = audio.plan_bounce_changes(d, _wanted(file_type="aiff", bit_depth=32, sample_rate=48000,
                                                     normalize="overload-only", mp3=True))
        assert steps == [("dest", 2, True, "MP3"), ("pcm", "File Type", "AIFF"),
                         ("pcm", "Bit Depth", "32-bit float"), ("pcm", "Sample Rate", "48 kHz"),
                         ("popup", "Normalize", "Overload Protection Only"),
                         ("check", "Add to Project", False)]

    @pytest.mark.parametrize("rate,label", [(11025, "11.025 kHz"), (22050, "22.05 kHz"),
                                            (44100, "44.1 kHz"), (48000, "48 kHz"), (176400, "176.4 kHz")])
    def test_sample_rate_labels(self, rate, label):
        assert audio.sample_rate_label(rate) == label

    def test_range_raw_matches_probe_encoding(self):
        d = audio.parse_bounce_dialog(_dialog_raw(mp3="0"))
        # set value of slider 1 of group 3 to 1.8141941858304E+14 -> End "2 1 1 1" (real Logic)
        assert audio.range_raw(d["range"], 2) == pytest.approx(1.8141941858304e14, abs=2 ** 32 / 2)
        assert audio.range_raw(d["range"], 1) == pytest.approx(BAR1_RAW, abs=2 ** 32 / 2)

    def test_range_raw_learns_three_four(self):
        tpb = 2880 * 2 ** 32
        rng = {"start": {"raw": BAR1_RAW, "position": [1, 1, 1, 1]},
               "end": {"raw": BAR1_RAW + 4 * tpb, "position": [5, 1, 1, 1]}}
        assert audio.range_raw(rng, 3) == pytest.approx(BAR1_RAW + 2 * tpb, abs=2 ** 32)

    def test_range_without_whole_bars_falls_back_to_four_four(self):
        rng = {"start": {"raw": 1.0, "position": [1, 2, 1, 1]}, "end": {"raw": 2.0, "position": []}}
        assert audio.range_raw(rng, 2) == float(11 * 3840 * 2 ** 32)

    def test_range_order_extends_end_first(self):
        d = audio.parse_bounce_dialog(_dialog_raw(mp3="0"))
        steps = audio.plan_bounce_changes(d, _wanted(start_bar=5, end_bar=9))
        assert [(s[0], s[1], s[3]) for s in steps] == [("range", "end", 9), ("range", "start", 5)]
        steps = audio.plan_bounce_changes(d, _wanted(end_bar=2))
        assert [(s[1], s[3]) for s in steps] == [("end", 2)]

    def test_range_end_must_follow_start(self):
        d = audio.parse_bounce_dialog(_dialog_raw(mp3="0"))
        with pytest.raises(ValueError, match="after its start"):
            audio.plan_bounce_changes(d, _wanted(start_bar=3))  # current end is bar 3

    def test_check_reports_every_mismatch(self):
        d = audio.parse_bounce_dialog(_dialog_raw(bits="16-bit", normalize="On", add_to_project="1"))
        problems = audio.check_bounce_settings(d, _wanted(end_bar=2))
        text = " ".join(problems)
        for word in ("destinations", "bit_depth", "normalize", "add_to_project", "range end"):
            assert word in text

    def test_missing_destination_row_refused(self):
        raw = _dialog_raw().replace("dest\tUncompressed\t1", "dest\tPCM\t1")
        with pytest.raises(RuntimeError, match="destinations"):
            audio.plan_bounce_changes(audio.parse_bounce_dialog(raw), _wanted())

    @pytest.mark.parametrize("out,kw,want", [
        ("mix.wav", {}, "wav"), ("mix", {}, "wav"), ("mix.aif", {}, "aiff"), ("mix.aiff", {}, "aiff"),
        ("mix.caf", {}, "caf"), ("mix", {"file_type": "caf"}, "caf")])
    def test_request_file_type(self, tmp_path, out, kw, want):
        args = dict(file_type=None, bit_depth=24, sample_rate=None, normalize="off", mp3=False,
                    start_bar=None, end_bar=None)
        args.update(kw)
        _, stem, wanted = audio._bounce_request(str(tmp_path / out), **args)
        assert wanted["file_type"] == want and stem == "mix"

    @pytest.mark.parametrize("out,kw,match", [
        ("mix.mp3", {}, "--mp3"), ("mix.flac", {}, "Unsupported"), ("mix.wav", {"file_type": "aiff"}, "does not match"),
        ("mix.wav", {"bit_depth": 20}, "Bit depth"), ("mix.wav", {"sample_rate": 44000}, "Sample rate"),
        ("mix.wav", {"normalize": "loud"}, "Normalize"), ("mix.wav", {"start_bar": 4, "end_bar": 4}, "after")])
    def test_request_validation(self, tmp_path, out, kw, match):
        args = dict(file_type=None, bit_depth=24, sample_rate=None, normalize="off", mp3=False,
                    start_bar=None, end_bar=None)
        args.update(kw)
        with pytest.raises(ValueError, match=match):
            audio._bounce_request(str(tmp_path / out), **args)

    def test_apply_steps_use_ax_not_keystrokes(self):
        with mock.patch.object(bridge, "choose_popup_item") as choose, \
                mock.patch.object(bridge, "set_checkbox") as check, \
                mock.patch.object(bridge, "run_applescript") as run, mock.patch("time.sleep"):
            audio._apply_bounce_step("Bounce “x”", ("pcm", "Bit Depth", "16-bit"))
            audio._apply_bounce_step("Bounce “x”", ("popup", "Normalize", "Off"))
            audio._apply_bounce_step("Bounce “x”", ("dest", 2, False, "MP3"))
            audio._apply_bounce_step("Bounce “x”", ("range", "end", 1.8141941858304e14, 2))
        assert choose.call_args_list[0].args == (
            'pop up button "Bit Depth:" of group 1 of window "Bounce “x”"', "16-bit")
        assert choose.call_args_list[1].args[0] == 'pop up button "Normalize:" of window "Bounce “x”"'
        assert check.call_args.args == ('checkbox 1 of UI element 1 of row 2 of table 1 of scroll area 1 '
                                        'of window "Bounce “x”"', False)
        scripts = " ".join(c.args[0] for c in run.call_args_list)
        assert '"Uncompressed"' in scripts  # PCM row re-selected before a PCM pop-up
        assert "set value of slider 1 of group 3" in scripts and "1.81419418583040E+14" in scripts
        assert "keystroke" not in scripts and "key code" not in scripts


class TestRangeSlider:
    """12.4's range sliders move one bar per AX set: set until the readback arrives."""

    def _fake(self, start_bar, clamp=None):
        tpb = 3840 * audio._TICK
        bar1 = audio._BAR1_RAW_4_4
        state = {"raw": bar1 + (start_bar - 1) * tpb, "sets": 0}

        def run(script, *a, **k):
            if "set value of" in script:
                state["sets"] += 1
                target = float(script.split(" to ")[-1].split("\n")[0])
                step = tpb if target > state["raw"] else -tpb
                nxt = state["raw"] + step if abs(target - state["raw"]) >= tpb / 2 else state["raw"]
                if clamp is None or bar1 + (clamp - 1) * tpb >= nxt:
                    state["raw"] = nxt
                return ""
            return repr(state["raw"])
        return state, run, bar1, tpb

    def test_steps_from_bar_13_to_bar_1(self, monkeypatch):
        state, run, bar1, tpb = self._fake(13)
        monkeypatch.setattr(audio.bridge, "run_applescript", run)
        monkeypatch.setattr(audio.time, "sleep", lambda s: None)
        audio._set_range_slider("slider 1 of group 2 of w", bar1)
        assert state["raw"] == bar1 and state["sets"] == 12

    def test_stops_when_slider_is_clamped(self, monkeypatch):
        state, run, bar1, tpb = self._fake(21, clamp=22)
        monkeypatch.setattr(audio.bridge, "run_applescript", run)
        monkeypatch.setattr(audio.time, "sleep", lambda s: None)
        audio._set_range_slider("slider 1 of group 3 of w", bar1 + 25 * tpb)
        assert state["raw"] == bar1 + 21 * tpb and state["sets"] == 2


class TestLateBounceDialog:
    """A bounce dialog that opens after the wait must be cancelled, never left modal (hazard 15)."""

    def test_late_dialog_is_cancelled_then_error(self, monkeypatch):
        clock = iter(range(0, 10_000))
        monkeypatch.setattr(audio.time, "monotonic", lambda: float(next(clock)))
        monkeypatch.setattr(audio.time, "sleep", lambda s: None)
        monkeypatch.setattr(audio.bridge, "pending_alert", lambda: None)
        seen = iter([""] * 6 + ["Bounce “x”"])
        monkeypatch.setattr(audio.bridge, "run_applescript", lambda *a, **k: next(seen))
        cancelled = []
        monkeypatch.setattr(audio, "_cancel_bounce_dialog", lambda name: cancelled.append(name))
        with pytest.raises(RuntimeError, match="it was cancelled"):
            audio._wait_bounce_dialog(timeout=5)
        assert cancelled == ["Bounce “x”"]


class TestBounceFlow:
    def _wav(self, path, rate=44100, width=3):
        with wave.open(str(path), "wb") as w:
            w.setnchannels(2), w.setsampwidth(width), w.setframerate(rate)
            w.writeframes(b"\x00\x00\x10" * 2 * 1000)
        return str(path)

    def _patches(self, tmp_path, reads, rendered, click=(True, False)):
        return [mock.patch.object(project, "_require_document", return_value={"index": 1}),
                mock.patch.object(bridge, "metronome_click", return_value=click),
                mock.patch.object(bridge, "require_no_alert"),
                mock.patch.object(bridge, "trigger_menu"),
                mock.patch.object(bridge, "menu_item_enabled", return_value=True),
                mock.patch.object(audio, "_wait_bounce_dialog", return_value="Bounce “x”"),
                mock.patch.object(audio, "read_bounce_dialog", side_effect=reads),
                mock.patch.object(audio, "_apply_bounce_step"),
                mock.patch.object(audio, "_cancel_bounce_dialog"),
                mock.patch.object(bridge, "press_panel_button"),
                mock.patch.object(bridge, "fill_file_panel"),
                mock.patch.object(bridge, "wait_for_new_file", side_effect=rendered),
                mock.patch.object(audio, "song_range", return_value=None),
                mock.patch("time.sleep")]

    def _run(self, session, tmp_path, reads, rendered, **kw):
        import contextlib
        with contextlib.ExitStack() as stack:
            mocks = {p.attribute: stack.enter_context(p)
                     for p in self._patches(tmp_path, reads, rendered)}
            res = audio.bounce(session, str(tmp_path / "out" / "mix.wav"), **kw)
        return res, mocks

    def test_default_bounce_unticks_mp3_and_reports_settings(self, tmp_path, session):
        wav = self._wav(tmp_path / "mix.wav")
        before = audio.parse_bounce_dialog(_dialog_raw())
        after = audio.parse_bounce_dialog(_dialog_raw(mp3="0"))
        res, m = self._run(session, tmp_path, [before, after], [wav])
        m["_apply_bounce_step"].assert_called_once_with("Bounce “x”", ("dest", 2, False, "MP3"))
        m["press_panel_button"].assert_called_once_with("Bounce “x”", "OK")
        m["fill_file_panel"].assert_called_once_with(str(tmp_path / "out"), filename="mix", button="Bounce")
        m["_cancel_bounce_dialog"].assert_not_called()
        assert res["settings"]["destinations"] == ["Uncompressed"] and res["settings"]["normalize"] == "off"
        assert res["settings_changed"] == ["destination MP3 off"]
        assert res["header"] == {"channels": 2, "sample_rate": 44100, "bit_depth": 24, "sample_type": "int"}
        assert res["outputs"] == [wav] and res["warnings"] == []
        # Logic prints the click into bounces: off for the render, then restored
        assert [c.args for c in m["metronome_click"].call_args_list] == [(False,), (True,)]
        assert res["metronome"] == {"was_on": True, "off_during_bounce": True}

    def test_metronome_restored_when_bounce_fails(self, tmp_path, session):
        import contextlib
        before = audio.parse_bounce_dialog(_dialog_raw())
        with contextlib.ExitStack() as stack:
            mocks = {p.attribute: stack.enter_context(p)
                     for p in self._patches(tmp_path, [before, before], [])}
            with pytest.raises(RuntimeError):
                audio.bounce(session, str(tmp_path / "mix.wav"))
        assert [c.args for c in mocks["metronome_click"].call_args_list] == [(False,), (True,)]

    def test_metronome_already_off_is_left_alone(self, tmp_path, session):
        import contextlib
        wav = self._wav(tmp_path / "mix.wav")
        d = audio.parse_bounce_dialog(_dialog_raw(mp3="0"))
        with contextlib.ExitStack() as stack:
            mocks = {p.attribute: stack.enter_context(p)
                     for p in self._patches(tmp_path, [d], [wav], click=(False, False))}
            res = audio.bounce(session, str(tmp_path / "out" / "mix.wav"))
        assert [c.args for c in mocks["metronome_click"].call_args_list] == [(False,)]
        assert res["metronome"] == {"was_on": False, "off_during_bounce": True}

    def test_metronome_button_missing_warns(self, tmp_path, session):
        import contextlib
        wav = self._wav(tmp_path / "mix.wav")
        d = audio.parse_bounce_dialog(_dialog_raw(mp3="0"))
        with contextlib.ExitStack() as stack:
            [stack.enter_context(p) for p in self._patches(tmp_path, [d], [wav], click=None)]
            res = audio.bounce(session, str(tmp_path / "out" / "mix.wav"))
        assert res["metronome"]["was_on"] is None and any("Metronome" in w for w in res["warnings"])

    def test_metronome_that_stays_on_refuses(self, tmp_path, session):
        import contextlib
        with contextlib.ExitStack() as stack:
            mocks = {p.attribute: stack.enter_context(p)
                     for p in self._patches(tmp_path, [], [], click=(True, True))}
            with pytest.raises(RuntimeError, match="did not switch off"):
                audio.bounce(session, str(tmp_path / "mix.wav"))
        mocks["trigger_menu"].assert_not_called()

    def test_readback_mismatch_never_reaches_save_panel(self, tmp_path, session):
        import contextlib
        before = audio.parse_bounce_dialog(_dialog_raw())
        patches = self._patches(tmp_path, [before, before], [])
        with contextlib.ExitStack() as stack:
            mocks = {p.attribute: stack.enter_context(p) for p in patches}
            with pytest.raises(RuntimeError):
                audio.bounce(session, str(tmp_path / "mix.wav"))
        mocks["_cancel_bounce_dialog"].assert_called_once_with("Bounce “x”")
        mocks["fill_file_panel"].assert_not_called()
        mocks["press_panel_button"].assert_not_called()

    def test_rendered_header_mismatch_warns(self, tmp_path, session):
        wav = self._wav(tmp_path / "mix.wav", rate=44100, width=2)
        before = audio.parse_bounce_dialog(_dialog_raw(mp3="0", rate="48 kHz"))
        after = audio.parse_bounce_dialog(_dialog_raw(mp3="0", rate="48 kHz", bits="16-bit"))
        res, _ = self._run(session, tmp_path, [before, after], [wav], bit_depth=16, sample_rate=48000)
        assert any("44100 Hz, not 48000 Hz" in w for w in res["warnings"])

    def test_mp3_waits_for_both_files(self, tmp_path, session):
        wav = self._wav(tmp_path / "mix.wav")
        mp3 = tmp_path / "mix.mp3"
        mp3.write_bytes(b"ID3" + b"\0" * 100)
        d = audio.parse_bounce_dialog(_dialog_raw())
        res, _ = self._run(session, tmp_path, [d], [wav, str(mp3)], mp3=True)
        assert res["outputs"] == [wav, str(mp3)] and res["settings_changed"] == []
        assert not any("also wrote" in w for w in res["warnings"])

    def test_check_rendered(self):
        info = {"format": "aiff", "header": {"channels": 2, "sample_rate": 44100, "bit_depth": 32,
                                             "sample_type": "int"}}
        problems = audio._check_rendered(info, _wanted(file_type="wav", bit_depth=32))
        assert any("not wav" in p for p in problems) and any("32-bit float" in p for p in problems)


class TestAudioHeader:
    def test_int_wav(self, tmp_path):
        p = tmp_path / "a.wav"
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(22050), w.writeframes(b"\0\0" * 10)
        assert audio.audio_header(str(p)) == {"channels": 1, "sample_rate": 22050, "bit_depth": 16,
                                              "sample_type": "int"}

    def test_float_wav(self, tmp_path):
        p = tmp_path / "f.wav"
        _float_wav(p)
        assert audio.audio_header(str(p))["sample_type"] == "float"
        info = audio.describe_audio(str(p))
        assert info["header"]["bit_depth"] == 32 and info["analysis"] is None

    def test_aiff(self, tmp_path):
        p = tmp_path / "a.aif"
        comm = struct.pack(">hIh", 2, 0, 24) + _ext80(48000.0)
        body = b"AIFF" + b"COMM" + struct.pack(">I", len(comm)) + comm
        p.write_bytes(b"FORM" + struct.pack(">I", len(body)) + body)
        assert audio.audio_header(str(p)) == {"channels": 2, "sample_rate": 48000, "bit_depth": 24,
                                              "sample_type": "int"}

    def test_caf_float(self, tmp_path):
        p = tmp_path / "a.caf"
        desc = struct.pack(">d4sIIIII", 96000.0, b"lpcm", 1 | 2, 8, 1, 2, 32)
        p.write_bytes(b"caff" + struct.pack(">HH", 1, 0) + b"desc" + struct.pack(">q", len(desc)) + desc)
        assert audio.audio_header(str(p)) == {"channels": 2, "sample_rate": 96000, "bit_depth": 32,
                                              "sample_type": "float"}

    def test_compressed_caf_and_mp3_have_no_header(self, tmp_path):
        p = tmp_path / "a.caf"
        desc = struct.pack(">d4sIIIII", 44100.0, b"aac ", 0, 0, 1024, 2, 0)
        p.write_bytes(b"caff" + struct.pack(">HH", 1, 0) + b"desc" + struct.pack(">q", len(desc)) + desc)
        assert audio.audio_header(str(p)) is None
        m = tmp_path / "a.mp3"
        m.write_bytes(b"ID3" + b"\0" * 20)
        assert audio.audio_header(str(m)) is None


class TestDialogControls:
    def test_choose_popup_presses_button_and_item(self):
        with mock.patch.object(bridge, "run_applescript", return_value="=16-bit") as run:
            assert bridge.choose_popup_item('pop up button "Bit Depth:" of group 1 of window "B"', "16-bit") == "16-bit"
        script = run.call_args.args[0]
        assert 'perform action "AXPress" of p' in script and 'click menu item "16-bit" of m' in script
        assert "exists menu 1 of p" in script  # waits for the menu to open and to close
        assert "menu bar" not in script and "key code" not in script

    @pytest.mark.parametrize("out,match", [("!missing|8-bit|16-bit", r"not offered.*'8-bit', '16-bit'"),
                                           ("!disabled|None|UV22HR", "disabled"),
                                           ("!nomenu", "did not open"), ("=24-bit", "reads '24-bit'")])
    def test_choose_popup_errors(self, out, match):
        with mock.patch.object(bridge, "run_applescript", return_value=out):
            with pytest.raises(bridge.PopupItemError, match=match):
                bridge.choose_popup_item("pop up button 1 of window \"B\"", "16-bit")

    @pytest.mark.parametrize("out,on,want", [("1\t1", None, (True, True)), ("1\t0", False, (True, False)),
                                             ("none", False, None)])
    def test_metronome_click(self, out, on, want):
        with mock.patch.object(bridge, "run_applescript", return_value=out) as run:
            assert bridge.metronome_click(on) == want
        script = run.call_args.args[0]
        assert '"Metronome Click"' in script and '"Control Bar"' in script
        assert ('perform action "AXPress"' in script) == (on is not None)
        assert "keystroke" not in script and "key code" not in script  # no K shortcut

    def test_set_checkbox(self):
        with mock.patch.object(bridge, "run_applescript", return_value="0") as run:
            assert bridge.set_checkbox('checkbox "Add to Project" of window "B"', False) is False
        assert "is not 0" in run.call_args.args[0] and 'perform action "AXPress"' in run.call_args.args[0]


# ── CLI ────────────────────────────────────────────────────────────────


@pytest.fixture
def run_cli(tmp_path):
    runner = CliRunner()
    sess = str(tmp_path / "cli_session.json")

    def _run(*args):
        return runner.invoke(logic_pro_cli.cli, ["--session-file", sess, *args], obj={})
    return _run


class TestCLI:
    def test_help(self, run_cli):
        res = run_cli("--help")
        assert res.exit_code == 0
        for group in ("doctor", "project", "transport", "track", "midi", "audio", "session"):
            assert group in res.output

    def test_midi_create_and_inspect_json(self, run_cli, tmp_path):
        out = tmp_path / "c.mid"
        res = run_cli("--json", "midi", "create", str(out), "--notes", "C4:1 E4:1", "--tempo", "100")
        data = json.loads(res.output)
        assert res.exit_code == 0 and data["ok"] and data["note_count"] == 2
        res = run_cli("midi", "inspect", str(out), "--json")  # --json after subcommand
        assert json.loads(res.output)["tempo_bpm"] == 100.0

    def test_bounce_options_reach_core(self, run_cli, tmp_path):
        with mock.patch.object(audio, "bounce", return_value={"action": "bounce"}) as b:
            res = run_cli("--json", "audio", "bounce", str(tmp_path / "m.aif"), "--bit-depth", "16",
                          "--sample-rate", "48000", "--normalize", "overload-only", "--mp3",
                          "--start", "2", "--end", "6")
        assert res.exit_code == 0, res.output
        assert b.call_args.kwargs == {"file_type": None, "bit_depth": 16, "sample_rate": 48000,
                                      "normalize": "overload-only", "mp3": True,
                                      "start_bar": 2, "end_bar": 6, "logic_range": False}
        with mock.patch.object(audio, "bounce", return_value={"action": "bounce"}) as b:
            run_cli("audio", "bounce", str(tmp_path / "m.wav"))
        assert b.call_args.kwargs["normalize"] == "off" and b.call_args.kwargs["mp3"] is False
        assert b.call_args.kwargs["bit_depth"] == 24 and b.call_args.kwargs["sample_rate"] is None

    def test_session_undo_redo_via_cli(self, run_cli, tmp_path):
        with mock.patch.object(bridge, "send_shortcut"):
            run_cli("transport", "play")
        assert json.loads(run_cli("--json", "session", "status").output)["transport"] == "playing"
        assert json.loads(run_cli("--json", "session", "undo").output)["undone"] == "transport play"
        assert json.loads(run_cli("--json", "session", "status").output)["transport"] == "stopped"
        run_cli("session", "redo")
        assert json.loads(run_cli("--json", "session", "history").output)["undo"] == ["transport play"]

    def test_permission_error_exit_3(self, run_cli):
        with mock.patch.object(bridge, "send_shortcut",
                               side_effect=PermissionError("Accessibility denied")):
            res = run_cli("--json", "transport", "toggle")
        assert res.exit_code == 3
        data = json.loads(res.output)
        assert data["ok"] is False and data["error_type"] == "PermissionError"

    def test_missing_file_exit_1(self, run_cli, tmp_path):
        res = run_cli("--json", "midi", "inspect", str(tmp_path / "nope.mid"))
        assert res.exit_code == 1
        assert json.loads(res.output)["error_type"] == "FileNotFoundError"

    def test_empty_undo_is_clean_error(self, run_cli):
        res = run_cli("--json", "session", "undo")
        assert res.exit_code == 1 and json.loads(res.output)["error"] == "Nothing to undo"

    def test_doctor_json(self, run_cli):
        env = {"logic_installed": True, "logic_version": "11.2.2", "logic_running": False,
               "automation_ok": None, "accessibility_ok": False, "ready_project_ops": True,
               "ready_gui_ops": False, "hints": []}
        from cli_anything.logic_pro.core import catalog
        with mock.patch.object(bridge, "check_environment", return_value=env), \
                mock.patch.object(catalog, "library_status", return_value={"library_ok": True}):
            res = run_cli("doctor", "--json")
        assert res.exit_code == 0 and json.loads(res.output)["logic_version"] == "11.2.2"

    def test_audio_inspect(self, run_cli, tmp_path):
        p = tmp_path / "x.aif"
        p.write_bytes(b"FORM\x00\x00\x00\x10AIFF" + b"\x00" * 8)
        assert json.loads(run_cli("--json", "audio", "inspect", str(p)).output)["format"] == "aiff"


# ── test tiers ─────────────────────────────────────────────────────────


def _conftest():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_tiers_conftest", os.path.join(os.path.dirname(__file__), "conftest.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_smoke_budget_only_applies_to_smoke_runs():
    c = _conftest()
    assert c.smoke_budget_error("smoke", 299.0) is None
    assert "301 s" in c.smoke_budget_error("smoke", 301.0)
    assert c.smoke_budget_error("smoke and core", 400.0) is not None
    assert c.smoke_budget_error("", 4000.0) is None          # full suite: no budget
    assert c.smoke_budget_error("c4", 4000.0) is None
    assert c.smoke_budget_error("not smoke", 4000.0) is None


def test_every_real_logic_test_is_tiered():
    """Each test in the E2E module carries `gui` or `library` or is a plain subprocess test,
    and every smoke test also carries an area marker."""
    import ast
    path = os.path.join(os.path.dirname(__file__), "test_full_e2e.py")
    tree = ast.parse(open(path, encoding="utf-8").read())

    def marks(node):
        out = set()
        for d in node.decorator_list:
            src = ast.unparse(d)
            if src.startswith("pytest.mark."):
                out.add(src.split(".")[2].split("(")[0])
        return out

    for cls in [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name.startswith("Test")]:
        cls_marks = marks(cls)
        for fn in [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]:
            m = cls_marks | marks(fn)
            if cls.name != "TestCLISubprocess":
                assert m & {"gui", "library"}, f"{cls.name}.{fn.name} has no tier marker"
            if "smoke" in m:
                assert "slow" not in m, f"{cls.name}.{fn.name} is smoke and slow"


def test_every_melodic_track_names_its_program():
    """No melodic track is left to Logic's per-channel default patch (LOGIC.md hazard 13)."""
    from cli_anything.logic_pro.core import midi
    n = [midi.Note(0, 1, 60, 100)]
    mf = midi.build_midi([n, n, n], track_programs=[None, 38, None], drums=[n])
    progs = [[m.program for m in t if m.type == "program_change"] for t in mf.tracks[1:]]
    assert progs == [[0], [38], [0], []]  # drums keep Logic's default kit unless --drum-kit


class TestLogicBusy:
    """Logic 12.4 can block its main thread for minutes (LOGIC.md hazard 13)."""

    def _ax(self, out, code=0):
        return mock.patch.object(bridge.subprocess, "run", return_value=subprocess.CompletedProcess(
            ["osascript"], code, stdout=out, stderr=""))

    def test_busy_only_when_finder_answers_and_logic_does_not(self):
        with self._ax("1,0\n"):
            assert bridge.logic_ax_busy() is True
        with self._ax("1,1\n"):
            assert bridge.logic_ax_busy() is False
        with self._ax("0,0\n"):      # Accessibility itself is broken: not "busy"
            assert bridge.logic_ax_busy() is False
        with self._ax("", code=1):
            assert bridge.logic_ax_busy() is False

    def test_menu_bar_error_while_busy_raises_busy_not_permission(self):
        err = subprocess.CompletedProcess(["osascript"], 1, stdout="", stderr=(
            "273:277: execution error: System Events got an error: Can’t get menu bar 1 of "
            "process 1. Invalid index. (-1719)"))
        with mock.patch.object(bridge.subprocess, "run", return_value=err), \
                mock.patch.object(bridge, "screen_locked", return_value=False), \
                mock.patch.object(bridge, "logic_ax_busy", return_value=True):
            with pytest.raises(bridge.LogicBusyError, match="hazard 13"):
                bridge.run_applescript("x")
        with mock.patch.object(bridge.subprocess, "run", return_value=err), \
                mock.patch.object(bridge, "screen_locked", return_value=False), \
                mock.patch.object(bridge, "logic_ax_busy", return_value=False), \
                mock.patch.object(bridge, "accessibility_trusted", return_value=False):
            with pytest.raises(PermissionError):
                bridge.run_applescript("x")

    def test_wait_logic_responsive(self):
        states = iter([True, True, False])
        with mock.patch.object(bridge, "logic_ax_busy", side_effect=lambda: next(states)), \
                mock.patch("time.sleep"):
            assert bridge.wait_logic_responsive(timeout=60) >= 0
        with mock.patch.object(bridge, "logic_ax_busy", return_value=True), \
                mock.patch("time.sleep"), \
                mock.patch("time.monotonic", side_effect=[0.0, 0.0, 700.0]):
            with pytest.raises(bridge.LogicBusyError):
                bridge.wait_logic_responsive(timeout=600)


class TestRegionPositions:
    """2.1: Logic's position words -> quarter-note beats."""

    def test_four_four(self):
        from cli_anything.logic_pro.core.project import position_beats
        from cli_anything.logic_pro.utils.macos_bridge import parse_position_words as w
        assert position_beats(w("3 bars"), "4/4") == 8.0
        assert position_beats(w("3 bars 2 beats 3 divisions 161 ticks"), "4/4") == pytest.approx(9.6667, abs=1e-4)
        assert position_beats(w("1 beat 2 divisions 160 ticks"), "4/4", absolute=False) == pytest.approx(1.6667, abs=1e-4)
        assert position_beats(w("4 bars"), "4/4", absolute=False) == 16.0

    def test_compound_meter_beats_are_eighths(self):
        from cli_anything.logic_pro.core.project import position_beats
        from cli_anything.logic_pro.utils.macos_bridge import parse_position_words as w
        assert position_beats(w("2 bars"), "6/8") == 3.0           # one 6/8 bar = 3 quarters
        assert position_beats(w("1 bar 4 beats"), "6/8") == 1.5   # beat 4 of 6/8 = 3 eighths in
        assert position_beats(w("2 beats"), "6/8", absolute=False) == 1.0

    def test_project_regions_adds_beats(self, session):
        from cli_anything.logic_pro.core import project
        lanes = [{"index": 1, "name": "Audio 1", "regions": [
            {"name": "sine", "kind": "audio", "start": "3 bars", "end": "3 bars 2 beats 3 divisions 161 ticks",
             "length": "1 beat 2 divisions 160 ticks", "start_bar": 3, "end_bar": None, "selected": False}]}]
        with mock.patch.object(project, "_require_document", return_value={"index": 1, "path": None}), \
                mock.patch.object(bridge, "logic_regions", return_value=lanes):
            r = project.project_regions(session)
        reg = r["tracks"][0]["regions"][0]
        assert (reg["start_beats"], reg["length_beats"]) == (8.0, 1.6667) and r["regions"] == 1


def test_region_length_comes_from_positions_not_logics_length_text(session):
    """6/8 on 12.4: positions follow the meter, the Length text is in 4/4 units."""
    from cli_anything.logic_pro.core import project
    lanes = [{"index": 1, "name": "Track 1", "regions": [
        {"name": "Track 1", "kind": "midi", "start": "1 bar", "end": "3 bars", "length": "1 bar 2 beats",
         "start_bar": 1, "end_bar": 3, "selected": False}]}]
    with mock.patch.object(project, "_require_document", return_value={"index": 1, "path": "/p.logicx"}), \
            mock.patch.object(project, "metadata_plist", return_value=True), \
            mock.patch.object(project, "read_project_metadata", return_value={"time_signature": "6/8"}), \
            mock.patch.object(bridge, "logic_regions", return_value=lanes):
        reg = project.project_regions(session)["tracks"][0]["regions"][0]
    assert (reg["start_beats"], reg["end_beats"], reg["length_beats"]) == (0.0, 6.0, 6.0)


class TestPlaceMidi:
    """2.2: MIDI at bar N, optionally onto an existing track (cut/paste), confirmed by readback.
    Tracks are Logic's numbers: a Drum Machine Designer kit's 24 pads are numbered too."""

    def _lane(self, i, regions):
        return {"index": i, "name": f"T{i}", "regions": regions}

    def _reg(self, name, bar, selected=False):
        return {"name": name, "kind": "midi", "start": f"{bar} bars", "start_bar": bar, "selected": selected}

    def _heads(self, *numbers):
        return [{"index": n, "name": f"T{n}"} for n in numbers]

    @staticmethod
    def _seq(*values):
        """side_effect returning ``values`` in turn, then the last one again."""
        it, last = iter(values), [None]

        def nxt(*_a, **_k):
            last[0] = next(it, last[0])
            return last[0]
        return nxt

    def _imported(self, number, position):
        return {"tracks_after": position, "new_track": number, "new_track_position": position, "midi": {}}

    def test_onto_existing_track(self, session):
        from cli_anything.logic_pro.core import audio, midi
        before = [self._lane(1, [self._reg("A", 1)]), self._lane(2, [self._reg("B", 1)])]
        after_import = before + [self._lane(3, [self._reg("one", 3, True)])]
        after_cut = before + [self._lane(3, [])]
        after_paste = [before[0], self._lane(2, [self._reg("B", 1), self._reg("one", 3)]), self._lane(3, [])]
        reads = self._seq(before, after_import, after_import, after_cut, after_paste)
        heads = self._seq(self._heads(1, 2), self._heads(1, 2, 3))
        menus = []
        with mock.patch.object(audio, "goto_bar"), \
                mock.patch.object(midi, "import_midi", return_value=self._imported(3, 3)), \
                mock.patch.object(audio, "wait_new_region", return_value=self._reg("one", 3, True)), \
                mock.patch.object(bridge, "logic_regions", side_effect=reads), \
                mock.patch.object(bridge, "trigger_menu", side_effect=lambda *a, **k: menus.append(a)), \
                mock.patch.object(bridge, "logic_track_headers", side_effect=heads), \
                mock.patch.object(bridge, "click_track_header") as click, mock.patch("time.sleep"), \
                mock.patch.object(bridge, "run_applescript", return_value="p.logicx - Tracks"):
            r = midi.place_midi(session, "/x/one.mid", 3, track=2)
        assert menus == [("Edit", "Cut"), ("Edit", "Paste")]
        # the import track first (key focus back to the Tracks area), then the target
        assert [c.args[0]["index"] for c in click.call_args_list] == [3, 2]
        assert r["track"] == 2 and r["region"]["start_bar"] == 3 and r["import_track"] == 3
        assert any("now empty" in w for w in r["warnings"])

    def test_below_a_drum_kit_uses_logic_numbers(self, session):
        """Concrete Proof 2026-12-10: tracks 1-4, a kit, then 46 (positions 1-5). The import's new
        track was number 47 at position 6; the readback looked for lane 6 and gave up."""
        from cli_anything.logic_pro.core import audio, midi
        before = [self._lane(n, []) for n in (1, 2, 3, 4, 46)]
        after_import = before + [self._lane(47, [self._reg("one", 21, True)])]
        after_cut = before + [self._lane(47, [])]
        after_paste = [*before[:3], self._lane(4, [self._reg("one", 21)]), before[4], self._lane(47, [])]
        reads = self._seq(before, after_import, after_import, after_cut, after_paste)
        heads = self._seq(self._heads(1, 2, 3, 4, 46), self._heads(1, 2, 3, 4, 46, 47))
        with mock.patch.object(audio, "goto_bar"), \
                mock.patch.object(midi, "import_midi", return_value=self._imported(47, 6)), \
                mock.patch.object(audio, "wait_new_region", return_value=self._reg("one", 21, True)) as wait, \
                mock.patch.object(bridge, "logic_regions", side_effect=reads), \
                mock.patch.object(bridge, "trigger_menu"), \
                mock.patch.object(bridge, "logic_track_headers", side_effect=heads), \
                mock.patch.object(bridge, "click_track_header") as click, mock.patch("time.sleep"), \
                mock.patch.object(bridge, "run_applescript", return_value="p.logicx - Tracks"):
            r = midi.place_midi(session, "/x/one.mid", 21, track=4)
        assert wait.call_args.args[1] == 47
        assert [c.args[0]["index"] for c in click.call_args_list] == [47, 4]
        assert r["track"] == 4 and r["import_track"] == 47

    def test_import_above_target_renumbers_it(self, session):
        from cli_anything.logic_pro.core import audio, midi
        before = [self._lane(1, []), self._lane(2, [])]
        after = [self._lane(1, []), self._lane(2, [self._reg("one", 5, True)]), self._lane(3, [])]
        after_cut = [self._lane(1, []), self._lane(2, []), self._lane(3, [])]
        after_paste = [self._lane(1, []), self._lane(2, []), self._lane(3, [self._reg("one", 5)])]
        reads = self._seq(before, after, after, after_cut, after_paste)
        heads = self._seq(self._heads(1, 2), self._heads(1, 2, 3))
        with mock.patch.object(audio, "goto_bar"), \
                mock.patch.object(midi, "import_midi", return_value=self._imported(2, 2)), \
                mock.patch.object(audio, "wait_new_region", return_value=self._reg("one", 5, True)), \
                mock.patch.object(bridge, "logic_regions", side_effect=reads), \
                mock.patch.object(bridge, "trigger_menu"), \
                mock.patch.object(bridge, "logic_track_headers", side_effect=heads), \
                mock.patch.object(bridge, "click_track_header") as click, mock.patch("time.sleep"), \
                mock.patch.object(bridge, "run_applescript", return_value="p.logicx - Tracks"):
            r = midi.place_midi(session, "/x/one.mid", 5, track=2)
        assert [c.args[0]["index"] for c in click.call_args_list] == [2, 3]
        assert r["track"] == 3 and any("is now track 3" in w for w in r["warnings"])

    def test_at_bar_only_and_bad_track(self, session):
        from cli_anything.logic_pro.core import audio, midi
        before = [self._lane(1, [])]
        with mock.patch.object(audio, "goto_bar"), \
                mock.patch.object(midi, "import_midi", return_value=self._imported(2, 2)), \
                mock.patch.object(audio, "wait_new_region", return_value=self._reg("one", 5, True)), \
                mock.patch.object(bridge, "logic_regions", return_value=before), \
                mock.patch.object(bridge, "logic_track_headers", return_value=self._heads(1)):
            r = midi.place_midi(session, "/x/one.mid", 5)
            assert r["track"] == 2 and r["warnings"] == []
            with pytest.raises(LookupError, match="Track 4"):
                midi.place_midi(session, "/x/one.mid", 5, track=4)

    def test_overlap_on_target_track_is_refused_before_cutting(self, session):
        """12.4 (drag mode No Overlap) splits the old region and asks 'Notes Crossing Split Point'."""
        from cli_anything.logic_pro.core import audio, midi
        old = {"name": "B", "kind": "midi", "start": "1 bar", "end": "5 bars", "start_bar": 1, "selected": False}
        new = {"name": "one", "kind": "midi", "start": "3 bars", "end": "4 bars", "start_bar": 3, "selected": True}
        before = [self._lane(1, []), self._lane(2, [old])]
        after = before + [self._lane(3, [new])]
        heads = self._seq(self._heads(1, 2), self._heads(1, 2, 3))
        with mock.patch.object(audio, "goto_bar"), \
                mock.patch.object(midi, "import_midi", return_value=self._imported(3, 3)), \
                mock.patch.object(audio, "wait_new_region", return_value=new), \
                mock.patch.object(bridge, "logic_regions", side_effect=self._seq(before, after)), \
                mock.patch.object(bridge, "logic_track_headers", side_effect=heads), \
                mock.patch.object(bridge, "click_track_header"), mock.patch("time.sleep"), \
                mock.patch.object(bridge, "trigger_menu") as menu:
            with pytest.raises(RuntimeError, match="already has 'B'"):
                midi.place_midi(session, "/x/one.mid", 3, track=2)
        menu.assert_not_called()
        # touching at a bar line is not an overlap
        assert midi._overlapping(session, [old], {**new, "start": "5 bars", "end": "6 bars"}) is None

    def test_unselected_region_is_never_cut(self, session):
        from cli_anything.logic_pro.core import audio, midi
        heads = self._seq(self._heads(1), self._heads(1, 2))
        lanes = self._seq([self._lane(1, [])], [self._lane(1, []), self._lane(2, [self._reg("one", 5)])])
        with mock.patch.object(audio, "goto_bar"), \
                mock.patch.object(midi, "import_midi", return_value=self._imported(2, 2)), \
                mock.patch.object(audio, "wait_new_region", return_value=self._reg("one", 5, False)), \
                mock.patch.object(bridge, "logic_regions", side_effect=lanes), \
                mock.patch.object(bridge, "logic_track_headers", side_effect=heads), \
                mock.patch.object(bridge, "click_track_header"), mock.patch("time.sleep"), \
                mock.patch.object(bridge, "trigger_menu") as menu:
            with pytest.raises(RuntimeError, match="not selected"):
                midi.place_midi(session, "/x/one.mid", 5, track=1)
        menu.assert_not_called()


def test_wait_tracks_window_activates_once_and_never_raises():
    """12.4 can list no AX windows for a while after a project opens."""
    answers = iter(["false", "false", "true"])
    with mock.patch.object(bridge, "run_applescript", side_effect=lambda *a, **k: next(answers)), \
            mock.patch.object(bridge, "activate_logic") as act, mock.patch("time.sleep"):
        assert bridge.wait_tracks_window(timeout=30) is True
    act.assert_called_once()
    with mock.patch.object(bridge, "run_applescript", return_value="false"), \
            mock.patch.object(bridge, "activate_logic"), mock.patch("time.sleep"), \
            mock.patch("time.monotonic", side_effect=[0.0, 0.0, 99.0, 99.0]):
        assert bridge.wait_tracks_window(timeout=30) is False
    with mock.patch.object(bridge, "run_applescript", side_effect=PermissionError("no AX")):
        assert bridge.wait_tracks_window() is False


def test_region_help_with_chords_keeps_the_end_position():
    """D3's Analyze Chords makes Logic list the region's chords in its AX help (12.4,
    2026-12-10); the end position then swallowed 56 chords and end_bar was lost."""
    raw = ("LANE\tTrack 2 “Keys”\n"
           "REGION\tKeys\tRegion starts at 1 bar  and ends at 57 bars , b flat major 6 1 bar , "
           "c minor 7 1 bar 4 beats 3 divisions 91 ticks , c minor 7 55 bars 4 beats 4 divisions "
           "202 ticks , MIDI region. Contains MIDI note and controller events. \t56 bars \tfalse\n"
           "REGION\tSax\tRegion starts at 1 bar  and ends at 2 bars 4 beats 3 divisions 227 ticks , "
           "Audio region. An editable object. \t1 bar \ttrue\n"
           "REGION\tKP\tRegion starts at 1 bar  and ends at 9 bars , Session Player region. A "
           "realistic session player performance. \t8 bars \tfalse\n")
    keys, sax, kp = bridge.parse_regions(raw)[0]["regions"]
    assert (keys["kind"], keys["start"], keys["end"], keys["end_bar"]) == ("midi", "1 bar", "57 bars", 57)
    assert (sax["kind"], sax["end"], sax["end_bar"]) == ("audio", "2 bars 4 beats 3 divisions 227 ticks", None)
    assert (kp["kind"], kp["end_bar"]) == ("session_player", 9)


def test_smoke_budget_counts_only_smoke_tests():
    """A `-m "mix or fx or smoke"` run (2026-12-11) failed the 300 s smoke budget on its total
    389 s, most of it the mix and fx E2E tests: only tests marked smoke count."""
    c = _conftest()
    cfg = mock.Mock(spec=[])
    rep = lambda smoke, secs: mock.Mock(keywords={"smoke": 1} if smoke else {"fx": 1}, duration=secs)
    c.add_smoke_time(cfg, rep(False, 200.0))
    c.add_smoke_time(cfg, rep(True, 90.0))
    c.add_smoke_time(cfg, rep(True, 30.0))
    assert cfg._smoke_seconds == 120.0


class TestStaleMenus:
    """LOGIC.md hazard 16, reproduced 2026-12-11: one Escape sent with no document open left
    File > Bounce > Project or Section… and File > Export > All MIDI Tracks reading disabled in
    every later document (an AX press then does nothing) until Logic is relaunched; Bounce's own
    key equivalent (⌘B) still opened the dialog."""

    def test_keys_are_refused_with_no_document_open(self):
        with mock.patch("subprocess.run", return_value=_proc(1, err=(
                "execution error: No Logic document is open (9003)"))):
            with pytest.raises(bridge.NoDocumentError):
                bridge.send_shortcut(53)
            with pytest.raises(bridge.NoDocumentError):
                bridge.send_keystroke("x")
        with mock.patch.object(bridge, "run_applescript") as run:
            bridge.send_shortcut(53)
            bridge.send_keystroke("x")
        for call in run.call_args_list:     # the check runs in the same script, before the key
            script = call.args[0]
            assert script.index("count documents") < script.index("key")

    def test_bounce_uses_the_items_key_equivalent_when_the_menu_is_stale(self):
        with mock.patch.object(bridge, "menu_item_enabled", return_value=False), \
                mock.patch.object(bridge, "menu_key_equivalent", return_value=("B", ["command"])), \
                mock.patch.object(project, "recover_stale_menus") as rec, \
                mock.patch.object(bridge, "trigger_menu") as menu, \
                mock.patch.object(bridge, "send_keystroke") as typed:
            how, open_dialog = audio._bounce_opener("s")
            open_dialog()
        typed.assert_called_once_with("b", ["command"])
        assert "key equivalent" in how and not menu.called and not rec.called

    def test_bounce_without_a_key_equivalent_recovers_before_the_metronome_moves(self, tmp_path, session):
        # a relaunch after the click was switched off would reopen the project with it on
        order = []
        with mock.patch.object(bridge, "menu_item_enabled", return_value=False), \
                mock.patch.object(bridge, "menu_key_equivalent", return_value=None), \
                mock.patch.object(project, "recover_stale_menus",
                                  side_effect=lambda *a: order.append("recover") or "relaunched") as rec, \
                mock.patch.object(project, "_require_document", return_value={"index": 1}), \
                mock.patch.object(audio, "song_range", return_value=None), \
                mock.patch.object(bridge, "require_no_alert"), \
                mock.patch.object(bridge, "metronome_click",
                                  side_effect=lambda on: order.append(f"click {on}") or (True, on)), \
                mock.patch.object(audio, "_bounce_with_dialog", return_value={"warnings": []}) as dialog:
            res = audio.bounce(session, str(tmp_path / "a.wav"))
        rec.assert_called_once_with(session, "File", "Bounce", "Project or Section…")
        assert order[:2] == ["recover", "click False"] and order[-1] == "click True"
        assert "relaunched" in res["menu"] and callable(dialog.call_args.kwargs["open_dialog"])

    def _recover(self, docs, stale=True, fail_times=1):
        calls = {"menu": 0, "relaunch": 0}

        def menu(*a, **k):
            calls["menu"] += 1
            if calls["menu"] <= fail_times:
                raise bridge.MenuItemDisabledError("Menu item is disabled")

        def relaunch(session, path):
            calls["relaunch"] += 1
            return {"reopened": {"name": "a.logicx", "path": path}}
        with mock.patch.object(bridge, "trigger_menu", side_effect=menu), \
                mock.patch.object(project, "list_documents", return_value=docs), \
                mock.patch.object(bridge, "menu_item_enabled", return_value=not stale), \
                mock.patch.object(project, "relaunch_logic", side_effect=relaunch):
            try:
                return project.trigger_menu_recovering("s", "File", "Export", "All MIDI Tracks as MIDI File…"), calls
            except Exception as exc:  # noqa: BLE001
                return exc, calls

    def test_a_stale_menu_relaunches_logic_reopens_and_retries_once(self):
        doc = {"index": 1, "name": "a.logicx", "path": "/x/a.logicx", "modified": False}
        how, calls = self._recover([doc])
        assert calls == {"menu": 2, "relaunch": 1} and "relaunched" in how

    def test_unsaved_changes_are_never_thrown_away(self):
        doc = {"index": 1, "name": "a.logicx", "path": "/x/a.logicx", "modified": True}
        exc, calls = self._recover([doc])
        assert isinstance(exc, bridge.StaleMenusError) and "unsaved" in str(exc)
        assert calls["relaunch"] == 0

    def test_a_really_disabled_item_is_reported_as_before(self):
        doc = {"index": 1, "name": "a.logicx", "path": "/x/a.logicx", "modified": False}
        exc, calls = self._recover([doc], stale=False)
        assert isinstance(exc, bridge.MenuItemDisabledError) and calls["relaunch"] == 0
        exc, calls = self._recover([doc], fail_times=2)      # still disabled after the relaunch
        assert isinstance(exc, bridge.MenuItemDisabledError) and calls["relaunch"] == 1
