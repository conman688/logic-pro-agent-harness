"""macOS bridge: AppleScript, System Events menus/keys, and environment checks.

Logic Pro has no scripting dictionary of its own (no .sdef). It exposes only the
Cocoa Standard Suite (documents, open, save, close, windows), which needs the
*Automation* (Apple Events) permission. Everything else -- menus, transport, track
creation, file panels -- goes through System Events GUI scripting, which needs the
*Accessibility* permission for the process that runs ``osascript`` (Terminal,
iTerm, VS Code, Claude, ...).

All AppleScript is sent through ``osascript -`` on stdin, so scripts never pass
through a shell.
"""

from __future__ import annotations

import os
import platform
import plistlib
import re
import shutil
import subprocess
import time
from typing import Callable, Iterable, TypeVar

LOGIC_BUNDLE_ID = "com.apple.logic10"
DEFAULT_APP_PATHS = ("/Applications/Logic Pro.app", "/Applications/Logic Pro X.app")

# AppleScript reference to Logic that survives the "Logic Pro X" -> "Logic Pro" rename.
LOGIC_APP = f'application id "{LOGIC_BUNDLE_ID}"'
LOGIC_PROCESS = f'(first process whose bundle identifier is "{LOGIC_BUNDLE_ID}")'

ACCESSIBILITY_HELP = (
    "macOS denied Accessibility (assistive access) to this process.\n"
    "Fix: System Settings -> Privacy & Security -> Accessibility -> enable the app that\n"
    "runs this CLI (Terminal, iTerm, VS Code, Claude, ...). Restart that app afterwards."
)
AUTOMATION_HELP = (
    "macOS denied Automation (Apple Events) permission to control Logic Pro or System Events.\n"
    "Fix: System Settings -> Privacy & Security -> Automation -> under the app that runs\n"
    "this CLI, enable 'Logic Pro' and 'System Events'. To re-trigger the prompt run:\n"
    "  tccutil reset AppleEvents"
)

# osascript error numbers -> meaning
_ACCESSIBILITY_CODES = {-1719, -25211, 1002}
_AUTOMATION_CODES = {-1743}
_NOT_FOUND_CODES = {-1728, -1700}
_TIMEOUT_CODES = {-1712}
_DISABLED_CODE = 9001  # raised by our own scripts for greyed-out menu items
_NO_DOCUMENT_CODE = 9003  # raised by our own key scripts when Logic has no document open
_NOT_RUNNING_CODES = {-600}

_ACCESSIBILITY_TEXT = (
    "not allowed assistive access",
    "assistive access",
    "not allowed to send keystrokes",
)
_AUTOMATION_TEXT = ("not authorized to send apple events", "not authorised to send apple events")

_MODIFIERS = {
    "cmd": "command down",
    "command": "command down",
    "shift": "shift down",
    "option": "option down",
    "opt": "option down",
    "alt": "option down",
    "ctrl": "control down",
    "control": "control down",
}

T = TypeVar("T")


