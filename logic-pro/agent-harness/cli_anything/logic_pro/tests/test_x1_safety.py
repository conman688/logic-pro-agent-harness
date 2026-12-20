"""X1 adversarial review (Codex, 2026-12-16), safety findings: each test reproduces a finding
before its fix."""
import pytest

from cli_anything.logic_pro.core import project as project_mod
from cli_anything.logic_pro.core.session import Session
from cli_anything.logic_pro.tests.test_song import spec as _spec
from cli_anything.logic_pro.core import octave as _octave

_REAL_MEASURE = _octave.measure      # conftest stubs it per test; captured at import


def _docs(monkeypatch, docs):
    monkeypatch.setattr(project_mod, "list_documents", lambda: [dict(d) for d in docs])
    closed = []
    monkeypatch.setattr(project_mod, "_close_document",
                        lambda doc, save=False, timeout=120.0: closed.append((doc["path"], save)))
    return closed


A = "/tmp/x1/a.logicx"
B = "/tmp/x1/b.logicx"


class TestC1Close:
    """C1: a stale session path fell back to the first document, and a plain close skipped the
    dirty check, so `project close` could discard another project's unsaved work."""

    def test_a_stale_session_path_closes_nothing(self, monkeypatch, tmp_path):
        closed = _docs(monkeypatch, [{"index": 1, "name": "b.logicx", "path": B, "modified": True}])
        s = Session(str(tmp_path / "s.json"))
        s.update("open a", project_path=A)
        with pytest.raises(RuntimeError, match="no longer open"):
            project_mod.close_project(s)
        assert closed == []

    def test_a_dirty_document_is_not_closed_by_default(self, monkeypatch, tmp_path):
        closed = _docs(monkeypatch, [{"index": 1, "name": "a.logicx", "path": A, "modified": True}])
        s = Session(str(tmp_path / "s.json"))
        s.update("open a", project_path=A)
        with pytest.raises(RuntimeError, match="unsaved"):
            project_mod.close_project(s)
        assert closed == []

    def test_discard_and_save_are_explicit(self, monkeypatch, tmp_path):
        closed = _docs(monkeypatch, [{"index": 1, "name": "a.logicx", "path": A, "modified": True}])
        s = Session(str(tmp_path / "s.json"))
        s.update("open a", project_path=A)
        project_mod.close_project(s, discard=True)
        assert closed == [(A, False)]

    def test_a_clean_document_closes(self, monkeypatch, tmp_path):
        closed = _docs(monkeypatch, [{"index": 1, "name": "a.logicx", "path": A, "modified": False}])
        s = Session(str(tmp_path / "s.json"))
        s.update("open a", project_path=A)
        project_mod.close_project(s)
        assert closed == [(A, False)] and s.state.get("project_path") is None

    def test_no_session_project_and_two_documents_is_ambiguous(self, monkeypatch, tmp_path):
        closed = _docs(monkeypatch, [{"index": 1, "name": "a.logicx", "path": A, "modified": False},
                                     {"index": 2, "name": "b.logicx", "path": B, "modified": False}])
        with pytest.raises(RuntimeError, match="which"):
            project_mod.close_project(Session(str(tmp_path / "s.json")))
        assert closed == []

    def test_a_scratch_close_is_bound_to_its_path(self, monkeypatch, tmp_path):
        closed = _docs(monkeypatch, [{"index": 1, "name": "b.logicx", "path": B, "modified": True}])
        s = Session(str(tmp_path / "s.json"))
        with pytest.raises(RuntimeError, match="not open"):
            project_mod.close_project(s, discard=True, path=A)
        assert closed == []


