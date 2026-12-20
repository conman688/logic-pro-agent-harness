"""Step Sequencer in Logic Pro: make a pattern region and load a factory pattern into it.

Route (measured on Logic 12.4, LOGIC.md §3 "Step Sequencer in Logic"):
- *Create Pattern Region/Cell* has no default key command; this harness expects it on
  ⌃⌥⇧⌘P (assigned by the user). On a selected track with no region at the playhead it makes
  a 4-bar pattern region and shows the Step Sequencer.
- The Pattern Browser is all Accessibility: the *Show/Hide Pattern Browser* checkbox, the
  "Search Patterns" field (set value + AXConfirm) and the result table (select a row: set
  ``selected`` false, wait, then true; true on an already-selected row is a no-op).
- ``midi export`` writes the pattern region's notes as played (PPQ 480): no conversion needed.
"""

from __future__ import annotations

import time

from cli_anything.logic_pro.core import patterns as pat_mod
from cli_anything.logic_pro.core import project as project_mod
from cli_anything.logic_pro.core import tracks as tracks_mod
from cli_anything.logic_pro.core import transport as transport_mod
from cli_anything.logic_pro.core.session import Session
from cli_anything.logic_pro.utils import macos_bridge as bridge

KEY_P = 35
CREATE_PATTERN_MODIFIERS = ("control", "option", "shift", "command")

_FIND_EDITOR = """set w to first window whose name ends with " - Tracks"
set ed to missing value
repeat with g in (groups of w)
  try
    if value of static text 1 of g is "Step Sequencer" then set ed to g
  end try
end repeat
if ed is missing value then error "Step Sequencer not shown"
"""
_BROWSER = "group 1 of splitter group 1 of splitter group 1 of group 2 of ed"
_ROWS = "scroll area 1 of splitter group 1 of splitter group 1 of group 2 of ed"


def _editor(body: str) -> str:
    return bridge.run_applescript(
        f'tell application "System Events" to tell {bridge.LOGIC_PROCESS}\n{_FIND_EDITOR}{body}\nend tell')


def _pattern_regions() -> list[tuple[int, dict]]:
    return [(i, r) for i, lane in enumerate(bridge.logic_regions(), 1)
            for r in lane["regions"] if r["kind"] == "pattern"]


def create_region(session: Session, track: int, bar: int = 1, timeout: float = 10.0) -> dict:
    """Make a pattern region on ``track`` at ``bar`` (⌃⌥⇧⌘P) and confirm it by readback."""
    project_mod._require_document(session)
    tracks_mod.select_track(session, track)
    transport_mod.goto(session, f"{int(bar)} 1 1 1")
    before = _pattern_regions()
    bridge.send_shortcut(KEY_P, CREATE_PATTERN_MODIFIERS)
    deadline = time.time() + timeout
    while time.time() < deadline:
        new = [(i, r) for i, r in _pattern_regions() if (i, r) not in before]
        if new:
            index, region = new[0]
            return {"action": "pattern-region", "track": index, "region": region}
        time.sleep(0.5)
    raise RuntimeError(
        "No pattern region appeared after ⌃⌥⇧⌘P. Assign 'Create Pattern Region/Cell' to "
        "⌃⌥⇧⌘P in Logic's Key Commands, and choose a software-instrument or drum track with "
        "no region at that bar.")


def ensure_pattern_browser() -> None:
    """Show the Step Sequencer's Pattern Browser (AX press of its checkbox) if hidden."""
    _editor('''set L to entire contents of ed
repeat with c in L
  try
    if role of c is "AXCheckBox" and description of c is "Show/Hide Pattern Browser" then
      if value of c is 0 then perform action "AXPress" of c
      return
    end if
  end try
end repeat
error "Show/Hide Pattern Browser checkbox not found"''')


def logic_rows() -> list[str]:
    """Row labels the Step Sequencer shows (note names or row names)."""
    out = _editor(f'''set sa to {_ROWS}
set AppleScript's text item delimiters to "|"
return (description of (every button of sa whose description does not start with "Step ")) as text''')
    return [r.replace(", selected", "") for r in out.split("|")] if out else []


def load_pattern(session: Session, name: str, timeout: float = 10.0, settle: float = 2.0) -> dict:
    """Load the factory or user pattern ``name`` into the Step Sequencer's pattern region."""
    project_mod._require_document(session)
    pattern = pat_mod.resolve_pattern(name)   # fail early (and offline) on unknown names
    ensure_pattern_browser()
    _editor(f'''set f to first text field of {_BROWSER}
set value of f to {bridge.as_quote(pattern.name)}
perform action "AXConfirm" of f''')
    deadline, names = time.time() + timeout, []
    while time.time() < deadline:
        out = _editor(f'''set t to table 1 of scroll area 1 of group 1 of {_BROWSER}
set AppleScript's text item delimiters to linefeed
if (count rows of t) is 0 then return ""
return (value of text field 1 of every row of t) as text''')
        names = out.split("\n") if out else []
        if pattern.name in names:
            _editor(f'''set r to row {names.index(pattern.name) + 1} of table 1 of scroll area 1 of group 1 of {_BROWSER}
set selected of r to false
delay 0.3
set selected of r to true''')
            time.sleep(settle)
            rows = logic_rows()
            session.update(f"midi pattern-region {pattern.name}")
            return {"action": "pattern-load", "pattern": pattern.name, "category": pattern.category,
                    "rows_in_logic": rows, "rows_in_file": len(pattern.rows)}
        time.sleep(0.5)
    raise RuntimeError(f"Pattern {pattern.name!r} not found in Logic's Pattern Browser "
                       f"(results: {names[:10]})")
