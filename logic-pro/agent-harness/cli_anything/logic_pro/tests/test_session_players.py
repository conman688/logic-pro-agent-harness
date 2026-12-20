"""D3: Session Player tracks (Logic faked) and Session Player regions in the AX readback."""

from __future__ import annotations

import pytest

from cli_anything.logic_pro.core import tracks
from cli_anything.logic_pro.utils import macos_bridge as bridge

# measured on Logic 12.4 (2026-12-10): a Bass Player track's region and a converted copy
RAW = (
    "LANE\tTrack 1 “Simple Foundation”\n"
    "REGION\tBass Player - Pop Songwriter\tRegion starts at 1 bar  and ends at 9 bars , Session "
    "Player region. A realistic session player performance that you can edit in the Session "
    "Player Editor. \t8 bars \ttrue\n"
    "LANE\tTrack 2 “Studio Grand”\n"
    "REGION\tTrack 1\tRegion starts at 1 bar  and ends at 9 bars , MIDI region. Contains MIDI "
    "note and controller events. \t8 bars \tfalse\n"
)


def test_session_player_region_kind_and_bars():
    lanes = bridge.parse_regions(RAW)
    sp = lanes[0]["regions"][0]
    assert sp["kind"] == "session_player" and (sp["start_bar"], sp["end_bar"]) == (1, 9)
    assert lanes[1]["regions"][0]["kind"] == "midi"


class FakeSheet:
    def __init__(self, checked=1):
        self.calls = []
        self.checked = checked
        self.headers = [{"name": "Studio Grand", "index": 1}]

    def install(self, monkeypatch):
        monkeypatch.setattr(tracks.project_mod, "_require_document", lambda s: {})
        monkeypatch.setattr(tracks, "ensure_menu_enabled", lambda *a: None)
        monkeypatch.setattr(tracks.bridge, "trigger_menu", lambda *a, **k: self.calls.append(("menu", a)))
        monkeypatch.setattr(tracks, "_sheet", self.sheet)
        monkeypatch.setattr(tracks.bridge, "logic_track_headers", lambda: list(self.headers))
        monkeypatch.setattr(tracks.time, "sleep", lambda s: None)

    def sheet(self, op, arg=None):
        self.calls.append((op, arg))
        if op == "open":
            return True
        if op == "details":
            return {"style_label": "Bass Player Style:", "style": "Pop Songwriter",
                    "default_chords": self.checked}
        if op == "create":
            self.headers.insert(0, {"name": "Simple Foundation", "index": 1})
            self.headers[1]["index"] = 2
        return None


@pytest.mark.parametrize("player,radio", [("drummer", 5), ("bass", 6), ("keyboard", 7)])
def test_add_session_player_presses_the_right_card(monkeypatch, player, radio):
    fake = FakeSheet()
    fake.install(monkeypatch)
    session = type("S", (), {"state": {"tracks": []}, "update": lambda self, *a, **k: None})()
    out = tracks.add_session_player(session, player)
    assert ("menu", ("Track", "New Session Player SI Track…")) in fake.calls
    assert ("radio", radio) in fake.calls
    assert out["track"]["name"] == "Simple Foundation" and out["track"]["logic_index"] == 1


def test_default_chord_progression_is_switched_off_unless_asked(monkeypatch):
    fake = FakeSheet(checked=1)
    fake.install(monkeypatch)
    session = type("S", (), {"state": {"tracks": []}, "update": lambda self, *a, **k: None})()
    out = tracks.add_session_player(session, "bass")
    assert ("set_default_chords", False) in fake.calls and out["follows"] == "chord track"
    fake = FakeSheet(checked=0)
    fake.install(monkeypatch)
    out = tracks.add_session_player(session, "bass", default_chords=True)
    assert ("set_default_chords", True) in fake.calls and out["follows"] == "default progression"


def test_bad_player(monkeypatch):
    with pytest.raises(ValueError, match="drummer"):
        tracks.add_session_player(object(), "tuba")


def test_window_briefly_missing_after_create_is_waited_out(monkeypatch):
    fake = FakeSheet()
    fake.install(monkeypatch)
    calls = {"n": 0}

    def headers():
        calls["n"] += 1
        if calls["n"] == 2:        # first read after Create: the Tracks window is not found
            raise PermissionError("Can't get window 1 ... Invalid index. (-1719)")
        return list(fake.headers)
    monkeypatch.setattr(tracks.bridge, "logic_track_headers", headers)
    session = type("S", (), {"state": {"tracks": []}, "update": lambda self, *a, **k: None})()
    out = tracks.add_session_player(session, "bass")
    assert out["track"]["name"] == "Simple Foundation" and calls["n"] >= 3


def test_logic_busy_loading_the_new_kit_is_waited_out(monkeypatch):
    # Drummer Modern House on 12.4: after Create, Logic's main thread blocks while the kit loads
    # and the header read raised LogicBusyError at 3.5 s (house failed twice, 2026-12-11)
    fake = FakeSheet()
    fake.install(monkeypatch)
    calls = {"n": 0, "waited": 0}

    def headers():
        calls["n"] += 1
        if calls["n"] == 2:
            raise bridge.LogicBusyError("Logic is busy")
        return list(fake.headers)
    monkeypatch.setattr(tracks.bridge, "logic_track_headers", headers)
    monkeypatch.setattr(tracks.bridge, "wait_logic_responsive",
                        lambda *a, **k: calls.__setitem__("waited", calls["waited"] + 1) or 90.0)
    session = type("S", (), {"state": {"tracks": []}, "update": lambda self, *a, **k: None})()
    out = tracks.add_session_player(session, "drummer")
    assert out["track"]["name"] == "Simple Foundation" and calls["waited"] == 1


