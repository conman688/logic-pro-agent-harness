"""End-to-end tests against the installed CLI and the real Logic Pro.app.

* Logic Pro not installed            -> tests FAIL (hard dependency, per HARNESS.md).
* Automation / Accessibility denied  -> the affected class SKIPS with the exact fix,
  because a test cannot grant macOS TCC permissions itself.

Projects are created by Logic itself and verified from the MetaData.plist that
Logic writes into the bundle (read-only).

Run against the installed command:
    CLI_ANYTHING_FORCE_INSTALLED=1 python3 -m pytest cli_anything/logic_pro/tests/ -v -s
"""

from __future__ import annotations

import time
import json
import os
import subprocess
import sys
from pathlib import Path

import mido
import pytest

from cli_anything.logic_pro.core import audio as audio_mod
from cli_anything.logic_pro.core import mcu
from cli_anything.logic_pro.core import project as project_mod
from cli_anything.logic_pro.utils import macos_bridge as bridge


def _resolve_cli(name):
    """Resolve installed CLI command; falls back to python -m for dev.

    Set env CLI_ANYTHING_FORCE_INSTALLED=1 to require the installed command.
    """
    import shutil
    force = os.environ.get("CLI_ANYTHING_FORCE_INSTALLED", "").strip() == "1"
    path = shutil.which(name)
    if path:
        print(f"[_resolve_cli] Using installed command: {path}")
        return [path]
    if force:
        raise RuntimeError(f"{name} not found in PATH. Install with: pip install -e .")
    module = "cli_anything.logic_pro.logic_pro_cli"
    print(f"[_resolve_cli] Falling back to: {sys.executable} -m {module}")
    return [sys.executable, "-m", module]


CLI_BASE = _resolve_cli("cli-anything-logic-pro")


# One sound catalogue for the whole E2E session (a build takes ~2.5 min on Logic 12's
# external library); each test still has its own session home.
SHARED_CATALOG = os.path.join(os.path.expanduser("~/.cli-anything-logic-pro"), "e2e-catalog.db")


def _cli_runner(home):
    """Run the installed CLI with --json and its own session home; returns (proc, data)."""
    env = {**os.environ, "CLI_ANYTHING_LOGIC_PRO_HOME": str(home),
           "CLI_ANYTHING_LOGIC_PRO_CATALOG": SHARED_CATALOG,
           "CLI_ANYTHING_NO_COLOR": "1"}

    def _run(*args, check=True, timeout=300):
        proc = subprocess.run(CLI_BASE + ["--json", *args], capture_output=True, text=True,
                              env=env, timeout=timeout)
        data = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else None
        if check and proc.returncode != 0:
            raise AssertionError(f"CLI {args} failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}")
        return proc, data
    return _run


@pytest.fixture
def cli(tmp_path):
    return _cli_runner(tmp_path / "home")


@pytest.fixture(scope="session")
def logic_env():
    env = bridge.check_environment()
    print("\n[doctor] " + json.dumps({k: env[k] for k in (
        "logic_version", "logic_running", "automation_ok", "accessibility_ok")}))
    return env


@pytest.fixture(scope="session")
def automation(logic_env):
    if not logic_env["logic_installed"]:
        pytest.fail("Logic Pro is not installed; it is a hard dependency. " + " ".join(logic_env["hints"]))
    if logic_env["automation_ok"] is False:
        pytest.skip("Automation permission denied -> " + logic_env["automation_error"])
    return logic_env


@pytest.fixture(scope="session")
def accessibility(automation):
    if not automation["accessibility_ok"]:
        pytest.skip("Accessibility not granted -> " + (automation["accessibility_error"] or ""))
    return automation


@pytest.fixture
def close_created():
    """Close (without saving) any Logic documents the test opened at these paths."""
    paths: list[str] = []
    yield paths
    _close_paths(paths)


def _close_paths(paths):
    for path in paths:
        try:
            doc = project_mod.find_document(path)
            if doc:
                project_mod._close_document(doc)  # waits + settles (see CLOSE_SETTLE)
        except Exception as exc:  # noqa: BLE001 - cleanup must not mask the test result
            print(f"[cleanup] could not close {path}: {exc}")


# ── no app needed ──────────────────────────────────────────────────────


class TestCLISubprocess:
    def test_help(self):
        proc = subprocess.run(CLI_BASE + ["--help"], capture_output=True, text=True)
        assert proc.returncode == 0 and "transport" in proc.stdout

    def test_midi_create_real_file(self, cli, tmp_path):
        out = tmp_path / "progression.mid"
        _, data = cli("midi", "create", str(out),
                      "--notes", "@Am:2 @F:2 @C:2 @G:2",
                      "--notes", "A2:2 F2:2 C3:2 G2:2",
                      "--track-name", "Chords", "--track-name", "Bass",
                      "--tempo", "92", "--time-signature", "4/4")
        raw = out.read_bytes()
        assert raw[:4] == b"MThd" and raw.count(b"MTrk") == 3
        mf = mido.MidiFile(out)
        assert len(mf.tracks) == 3
        assert data["tempo_bpm"] == 92.0 and data["note_count"] == 16
        assert abs(mf.length - 8 * 60 / 92) < 0.01
        print(f"\n  MIDI: {out} ({len(raw):,} bytes)")

    def test_session_round_trip(self, cli):
        cli("session", "reset")
        _, hist = cli("session", "history")
        assert hist["undo"] == ["reset"]
        _, undone = cli("session", "undo")
        assert undone["undone"] == "reset"

    @pytest.mark.smoke
    def test_doctor_reports_logic(self, cli):
        _, env = cli("doctor")
        assert env["logic_installed"] is True, env["hints"]
        assert env["logic_version"]


# ── real Logic Pro: Automation (Apple Events) ─────────────────────────


@pytest.mark.gui
@pytest.mark.core
class TestLogicProjectE2E:
    @pytest.mark.smoke
    def test_new_project_tempo_and_meter(self, cli, tmp_path, automation, close_created):
        dest = tmp_path / "cue_134.logicx"
        close_created.append(str(dest))
        _, data = cli("project", "new", str(dest), "--tempo", "134", "--time-signature", "6/8")
        assert data["verified"] is True, data["warnings"]
        meta = project_mod.read_project_metadata(dest)
        assert meta["tempo_bpm"] == 134.0 and meta["time_signature"] == "6/8"
        assert meta["last_saved_from"].startswith("Logic Pro")
        assert os.path.realpath(data["document"]["path"]) == os.path.realpath(dest)
        print(f"\n  Logic project: {dest} ({meta['last_saved_from']})")

    def test_midi_sketch_to_saved_project(self, cli, tmp_path, automation, close_created):
        mid = tmp_path / "sketch.mid"
        dest = tmp_path / "sketch_project.logicx"
        close_created.append(str(dest))
        cli("midi", "create", str(mid), "--notes", "@Am:2 @F:2 @C:2 @G:2",
            "--notes", "A2:2 F2:2 C3:2 G2:2", "--tempo", "92")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        assert imp["mode"] == "new-project"
        close_created.append(imp["document"]["path"])
        _, saved = cli("project", "save", str(dest))
        meta = saved["metadata"]
        assert meta["tempo_bpm"] == 92.0
        assert meta["num_tracks"] == 2
        _, info = cli("project", "info")
        assert os.path.realpath(info["live"]["document"]["path"]) == os.path.realpath(dest)
        assert info["session"]["project_name"] == "sketch_project"
        _, closed = cli("project", "close")
        assert closed["saved"] is False
        assert project_mod.find_document(str(dest)) is None
        print(f"\n  Logic project from MIDI: {dest} (tracks={meta['num_tracks']})")

    def test_open_is_idempotent(self, cli, tmp_path, automation, close_created):
        dest = tmp_path / "idem.logicx"
        close_created.append(str(dest))
        cli("project", "new", str(dest), "--tempo", "100")
        _, again = cli("project", "open", str(dest))
        assert again["already_open"] is True


# ── real Logic Pro: Accessibility (GUI scripting) ─────────────────────