class TestC2BuildFolder:
    """C2: a reused --out folder had its song.yaml, MIDI and report overwritten before the build."""

    def test_a_folder_with_files_is_refused_before_anything(self, tmp_path, monkeypatch):
        from cli_anything.logic_pro.core import song
        out = tmp_path / "old"
        out.mkdir()
        (out / "song.yaml").write_text("mine")
        (out / "report.json").write_text("mine")
        monkeypatch.setattr(project_mod, "list_documents",
                            lambda: pytest.fail("Logic was asked before the refusal"))
        spec = _spec()
        with pytest.raises(FileExistsError, match="not empty"):
            song.build(None, spec, str(out))
        assert (out / "song.yaml").read_text() == "mine"
        assert (out / "report.json").read_text() == "mine"
        assert sorted(p.name for p in out.iterdir()) == ["report.json", "song.yaml"]

    def test_a_symlink_to_a_full_folder_is_refused(self, tmp_path, monkeypatch):
        from cli_anything.logic_pro.core import song
        real = tmp_path / "real"
        real.mkdir()
        (real / "x.mid").write_text("mine")
        (tmp_path / "alias").symlink_to(real)
        monkeypatch.setattr(project_mod, "list_documents", lambda: [])
        with pytest.raises(FileExistsError):
            song.build(None, _spec(), str(tmp_path / "alias"))
        assert (real / "x.mid").read_text() == "mine"


class TestC3RenderTmp:
    """C3: render wrote through ``x.mid.tmp`` (someone else's file) and published without the
    no-overwrite check holding at the moment of publication."""

    def test_a_foreign_tmp_file_survives(self, tmp_path):
        from cli_anything.logic_pro.core import song
        out = tmp_path / "x.mid"
        (tmp_path / "x.mid.tmp").write_bytes(b"sentinel")
        song.render(_spec(), str(out))
        assert (tmp_path / "x.mid.tmp").read_bytes() == b"sentinel"
        assert out.stat().st_size > 0

    def test_no_overwrite_holds_when_the_file_appears_during_the_render(self, tmp_path, monkeypatch):
        from cli_anything.logic_pro.core import midi, song
        out = tmp_path / "x.mid"
        real = midi.build_midi

        def racing(*a, **k):
            out.write_bytes(b"other writer")
            return real(*a, **k)
        monkeypatch.setattr(song, "build_midi", racing)
        with pytest.raises(FileExistsError):
            song.render(_spec(), str(out))
        assert out.read_bytes() == b"other writer"
        assert [p.name for p in tmp_path.iterdir()] == ["x.mid"]


class TestC4Position:
    """C4: `transport position` sent key code 44 with no document open (hazard 16)."""

    def test_the_document_check_comes_before_any_key(self, monkeypatch):
        from cli_anything.logic_pro.core import transport
        from cli_anything.logic_pro.utils import macos_bridge as bridge
        scripts = []
        monkeypatch.setattr(transport, "_wait_goto_window_closed", lambda: None)
        monkeypatch.setattr(bridge, "run_applescript",
                            lambda s, **k: scripts.append(s) or "1 1 1 1\n00:00:00:00.00\n")
        monkeypatch.setattr(transport, "parse_position_fields", lambda v: {})
        transport.read_position()
        (script,) = scripts
        assert "count documents" in script
        assert script.index("count documents") < script.index("key code")

    def test_escape_goes_only_to_the_go_to_window(self, monkeypatch):
        from cli_anything.logic_pro.core import transport
        from cli_anything.logic_pro.utils import macos_bridge as bridge
        scripts = []
        monkeypatch.setattr(transport, "_wait_goto_window_closed", lambda: None)
        monkeypatch.setattr(bridge, "run_applescript", lambda s, **k: scripts.append(s) or "")
        monkeypatch.setattr(transport, "parse_position_fields", lambda v: {})
        transport.read_position()
        assert (f'if (name of front window) is "{transport.GOTO_WINDOW}" then key code 53'
                in scripts[0])
        assert scripts[0].count("key code 53") == 1


