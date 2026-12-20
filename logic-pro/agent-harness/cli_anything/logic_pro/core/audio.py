"""Audio import and bounce through Logic Pro's File menu (needs Accessibility).

* import -- File > Import > Audio File…, then drive the open panel. Logic only
            enables this with an audio track selected; if none can be selected a
            new audio track is created first (reported as created_audio_track).
* bounce -- File > Bounce > Project or Section…, read the bounce dialog, set
            destinations (PCM only unless --mp3), file type, bit depth, sample
            rate, normalize (off by default) and range over AX, read it back,
            drive the save panel, then check the rendered file's header.

The output is rendered by Logic's own engine; nothing is synthesized in Python.
"""

from __future__ import annotations

import array
import math
import os
import re
import struct
import sys
import time
import wave

from cli_anything.logic_pro.core import project as project_mod
from cli_anything.logic_pro.core.session import Session
from cli_anything.logic_pro.utils import macos_bridge as bridge

BOUNCE_EXTENSIONS = ("wav", "aif", "aiff", "caf", "mp3", "m4a")


def sniff_audio(path: str) -> str | None:
    """Return 'wav', 'aiff', 'aifc', 'caf', 'mp3', 'm4a' from magic bytes, else None."""
    with open(path, "rb") as f:
        head = f.read(12)
    if len(head) < 4:
        return None
    if head[:4] in (b"RIFF", b"RF64") and head[8:12] == b"WAVE":
        return "wav"
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return "aiff" if head[8:12] == b"AIFF" else "aifc"
    if head[:4] == b"caff":
        return "caf"
    if head[:3] == b"ID3" or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "mp3"
    if head[4:8] == b"ftyp":
        return "m4a"
    return None


SILENCE_DBFS = -90.0


def analyze_wav(path: str) -> dict | None:
    """Channels, rate, bit depth, duration, peak and RMS (dBFS) of a PCM WAV.

    Pure stdlib; handles 8/16/24/32-bit integer PCM. Returns None for formats
    the ``wave`` module cannot read (e.g. 32-bit float).
    """
    try:
        with wave.open(path, "rb") as w:
            channels, width, rate, frames = (w.getnchannels(), w.getsampwidth(),
                                             w.getframerate(), w.getnframes())
            data = w.readframes(frames)
    except (wave.Error, EOFError):
        return None
    if width == 1:
        samples = array.array("b", bytes((b - 128) & 0xFF for b in data))
        full_scale = 128.0
    elif width == 2:
        samples = array.array("h", data)
        full_scale = 32768.0
    elif width == 3:  # widen little-endian 24-bit to 32-bit (value << 8)
        n = len(data) // 3
        buf = bytearray(n * 4)
        buf[1::4], buf[2::4], buf[3::4] = data[0::3], data[1::3], data[2::3]
        samples = array.array("i", bytes(buf))
        full_scale = 2147483648.0
    elif width == 4:
        samples = array.array("i", data)
        full_scale = 2147483648.0
    else:
        return None
    if sys.byteorder == "big" and width > 1:
        samples.byteswap()
    peak = max((abs(s) for s in samples), default=0) / full_scale
    rms = math.sqrt(sum(s * s for s in samples) / len(samples)) / full_scale if samples else 0.0

    def dbfs(x: float) -> float:
        return round(20 * math.log10(x), 2) if x > 0 else float("-inf")

    return {
        "channels": channels, "sample_rate": rate, "bit_depth": width * 8, "frames": frames,
        "duration_seconds": round(frames / rate, 3) if rate else 0.0,
        "peak_dbfs": dbfs(peak), "rms_dbfs": dbfs(rms), "silent": dbfs(peak) < SILENCE_DBFS,
    }


def _ext80_to_float(raw: bytes) -> float:
    exp, mant = struct.unpack(">HQ", raw[:10])
    return mant * 2.0 ** ((exp & 0x7FFF) - 16383 - 63) if mant else 0.0


def audio_header(path: str) -> dict | None:
    """Channels, sample rate, bit depth and sample type from a WAV/AIFF/CAF header.

    Reads only the format chunk (``fmt `` / ``COMM`` / ``desc``), so it also covers
    32-bit float files that ``analyze_wav`` cannot decode. None for other formats.
    """
    with open(path, "rb") as f:
        data = f.read(1 << 16)
    head = data[:12]

    def result(channels, rate, bits, is_float):
        return {"channels": int(channels), "sample_rate": int(round(rate)), "bit_depth": int(bits),
                "sample_type": "float" if is_float else "int"}

    if head[:4] in (b"RIFF", b"RF64") and head[8:12] == b"WAVE":
        pos = 12
        while pos + 8 <= len(data):
            cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
            if cid == b"fmt ":
                tag, ch, rate, _, _, bits = struct.unpack("<HHIIHH", data[pos + 8:pos + 24])
                if tag == 0xFFFE and size >= 40:  # WAVE_FORMAT_EXTENSIBLE: real tag in SubFormat
                    tag = struct.unpack("<H", data[pos + 32:pos + 34])[0]
                return result(ch, rate, bits, tag == 3)
            pos += 8 + size + (size & 1)
    elif head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        pos = 12
        while pos + 8 <= len(data):
            cid, size = data[pos:pos + 4], struct.unpack(">I", data[pos + 4:pos + 8])[0]
            if cid == b"COMM":
                body = data[pos + 8:pos + 8 + size]
                ch, _, bits = struct.unpack(">hIh", body[:8])
                comp = body[18:22] if head[8:12] == b"AIFC" else b"NONE"
                return result(ch, _ext80_to_float(body[8:18]), bits, comp.lower() in (b"fl32", b"fl64"))
            pos += 8 + size + (size & 1)
    elif head[:4] == b"caff":
        pos = 8
        while pos + 12 <= len(data):
            cid, size = data[pos:pos + 4], struct.unpack(">q", data[pos + 4:pos + 12])[0]
            if cid == b"desc":
                rate, fmt_id, flags, _, _, ch, bits = struct.unpack(">d4sIIIII", data[pos + 12:pos + 44])
                if fmt_id != b"lpcm":
                    return None
                return result(ch, rate, bits, bool(flags & 1))
            pos += 12 + size
    return None


def describe_audio(path: str) -> dict:
    real = os.path.realpath(os.path.expanduser(path))
    if not os.path.isfile(real):
        raise FileNotFoundError(f"No such file: {real}")
    fmt = sniff_audio(real)
    info = {"path": real, "format": fmt, "file_size": os.path.getsize(real),
            "header": audio_header(real)}
    if fmt == "wav":
        info["analysis"] = analyze_wav(real)
    return info