# measured on Logic 12.4 (2026-12-10): the Chord Track after Analyze Chords + Apply Region
# Chords to Chord Track on a 4-bar Am F C G region ("Tracks time ruler" > "Chords" group)
CHORDS_RAW = (
    "GROUP\tchord group a minor, f major, c major, g major\tChord group starts at: 1 bar , a minor "
    "1 bar , f major 2 bars , c major 3 bars , g major 3 bars 4 beats 4 divisions 240 ticks \n"
)


def test_parse_chord_track_names_roots_and_bars():
    chords = bridge.parse_chord_track(CHORDS_RAW)
    assert [c["name"] for c in chords] == ["a minor", "f major", "c major", "g major"]
    assert [c["root"] for c in chords] == ["A", "F", "C", "G"]
    assert [c["quality"] for c in chords] == ["minor", "major", "major", "major"]
    assert [c["start_beats"] for c in chords[:3]] == [0.0, 4.0, 8.0]
    # Logic places the last chord one tick before bar 4; bars are rounded to the 1/16 grid
    assert chords[3]["start_beats"] == pytest.approx(12 - 1 / 960)
    assert [c["bar"] for c in chords] == [1, 2, 3, 4]


def test_parse_chord_track_empty_and_accidentals():
    assert bridge.parse_chord_track("") == []
    raw = ("GROUP\tchord group c sharp minor, b flat major\tChord group starts at: 5 bars , "
           "c sharp minor 5 bars , b flat major 6 bars 3 beats \n")
    chords = bridge.parse_chord_track(raw)
    assert [(c["root"], c["quality"], c["bar"]) for c in chords] == [("C#", "minor", 5), ("Bb", "major", None)]
    assert chords[1]["start_beats"] == 22.0


class FakeChordLogic:
    """Logic with the Chord Track keys: a region selection, two key commands, a readback."""

    def __init__(self, filled=True, regions=None):
        self.keys, self.filled = [], filled
        self.regions = regions if regions is not None else [
            {"index": 1, "regions": [{"kind": "midi", "selected": True}]}]

    def install(self, monkeypatch):
        monkeypatch.setattr(tracks.project_mod, "_require_document", lambda s: {"name": "x"})
        monkeypatch.setattr(tracks, "select_track", lambda s, i: {"track": {"index": i}})
        monkeypatch.setattr(tracks.bridge, "logic_regions", lambda: self.regions)
        monkeypatch.setattr(tracks.bridge, "send_shortcut",
                            lambda code, mods=None, **k: self.keys.append((code, tuple(mods or ()))))
        monkeypatch.setattr(tracks.bridge, "logic_chord_track",
                            lambda: bridge.parse_chord_track(CHORDS_RAW) if self.filled and len(self.keys) >= 2 else [])
        monkeypatch.setattr(tracks.time, "sleep", lambda s: None)


def test_fill_chord_track_sends_analyze_then_apply(monkeypatch):
    fake = FakeChordLogic()
    fake.install(monkeypatch)
    session = type("S", (), {"state": {}, "update": lambda self, *a, **k: None})()
    out = tracks.fill_chord_track(session, 1)
    mods = ("control", "option", "shift", "command")
    assert fake.keys == [(0, mods), (16, mods)]          # ⌃⌥⇧⌘A Analyze, ⌃⌥⇧⌘Y Apply
    assert [c["root"] for c in out["chords"]] == ["A", "F", "C", "G"]
    assert out["action"] == "fill-chord-track" and out["track"] == 1


def test_fill_chord_track_needs_a_selected_midi_region(monkeypatch):
    fake = FakeChordLogic(regions=[{"index": 1, "regions": [{"kind": "audio", "selected": True}]}])
    fake.install(monkeypatch)
    session = type("S", (), {"state": {}, "update": lambda self, *a, **k: None})()
    with pytest.raises(RuntimeError, match="MIDI region"):
        tracks.fill_chord_track(session, 1)
    assert fake.keys == []


def test_fill_chord_track_times_out_with_key_command_hint(monkeypatch):
    fake = FakeChordLogic(filled=False)
    fake.install(monkeypatch)
    clock = iter(range(0, 1000, 5))
    monkeypatch.setattr(tracks.time, "time", lambda: next(clock))
    session = type("S", (), {"state": {}, "update": lambda self, *a, **k: None})()
    with pytest.raises(TimeoutError, match="key command"):
        tracks.fill_chord_track(session, 1, timeout=10)


def test_chord_track_readback(monkeypatch):
    monkeypatch.setattr(tracks.project_mod, "_require_document", lambda s: {"name": "x"})
    monkeypatch.setattr(tracks.bridge, "logic_chord_track", lambda: bridge.parse_chord_track(CHORDS_RAW))
    out = tracks.chord_track(object())
    assert out["count"] == 4 and out["chords"][1]["name"] == "f major"


def test_apply_is_resent_when_the_first_one_comes_too_early(monkeypatch):
    # measured 2026-12-10: Apply sent 0.4 s after Analyze left the Chord Track empty in a fresh
    # project; sent again after the analysis it filled it
    fake = FakeChordLogic()
    fake.install(monkeypatch)
    monkeypatch.setattr(tracks.bridge, "logic_chord_track",
                        lambda: bridge.parse_chord_track(CHORDS_RAW) if len(fake.keys) >= 3 else [])
    clock = iter(x / 2 for x in range(0, 1000))
    monkeypatch.setattr(tracks.time, "time", lambda: next(clock))
    session = type("S", (), {"state": {}, "update": lambda self, *a, **k: None})()
    out = tracks.fill_chord_track(session, 1)
    assert [k for k, _ in fake.keys] == [0, 16, 16] and len(out["chords"]) == 4