class TestC5MenuGuard:
    """C5: Import Audio and Export All Tracks pressed menu items with check_enabled=False."""

    def test_export_presses_a_checked_item_and_recovers_a_stale_menu(self, tmp_path, monkeypatch):
        from cli_anything.logic_pro.core import audio
        from cli_anything.logic_pro.utils import macos_bridge as bridge
        pressed = []
        monkeypatch.setattr(project_mod, "_require_document", lambda s: {})
        monkeypatch.setattr(bridge, "require_no_alert", lambda: None)
        monkeypatch.setattr(bridge, "trigger_menu",
                            lambda *a, **k: pytest.fail(f"unchecked press {a} {k}"))
        monkeypatch.setattr(project_mod, "trigger_menu_recovering",
                            lambda s, *path: pressed.append(path) or "menu")
        monkeypatch.setattr(bridge, "wait_for_panel", lambda *a, **k: (_ for _ in ()).throw(
            bridge.MenuItemDisabledError("stop here")))
        monkeypatch.setattr(audio, "_dismiss_late_export_panel", lambda: None)
        with pytest.raises(bridge.MenuItemDisabledError):
            audio.export_stems(None, str(tmp_path / "stems"))
        assert pressed == [("File", "Export", "All Tracks as Audio Files…")]

    def test_import_sends_the_key_command_once_and_no_unchecked_press(self, monkeypatch):
        from cli_anything.logic_pro.core import audio
        from cli_anything.logic_pro.utils import macos_bridge as bridge
        keys = []
        monkeypatch.setattr(bridge, "trigger_menu",
                            lambda *a, **k: pytest.fail(f"unchecked press {a} {k}"))
        monkeypatch.setattr(bridge, "activate_logic", lambda: None)
        monkeypatch.setattr(bridge, "send_keystroke", lambda c, m: keys.append((c, tuple(m))))
        monkeypatch.setattr(bridge, "wait_for_panel", lambda *a, **k: "Open File")
        assert audio._open_audio_import_panel() == "Open File"
        assert keys == [("i", ("command", "shift"))]


class TestC6LatePanel:
    """C6: an Export panel that came after the 10 s wait was left open while the scratch project
    was closed under it."""

    def _setup(self, tmp_path, monkeypatch, panel_waits):
        from cli_anything.logic_pro.core import audio
        from cli_anything.logic_pro.utils import macos_bridge as bridge
        scripts = []
        monkeypatch.setattr(project_mod, "_require_document", lambda s: {})
        monkeypatch.setattr(bridge, "require_no_alert", lambda: None)
        monkeypatch.setattr(project_mod, "trigger_menu_recovering", lambda s, *p: "menu")
        waits = iter(panel_waits)

        def wait(*a, **k):
            r = next(waits)
            if isinstance(r, Exception):
                raise r
            return r
        monkeypatch.setattr(bridge, "wait_for_panel", wait)
        monkeypatch.setattr(bridge, "run_applescript", lambda s, **k: scripts.append(s) or "")
        monkeypatch.setattr(bridge, "wait_until", lambda f, *a, **k: f() or True)
        monkeypatch.setattr(audio, "_export_settings", lambda: {"file_type": "WAVE"})
        return audio, bridge, scripts

    def test_a_panel_that_comes_after_the_timeout_is_cancelled(self, tmp_path, monkeypatch):
        audio, bridge, scripts = self._setup(tmp_path, monkeypatch,
                                             [RuntimeError("no panel in 10 s"), "Open"])
        with pytest.raises(RuntimeError, match="no panel"):
            audio.export_stems(None, str(tmp_path / "stems"))
        assert any('click button "Cancel"' in s for s in scripts)

    def test_a_failed_fill_cancels_the_panel(self, tmp_path, monkeypatch):
        audio, bridge, scripts = self._setup(tmp_path, monkeypatch, ["Open", "Open"])
        monkeypatch.setattr(bridge, "fill_file_panel",
                            lambda *a, **k: (_ for _ in ()).throw(TimeoutError("sheet")))
        with pytest.raises(TimeoutError):
            audio.export_stems(None, str(tmp_path / "stems"))
        assert any('click button "Cancel"' in s for s in scripts)

    def test_a_document_is_not_closed_under_an_open_panel(self, monkeypatch):
        from cli_anything.logic_pro.utils import macos_bridge as bridge
        scripts = []
        monkeypatch.setattr(bridge, "open_dialog", lambda: "Open")
        monkeypatch.setattr(bridge, "run_applescript", lambda s, **k: scripts.append(s) or "")
        with pytest.raises(RuntimeError, match="panel"):
            project_mod._close_document({"index": 1, "name": "a.logicx", "path": A})
        assert not any("close document" in s for s in scripts)