def goto_bar(session: Session, bar: int) -> dict:
    """Move the playhead to ``bar`` and confirm it from Logic (refuses a clamped move)."""
    from cli_anything.logic_pro.core import transport as transport_mod

    moved = transport_mod.goto(session, str(int(bar)))
    if moved["position"] != f"{int(bar)} 1 1 1":
        raise ValueError(f"Logic put the playhead at {moved['position']}, not bar {bar}: the project "
                         "ends earlier. Make the project longer (e.g. longer MIDI parts) first.")
    return moved


def _region_keys(lanes: list[dict]) -> set[tuple]:
    return {(lane["index"], r["name"], r["start"]) for lane in lanes for r in lane["regions"]}


def wait_new_region(before: list[dict], track: int | None = None, timeout: float = 10.0) -> dict | None:
    """The region that appeared since ``before`` (on ``track`` if given), from Logic's AX tree."""
    old = _region_keys(before)

    def probe():
        for lane in bridge.logic_regions():
            if track is not None and lane["index"] != track:
                continue
            for r in lane["regions"]:
                if (lane["index"], r["name"], r["start"]) not in old:
                    return {**r, "track": lane["index"], "track_name": lane["name"]}
        return None
    try:
        return bridge.wait_until(probe, timeout, what="the new region to appear in Logic")
    except TimeoutError:
        return None


# Default key command "Import Audio File…" (hazard 6: default key command set assumed).
IMPORT_AUDIO_KEY = ("i", ("command", "shift"))


def _open_audio_import_panel() -> str:
    """Open Logic's "Open File" panel for File > Import > Audio File….

    By the default key command only (X1 C5): Logic 12.4 ignores the AX press of the submenu
    item (its AX "enabled" is stale-false and the press opens nothing, measured 2026-12-09), and
    pressing a disabled item first risked a late second panel. The key script checks for a
    document first (hazard 16). An alert (e.g. "No input source selected!") is raised as
    LogicAlertError for the caller to handle.
    """
    bridge.activate_logic()
    bridge.send_keystroke(IMPORT_AUDIO_KEY[0], IMPORT_AUDIO_KEY[1])
    return bridge.wait_for_panel("Open", timeout=9)


def import_audio(session: Session, path: str, track: int | None = None,
                 bar: int | None = None) -> dict:
    """File > Import > Audio File… onto ``track`` (1-based) at ``bar``.

    Without ``track`` the last visible track is used, and a new audio track is created
    if it is not an audio track. With ``track`` that track must be an audio track.
    The new region is read back from Logic (track, start and end bar).
    """
    src = os.path.realpath(os.path.expanduser(path))
    if not os.path.isfile(src):
        raise FileNotFoundError(f"No such file: {src}")
    fmt = sniff_audio(src)
    if fmt not in ("wav", "aiff", "aifc", "caf"):
        raise ValueError(f"{src} is not a WAV/AIFF/CAF file (detected: {fmt})")
    from cli_anything.logic_pro.core import tracks as tracks_mod

    project_mod._require_document(session)
    if bar is not None:
        goto_bar(session, bar)
    created = None
    # Logic imports audio only onto a selected *audio* track. Submenu items are
    # re-validated by AppKit only when the submenu opens, so their AX "enabled"
    # flag is stale; judge by effect instead. Pressing File > Import > Audio File…
    # either opens the "Open File" panel, alerts "No input source selected!", or
    # (instrument track selected) does nothing. In the last two cases create an
    # audio track -- Logic selects it -- and press once more (only when the caller
    # did not choose the track).
    live = bridge.logic_track_headers()
    if track is not None:
        tracks_mod._select(live, track)
        time.sleep(tracks_mod.SETTLE)
    else:
        visible = [t for t in live if t.get("visible", True)]
        if visible:
            bridge.click_track_header(visible[-1])
    before = bridge.logic_regions()
    for attempt in range(2):
        try:
            _open_audio_import_panel()
            break
        except (bridge.LogicAlertError, RuntimeError) as exc:
            no_input = isinstance(exc, bridge.LogicAlertError) and "No input source" in str(exc)
            if isinstance(exc, bridge.LogicAlertError) and not no_input:
                raise
            if no_input:
                bridge.dismiss_alert("OK")
            if attempt or track is not None:
                if track is not None:
                    raise LookupError(f"Track {track} ({bridge.track_header(live, track)['name']!r}) did not accept "
                                      "an audio import: choose an audio track, or omit --track to "
                                      "get a new audio track.") from exc
                raise
            created = tracks_mod.add_track(session, "audio")["added"][0]
    bridge.fill_file_panel(src, button="Open")
    time.sleep(1.0)
    bridge.require_no_alert()
    region = wait_new_region(before, track)
    if created:
        # Adding an audio track below a Drum Machine Designer kit opens the kit's Track Stack
        # (12.4: 3 -> 28 track headers). Close it; track numbers are Logic's and do not change.
        bridge.collapse_track_stacks()
    warnings = []
    if region is None:
        warnings.append("No new region could be read back from Logic's Tracks area "
                        "(it may be scrolled out of view).")
    elif bar is not None and region.get("start_bar") != bar:
        warnings.append(f"Logic placed the region at {region['start']}, not bar {bar}.")
    session.update(f"audio import {os.path.basename(src)}", dirty=True)
    return {"action": "import", "source": src, "format": fmt, "created_audio_track": created,
            "track": region["track"] if region else track,
            "track_name": region["track_name"] if region else None,
            "region": region, "warnings": warnings}


# ── bounce ─────────────────────────────────────────────────────────────

# PCM file type -> (bounce dialog "File Type:" label, extensions Logic may write)
BOUNCE_FILE_TYPES = {"wav": ("WAVE", ("wav",)), "aiff": ("AIFF", ("aif", "aiff")),
                     "caf": ("CAF", ("caf",))}
_EXT_FILE_TYPE = {"wav": "wav", "aif": "aiff", "aiff": "aiff", "caf": "caf"}
_SNIFFED_FILE_TYPE = {"wav": "wav", "aiff": "aiff", "aifc": "aiff", "caf": "caf"}
BOUNCE_BIT_DEPTHS = {8: "8-bit", 16: "16-bit", 24: "24-bit", 32: "32-bit float"}
BOUNCE_SAMPLE_RATES = (11025, 12000, 22050, 24000, 32000, 44100, 48000, 64000, 88200,
                       96000, 176400, 192000)
