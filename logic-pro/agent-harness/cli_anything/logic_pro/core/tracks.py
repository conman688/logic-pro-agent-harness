"""Tracks: live list, creation, selection and renaming (needs Accessibility).

* list   -- read from the Tracks-area AX tree: header items are described
            ``Track N “Name”[, flags]``. Logic has no AppleScript track API.
* select -- a real (CoreGraphics) click on the track header's icon area. Logic's
            custom views ignore AX presses/setters, and arrow-key selection only
            works while the Tracks area holds key focus, which menu actions take away.
* add    -- Track > New … Track (strings from Logic 11's Localizable.strings).
            Logic greys these out until a track is selected, and inserts the new
            track below the selection; the result is confirmed from the AX list.
* rename -- select the track, Track > Rename Track, type, Return; confirmed from the AX list.
"""

from __future__ import annotations

import os
import time

from cli_anything.logic_pro.core import project as project_mod
from cli_anything.logic_pro.core.session import Session
from cli_anything.logic_pro.utils import macos_bridge as bridge

TRACK_MENU_ITEMS = {
    "audio": "New Audio Track",
    "instrument": "New Software Instrument Track",
    "external-midi": "New External MIDI Track",
}
SETTLE = 0.4  # seconds for Logic to apply a selection change


def add_track(session: Session, kind: str, name: str | None = None, count: int = 1) -> dict:
    if kind not in TRACK_MENU_ITEMS:
        raise ValueError(f"Unknown track kind {kind!r}; use one of {sorted(TRACK_MENU_ITEMS)}")
    if not 1 <= count <= 64:
        raise ValueError("count must be between 1 and 64")
    project_mod._require_document(session)
    ensure_menu_enabled("Track", TRACK_MENU_ITEMS[kind])
    live = bridge.logic_track_headers()
    tracks = list(session.state["tracks"])
    added, warnings = [], []
    for i in range(count):
        before = live
        bridge.trigger_menu("Track", TRACK_MENU_ITEMS[kind])
        live = bridge.wait_until(
            lambda: (lambda t: t if len(t) > len(before) else None)(bridge.logic_track_headers()),
            10, what=f"Logic to create the {kind} track")
        new_index = _new_track_index(before, live)
        track_name = None
        if name:
            track_name = name if count == 1 else f"{name} {i + 1}"
            _rename_track(live, live[new_index - 1]["index"], track_name)
            live = bridge.logic_track_headers()
            if live[new_index - 1]["name"] != track_name:
                warnings.append(f"Track {live[new_index - 1]['index']} created but Logic shows it "
                                f"as {live[new_index - 1]['name']!r}, not {track_name!r}")
        entry = {"id": len(tracks) + 1, "kind": kind, "name": track_name or live[new_index - 1]["name"],
                 "logic_index": live[new_index - 1]["index"]}
        tracks.append(entry)
        added.append(entry)
    session.update(f"track add {kind} x{count}", tracks=tracks,
                   selected_track=added[-1]["name"] or f"#{added[-1]['id']}", dirty=True)
    return {"action": "add", "added": added, "selected_track": session.state["selected_track"],
            "live_tracks": live, "warnings": warnings}


# D3: Track > New Session Player SI Track… opens the "Create New Track" sheet (measured on 12.4):
# four cards (MIDI, Pattern, Session Player, Audio) whose buttons are unlabelled AX radio buttons,
# in order MIDI 1-2, Pattern 3-4, Session Player 5 Drummer / 6 Bass Player / 7 Keyboard Player,
# Audio 8-9. Bass and Keyboard Player have a "Use Default Chord Progression for New Regions"
# checkbox (AXDescription); off, the new region follows the Chord Track.
SESSION_PLAYER_MENU = "New Session Player SI Track…"
SESSION_PLAYER_RADIO = {"drummer": 5, "bass": 6, "keyboard": 7}
DEFAULT_CHORDS = "Use Default Chord Progression for New Regions"

_SHEET_HEAD = f"""tell application "System Events" to tell {bridge.LOGIC_PROCESS}
set w to first window whose name ends with " - Tracks"
if (count of sheets of w) is 0 then return "none"
set s to sheet 1 of w
set L to entire contents of s
"""


