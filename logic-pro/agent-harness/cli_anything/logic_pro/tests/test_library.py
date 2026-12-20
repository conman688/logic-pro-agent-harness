"""Unit tests for core/library.py (Phase C2) against a fake Library pane (no Logic)."""

from __future__ import annotations

import re
from unittest import mock

import pytest

from cli_anything.logic_pro.core import library as lib
from cli_anything.logic_pro.core.session import Session

KITS = {
    "Dusty Fingers": {"id": "kit:Instrument/Drum Machine/Dusty Fingers", "type": "kit",
                      "name": "Dusty Fingers", "category": "Instrument/Drum Machine",
                      "complete": True, "extra": {"pads": [{"note": 36}, {"note": 38}]}},
    "Lo-Fi Cassette": {"id": "kit:Instrument/Drum Machine/Lo-Fi Cassette", "type": "kit",
                       "name": "Lo-Fi Cassette", "category": "Instrument/Drum Machine",
                       "complete": False, "extra": {}},
    "Concert Hall": {"id": "patch:Aux/Reverb/Concert Hall", "type": "patch",
                     "name": "Concert Hall", "category": "Aux/Reverb", "complete": True},
    "Dusty Loop": {"id": "loop:x", "type": "loop", "name": "Dusty Loop", "category": None},
    "Hemisphilter": {"id": "patch:Audio/Guitar/Hemisphilter", "type": "patch",
                     "name": "Hemisphilter", "category": "Audio/Guitar", "complete": True},
}

@pytest.fixture(autouse=True)
def _no_track_stacks(monkeypatch):
    """Fake Logic shows no open Track Stack (collapse_track_stacks reads the AX tree)."""
    from cli_anything.logic_pro.utils import macos_bridge
    monkeypatch.setattr(macos_bridge, "collapse_track_stacks", lambda *a, **k: 0)
    monkeypatch.setattr(macos_bridge, "wait_tracks_settled", lambda *a, **k: 0)



class FakeLibrary:
    """Answers the AppleScripts library.py sends, like Logic's Library pane would."""

    def __init__(self, results, shown=True, current="Studio Grand", loads=True):
        self.results, self.shown, self.current, self.loads = results, shown, current, loads
        self.query, self.rows, self.selected = "", [], []

    def __call__(self, script, timeout=30.0):
        if script == lib._STATE_SCRIPT:
            if not self.shown:
                return "HIDDEN"
            return lib._FIELD_SEP.join(["SHOWN", self.current or "", self.query])
        if script == lib._COUNT_SCRIPT:
            return str(len(self.rows))
        if script == lib._NAMES_SCRIPT:
            return "\n".join(self.rows)
        if "set value of f to" in script:
            self.query = re.search(r'set value of f to "((?:[^"\\]|\\.)*)"', script).group(1)
            self.rows = list(self.results.get(self.query, [])) if self.query else []
            return self.query
        if "set selected of r to true" in script:
            index = int(re.search(r"set r to row (\d+)", script).group(1))
            name = re.search(r'is not "((?:[^"\\]|\\.)*)"', script).group(1)
            if self.rows[index - 1] != name:
                return "moved"
            self.selected.append(index)
            if self.loads:
                self.current = name
            return "ok"
        raise AssertionError(f"unexpected script:\n{script}")


@pytest.fixture
def env(tmp_path):
    session = Session(str(tmp_path / "s.json"))
    headers = [{"index": 1, "name": "Pulse Bass"}, {"index": 2, "name": "Dusty Fingers"}]

    def run(fake):
        patches = [
            mock.patch.object(lib.bridge, "run_applescript", side_effect=fake),
            mock.patch.object(lib.catalog, "info", side_effect=_info),
            mock.patch.object(lib.project_mod, "_require_document", return_value={}),
            mock.patch.object(lib.bridge, "logic_track_headers", return_value=headers),
            mock.patch.object(lib.tracks_mod, "_select", return_value=headers[1]),
            mock.patch.object(lib.bridge, "require_no_alert"),
            mock.patch.object(lib.bridge, "activate_logic"),
            mock.patch.object(lib.bridge, "send_keystroke",
                              side_effect=lambda k: setattr(fake, "shown", True)),
            mock.patch.object(lib.time, "sleep"),
        ]
        for p in patches:
            p.start()
        return patches

    started: list = []
    yield session, lambda fake: started.extend(run(fake))
    for p in started:
        p.stop()


def _info(item):
    for rec in KITS.values():
        if item in (rec["id"], rec["name"]):
            return dict(rec)
    raise LookupError(item)


DUSTY_ROWS = ["Tom Low - Dusty Fingers", "Snare 1 - Dusty Fingers", "Dusty Fingers",
              "Clap 1 - Dusty Fingers"]