BOUNCE_NORMALIZE = {"off": "Off", "on": "On", "overload-only": "Overload Protection Only"}
PCM_DESTINATION = "Uncompressed"
MP3_DESTINATION = "MP3"
# Range sliders hold a raw song position: ticks * 2**32, and bar 1 is tick 38400 at 4/4
# (probe: bar 1 = 1.649267441664E+14, each 4/4 bar = 3840 ticks).
_TICK = 2 ** 32
_TICKS_PER_BAR_4_4 = 3840
_BAR1_RAW_4_4 = 10 * _TICKS_PER_BAR_4_4 * _TICK
_RANGE_GROUPS = {"start": 2, "end": 3}


def sample_rate_label(rate: int) -> str:
    """44100 -> '44.1 kHz' (the bounce dialog's Sample Rate: item)."""
    return f"{rate / 1000:g} kHz"


_FIND_BOUNCE_DIALOG = """
tell application "System Events" to tell %s
  repeat with w in windows
    try
      if (exists pop up button "Normalize:" of w) and (exists button "OK" of w) and (exists scroll area 1 of w) then return name of w
    end try
  end repeat
  return ""
end tell
"""

_READ_BOUNCE_DIALOG = """
tell application "System Events" to tell %s
  set w to %s
  set out to ""
  repeat with r in rows of table 1 of scroll area 1 of w
    set nm to value of static text 1 of UI element 2 of r as text
    if nm is "Uncompressed" and not (selected of r) then
      set selected of r to true
      delay 0.4
    end if
    set out to out & "dest" & tab & nm & tab & (value of checkbox 1 of UI element 1 of r as text) & linefeed
  end repeat
  repeat with p in pop up buttons of group 1 of w
    set out to out & "pcm" & tab & (name of p as text) & tab & (value of p as text) & linefeed
  end repeat
  repeat with c in checkboxes of group 1 of w
    set out to out & "check" & tab & (name of c as text) & tab & (value of c as text) & linefeed
  end repeat
  repeat with p in pop up buttons of w
    set out to out & "popup" & tab & (name of p as text) & tab & (value of p as text) & linefeed
  end repeat
  repeat with c in checkboxes of w
    set out to out & "check" & tab & (name of c as text) & tab & (value of c as text) & linefeed
  end repeat
  repeat with k in {"start", "end"}
    if k as text is "start" then
      set g to group 2 of w
    else
      set g to group 3 of w
    end if
    set out to out & "range" & tab & k & tab & (value of slider 1 of g as text) & (value of g as text) & linefeed
  end repeat
  return out
end tell
"""


def parse_bounce_dialog(raw: str) -> dict:
    """Parse ``_READ_BOUNCE_DIALOG`` output into destinations, pop-ups, checkboxes and range."""
    dialog: dict = {"destinations": [], "pcm": {}, "popups": {}, "checks": {}, "range": {}}
    for line in raw.splitlines():
        kind, _, rest = line.partition("\t")
        if kind == "range":
            key, raw_value, *pos = rest.split("\t")
            # off-bar positions read e.g. "14 4 4 70 ." (12.4): keep the numbers only
            dialog["range"][key] = {"raw": float(raw_value),
                                    "position": [int(p) for p in re.findall(r"\d+", " ".join(pos))]}
            continue
        name, _, value = rest.partition("\t")
        name = "Mode" if name == "missing value" else name.rstrip(":")
        if kind == "dest":
            dialog["destinations"].append({"name": name, "row": len(dialog["destinations"]) + 1,
                                           "on": value.strip() == "1"})
        elif kind == "pcm":
            dialog["pcm"][name] = value
        elif kind == "popup":
            dialog["popups"][name] = value
        elif kind == "check":
            dialog["checks"][name] = value.strip() == "1"
    return dialog


def read_bounce_dialog(window: str) -> dict:
    """Read the bounce dialog (selects the Uncompressed row so its PCM settings show)."""
    script = _READ_BOUNCE_DIALOG % (bridge.LOGIC_PROCESS, f"window {bridge.as_quote(window)}")
    return parse_bounce_dialog(bridge.run_applescript(script))


