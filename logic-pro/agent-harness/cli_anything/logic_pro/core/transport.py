"""Transport control via Logic Pro's default key commands (needs Accessibility).

Logic has no AppleScript transport API, so commands are sent as key codes to the
frontmost Logic window. Mappings assume Logic's *default* key command set:

    toggle  Space            "Play or Stop"
    play    keypad Enter     "Play"
    stop    keypad 0         "Stop"
    record  R                "Record"
    goto 1  Return           "Go to Beginning"
    goto N  /  + "N 1 1 1"   "Go to Position…"

Position *is* read back from Logic: the "Go To Position" window (opened with
"/") shows the current playhead as bars and SMPTE, which ``read_position``
scrapes over Accessibility and then dismisses with Escape. Play/stop/record
state is what the harness last commanded; Logic does not report it.
"""

from __future__ import annotations

import re

from cli_anything.logic_pro.core.session import Session
from cli_anything.logic_pro.utils import macos_bridge as bridge

KEY_SPACE = 49
KEY_RETURN = 36
KEY_KEYPAD_ENTER = 76
KEY_KEYPAD_0 = 82
KEY_R = 15
KEY_SLASH = 44
GOTO_WINDOW = "Go To Position"

_POSITION_RE = re.compile(r"^\d+(?:[ .]\d+){0,3}$")


def _result(session: Session, action: str) -> dict:
    return {"action": action, "transport": session.state["transport"],
            "position": session.state["position"], "source": "harness-tracked"}


def play(session: Session) -> dict:
    bridge.send_shortcut(KEY_KEYPAD_ENTER)
    session.update("transport play", transport="playing")
    return _result(session, "play")


def stop(session: Session) -> dict:
    bridge.send_shortcut(KEY_KEYPAD_0)
    session.update("transport stop", transport="stopped")
    return _result(session, "stop")


def toggle(session: Session) -> dict:
    bridge.send_shortcut(KEY_SPACE)
    new_state = "stopped" if session.state["transport"] != "stopped" else "playing"
    session.update("transport toggle", transport=new_state)
    return _result(session, "toggle")


def record(session: Session) -> dict:
    bridge.send_shortcut(KEY_R)
    session.update("transport record", transport="recording", dirty=True)
    return _result(session, "record")


def normalize_position(position: str) -> str:
    """'5' -> '5 1 1 1', '5.3' -> '5 3 1 1' (bar beat division tick)."""
    text = str(position).strip()
    if not _POSITION_RE.match(text):
        raise ValueError(f"Position must be 'BAR[ BEAT[ DIV[ TICK]]]' with numbers, got {position!r}")
    parts = [int(p) for p in re.split(r"[ .]", text)]
    if parts[0] < 1 or any(p < 1 for p in parts[1:]):
        raise ValueError("Bar/beat/division/tick are 1-based")
    parts += [1] * (4 - len(parts))
    return " ".join(str(p) for p in parts)


def parse_position_fields(values: list[str]) -> dict:
    """Pick the *current* bars and SMPTE fields out of the Go To Position groups.

    The window lists Current (bars, SMPTE) before New; bars values are
    tab-separated ("\t2\t3\t1\t1"), SMPTE values contain colons.
    """
    bars = next((v for v in values if "\t" in v), None)
    smpte = next((v for v in values if ":" in v), None)
    if bars is None:
        raise RuntimeError(f"Could not read Logic's position fields: {values!r}")
    return {"position": " ".join(bars.split()), "smpte": smpte}


def _goto_window_open() -> bool:
    return bridge.run_applescript(
        f'tell application "System Events" to tell {bridge.LOGIC_PROCESS} '
        f'to return exists window "{GOTO_WINDOW}"') == "true"


def _wait_goto_window_closed(timeout: float = 5.0) -> None:
    """The window from a previous goto can still be closing; reopening it then races."""
    bridge.wait_until(lambda: not _goto_window_open(), timeout, interval=0.1,
                      what=f'Logic\'s "{GOTO_WINDOW}" window to close')


def read_position() -> dict:
    """Read the live playhead from Logic's Go To Position window (Accessibility)."""
    _wait_goto_window_closed()
    # the document check runs in the same script before any key (X1 C4, LOGIC.md hazard 16),
    # and Escape goes only to the Go To window, never to whatever else is in front
    script = (
        bridge._REQUIRE_DOCUMENT
        + f"tell {bridge.LOGIC_APP} to activate\n"
        f'tell application "System Events" to tell {bridge.LOGIC_PROCESS}\n'
        "  set frontmost to true\n"
        f"  key code {KEY_SLASH}\n"
        "  set n to 0\n"
        f'  repeat until (exists window "{GOTO_WINDOW}") or n > 30\n'
        "    delay 0.1\n"
        "    set n to n + 1\n"
        "  end repeat\n"
        f'  if not (exists window "{GOTO_WINDOW}") then error "Go To Position window did not open"\n'
        '  set out to ""\n'
        f'  repeat with e in (UI elements of window "{GOTO_WINDOW}")\n'
        '    if role of e is "AXGroup" then set out to out & (value of e as text) & linefeed\n'
        "  end repeat\n"
        f'  if (name of front window) is "{GOTO_WINDOW}" then key code 53\n'
        "  return out\n"
        "end tell"
    )
    raw = bridge.run_applescript(script)
    return parse_position_fields([v for v in raw.split("\n") if v.strip()])


def goto(session: Session, position: str) -> dict:
    pos = normalize_position(position)
    if pos == "1 1 1 1":
        bridge.send_shortcut(KEY_RETURN)
    else:
        bridge.send_shortcut(KEY_SLASH)
        bridge.send_keystroke(pos)
        bridge.send_shortcut(KEY_RETURN, activate=False)
    live = read_position()
    session.update(f"transport goto {pos}", position=live["position"])
    result = _result(session, "goto")
    result.update(requested=pos, smpte=live["smpte"], source="logic")
    if live["position"] != pos:
        result["warnings"] = [f"Logic placed the playhead at {live['position']}, not {pos} "
                              "(positions past the project end are clamped)."]
    return result


def position(session: Session) -> dict:
    live = read_position()
    if live["position"] != session.state["position"]:
        session.update("transport position sync", position=live["position"])
    return {"action": "position", **live, "source": "logic"}


def status(session: Session) -> dict:
    return _result(session, "status")