class TestLoadSound:
    def test_loads_exact_row_and_reads_back(self, env):
        session, start = env
        fake = FakeLibrary({"Dusty Fingers": DUSTY_ROWS})
        start(fake)
        out = lib.load_sound(session, "Dusty Fingers", track=2)
        assert fake.selected == [3]  # the exact-name row, not a kit piece
        assert out["loaded"] == "Dusty Fingers" and out["previous"] == "Studio Grand"
        assert out["track"] == 2 and out["track_name"] == "Dusty Fingers"
        assert out["pads"] == [{"note": 36}, {"note": 38}]
        assert out["library_shown_by_harness"] is False and out["warnings"] == []
        assert fake.query == ""  # search cleared afterwards
        assert session.state["dirty"] is True

    def test_shows_hidden_library_first(self, env):
        session, start = env
        fake = FakeLibrary({"Dusty Fingers": DUSTY_ROWS}, shown=False)
        start(fake)
        out = lib.load_sound(session, "Dusty Fingers", track=2)
        assert out["library_shown_by_harness"] is True and fake.shown

    def test_wrong_track_type_lists_rows_and_hint(self, env):
        session, start = env
        start(FakeLibrary({}))
        with pytest.raises(LookupError, match="need an audio track"):
            lib.load_sound(session, "Hemisphilter", track=1)

    def test_duplicate_rows_warn(self, env):
        session, start = env
        start(FakeLibrary({"Dusty Fingers": ["Dusty Fingers", "Dusty Fingers"]}))
        out = lib.load_sound(session, "Dusty Fingers", track=2)
        assert any("2 rows" in w for w in out["warnings"])

    def test_no_selected_track_needs_track_option(self, env):
        session, start = env
        start(FakeLibrary({"Dusty Fingers": DUSTY_ROWS}, current=None))
        with pytest.raises(RuntimeError, match="--track"):
            lib.load_sound(session, "Dusty Fingers")

    def test_load_that_never_lands_times_out(self, env):
        session, start = env
        start(FakeLibrary({"Dusty Fingers": DUSTY_ROWS}, loads=False))
        with mock.patch.object(lib.bridge, "wait_until", side_effect=TimeoutError("no load")):
            with pytest.raises(TimeoutError):
                lib.load_sound(session, "Dusty Fingers", track=2)

    def test_incomplete_kit_refused_unless_allowed(self, env):
        session, start = env
        start(FakeLibrary({"Lo-Fi Cassette": ["Lo-Fi Cassette"]}))
        with pytest.raises(RuntimeError, match="--allow-incomplete"):
            lib.load_sound(session, "Lo-Fi Cassette", track=2)
        out = lib.load_sound(session, "Lo-Fi Cassette", track=2, allow_incomplete=True)
        assert out["loaded"] == "Lo-Fi Cassette" and out["warnings"]

    @pytest.mark.parametrize("item,match", [("Concert Hall", "not a track patch"),
                                            ("Dusty Loop", "audio import")])
    def test_non_track_sounds_refused(self, env, item, match):
        session, start = env
        start(FakeLibrary({}))
        with pytest.raises(ValueError, match=match):
            lib.load_sound(session, item, track=1)


class TestResolve:
    def test_ambiguous_name_prefers_loadable(self):
        ambiguous = {"ambiguous": True, "matches": [
            {"id": "loop:Harp", "type": "loop"},
            {"id": "patch:Instrument/Harp", "type": "patch"},
            {"id": "patch:Audio/Harp", "type": "patch"}]}
        full = {"id": "patch:Instrument/Harp", "type": "patch", "name": "Harp",
                "category": "Instrument/Orchestral"}
        with mock.patch.object(lib.catalog, "info", side_effect=[ambiguous, full]):
            rec = lib.resolve_sound("Harp")
        assert rec["id"] == "patch:Instrument/Harp"
        assert rec["same_name"] == ["patch:Audio/Harp"]

    def test_search_refuses_huge_result_lists(self):
        fake = FakeLibrary({"a": ["x"] * (lib.MAX_ROWS + 1)})
        with mock.patch.object(lib.bridge, "run_applescript", side_effect=fake), \
                mock.patch.object(lib.time, "sleep"):
            with pytest.raises(RuntimeError, match="too many"):
                lib.search_library("a")


def test_library_state_waits_for_the_tracks_window():
    """Logic 12.4 can list no AX windows for a while after a project opens."""
    from unittest import mock
    from cli_anything.logic_pro.core import library
    from cli_anything.logic_pro.utils import macos_bridge as bridge
    answers = iter([bridge.AppleScriptError("Logic has no Tracks window open (-2700)", -2700),
                    "HIDDEN"])

    def run(*a, **k):
        r = next(answers)
        if isinstance(r, Exception):
            raise r
        return r
    with mock.patch.object(bridge, "run_applescript", side_effect=run), mock.patch("time.sleep"), \
            mock.patch.object(bridge, "activate_logic") as activate:
        assert library.library_state() == {"shown": False, "current": None, "query": None}
    activate.assert_called_once()