def _read_bounce_dialog_ready(window: str, timeout: float = 10.0) -> dict:
    """Read the bounce dialog once its controls exist: Logic names the window before it has laid
    out the range groups (AX -1719 "Invalid index" on group 3, song build 2026-12-10)."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            return read_bounce_dialog(window)
        except (bridge.UIElementNotFoundError, bridge.MenuItemNotFoundError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.5)


def _whole_bar(pos: dict | None) -> int | None:
    p = (pos or {}).get("position") or []
    return p[0] if len(p) == 4 and p[1:] == [1, 1, 1] else None


def range_raw(rng: dict, bar: int) -> float:
    """Raw slider value for ``bar``, anchored on the dialog's current whole-bar range.

    Ticks per bar come from the current start/end readout when both sit on whole bars
    (so 3/4 or 6/8 projects work), else 3840 (4/4). The caller verifies the readout.
    """
    s, e = rng.get("start"), rng.get("end")
    sb, eb = _whole_bar(s), _whole_bar(e)
    tpb, anchor_bar, anchor_raw = _TICKS_PER_BAR_4_4, 1, float(_BAR1_RAW_4_4)
    if sb is not None:
        anchor_bar, anchor_raw = sb, round(s["raw"] / _TICK) * float(_TICK)
        if eb is not None and eb != sb:
            tpb = max(1, round((e["raw"] - s["raw"]) / _TICK / (eb - sb)))
    return anchor_raw + (bar - anchor_bar) * tpb * float(_TICK)


def summarize_bounce_settings(dialog: dict) -> dict:
    """The settings Logic will bounce with, in CLI terms (file_type 'wav', bit_depth 24, …)."""
    pcm, checks, popups = dialog["pcm"], dialog["checks"], dialog["popups"]
    by_label = {label: key for key, (label, _) in BOUNCE_FILE_TYPES.items()}
    bits = {label: n for n, label in BOUNCE_BIT_DEPTHS.items()}
    norm = {label: key for key, label in BOUNCE_NORMALIZE.items()}
    rate = pcm.get("Sample Rate")
    try:
        rate_hz = int(round(float(rate.split()[0]) * 1000)) if rate else None
    except ValueError:
        rate_hz = None
    return {
        "destinations": [d["name"] for d in dialog["destinations"] if d["on"]],
        "file_type": by_label.get(pcm.get("File Type"), pcm.get("File Type")),
        "bit_depth": bits.get(pcm.get("Bit Depth"), pcm.get("Bit Depth")),
        "sample_rate": rate_hz,
        "normalize": norm.get(popups.get("Normalize"), popups.get("Normalize")),
        "dithering": pcm.get("Dithering"),
        "format": pcm.get("Format"),
        "mode": popups.get("Mode"),
        "range": {k: " ".join(map(str, v["position"])) for k, v in dialog["range"].items()},
        "include_audio_tail": checks.get("Include Audio Tail"),
        "add_to_project": checks.get("Add to Project"),
        "add_to_music": checks.get("Add to Music"),
    }


def _wanted_destinations(dialog: dict, mp3: bool) -> dict[str, bool]:
    return {d["name"]: d["name"] == PCM_DESTINATION or (mp3 and d["name"] == MP3_DESTINATION)
            for d in dialog["destinations"]}


def plan_bounce_changes(dialog: dict, wanted: dict) -> list[tuple]:
    """Steps that turn the dialog's current state into ``wanted``; nothing for matches.

    Steps: ("dest", row, on, name), ("pcm", pop-up, item), ("popup", pop-up, item),
    ("check", checkbox, on), ("range", "start"|"end", raw, bar).
    """
    names = [d["name"] for d in dialog["destinations"]]
    if PCM_DESTINATION not in names or (wanted.get("mp3") and MP3_DESTINATION not in names):
        raise RuntimeError(f"Bounce dialog destinations are {names}; expected "
                           f"{PCM_DESTINATION!r} and {MP3_DESTINATION!r}")
    steps: list[tuple] = []
    want_dest = _wanted_destinations(dialog, wanted.get("mp3", False))
    for d in dialog["destinations"]:
        if d["on"] != want_dest[d["name"]]:
            steps.append(("dest", d["row"], want_dest[d["name"]], d["name"]))
    pcm = {"File Type": BOUNCE_FILE_TYPES[wanted["file_type"]][0],
           "Bit Depth": BOUNCE_BIT_DEPTHS[wanted["bit_depth"]]}
    if wanted.get("sample_rate"):
        pcm["Sample Rate"] = sample_rate_label(wanted["sample_rate"])
    steps += [("pcm", k, v) for k, v in pcm.items() if dialog["pcm"].get(k) != v]
    norm = BOUNCE_NORMALIZE[wanted["normalize"]]
    if dialog["popups"].get("Normalize") != norm:
        steps.append(("popup", "Normalize", norm))
    for name in ("Add to Project", "Add to Music"):  # never touch the project or Music.app
        if dialog["checks"].get(name):
            steps.append(("check", name, False))
    rng = dialog["range"]
    start, end = wanted.get("start_bar"), wanted.get("end_bar")
    cur_start, cur_end = _whole_bar(rng.get("start")), _whole_bar(rng.get("end"))
    eff_start = start if start is not None else cur_start
    eff_end = end if end is not None else cur_end
    if (start is not None or end is not None) and eff_start is not None and eff_end is not None \
            and eff_end <= eff_start:
        raise ValueError(f"Bounce range end (bar {eff_end}) must be after its start (bar {eff_start})")
    range_steps = [("range", k, range_raw(rng, bar), bar)
                   for k, bar, cur in (("start", start, cur_start), ("end", end, cur_end))
                   if bar is not None and bar != cur]
    if end is not None and cur_end is not None and end > cur_end:
        range_steps.reverse()  # extend the end first so a later start never passes it
    return steps + range_steps


def check_bounce_settings(dialog: dict, wanted: dict) -> list[str]:
    """Differences between the dialog (read back) and ``wanted``; empty when it matches."""
    s = summarize_bounce_settings(dialog)
    problems = []
    want_dest = sorted(n for n, on in _wanted_destinations(dialog, wanted.get("mp3", False)).items() if on)
    if sorted(s["destinations"]) != want_dest:
        problems.append(f"destinations {s['destinations']} (want {want_dest})")
    for key in ("file_type", "bit_depth", "normalize", "sample_rate"):
        if wanted.get(key) is not None and s[key] != wanted[key]:
            problems.append(f"{key} {s[key]!r} (want {wanted[key]!r})")
    for key in ("add_to_project", "add_to_music"):
        if s[key]:
            problems.append(f"{key} is on")
    for key in ("start", "end"):
        bar = wanted.get(f"{key}_bar")
        if bar is not None and _whole_bar(dialog["range"].get(key)) != bar:
            problems.append(f"range {key} {s['range'].get(key)!r} (want bar {bar})")
    return problems


_SELECT_PCM_ROW = """
tell application "System Events" to tell %s
  repeat with r in rows of table 1 of scroll area 1 of %s
    if (value of static text 1 of UI element 2 of r as text) is "Uncompressed" then
      if not (selected of r) then
        set selected of r to true
        delay 0.4
      end if
      return
    end if
  end repeat