class AppleScriptError(RuntimeError):
    """osascript failed for a reason other than permissions."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class MenuItemNotFoundError(LookupError):
    """The requested Logic menu item does not exist (wrong name or locale)."""


class MenuItemDisabledError(RuntimeError):
    """The menu item exists but is greyed out (e.g. needs a selected track)."""


class NoDocumentError(RuntimeError):
    """A key was about to go to Logic with no document open (LOGIC.md hazard 16: that leaves
    File-menu items reading disabled until Logic is relaunched)."""


class StaleMenusError(RuntimeError):
    """Logic's File-menu items read disabled with a document open (hazard 16) and the harness
    could not relaunch Logic safely (unsaved changes or an untitled document)."""


class LogicBusyError(TimeoutError):
    """Logic's main thread is blocked (e.g. searching the library for missing samples):
    Accessibility works for other apps but Logic shows no menu bar or windows."""


class ScreenLockedError(RuntimeError):
    """The Mac's screen is locked: Logic's windows are hidden from Accessibility."""


class UIElementNotFoundError(LookupError):
    """An AX element the script named is not there (yet): osascript -1719 "Invalid index" /
    "Can't get" while this process *is* trusted for Accessibility. Seen while Logic lays out a
    dialog (the bounce dialog's range group, 2026-12-10). Retry or report; never a permission."""


SCREEN_LOCKED_HELP = (
    "The Mac's screen is locked, so Logic's windows cannot be read or clicked "
    "(Accessibility reports no windows while locked).\n"
    "Fix: unlock the Mac, then retry. Project open/save via Automation still works.")


def screen_locked() -> bool | None:
    """True if the console user's screen is locked; None if it can't be told.

    Read from the IORegistry root's ``IOConsoleUsers`` (no permissions needed).
    While locked, System Events lists no windows for any app, which otherwise
    looks like an Accessibility denial (-1719).
    """
    try:
        out = subprocess.run(["ioreg", "-n", "Root", "-d1", "-a"],
                             capture_output=True, timeout=5).stdout
        root = plistlib.loads(out)
    except Exception:  # noqa: BLE001
        return None
    if isinstance(root, list):
        root = root[0] if root else {}
    uid = os.getuid()
    for user in root.get("IOConsoleUsers", []) or []:
        if user.get("kCGSSessionUserIDKey") == uid and user.get("kCGSSessionOnConsoleKey"):
            return bool(user.get("CGSSessionScreenIsLocked", False))
    return None


# ── AppleScript ─────────────────────────────────────────────────────────


def as_quote(text: str) -> str:
    """Return ``text`` as an AppleScript string literal."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _error_code(stderr: str) -> int | None:
    match = re.search(r"\((-?\d+)\)\s*$", stderr.strip())
    return int(match.group(1)) if match else None


def accessibility_trusted() -> bool | None:
    """AXIsProcessTrusted() for this process (the app that runs the CLI); None if unknown."""
    import ctypes
    import ctypes.util
    try:
        ax = ctypes.cdll.LoadLibrary(ctypes.util.find_library("ApplicationServices"))
        ax.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(ax.AXIsProcessTrusted())
    except (OSError, AttributeError):
        return None


def _missing_element(stderr: str) -> bool:
    """-1719 that names an element ("Invalid index", "Can't get ...") rather than a TCC denial."""
    low = stderr.lower()
    return (_error_code(stderr) == -1719 and not any(t in low for t in _ACCESSIBILITY_TEXT)
            and ("invalid index" in low or "can’t get" in low or "can't get" in low))


def classify_error(stderr: str) -> Exception:
    """Map osascript stderr to the right exception type."""
    code = _error_code(stderr)
    low = stderr.lower()
    msg = stderr.strip()
    if code in _ACCESSIBILITY_CODES or any(t in low for t in _ACCESSIBILITY_TEXT):
        return PermissionError(f"{ACCESSIBILITY_HELP}\n[osascript] {msg}")
    if code in _AUTOMATION_CODES or any(t in low for t in _AUTOMATION_TEXT):
        return PermissionError(f"{AUTOMATION_HELP}\n[osascript] {msg}")
    if code in _TIMEOUT_CODES:
        return TimeoutError(f"AppleEvent timed out (Logic may be showing a modal dialog): {msg}")
    if code in _NOT_FOUND_CODES:
        return MenuItemNotFoundError(msg)
    if code == _DISABLED_CODE:
        return MenuItemDisabledError(msg)
    if code == _NO_DOCUMENT_CODE:
        return NoDocumentError(msg)
    return AppleScriptError(msg or "osascript failed", code)


def run_applescript(script: str, timeout: float = 30.0) -> str:
    """Run AppleScript and return stdout (stripped).

    Raises PermissionError for TCC denials (Accessibility / Automation),
    TimeoutError, MenuItemNotFoundError, or AppleScriptError.
    """
    osascript = shutil.which("osascript")
    if not osascript:
        raise RuntimeError("osascript not found: this harness only runs on macOS.")
    try:
        proc = subprocess.run(
            [osascript, "-"],
            input=script,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(
            f"osascript did not return within {timeout:.0f}s "
            "(Logic may be blocked by a modal dialog)."
        ) from exc
    if proc.returncode != 0:
        err = classify_error(proc.stderr or proc.stdout)
        if isinstance(err, PermissionError) and screen_locked():
            raise ScreenLockedError(f"{SCREEN_LOCKED_HELP}\n[osascript] {err}")
        if isinstance(err, PermissionError) and err.args[0].startswith(ACCESSIBILITY_HELP) \
                and logic_ax_busy():
            raise LogicBusyError(f"{LOGIC_BUSY_HELP}\n[osascript] {proc.stderr.strip()}")
        if isinstance(err, PermissionError) and _missing_element(proc.stderr or "") \
                and accessibility_trusted():
            raise UIElementNotFoundError(f"Logic has no such UI element right now: "
                                         f"{(proc.stderr or '').strip()}")
        raise err
    return proc.stdout.strip()


LOGIC_BUSY_HELP = (
    "Logic is busy: its main thread is blocked, so it shows Accessibility no menu bar or windows "
    "(Accessibility itself works). Seen on Logic 12.4 while it searches the sound library for "
    "missing patch samples (LOGIC.md hazard 13); it recovers on its own after minutes. "
    "Wait (or run `doctor`) and retry.")

_AX_BUSY_SCRIPT = """
tell application "System Events"
  set f to count menu bars of (first process whose bundle identifier is "com.apple.finder")
  set l to count menu bars of (first process whose bundle identifier is "com.apple.logic10")
  return (f as text) & "," & (l as text)
end tell
"""


def logic_ax_busy() -> bool:
    """True if Logic runs, Accessibility works (Finder has a menu bar) but Logic has none."""
    try:
        proc = subprocess.run([shutil.which("osascript") or "osascript", "-"], input=_AX_BUSY_SCRIPT,
                              capture_output=True, text=True, timeout=15)
    except (subprocess.TimeoutExpired, OSError):
        return False
    if proc.returncode != 0:
        return False
    finder, _, logic = proc.stdout.strip().partition(",")
    return finder.strip() not in ("", "0") and logic.strip() == "0"


def wait_logic_responsive(timeout: float = 600.0, interval: float = 3.0) -> float:
    """Block until Logic's AX tree answers again; return the seconds waited.

    Raises LogicBusyError if Logic is still blocked after ``timeout``.
    """
    started = time.monotonic()
    while logic_ax_busy():
        if time.monotonic() - started >= timeout:
            raise LogicBusyError(f"{LOGIC_BUSY_HELP} Still blocked after {timeout:.0f}s.")
        time.sleep(interval)
    return round(time.monotonic() - started, 1)


TRACKS_WINDOW_TIMEOUT = 30.0


def wait_tracks_window(timeout: float = TRACKS_WINDOW_TIMEOUT) -> bool:
    """Wait until Accessibility lists a Logic Tracks window; True if it does in time.

    Logic 12.4 sometimes lists **no windows** over AX for a while after a project (re)opens,
    although the window is on screen (seen 3 times in full runs: `sounds load`, `transport goto`).
    The first miss activates Logic. Returns False (never raises) so callers can go on; Automation
    commands do not need the window. Without Accessibility it returns at once."""
    script = (f'tell application "System Events" to tell {LOGIC_PROCESS} to return '
              '(exists (first window whose name ends with " - Tracks"))')
    deadline = time.monotonic() + timeout
    activated = False
    while True:
        try:
            if run_applescript(script) == "true":
                return True
        except PermissionError:
            return False
        except (AppleScriptError, TimeoutError, UIElementNotFoundError):
            pass
        if time.monotonic() >= deadline:
            return False
        if not activated:
            activated = True
            try:
                activate_logic()
            except (AppleScriptError, TimeoutError):
                pass
        time.sleep(0.5)


def wait_until(predicate: Callable[[], T], timeout: float, interval: float = 0.5,
               what: str = "condition") -> T:
    """Poll ``predicate`` until it returns a truthy value or raise TimeoutError."""
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Timed out after {timeout:.0f}s waiting for {what}.")
        time.sleep(interval)


def find_new_files(directory: str, stem: str, extensions: Iterable[str], since: float) -> list[str]:
    """``directory/stem.<ext>`` files modified at/after ``since``, in ``extensions`` order."""
    exts = [e.lower().lstrip(".") for e in extensions]
    try:
        names = os.listdir(directory)
    except FileNotFoundError:
        return []
    found = []
    for name in names:
        base, _, ext = name.rpartition(".")
        full = os.path.join(directory, name)
        if base == stem and ext.lower() in exts and os.path.getmtime(full) >= since - 1:
            found.append(full)
    return sorted(found, key=lambda p: exts.index(p.rpartition(".")[2].lower()))


def wait_for_new_file(directory: str, stem: str, extensions: Iterable[str], since: float,
                      timeout: float, settle: float = 1.0) -> str:
    """Wait for the first-preferred new ``stem.<ext>`` file and for its size to stop changing."""
    exts = list(extensions)
    path = wait_until(lambda: (find_new_files(directory, stem, exts, since) or [None])[0],
                      timeout, what=f"{stem}.{{{','.join(exts)}}} in {directory}")
    last = -1
    while True:
        size = os.path.getsize(path)
        if size == last and size > 0:
            return path
        last = size
        time.sleep(settle)


# ── Logic process ───────────────────────────────────────────────────────


def find_logic() -> str:
    """Return the Logic Pro.app path or raise RuntimeError with install help."""
    override = os.environ.get("CLI_ANYTHING_LOGIC_PRO_APP")
    candidates: Iterable[str] = (override,) if override else DEFAULT_APP_PATHS
    for path in candidates:
        if path and os.path.isdir(path):
            return path
    if not override and shutil.which("mdfind"):
        out = subprocess.run(
            ["mdfind", f"kMDItemCFBundleIdentifier == '{LOGIC_BUNDLE_ID}'"],
            capture_output=True, text=True,
        ).stdout.split("\n")
        for path in out:
            if path.endswith(".app") and os.path.isdir(path):
                return path
    raise RuntimeError(
        "Logic Pro is not installed. Install it from the Mac App Store:\n"
        "  https://apps.apple.com/app/logic-pro/id634148309\n"
        "or set CLI_ANYTHING_LOGIC_PRO_APP=/path/to/Logic Pro.app"
    )


def logic_version(app_path: str) -> str | None:
    try:
        with open(os.path.join(app_path, "Contents", "Info.plist"), "rb") as f:
            return plistlib.load(f).get("CFBundleShortVersionString")
    except (OSError, plistlib.InvalidFileException):
        return None


def is_logic_running() -> bool:
    """True if Logic is running. Never launches it."""
    return run_applescript(f"return {LOGIC_APP} is running") == "true"


def activate_logic(timeout: float = 60.0) -> None:
    run_applescript(f"tell {LOGIC_APP} to activate", timeout=timeout)


_DIALOGS_SCRIPT = """
tell application "System Events" to tell %s
  set out to ""
  repeat with w in windows
    try
      if subrole of w is "AXDialog" then
        set AppleScript's text item delimiters to "|"
        set bn to (name of buttons of w) as text
        set AppleScript's text item delimiters to " "
        set out to out & (name of w as text) & tab & bn & tab & ((value of static texts of w) as text) & linefeed
      end if
    end try
  end repeat
  return out
end tell
"""


def list_dialogs() -> list[dict]:
    """Logic's dialog-type windows: [{"window", "buttons" (named only), "text"}]."""
    dialogs = []
    for line in run_applescript(_DIALOGS_SCRIPT % LOGIC_PROCESS).splitlines():
        parts = (line.split("\t") + ["", ""])[:3]
        name, buttons, text = parts
        dialogs.append({"window": "" if name == "missing value" else name,
                        "buttons": [b for b in buttons.split("|") if b and b != "missing value"],
                        "text": text.strip()})
    return dialogs


def _close_window(name: str) -> None:
    run_applescript(
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        f'  click (first button of window {as_quote(name)} whose subrole is "AXCloseButton")\n'
        "end tell")


def _click_dialog_button(button: str) -> None:
    dismiss_alert(button)


def launch_logic(timeout: float = 240.0, quiet_polls: int = 6) -> dict:
    """Start Logic Pro if needed and clear its launch popups.

    While Logic starts, every dialog is logged. Informational notices whose only
    button is OK are acknowledged; the Settings window Logic restores at launch is
    closed (it is not modal but it fronts the main window). Anything else that
    asks a question raises LogicAlertError with its text, untouched.
    Returns {"launched", "seconds", "handled": [ {window, text, action} ]}.
    """
    if is_logic_running():
        return {"launched": False, "seconds": 0.0, "handled": _after_crash_cleanup()}
    started = time.monotonic()
    run_applescript(f"tell {LOGIC_APP} to activate", timeout=timeout)
    handled: list[dict] = []
    quiet = 0
    deadline = started + timeout
    while time.monotonic() < deadline:
        time.sleep(0.5)
        try:
            dialogs = list_dialogs()
        except (AppleScriptError, TimeoutError):
            quiet = 0  # still starting up
            continue
        acted = False
        for d in dialogs:
            if d["window"] == "Settings" and not d["buttons"]:
                _close_window("Settings")
                handled.append({**d, "action": "closed Settings window"})
                acted = True
            elif d["buttons"] == ["OK"]:
                _click_dialog_button("OK")
                handled.append({**d, "action": "clicked OK"})
                acted = True
            elif d["buttons"]:
                raise LogicAlertError(
                    f"Logic showed a launch dialog that needs a decision: {d['text']!r} "
                    f"(buttons {d['buttons']}). Answer it in Logic and retry.")
        quiet = 0 if (acted or dialogs) else quiet + 1
        if quiet >= quiet_polls:  # ~3 s with no popups
            try:
                run_applescript(f"tell {LOGIC_APP} to count documents")
                handled += _after_crash_cleanup()
                return {"launched": True, "seconds": round(time.monotonic() - started, 1),
                        "handled": handled}
            except (AppleScriptError, TimeoutError):
                quiet = 0
    raise TimeoutError(f"Logic did not finish launching within {timeout:.0f}s")


_CRASH_NOTICE_SCRIPT = """
tell application "System Events"
  if not (exists process "UserNotificationCenter") then return ""
  tell process "UserNotificationCenter"
    repeat with w in (every window)
      set t to ""
      try
        set t to (value of every static text of w) as text
      end try
      if t contains "Logic Pro quit unexpectedly" and (name of every button of w) contains "Ignore" then
        click button "Ignore" of w
        return t
      end if
    end repeat
  end tell
  return ""
end tell
"""


def _after_crash_cleanup() -> list[dict]:
    """After Logic crashed: dismiss macOS's "Logic Pro quit unexpectedly" notice (Ignore: no
    report is sent) and Logic's project chooser. The notice floats over the track headers, so
    the harness's real clicks hit it instead of Logic (2026-12-09, after hazard 15)."""
    handled = []
    text = run_applescript(_CRASH_NOTICE_SCRIPT)
    if text:
        handled.append({"window": "UserNotificationCenter", "text": text[:200],
                        "action": "clicked Ignore on the crash notice"})
    return handled + _close_project_chooser()


def _close_project_chooser() -> list[dict]:
    """Close the "Choose a Project" window Logic shows after it restarts from a crash (12.4:
    it ignores `startupAction` then, and `--new-project` imports fail while it is up)."""
    names = run_applescript(f'tell application "System Events" to tell {LOGIC_PROCESS} '
                            "to get name of every window").split(", ")
    if "Choose a Project" not in names:
        return []
    _close_window("Choose a Project")
    return [{"window": "Choose a Project", "text": "", "action": "closed project chooser"}]


# ── GUI scripting (needs Accessibility) ─────────────────────────────────


def _menu_ref(menu_bar: str, item: str, sub_item: str | None) -> str:
    bar = f"menu bar item {as_quote(menu_bar)} of menu bar 1"
    if sub_item is None:
        return f"menu item {as_quote(item)} of menu 1 of {bar}"
    return f"menu item {as_quote(sub_item)} of menu 1 of menu item {as_quote(item)} of menu 1 of {bar}"


def list_menu_items(menu_bar: str, item: str | None = None) -> list[str]:
    """Names of items in a Logic menu (or submenu). Needs Accessibility."""
    bar = f"menu bar item {as_quote(menu_bar)} of menu bar 1"
    target = f"menu 1 of {bar}" if item is None else f"menu 1 of menu item {as_quote(item)} of menu 1 of {bar}"
    script = (
        'set AppleScript\'s text item delimiters to linefeed\n'
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        f"  return (name of every menu item of {target}) as text\n"
        "end tell"
    )
    return [n for n in run_applescript(script).split("\n") if n and n != "missing value"]


class LogicAlertError(RuntimeError):
    """A Logic modal alert is open; while it is, Logic ignores clicks and menus."""


# Errors after which the harness must stop driving Logic rather than try something else
# (X1 C7): the screen is locked, Logic is asking something, no document is open, or the File
# menu is stale. A retry or fallback would act on a Logic in an unknown state.
SAFETY_ERRORS = (ScreenLockedError, LogicAlertError, NoDocumentError, StaleMenusError)


# Informational alerts that only have an OK button and do not change the project.
# "No input source selected!" appears when an audio track is selected while Logic
# has no audio input device/permission.
BENIGN_ALERTS = ("No input source selected!",)


def pending_alert() -> str | None:
    """Text of an open Logic alert, or None.

    An alert is an AXDialog window with at least one *named* button (OK, Cancel,
    No…). Logic's Settings window is also an AXDialog but only has the unnamed
    close/minimise/zoom buttons; it is restored at launch and is not modal, so it
    must not block automation. File panels (Open/Save/Bounce/Import) are excluded.
    """
    script = (
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        '  set out to ""\n'
        "  repeat with w in windows\n"
        "    try\n"
        '      if subrole of w is "AXDialog" and not (exists button "Open" of w) '
        'and not (exists button "Save" of w) and not (exists button "Bounce" of w) '
        'and not (exists button "Import" of w) and not (exists button "Export" of w) then\n'
        '        set AppleScript\'s text item delimiters to "|"\n'
        "        set bn to (name of buttons of w) as text\n"
        '        set AppleScript\'s text item delimiters to " "\n'
        '        set out to out & bn & tab & ((value of static texts of w) as text) & linefeed\n'
        "      end if\n"
        "    end try\n"
        "  end repeat\n"
        "  return out\n"
        "end tell"
    )
    for line in run_applescript(script).splitlines():
        buttons, _, text = line.partition("\t")
        named = [b for b in buttons.split("|") if b and b != "missing value"]
        if named:
            return text.strip() or f"(alert with buttons {named})"
    return None


def dismiss_alert(button: str = "OK") -> None:
    run_applescript(
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        "  repeat with w in windows\n"
        "    try\n"
        f'      if subrole of w is "AXDialog" and (exists button {as_quote(button)} of w) then\n'
        f"        click button {as_quote(button)} of w\n"
        "        return\n"
        "      end if\n"
        "    end try\n"
        "  end repeat\n"
        "end tell")


_PLUGIN_WINDOWS_SCRIPT = """
tell application "System Events" to tell %s
  set found to {}
  repeat with w in windows
    try
      if subrole of w is "AXDialog" and (value of static text 1 of w) is "View:" then
        set n to (name of w as text)
        if n is not in {%s} then
          set end of found to n
          if %s then click (first button of w whose description is "close")
        end if
      end if
    end try
  end repeat
  set AppleScript's text item delimiters to linefeed
  return found as text
end tell
"""


def _plugin_windows(close: bool, keep=()) -> list[str]:
    script = _PLUGIN_WINDOWS_SCRIPT % (LOGIC_PROCESS, ", ".join(as_quote(n) for n in keep),
                                       "true" if close else "false")
    return [n for n in run_applescript(script).splitlines() if n.strip()]


def plugin_windows() -> list[str]:
    """The names of open plug-in windows (see ``close_plugin_windows``); nothing is changed."""
    return _plugin_windows(False)


def close_plugin_windows(keep=()) -> list[str]:
    """Close open plug-in windows (a dialog-type window starting with "View:", named after its
    track or strip), except those named in ``keep``; return their names. Logic opens one while
    the Mackie Control shows that plug-in's parameter pages (measured 2026-12-11) and closes it
    when the surface leaves them; one left open reads as an alert ("View: Bitcrusher Dusty
    Fingers") and blocks a bounce. Reading the inserts (`mix status`) left the drum track's open
    (Missing Eight, 2026-12-17). Its close button has no subrole, only the description "close"."""
    return _plugin_windows(True, keep)


def require_no_alert() -> None:
    """Close plug-in windows and dismiss known informational alerts; raise LogicAlertError
    for anything else."""
    close_plugin_windows()
    text = pending_alert()
    for _ in range(3):
        if not text or not any(b in text for b in BENIGN_ALERTS):
            break
        dismiss_alert("OK")
        time.sleep(0.3)
        text = pending_alert()
    if text:
        raise LogicAlertError(
            f"Logic Pro is showing an alert: {text!r}. Dismiss it in Logic (or answer it "
            "with the relevant CLI option) and retry; Logic ignores input while it is open.")


def menu_item_enabled(menu_bar: str, item: str, sub_item: str | None = None) -> bool:
    """Whether a Logic menu item is enabled (AppKit's current validation state).

    The menu is deliberately NOT opened: opening Logic's menus through AX and
    dismissing them has crashed Logic Pro 11.2.2 (AppKit performs a post-tracking
    action on dismissal, see LOGIC.md).
    """
    script = (f'tell application "System Events" to tell {LOGIC_PROCESS} '
              f"to return enabled of {_menu_ref(menu_bar, item, sub_item)}")
    return run_applescript(script) == "true"


def menu_key_equivalent(menu_bar: str, item: str, sub_item: str | None = None
                        ) -> tuple[str, list[str]] | None:
    """The item's key equivalent as (character, modifiers for ``send_keystroke``), read over AX
    (``AXMenuItemCmdChar`` / ``AXMenuItemCmdModifiers``: 0 = Command, +1 Shift, +2 Option,
    +4 Control, +8 no Command), or None. Logic acts on it even while the item's AX flag is stale
    (measured 2026-12-11: ⌘B opened the bounce dialog while the item read disabled)."""
    ref = _menu_ref(menu_bar, item, sub_item)
    script = (f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
              f'  set c to value of attribute "AXMenuItemCmdChar" of {ref}\n'
              f'  set m to value of attribute "AXMenuItemCmdModifiers" of {ref}\n'
              "end tell\n"
              'if c is missing value then return ""\n'
              'return c & tab & (m as text)')
    out = run_applescript(script)
    if not out.strip() or "\t" not in out:
        return None
    char, mods = out.split("\t", 1)
    if len(char) != 1 or not char.strip():
        return None
    bits = int(mods or 0)
    names = [n for flag, n in ((1, "shift"), (2, "option"), (4, "control")) if bits & flag]
    return char, ([] if bits & 8 else ["command"]) + names


def trigger_menu(menu_bar: str, item: str, sub_item: str | None = None, timeout: float = 30.0,
                 check_enabled: bool = True) -> None:
    """AX-press ``menu_bar > item [> sub_item]`` in Logic Pro without opening the menu.

    Raises MenuItemNotFoundError (listing the names that do exist) for a wrong
    name and MenuItemDisabledError for a greyed-out item: a press on a disabled
    item would otherwise "succeed" silently and do nothing.
    """
    require_no_alert()
    ref = _menu_ref(menu_bar, item, sub_item)
    path = " > ".join(p for p in (menu_bar, item, sub_item) if p)
    script = (
        f"tell {LOGIC_APP} to activate\n"
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        "  set frontmost to true\n"
        + (f"  if not (enabled of {ref}) then error {as_quote('Menu item is disabled: ' + path)}"
           f" number {_DISABLED_CODE}\n" if check_enabled else "")
        + f"  click {ref}\n"
        "end tell"
    )
    try:
        run_applescript(script, timeout=timeout)
    except MenuItemNotFoundError as exc:
        try:
            available = list_menu_items(menu_bar, item if sub_item else None)
        except Exception:  # noqa: BLE001 - best-effort diagnostics only
            available = []
        raise MenuItemNotFoundError(
            f"Menu item not found: {path}. Available: {available or 'unknown'}"
        ) from exc


_FIND_BY_DESC = """
on findByDesc(e, target, depth)
  tell application "System Events"
    set d to ""
    try
      set d to description of e
    end try
    if d is target then return e
    if depth > 8 or d is in {"Control Bar", "Inspector", "Library", "Tracks contents", "Tracks time ruler", "Tracks legend", "Browser", "Editors", "Mixer"} then return missing value
    try
      repeat with c in (UI elements of e)
        set r to my findByDesc(contents of c, target, depth + 1)
        if r is not missing value then return r
      end repeat
    end try
    return missing value
  end tell
end findByDesc
"""
# D19: finding "Tracks header" walks the window's AX tree (1.3 s of a 1.5 s read, measured
# 2026-12-12 on a 3-track project); the rows themselves read in one bulk event each. The element's
# path (child indices from the window) is kept for the process and checked on every read.
_HEADER_ROWS = """
  if description of hdrGroup is not "Tracks header" then return "MOVED"
  set viewEl to value of attribute "AXParent" of hdrGroup
  set {vx, vy} to position of viewEl
  set {vw, vh} to size of viewEl
  set rs to role of every UI element of hdrGroup
  set ds to description of every UI element of hdrGroup
  set ps to position of every UI element of hdrGroup
  set ss to size of every UI element of hdrGroup
  set n to count of rs
  if (count of ds) is not n or (count of ps) is not n or (count of ss) is not n then return "CHANGED"
  set out to out & "VIEW" & tab & vx & tab & vy & tab & vw & tab & vh & linefeed
  repeat with k from 1 to count of rs
    if item k of rs is "AXLayoutItem" then
      set {px, py} to item k of ps
      set nx to px + 60
      try
        set nx to item 1 of (position of text field 1 of UI element k of hdrGroup)
      end try
      set out to out & (item k of ds) & tab & px & tab & py & tab & (item 1 of item k of ss) & tab & (item 2 of item k of ss) & tab & nx & linefeed
    end if
  end repeat
  return out
"""
_TRACK_HEADER_FIND_SCRIPT = """
on pathTo(e, target, depth, acc)
  tell application "System Events"
    set d to ""
    try
      set d to description of e
    end try
    if d is target then return acc
    if depth > 8 or d is in {"Control Bar", "Inspector", "Library", "Tracks contents", "Tracks time ruler", "Tracks legend", "Browser", "Editors", "Mixer"} then return missing value
    try
      set i to 0
      repeat with c in (UI elements of e)
        set i to i + 1
        set r to my pathTo(contents of c, target, depth + 1, acc & {i})
        if r is not missing value then return r
      end repeat
    end try
    return missing value
  end tell
end pathTo
tell application "System Events" to tell %s
  set w to first window whose name ends with " - Tracks"
  set p to my pathTo(w, "Tracks header", 0, {})
  if p is missing value then error "Logic's Tracks header was not found in the AX tree"
  set hdrGroup to w
  repeat with i in p
    set hdrGroup to UI element (contents of i) of hdrGroup
  end repeat
  set AppleScript's text item delimiters to ","
  set out to "PATH" & tab & (p as text) & linefeed
  set AppleScript's text item delimiters to ""
""" + _HEADER_ROWS + """end tell
"""
_TRACK_HEADER_DIRECT_SCRIPT = """
tell application "System Events" to tell %s
  set w to first window whose name ends with " - Tracks"
  set hdrGroup to %s
  set out to ""
""" + _HEADER_ROWS + """end tell
"""
_HEADER_PATH: list[int] | None = None


def _header_ref(path: list[int]) -> str:
    ref = "w"
    for i in path:
        ref = f"UI element {int(i)} of ({ref})"
    return ref


AX_PATHS_FILE = "ax_paths.json"   # the header path, kept between CLI calls (harness home)


def _ax_paths_file():
    import os
    from pathlib import Path
    home = os.environ.get("CLI_ANYTHING_LOGIC_PRO_HOME", Path.home() / ".cli-anything-logic-pro")
    return Path(home).expanduser() / AX_PATHS_FILE


def _load_header_path() -> list[int] | None:
    import json
    try:
        path = json.loads(_ax_paths_file().read_text()).get("tracks_header")
        return [int(i) for i in path] if path else None
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def _save_header_path(path: list[int]) -> None:
    import json
    f = _ax_paths_file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"tracks_header": path}))
        tmp.replace(f)
    except OSError:
        pass                      # only costs the next process a search