def _sheet(op: str, arg=None):
    """One step on the Create New Track sheet (AX only)."""
    if op == "open":   # open = shown with all 9 card buttons built (they appear a moment later)
        try:
            out = bridge.run_applescript(_SHEET_HEAD + """set k to 0
repeat with i from 1 to count of L
  if role of (item i of L) is "AXRadioButton" then set k to k + 1
end repeat
return k as text
end tell""")
        except (bridge.AppleScriptError, LookupError, PermissionError):
            return False      # the sheet is still being built (AX errors -1719/-1728)
        return out.isdigit() and int(out) >= 9
    if op == "radio":
        body = f"""set k to 0
repeat with i from 1 to count of L
  set e to item i of L
  if role of e is "AXRadioButton" then
    set k to k + 1
    if k is {int(arg)} then
      perform action "AXPress" of e
      return "ok"
    end if
  end if
end repeat
error "radio button {int(arg)} not found on the Create New Track sheet"
end tell"""
    elif op == "details":
        body = f"""set out to ""
repeat with i from 1 to count of L
  set e to item i of L
  set r to role of e
  try
    if r is "AXStaticText" and (value of e as text) ends with "Style:" then set out to out & "label=" & (value of e) & linefeed
    if r is "AXPopUpButton" and out contains "label=" and out does not contain "style=" then set out to out & "style=" & (value of e as text) & linefeed
    if r is "AXCheckBox" and (description of e) is "{DEFAULT_CHORDS}" then set out to out & "chords=" & (value of e as text) & linefeed
  end try
end repeat
return out
end tell"""
        info = dict(line.split("=", 1) for line in bridge.run_applescript(_SHEET_HEAD + body).splitlines()
                    if "=" in line)
        return {"style_label": info.get("label"), "style": info.get("style"),
                "default_chords": int(info["chords"]) if "chords" in info else None}
    elif op == "style":   # the "<Player> Style:" popup: press it, then press the named item
        name = str(arg).replace('"', '\\"')
        body = f"""repeat with i from 1 to count of L
  set e to item i of L
  if role of e is "AXPopUpButton" and (description of e) is "pop up button" then
    perform action "AXPress" of e
    delay 0.5
    set m to menu 1 of e
    set hits to (menu items of m whose name is "{name}")
    if (count of hits) is 0 then
      key code 53
      error "no style {name} in the popup"
    end if
    perform action "AXPress" of (item 1 of hits)
    return "ok"
  end if
end repeat
error "no style popup on the Create New Track sheet"
end tell"""
    elif op == "set_default_chords":
        body = f"""repeat with i from 1 to count of L
  set e to item i of L
  if role of e is "AXCheckBox" then
    if (description of e) is "{DEFAULT_CHORDS}" then
      if (value of e is 1) is not {str(bool(arg)).lower()} then perform action "AXPress" of e
      return (value of e) as text
    end if
  end if
end repeat
error "no Default Chord Progression checkbox"
end tell"""
    elif op in ("create", "cancel"):
        name = "Create" if op == "create" else "Cancel"
        body = f"""repeat with i from 1 to count of L
  set e to item i of L
  if role of e is "AXButton" then
    try
      if (name of e) is "{name}" then
        perform action "AXPress" of e
        return "ok"
      end if
    end try
  end if
end repeat
error "{name} button not found"
end tell"""
    else:
        raise ValueError(op)
    return bridge.run_applescript(_SHEET_HEAD + body)