end tell
"""


def _apply_bounce_step(window: str, step: tuple) -> None:
    w = f"window {bridge.as_quote(window)}"
    kind, target, value = step[:3]
    if kind in ("pcm", "check"):
        # group 1 shows the selected destination's settings; ticking MP3 selects its row
        bridge.run_applescript(_SELECT_PCM_ROW % (bridge.LOGIC_PROCESS, w))
    if kind == "dest":
        bridge.set_checkbox(f"checkbox 1 of UI element 1 of row {int(target)} of table 1 of "
                            f"scroll area 1 of {w}", value)
    elif kind == "pcm":
        bridge.choose_popup_item(f"pop up button {bridge.as_quote(target + ':')} of group 1 of {w}", value)
    elif kind == "popup":
        bridge.choose_popup_item(f"pop up button {bridge.as_quote(target + ':')} of {w}", value)
    elif kind == "check":
        bridge.set_checkbox(f"checkbox {bridge.as_quote(target)} of group 1 of {w}", value)
    elif kind == "range":
        _set_range_slider(f"slider 1 of group {_RANGE_GROUPS[target]} of {w}", value)
    else:
        raise ValueError(f"Unknown bounce step {step!r}")


def _set_range_slider(slider: str, value: float, max_sets: int = 2000) -> None:
    """Logic 12.4's range sliders move one bar per AX value set, towards the value set
    (measured: bar 13 -> 12 -> 11 ... when bar 1 is set four times). Set until the readback
    is within half a 1/16 of ``value``; stop when the slider no longer moves."""
    tell = f'tell application "System Events" to tell {bridge.LOGIC_PROCESS}\n'
    previous = None
    for _ in range(max_sets):
        cur = float(bridge.run_applescript(f"{tell}  return (value of {slider}) as text\nend tell"))
        if abs(cur - value) <= 120 * _TICK:
            return
        if previous is not None and abs(cur - previous) < _TICK:
            return  # stuck (clamped): check_bounce_settings reports the readout
        previous = cur
        bridge.run_applescript(f"{tell}  set value of {slider} to {value:.14E}\nend tell")
        time.sleep(0.12)


def _describe_step(step: tuple) -> str:
    kind, target, value = step[:3]
    if kind == "dest":
        return f"destination {step[3]} {'on' if value else 'off'}"
    if kind == "range":
        return f"range {target} -> bar {step[3]}"
    if kind == "check":
        return f"{target} off"
    return f"{target} -> {value}"


def _wait_bounce_dialog(timeout: float = 30.0) -> str:
    # 12.4 took over 10 s to show it once (C6 E2E, 2026-12-09); the late dialog then blocked
    # every later AppleEvent, so wait long enough to be the one that cancels it.
    deadline = time.monotonic() + timeout
    script = _FIND_BOUNCE_DIALOG % bridge.LOGIC_PROCESS
    while time.monotonic() < deadline:
        name = bridge.run_applescript(script)
        if name:
            return name
        alert = bridge.pending_alert()
        # the bounce dialog itself reads as an alert while it is still laying out (12.4)
        if alert and "Normalize:" not in alert:
            raise bridge.LogicAlertError(f"Logic showed an alert instead of the bounce dialog: {alert!r}")
        time.sleep(0.25)
    # Never leave a late dialog behind: it stays modal inside the pressed menu action, blocks
    # every later AppleEvent, and ending it after the document changed under it crashed Logic
    # (hazard 15). Watch a little longer and cancel it if it shows up.
    grace = time.monotonic() + BOUNCE_DIALOG_GRACE
    while time.monotonic() < grace:
        name = bridge.run_applescript(script)
        if name:
            _cancel_bounce_dialog(name)
            raise RuntimeError(f"Logic's bounce dialog came after {timeout:.0f}s; it was cancelled")
        time.sleep(0.5)
    raise RuntimeError(f"Logic's bounce dialog did not appear within {timeout + BOUNCE_DIALOG_GRACE:.0f}s")


BOUNCE_DIALOG_GRACE = 30.0


def _cancel_bounce_dialog(window: str, timeout: float = 5.0) -> None:
    """Press Cancel until the dialog is gone (a single click can be lost while it lays out)."""
    w = f"window {bridge.as_quote(window)}"
    script = (f'tell application "System Events" to tell {bridge.LOGIC_PROCESS}\n'
              f"  if not (exists {w}) then return \"gone\"\n"
              f"  click button \"Cancel\" of {w}\n  return \"open\"\nend tell")
    deadline = time.monotonic() + timeout
    while bridge.run_applescript(script) != "gone":
        if time.monotonic() > deadline:
            raise RuntimeError(f"Logic's {window!r} did not close after Cancel")
        time.sleep(0.3)


def _bounce_request(output: str, file_type: str | None, bit_depth: int, sample_rate: int | None,
                    normalize: str, mp3: bool, start_bar: int | None, end_bar: int | None):
    out = os.path.abspath(os.path.expanduser(output))
    directory, filename = os.path.split(out)
    stem, ext = os.path.splitext(filename)
    ext = ext.lower().lstrip(".")
    if ext in ("mp3", "m4a"):
        raise ValueError(f"Name the PCM file (.wav/.aif/.caf) and add --mp3 for an MP3 "
                         f"alongside; got .{ext}")
    if ext and ext not in _EXT_FILE_TYPE:
        raise ValueError(f"Unsupported bounce extension .{ext}; use .wav, .aif, .aiff or .caf")
    ftype = file_type or _EXT_FILE_TYPE.get(ext) or "wav"
    if ftype not in BOUNCE_FILE_TYPES:
        raise ValueError(f"Unknown file type {ftype!r}; use one of {sorted(BOUNCE_FILE_TYPES)}")
    if ext and _EXT_FILE_TYPE[ext] != ftype:
        raise ValueError(f"{filename} does not match --format {ftype}")
    if bit_depth not in BOUNCE_BIT_DEPTHS:
        raise ValueError(f"Bit depth {bit_depth} not offered; use one of {sorted(BOUNCE_BIT_DEPTHS)}")
    if sample_rate is not None and sample_rate not in BOUNCE_SAMPLE_RATES:
        raise ValueError(f"Sample rate {sample_rate} not offered; use one of {BOUNCE_SAMPLE_RATES}")
    if normalize not in BOUNCE_NORMALIZE:
        raise ValueError(f"Normalize {normalize!r}; use one of {sorted(BOUNCE_NORMALIZE)}")
    for bar in (start_bar, end_bar):
        if bar is not None and bar < 1:
            raise ValueError("Bounce range bars start at 1")
    if start_bar is not None and end_bar is not None and end_bar <= start_bar:
        raise ValueError(f"--end (bar {end_bar}) must be after --start (bar {start_bar})")
    wanted = {"file_type": ftype, "bit_depth": bit_depth, "sample_rate": sample_rate,
              "normalize": normalize, "mp3": mp3, "start_bar": start_bar, "end_bar": end_bar}
    return directory, stem, wanted


def _check_rendered(info: dict, wanted: dict) -> list[str]:
    """Compare the rendered file's header with the requested settings."""
    problems = []
    if _SNIFFED_FILE_TYPE.get(info["format"]) != wanted["file_type"]:
        problems.append(f"file is {info['format']}, not {wanted['file_type']}")
    h = info.get("header")
    if not h:
        return problems + ["file header could not be read"]
    want_float = wanted["bit_depth"] == 32
    if h["bit_depth"] != wanted["bit_depth"] or (h["sample_type"] == "float") != want_float:
        problems.append(f"file is {h['bit_depth']}-bit {h['sample_type']}, not "
                        f"{BOUNCE_BIT_DEPTHS[wanted['bit_depth']]}")
    if wanted.get("sample_rate") and h["sample_rate"] != wanted["sample_rate"]:
        problems.append(f"file is {h['sample_rate']} Hz, not {wanted['sample_rate']} Hz")
    return problems