HEADER_READ_TRIES = 5   # a track added between the bulk reads makes the lists differ in size


def _read_track_headers_raw() -> str:
    """The header rows, read again while Logic adds or removes a row between the bulk reads (the
    script answers "CHANGED" when the lists differ in size)."""
    for _ in range(HEADER_READ_TRIES):
        raw = _read_track_headers_once()
        if raw.strip() != "CHANGED":
            return raw
        time.sleep(0.1)
    raise RuntimeError("Logic's track headers kept changing while they were read.")


def _read_track_headers_once() -> str:
    """The header rows, straight through the kept path when it still holds, else found. The path
    is kept for the process and in the harness home for the next CLI call."""
    global _HEADER_PATH
    if _HEADER_PATH is None:
        _HEADER_PATH = _load_header_path()
    if _HEADER_PATH:
        try:
            raw = run_applescript(_TRACK_HEADER_DIRECT_SCRIPT % (LOGIC_PROCESS, _header_ref(_HEADER_PATH)))
            if raw.strip() != "MOVED":
                return raw
        except (AppleScriptError, UIElementNotFoundError):
            pass
        _HEADER_PATH = None
    raw = run_applescript(_TRACK_HEADER_FIND_SCRIPT % LOGIC_PROCESS)
    first, _, rest = raw.partition("\n")
    if first.startswith("PATH\t"):
        _HEADER_PATH = [int(i) for i in first.split("\t", 1)[1].split(",") if i.strip()]
        _save_header_path(_HEADER_PATH)
        return rest
    return raw