class TestC7SafetyErrorsStop:
    """C7: the octave probe and the patch fallback turned a locked screen, a Logic alert or a
    failed scratch close into a warning and went on driving Logic."""

    SPEC = {"parts": [{"name": "Keys", "role": "keys", "sound": "Unmeasured Keys"}]}

    @pytest.mark.parametrize("exc", ["ScreenLockedError", "LogicAlertError", "NoDocumentError",
                                     "StaleMenusError"])
    def test_prepare_stops_on_a_safety_error(self, exc):
        import copy
        from cli_anything.logic_pro.core import octave
        from cli_anything.logic_pro.utils import macos_bridge as bridge
        calls = []

        def measure(sound, role):
            calls.append(sound)
            raise getattr(bridge, exc)("x")
        spec = copy.deepcopy(self.SPEC)
        spec["parts"].append({"name": "Pad", "role": "pad", "sound": "Unmeasured Pad"})
        with pytest.raises(getattr(bridge, exc)):
            octave.prepare(spec, measure, known=lambda s: None)
        assert calls == ["Unmeasured Keys"]

    def test_prepare_stops_when_the_scratch_close_failed(self):
        import copy
        from cli_anything.logic_pro.core import octave

        def measure(sound, role):
            raise octave.ProbeCleanupError("close failed")
        with pytest.raises(octave.ProbeCleanupError):
            octave.prepare(copy.deepcopy(self.SPEC), measure, known=lambda s: None)

    def test_an_acoustic_miss_is_still_a_warning(self):
        import copy
        from cli_anything.logic_pro.core import octave

        def measure(sound, role):
            raise RuntimeError("no stem")
        w = octave.prepare(copy.deepcopy(self.SPEC), measure, known=lambda s: None)
        assert len(w) == 1 and "could not be measured" in w[0]

    def test_measure_reports_a_failed_close_as_cleanup(self, tmp_path, monkeypatch):
        from cli_anything.logic_pro.core import midi as midi_mod
        from cli_anything.logic_pro.core import octave
        monkeypatch.setattr(octave, "cache_path", lambda: tmp_path / "sound_shifts.json")
        monkeypatch.setattr(project_mod, "list_documents", lambda: [])
        monkeypatch.setattr(midi_mod, "import_midi", lambda *a, **k: None)
        monkeypatch.setattr(project_mod, "save_project",
                            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("save failed")))
        monkeypatch.setattr(project_mod, "close_project",
                            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("close failed")))
        with pytest.raises(octave.ProbeCleanupError):
            _REAL_MEASURE(None, "Unmeasured Keys", "keys")

    def test_the_patch_fallback_stops_on_a_locked_screen(self, tmp_path):
        from cli_anything.logic_pro.tests.test_song import FakeLogic, run_build
        from cli_anything.logic_pro.utils import macos_bridge as bridge
        fake = FakeLogic()

        def load(session, sound, track):
            fake.calls.append(("load", (sound, track), {}))
            raise bridge.ScreenLockedError("locked")
        fake.load = load
        with pytest.raises(bridge.ScreenLockedError):
            run_build(tmp_path, fake)
        assert len([c for c in fake.calls if c[0] == "load"]) == 1     # no second sound tried


class TestC19SessionLock:
    """C19: two sessions' updates: the later save wrote its stale snapshot over the other's."""

    def test_two_sessions_keep_both_updates(self, tmp_path):
        p = str(tmp_path / "s.json")
        x, y = Session(p), Session(p)
        x.update("a", project_name="New", project_path="/tmp/new.logicx")
        y.update("b", position="2 1 1 1", loops=[{"track": 3}])
        z = Session(p)
        assert z.state["project_name"] == "New" and z.state["project_path"] == "/tmp/new.logicx"
        assert z.state["position"] == "2 1 1 1" and z.state["loops"] == [{"track": 3}]
        assert [e["label"] for e in z.undo_stack] == ["a", "b"]

    def test_a_reader_never_sees_a_half_written_file(self, tmp_path, monkeypatch):
        import json as _json
        p = tmp_path / "s.json"
        x = Session(str(p))
        x.update("a", project_name="One")
        seen = []
        real_dump = _json.dump

        def dump_and_peek(data, f, **kw):
            seen.append(Session(str(p)))     # a reader in the middle of the write
            return real_dump(data, f, **kw)
        monkeypatch.setattr(_json, "dump", dump_and_peek)
        x.update("b", project_name="Two")
        monkeypatch.setattr(_json, "dump", real_dump)
        assert seen and seen[0].warning is None and seen[0].state["project_name"] == "One"
        assert not list(tmp_path.glob("s.json.corrupt-*"))