def song_range() -> tuple[int, int] | None:
    """(1, the bar where the last region ends, rounded up), from Logic's region readback; None
    when the project has no regions. Logic's range slider stops at the project end, which is
    that bar (a tail bar past it read back as 58, not 59: 2026-12-10)."""
    ends = []
    for lane in bridge.logic_regions():
        for r in lane["regions"]:
            pos = bridge.parse_position_words(r.get("end") or "")
            if pos.get("bar"):
                ends.append(pos["bar"] + (0 if set(pos) == {"bar"} else 1))
    return (1, max(ends)) if ends and max(ends) > 1 else None


def bounce(session: Session, output: str, timeout: float = 600.0, *, file_type: str | None = None,
           bit_depth: int = 24, sample_rate: int | None = None, normalize: str = "off",
           mp3: bool = False, start_bar: int | None = None, end_bar: int | None = None,
           logic_range: bool = False) -> dict:
    """File > Bounce > Project or Section… with explicit, read-back settings.

    The dialog is read, only differing controls are changed over AX (destinations:
    PCM only unless ``mp3``; file type, bit depth, sample rate, normalize, range;
    Add to Project / Add to Music off), read again and refused unless it matches.
    The Control Bar's metronome click is switched off for the render (Logic prints it
    into bounces) and restored afterwards.
    The rendered file's header is checked against the request. ``sample_rate`` None
    keeps the dialog's proposal, which Logic resets to the project rate on every open
    (reported in ``settings``).
    With neither ``start_bar`` nor ``end_bar`` the range is the whole song (bar 1 to the end
    of the last region), not Logic's proposal: that follows the cycle area / selection and
    once rendered a 5-second sax loop instead of a 2:35 song (2026-12-10). ``logic_range``
    keeps Logic's proposal.
    """
    directory, stem, wanted = _bounce_request(output, file_type, bit_depth, sample_rate,
                                              normalize, mp3, start_bar, end_bar)
    existing = [n for n in (os.listdir(directory) if os.path.isdir(directory) else [])
                if n.rpartition(".")[0] == stem]
    if existing:
        raise FileExistsError(f"{directory} already has {existing}; choose another output name")
    project_mod._require_document(session)
    range_source = "requested"
    if start_bar is None and end_bar is None:
        range_source = "logic"
        whole = None if logic_range else song_range()
        if whole:
            wanted["start_bar"], wanted["end_bar"] = whole
            range_source = "song"
    os.makedirs(directory, exist_ok=True)
    bridge.require_no_alert()
    # hazard 16 (a stale File menu) is handled before the click moves: a relaunch afterwards
    # would reopen the project with the click on
    how, open_dialog = _bounce_opener(session)
    # Logic prints the metronome click into bounces: switch it off for the render.
    click = bridge.metronome_click(False)
    if click and click[1]:
        raise RuntimeError("Logic's Metronome Click button did not switch off; nothing was bounced")
    try:
        result = _bounce_with_dialog(directory, stem, wanted, timeout, open_dialog=open_dialog)
    finally:
        if click and click[0]:
            bridge.metronome_click(True)
    result["menu"] = how
    if how != "menu":
        result["warnings"].append(f"File > Bounce read disabled (LOGIC.md hazard 16): {how}.")
    result["range_source"] = range_source
    result["metronome"] = {"was_on": click[0] if click else None,
                           "off_during_bounce": bool(click) and not click[1]}
    if click is None:
        result["warnings"].append("The Control Bar has no Metronome Click button, so the click "
                                  "state is unknown; a click may be printed into the bounce.")
    return result


BOUNCE_MENU = ("File", "Bounce", "Project or Section…")


def _bounce_opener(session) -> tuple[str, "callable"]:
    """How to open the bounce dialog: the menu item, or when it reads disabled with a document
    open (LOGIC.md hazard 16, a stale File menu) its own key equivalent (⌘B, read from the item;
    measured 2026-12-11 to open the dialog while the item read disabled), else a relaunch of
    Logic first (saved document only). A really disabled item still fails at the press."""
    from cli_anything.logic_pro.core import project as project_mod
    if bridge.menu_item_enabled(*BOUNCE_MENU):
        return "menu", lambda: bridge.trigger_menu(*BOUNCE_MENU)
    key = bridge.menu_key_equivalent(*BOUNCE_MENU)
    if key:
        char, mods = key
        shown = "".join({"command": "⌘", "shift": "⇧", "option": "⌥", "control": "⌃"}[m] for m in mods)
        return (f"key equivalent {shown}{char.upper()} (the menu item read disabled)",
                lambda: bridge.send_keystroke(char.lower(), mods))
    how = project_mod.recover_stale_menus(session, *BOUNCE_MENU)
    return how or "menu", lambda: bridge.trigger_menu(*BOUNCE_MENU)


def _bounce_with_dialog(directory: str, stem: str, wanted: dict, timeout: float,
                        open_dialog=None) -> dict:
    mp3 = wanted["mp3"]
    started = time.time()
    (open_dialog or (lambda: bridge.trigger_menu(*BOUNCE_MENU)))()
    window = _wait_bounce_dialog()
    try:
        before = _read_bounce_dialog_ready(window)
        steps = plan_bounce_changes(before, wanted)
        for step in steps:
            _apply_bounce_step(window, step)
        dialog = read_bounce_dialog(window) if steps else before
        problems = check_bounce_settings(dialog, wanted)
        if problems:
            raise RuntimeError("Logic's bounce dialog did not take the settings: "
                               + "; ".join(problems) + ". The bounce was cancelled.")
        bridge.press_panel_button(window, "OK")
    except Exception:
        try:
            _cancel_bounce_dialog(window)  # never leave Logic modal
        except Exception:  # noqa: BLE001 - keep the original error
            pass
        raise
    bridge.fill_file_panel(directory, filename=stem, button="Bounce")
    pcm = bridge.wait_for_new_file(directory, stem, BOUNCE_FILE_TYPES[wanted["file_type"]][1],
                                   started, timeout)
    outputs = [pcm]
    if mp3:
        outputs.append(bridge.wait_for_new_file(directory, stem, ["mp3"], started, 120))
    info = describe_audio(pcm)
    if info["format"] is None:
        raise RuntimeError(f"Logic wrote {pcm} but it has no recognised audio header")
    warnings = [f"Rendered file differs from the request: {p}" for p in _check_rendered(info, wanted)]
    time.sleep(1.0)  # a stray second format would appear right after the first
    extra = [p for p in bridge.find_new_files(directory, stem, BOUNCE_EXTENSIONS, started)
             if p not in outputs]
    if extra:
        warnings.append(f"Logic also wrote {[os.path.basename(p) for p in extra]}")
    if (info.get("analysis") or {}).get("silent"):
        warnings.append("Bounce is silent (peak below -90 dBFS).")
    return {"action": "bounce", "output": pcm, "format": info["format"],
            "file_size": info["file_size"], "header": info["header"],
            "analysis": info.get("analysis"),
            "settings": summarize_bounce_settings(dialog),
            "settings_changed": [_describe_step(s) for s in steps],
            "outputs": outputs,
            "all_outputs": bridge.find_new_files(directory, stem, BOUNCE_EXTENSIONS, started),
            "seconds": round(time.time() - started, 1), "warnings": warnings}