_METRONOME_SCRIPT = _FIND_BY_DESC + """
on findByName(e, target, depth)
  tell application "System Events"
    try
      if (role of e is "AXCheckBox") and (name of e is target) then return e
    end try
    if depth > 6 then return missing value
    try
      repeat with c in (UI elements of e)
        set r to my findByName(contents of c, target, depth + 1)
        if r is not missing value then return r
      end repeat
    end try
    return missing value
  end tell
end findByName
tell application "System Events" to tell %s
  set w to first window whose name ends with " - Tracks"
  set cbar to my findByDesc(w, "Control Bar", 0)
  if cbar is missing value then return "none"
  set c to my findByName(cbar, "Metronome Click", 0)
  if c is missing value then return "none"
  set prev to value of c as integer
  %s
  return (prev as text) & tab & (value of c as integer as text)
end tell
"""


def metronome_click(on: bool | None = None) -> tuple[bool, bool] | None:
    """Read (and with ``on``, set) the Control Bar's *Metronome Click* button.

    Returns (before, after), or None when the button is not in the Control Bar
    (customized away). Logic prints the click into bounces, so ``audio bounce``
    switches it off for the render and restores it afterwards.
    """
    action = ""
    if on is not None:
        action = (f"if prev is not {1 if on else 0} then\n"
                  '    perform action "AXPress" of c\n    delay 0.3\n  end if')
    out = run_applescript(_METRONOME_SCRIPT % (LOGIC_PROCESS, action), timeout=60)
    if out.strip() == "none":
        return None
    before, _, after = out.strip().partition("\t")
    return before == "1", after == "1"