def add_session_player(session: Session, player: str, default_chords: bool = False,
                       timeout: float = 20.0, style: str | None = None) -> dict:
    """Add a Session Player track (drummer, bass or keyboard) with its default style, or with
    ``style`` (Drummer only so far: one of ``drummer.DRUMMER_STYLES``, read back before Create).

    Bass and Keyboard Players follow the Chord Track unless ``default_chords`` (Logic's
    "Use Default Chord Progression for New Regions"). The new track and its Session
    Player region are confirmed from the AX tree."""
    from cli_anything.logic_pro.core import drummer

    if player not in SESSION_PLAYER_RADIO:
        raise ValueError(f"player must be one of {sorted(SESSION_PLAYER_RADIO)} (drummer, bass, keyboard)")
    if style is not None:
        if player != "drummer":
            raise ValueError("style is supported for the drummer only")
        drummer.check_style(style)
    project_mod._require_document(session)
    ensure_menu_enabled("Track", SESSION_PLAYER_MENU)
    before = bridge.logic_track_headers()
    bridge.trigger_menu("Track", SESSION_PLAYER_MENU)
    deadline = time.time() + 10
    while not _sheet("open"):
        if time.time() > deadline:
            raise TimeoutError("Logic's Create New Track sheet did not open")
        time.sleep(0.3)
    try:
        _sheet("radio", SESSION_PLAYER_RADIO[player])
        time.sleep(0.5)
        details = _sheet("details")
        if style is not None and details.get("style") != style:
            _sheet("style", style)
            time.sleep(0.5)
            details = _sheet("details")
            if details.get("style") != style:
                raise RuntimeError(f"Drummer style reads {details.get('style')!r} after choosing {style!r}")
        if player != "drummer" and details.get("default_chords") is not None:
            _sheet("set_default_chords", default_chords)
        _sheet("create")
    except Exception:
        if _sheet("open"):
            _sheet("cancel")   # never leave the sheet open (LOGIC.md hazards 14/15)
        raise
    deadline = time.time() + timeout
    live = before
    while time.time() < deadline:
        try:
            live = bridge.logic_track_headers()
        except bridge.LogicBusyError:
            # measured: Drummer Modern House blocks Logic's main thread while its kit loads
            # (hazard 13); wait that out and give the track its full timeout afterwards
            deadline += bridge.wait_logic_responsive()
            continue
        except (bridge.AppleScriptError, LookupError, PermissionError):
            # measured: while Logic opens the Session Player Editor the " - Tracks" window is
            # briefly not found (-1719, reported as an AX permission error)
            time.sleep(0.5)
            continue
        if len(live) > len(before):
            break
        time.sleep(0.5)
    else:
        raise TimeoutError(f"no Session Player track appeared after {timeout:.0f} s")
    index = _new_track_index(before, live)
    track = {"name": live[index - 1]["name"], "logic_index": live[index - 1]["index"],
             "kind": f"session-player:{player}"}
    session.update(f"track add session-player {player}", selected_track=track["name"], dirty=True)
    follows = "drums" if player == "drummer" else (
        "default progression" if default_chords else "chord track")
    return {"action": "add-session-player", "player": player, "style": details.get("style"),
            "track": track, "follows": follows}


def session_player_to_midi(session: Session, index: int, timeout: float = 20.0) -> dict:
    """Edit > Convert > To MIDI Region on track ``index``'s selected Session Player region.

    Selecting the track first returns key focus to the Tracks area (with the Session Player
    Editor focused, Logic's Edit menu has no Convert submenu)."""
    select_track(session, index)
    lanes = {lane["index"]: lane for lane in bridge.logic_regions()}
    regions = [r for r in lanes.get(index, {}).get("regions", []) if r["kind"] == "session_player"]
    if not regions:
        raise RuntimeError(f"track {index} has no Session Player region")
    if not any(r["selected"] for r in regions):
        raise RuntimeError(f"track {index}'s Session Player region is not selected")
    bridge.trigger_menu("Edit", "Convert", "To MIDI Region")
    deadline = time.time() + timeout
    while time.time() < deadline:
        lane = next((l for l in bridge.logic_regions() if l["index"] == index), None)
        if lane and lane["regions"] and all(r["kind"] == "midi" for r in lane["regions"]):
            return {"action": "convert", "track": index, "regions": lane["regions"]}
        time.sleep(0.5)
    raise TimeoutError(f"track {index}'s region did not become a MIDI region")


# Assigned by the user (2026-12-10; LOGIC.md "Session Players and the Chord Track"): Logic has
# these two commands only in a region context menu (hazard 17) and has no default keys for them.
CHORD_KEY_MODS = ("control", "option", "shift", "command")
ANALYZE_CHORDS_KEY = 0      # ⌃⌥⇧⌘A  Analyze Chords
APPLY_CHORDS_KEY = 16       # ⌃⌥⇧⌘Y  Apply Region Chords to Chord Track
ANALYZE_SETTLE = 1.5        # seconds for Analyze Chords to finish on a few bars
APPLY_RETRY = 3.0           # resend Apply when the Chord Track is still empty after this


