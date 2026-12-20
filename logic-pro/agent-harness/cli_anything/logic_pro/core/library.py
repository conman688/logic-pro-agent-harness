"""Load a patch or kit by name onto a track through Logic's Library pane (Phase C2).

Probe results (Logic 11.2.2), all through Accessibility:

* The Library pane is ``AXGroup "Library"`` in the Tracks window; key command
  ``Y`` (Show/Hide Library) toggles it.
* It always shows sounds for the *selected* track. Clicking a track header resets
  the pane (search cleared), so the order is: select track -> search -> pick.
* The search field is a standard ``AXTextField`` (description "search text field"):
  setting its AX value plus ``AXConfirm`` filters the list. No keystrokes needed.
* Results are an ``AXTable`` of rows (Name, Date). Setting a row's AX ``selected``
  loads that patch onto the selected track, like a click.
* The pane's header shows the selected track's current patch name: that is the
  readback (a renamed track keeps its own name, so the track header is not proof).
* Only sounds for the selected track's type are listed (Instrument/... patches on
  software instrument tracks, Audio/... on audio tracks).
"""

from __future__ import annotations

import time

from cli_anything.logic_pro.core import catalog
from cli_anything.logic_pro.core import project as project_mod
from cli_anything.logic_pro.core import tracks as tracks_mod
from cli_anything.logic_pro.core.session import Session
from cli_anything.logic_pro.utils import macos_bridge as bridge

LOADABLE_TYPES = ("kit", "patch", "kit_piece")
TRACK_KIND_FOR_ROOT = {"Instrument": "a software instrument", "Audio": "an audio"}
LOAD_TIMEOUT = 20.0  # big kits (Drum Machine Designer) take a few seconds to load

_FIELD_SEP = "␟"  # a separator that never occurs in patch names

# Path from the window to the pane's parts (Logic 11.2.2):
#   Library group > Library group > group > {header group, split group, footer group}
#   split group > {patch-image group, splitter, search group, results group, ...}
_LIB = 'first UI element of (first window whose name ends with " - Tracks") whose description is "Library"'
_SPLIT = f"splitter group 1 of group 1 of group 1 of ({_LIB})"
_FIELD = f"text field 1 of group 2 of {_SPLIT}"
_TABLE = f"table 1 of scroll area 1 of group 3 of {_SPLIT}"


def _tell(body: str) -> str:
    return f'tell application "System Events" to tell {bridge.LOGIC_PROCESS}\n{body}\nend tell'


_STATE_SCRIPT = _tell(f"""
  if not (exists window 1 whose name ends with " - Tracks") then error "Logic has no Tracks window open"
  if not (exists ({_LIB})) then return "HIDDEN"
  set current to ""
  try
    set current to value of static text 1 of group 1 of {_SPLIT}
  end try
  set q to ""
  try
    set q to value of {_FIELD}
  end try
  return "SHOWN" & "{_FIELD_SEP}" & current & "{_FIELD_SEP}" & q
""")

_COUNT_SCRIPT = _tell(f"""
  try
    return count rows of {_TABLE}
  on error
    return 0
  end try
""")

_NAMES_SCRIPT = _tell(f"""
  set t to {_TABLE}
  if (count rows of t) is 0 then return ""
  set names to value of static text 1 of UI element 1 of every row of t
  set AppleScript's text item delimiters to linefeed
  return names as text
""")
MAX_ROWS = 2000      # reading names costs ~8 ms per row; real patch names match <= ~80
ROW_READ_COST = 0.01  # seconds per row, for the osascript timeout


TRACKS_WINDOW_WAIT = 30.0  # Logic 12.4 can show no AX windows for a while after a project opens


def library_state() -> dict:
    """Whether the Library pane is shown, the selected track's patch, and the search text.

    Right after a project (re)opens, Logic 12.4 sometimes lists no windows over AX although
    the Tracks window is on screen (seen once per fresh project in the 12.4 regression run);
    the state is polled for up to ``TRACKS_WINDOW_WAIT`` seconds before giving up.
    """
    deadline = time.monotonic() + TRACKS_WINDOW_WAIT
    while True:
        try:
            out = bridge.run_applescript(_STATE_SCRIPT)
            break
        except bridge.AppleScriptError as exc:
            if "no Tracks window" not in str(exc) or time.monotonic() >= deadline:
                raise
            # seen for > 30 s in a full run: bring Logic to the front, which may make its
            # windows reappear over AX, then poll again
            try:
                bridge.activate_logic()
            except Exception:  # noqa: BLE001 - best effort; the next poll decides
                pass
            time.sleep(1.0)
    if out == "HIDDEN":
        return {"shown": False, "current": None, "query": None}
    _, current, query = (out.split(_FIELD_SEP) + ["", ""])[:3]
    return {"shown": True, "current": current or None, "query": query}


def show_library() -> bool:
    """Show the Library pane (key command Y) if hidden. Returns True if it toggled it."""
    if library_state()["shown"]:
        return False
    bridge.require_no_alert()
    bridge.activate_logic()
    time.sleep(0.3)
    bridge.send_keystroke("y")
    bridge.wait_until(lambda: library_state()["shown"], 5,
                      what="Logic to show the Library pane (key command Y)")
    return True