# ── stems + verification ───────────────────────────────────────────────

STEM_EXTENSIONS = ("wav", "aif", "aiff")
_EXPORT_SETTINGS_SCRIPT = """
tell application "System Events" to tell %s
  repeat with w in windows
    if exists button "Export" of w then
      set AppleScript's text item delimiters to linefeed
      set labels to (value of static texts of w) as text
      set vals to (value of pop up buttons of w) as text
      return labels & linefeed & "---" & linefeed & vals
    end if
  end repeat
  error "Export panel not found"
end tell
"""
_CANCEL_EXPORT_SCRIPT = """
tell application "System Events" to tell %s
  repeat with w in windows
    if exists button "Export" of w then
      click button "Cancel" of w
      return
    end if
  end repeat
end tell
"""


EXPORT_PANEL_GRACE = 15.0


def _dismiss_late_export_panel() -> None:
    """After a failed export: cancel the Export panel if it is open or still opens within
    EXPORT_PANEL_GRACE s, and wait until it has gone. Raises if it cannot be dismissed, so the
    caller stops before touching the document (a close under an open panel, hazards 14-15)."""
    try:
        bridge.wait_for_panel("Export", timeout=EXPORT_PANEL_GRACE)
    except bridge.LogicAlertError:
        raise
    except RuntimeError:
        return                                   # none came: nothing to dismiss
    bridge.run_applescript(_CANCEL_EXPORT_SCRIPT % bridge.LOGIC_PROCESS)
    bridge.wait_until(lambda: not bridge.open_dialog(), 10,
                      what="Logic's Export panel to close after Cancel")


def _export_settings() -> dict:
    """Read the export panel's pop-ups (File Type, Bit Depth, Normalize, …)."""
    raw = bridge.run_applescript(_EXPORT_SETTINGS_SCRIPT % bridge.LOGIC_PROCESS)
    labels_raw, _, vals_raw = raw.partition("\n---\n")
    vals = [v for v in vals_raw.split("\n") if v and v != "missing value"]
    labels = [l.rstrip(":") for l in labels_raw.split("\n") if l.endswith(":")]
    settings = {"values": vals}
    exact = {"file_type": {"WAVE", "AIFF", "CAF", "MP3", "M4A: AAC", "M4A: Apple Lossless"},
             "normalize": {"On", "Off", "Overload Protection Only"}}
    for key, allowed in exact.items():
        settings[key] = next((v for v in vals if v in allowed), None)
    settings["bit_depth"] = next((v for v in vals if v.endswith("-bit")), None)
    settings["labels"] = labels
    return settings


STEM_POLL_FAST = 0.25   # D19: Logic renders every stem at once (measured 2026-12-12)


def _wav_float(path: str) -> bool:
    """True if ``path`` is a WAV whose samples are IEEE float (format 3, or EXTENSIBLE float)."""
    try:
        with open(path, "rb") as f:
            head = f.read(96)
    except OSError:
        return False
    if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
        return False
    i = head.find(b"fmt ")
    if i < 0 or len(head) < i + 10:
        return False
    tag = struct.unpack("<H", head[i + 8:i + 10])[0]
    if tag == 0xFFFE and len(head) >= i + 34:
        tag = struct.unpack("<H", head[i + 32:i + 34])[0]
    return tag == 3


def _wait_stable_files(directory: str, timeout: float, settle_polls: int = 3,
                       expected: int | None = None, pcm: bool = False) -> list[str]:
    """Wait until the directory's audio files stop appearing/growing/renaming. With
    ``expected`` (the track count), once that many files are there it polls every 0.25 s.
    With ``pcm`` (the export asks for 16/24-bit) a WAV still in float is not done: Logic 12.4
    renders each stem as 32-bit float, pauses, then rewrites it in place as PCM (full suite
    2026-12-14: two Session Player stems were read as float, and a verify's next AppleScript
    timed out while Logic was still converting)."""
    deadline = time.monotonic() + timeout
    last, stable = None, 0
    while time.monotonic() < deadline:
        snap = tuple(sorted((n, os.path.getsize(os.path.join(directory, n)))
                            for n in os.listdir(directory)
                            if n.rpartition(".")[2].lower() in STEM_EXTENSIONS))
        if snap and snap == last and all(size > 0 for _, size in snap) and not (
                pcm and any(_wav_float(os.path.join(directory, n)) for n, _ in snap)):
            stable += 1
            if stable >= settle_polls:
                return [os.path.join(directory, n) for n, _ in snap]
        else:
            stable = 0
        last = snap
        time.sleep(STEM_POLL_FAST if expected and len(snap) >= expected else 1.0)
    raise TimeoutError(f"Stem export into {directory} did not finish within {timeout:.0f}s")


def export_stems(session: Session, out_dir: str, timeout: float = 600.0,
                 expected: int | None = None) -> dict:
    """File > Export > All Tracks as Audio Files… into an empty ``out_dir``."""
    out = os.path.abspath(os.path.expanduser(out_dir))
    if os.path.isdir(out) and os.listdir(out):
        raise FileExistsError(f"{out} is not empty; choose a new folder for stems")
    os.makedirs(out, exist_ok=True)
    project_mod._require_document(session)
    bridge.require_no_alert()
    started = time.time()
    # a checked press; a stale File menu relaunches Logic (one saved document) or stops (X1 C5)
    project_mod.trigger_menu_recovering(session, "File", "Export", "All Tracks as Audio Files…")
    try:
        bridge.wait_for_panel("Export", timeout=10)
        settings = _export_settings()
        if settings.get("file_type") and settings["file_type"] not in ("WAVE", "AIFF"):
            raise RuntimeError(f"Export File Type is {settings['file_type']!r}; set it to WAVE or "
                               "AIFF in Logic's export panel (the choice is remembered) and retry.")
        bridge.fill_file_panel(out, button="Export")
    except BaseException:
        _dismiss_late_export_panel()     # never leave it open, even if it came late (X1 C6)
        raise
    pcm = (settings.get("bit_depth") or "").strip() in ("16-bit", "24-bit")
    files = _wait_stable_files(out, timeout, expected=expected, pcm=pcm)
    warnings = []
    if settings.get("normalize") and settings["normalize"].strip().lower() == "on":
        warnings.append("Export Normalize is On: stem levels are not comparable to each other.")
    return {"action": "export_stems", "directory": out, "stems": files, "settings": settings,
            "seconds": round(time.time() - started, 1), "warnings": warnings}