@pytest.mark.gui
@pytest.mark.core
class TestLogicGUIE2E:
    """The tests share one project (ROADMAP 0.7): built once, closed after the last test.
    Each test only adds to it; `goto` runs first and relies on the 2-bar length."""

    @pytest.fixture(scope="class")
    def cli(self, tmp_path_factory):
        return _cli_runner(tmp_path_factory.mktemp("gui_home"))

    @pytest.fixture(scope="class")
    def loaded_project(self, cli, tmp_path_factory, accessibility):
        tmp = tmp_path_factory.mktemp("gui_project")
        mid = tmp / "gui.mid"
        dest = tmp / "gui_project.logicx"
        opened = [str(dest)]
        try:
            cli("midi", "create", str(mid), "--notes", "C4:1 E4:1 G4:1 C5:1 @F:2 @G:2", "--tempo", "120")
            _, imp = cli("midi", "import", str(mid), "--new-project")
            opened.append(imp["document"]["path"])
            cli("project", "save", str(dest))
            yield dest
        finally:
            _close_paths(opened)

    def test_transport_goto_reads_back(self, cli, loaded_project):
        _, d = cli("transport", "goto", "2 3")  # project is 2 bars long
        assert d["position"] == "2 3 1 1" and d["source"] == "logic"
        _, d = cli("transport", "position")
        assert d["position"] == "2 3 1 1"
        _, d = cli("transport", "goto", "9")      # past the end -> Logic clamps
        assert d["position"] != "9 1 1 1" and d["warnings"]
        _, d = cli("transport", "goto", "1")
        assert d["position"] == "1 1 1 1"

    def test_track_rename_lands_in_project_data(self, cli, loaded_project):
        cli("track", "add", "audio", "--name", "ZebraLead42")
        cli("project", "save")
        data = (loaded_project / "Alternatives" / "000" / "ProjectData").read_bytes()
        assert b"ZebraLead42" in data or "ZebraLead42".encode("utf-16-le") in data

    @pytest.mark.smoke
    def test_midi_import_into_current_project(self, cli, tmp_path, loaded_project):
        extra = tmp_path / "extra.mid"
        cli("midi", "create", str(extra), "--notes", "C5:2 D5:2", "--notes", "C2:4")
        before = project_mod.read_project_metadata(loaded_project)["num_tracks"]
        _, d = cli("midi", "import", str(extra))
        assert d["mode"] == "into-current-project"
        cli("project", "save")
        assert project_mod.read_project_metadata(loaded_project)["num_tracks"] > before

    def test_audio_import_registers_file(self, cli, tmp_path, loaded_project):
        import math
        import struct
        import wave
        src = tmp_path / "sine440.wav"
        with wave.open(str(src), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / 44100)))
                                   for i in range(44100)))
        _, d = cli("audio", "import", str(src))
        assert d["format"] == "wav"
        cli("project", "save")
        meta = project_mod.read_project_metadata(loaded_project)
        assert any("sine440" in f for f in meta["audio_files"]), meta["audio_files"]

    def test_transport_play_stop(self, cli, loaded_project):
        _, d = cli("transport", "play")
        assert d["transport"] == "playing"
        _, d = cli("transport", "stop")
        assert d["transport"] == "stopped"

    @pytest.mark.smoke
    def test_track_add_persists_in_project(self, cli, loaded_project):
        before = project_mod.read_project_metadata(loaded_project)["num_tracks"]
        cli("track", "add", "instrument")
        cli("project", "save")
        after = project_mod.read_project_metadata(loaded_project)["num_tracks"]
        assert after == before + 1

    def test_midi_export(self, cli, tmp_path, loaded_project):
        out = tmp_path / "exported.mid"
        _, d = cli("midi", "export", str(out), "--scope", "all")
        assert open(d["midi"]["path"], "rb").read(4) == b"MThd"
        assert d["midi"]["note_count"] > 0
        print(f"\n  Exported MIDI: {d['midi']['path']}")

    @pytest.mark.smoke
    def test_bounce_renders_audio(self, cli, tmp_path, loaded_project):
        out = tmp_path / "bounce.wav"
        _, d = cli("audio", "bounce", str(out), timeout=900)
        path = d["output"]
        assert os.path.getsize(path) > 10_000
        with open(path, "rb") as f:
            head = f.read(12)
        assert head[:4] in (b"RIFF", b"FORM", b"caff")
        assert d["all_outputs"] == [path] and d["format"] == "wav"  # 1.6: no MP3 alongside
        assert d["settings"]["normalize"] == "off" and d["settings"]["bit_depth"] == 24
        a = d["analysis"]
        assert a["silent"] is False and a["peak_dbfs"] > -40, a
        assert a["duration_seconds"] >= 3.9  # 4 beats + 2 chords x 2 beats at 120 BPM = 4 s
        print(f"\n  Bounce: {path} ({os.path.getsize(path):,} bytes, {d['format']}, "
              f"{d.get('analysis')}) outputs={d['all_outputs']}")


# ── 1.6: deterministic bounces ────────────────────────────────────────


@pytest.mark.gui
@pytest.mark.bounce
class TestBounceSettingsE2E:
    """The bounce dialog is set and read back; the rendered file proves the settings."""

    def test_one_wav_at_requested_format_not_normalized(self, cli, tmp_path, accessibility,
                                                        close_created):
        mid = tmp_path / "quiet.mid"
        dest = tmp_path / "bounce_settings.logicx"
        cli("midi", "create", str(mid), "--notes", "C4:2 E4:2 G4:2 C5:2", "--track-program", "0",
            "--velocity", "40", "--tempo", "120")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.extend([imp["document"]["path"], str(dest)])
        cli("project", "save", str(dest))

        # Control first: Normalize On lifts the peak to ~0 dBFS (so "off" below is meaningful).
        _, norm = cli("audio", "bounce", str(tmp_path / "control" / "norm.wav"), "--normalize", "on",
                      "--end", "3", timeout=900)
        assert norm["settings"]["normalize"] == "on" and norm["analysis"]["peak_dbfs"] > -0.5, norm

        click_before = bridge.metronome_click()
        out_dir = tmp_path / "bounces"
        _, d = cli("audio", "bounce", str(out_dir / "mix.wav"), "--bit-depth", "16",
                   "--sample-rate", "48000", "--end", "3", timeout=900)
        # Logic prints the metronome into bounces: off for the render, then restored.
        assert d["metronome"]["off_during_bounce"] is True, d["metronome"]
        assert bridge.metronome_click() == click_before
        s = d["settings"]
        assert s["destinations"] == ["Uncompressed"] and s["normalize"] == "off", s
        assert (s["file_type"], s["bit_depth"], s["sample_rate"]) == ("wav", 16, 48000), s
        assert s["range"] == {"start": "1 1 1 1", "end": "3 1 1 1"}, s
        assert sorted(os.listdir(out_dir)) == ["mix.wav"], os.listdir(out_dir)  # one WAV, no MP3
        assert d["warnings"] == [], d["warnings"]

        _, info = cli("audio", "inspect", d["output"])  # independent read of the file
        assert info["format"] == "wav"
        assert info["header"] == {"channels": 2, "sample_rate": 48000, "bit_depth": 16,
                                  "sample_type": "int"}, info
        a = info["analysis"]
        assert abs(a["duration_seconds"] - 4.0) < 0.05, a  # bars 1-2 at 120 BPM

        _, st = cli("audio", "stems", str(tmp_path / "stems"), timeout=900)
        # Overload protection only lowers a clipping signal; this quiet stem is untouched.
        assert (st["settings"].get("normalize") or "Off") in ("Off", "Overload Protection Only"), \
            st["settings"]
        stem_peak = max(audio_mod.analyze_wav(p)["peak_dbfs"] for p in st["stems"])
        assert a["peak_dbfs"] < -3.0, a                      # not normalized
        assert abs(a["peak_dbfs"] - stem_peak) < 1.0, (a, stem_peak)  # same level as the stem
        print(f"\n  Bounce {d['output']}: {info['header']}, peak {a['peak_dbfs']} dBFS "
              f"(stem {stem_peak}, normalized control {norm['analysis']['peak_dbfs']}), "
              f"changed {d['settings_changed']}")


# ── Phase 0.1: per-part audibility verification ───────────────────────

VERIFY_BEAT = ("kick+hat:0.5 hat:0.5 snare+hat:0.5 hat:0.5 hat:0.5 kick+hat:0.5 snare+hat:0.5 hat:0.5 " * 4).strip()


@pytest.mark.gui
@pytest.mark.verify
class TestVerifyE2E:
    """`audio verify` must catch the kick-only-kit bug in real Logic renders."""

    def _build(self, cli, tmp_path, close_created, kit):
        mid = tmp_path / f"verify_{kit}.mid"
        dest = tmp_path / f"verify_{kit}.logicx"
        close_created.append(str(dest))
        cli("midi", "create", str(mid), "--notes", "C4:2 E4:2 G4:2 C5:2 A3:4 F3:4",
            "--track-program", "0", "--drums", VERIFY_BEAT, "--drum-kit", kit, "--tempo", "100")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("project", "save", str(dest))
        return mid

    def test_kick_only_kit_is_caught(self, cli, tmp_path, accessibility, close_created):
        mid = self._build(cli, tmp_path, close_created, "power")  # -> "Kick 1 - Tough Kit"
        proc, d = cli("audio", "verify", "--midi", str(mid), "--out", str(tmp_path / "stems"),
                      "--strict", check=False)
        assert proc.returncode == 4, proc.stdout
        assert d["passed"] is False
        drums = d["tracks"][1]
        failed = {c["piece"] for c in drums["checks"] if c["passed"] is False}
        assert {"snare", "hat"} <= failed, drums["checks"]
        assert d["tracks"][0]["passed"] is True  # the piano is fine
        print(f"\n  caught: {d['failures']}")

    @pytest.mark.smoke
    def test_full_kit_passes(self, cli, tmp_path, accessibility, close_created):
        mid = self._build(cli, tmp_path, close_created, "standard")  # -> SoCal
        _, d = cli("audio", "verify", "--midi", str(mid), "--out", str(tmp_path / "stems"), "--strict")
        assert d["passed"] is True, d["failures"]
        pieces = {c["piece"]: c for c in d["tracks"][1]["checks"]}
        assert pieces["hat"]["air_share"] > 0.3 and pieces["snare"]["passed"] is True
        assert d["tracks"][0]["checks"][0]["pitch_match"] > 0.5
        assert d["export_settings"]["file_type"] == "WAVE"
        print(f"\n  stems: {d['stems_dir']}")