class _Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, dt):
        self.now += dt


class _Port:
    name = "fake"

    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True

    def send(self, *a):
        pass


class _Lcd:
    """Row 1 shows Logic's transient text for ``transient`` pumps, then strip names."""

    def __init__(self, transient, mode="PN"):
        self.transient, self.mode = transient, mode

    def assignment(self):
        return self.mode

    def lcd_rows(self):
        return ("Pan/Surround parameter: -" if self.transient > 0 else "Piano  Bass", "")


def _mcu_bridge(lcd):
    from cli_anything.logic_pro.core import mcu
    b = mcu.McuBridge(port=_Port())
    b._time = _Clock()
    b.state = lcd

    def pump(seconds=0.2):
        b._time.now += seconds
        lcd.transient -= 1
    b.pump = pump
    return b


class TestC8Teardown:
    """C8: with the digits already "PN" the teardown returned at once, during Logic's transient
    "Pan/Surround parameter" text, and a timed-out wait closed the port anyway (hazard 19)."""

    def test_pan_mode_already_set_still_waits_for_the_names(self):
        lcd = _Lcd(transient=5)
        _mcu_bridge(lcd).ensure_pan_mode()
        assert lcd.transient <= 0

    def test_a_wait_that_never_ends_is_not_success(self):
        b = _mcu_bridge(_Lcd(transient=10 ** 6))
        with pytest.raises(RuntimeError, match="names"):
            b.ensure_pan_mode()

    def test_leave_on_timeout_waits_longer_warns_and_delays_the_next_connection(self, tmp_path,
                                                                                monkeypatch):
        from cli_anything.logic_pro.core import mcu, mix
        monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path))
        b = _mcu_bridge(_Lcd(transient=10 ** 6))
        b._owns_port = True
        warning = mix._leave(b)
        assert b.port.closed and warning and "restore" in warning
        assert b._time.now >= mcu.LEAVE_RECOVERY
        last = float(mcu._close_marker().read_text())
        import time as _t
        assert last > _t.time() + mcu.PORT_GAP      # the next connection waits the extra gap


class TestC9OneOwner:
    """C9: two sessions read the same old close time and both opened the surface's port."""

    def test_a_second_owner_waits_and_then_gives_up(self, tmp_path, monkeypatch):
        from cli_anything.logic_pro.core import mcu
        monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path))
        monkeypatch.setattr(mcu, "PORT_GAP", 0.0)
        monkeypatch.setattr(mcu, "OWNER_WAIT", 0.3)
        ports = []
        monkeypatch.setattr(mcu.McuBridge, "_new_port",
                            staticmethod(lambda name: ports.append(_Port()) or ports[-1]))
        first = mcu.McuBridge()
        with pytest.raises(mcu.SurfaceBusyError):
            mcu.McuBridge()
        assert len(ports) == 1
        first.close()
        second = mcu.McuBridge()
        assert len(ports) == 2
        second.close()

    def test_the_owner_is_released_when_the_port_cannot_open(self, tmp_path, monkeypatch):
        from cli_anything.logic_pro.core import mcu
        monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path))
        monkeypatch.setattr(mcu, "PORT_GAP", 0.0)
        monkeypatch.setattr(mcu, "OWNER_WAIT", 0.3)

        def broken(name):
            raise OSError("no CoreMIDI")
        monkeypatch.setattr(mcu.McuBridge, "_new_port", staticmethod(broken))
        with pytest.raises(OSError):
            mcu.McuBridge()
        monkeypatch.setattr(mcu.McuBridge, "_new_port", staticmethod(lambda name: _Port()))
        mcu.McuBridge().close()