def map_stems_to_tracks(stems: list[str], tracks: list[dict]) -> tuple[list[dict], list[str]]:
    """Match Logic's ``<track name>[_N].<ext>`` files to live tracks, in track order."""
    import re
    pool: dict[str, list[str]] = {}
    for path in sorted(stems, key=lambda p: (re.sub(r"_(\d+)$", "", os.path.splitext(os.path.basename(p))[0]),
                                             int((re.search(r"_(\d+)$", os.path.splitext(p)[0]) or [0, 0])[1]))):
        base = re.sub(r"_(\d+)$", "", os.path.splitext(os.path.basename(path))[0])
        pool.setdefault(base, []).append(path)
    mapped = []
    for t in tracks:
        bucket = pool.get(t["name"])
        mapped.append({**{k: t[k] for k in ("index", "name")},
                       "stem": bucket.pop(0) if bucket else None})
    leftover = [p for paths in pool.values() for p in paths]
    return mapped, leftover


def verify(session: Session, midi: str | None = None, out_dir: str | None = None,
           timeout: float = 600.0, key: str | None = None) -> dict:
    """Export every track as a stem and check each one is audible and correct.

    With ``midi`` (the file the project was built from), MIDI note track *i* is checked
    against the *i*-th Logic track that holds no placed loop: drum pieces per class,
    melodic parts by pitch. Tracks with loops placed by ``sounds place`` are checked
    per loop: region on its bar (Logic readback), attacks on the grid at the project
    tempo, and the key (``key``, else the loop's own key).
    """
    from cli_anything.logic_pro.core import analysis, catalog
    from cli_anything.logic_pro.core import loops as loops_mod
    from cli_anything.logic_pro.core.session import harness_home

    if out_dir is None:
        name = (session.state.get("project_name") or "project").replace("/", "_")
        out_dir = str(harness_home() / "stems" / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}")
    bridge.collapse_track_stacks()   # one track per stack: stems are per stack, not per pad
    live = bridge.logic_track_headers()
    placed = loops_mod.placed_loops(session)
    loop_tracks = {l["track"] for l in placed}
    lanes = {lane["index"]: lane for lane in bridge.logic_regions()} if placed else {}
    exported = export_stems(session, out_dir, timeout, expected=len(live))
    mapped, leftover = map_stems_to_tracks(exported["stems"], live)
    warnings = list(exported["warnings"])
    timing = loops_mod.project_timing(session) if placed else None
    midi_tracks = analysis.midi_note_onsets(midi) if midi else []
    plain = [t["index"] for t in live if t["index"] not in loop_tracks]
    unverified = [] if live else ["the project has no tracks: nothing was checked"]
    if midi and len(midi_tracks) != len(plain):
        warnings.append(f"MIDI has {len(midi_tracks)} note tracks but Logic shows {len(plain)} tracks "
                        "without placed loops; per-note checks skipped (stems still profiled).")
        unverified.append(f"notes not checked on any track: the MIDI has {len(midi_tracks)} note "
                          f"tracks and Logic {len(plain)} (X1 C10)")
        midi_tracks = []
    midi_for = dict(zip(plain, midi_tracks))
    if leftover:
        warnings.append(f"Unmatched stem files: {[os.path.basename(p) for p in leftover]}")
    results = []
    for m in mapped:
        if m["stem"] is None:
            results.append({**m, "passed": False, "checks": [
                {"piece": "stem", "passed": False, "reason": "no stem file for this track"}]})
            continue
        mt = midi_for.get(m["index"])
        if midi and midi_tracks and mt is None and m["index"] not in loop_tracks:
            unverified.append(f"{m['name']}: notes not checked (no MIDI track for it)")
        pads = catalog.kit_pads(m["name"]) if mt and mt["is_drum"] else None
        r = analysis.analyze_stem(m["stem"], mt, pads)
        if pads:
            r["pad_map"] = m["name"]
        if mt:
            r["midi_track"] = mt["name"]
        track_loops = [l for l in placed if l["track"] == m["index"]]
        if track_loops and not r["profile"]["silent"]:
            audio = analysis.load_audio(m["stem"])
            for loop in track_loops:
                r["checks"].append(_region_check(lanes.get(m["index"]), loop))
                r["checks"] += analysis.check_loop(audio, loop, timing["tempo_bpm"],
                                                   timing["beats_per_bar"], key)
            r["loops"] = [l["name"] for l in track_loops]
            r["passed"] = all(c["passed"] is not False for c in r["checks"])
        results.append({**m, **r})
    failures = [f"{r['name']}: {c['piece']}: {c.get('reason', 'failed')}"
                for r in results for c in r["checks"] if c["passed"] is False]
    inconclusive = [f"{r['name']}: {c['piece']}: {c.get('reason', '')}"
                    for r in results for c in r["checks"] if c["passed"] is None]
    # a part counts as verified only with evidence for it (X1 C10): failures fail; checks that
    # could not decide, or tracks never checked, leave the verification incomplete
    if failures:
        state = "failed"
    elif unverified or inconclusive:
        state = "incomplete"
    elif not midi:
        state = "audible only"           # asked for levels only: no note was checked
    else:
        state = "verified"
    return {"action": "verify", "state": state, "passed": state in ("verified", "audible only"),
            "failures": failures, "inconclusive": inconclusive, "unverified": unverified,
            "tracks": results, "stems_dir": exported["directory"],
            "export_settings": exported["settings"], "timing": timing, "warnings": warnings}


def _region_check(lane: dict | None, loop: dict) -> dict:
    """Logic's own readback: a region of this loop starts on the loop's bar."""
    piece = f"loop {loop['name']} @ bar {loop['bar']} region"
    regions = (lane or {}).get("regions", [])
    starts = [r["start_bar"] for r in regions if r["name"].startswith(loop["name"])]
    if loop["bar"] in starts:
        return {"piece": piece, "passed": True}
    return {"piece": piece, "passed": False,
            "reason": f"Logic shows no {loop['name']!r} region starting at bar {loop['bar']} on this "
                      f"track (found starts: {starts or 'none'})"}