@pytest.mark.gui
@pytest.mark.c2
class TestSoundLoadE2E:
    """Phase C2: a kit loaded by name through the Library pane fixes a kick-only kit."""

    _build = TestVerifyE2E._build

    def test_load_kit_by_name_makes_every_piece_audible(self, cli, tmp_path, accessibility,
                                                        close_created):
        mid = self._build(cli, tmp_path, close_created, "power")  # kick-only Tough Kit
        _, d = cli("sounds", "load", "Dusty Fingers", "--track", "2", timeout=600)
        assert d["loaded"] == "Dusty Fingers" and d["type"] == "kit", d
        assert d["previous"] != "Dusty Fingers"
        assert d["track_name"] == "Dusty Fingers"
        assert {p["note"] for p in d["pads"]} >= {36, 38, 42}
        _, v = cli("audio", "verify", "--midi", str(mid), "--out", str(tmp_path / "stems"),
                   "--strict")
        assert v["passed"] is True, v["failures"]
        assert v["tracks"][1]["name"] == "Dusty Fingers"
        print(f"\n  loaded {d['loaded']} over {d['previous']}; verify passed")

    @pytest.mark.smoke
    def test_patch_for_wrong_track_type_is_refused(self, cli, tmp_path, accessibility,
                                                   close_created):
        self._build(cli, tmp_path, close_created, "standard")
        proc, d = cli("sounds", "load", "Hemisphilter", "--track", "1", check=False, timeout=600)
        assert proc.returncode == 1 and d["error_type"] == "LookupError", proc.stdout
        assert "audio track" in d["error"]
        _, ok = cli("sounds", "load", "Byte Bass", "--track", "1")
        assert ok["loaded"] == "Byte Bass"


# ── Phase C4: Step Sequencer patterns and groove ───────────────────────


def _notes_by_beat(path):
    """{(start beat rounded to 1/96, pitch)} of every note-on in an SMF."""
    mf = mido.MidiFile(path)
    found = set()
    for track in mf.tracks:
        tick = 0
        for msg in track:
            tick += msg.time
            if msg.type == "note_on" and msg.velocity > 0:
                found.add((round(tick / mf.ticks_per_beat * 96), msg.note))
    return found


@pytest.mark.gui
@pytest.mark.c4
class TestPatternE2E:
    """C4 done-when: `midi create --pattern "Deep Dembow Beat" --swing 56` round-trips
    through Logic and the swing is measurable in the rendered audio."""

    def test_dembow_round_trips_and_swing_is_audible(self, cli, tmp_path, accessibility,
                                                     close_created):
        mid = tmp_path / "dembow.mid"
        dest = tmp_path / "dembow.logicx"
        close_created.append(str(dest))
        _, made = cli("midi", "create", str(mid), "--pattern", "Deep Dembow Beat", "--swing", "56",
                      "--bars", "4", "--tempo", "95", "--drum-kit", "standard")
        drums = next(t for t in made["tracks"] if t["notes"])
        assert drums["swing_16th"] == pytest.approx(56, abs=0.3)
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("project", "save", str(dest))

        out = tmp_path / "dembow_back.mid"
        _, back = cli("midi", "export", str(out), "--scope", "all")
        assert _notes_by_beat(back["midi"]["path"]) == _notes_by_beat(str(mid))

        _, v = cli("audio", "verify", "--midi", str(mid), "--out", str(tmp_path / "stems"),
                   "--strict")
        assert v["passed"] is True, v["failures"]
        swing = next(c for c in v["tracks"][0]["checks"] if c["piece"] == "swing")
        assert swing["passed"] is True and swing["audio_swing"] > 53, swing
        print(f"\n  swing MIDI {swing['midi_swing']} % -> audio {swing['audio_swing']} %")


@pytest.mark.gui
@pytest.mark.c4
@pytest.mark.slow
class TestPatternOracleE2E:
    """C4 oracle: factory patterns loaded into Logic pattern regions (⌃⌥⇧⌘P + Pattern
    Browser) export note for note what `render_pattern` predicts, in an A major project."""

    PATTERNS = [("Running Wild Bass", 1), ("Back Again", 5), ("Lightly Swung", 9)]

    def test_pattern_regions_match_render(self, cli, tmp_path, accessibility, close_created):
        seed = tmp_path / "keyA.mid"
        # A major key signature; track 1's only note sits at bar 17, past the pattern regions
        cli("midi", "create", str(seed), "--notes", "r:64 A3:1", "--key", "A major", "--tempo", "120")
        _, imp = cli("midi", "import", str(seed), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("track", "add", "instrument")
        for name, bar in self.PATTERNS:
            _, made = cli("midi", "pattern-region", name, "--track", "2", "--at", str(bar))
            assert made["track"] == 2 and made["pattern"] == name, made
            assert len(made["rows_in_logic"]) >= made["rows_in_file"], made
        out = tmp_path / "regions.mid"
        _, back = cli("midi", "export", str(out), "--scope", "all")
        for name, bar in self.PATTERNS:
            _, d = cli("midi", "pattern-diff", name, back["midi"]["path"], "--beats", "16",
                       "--key", "A major", "--start-bar", str(bar))
            print(f"\n  {name}: {d['notes_logic']} Logic notes, exact={d['exact']}")
            assert d["notes_logic"] > 0 and d["exact"], d


@pytest.mark.gui
@pytest.mark.d3
class TestSessionPlayerE2E:
    """D3 (partial): a Bass Player track made over the Create New Track sheet plays a real
    Session Player performance; converted to MIDI it exports, and the stem is audible."""

    def test_bass_player_track_plays_and_exports(self, cli, tmp_path, accessibility, close_created):
        seed = tmp_path / "chords.mid"
        cli("midi", "create", str(seed), "--notes", "@i:4 @VI:4 @III:4 @VII:4", "--key", "A minor",
            "--tempo", "100")
        _, imp = cli("midi", "import", str(seed), "--new-project")
        close_created.append(imp["document"]["path"])
        _, sp = cli("track", "session-player", "bass", "--to-midi")
        assert sp["follows"] == "chord track" and sp["style"], sp
        assert sp["converted"]["regions"][0]["kind"] == "midi", sp
        out = tmp_path / "sp.mid"
        _, back = cli("midi", "export", str(out), "--scope", "all")
        bass = [t for t in back["midi"]["tracks"] if t["name"] and t["name"].startswith("Bass Player")]
        assert bass and bass[0]["notes"] >= 8, back["midi"]["tracks"]
        lo, hi = bass[0]["pitch_range"]
        assert 28 <= lo and hi <= 64, bass                # a bass register
        _, v = cli("audio", "verify", "--midi", back["midi"]["path"], "--out", str(tmp_path / "stems"))
        played = [t for t in v["tracks"] if (t.get("name") or "").startswith("Bass Player")
                  or t.get("index") == sp["track"]["logic_index"]]
        print(f"\n  {sp['style']}: {bass[0]['notes']} notes {lo}-{hi}; verify {v['passed']}")
        assert v["passed"] is True, v["failures"]

    def test_bass_player_follows_the_filled_chord_track(self, cli, tmp_path, accessibility, close_created):
        """Done-when for D3: the Chord Track is filled from a 4-chord MIDI region by the harness
        and a new Bass Player plays each chord's root in its bar."""
        seed = tmp_path / "chords.mid"
        cli("midi", "create", str(seed), "--notes", "@i:4 @VI:4 @III:4 @VII:4", "--key", "A minor",
            "--tempo", "100")
        _, imp = cli("midi", "import", str(seed), "--new-project")
        close_created.append(imp["document"]["path"])
        _, filled = cli("track", "chords-fill", "1")
        roots = [c["root"] for c in filled["chords"]]
        assert roots == ["A", "F", "C", "G"], filled["chords"]
        _, read = cli("project", "chords")
        assert [c["bar"] for c in read["chords"]] == [1, 2, 3, 4], read
        _, sp = cli("track", "session-player", "bass", "--to-midi")
        _, kp = cli("track", "session-player", "keyboard", "--to-midi")
        assert kp["follows"] == "chord track", kp
        out = tmp_path / "follow.mid"
        _, back = cli("midi", "export", str(out), "--scope", "all")
        by_bar = _pitch_classes_per_bar(back["midi"]["path"], "Bass Player", "Track 1")
        keys = _pitch_classes_per_bar(back["midi"]["path"], "Keyboard Player", "Track 1")
        print(f"\n  {sp['style']}: chords {roots}; bass per bar {by_bar}\n  {kp['style']}: keys {keys}")
        for bar, root in enumerate(roots):
            assert root in by_bar.get(bar, []), (bar + 1, root, by_bar)
            assert root in keys.get(bar, []), (bar + 1, root, keys)
        _, v = cli("audio", "verify", "--midi", back["midi"]["path"], "--out", str(tmp_path / "stems"))
        assert v["passed"] is True, v["failures"]


    def test_drummer_track_plays_drums(self, cli, tmp_path, accessibility, close_created):
        _, created = cli("project", "new", str(tmp_path / "drums.logicx"), "--tempo", "96")
        close_created.append(str(tmp_path / "drums.logicx"))
        _, dr = cli("track", "session-player", "drummer", "--to-midi")
        assert dr["follows"] == "drums" and dr["style"], dr
        _, back = cli("midi", "export", str(tmp_path / "dr.mid"), "--scope", "all")
        drums = [t for t in back["midi"]["tracks"] if (t["name"] or "").startswith("Drummer")
                 or (t["name"] or "") == dr["track"]["name"]]
        assert drums and drums[0]["notes"] >= 16, back["midi"]["tracks"]
        lo, hi = drums[0]["pitch_range"]
        assert 27 <= lo and hi <= 87, drums                # the GM drum-map range
        _, v = cli("audio", "verify", "--midi", back["midi"]["path"], "--out", str(tmp_path / "stems"))
        # `project new` leaves an empty one-bar region on its default track: no notes, no stem
        played = [t for t in v["tracks"] if t["index"] == dr["track"]["logic_index"]]
        print(f"\n  {dr['style']}: {drums[0]['notes']} notes {lo}-{hi}; drummer stem {played}")
        assert played and played[0]["passed"] is True and not played[0]["profile"]["silent"], v["failures"]
        # per-piece checks against the drummer's own MIDI (verify skipped them: the empty track
        # makes Logic's track count differ from the MIDI's)
        from cli_anything.logic_pro.core import analysis
        mt = next(t for t in analysis.midi_note_onsets(back["midi"]["path"]) if t["is_drum"])
        pieces = {c["piece"]: c for c in analysis.analyze_stem(played[0]["stem"], mt)["checks"]}
        print("  pieces:", {p: c["passed"] for p, c in pieces.items()})
        for piece in ("kick", "snare", "hat"):
            assert pieces[piece]["passed"] is True, pieces[piece]


_PC = "C C# D D# E F F# G G# A A# B".split()


def _pitch_classes_per_bar(path, track_prefix, reference_track):
    """Pitch classes per bar of the first track named ``track_prefix``…, bars counted from the
    first note of ``reference_track`` (the export may start with a lead-in bar)."""
    import mido
    mid = mido.MidiFile(path)
    onsets = {}
    for tr in mid.tracks:
        name = next((m.name for m in tr if m.type == "track_name"), "")
        t, notes = 0, []
        for msg in tr:
            t += msg.time
            if msg.type == "note_on" and msg.velocity > 0:
                notes.append((t / mid.ticks_per_beat, msg.note))
        if notes:
            onsets.setdefault(name, notes)
    ref = min(b for b, _ in onsets[reference_track])
    track = next(v for k, v in onsets.items() if k.startswith(track_prefix))
    bars = {}
    for beat, note in track:
        bars.setdefault(int((beat - ref + 1e-6) // 4), set()).add(_PC[note % 12])
    return {k: sorted(v) for k, v in sorted(bars.items())}


# ── 2.1: project readback (regions) ───────────────────────────────────


def _sine(path, seconds=1.0, sr=44100):
    import math
    import struct
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / sr)))
                               for i in range(int(sr * seconds))))