def fill_chord_track(session: Session, index: int, timeout: float = 15.0) -> dict:
    """Fill the Chord Track from track ``index``'s MIDI regions: select the track (which selects
    its regions), then Analyze Chords and Apply Region Chords to Chord Track by key command.
    The chords are read back from the Tracks time ruler."""
    project_mod._require_document(session)
    select_track(session, index)
    lane = next((l for l in bridge.logic_regions() if l["index"] == index), {"regions": []})
    if not any(r["kind"] == "midi" and r["selected"] for r in lane["regions"]):
        raise RuntimeError(f"track {index} has no selected MIDI region to read chords from")
    bridge.send_shortcut(ANALYZE_CHORDS_KEY, CHORD_KEY_MODS)
    time.sleep(ANALYZE_SETTLE)
    deadline = time.time() + timeout
    while time.time() < deadline:
        # measured: Apply sent 0.4 s after Analyze can find no region chords yet and do nothing;
        # applying again replaces the Chord Track, so resending is safe
        bridge.send_shortcut(APPLY_CHORDS_KEY, CHORD_KEY_MODS)
        retry = time.time() + APPLY_RETRY
        while time.time() < min(retry, deadline):
            chords = bridge.logic_chord_track()
            if chords:
                session.update(f"track chords-fill {index}", dirty=True)
                return {"action": "fill-chord-track", "track": index, "chords": chords}
            time.sleep(0.5)
    raise TimeoutError(
        f"the Chord Track stayed empty after {timeout:.0f} s. Logic needs the key commands "
        "⌃⌥⇧⌘A = Analyze Chords and ⌃⌥⇧⌘Y = Apply Region Chords to Chord Track "
        "(Logic Pro > Key Commands > Edit, group Various Windows); quit and relaunch Logic after "
        "assigning them.")


def chord_track(session: Session) -> dict:
    """The chords on Logic's Chord Track (empty list when it has none)."""
    project_mod._require_document(session)
    chords = bridge.logic_chord_track()
    return {"chords": chords, "count": len(chords)}


def _new_track_index(before: list[dict], after: list[dict]) -> int:
    """1-based *position* of the inserted track (first position where the lists diverge);
    its Logic number is ``after[pos - 1]["index"]``."""
    for i, track in enumerate(after):
        if i >= len(before) or before[i]["name"] != track["name"]:
            return i + 1
    return len(after)


def _select(live: list[dict], index: int) -> dict:
    """Click track ``index`` (Logic's track number, as `track list` shows it), scrolling the
    Tracks area to it first if needed."""
    track = bridge.track_header(live, index)
    bridge.click_track_header(track)
    return track


def _rename_track(live: list[dict], index: int, new_name: str) -> None:
    """Select track ``index``, then Track > Rename Track, type, Return."""
    _select(live, index)
    bridge.trigger_menu("Track", "Rename Track")
    time.sleep(SETTLE)
    bridge.send_keystroke(new_name)
    bridge.send_shortcut(36, activate=False)  # Return commits the name
    time.sleep(SETTLE)


def ensure_menu_enabled(menu_bar: str, item: str, sub_item: str | None = None) -> None:
    """Make a track-dependent menu item usable by selecting the last track if needed.

    Logic greys out "New … Track", "Rename Track" and "Import > Audio File…" while
    no track is selected, which is the state right after an AppleScript ``open``.
    """
    if bridge.menu_item_enabled(menu_bar, item, sub_item):
        return
    live = bridge.logic_track_headers()
    visible = [t for t in live if t.get("visible", True)]
    path = " > ".join(p for p in (menu_bar, item, sub_item) if p)
    if not visible:
        raise bridge.MenuItemDisabledError(
            f"{path} is disabled and the project has no visible track to select. Create the "
            "first track in Logic (Track > New Tracks…) or start from `project new` / "
            "`midi import --new-project`, which always create one.")
    bridge.click_track_header(visible[-1])
    if not bridge.menu_item_enabled(menu_bar, item, sub_item):
        raise bridge.MenuItemDisabledError(
            f"{path} stays disabled after selecting track {visible[-1]['index']}.")


def select_track(session: Session, index: int) -> dict:
    """Select Logic's track ``index`` (the number Logic shows; `track list` reports it)."""
    if index < 1:
        raise ValueError("Track index is 1-based")
    project_mod._require_document(session)
    target = _select(bridge.logic_track_headers(), index)
    session.update(f"track select {index}", selected_track=target["name"] or f"#{index}")
    return {"action": "select", "selected_track": session.state["selected_track"],
            "track": target}


def list_tracks(session: Session) -> dict:
    path = session.state.get("project_path")
    saved_count = None
    if path and os.path.isdir(path) and project_mod.metadata_plist(path):
        saved_count = project_mod.read_project_metadata(path).get("num_tracks")
    live, live_error = None, None
    if bridge.is_logic_running():
        try:
            live = bridge.logic_track_headers()
        except (PermissionError, RuntimeError, LookupError) as exc:
            live_error = str(exc).splitlines()[0]
    return {
        "live_tracks": live,
        "live_error": live_error,
        "saved_project_num_tracks": saved_count,
        "tracks_added_by_harness": session.state["tracks"],
        "selected_track": session.state["selected_track"],
        "note": "live_tracks is read from Logic's Tracks-area AX tree (needs Accessibility); "
                "saved_project_num_tracks comes from MetaData.plist as of the last save.",
    }