_TRACK_DESC_RE = re.compile(r'^Track\s+(\d+)\s+[“"](.*?)[”"]\s*(?:,\s*(.*))?$')


def parse_track_headers(raw: str) -> list[dict]:
    """Parse header lines ``Track 2 “Audio 1”, input monitoring<TAB>x<TAB>y<TAB>w<TAB>h<TAB>nameX``.

    Returns [{"index", "name", "flags", "frame": [x, y, w, h], "name_x", "visible"}].
    Flags are the states Logic appends (muted, solo, input monitoring, ...).
    A ``VIEW`` line gives the header scroll area's frame for visibility checks.
    """
    view = None
    tracks = []
    for line in raw.splitlines():
        parts = line.split("\t")
        if parts[0] == "VIEW" and len(parts) == 5:
            view = [int(float(v)) for v in parts[1:]]
            continue
        m = _TRACK_DESC_RE.match(parts[0].strip())
        if not m:
            continue
        flags = [f.strip() for f in (m.group(3) or "").split(",") if f.strip()]
        track = {"index": int(m.group(1)), "name": m.group(2), "flags": flags}
        if len(parts) >= 6:
            x, y, w, h, nx = (int(float(v)) for v in parts[1:6])
            track["frame"] = [x, y, w, h]
            track["name_x"] = nx
            track["visible"] = view is None or view[1] <= y and y + h <= view[1] + view[3] - HEADER_EDGE
            if view is not None:
                track["view"] = view
        tracks.append(track)
    return tracks


# Pixels at the bottom of the header column kept clear: the Tracks area's horizontal scroll bar
# overlays it, and a click on a half-hidden header there selected the track above (2026-12-10).
HEADER_EDGE = 20


def logic_track_headers() -> list[dict]:
    """Tracks shown in Logic's Tracks area, read from the AX tree (Accessibility).

    Only tracks laid out in the header column are listed; tracks inside a
    collapsed stack or hidden with Hide/Show are not.
    """
    last: Exception | None = None
    for _ in range(20):  # a just-opened project window needs a moment to lay out
        try:
            return parse_track_headers(_read_track_headers_raw())
        except (AppleScriptError, UIElementNotFoundError) as exc:
            if "Tracks header" not in str(exc) and "Can’t get" not in str(exc):
                raise
            last = exc
            time.sleep(0.5)
    raise RuntimeError(f"Could not read Logic's track headers: {last}")


_REGIONS_SCRIPT = _FIND_BY_DESC + """
tell application "System Events" to tell %s
  set w to first window whose name ends with " - Tracks"
  set area to my findByDesc(w, "Tracks contents", 0)
  if area is missing value then error "Logic's Tracks contents were not found in the AX tree"
  set out to ""
  repeat with lane in (UI elements of area)
    set out to out & "LANE" & tab & (description of lane) & linefeed
    repeat with r in (UI elements of lane)
      try
        if role of r is "AXLayoutItem" then
          set h to ""
          try
            set h to value of attribute "AXHelp" of r
          end try
          set sz to ""
          try
            set sz to value of attribute "AXSizeDescription" of r
          end try
          set sel to false
          try
            set sel to value of attribute "AXSelected" of r
          end try
          set out to out & "REGION" & tab & (description of r) & tab & h & tab & sz & tab & (sel as text) & linefeed
        end if
      end try
    end repeat
  end repeat
  return out
end tell
"""
# "Region starts at 5 bars  and ends at 7 bars , Audio region. ..." (Logic 11.2.2). After
# Analyze Chords (D3) Logic lists the region's chords between the end and the kind (12.4):
# "... ends at 57 bars , b flat major 6 1 bar , c minor 7 1 bar 4 beats ... , MIDI region."
_POSITION_TEXT = r"(?:\d+\s*(?:bar|beat|division|tick)s?\s*)+"
_REGION_HELP_RE = re.compile(
    rf"starts at (?P<start>{_POSITION_TEXT})\s*and ends at (?P<end>{_POSITION_TEXT})"
    r"(?:,.*?)?,\s*(?P<kind>\w+(?: \w+)?) region\.")
_POSITION_WORDS_RE = re.compile(r"(\d+)\s*(bar|beat|division|tick)s?")


def parse_position_words(text: str) -> dict:
    """'5 bars ' -> {'bar': 5}; '7 bars 3 beats' -> {'bar': 7, 'beat': 3}."""
    return {unit: int(n) for n, unit in _POSITION_WORDS_RE.findall(text)}


def parse_regions(raw: str) -> list[dict]:
    """Parse ``_REGIONS_SCRIPT`` output into one entry per track lane.

    Returns [{"index", "name", "regions": [{"name", "kind", "start", "end",
    "start_bar", "end_bar", "length", "selected"}]}]. Bars come from the
    region's AX help text; ``start_bar``/``end_bar`` are None when Logic
    reports a position that is not on a bar line.
    """
    lanes: list[dict] = []
    for line in raw.splitlines():
        parts = line.split("\t")
        if parts[0] == "LANE" and len(parts) >= 2:
            m = _TRACK_DESC_RE.match(parts[1].strip())
            lanes.append({"index": int(m.group(1)) if m else None,
                          "name": m.group(2) if m else parts[1].strip(), "regions": []})
        elif parts[0] == "REGION" and len(parts) >= 5 and lanes:
            m = _REGION_HELP_RE.search(parts[2])
            region = {"name": parts[1], "kind": None, "start": None, "end": None,
                      "start_bar": None, "end_bar": None,
                      "length": parts[3].strip() or None, "selected": parts[4].strip() == "true"}
            if m:
                start, end = parse_position_words(m["start"]), parse_position_words(m["end"])
                region.update(kind=m["kind"].lower().replace(" ", "_"), start=m["start"].strip(),
                              end=m["end"].strip(),
                              start_bar=start.get("bar") if set(start) == {"bar"} else None,
                              end_bar=end.get("bar") if set(end) == {"bar"} else None)
            lanes[-1]["regions"].append(region)
    return [lane for lane in lanes if lane["index"] is not None]


def logic_regions() -> list[dict]:
    """Regions per track in Logic's Tracks area, read from the AX tree (Accessibility)."""
    return parse_regions(run_applescript(_REGIONS_SCRIPT % LOGIC_PROCESS, timeout=60))


_CHORD_TRACK_SCRIPT = _FIND_BY_DESC + """
tell application "System Events" to tell %s
  set w to first window whose name ends with " - Tracks"
  set ruler to my findByDesc(w, "Tracks time ruler", 0)
  if ruler is missing value then error "Logic's Tracks time ruler was not found in the AX tree"
  set out to ""
  repeat with g in (UI elements of ruler)
    try
      if description of g is "Chords" then
        repeat with c in (UI elements of g)
          set d to description of c
          if d starts with "chord group" then
            set h to ""
            try
              set h to value of attribute "AXHelp" of c
            end try
            set out to out & "GROUP" & tab & d & tab & h & linefeed
          end if
        end repeat
      end if
    end try
  end repeat
  return out
end tell
"""
_CHORD_ROOT_RE = re.compile(r"^([a-g])(?:\s+(sharp|flat))?\s*(.*)$")