@pytest.mark.gui
@pytest.mark.d18
class TestDrumSourcesE2E:
    """D18: a Drummer style picked on the Create New Track sheet, and a style's 8 bars recorded
    (scratch project, closed unsaved) for a song's `source: drummer` part."""

    def test_drummer_track_with_a_style(self, cli, tmp_path, accessibility, close_created):
        cli("project", "new", str(tmp_path / "style.logicx"), "--tempo", "140")
        close_created.append(str(tmp_path / "style.logicx"))
        _, dr = cli("track", "session-player", "drummer", "--style", "Trap", "--to-midi")
        assert dr["style"] == "Trap" and dr["track"]["name"] == "Trap Heat", dr
        _, back = cli("midi", "export", str(tmp_path / "trap.mid"), "--scope", "all")
        names = [t["name"] for t in back["midi"]["tracks"]]
        assert "Drummer - Trap" in names, names

    def test_song_drummer_records_a_style(self, cli):
        from cli_anything.logic_pro.core.analysis import DRUM_CLASSES
        _, rec = cli("song", "drummer", "Neo Soul", "--tempo", "88", "--force", timeout=400)
        assert rec["cached"] is False and rec["kit"] == "Neo Soul" and rec["notes"] >= 32, rec
        with open(rec["cache"], encoding="utf-8") as f:      # the test's own harness home
            perf = json.load(f)
        pitches = {p for _s, _l, p, _v in perf["notes"]}
        assert pitches & DRUM_CLASSES["kick"] and pitches & DRUM_CLASSES["snare"], pitches
        assert max(s for s, *_ in perf["notes"]) < 32.5          # 8 bars
        print(f"\n  Neo Soul at 88: {rec['notes']} notes, pitches {sorted(pitches)}, "
              f"{rec['seconds']} s")


@pytest.mark.gui
@pytest.mark.d19
class TestSpeedE2E:
    """D19 (4)/(5): the same readbacks, timed. The Tracks header path is kept for the process
    and checked on each read; `fx set` on a plug-in whose pages are cached goes straight to the
    page Logic reopens on, after checking its names."""

    def test_kept_header_path_reads_the_same_rows_faster(self, cli, tmp_path, accessibility, close_created,
                                                          monkeypatch):
        monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path / "inproc"))   # no kept file
        mid = tmp_path / "h.mid"
        cli("midi", "create", str(mid), "--notes", "C4:4", "--notes", "C2:4", "--tempo", "100")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        bridge._HEADER_PATH = None
        t0 = time.monotonic()
        first = bridge.logic_track_headers()
        t1 = time.monotonic()
        again = bridge.logic_track_headers()
        t2 = time.monotonic()
        print(f"\n  header read: found {t1 - t0:.2f} s, kept path {t2 - t1:.2f} s ({bridge._HEADER_PATH})")
        assert bridge._HEADER_PATH and again == first and len(first) == 2, (first, again)
        assert t2 - t1 < 0.8, t2 - t1

    def test_fx_set_on_a_cached_plugin(self, cli, tmp_path, accessibility, close_created):
        mid = tmp_path / "keys.mid"
        cli("midi", "create", str(mid), "--notes", "C4:1 E4:1 G4:1 r:4", "--track-program", "0",
            "--tempo", "100")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("fx", "add", "1", "Channel EQ", "--slot", "4")
        t0 = time.monotonic()
        _, cold = cli("fx", "set", "1", "MasGai", "+2", "--slot", "4")     # walks, fills the cache
        cold_s = time.monotonic() - t0
        t0 = time.monotonic()
        _, warm = cli("fx", "set", "1", "MasGai", "+1", "--slot", "4")    # page map from the cache
        warm_s = time.monotonic() - t0
        print(f"\n  fx set MasGai (page 6 of 6): uncached {cold_s:.1f} s, cached {warm_s:.1f} s")
        # nearest step: Logic's Master Gain grid depends on where the turn starts (+0.9 or +1.0)
        assert cold["verified"] and warm["verified"] and abs(warm["number"] - 1.0) <= warm["tolerance"], (cold, warm)
        _, params = cli("fx", "params", "1", "--slot", "4")              # read back independently
        by = {q["name"]: q["value"] for q in params["params"]}
        assert mcu.parse_number(by["MasGai"]) == warm["number"], (by["MasGai"], warm)
        # D19 target was 15 s, not reached: cached 23.9 s, uncached 34.2 s (2026-12-12, before
        # D19 25.9 / 37.9 s). The rest is Logic's own answers (port connect 2.8 s, page text
        # 1.7 s, names after Pan ~2 s twice) and the kept focus check (14 slot steps, 0.3 s each
        # minimum). The cache must save the walk and never be slower than before D19.
        assert warm_s <= 26.0 and warm_s < cold_s - 8.0, (cold_s, warm_s)


@pytest.mark.gui
@pytest.mark.readback
class TestRegionsE2E:
    """2.1 done-when: `project regions` lists every region with start/length/track."""

    @pytest.mark.parametrize("meter,bar,start_q", [("4/4", 3, 8.0), ("6/8", 2, 3.0)])
    def test_regions_with_start_and_length(self, cli, tmp_path, accessibility, close_created,
                                           meter, bar, start_q):
        mid = tmp_path / "r.mid"
        dest = tmp_path / "r.logicx"
        close_created.append(str(dest))
        notes = "C4:3 E4:3" if meter == "6/8" else "C4:4 E4:4"
        cli("midi", "create", str(mid), "--notes", notes, "--notes", "C2:6" if meter == "6/8" else "C2:8",
            "--tempo", "120", "--time-signature", meter)
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("project", "save", str(dest))
        wav = tmp_path / "one_second.wav"
        _sine(wav)
        cli("audio", "import", str(wav), "--bar", str(bar))
        cli("project", "save")
        _, d = cli("project", "regions")
        assert d["time_signature"] == meter and d["regions"] == 3, d
        by_kind = {}
        for t in d["tracks"]:
            for r in t["regions"]:
                by_kind.setdefault(r["kind"], []).append((t["index"], r))
        midi_regions = sorted(by_kind["midi"], key=lambda x: x[0])
        assert [i for i, _ in midi_regions] == [1, 2]
        for _, r in midi_regions:                    # both MIDI regions: 2 bars from bar 1
            assert r["start_beats"] == 0.0 and r["length_beats"] == pytest.approx(
                6.0 if meter == "6/8" else 8.0), r
        (idx, audio), = by_kind["audio"]
        assert idx == 3 and audio["start_beats"] == start_q, audio
        assert audio["length_beats"] == pytest.approx(2.0, abs=0.01), audio   # 1 s at 120 BPM
        print(f"\n  {meter}: audio {audio['start']} / {audio['length']} -> {audio['start_beats']} + "
              f"{audio['length_beats']} quarters")