def search_library(query: str) -> list[str]:
    """Type ``query`` into the Library search field (AX value + confirm); return row names."""
    script = _tell(f"""
  set f to {_FIELD}
  set value of f to {bridge.as_quote(query)}
  try
    perform action "AXConfirm" of f
  end try
  return value of f
""")
    if bridge.run_applescript(script) != query:
        raise RuntimeError(f"Logic's Library search field did not take {query!r}")
    # results refresh asynchronously; wait until two row counts agree
    last = -1
    deadline = time.monotonic() + 5
    while True:
        time.sleep(0.4)
        count = row_count()
        if count == last or time.monotonic() > deadline:
            break
        last = count
    if count > MAX_ROWS:
        raise RuntimeError(f"Library search {query!r} matched {count} rows; too many to read.")
    return library_rows(count)


def row_count() -> int:
    return int(bridge.run_applescript(_COUNT_SCRIPT) or 0)


def library_rows(count: int | None = None) -> list[str]:
    """Names of the result rows, top to bottom (one bulk AX read)."""
    count = row_count() if count is None else count
    if not count:
        return []
    out = bridge.run_applescript(_NAMES_SCRIPT, timeout=10 + count * ROW_READ_COST)
    return out.split("\n") if out else []


def select_row(name: str, index: int) -> None:
    """AX-select result row ``index`` (1-based), which must be named ``name``; loads it."""
    script = _tell(f"""
  set r to row {int(index)} of {_TABLE}
  if (value of static text 1 of UI element 1 of r) is not {bridge.as_quote(name)} then return "moved"
  set selected of r to true
  return "ok"
""")
    if bridge.run_applescript(script) != "ok":
        raise LookupError(f"Library row {index} is no longer {name!r} (the list changed)")


def clear_search() -> None:
    bridge.run_applescript(_tell(f"""
  set f to {_FIELD}
  set value of f to ""
  try
    perform action "AXConfirm" of f
  end try
"""))


def resolve_sound(item: str) -> dict:
    """Catalogue record for an id or exact name, restricted to loadable kinds."""
    rec = catalog.info(item)
    if rec.get("ambiguous"):
        loadable = [m for m in rec["matches"] if m["type"] in LOADABLE_TYPES]
        if not loadable:
            raise ValueError(f"{item!r} names no kit or patch: "
                             f"{sorted({m['type'] for m in rec['matches']})}")
        rec = catalog.info(loadable[0]["id"])
        rec["same_name"] = [m["id"] for m in loadable[1:]]
    if rec["type"] not in LOADABLE_TYPES:
        raise ValueError(f"{rec['name']!r} is a {rec['type']}; only kits and patches load onto "
                         "a track (loops: `audio import`).")
    return rec


def load_sound(session: Session, item: str, track: int | None = None,
               allow_incomplete: bool = False, timeout: float = LOAD_TIMEOUT) -> dict:
    """Load catalogue kit/patch ``item`` (id or exact name) onto track ``track``.

    ``track`` is the 1-based Tracks-area index; without it the sound goes to the
    track Logic has selected. Confirmed by the Library pane's patch name.
    """
    project_mod._require_document(session)
    rec = resolve_sound(item)
    name = rec["name"]
    warnings: list[str] = []
    if not rec.get("complete", True):
        msg = (f"{name!r} has missing samples (not downloaded in Sound Library); "
               "Logic may offer to download them.")
        if not allow_incomplete:
            raise RuntimeError(msg + " Pass --allow-incomplete to try anyway.")
        warnings.append(msg)
    if rec.get("same_name"):
        warnings.append(f"Other sounds share the name {name!r}: {rec['same_name']}; "
                        "Logic lists only those for the track's type.")
    root = (rec.get("category") or "").split("/", 1)[0]
    if root not in TRACK_KIND_FOR_ROOT:
        raise ValueError(f"{name!r} is not a track patch ({rec.get('category')}); "
                         "only Instrument/ and Audio/ patches load onto tracks.")

    live = bridge.logic_track_headers()
    if track is not None:
        tracks_mod._select(live, track)  # clicking resets the Library pane
        time.sleep(tracks_mod.SETTLE)
    toggled = show_library()
    before = library_state()["current"]
    if before is None:
        raise RuntimeError("No track is selected in Logic; pass --track N.")

    rows = search_library(name)
    matches = rows.count(name)
    if not matches:
        clear_search()
        raise LookupError(
            f"Logic's Library has no {name!r} for the selected track. {rec.get('category')} "
            f"sounds need {TRACK_KIND_FOR_ROOT[root]} track. "
            f"Search returned {len(rows)} row(s){': ' + ', '.join(rows[:8]) if rows else ''}.")
    if matches > 1:
        warnings.append(f"Library lists {matches} rows named {name!r}; loaded the first.")
    select_row(name, rows.index(name) + 1)
    try:
        bridge.wait_until(lambda: library_state()["current"] == name, timeout,
                          what=f"Logic to load {name!r}")
    except TimeoutError:
        bridge.require_no_alert()
        raise
    after = library_state()["current"]
    clear_search()
    bridge.require_no_alert()
    # a Drum Machine Designer kit can open as a Summing Stack with a sub-track per pad
    bridge.wait_tracks_settled()
    stacks_closed = bridge.collapse_track_stacks()

    # AX header descriptions carry no "selected" flag, so the index is known only
    # when the caller chose the track.
    index = track
    track_name = None
    if index is not None:
        headers = bridge.logic_track_headers()
        track_name = next((h["name"] for h in headers if h["index"] == index), None)
    session.update(f"sounds load {name}", dirty=True,
                   selected_track=track_name or session.state.get("selected_track"))
    return {
        "action": "load", "loaded": after, "previous": before, "id": rec["id"],
        "type": rec["type"], "category": rec.get("category"), "track": index,
        "track_name": track_name, "library_shown_by_harness": toggled,
        "pads": (rec.get("extra") or {}).get("pads"), "stacks_closed": stacks_closed,
        "warnings": warnings,
    }