def parse_chord_track(raw: str) -> list[dict]:
    """Parse ``_CHORD_TRACK_SCRIPT`` output: one entry per chord on Logic's Chord Track.

    Logic's AX help reads "Chord group starts at: 1 bar , a minor 1 bar , f major 2 bars , ...".
    ``start_beats`` counts quarters from bar 1 (4/4); ``bar`` is the bar when the start lies on a
    bar line after rounding to the 1/16 grid (measured: Logic can place a chord one tick early)."""
    from cli_anything.logic_pro.core.project import position_beats
    chords: list[dict] = []
    for line in raw.splitlines():
        parts = line.split("\t")
        if parts[0] != "GROUP" or len(parts) < 3:
            continue
        help_text = parts[2].split(":", 1)[-1]
        for piece in [p.strip() for p in re.split(r"\s*,\s*", help_text)][1:]:
            m = re.match(r"^(.*?)\s*(\d.*)$", piece)
            if not m or not m.group(1):
                continue
            name = m.group(1).strip()
            beats = position_beats(parse_position_words(m.group(2)))
            grid = round(beats * 4) / 4
            root = _CHORD_ROOT_RE.match(name)
            chords.append({
                "name": name,
                "root": (root.group(1).upper() + {"sharp": "#", "flat": "b"}.get(root.group(2) or "", ""))
                if root else None,
                "quality": (root.group(3).strip() or None) if root else None,
                "start": m.group(2).strip(), "start_beats": round(beats, 6),
                "bar": int(grid // 4) + 1 if grid % 4 == 0 else None})
    return chords


def logic_chord_track() -> list[dict]:
    """The chords on Logic's Chord Track, read from the Tracks time ruler (Accessibility)."""
    return parse_chord_track(run_applescript(_CHORD_TRACK_SCRIPT % LOGIC_PROCESS, timeout=60))


def post_click(x: float, y: float) -> None:
    """Post a real left-click at global screen point (x, y) via CoreGraphics.

    System Events ``click at`` only AX-presses the element under the point, which
    Logic's custom track views ignore; a HID-level event is what selects a track.
    Moves the user's mouse pointer. Needs Accessibility for the calling process.
    """
    import ctypes
    import ctypes.util

    cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("ApplicationServices"))
    cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))

    class CGPoint(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

    if screen_locked():
        raise ScreenLockedError(SCREEN_LOCKED_HELP)
    cg.CGPreflightPostEventAccess.restype = ctypes.c_bool
    if not cg.CGPreflightPostEventAccess():
        raise PermissionError(ACCESSIBILITY_HELP)
    cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
    cg.CGEventCreateMouseEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, CGPoint, ctypes.c_uint32]
    cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    point = CGPoint(float(x), float(y))
    for event_type in (5, 1, 2):  # mouse moved, left down, left up
        event = cg.CGEventCreateMouseEvent(None, event_type, point, 0)
        cg.CGEventPost(0, event)  # kCGHIDEventTap
        cf.CFRelease(event)
        time.sleep(0.08)


_EXPANDED_STACKS_SCRIPT = _FIND_BY_DESC + """
tell application "System Events" to tell %s
  set w to first window whose name ends with " - Tracks"
  set hdrGroup to my findByDesc(w, "Tracks header", 0)
  if hdrGroup is missing value then error "Logic's Tracks header was not found in the AX tree"
  set out to ""
  set i to 0
  repeat with li in (UI elements of hdrGroup)
    if role of li is "AXLayoutItem" then
      set i to i + 1
      try
        set t to (first UI element of li whose role is "AXDisclosureTriangle")
        if (value of t) is 1 then
          set {px, py} to position of t
          set {sw, sh} to size of t
          set out to out & i & tab & px & tab & py & tab & sw & tab & sh & linefeed
        end if
      end try
    end if
  end repeat
  return out
end tell
"""
_SCROLL_TRACKS_SCRIPT = _FIND_BY_DESC + """
tell application "System Events" to tell %s
  set w to first window whose name ends with " - Tracks"
  set area to my findByDesc(w, "Tracks contents", 0)
  if area is missing value then error "Logic's Tracks contents were not found in the AX tree"
  set sb to (first scroll bar of (value of attribute "AXParent" of area) whose value of attribute "AXOrientation" is "AXVerticalOrientation")
  set value of sb to %s
end tell
"""


def scroll_tracks_to_top() -> None:
    """Scroll the Tracks area to its first track (AX value of the vertical scroll bar)."""
    try:
        run_applescript(_SCROLL_TRACKS_SCRIPT % (LOGIC_PROCESS, "0"))
    except AppleScriptError as exc:
        if "scroll bar" not in str(exc):   # no vertical scroll bar: everything fits
            raise
    time.sleep(0.3)


def wait_tracks_settled(timeout: float = 6.0, quiet: float = 1.0) -> int:
    """Wait until the Tracks area's track count holds for ``quiet`` seconds; return it.

    A Drum Machine Designer kit's stack and pad sub-tracks appear a moment after the
    Library reports the patch loaded (12.4)."""
    deadline = time.monotonic() + timeout
    count, since = len(logic_track_headers()), time.monotonic()
    while time.monotonic() < deadline:
        time.sleep(0.25)
        n = len(logic_track_headers())
        if n != count:
            count, since = n, time.monotonic()
        elif time.monotonic() - since >= quiet:
            break
    return count


def collapse_track_stacks(max_stacks: int = 16) -> int:
    """Close every open Track Stack so the Tracks area shows one track per stack.

    Some kits (Drum Machine Designer, e.g. "Dusty Fingers" on 12.4) load as a Summing Stack
    shown open, with one sub-track per pad: track numbers after it shift, and ``audio
    verify`` saw 24 tracks without stems. The stack's disclosure triangle ignores AX press
    and AX value (measured: both leave it at 1), so it is clicked; the Tracks area is first
    scrolled to the top over AX. Returns the number of stacks closed."""
    closed = 0
    for _ in range(max_stacks):
        rows = [r.split("\t") for r in
                run_applescript(_EXPANDED_STACKS_SCRIPT % LOGIC_PROCESS).splitlines() if r.strip()]
        if not rows:
            return closed
        scroll_tracks_to_top()
        rows = [r.split("\t") for r in
                run_applescript(_EXPANDED_STACKS_SCRIPT % LOGIC_PROCESS).splitlines() if r.strip()]
        headers = {h["index"]: h for h in logic_track_headers()}
        index, x, y, w, h = (float(v) for v in rows[0])
        if not headers.get(int(index), {}).get("visible", False):
            raise RuntimeError(f"Track {int(index)} is an open Track Stack scrolled out of view; "
                               "close it in Logic (its disclosure triangle) and retry.")
        require_no_alert()
        activate_logic()
        time.sleep(0.2)
        post_click(x + w / 2, y + h / 2)
        time.sleep(0.8)
        closed += 1
    raise RuntimeError(f"More than {max_stacks} Track Stacks stayed open")


def click_track_header(track: dict) -> None:
    """Select a track by clicking its header's track-number column (x+12).

    Not the icon area: on a Track Stack header (a Drum Machine Designer kit) the disclosure
    triangle sits there, and a click on it opens the stack instead of selecting it (12.4,
    measured 2026-12-09: header x 914, triangle x 941-963, the old point 954). The open stack
    then adds 24 pad lanes, so every later AX walk of the Tracks area took ~23 s instead of ~3 s.
    x+12 selected instrument, audio and stack tracks alike (AXSelected read back)."""
    if "frame" not in track:
        raise RuntimeError("Track header geometry unavailable")
    if not track.get("visible", True):
        track = reveal_track_header(track["index"])
    require_no_alert()
    x, y, _w, h = track["frame"]
    activate_logic()
    time.sleep(0.3)
    post_click(x + 12, y + h // 2)
    time.sleep(0.4)
    require_no_alert()  # selecting an audio track can raise "No input source selected!"


def track_header(headers: list[dict], number: int) -> dict:
    """The header of Logic's track ``number`` (the number Logic shows, as ``track list`` and
    ``project regions`` report it). A Drum Machine Designer kit is a Track Stack whose 24 pad
    tracks are numbered too, so numbers and on-screen positions differ below one."""
    for header in headers:
        if header["index"] == number:
            return header
    raise LookupError(f"Track {number} does not exist; Logic shows tracks "
                      f"{[h['index'] for h in headers]} (the pads of a closed Drum Machine "
                      "Designer kit are numbered but not shown)")


def post_scroll(x: float, y: float, pixels: int) -> None:
    """Post a real scroll-wheel event at (x, y): ``pixels`` > 0 scrolls the content down
    (shows what is below). Logic's Tracks area ignores AXScrollToVisible and AX writes to its
    scroll bar's value (measured 12.4); a HID-level wheel event scrolls it 1:1 in pixels."""
    import ctypes
    import ctypes.util

    cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("ApplicationServices"))
    cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))

    class CGPoint(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

    if screen_locked():
        raise ScreenLockedError(SCREEN_LOCKED_HELP)
    cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
    cg.CGEventCreateMouseEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, CGPoint, ctypes.c_uint32]
    cg.CGEventCreateScrollWheelEvent2.restype = ctypes.c_void_p
    cg.CGEventCreateScrollWheelEvent2.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                                                  ctypes.c_int32, ctypes.c_int32, ctypes.c_int32]
    cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    move = cg.CGEventCreateMouseEvent(None, 5, CGPoint(float(x), float(y)), 0)  # wheel goes to the pointer
    cg.CGEventPost(0, move)
    cf.CFRelease(move)
    time.sleep(0.08)
    wheel = cg.CGEventCreateScrollWheelEvent2(None, 0, 1, -int(pixels), 0, 0)  # 0 = pixel units
    cg.CGEventPost(0, wheel)
    cf.CFRelease(wheel)