@pytest.mark.gui
@pytest.mark.placement
@pytest.mark.slow
class TestPlacementE2E:
    """2.2 done-when: `midi import x.mid --track 2 --at 3` verified by readback."""

    def test_midi_onto_track_2_at_bar_3(self, cli, tmp_path, accessibility, close_created):
        base = tmp_path / "base.mid"
        dest = tmp_path / "place.logicx"
        close_created.append(str(dest))
        # track 2 only plays bars 1-2, so the placed region (bar 3) does not overlap it
        cli("midi", "create", str(base), "--notes", "C4:16", "--notes", "C2:8", "--tempo", "100")
        _, imp = cli("midi", "import", str(base), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("project", "save", str(dest))
        one = tmp_path / "one.mid"
        cli("midi", "create", str(one), "--notes", "G4:2 A4:2", "--tempo", "100")
        _, p = cli("midi", "import", str(one), "--at", "3", "--track", "2")
        assert p["track"] == 2 and p["region"]["start_bar"] == 3, p
        _, r = cli("project", "regions")
        t2 = next(t for t in r["tracks"] if t["index"] == 2)
        placed = [x for x in t2["regions"] if x["start_beats"] == 8.0]
        assert placed and placed[0]["length_beats"] == pytest.approx(4.0), t2
        out = tmp_path / "back.mid"
        _, e = cli("midi", "export", str(out), "--scope", "all")
        notes = _notes_by_beat(e["midi"]["path"])
        assert {(8 * 96, 67), (10 * 96, 69)} <= notes, sorted(notes)[:10]
        print(f"\n  placed {placed[0]['name']} on track 2 at {placed[0]['start']}; warnings {p['warnings']}")


# ── Phase D4: explain / diff from saved ProjectData ───────────────────


@pytest.mark.gui
@pytest.mark.d4
@pytest.mark.slow
class TestExplainDiffE2E:
    """D4 done-when: `project explain` matches the live project, and `project diff` lists a
    moved region and a changed patch."""

    def test_explain_and_diff_moved_region_and_patch(self, cli, tmp_path, accessibility,
                                                     close_created):
        base, one = tmp_path / "base.mid", tmp_path / "one.mid"
        a, b, d = (tmp_path / f"{n}.logicx" for n in "ABD")
        close_created.extend([str(a), str(b), str(d)])
        cli("midi", "create", str(base), "--notes", "C4:16", "--notes", "C2:8", "--tempo", "100")
        cli("midi", "create", str(one), "--notes", "G4:2 A4:2", "--tempo", "100")
        _, imp = cli("midi", "import", str(base), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("project", "save", str(a))

        # unsaved placement: `project explain` with no path snapshots the open document
        cli("midi", "import", str(one), "--at", "3", "--track", "2")
        _, live = cli("project", "explain")
        assert live["source_state"].startswith("snapshot"), live["source_state"]
        t2 = live["tracks"][1]
        assert [(r["start"], r["length_beats"], r["notes"]) for r in t2["regions"]] == [
            ("1 1", 8.0, 1), ("3 1", 4.0, 2)], t2["regions"]
        doc = project_mod.find_document(str(a))
        assert doc and doc["modified"], doc        # the snapshot did not save the document
        cli("project", "save", str(b))
        _, regions = cli("project", "regions")      # AX readback of the same project
        _, eb = cli("project", "explain", str(b))
        live_rows = sorted((t["index"], r["name"], r["start_beats"], r["length_beats"])
                           for t in regions["tracks"] for r in t["regions"])
        file_rows = sorted((t["index"], r["name"], r["start_beats"], r["length_beats"])
                           for t in eb["tracks"] for r in t["regions"])
        assert file_rows == live_rows, (file_rows, live_rows)
        cli("project", "close")

        # same region at bar 5 in a second copy of A -> diff B D shows the move
        cli("project", "open", str(a))
        cli("midi", "import", str(one), "--at", "5", "--track", "2")
        cli("project", "save", str(d))
        _, moved = cli("project", "diff", str(b), str(d))
        assert moved["summary"] == ["region 'Track 1' moved: track 2, 3 1 -> 5 1"], moved

        # change track 2's patch and leave it unsaved -> diff D (vs the open document)
        _, load = cli("sounds", "load", "808 Bass", "--track", "2", timeout=600)
        _, pc = cli("project", "diff", str(d))
        whats = {c["what"]: c for c in pc["changes"]}
        assert whats["track patch"]["track"] == 2, pc["changes"]
        assert (whats["track patch"]["from"], whats["track patch"]["to"]) == ("Studio Grand", "808 Bass")
        assert not any(c["what"].startswith("region") for c in pc["changes"]), pc["changes"]
        print("\n  " + "\n  ".join(moved["summary"] + pc["summary"]))
        cli("project", "close")


# ── Phase C5: genre profiles ──────────────────────────────────────────


@pytest.mark.library
@pytest.mark.c5
class TestGenresReal:
    """C5 done-when: `genres show trap` lists real, complete patches and loops."""

    def test_trap_lists_real_complete_sounds_and_loops(self, cli):
        _, d = cli("genres", "show", "trap", timeout=600)
        assert d["ok"] is True, d["missing_required"]
        from cli_anything.logic_pro.core import catalog
        db = os.environ.get("CLI_ANYTHING_LOGIC_PRO_CATALOG") or SHARED_CATALOG
        for part, v in d["parts"].items():
            assert v["resolved"], f"{part}: nothing resolved ({v['unavailable']})"
            for item in v["resolved"]:
                info = catalog.info(item["id"], db_path=db)
                assert info["complete"] is True and os.path.isdir(info["path"]), info
        assert {k["name"] for k in d["parts"]["drums"]["resolved"]} >= {"Trap Heat", "808 Flex"}
        for lq in d["loops"]:
            assert lq["total"] > 0 and lq["examples"], lq
            for e in lq["examples"]:
                assert os.path.isfile(e["path"]), e
        assert d["library"]["loops"] > 1000 and d["progressions"]
        print(f"\n  trap: kits {[k['name'] for k in d['parts']['drums']['resolved']]}, "
              f"bass {[b['name'] for b in d['parts']['bass']['resolved']]}, "
              f"loops {[lq['total'] for lq in d['loops']]}")

    def test_every_starter_genre_resolves(self, cli):
        _, lst = cli("genres", "list")
        assert len(lst["genres"]) == 16   # 10 starters + 6 from D18
        for g in lst["genres"]:
            _, d = cli("genres", "show", g["name"], "--examples", "1", timeout=600)
            assert d["ok"] is True, (g["name"], d["missing_required"], [lq for lq in d["loops"] if not lq["total"]])


@pytest.mark.gui
@pytest.mark.c5
class TestGenreSoundsE2E:
    """The profile's first-choice kit and bass load in Logic and every part is audible."""

    def test_trap_kit_and_bass_are_audible(self, cli, tmp_path, accessibility, close_created):
        _, g = cli("genres", "show", "trap", "--examples", "1", timeout=600)
        kit = g["parts"]["drums"]["resolved"][0]["name"]
        bass = g["parts"]["bass"]["resolved"][0]["name"]
        mid = tmp_path / "trap.mid"
        dest = tmp_path / "trap.logicx"
        close_created.append(str(dest))
        cli("midi", "create", str(mid), "--notes", "C2:4 C2:4 D#2:4 G1:4", "--track-program", "38",
            "--drums", VERIFY_BEAT, "--drum-kit", "standard", "--tempo", "140", "--key", "C minor")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("project", "save", str(dest))
        _, b = cli("sounds", "load", bass, "--track", "1", timeout=600)
        _, k = cli("sounds", "load", kit, "--track", "2", timeout=600)
        assert b["loaded"] == bass and k["loaded"] == kit
        _, v = cli("audio", "verify", "--midi", str(mid), "--out", str(tmp_path / "stems"), "--strict",
                   timeout=900)
        assert v["passed"] is True, v["failures"]
        print(f"\n  {kit} + {bass}: " + "; ".join(
            f"{t['name']}: {[(c['piece'], c['passed']) for c in t['checks']]}" for t in v["tracks"]))


# ── Phase C6: brief -> track ──────────────────────────────────────────


C6_GENRES = ["boom-bap", "lo-fi", "trap", "house", "techno", "reggaeton", "pop", "rock", "rnb",
             "cinematic"]
# -m c6_quick: one genre per distinct risk (DMD Track Stack kit, 808 two octaves down, Dembow kit
# load); ~15 min instead of ~60. A plain run builds only these; all 10 with --all-genres or -m c6.
C6_QUICK = {"boom-bap", "trap", "reggaeton"}
C6_PARAMS = [pytest.param(g, marks=pytest.mark.c6_quick) if g in C6_QUICK else g for g in C6_GENRES]


@pytest.mark.gui
@pytest.mark.c6
@pytest.mark.d6
@pytest.mark.slow
class TestSongE2E:
    """C6 done-when: one command gives a project, a bounce and a verify report for each starter
    genre, and every part (bass, keys, each drum piece, the loop) is audible on its grid."""

    @pytest.mark.parametrize("genre", C6_PARAMS)
    def test_brief_builds_a_verified_bounced_song(self, cli, tmp_path, accessibility,
                                                  close_created, genre):
        out = tmp_path / genre
        proc, r = cli("song", "build", f"{genre} song", "--out", str(out), "--length", "short",
                      "--seed", "1", "--close", check=False, timeout=1800)   # 1: the genre's defaults
        assert r is not None, proc.stderr
        close_created.append(r.get("project", ""))
        report = json.loads((out / "report.json").read_text())
        assert report["ok"] is True, (report.get("error"), report.get("verify", {}).get("failures"),
                                      [s for s in report["steps"] if not s["ok"]])
        assert Path(report["project"]).is_dir()
        v = report["verify"]
        assert v["passed"] is True and not v["inconclusive"], v
        names = {c["piece"] for t in v["tracks"] for c in t["checks"]}
        assert {"notes", "kick", "snare", "hat"} <= names or {"notes", "kick", "clap", "hat"} <= names, names
        assert report["loops"] == []   # briefs place no loop (E1 listen, 2026-12-12)
        a = report["bounce"]["analysis"]
        assert Path(report["bounce"]["path"]).is_file() and not a["silent"] and a["peak_dbfs"] < 0, a
        song_seconds = report["bars"] * 4 * 60 / report["tempo"]   # the bounce is the song, no tail
        assert a["frames"] >= int(song_seconds * a["sample_rate"]) - 1, (song_seconds, a)
        assert proc.returncode == 0
        # D6: one marker per section, read back from Logic, and the bounce gets louder into the hook
        assert report["markers"]["passed"] is True, report["markers"]
        assert [m["text"] for m in report["markers"]["found"]] == ["Intro", "Verse", "Hook", "Outro"]
        e = report["energy"]
        assert e["passed"] is True and e["rises"], e
        # D6 transitions: every fx part (swell; riser and sweep where the genre has them) rises
        # into the hook in its own stem, and a CC74 ramp brightens it
        fx = [t for t in v["tracks"] if (t.get("midi_track") or "").startswith("FX - ")]
        assert any(t["midi_track"] == "FX - Swell" for t in fx), [t.get("midi_track") for t in v["tracks"]]
        for t in fx:
            pieces = {c["piece"]: c for c in t["checks"]}
            assert pieces["rise"]["passed"] is True, t
            if t["midi_track"] in ("FX - Riser", "FX - Sweep"):
                assert pieces["brightness"]["passed"] is True, t
        print(f"\n  fx: {[(t['midi_track'], [(c['piece'], c.get('min_rise_db', c.get('min_ratio'))) for c in t['checks']]) for t in fx]}")
        print(f"\n  rise into the hook: {[r['rise_db'] for r in e['rises']]} dB; sections "
              f"{[(s['name'], s['rms_db']) for s in e['sections']]}")
        print(f"\n  {genre}: {report['tempo']:g} BPM {report['key']}, "
              f"{[s['sound'] for s in report['sounds']]}, "
              f"bounce {a['duration_seconds']}s peak {a['peak_dbfs']} dBFS, "
              f"{sum(s['seconds'] for s in report['steps']):.0f}s")


# ── Phase D0: Mackie Control bridge ───────────────────────────────────


@pytest.mark.gui
@pytest.mark.d0
@pytest.mark.slow
class TestSurfaceE2E:
    """D0 done-when: names and fader levels read without AX; track 2 set to -6 dB over the
    Mackie Control and confirmed in Logic's own render (stems export pre-fader, so the proof
    is a mix bounce with track 1 muted over the surface)."""

    def test_fader_minus_6_db_is_6_db_quieter_in_the_bounce(self, cli, tmp_path, accessibility,
                                                            close_created):
        mid = tmp_path / "surface.mid"
        dest = tmp_path / "surface.logicx"
        close_created.append(str(dest))
        cli("midi", "create", str(mid), "--notes", "C4:4 E4:4 G4:4 C5:4", "--notes", "C2:4 F2:4 G2:4 C2:4",
            "--track-program", "0", "--track-program", "33", "--tempo", "100")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("project", "save", str(dest))

        _, st = cli("surface", "status")
        names = [x["name"] for x in st["strips"]]
        assert len(names) >= 2 and names[0] and names[1], st          # LCD names, no AX
        assert st["strips"][0]["db"] == 0.0 and st["strips"][1]["db"] == 0.0

        _, m = cli("surface", "set", "1", "mute", "on")
        assert m["verified"] and m["mute"] is True
        _, z = cli("surface", "fader", "2", "0")
        assert z["verified"], z
        _, loud = cli("audio", "bounce", str(tmp_path / "b0" / "mix.wav"), timeout=900)
        _, f = cli("surface", "fader", "2", "-6")
        assert f["verified"] and f["readback_db"] == -6.0, f
        _, quiet = cli("audio", "bounce", str(tmp_path / "b6" / "mix.wav"), timeout=900)
        drop = quiet["analysis"]["rms_dbfs"] - loud["analysis"]["rms_dbfs"]
        assert drop == pytest.approx(-6.0, abs=0.3), (loud["analysis"], quiet["analysis"])
        _, st2 = cli("surface", "status")
        assert st2["strips"][1]["db"] == -6.0 and st2["strips"][0]["mute"] is True
        cli("surface", "set", "1", "mute", "off")
        print(f"\n  strips {names}; mix RMS {loud['analysis']['rms_dbfs']} -> "
              f"{quiet['analysis']['rms_dbfs']} dBFS ({drop:+.2f} dB)")


    def test_banks_track_10_minus_6_db_in_the_bounce(self, cli, tmp_path, accessibility, close_created):
        """Banks: 10 raw-MIDI tracks are all "StdGrn" (display-identical, so moving between them
        sends nothing); track 10 is soloed and set to -6 dB over the surface, proved in a mix bounce."""
        mid = tmp_path / "banks.mid"
        dest = tmp_path / "banks.logicx"
        close_created.append(str(dest))
        notes = [f"{p}:4 {p}:4" for p in ("C4", "E4", "G4", "B4", "D5", "F4", "A4", "C5", "E5")]
        args = [a for n in notes for a in ("--notes", n)] + ["--notes", "C3:4 C3:4"]
        cli("midi", "create", str(mid), *args, "--tempo", "100")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("project", "save", str(dest))

        _, st = cli("surface", "status")
        strips = st["strips"]
        assert [x["strip"] for x in strips] == list(range(1, 13)), strips
        assert [x["name"] for x in strips[-2:]] == ["St Out", "Master"], strips
        assert all(x["db"] == 0.0 for x in strips[:10]), strips

        _, so = cli("surface", "set", "10", "solo", "on")
        assert so["verified"] and so["solo"] is True, so
        _, z = cli("surface", "fader", "10", "0")
        assert z["verified"] and z["strip"] == 10, z
        _, loud = cli("audio", "bounce", str(tmp_path / "b0" / "mix.wav"), timeout=900)
        _, f = cli("surface", "fader", "10", "-6")
        assert f["verified"] and f["readback_db"] == -6.0, f
        _, quiet = cli("audio", "bounce", str(tmp_path / "b6" / "mix.wav"), timeout=900)
        drop = quiet["analysis"]["rms_dbfs"] - loud["analysis"]["rms_dbfs"]
        assert drop == pytest.approx(-6.0, abs=0.3), (loud["analysis"], quiet["analysis"])

        _, st2 = cli("surface", "status")
        dbs = [x["db"] for x in st2["strips"][:10]]
        assert dbs == [0.0] * 9 + [-6.0], st2
        assert [x["solo"] for x in st2["strips"][:10]] == [False] * 9 + [True], st2
        cli("surface", "set", "10", "solo", "off")
        print(f"\n  12 strips {[x['name'] for x in strips]}; track 10 mix RMS "
              f"{loud['analysis']['rms_dbfs']} -> {quiet['analysis']['rms_dbfs']} dBFS ({drop:+.2f} dB)")


# ── Phase C3: Apple Loops in songs ─────────────────────────────────────

LOOP_BASS = ("G2:4 G2:4 D#2:4 F2:4 " * 2).strip()   # 8 bars of G minor
LOOP_BEAT = (VERIFY_BEAT + " ") * 2                  # 8 bars, SoCal
AUDIO_KEYS_LOOP = "Cop Show Clav 04"     # hip hop keys, G minor, 90 BPM, 8 beats (audio)
MIDI_KEYS_LOOP = "Right Vibe Wah Clav 01"  # hip hop clav, G minor, 80 BPM, 16 beats (MIDI,
                                           # notes start at tick 7680 inside its SMF)


@pytest.fixture(scope="class")
def music_folder_stays_clean():
    """The suite must not leave projects or shells in ~/Music/Logic."""
    folder = os.path.expanduser("~/Music/Logic")
    before = set(os.listdir(folder)) if os.path.isdir(folder) else set()
    yield
    after = set(os.listdir(folder)) if os.path.isdir(folder) else set()
    assert after <= before, f"E2E left new items in {folder}: {sorted(after - before)}"


@pytest.mark.usefixtures("music_folder_stays_clean")
@pytest.mark.gui
@pytest.mark.c3
class TestLoopsE2E:
    """A G-minor hip hop keys loop lands on bar 5 of a G-minor 90 BPM song, on the grid."""

    def _song(self, cli, tmp_path, close_created):
        mid = tmp_path / "loop_song.mid"
        dest = tmp_path / "loop_song.logicx"
        close_created.append(str(dest))
        cli("midi", "create", str(mid), "--notes", LOOP_BASS, "--track-program", "38",
            "--drums", LOOP_BEAT, "--drum-kit", "standard", "--tempo", "90", "--key", "G minor")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        _, saved = cli("project", "save", str(dest))
        assert saved["metadata"]["tempo_bpm"] == 90 and saved["metadata"]["key"] == "G minor"
        return mid

    def test_audio_loop_on_bar_5_is_on_the_grid_and_in_key(self, cli, tmp_path, accessibility,
                                                          close_created):
        mid = self._song(cli, tmp_path, close_created)
        # an instrument track never takes an audio loop, and no track is created for it
        proc, d = cli("sounds", "place", AUDIO_KEYS_LOOP, "--bar", "5", "--track", "1", check=False)
        assert proc.returncode == 1 and d["error_type"] == "LookupError", proc.stdout
        assert len(bridge.logic_track_headers()) == 2

        _, p = cli("sounds", "place", AUDIO_KEYS_LOOP, "--bar", "5", timeout=600)
        assert p["kind"] == "audio" and p["track"] == 3 and p["created_audio_track"]
        assert (p["region"]["start_bar"], p["region"]["end_bar"]) == (5, 7), p["region"]
        assert p["warnings"] == [], p["warnings"]  # same key, tempo followed

        _, v = cli("audio", "verify", "--midi", str(mid), "--out", str(tmp_path / "stems"),
                   "--strict", "--key", "G minor", timeout=900)
        assert v["passed"], v["failures"]
        loop = {c["piece"]: c for c in v["tracks"][2]["checks"]}
        on_grid = loop[f"loop {AUDIO_KEYS_LOOP} @ bar 5"]
        in_key = loop[f"loop {AUDIO_KEYS_LOOP} @ bar 5 key"]
        assert loop[f"loop {AUDIO_KEYS_LOOP} @ bar 5 region"]["passed"]
        # the loop is at the song tempo, so it is matched by its audio (cross-correlation)
        assert on_grid["passed"] and on_grid["method"] == "audio match", on_grid
        assert abs(on_grid["offset_ms"]) <= 40 and on_grid["match"] >= 0.8, on_grid
        assert in_key["scale_share"] >= 0.6, in_key
        assert [c["passed"] for c in v["tracks"][1]["checks"]].count(True) >= 3  # drums still checked
        print(f"\n  loop on grid: {on_grid}\n  key: {in_key}")

        # control: the same render does not pass as F# major
        proc, bad = cli("audio", "verify", "--out", str(tmp_path / "stems2"), "--strict",
                        "--key", "F# major", check=False, timeout=900)
        assert proc.returncode == 4 and any("F# major scale" in f for f in bad["failures"]), proc.stdout

    def test_midi_loop_as_midi_on_bar_5(self, cli, tmp_path, accessibility, close_created):
        mid = self._song(cli, tmp_path, close_created)
        _, p = cli("sounds", "place", MIDI_KEYS_LOOP, "--bar", "5", "--as-midi", timeout=600)
        assert p["kind"] == "midi" and p["track"] == 3 and p["notes"] >= 20
        assert (p["region"]["start_bar"], p["region"]["end_bar"]) == (5, 9), p["region"]
        assert p["patch"] and p["track_name"] == p["patch"], p
        _, v = cli("audio", "verify", "--midi", str(mid), "--out", str(tmp_path / "stems"),
                   "--strict", "--key", "G minor", timeout=900)
        assert v["passed"], v["failures"]
        print(f"\n  MIDI loop with patch {p['patch']!r} ({p['patch_source']}): "
              f"{v['tracks'][2]['checks']}")


# ── Phase C1: sound catalogue on the real installed library ───────────


def _caf_meta(path):
    """Independent read of an Apple Loop's embedded metadata (uuid/info chunk strings)."""
    import re
    import struct
    out = {}
    with open(path, "rb") as f:
        if f.read(8)[:4] != b"caff":
            return None
        while True:
            h = f.read(12)
            if len(h) < 12:
                break
            ctype, size = h[:4], struct.unpack(">q", h[4:])[0]
            if ctype == b"data":
                break
            body = f.read(size) if size < 2_000_000 else b""
            if ctype in (b"uuid", b"info"):
                txt = body.decode("latin-1")
                for m in re.finditer(r"(key type|key signature|genre|category)\x00([^\x00]*)", txt):
                    out[m.group(1)] = m.group(2)
    return out


@pytest.fixture(scope="module")
def real_catalog(tmp_path_factory):
    from cli_anything.logic_pro.core import catalog
    st = catalog.library_status()
    if not (st["patches_ok"] and st["loops_db_ok"] and st["library_ok"]):
        pytest.fail(f"Logic sound library not reachable (hard dependency): {st}")
    db = str(tmp_path_factory.mktemp("catalog") / "catalog.db")
    meta = catalog.build(db_path=db)
    print(f"\n  catalogue: {meta['counts']} in {meta['seconds']} s")
    return catalog, db, meta


@pytest.mark.library
@pytest.mark.c1
class TestCatalogReal:
    def test_covers_the_installed_library(self, real_catalog):
        _, _, meta = real_catalog
        n = meta["counts"]
        # Logic 12.4 library bundle (11.2.2 had 277 kits, 3,066 patches, 29,247 loops)
        assert n["kit"] >= 200 and n["patch"] >= 2000 and n["loop"] >= 24000
        assert n["session_player"] >= 40 and n["pattern"] >= 200 and n["template"] >= 30

    def test_trap_808_kits_are_real_and_complete(self, real_catalog):
        catalog, db, _ = real_catalog
        res = catalog.search("808", types=["kit"], genre="trap", db_path=db)
        names = {r["name"] for r in res["results"]}
        assert {"Roland TR-808", "808 Flex"} <= names, names
        assert all(r["complete"] for r in res["results"])
        for r in res["results"]:
            assert os.path.isdir(r["path"]) and r["path"].endswith(".patch")

    def test_loop_key_matches_the_file_itself(self, real_catalog):
        catalog, db, _ = real_catalog
        res = catalog.search(types=["loop"], genre="hip hop", key="G minor", bpm="80-95", limit=15, db_path=db)
        assert res["total"] >= 10
        checked = 0
        for r in res["results"]:
            meta = _caf_meta(r["path"])
            assert meta is not None, f"not a CAF: {r['path']}"
            if "key signature" in meta:
                assert meta["key signature"] == "G" and meta.get("key type") in ("minor", "both", None), (r, meta)
                checked += 1
            assert 80 <= r["tempo"] <= 95
        assert checked >= 5, "too few loops carried embedded key metadata to cross-check"
        print(f"\n  {checked} loops cross-checked against their own CAF metadata")

    def test_session_player_default_kit_and_pads(self, real_catalog):
        catalog, db, _ = real_catalog
        sp = catalog.info("session_player:Electronic Drummer - Boom Bap", db_path=db)
        # the app's map still names the 11.x path; the catalogue resolves it in the 12 bundle
        assert sp["extra"]["default_patch_mapped"] == "Instrument/Drum Machine/Dusty Fingers.patch"
        assert sp["extra"]["default_patch"] == ("Instrument/Drums & Percussion/Electronic Drums/"
                                                "Dusty Fingers.patch")
        assert sp["extra"]["default_tempo"] == 86
        kit = catalog.info("kit:Instrument/Drums & Percussion/Electronic Drums/Dusty Fingers", db_path=db)
        assert kit["complete"] is True and "Boom Bap" in kit["extra"]["session_player_styles"]
        pads = {p["note"]: p["name"] for p in kit["extra"]["pads"]}
        assert pads[36].startswith("Kick") and pads[38].startswith("Snare") and pads[42].startswith("Hi-Hat")

    def test_incomplete_patch_really_lacks_files(self, real_catalog):
        """Logic 12.4 stalls for minutes on this patch (LOGIC.md hazard 13): 10 of its
        "Big Multi Layer" samples are not in the library bundle."""
        catalog, db, _ = real_catalog
        res = catalog.search("Epic Cloud Formation", types=["patch"], include_incomplete=True, db_path=db)
        patch = next(r for r in res["results"] if r["name"] == "Epic Cloud Formation")
        assert patch["complete"] is False
        assert "Epic Cloud Formation" not in {r["name"] for r in catalog.search(
            "Epic Cloud", types=["patch"], db_path=db)["results"]}
        missing = catalog.info(patch["id"], db_path=db)["extra"].get("missing_files") or []
        assert any("Big Multi Layer C3" in m for m in missing), missing
        bundle = catalog.default_sources().library_link
        folder = os.path.join(bundle, "Samples", "Alchemy Samples", "Synth", "Analog", "Big Multi Layer")
        present = {os.path.splitext(f)[0] for f in os.listdir(folder)}
        assert "Big Multi Layer C3" not in present and "Big Multi Layer C7" in present

    def test_cli_search_subprocess(self, cli):
        _, d = cli("sounds", "search", "boom bap", "--type", "kit", timeout=600)
        # 12.4 has no "Boom Bap" kit; Dusty Fingers is the Boom Bap Session Player's kit
        assert {"Mixed Boom Bap", "Dusty Fingers"} <= {r["name"] for r in d["results"]}


# ── 1.3: channel strips by Logic track number ─────────────────────────


def _channel_rms_db(path) -> list[float]:
    """RMS (dBFS) of each channel of a PCM WAV."""
    import wave

    import numpy as np

    from cli_anything.logic_pro.core import analysis
    with wave.open(str(path), "rb") as w:
        ch, width = w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    x = np.asarray(analysis._pcm_to_float(raw, width, False)).reshape(-1, ch)
    return [round(20 * float(np.log10(max(np.sqrt(np.mean(x[:, c] ** 2)), 1e-12))), 2) for c in range(ch)]


@pytest.mark.gui
@pytest.mark.mix
@pytest.mark.slow
class TestMixE2E:
    """1.3 done-when: `mix set 2 --volume -6 --pan -64` and `mix set 1 --mute` read back from
    Logic, and the render proves them: track 2 alone, hard left (right channel silent)."""

    def test_mix_set_volume_pan_mute_proved_in_the_bounce(self, cli, tmp_path, accessibility,
                                                          close_created):
        mid = tmp_path / "mix.mid"
        dest = tmp_path / "mix.logicx"
        close_created.append(str(dest))
        cli("midi", "create", str(mid), "--notes", "C4:4 E4:4 G4:4 C5:4", "--notes", "C3:4 F3:4 G3:4 C3:4",
            "--track-program", "0", "--track-program", "0", "--tempo", "100")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("project", "save", str(dest))

        _, st = cli("mix", "status")
        assert [t["track"] for t in st["tracks"]] == [1, 2], st
        assert all(t["volume"] == 0.0 and t["pan"] == 0 and not t["mute"] for t in st["tracks"]), st

        _, m = cli("mix", "set", "1", "--mute")
        assert m["verified"] and m["set"]["mute"]["value"] is True, m
        _, centre = cli("audio", "bounce", str(tmp_path / "c" / "mix.wav"), timeout=900)
        _, p = cli("mix", "set", "2", "--pan", "-64", "--volume", "-6")
        assert p["verified"] and p["set"]["pan"]["value"] == -64, p
        assert p["set"]["volume"]["value"] == -6.0, p
        _, left = cli("audio", "bounce", str(tmp_path / "l" / "mix.wav"), timeout=900)

        c_lr, l_lr = _channel_rms_db(centre["output"]), _channel_rms_db(left["output"])
        assert len(c_lr) == 2 and abs(c_lr[0] - c_lr[1]) < 6.0, c_lr   # centred (a stereo piano is not exactly balanced)
        assert l_lr[1] < l_lr[0] - 30, l_lr                                    # hard left: right silent
        _, st2 = cli("mix", "status")
        t1, t2 = st2["tracks"]
        assert t1["mute"] is True and t2["pan"] == -64 and t2["volume"] == -6.0, st2
        cli("mix", "set", "1", "--unmute")
        print(f"\n  L/R RMS centred {c_lr} dBFS; track 2 at -64, -6 dB: {l_lr} dBFS; "
              f"pan turns {p['set']['pan']}")


# ── 1.4: sends and buses ──────────────────────────────────────────────


def _window_rms_db(path, start: float, end: float | None = None) -> float:
    """RMS (dBFS, all channels) of a PCM WAV between ``start`` and ``end`` seconds."""
    import wave

    import numpy as np

    from cli_anything.logic_pro.core import analysis
    with wave.open(str(path), "rb") as w:
        ch, width, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(w.getnframes())
    x = np.asarray(analysis._pcm_to_float(raw, width, False)).reshape(-1, ch)
    seg = x[int(start * sr):None if end is None else int(end * sr)]
    return round(20 * float(np.log10(max(np.sqrt(np.mean(seg ** 2)), 1e-12))), 2)


@pytest.mark.gui
@pytest.mark.sends
@pytest.mark.slow
class TestSendsE2E:
    """1.4 done-when: a reverb bus on the keys, proved by tail energy after note-off in a real
    bounce. One keys track (three short notes, then 13 beats of rest), bounced dry, then with
    `mix send 1 --bus 1 --level 0` and `mix insert "Aux N" ChromaVerb` on the Aux Logic
    created: same take, same range, so the difference after note-off is the send. The range is
    bars 1-3: Logic's bounce range stops at the project end, which is bar 3 for this region."""

    def test_reverb_bus_adds_tail_energy_after_note_off(self, cli, tmp_path, accessibility, close_created):
        mid = tmp_path / "keys.mid"
        dest = tmp_path / "sends.logicx"
        close_created.append(str(dest))
        cli("midi", "create", str(mid), "--notes", "C4:1 E4:1 G4:1 r:13", "--track-program", "0",
            "--tempo", "100")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("project", "save", str(dest))

        _, st = cli("mix", "status", "--no-levels")
        assert [t["track"] for t in st["tracks"]] == [1] and st["tracks"][0]["sends"] == [], st
        auxes_before = [s["lcd_name"] for s in st["other_strips"] if s["lcd_name"].startswith("Aux")]
        _, dry = cli("audio", "bounce", str(tmp_path / "dry" / "keys.wav"), "--start", "1", "--end", "3",
                     timeout=900)

        _, send = cli("mix", "send", "1", "--bus", "1", "--level", "0")
        assert send["verified"] and send["set"]["bus"]["value"] == "Bus 1", send
        assert abs(send["set"]["level"]["value"]) <= send["set"]["level"]["tolerance"], send
        created = send["created_strips"]
        assert len(created) == 1 and created[0].startswith("Aux") and not auxes_before, send
        _, ins = cli("mix", "insert", created[0], "ChromaVerb")
        assert ins["verified"] and ins["plugin"] == "ChromaVerb", ins
        _, wet = cli("audio", "bounce", str(tmp_path / "wet" / "keys.wav"), "--start", "1", "--end", "3",
                     timeout=900)

        _, st2 = cli("mix", "status", "--no-levels")
        keys = st2["tracks"][0]
        assert keys["sends"] and keys["sends"][0]["dest"] == "Bus 1", st2
        aux = next(s for s in st2["other_strips"] if s["lcd_name"] == created[0])
        assert aux["inserts"] and aux["inserts"][0]["slot"] == 1, st2

        # The send raises the level during the notes too (the Aux adds its reverb there), so the
        # proof is relative: after note-off the send must add at least 6 dB more than it adds
        # during the notes. Window: note-off + 0.25 s (past the piano's own release) to + 1.25 s;
        # the default ChromaVerb tail is short (both files are below -95 dBFS by the end).
        off = 3 * 60 / 100                    # the last note ends after 3 beats at 100 BPM
        d_body, w_body = _window_rms_db(dry["output"], 0, off), _window_rms_db(wet["output"], 0, off)
        d_tail = _window_rms_db(dry["output"], off + 0.25, off + 1.25)
        w_tail = _window_rms_db(wet["output"], off + 0.25, off + 1.25)
        print(f"\n  body RMS dry {d_body} / wet {w_body} dBFS (+{w_body - d_body:.1f} dB); tail "
              f"(note-off +0.25..+1.25 s) dry {d_tail} / wet {w_tail} dBFS (+{w_tail - d_tail:.1f} dB); "
              f"send {send['set']}; aux {created[0]} {ins['lcd']}")
        assert w_tail - d_tail >= (w_body - d_body) + 6.0, (d_body, w_body, d_tail, w_tail)


def _band_db(path, lo: float, hi: float) -> float:
    """Power (dB) of a bounce between ``lo`` and ``hi`` Hz (mono mix, whole file)."""
    from cli_anything.logic_pro.core import analysis
    a = analysis.load_audio(str(path))
    return round(analysis._db(analysis._band_power(a.samples, a.sr, lo, hi)), 2)


@pytest.mark.gui
@pytest.mark.fx
@pytest.mark.slow
class TestFxE2E:
    """1.5 done-when: `fx add 1 "Channel EQ"`, and the bounce spectrum shows the EQ change. One
    piano track (Studio Grand: Channel EQ, Compressor, ChromaVerb on inserts 1-3), a new Channel
    EQ on insert 4, bounced flat, then with its high shelf at 1000 Hz cut by 24 dB (set with
    `fx set`, read back with `fx params`): same take, so the change above 2 kHz is the EQ."""

    def test_channel_eq_high_shelf_cut_shows_in_the_spectrum(self, cli, tmp_path, accessibility, close_created):
        mid = tmp_path / "keys.mid"
        dest = tmp_path / "fx.logicx"
        close_created.append(str(dest))
        cli("midi", "create", str(mid), "--notes", "C4:1 E4:1 G4:1 C5:1 r:4", "--track-program", "0",
            "--tempo", "100")
        _, imp = cli("midi", "import", str(mid), "--new-project")
        close_created.append(imp["document"]["path"])
        cli("project", "save", str(dest))

        _, add = cli("fx", "add", "1", "Channel EQ", "--slot", "4")
        assert add["verified"] and add["slot"] == 4, add
        _, flat = cli("audio", "bounce", str(tmp_path / "flat" / "keys.wav"), "--start", "1", "--end", "3",
                      timeout=900)

        # D19: both in one call (one opening; gain on page 1, frequency on page 2, so the walk
        # goes right to find HiShF, then left and right again to set them in order)
        t0 = time.monotonic()
        _, fg = cli("fx", "set", "1", "HiShGa", "-24", "HiShF", "1000", "--slot", "4")
        took = time.monotonic() - t0
        assert fg["verified"] and [x["param"] for x in fg["set"]] == ["HiShGa", "HiShF"], fg
        g, f = fg["set"]
        assert abs(f["number"] - 1000) <= f["tolerance"] and g["number"] == -24.0, fg
        print(f"\n  fx set of 2 parameters in one call: {took:.1f} s")
        _, params = cli("fx", "params", "1", "--slot", "4")
        by = {q["name"]: q["value"] for q in params["params"]}
        assert by["HiShGa"].startswith("-24") and by["Pea1Ga"].startswith("0.0"), by
        _, cut = cli("audio", "bounce", str(tmp_path / "cut" / "keys.wav"), "--start", "1", "--end", "3",
                     timeout=900)

        lo = (_band_db(flat["output"], 60, 400), _band_db(cut["output"], 60, 400))
        hi = (_band_db(flat["output"], 2000, 12000), _band_db(cut["output"], 2000, 12000))
        print(f"\n  60-400 Hz flat {lo[0]} / cut {lo[1]} dB; 2-12 kHz flat {hi[0]} / cut {hi[1]} dB; "
              f"set {f['value']} {g['value']} in {f['turns']}+{g['turns']} turns")
        assert hi[0] - hi[1] >= 12.0, hi          # the shelf: about -24 dB well above 1 kHz
        assert abs(lo[0] - lo[1]) <= 3.0, lo      # the lows stay


@pytest.mark.gui
@pytest.mark.octave
@pytest.mark.slow
class TestOctaveProbeE2E:
    """Probe before placing (2026-12-16): Agile Synth Bass, written C2, sounds two octaves down
    (Hold On To Me: ~16 Hz). The probe plays it in a scratch project and measures -24."""

    def test_agile_synth_bass_measures_two_octaves_down(self, cli, accessibility):
        _, r = cli("sounds", "octave", "Agile Synth Bass", "--role", "bass", timeout=600)
        assert r["shift"] == -24 and r["written"] == 36 and 10 <= r["sounding"] <= 14, r