def reveal_track_header(number: int, attempts: int = 12) -> dict:
    """Scroll the Tracks area until track ``number``'s header is wholly in view; return it."""
    activated = False
    for _ in range(attempts):
        header = track_header(logic_track_headers(), number)
        view = header.get("view")
        if header.get("visible", True) or view is None or "frame" not in header:
            return header
        if not activated:
            activate_logic()
            activated = True
            time.sleep(0.3)
        top, bottom = view[1], view[1] + view[3] - HEADER_EDGE
        y, h = header["frame"][1], header["frame"][3]
        delta = y + h - bottom if y + h > bottom else y - top
        post_scroll(view[0] + view[2] // 2, view[1] + view[3] // 2, delta)
        time.sleep(0.4)
    raise RuntimeError(f"Track {number} could not be scrolled into view in the Tracks area "
                       "(make the Tracks area taller or close the editor, then retry).")


def answer_alert(buttons: Iterable[str], timeout: float = 5.0) -> str | None:
    """If a Logic window offering one of ``buttons`` appears within ``timeout``,
    click the first matching button (in the order given) and return its name."""
    names = list(buttons)
    checks = "\n".join(
        f"      if exists button {as_quote(b)} of w then\n"
        f"        click button {as_quote(b)} of w\n"
        f"        return {as_quote(b)}\n"
        "      end if" for b in names)
    script = (
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        f"  repeat {max(1, int(timeout / 0.25))} times\n"
        "    repeat with w in windows\n"
        f"{checks}\n"
        "    end repeat\n"
        "    delay 0.25\n"
        "  end repeat\n"
        '  return ""\n'
        "end tell"
    )
    return run_applescript(script, timeout=timeout + 30) or None


def _using(modifiers: Iterable[str] | None) -> str:
    mods = []
    for m in modifiers or ():
        key = m.strip().lower()
        if key not in _MODIFIERS:
            raise ValueError(f"Unknown modifier {m!r}; use one of {sorted(set(_MODIFIERS))}")
        if _MODIFIERS[key] not in mods:
            mods.append(_MODIFIERS[key])
    return f" using {{{', '.join(mods)}}}" if mods else ""


# Hazard 16 (LOGIC.md; reproduced 2026-12-11 with one Escape): a key sent to Logic with no
# document open leaves File-menu submenu items reading disabled in every later document until
# Logic is relaunched. Every key script checks first, in the same script.
_REQUIRE_DOCUMENT = (
    f"if not (running of {LOGIC_APP}) then error "
    + '"No Logic document is open (Logic is not running)."' + f" number {_NO_DOCUMENT_CODE}\n"
    + f"tell {LOGIC_APP} to if (count documents) is 0 then error "
    + '"No Logic document is open: a key sent now would leave File menu items disabled until '
    'Logic is relaunched (LOGIC.md hazard 16)."'
    + f" number {_NO_DOCUMENT_CODE}\n")


def send_shortcut(key_code: int, modifiers: Iterable[str] | None = None, repeat: int = 1,
                  activate: bool = True) -> None:
    """Send a virtual key code (with modifiers) to Logic Pro via System Events."""
    if not 0 <= int(key_code) <= 127:
        raise ValueError(f"key_code out of range: {key_code}")
    if repeat < 1:
        raise ValueError("repeat must be >= 1")
    stroke = f"key code {int(key_code)}{_using(modifiers)}"
    body = stroke if repeat == 1 else f"repeat {int(repeat)} times\n    {stroke}\n  end repeat"
    script = (
        _REQUIRE_DOCUMENT
        + (f"tell {LOGIC_APP} to activate\n" if activate else "")
        + f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        "  set frontmost to true\n"
        f"  {body}\n"
        "end tell"
    )
    run_applescript(script)


def send_keystroke(text: str, modifiers: Iterable[str] | None = None) -> None:
    """Type literal text into the frontmost Logic window."""
    script = (
        _REQUIRE_DOCUMENT
        + f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        f"  keystroke {as_quote(text)}{_using(modifiers)}\n"
        "end tell"
    )
    run_applescript(script)


def wait_for_panel(button: str | None = None, timeout: float = 8.0) -> str:
    """Wait for a Logic file panel/dialog and return its window name.

    ``button`` names the panel's default button ("Open", "Save", …); with None any
    AXDialog window counts. Raises LogicAlertError if an alert shows up instead,
    and RuntimeError on timeout -- so nothing is ever typed into Logic itself.
    """
    cond = (f"(exists button {as_quote(button)} of w)" if button
            else 'subrole of w is "AXDialog"')
    script = (
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        "  repeat with w in windows\n"
        "    try\n"
        f"      if {cond} then return name of w\n"
        "    end try\n"
        "  end repeat\n"
        '  return ""\n'
        "end tell"
    )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        name = run_applescript(script)
        if name:
            return name
        alert = pending_alert()
        if alert:
            raise LogicAlertError(f"Logic showed an alert instead of a file panel: {alert!r}")
        time.sleep(0.25)
    raise RuntimeError(f"No file panel{' with a ' + repr(button) + ' button' if button else ''} "
                       f"appeared within {timeout:.0f}s; nothing was typed.")


def open_dialog() -> str:
    """The name of an open Logic dialog, file panel or sheet, or "" (one check, no wait)."""
    return run_applescript(
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        "  repeat with w in windows\n"
        "    try\n"
        '      if subrole of w is "AXDialog" or (count of sheets of w) > 0 then return name of w\n'
        "    end try\n"
        "  end repeat\n"
        '  return ""\n'
        "end tell").strip()


def fill_file_panel(path: str, filename: str | None = None, settle: float = 1.0,
                    button: str | None = None) -> None:
    """Drive a Logic NSOpenPanel/NSSavePanel: go to ``path`` and confirm.

    For open panels pass the file path. For save panels pass the directory as
    ``path`` and the file name as ``filename``. The panel must be confirmed open
    first (``wait_for_panel``) so keystrokes never reach Logic's main window.

    With ``button`` the panel is confirmed by AX-pressing that button until the
    panel closes (``press_panel_button``). A blind second Return was lost in big
    folders (Apple Loops: thousands of files) while the panel was still selecting
    the file, leaving the panel open and the import silently undone.
    """
    window = wait_for_panel(button)
    name_step = ""
    if filename is not None:
        name_step = (
            f'  keystroke "a" using {{command down}}\n  delay 0.2\n'
            f"  keystroke {as_quote(filename)}\n  delay 0.3\n"
        )
    tell = f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
    run_applescript(tell + "  set frontmost to true\n" f"  delay {settle}\n" + name_step
                    + '  keystroke "g" using {command down, shift down}\n' "end tell", timeout=60)
    # The Go-to-folder sheet can open late and keeps the last path it was given (12.4: a full run
    # typed the path before the sheet was up; the sheet still showed an older path and the file
    # went nowhere). Wait for the sheet, replace its text, and wait for it to close.
    sheets = f"count of sheets of window {as_quote(window)}"
    wait_until(lambda: run_applescript(tell + f"  return {sheets}\nend tell") not in ("", "0"),
               GO_TO_SHEET_TIMEOUT, what="the Go to Folder sheet")
    run_applescript(tell + '  keystroke "a" using {command down}\n  delay 0.2\n'
                    f"  keystroke {as_quote(path)}\n  delay 0.5\n  key code 36\nend tell", timeout=60)
    wait_until(lambda: run_applescript(tell + f"  if not (exists window {as_quote(window)}) then return \"0\"\n"
                                       f"  return {sheets}\nend tell") == "0",
               GO_TO_SHEET_CLOSE_TIMEOUT, what="the Go to Folder sheet to close")
    if button:
        press_panel_button(window, button)
    else:
        time.sleep(0.5)
        run_applescript(tell + "  key code 36\nend tell")   # Return: default button (Save / Bounce)


PANEL_CONFIRM_TIMEOUT = 20.0
GO_TO_SHEET_TIMEOUT = 8.0
# Closing waits for the panel to list the folder: the legacy "Apple Loops for GarageBand" folder
# (thousands of CAFs) took over 8 s on 12.4 (2026-12-09), then the import went through.
GO_TO_SHEET_CLOSE_TIMEOUT = 45.0


def press_panel_button(window: str, button: str, timeout: float = PANEL_CONFIRM_TIMEOUT) -> None:
    """AX-press ``button`` of panel ``window`` until the panel closes.

    The press is repeated (once a second) because the panel ignores it while it is
    still navigating/selecting. If the panel is still open at the deadline it is
    cancelled, so Logic is never left modal, and RuntimeError is raised.
    """
    w = f"window {as_quote(window)}"
    script = (
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        f"  if not (exists {w}) then return \"closed\"\n"
        f"  if not (exists button {as_quote(button)} of {w}) then return \"closed\"\n"
        f"  if enabled of button {as_quote(button)} of {w} then click button {as_quote(button)} of {w}\n"
        '  return "open"\n'
        "end tell"
    )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if run_applescript(script) == "closed":
            return
        # No pending_alert() here: while the panel is open its own file-info text
        # can read as an alert. Callers check for alerts once the panel is gone.
        time.sleep(1.0)
    run_applescript(
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        f"  try\n    click button \"Cancel\" of {w}\n  end try\nend tell")
    raise RuntimeError(f"Logic's {window!r} panel did not accept {button!r} within "
                       f"{timeout:.0f}s; the panel was cancelled and nothing was imported.")


# ── Dialog controls (pop-ups, checkboxes) ────────────────────────────────


class PopupItemError(RuntimeError):
    """A pop-up button did not offer (or did not accept) the requested item."""


def _choose_popup_script(popup: str, item: str) -> str:
    it = as_quote(item)
    return (
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        f"  set p to {popup}\n"
        f"  if (value of p as text) is {it} then return \"=\" & {it}\n"
        "  repeat 2 times\n"
        '    perform action "AXPress" of p\n'
        "    repeat 24 times\n"
        "      if exists menu 1 of p then exit repeat\n"
        "      delay 0.25\n"
        "    end repeat\n"
        "    if exists menu 1 of p then exit repeat\n"
        "  end repeat\n"
        '  if not (exists menu 1 of p) then return "!nomenu"\n'
        "  set m to menu 1 of p\n"
        "  set cur to value of p as text\n"
        '  set AppleScript\'s text item delimiters to "|"\n'
        "  set names to (name of menu items of m) as text\n"
        f"  if not (exists menu item {it} of m) then\n"
        "    click menu item cur of m\n"            # close the menu by re-choosing the current item
        '    set r to "!missing|" & names\n'
        f"  else if not (enabled of menu item {it} of m) then\n"
        "    click menu item cur of m\n"
        '    set r to "!disabled|" & names\n'
        "  else\n"
        f"    click menu item {it} of m\n"
        '    set r to ""\n'
        "  end if\n"
        "  repeat 40 times\n"                        # the next press is ignored while this menu closes
        "    if not (exists menu 1 of p) then exit repeat\n"
        "    delay 0.1\n"
        "  end repeat\n"
        '  if r is "" then return "=" & (value of p as text)\n'
        "  return r\n"
        "end tell"
    )


def choose_popup_item(popup: str, item: str) -> str:
    """Select ``item`` in a dialog pop-up button over AX and return the value read back.

    ``popup`` is an AppleScript reference relative to Logic's process (e.g.
    ``pop up button "Bit Depth:" of group 1 of window "Bounce …"``). A pop-up's value
    is not AX-settable and its menu exists only while open, so the button is pressed,
    the menu is awaited (it can take > 0.5 s), the item is pressed, and the menu is
    awaited closed. Nothing is pressed when the value already matches. This is a
    dialog pop-up, not a menu-bar menu (those are never opened, see LOGIC.md §4).
    """
    out = run_applescript(_choose_popup_script(popup, item), timeout=30)
    if out.startswith("="):
        value = out[1:]
        if value != item:
            raise PopupItemError(f"Chose {item!r} but the pop-up reads {value!r}")
        return value
    kind, _, names = out.partition("|")
    offered = [n for n in names.split("|") if n and n != "missing value"]
    if kind == "!nomenu":
        raise PopupItemError(f"The pop-up's menu did not open; {item!r} was not chosen")
    what = "is disabled" if kind == "!disabled" else "is not offered"
    raise PopupItemError(f"{item!r} {what}; the pop-up offers {offered}")


def set_checkbox(checkbox: str, on: bool) -> bool:
    """AX-press ``checkbox`` (an AppleScript reference) if needed; return the value read back."""
    want = 1 if on else 0
    out = run_applescript(
        f'tell application "System Events" to tell {LOGIC_PROCESS}\n'
        f"  set c to {checkbox}\n"
        f"  if (value of c as integer) is not {want} then\n"
        '    perform action "AXPress" of c\n'
        "    delay 0.3\n"
        "  end if\n"
        "  return value of c as integer\n"
        "end tell")
    return out.strip() == "1"


# ── Environment ─────────────────────────────────────────────────────────


def _probe(fn: Callable[[], object]) -> tuple[bool, str | None]:
    try:
        fn()
        return True, None
    except PermissionError as exc:
        return False, str(exc)
    except Exception as exc:  # noqa: BLE001 - doctor reports, never crashes
        return False, f"{type(exc).__name__}: {exc}"


def check_environment() -> dict:
    """Report everything the harness needs, without launching Logic."""
    env: dict = {
        "platform": platform.system(),
        "macos_version": platform.mac_ver()[0] or None,
        "osascript": shutil.which("osascript"),
        "logic_installed": False,
        "logic_path": None,
        "logic_version": None,
        "logic_bundle_id": LOGIC_BUNDLE_ID,
        "logic_running": False,
        "automation_ok": None,
        "automation_error": None,
        "accessibility_ok": None,
        "accessibility_error": None,
        "screen_locked": screen_locked(),
        "hints": [],
    }
    if env["platform"] != "Darwin" or not env["osascript"]:
        env["hints"].append("Logic Pro automation requires macOS with osascript.")
        return _finish(env)
    try:
        env["logic_path"] = find_logic()
        env["logic_installed"] = True
        env["logic_version"] = logic_version(env["logic_path"])
    except RuntimeError as exc:
        env["hints"].append(str(exc))
        return _finish(env)

    try:
        env["logic_running"] = is_logic_running()
    except Exception as exc:  # noqa: BLE001
        env["hints"].append(f"Could not query Logic process state: {exc}")

    # Automation: talk to Logic's standard suite (only if already running, never launch).
    if env["logic_running"]:
        env["automation_ok"], env["automation_error"] = _probe(
            lambda: run_applescript(f"tell {LOGIC_APP} to count documents"))
    else:
        env["hints"].append("Logic Pro is not running; Automation will be checked once it is.")

    # Accessibility: a real UI query is the only trustworthy test.
    def _ax() -> None:
        if env["logic_running"]:
            run_applescript(
                f'tell application "System Events" to tell {LOGIC_PROCESS} '
                "to count menu bar items of menu bar 1")
        elif run_applescript('tell application "System Events" to get UI elements enabled') != "true":
            raise PermissionError(ACCESSIBILITY_HELP)

    env["accessibility_ok"], env["accessibility_error"] = _probe(_ax)
    if env["accessibility_ok"] is False:
        env["hints"].append(ACCESSIBILITY_HELP)
    if env["automation_ok"] is False:
        env["hints"].append(AUTOMATION_HELP)
    if env["screen_locked"]:
        env["hints"].append(SCREEN_LOCKED_HELP)
    return _finish(env)


def _finish(env: dict) -> dict:
    env["ready_project_ops"] = bool(env["logic_installed"] and env["automation_ok"] is not False)
    env["ready_gui_ops"] = bool(env["logic_installed"] and env["accessibility_ok"]
                                and not env.get("screen_locked"))
    return env
