"""Mackie Control (MCU) protocol, as Logic Pro 12.4 speaks it to a surface (ROADMAP D0).

Measured 2026-12-09 with a virtual CoreMIDI port (``utils/coremidi.py``):

* Logic scans every new MIDI port at once, and again every ~20 s and at launch, with
  Mackie *device queries* ``F0 00 00 66 <model> 00 F7`` for models 0x10/0x11 (Logic
  Control / XT), 0x14/0x15 (MCU / XT) and 0x17, each followed by a *version request*
  ``… <model> 13 00 F7``.
* Answering as an MCU (model 0x14) with a *host connection query* (``01`` + 7-byte serial
  + 4-byte challenge) and a version reply (``14`` + ASCII) is enough: Logic installs a
  "Mackie Control" (module "Logic Control", version as sent) on that port by itself, opens
  its Control Surface Setup window, and sends the initial state: meter modes (``20``/``21``),
  transport click (``0A``), touch sensitivity (``0E``), LCD text (``12``), button LEDs
  (note-on, ch 1), faders (pitch bend, ch 1-9), V-Pot rings (CC 0x30-0x37) and the
  timecode/assignment digits (CC 0x40-0x4B). It never sent the ``02`` host reply.

Nothing here touches Logic's GUI: state is read from what Logic sends, and commands are what
a hardware surface would send (pitch bend for a fader, with touch on/off around it).
"""

from __future__ import annotations

import contextlib

from dataclasses import dataclass, field

SYSEX_HEADER = bytes([0xF0, 0x00, 0x00, 0x66])
MODEL_MCU = 0x14
DEVICE_QUERY, HOST_CONNECTION_QUERY, HOST_CONNECTION_REPLY = 0x00, 0x01, 0x02
HOST_CONNECTION_CONFIRM, VERSION_REQUEST, VERSION_REPLY = 0x03, 0x13, 0x14
LCD = 0x12
LCD_CELLS, LCD_CELL_WIDTH, LCD_ROW = 8, 7, 56
FADER_TOUCH_NOTE = 0x68          # note 0x68 + strip: fader touch (0x70 = master)
SERIAL = b"HARNES1"              # 7 ASCII bytes, shown in Logic's setup as the serial
VERSION = b"V1.02"


def split_messages(data: bytes) -> list[bytes]:
    """Split a packet into complete MIDI messages (status bytes always present from Logic;
    running status is still handled)."""
    out, i, status = [], 0, None
    lengths = {0x80: 3, 0x90: 3, 0xA0: 3, 0xB0: 3, 0xC0: 2, 0xD0: 2, 0xE0: 3}
    while i < len(data):
        b = data[i]
        if b == 0xF0:
            end = data.find(b"\xF7", i)
            end = len(data) - 1 if end < 0 else end
            out.append(bytes(data[i:end + 1]))
            i = end + 1
            continue
        if b >= 0xF8:                      # real-time byte
            out.append(bytes([b]))
            i += 1
            continue
        if b & 0x80:
            status = b
            n = lengths.get(b & 0xF0, 1)
            out.append(bytes(data[i:i + n]))
            i += n
        elif status is not None:           # running status
            n = lengths.get(status & 0xF0, 1) - 1
            out.append(bytes([status]) + bytes(data[i:i + n]))
            i += n
        else:
            i += 1
    return out


def handshake_replies(msg: bytes, model: int = MODEL_MCU) -> list[bytes]:
    """What an MCU answers to Logic's scan: device query -> host connection query; version
    request -> version reply; host connection reply (never seen from Logic) -> confirm."""
    head = SYSEX_HEADER + bytes([model])
    if not msg.startswith(head) or len(msg) < 7:
        return []
    cmd = msg[5]
    if cmd == DEVICE_QUERY:
        return [head + bytes([HOST_CONNECTION_QUERY]) + SERIAL + b"\x00\x00\x00\x00\xF7"]
    if cmd == VERSION_REQUEST:
        return [head + bytes([VERSION_REPLY]) + VERSION + b"\xF7"]
    if cmd == HOST_CONNECTION_REPLY:
        return [head + bytes([HOST_CONNECTION_CONFIRM]) + SERIAL + b"\xF7"]
    return []


@dataclass
class McuState:
    """Everything Logic has told the surface so far."""
    lcd: bytearray = field(default_factory=lambda: bytearray(b" " * (2 * LCD_ROW)))
    faders: dict[int, int] = field(default_factory=dict)      # strip 0-7, 8 = master -> 0..16383
    leds: dict[int, int] = field(default_factory=dict)        # note -> velocity (0 off, 0x7F on)
    vpots: dict[int, int] = field(default_factory=dict)       # strip -> ring value
    digits: dict[int, int] = field(default_factory=dict)      # CC 0x40-0x4B -> character code
    connected: bool = False                                    # Logic has sent its initial state
    messages: int = 0

    def feed(self, msg: bytes) -> None:
        self.messages += 1
        if not msg:
            return
        st = msg[0]
        if msg.startswith(SYSEX_HEADER) and len(msg) >= 7:
            cmd = msg[5]
            if cmd == LCD and len(msg) >= 8:
                pos, text = msg[6], msg[7:-1] if msg.endswith(b"\xF7") else msg[7:]
                end = min(len(self.lcd), pos + len(text))
                self.lcd[pos:end] = text[:end - pos]
                self.connected = True
            elif cmd in (0x20, 0x21, 0x0A, 0x0B, 0x0C, 0x0E, 0x72):
                self.connected = True
            return
        kind = st & 0xF0
        if kind == 0xE0 and len(msg) == 3:                    # fader position
            self.faders[st & 0x0F] = (msg[2] << 7) | msg[1]
        elif kind == 0x90 and len(msg) == 3:                  # button LED
            self.leds[msg[1]] = msg[2]
        elif kind == 0xB0 and len(msg) == 3:
            cc, val = msg[1], msg[2]
            if 0x30 <= cc <= 0x37:
                self.vpots[cc - 0x30] = val
            elif 0x40 <= cc <= 0x4B:
                self.digits[cc] = val

    def lcd_rows(self) -> tuple[str, str]:
        text = self.lcd.decode("latin-1")
        return text[:LCD_ROW], text[LCD_ROW:]

    def cells(self, row: int = 0) -> list[str]:
        """The 8 strip cells of an LCD row (7 characters each, stripped)."""
        line = self.lcd_rows()[row]
        return [line[i * LCD_CELL_WIDTH:(i + 1) * LCD_CELL_WIDTH].strip() for i in range(LCD_CELLS)]

    def level(self, strip: int) -> float | None:
        """The level Logic prints on row 2 for a touched fader. It starts in the strip's cell but
        may run past its 7 characters ("-10.9 dB"), so read up to the next "dB". The last cell
        is right-aligned instead and may start in cell 7 ("     -10.9 dB ", measured 12.4)."""
        import re
        row = self.lcd_rows()[1]
        start = strip * LCD_CELL_WIDTH
        level = r"([+-]?(?:\d+(?:\.\d+)?|oo|inf))\s*dB"
        if strip == LCD_CELLS - 1:
            found = list(re.finditer(level, row[start - LCD_CELL_WIDTH:], re.I))
            m = found[-1] if found else None
        else:
            m = re.match(r"\s*" + level, row[start:start + 12], re.I)
        return parse_db(m.group(1) + " dB") if m else None

    def led(self, note: int) -> bool:
        return self.leds.get(note, 0) > 0

    def pan(self, strip: int) -> int | None:
        """The pan value Logic prints in the strip's row-2 cell while the V-Pots are in pan
        mode; None while that cell shows something else (a touched fader's level)."""
        return parse_pan(self.cells(1)[strip])

    def assignment(self) -> str:
        """The two assignment digits (CC 0x4B left, 0x4A right): the V-Pot mode, "PN" = pan."""
        return "".join(seven_segment(self.digits.get(cc, 0x20)) for cc in (0x4B, 0x4A)).strip()


# Button notes (MCU): REC 0x00-07, SOLO 0x08-0F, MUTE 0x10-17, SELECT 0x18-1F; bank left/right
# 0x2E/0x2F, channel left/right 0x30/0x31; transport: stop 0x5D, play 0x5E, record 0x5F.
BUTTON = {"rec": 0x00, "solo": 0x08, "mute": 0x10, "select": 0x18,
          "bank_left": 0x2E, "bank_right": 0x2F, "channel_left": 0x30, "channel_right": 0x31,
          "stop": 0x5D, "play": 0x5E, "record": 0x5F}


ASSIGN_PAN = 0x2A        # V-Pot assignment button "Pan/Surround"
VPOT_CC = 0x10           # CC 0x10 + strip: V-Pot rotation (bit 6 = counter-clockwise, low 6 bits = ticks)
PAN_RANGE = (-64, 63)    # Logic's pan knob
ASSIGN_SEND = 0x29       # "Send": multichannel send view ("S1".."S8") <-> channel view ("SE")
ASSIGN_PLUGIN = 0x2B     # "Plug-in": multichannel insert view ("P1".."P8") <-> channel view ("PL")
CURSOR_UP, CURSOR_DOWN = 0x60, 0x61      # in a multichannel view: previous / next send or insert slot
CURSOR_LEFT, CURSOR_RIGHT = 0x62, 0x63   # on a plug-in's parameter pages: previous / next page
VPOT_PUSH = 0x20         # note 0x20 + strip: V-Pot push (commits a browsed destination or plug-in)
SEND_PARAMS = {"dest": 0, "level": 1}    # V-Pot pushed while Send is held (row 2 then reads
                                         # "Dest Level Pos Mute CStrip CStr2 Ds/LvM Ds/LvC")
TRANSIENT_TEXTS = ("Volume", "parameter:", "Parameter:", "Instantiate", "Destination", "Plug-in",
                   "Select")      # a Select press writes "Select" over the strip's name ~2 s
SEND_TICKS = 128         # a send knob runs 0 (-oo) .. 128 ticks (+6.0 dB)
PAGE_TEXT_SECONDS = 3.0  # "Page k/M" covers row 1's last cells for ~1.5 s after a page press


def parse_page(row1: str) -> tuple[int, int] | None:
    """The "Page k/M" text Logic writes over row 1 after a page press on a plug-in (12.4)."""
    import re
    m = re.search(r"Page (\d+)/(\d+)", row1)
    return (int(m.group(1)), int(m.group(2))) if m else None


def parse_number(text: str) -> float | None:
    """The number a plug-in value starts with: "+2.2dB" 2.2, "42.2Hz" 42.2, "2.28kHz" 2280,
    "3.9:1" 3.9, "100 %" 100; None for text values ("Off", "StudoA", "-oo")."""
    import re
    m = re.match(r"\s*([+-]?\d+(?:\.\d+)?)\s*(k(?:Hz)?\b)?", text or "")
    if not m:
        return None
    return float(m.group(1)) * (1000 if m.group(2) else 1)


def _same_text(a: str, b: str) -> bool:
    return "".join(a.split()).lower() == "".join(b.split()).lower()


def seven_segment(value: int) -> str:
    """An MCU timecode/assignment digit: 0x00-0x1F are '@', 'A'..'Z', ...; 0x20-0x3F are ASCII;
    bit 6 is the dot."""
    c = value & 0x3F
    return chr(c + 0x40) if c < 0x20 else chr(c)


def turn_vpot(strip: int, ticks: int) -> list[bytes]:
    """Turn V-Pot ``strip`` (0-7) by ``ticks`` (negative = counter-clockwise, at most 63)."""
    if not 0 <= strip <= 7:
        raise ValueError("strip must be 0-7")
    n = max(1, min(63, abs(int(ticks))))
    return [bytes([0xB0, VPOT_CC + strip, (0x40 if ticks < 0 else 0) | n])]


def parse_pan(cell: str) -> int | None:
    """A row-2 pan cell: '0' centre; '-20' / '+20' (also 'L20' / 'R20', '<20' / '>20') -> -20 / 20.
    None if the cell is not a pan value (empty, 'Volume', a dB level)."""
    import re
    t = cell.strip().replace(" ", "")
    m = re.fullmatch(r"([+-]?)(\d{1,2})", t)
    if m:
        return -int(m.group(2)) if m.group(1) == "-" else int(m.group(2))
    m = re.fullmatch(r"([LR<>])(\d{1,2})", t, re.I)
    if m:
        return -int(m.group(2)) if m.group(1).upper() in ("L", "<") else int(m.group(2))
    return None


def send_db(ticks: int) -> float:
    """Logic's send level after ``ticks`` V-Pot ticks up from -oo (measured 12.4: 1 -78.4,
    2 -66.3, 12 -35.2, 42 -13.4, 105 +2.5, 128 +6.0 dB; within 0.1 dB of 6 + 40 log10(k/128))."""
    import math
    return -math.inf if ticks <= 0 else 6 + 40 * math.log10(min(ticks, SEND_TICKS) / SEND_TICKS)


def send_ticks(db: float) -> int:
    """The tick count (0..128) whose level is nearest ``db`` on the curve of ``send_db``."""
    import math
    if db == -math.inf:
        return 0
    return max(0, min(SEND_TICKS, round(SEND_TICKS * 10 ** ((db - 6) / 40))))


def send_tolerance(db: float) -> float:
    """One tick of the send knob at ``db`` (the readback can be at most that far off)."""
    k = max(1, send_ticks(db))
    return round(max(0.15, (send_db(min(k + 1, SEND_TICKS)) - send_db(max(k - 1, 1))) / 2), 2)


def parse_dest(cell: str) -> str | None:
    """A row-2 cell in the send Dest view: '--' (no send) or '' -> None, else the destination."""
    t = cell.strip()
    return None if t in ("", "--") else t


def press(note: int) -> list[bytes]:
    """A button press and release, as the surface sends it."""
    return [bytes([0x90, note, 0x7F]), bytes([0x90, note, 0x00])]


def move_fader(strip: int, value: int) -> list[bytes]:
    """Touch, move and release fader ``strip`` (0-7, 8 = master) to ``value`` (0-16383)."""
    if not 0 <= strip <= 8:
        raise ValueError("strip must be 0-8")
    value = max(0, min(16383, int(value)))
    touch = FADER_TOUCH_NOTE + strip
    return [bytes([0x90, touch, 0x7F]), bytes([0xE0 | strip, value & 0x7F, value >> 7]),
            bytes([0x90, touch, 0x00])]


# ── live bridge (a virtual port this process owns) ──────────────────────

PORT_NAME = "Logic Harness MCU"
ZERO_DB = 12443          # fader value Logic sends for 0.0 dB (measured, 12.4)
FADER_MAX = 14845        # Logic clamps a full-scale move to this (+6.0 dB)


def parse_db(cell: str) -> float | None:
    """'-6.0 dB' -> -6.0, '+6.0 dB' -> 6.0, '-oo dB' -> -inf; None if not a level."""
    import math
    import re
    t = cell.strip().replace(" ", "")
    if t.lower().startswith("-oo") or t.lower().startswith("-inf"):
        return -math.inf
    m = re.match(r"^([+-]?\d+(?:\.\d+)?)dB$", t, re.I)
    return float(m.group(1)) if m else None


# D19 (4): Cursor Up/Down between slots is answered with the new digits and row 2 in one burst
# 0.02-0.28 s after the press (measured 2026-12-12, 12.4); wait for the digits, then a quiet.
SLOT_STEP_LIMIT = 1.5
SLOT_STEP_QUIET = 0.15
# Row 2 can trail the digits (full suite 2026-12-12: an insert slot read as the last slot's), so
# each step keeps at least 0.3 s from the press (the old fixed wait was 0.3 s + 0.15 s quiet).
SLOT_STEP_MINIMUM = 0.3
# A V-Pot push or a Plug-in press is answered in 0.02-0.05 s (measured 2026-12-12); the old fixed
# waits (0.6-1.0 s) become: wait for a change, then 0.15 s quiet, at least 0.2 s in all.
PRESS_LIMIT = 1.5
PRESS_QUIET = 0.15
PRESS_MINIMUM = 0.2
OPEN_PAGES_MINIMUM = 1.0   # after the push that opens a plug-in's pages, before a page press


class _PageMismatch(RuntimeError):
    """A plug-in page shows other names than were seen (or cached) for it."""


class _CacheMiss(Exception):
    """The page cache does not cover the request or no longer matches: walk the pages."""


class McuBridge:
    """Pose as a Mackie Control on a virtual port and keep ``state`` in sync with Logic.

    The first time, Logic installs the surface itself (its Control Surface Setup window
    opens once); afterwards it reconnects within ~0.5 s whenever the port appears.
    """

    def __init__(self, name: str = PORT_NAME, port=None):
        import time as _time
        self._time = _time
        self._owns_port = port is None
        self._owner = None
        if port is None:
            _take_owner(self)
            try:
                _wait_after_last_close()
                port = self._new_port(name)
            except BaseException:
                _release_owner(self)
                raise
        self.port = port
        self.state = McuState()
        self.offset: int | None = None       # global strip (0-based) in slot 0; None until home()
        self._names: list[str] = []          # row 1 of the view at ``offset``, read with names shown
        self._curve: dict[int, float] = {}   # fader value -> dB Logic showed, this session (D19)
        self._multi = False                  # the insert view across the strips is shown (checked)
        self.page_cache: dict | None = None   # D19 (5): plug-in LCD name -> pages seen (fx)

    @staticmethod
    def _new_port(name: str):
        from cli_anything.logic_pro.utils.coremidi import VirtualPort
        return VirtualPort(name)

    def pump(self, seconds: float = 0.2) -> None:
        end = self._time.monotonic() + seconds
        while True:
            for _t, data in self.port.drain():
                for msg in split_messages(data):
                    for reply in handshake_replies(msg):
                        self.port.send(reply)
                    self.state.feed(msg)
            if self._time.monotonic() >= end:
                return
            self._time.sleep(0.02)

    def connect(self, timeout: float = 45.0) -> float:
        """Wait until Logic has sent its initial state; return the seconds it took."""
        started = self._time.monotonic()
        retried = False
        while not self.state.connected:
            silent = self.state.messages == 0 and self._time.monotonic() - started > RETRY_SILENT
            if silent and not retried and self._owns_port:
                # Logic ignored this port (it appeared too soon after the last one closed):
                # take it down, wait, and offer a new one once
                retried = True
                name = self.port.name
                self.port.close()
                self._time.sleep(PORT_GAP)
                self.port = self._new_port(name)
            if self._time.monotonic() - started > timeout:
                raise TimeoutError(
                    f"Logic did not talk to the Mackie Control on '{self.port.name}' within "
                    f"{timeout:.0f}s. Is Logic running, and is the surface enabled (Logic Pro > "
                    "Control Surfaces > Bypass All Control Surfaces off)?")
            self.pump(0.3)
        # let the full initial dump arrive: Logic sends it in pieces (names can come after the
        # faders), so wait until nothing new has arrived for 0.6 s (at most 8 s)
        quiet_since, last = self._time.monotonic(), self.state.messages
        deadline = quiet_since + 8.0
        while self._time.monotonic() < deadline:
            self.pump(0.2)
            if self.state.messages != last:
                last, quiet_since = self.state.messages, self._time.monotonic()
            elif self._time.monotonic() - quiet_since >= 0.6:
                break
        return round(self._time.monotonic() - started, 1)

    # buttons after which the multichannel insert view is no longer known to be shown
    _VIEW_CHANGERS = {ASSIGN_PAN, ASSIGN_SEND, ASSIGN_PLUGIN, *range(0x18, 0x20), *range(0x20, 0x28)}

    def send(self, messages: list[bytes]) -> None:
        for m in messages:
            if len(m) == 3 and m[0] == 0x90 and m[2] and m[1] in self._VIEW_CHANGERS:
                self._multi = False
            self.port.send(m)

    def strips(self) -> list[dict]:
        """Name (LCD, abbreviated by Logic) and fader value of the 8 strips in view, numbered
        globally once the view is homed."""
        names = self.state.cells(0)
        base = self.offset or 0
        return [{"strip": base + i + 1, "name": names[i], "fader": self.state.faders.get(i)}
                for i in range(LCD_CELLS) if names[i]]

    # Banks (LOGIC.md §6): Logic keeps the view offset across reconnects, clamps it to
    # 0..(total - 8), and sends only what changed, so a move is judged by traffic, except
    # between 8 display-identical strips (which never include the end view's St Out/Master).

    def _press_and_wait(self, msgs: list[bytes], limit: float = PRESS_LIMIT,
                        minimum: float = PRESS_MINIMUM) -> bool:
        """Send ``msgs`` and pump until the digits or the LCD change (Logic's answer), then a short
        quiet; at least ``minimum`` s. Returns whether anything changed within ``limit`` s."""
        before = (self.state.assignment(), self.state.lcd_rows())
        start = self._time.monotonic()
        if msgs:
            self.send(msgs)
        changed = self._await(lambda: (self.state.assignment(), self.state.lcd_rows()) != before, limit)
        self._settle(max(0.0, minimum - (self._time.monotonic() - start)), quiet=PRESS_QUIET)
        return changed

    def _await(self, cond, limit: float) -> bool:
        """Pump until ``cond()`` holds or ``limit`` s pass; return whether it held."""
        deadline = self._time.monotonic() + limit
        while not cond():
            if self._time.monotonic() >= deadline:
                return False
            self.pump(0.02)
        return True

    def _settle(self, wait: float | None = None, quiet: float = 0.15, limit: float = 3.0) -> int:
        """Pump for at least ``wait`` s, then until ``quiet`` s pass with nothing new; return
        how many messages arrived."""
        start, n = self._time.monotonic(), self.state.messages
        self.pump(STEP_WAIT if wait is None else wait)
        last, since = self.state.messages, self._time.monotonic()
        while self._time.monotonic() - start < limit and self._time.monotonic() - since < quiet:
            self.pump(0.05)
            if self.state.messages != last:
                last, since = self.state.messages, self._time.monotonic()
        return self.state.messages - n

    def home(self) -> None:
        """Show strips 1-8: a burst of bank-left presses (the offset clamps at 0)."""
        burst: list[bytes] = []
        for _ in range(HOME_PRESSES):
            burst += press(BUTTON["bank_left"])
        self.send(burst)
        self._settle()
        self.offset = 0
        # a fader touched just before (this run or the last) still shows "Volume", and a mode
        # change "... parameter: -": wait for Logic's restore (~2.1 s) so names and the
        # identical-strips test hold
        self.wait_names()

    def wait_names(self, limit: float = 3.0) -> bool:
        """Pump until row 1 shows strip names again, not one of Logic's transient texts.
        True when the names are back, False when ``limit`` ran out first."""
        def transient():
            return any(w in self.state.lcd_rows()[0] for w in TRANSIENT_TEXTS)
        deadline = self._time.monotonic() + limit
        while self._time.monotonic() < deadline and transient():
            self.pump(0.1)
        return not transient()

    def _uniform(self) -> bool:
        """All 8 slots show the same thing (so a move between them sends nothing)."""
        st = self.state
        rows = st.cells(0), st.cells(1)
        slots = {(rows[0][i], rows[1][i], st.faders.get(i), st.vpots.get(i),
                  *(st.leds.get(BUTTON[k] + i, 0) for k in ("rec", "solo", "mute", "select")))
                 for i in range(LCD_CELLS)}
        return len(slots) == 1 and bool(rows[0][0])

    def step(self) -> bool:
        """Move the view one strip right; False at the end."""
        if self.offset is None:
            raise RuntimeError("home() the view before stepping it")
        uniform = self._uniform()
        self.send(press(BUTTON["channel_right"]))
        moved = self._settle() > 0 or uniform
        if moved:
            self.offset += 1
        return moved

    def goto(self, strip: int, rehome: bool = True) -> int:
        """Bring global strip ``strip`` (1-based) into view; return its slot (0-7). With
        ``rehome`` False a strip already in the homed view is used as it is (D19: a fader move
        leaves "Volume" over the names for ~2 s, which a re-home waits out); ``_names`` keeps
        the names read when the view was reached."""
        slot = strip - 1 - (self.offset if self.offset is not None else 0)
        if not rehome and self.offset is not None and 0 <= slot < LCD_CELLS \
                and slot < len(self._names) and self._names[slot]:
            return slot
        self.home()
        while strip - 1 - self.offset >= LCD_CELLS and self.step():
            pass
        slot = strip - 1 - self.offset
        if not 0 <= slot < LCD_CELLS or not self.state.cells(0)[slot]:
            raise LookupError(f"Strip {strip} does not exist (the surface shows "
                              f"{self.offset + len(self.strips())} strips).")
        self._names = list(self.state.cells(0))
        return slot

    def scan(self, levels: bool = True, sends: bool = False, inserts: bool = False) -> list[dict]:
        """Every strip (tracks, then St Out and Master), numbered 1..total: name, fader,
        mute/solo/rec and, with ``levels``, the dB level Logic prints for a touched fader;
        with ``sends``/``inserts``, each strip's used send slots (destination and level) and
        insert slots (Logic's LCD abbreviation). The V-Pots end in pan mode.

        Two passes: a touched fader makes Logic print "Volume" over two LCD cells and restore
        them only ~2 s after release, which would hide names and break the identical-strips
        test in ``step``. So names come first; the level pass steps the now-known count."""
        self.ensure_pan_mode()           # row 2 holds pan values only in pan mode
        self.home()

        def entry(slot: int) -> dict:
            return {"strip": self.offset + slot + 1, "name": self.state.cells(0)[slot],
                    "fader": self.state.faders.get(slot), "pan": self.state.pan(slot),
                    **{k: self.state.led(BUTTON[k] + slot) for k in ("mute", "solo", "rec")}}

        out = [entry(i) for i in range(LCD_CELLS) if self.state.cells(0)[i]]
        if len(out) == LCD_CELLS:
            while len(out) < MAX_STRIPS and self.step():
                out.append(entry(LCD_CELLS - 1))
        if (sends or inserts) and out:
            self._each_view(len(out), lambda: self._read_view(out, sends, inserts))
            self.ensure_pan_mode()
        if levels and out:
            self.home()
            for s in out[:LCD_CELLS]:
                s["db"] = self.read_db(s["strip"] - 1)
            for s in out[LCD_CELLS:]:
                self.send(press(BUTTON["channel_right"]))
                self._settle()
                self.offset += 1
                s["db"] = self.read_db(LCD_CELLS - 1)
        return out

    def read_db(self, strip: int, settle: float = 0.6, poll: bool = False) -> float | None:
        """Touch fader ``strip`` (0-based) without moving it; Logic shows its level on LCD row 2.
        With ``poll`` it returns as soon as a level shows for the strip (at most ``settle``):
        for the fader just set, whose level text Logic keeps live for 2.04 s after release."""
        touch = FADER_TOUCH_NOTE + strip
        self.send([bytes([0x90, touch, 0x7F])])
        if poll:
            deadline = self._time.monotonic() + settle
            self.pump(0.05)
            while self.state.level(strip) is None and self._time.monotonic() < deadline:
                self.pump(0.02)
        else:
            self.pump(settle)
        value = self.state.level(strip) if strip < LCD_CELLS else None
        self.send([bytes([0x90, touch, 0x00])])
        self.pump(0.05 if poll else 0.2)
        return value

    def _move_and_read(self, strip: int, value: int, limit: float = 0.3) -> float | None:
        """Move touched fader ``strip`` to ``value``; return the level Logic prints, as soon as
        it changes (measured: ~25 ms), else after ``limit`` (the same level as before)."""
        before = self.state.level(strip)
        self.send([bytes([0xE0 | strip, value & 0x7F, value >> 7])])
        deadline = self._time.monotonic() + limit
        self.pump(0.02)
        while self.state.level(strip) == before and self._time.monotonic() < deadline:
            self.pump(0.02)
        shown = self.state.level(strip)
        if shown is not None and shown != before:   # unchanged may be a level Logic prints late
            self._curve[value] = shown
        return shown

    def _next_value(self, lo: int, hi: int, target: float) -> int:
        """A fader value strictly between ``lo`` and ``hi``: interpolated between the nearest
        values Logic has shown a finite level for on each side of ``target`` (the curve is
        Logic's, learned in this session), else the midpoint."""
        import math
        mid = (lo + hi) // 2
        below = [(v, d) for v, d in self._curve.items() if lo <= v <= hi and math.isfinite(d) and d < target]
        above = [(v, d) for v, d in self._curve.items() if lo <= v <= hi and math.isfinite(d) and d > target]
        if not below or not above:
            return mid
        (v0, d0), (v1, d1) = max(below), min(above)
        if d1 <= d0 or v1 <= v0:
            return mid
        guess = round(v0 + (target - d0) * (v1 - v0) / (d1 - d0))
        return max(lo + 1, min(hi - 1, guess)) if hi - lo > 1 else mid

    def set_db(self, strip: int, target: float, tolerance: float = 0.05, steps: int = 16) -> dict:
        """Move fader ``strip`` until Logic's own readout is within ``tolerance`` dB of ``target``.

        A bracketed search on the fader value, judged by the level Logic prints while the fader
        is touched (the value->dB curve is Logic's, so it is never assumed here): each move is
        interpolated between the levels Logic has shown, and a move whose bracket side repeats
        falls back to the midpoint so it always narrows (D19: 3-5 moves of ~25 ms each)."""
        lo, hi = 0, FADER_MAX
        best, sent, side, same = None, None, None, 0
        touch = FADER_TOUCH_NOTE + strip
        self.send([bytes([0x90, touch, 0x7F])])
        try:
            self.pump(0.05)
            for _ in range(steps):
                if lo > hi:
                    break
                if same >= 2:                        # the same side twice running: halve
                    v = (lo + hi) // 2
                else:
                    v = max(lo, min(hi, self._next_value(lo - 1, hi + 1, target)))
                shown, sent = self._move_and_read(strip, v), v
                if shown is None:
                    continue
                if best is None or abs(shown - target) < abs(best[1] - target):
                    best = (v, shown)
                if abs(shown - target) <= tolerance:
                    break
                now = shown < target
                if now:
                    lo = v + 1
                else:
                    hi = v - 1
                same = same + 1 if now == side else 1
                side = now
            if best is not None and best[0] != sent:
                self._move_and_read(strip, best[0])  # end on the closest value shown
        finally:
            self.send([bytes([0x90, touch, 0x00])])
            self.pump(0.05)
        if best is None:
            raise RuntimeError(f"Logic showed no level for strip {strip + 1} while its fader was touched.")
        return {"strip": strip + 1, "target_db": target, "db": best[1], "fader": best[0],
                "echo": self.state.faders.get(strip)}

    def set_button(self, strip: int, kind: str, on: bool) -> tuple[bool, bool]:
        """Press slot ``strip``'s mute/solo/rec if its LED differs from ``on``; returns
        (LED after, LED before) as Logic reports them."""
        note = BUTTON[kind] + strip
        before = self.state.led(note)
        if before != on:
            self.send(press(note))
            self.pump(0.8)
        return self.state.led(note), before

    def ensure_pan_mode(self) -> None:
        """Put the V-Pots in pan mode (assignment digits "PN"), so row 2 shows pan values."""
        if self.state.assignment() != "PN":
            self.send(press(ASSIGN_PAN))
            self._settle(0.5)
            if self.state.assignment() != "PN":
                raise RuntimeError(f"The surface's V-Pots are in mode {self.state.assignment()!r}, "
                                   "not pan (PN), after pressing Pan.")
        # "Pan/Surround parameter: -" covers the names ~2 s, also when the digits already read
        # PN (X1 C8): the mode is restored only once the names are back
        if not self.wait_names():
            raise RuntimeError("The surface's LCD still shows Logic's transient text, not the "
                               "strip names, after 3 s in pan mode.")

    def read_pan(self, strip: int) -> int | None:
        """Strip ``strip``'s (0-based slot) pan as Logic prints it on row 2."""
        self.pump(0.2)
        return self.state.pan(strip)

    def set_pan(self, strip: int, target: int, steps: int = 12) -> dict:
        """Turn V-Pot ``strip`` until Logic's own row-2 value equals ``target`` (closed loop:
        how far one tick moves the knob is Logic's, so it is never assumed here)."""
        lo, hi = PAN_RANGE
        if not lo <= target <= hi:
            raise ValueError(f"pan must be {lo}..{hi}")
        self.ensure_pan_mode()
        shown = self.read_pan(strip)
        if shown is None:
            raise RuntimeError(f"Logic shows no pan value for strip {strip + 1}: "
                               f"{self.state.cells(1)[strip]!r}.")
        before, turns, scale = shown, 0, 1
        for _ in range(steps):
            if shown == target:
                break
            ticks = max(-63, min(63, (target - shown) * scale))
            self.send(turn_vpot(strip, ticks))
            turns += 1
            self.pump(0.35)
            now = self.state.pan(strip)
            if now is None or now == shown:
                scale = min(scale * 2, 63)     # a tick moved less than one unit: turn further
            else:
                # learn Logic's ticks per unit from this turn (rounded, at least 1)
                scale = max(1, min(63, round(abs(ticks) / abs(now - shown))))
                shown = now
        return {"strip": strip + 1, "target_pan": target, "pan": shown, "was": before, "turns": turns}

    # Sends and inserts (1.4, LOGIC.md §6 "Sends", "Plug-ins"). Send / Plug-in toggle between
    # a multichannel view (one send or insert slot across the 8 strips, digits "S1".."S8" /
    # "P1".."P8") and a channel view ("SE" / "PL"); the harness only uses the multichannel one.

    def _each_view(self, total: int, fn) -> None:
        """Call ``fn`` once per bank of 8 strips, from home to the end view."""
        self.home()
        fn()
        while self.offset + LCD_CELLS < total:
            target = min(self.offset + LCD_CELLS, total - LCD_CELLS)
            while self.offset < target and self.step():
                pass
            fn()

    def _read_view(self, out: list[dict], sends: bool, inserts: bool) -> None:
        in_view = [i for i in range(LCD_CELLS) if self.offset + i < len(out)]
        if sends:
            got = self.read_sends(in_view)
            for i in in_view:
                out[self.offset + i].setdefault("sends", got.get(i, []))
        if inserts:
            found: dict[int, list] = {i: [] for i in in_view}
            for k in range(1, 9):
                for i, name in self.read_inserts(k, in_view).items():
                    if name and i in found:
                        found[i].append({"slot": k, "plugin": name})
            for i in in_view:
                out[self.offset + i].setdefault("inserts", found[i])

    def ensure_mode(self, kind: str, slot: int = 1) -> None:
        """Show send (``kind`` "S") or insert ("P") slot ``slot`` across the strips in view."""
        if kind not in ("S", "P") or not 1 <= slot <= 8:
            raise ValueError("kind must be S or P, slot 1-8")
        button = ASSIGN_SEND if kind == "S" else ASSIGN_PLUGIN

        def shown() -> int | None:
            a = self.state.assignment()
            return int(a[1]) if len(a) == 2 and a[0] == kind and a[1].isdigit() else None

        # A plug-in's parameter pages also read "P<n>" (LOGIC.md §6 "Plug-in parameters"), and
        # there Cursor Up/Down switch to the channel's other inserts. Logic can still show one
        # when the harness connects, or return to one when Plug-in is pressed from pan mode (Shelf
        # Life song, 2026-12-11: a parameter value was read as an insert name, "Post Q"). So the
        # insert view is reached from pan mode, where row 1 shows the strip names, and must show
        # the same names; from a parameter page one more Plug-in press shows the inserts.
        if kind == "P" and not (self._multi and shown() is not None):
            self.ensure_pan_mode()
            self.wait_names()
            names = self.state.cells(0)
            for _ in range(3):
                for _ in range(4):       # from pan mode Logic may show the channel view first
                    if shown() is not None:
                        break
                    self.send(press(button))
                    self._settle(0.5)
                if shown() is None:
                    break
                self.wait_names()
                if self.state.cells(0) == names:
                    self._multi = True
                    break
                self.send(press(button))
                self._settle(0.6)
            if not self._multi:
                raise RuntimeError(f"The surface did not show the inserts across the strips (digits "
                                   f"{self.state.assignment()!r}, row 1 {self.state.lcd_rows()[0]!r}).")
        elif kind == "S":
            for _ in range(4):           # from pan mode Logic may show the channel view first
                if shown() is not None:
                    break
                self.send(press(button))
                self._settle(0.5)
        for _ in range(16):
            cur = shown()
            if cur is None or cur == slot:
                break
            pressed = self._time.monotonic()
            self.send(press(CURSOR_DOWN if cur < slot else CURSOR_UP))
            self._await(lambda: shown() != cur, SLOT_STEP_LIMIT)   # D19 (4): was 0.3 s + quiet
            self._settle(max(0.0, SLOT_STEP_MINIMUM - (self._time.monotonic() - pressed)),
                         quiet=SLOT_STEP_QUIET)
        if shown() == slot:
            return
        raise RuntimeError(f"The surface did not show {'send' if kind == 'S' else 'insert'} slot "
                           f"{slot} (assignment digits {self.state.assignment()!r}).")

    def send_param(self, param: str) -> None:
        """Make the V-Pots edit each send's destination ("dest") or level ("level"): hold Send,
        push V-Pot 1 or 2, release Send. Logic keeps the choice across slots and reconnects."""
        self.send([bytes([0x90, ASSIGN_SEND, 0x7F])])
        self._settle(0.3)
        self.send(press(VPOT_PUSH + SEND_PARAMS[param]))
        self._settle(0.2)
        self.send([bytes([0x90, ASSIGN_SEND, 0x00])])
        self._settle(0.5)
        a = self.state.assignment()
        if not (len(a) == 2 and a[0] == "S" and a[1].isdigit()):
            raise RuntimeError(f"After choosing the send {param} the surface shows {a!r}, not a send slot.")

    def _cell_db(self, strip: int) -> float | None:
        """A send level in strip ``strip``'s row-2 cell ('-6.0dB', '-78.4 dB', '-oodB')."""
        import re
        row = self.state.lcd_rows()[1]
        # the unit is dropped when it does not fit the cell ("-78.4"), so it is optional
        m = re.match(r"\s*([+-]?(?:\d+(?:\.\d+)?|oo))(?:\s*dB)?(?:\s|$)",
                     row[strip * LCD_CELL_WIDTH:strip * LCD_CELL_WIDTH + 12], re.I)
        if m:
            return parse_db(m.group(1) + " dB")
        return self.state.level(strip) if strip == LCD_CELLS - 1 else None

    def _row2_from(self, strip: int) -> str:
        return self.state.lcd_rows()[1][strip * LCD_CELL_WIDTH:]

    def _browsed_dest(self, strip: int) -> str:
        import re
        t = self._row2_from(strip)
        m = re.match(r"\s*(--|Output \d+|Bus \d+)", t)
        return m.group(1) if m else t.strip().split("  ")[0]

    def read_sends(self, strips: list[int] | None = None) -> dict[int, list[dict]]:
        """The used send slots of the strips in view (``strips``: slots 0-7; default those with a
        name now): slot -> [{"slot", "dest", "level"}]. Row 1 is not read after a mode change
        (Logic covers its end with "... parameter: -" for ~2 s)."""
        names = self.state.cells(0)
        strips = [i for i in range(LCD_CELLS) if names[i]] if strips is None else strips
        self.ensure_mode("S", 1)
        self.send_param("dest")
        dests: dict[tuple[int, int], str] = {}
        for k in range(1, 9):
            self.ensure_mode("S", k)
            cells = self.state.cells(1)
            for i in strips:
                if parse_dest(cells[i]):
                    dests[(i, k)] = parse_dest(cells[i])
        out: dict[int, list[dict]] = {i: [] for i in strips}
        if dests:
            self.send_param("level")
            for k in sorted({k for _, k in dests}):
                self.ensure_mode("S", k)
                for (i, kk), dest in sorted(dests.items()):
                    if kk == k:
                        out[i].append({"slot": k, "dest": dest, "level": self._cell_db(i)})
        for v in out.values():
            v.sort(key=lambda d: d["slot"])
        return out

    def set_send_dest(self, strip: int, bus: int | None, limit: int = 16) -> dict:
        """Point the shown send slot of strip ``strip`` (0-based slot in view) at Bus ``bus``
        (None: "--", which removes the send; measured: its level cell then reads blank).

        A V-Pot turn browses "--", Output 1, Output 2, Bus 1, ... one tick per entry; a push
        commits it (Logic shows "Instantiate", then creates an "Aux N" strip if the bus has
        none). Nothing is pressed if the send already goes there."""
        import re
        want = None if bus is None else f"Bus {int(bus)}"
        self.send_param("dest")
        was = parse_dest(self.state.cells(1)[strip])
        if was == want:
            return {"dest": was, "was": was, "turns": 0, "verified": True}
        cand, turns = was or "--", 0
        for _ in range(limit):
            m = re.fullmatch(r"Bus (\d+)", cand)
            if bus is None:
                ticks = 0 if cand == "--" else -63
            else:
                ticks = int(bus) - int(m.group(1)) if m else 1
            if ticks == 0:
                break
            self.send(turn_vpot(strip, max(-63, min(63, ticks))))
            turns += 1
            self._settle(0.35)
            cand = self._browsed_dest(strip)
        if cand != (want or "--"):
            raise RuntimeError(f"Logic's send destination list did not reach {want or '--'} (it shows {cand!r}).")
        self.send(press(VPOT_PUSH + strip))
        deadline = self._time.monotonic() + 6.0
        self.pump(0.5)
        while self._time.monotonic() < deadline and any(
                w in self.state.lcd_rows()[0] for w in ("Instantiate", "Destination")):
            self.pump(0.2)
        self._settle(0.5)
        self.send_param("dest")
        now = parse_dest(self.state.cells(1)[strip])
        return {"dest": now, "was": was, "turns": turns, "verified": now == want}

    def set_send_level(self, strip: int, db: float, limit: int = 10) -> dict:
        """Turn the shown send slot's level on strip ``strip`` to ``db`` (closed loop on Logic's
        readout, then single ticks while they get closer). ``-inf`` turns it off (-oo)."""
        import math
        self.send_param("level")
        shown = self._cell_db(strip)
        if shown is None:
            raise RuntimeError(f"Strip {(self.offset or 0) + strip + 1} has no send in this slot "
                               f"(row 2 reads {self.state.cells(1)[strip]!r}); point it at a bus first (--bus).")
        was, turns = shown, 0

        def turn(ticks: int) -> float | None:
            nonlocal turns
            self.send(turn_vpot(strip, ticks))
            turns += 1
            self._settle(0.35)
            return self._cell_db(strip)

        for _ in range(limit):
            if db == -math.inf:
                if shown == -math.inf:
                    break
                ticks = -63
            else:
                d = send_ticks(db) - send_ticks(shown)
                if d == 0:
                    break
                ticks = max(-63, min(63, d))
            new = turn(ticks)
            if new is None:
                raise RuntimeError("Logic stopped showing the send level while it was turned.")
            if new == shown:
                break                     # at an end of the knob
            shown = new
        if db != -math.inf and shown != db:
            for step in (1, -1):          # Logic's curve is not exactly the model's
                for _ in range(4):
                    new = turn(step)
                    if new is None or new == shown:
                        break
                    if abs(new - db) < abs(shown - db):
                        shown = new
                        continue
                    shown = turn(-step) or shown
                    break
        tol = 0.0 if db == -math.inf else send_tolerance(db)
        ok = shown == db if db == -math.inf else abs(shown - db) <= tol
        return {"level": shown, "was": was, "target": db, "tolerance": tol, "turns": turns, "verified": ok}

    def read_inserts(self, slot: int = 1, strips: list[int] | None = None) -> dict[int, str | None]:
        """Insert ``slot`` of the strips in view (default: those with a name now): Logic's LCD
        abbreviation ("ChrVer") or None."""
        names = self.state.cells(0)
        strips = [i for i in range(LCD_CELLS) if names[i]] if strips is None else strips
        self.ensure_mode("P", slot)
        cells = self.state.cells(1)
        return {i: (cells[i] if cells[i] not in ("", "--") else None) for i in strips}

    def back_to_strips(self, slot: int, strip: int, name: str | None, tries: int = 2) -> None:
        """Leave a plug-in's parameter page (or the channel view) for insert ``slot`` across the
        strips (through pan mode, checked by the strip names) and check strip ``strip``'s name."""
        for _ in range(tries):
            self._multi = False
            self.ensure_mode("P", slot)
            if name is None or self.state.cells(0)[strip] == name:
                return
        raise RuntimeError(f"The surface did not return to the strips (row 1 "
                           f"{self.state.lcd_rows()[0]!r}).")

    def _is_browsed(self, strip: int, visible: str, want: str) -> bool:
        """``visible`` (read from the strip's cell on) is plug-in ``want``. A name that does not fit
        after the cell is moved left to end at the row's end (measured: "Low Pass Filter (s/s)" on
        the 6th strip read "ow Pass Filter" from the cell), so the missing head must be the
        characters just left of the cell."""
        v, w = visible.strip().lower(), want.strip().lower()
        if not v:
            return False
        if v == w:
            return True
        shift = len(w) - len(v)
        start = strip * LCD_CELL_WIDTH
        if shift <= 0 or shift > start or not w.endswith(v):
            return False
        return self.state.lcd_rows()[1][start - shift:start].lower() == w[:shift]

    def _browsed_plugin(self, strip: int) -> str:
        import re
        t = self._row2_from(strip).strip()
        m = re.match(r"(.+?)(?:\s*\([^)]*\)?|\s{2,}|$)", t)
        return m.group(1).strip() if m else t

    def insert_plugin(self, strip: int, name: str, slot: int = 1, limit: int = 600) -> dict:
        """Insert plug-in ``name`` (as Logic's insert list names it, e.g. "ChromaVerb") into
        empty insert ``slot`` of strip ``strip`` (0-based slot in view): V-Pot turns browse
        Logic's plug-in list (two ticks per entry), a push inserts it. No window opens. An
        occupied slot is refused: the harness never replaces a plug-in."""
        self.ensure_mode("P", slot)
        self.wait_names()
        strip_name = self.state.cells(0)[strip] or None
        cur = self.state.cells(1)[strip]
        if cur not in ("", "--"):
            raise RuntimeError(f"Insert {slot} on that strip already holds {cur!r}; the harness never "
                               "replaces a plug-in (pick an empty --slot).")
        want = name.strip().lower()
        seen: list[str] = []
        text, same = None, 0
        for _ in range(limit):
            self.send(turn_vpot(strip, 2))
            self._settle(0.1, quiet=0.05)
            now = self._browsed_plugin(strip)
            if self._is_browsed(strip, now, want):
                text = name.strip()
                break
            if seen and now == seen[-1]:
                same += 1
                if same >= 4:
                    break                 # the end of the list
                continue
            if now in seen:
                break                     # wrapped around
            same = 0
            seen.append(now)
        if text is None:
            self.ensure_pan_mode()        # leave the browser without a push: nothing changes
            raise LookupError(f"No plug-in {name!r} in Logic's insert list ({len(seen)} seen: "
                              f"{', '.join(seen[:12])}{', ...' if len(seen) > 12 else ''}).")
        self.send(press(VPOT_PUSH + strip))
        self._settle(1.0)
        # Logic now shows the new plug-in's parameter page (row 1 "Predly RooSiz ...") while the
        # digits still read "P1" (measured): one Plug-in press brings the strips back
        self.back_to_strips(slot, strip, strip_name)
        lcd = self.state.cells(1)[strip]
        return {"slot": slot, "plugin": text, "lcd": lcd, "verified": lcd not in ("", "--")}

    # Plug-in parameters (1.5, LOGIC.md §6 "Plug-in parameters", measured 2026-12-11 on 12.4).
    # A V-Pot push on an occupied insert in the multichannel view opens its parameter pages:
    # row 1 holds 8 abbreviated names, row 2 their values, the digits keep "P<slot>". Cursor
    # Left/Right page (each press writes "Page k/M" over row 1's last cells for ~1.5 s, also at
    # an end); the last page is aligned to the end, so it overlaps the one before. Logic opens
    # the page it showed last for that plug-in. A V-Pot turn changes one value and shows its
    # full name and value over that cell and the next ones for ~2 s.

    def _page_press(self, right: bool, limit: float = 1.5) -> tuple[int, int] | None:
        """Press Cursor Right/Left; return the "Page k/M" Logic shows for it (every plug-in shows
        one, "Page 1/1" too). The first press after opening can take longer than 0.35 s to
        answer (Shelf Life song: a 3-page Compressor read as 1 page), so wait up to ``limit``."""
        self.send(press(CURSOR_RIGHT if right else CURSOR_LEFT))
        self._settle(0.25, quiet=0.1)
        deadline = self._time.monotonic() + limit
        while parse_page(self.state.lcd_rows()[0]) is None and self._time.monotonic() < deadline:
            self.pump(0.05)
        return parse_page(self.state.lcd_rows()[0])

    def _wait_page_text(self) -> None:
        deadline = self._time.monotonic() + PAGE_TEXT_SECONDS
        while self._time.monotonic() < deadline and parse_page(self.state.lcd_rows()[0]):
            self.pump(0.1)

    def _strip_inserts(self, strip: int) -> list[str]:
        """Strip ``strip``'s (slot in view) 8 insert cells as the multichannel views show them."""
        out = []
        for k in range(1, 9):
            self.ensure_mode("P", k)
            out.append(self.state.cells(1)[strip] or "--")
        return out

    def _channel_view(self) -> list[str]:
        """Show the channel view ("PL": the focused channel's 8 inserts) and return row 2."""
        for _ in range(4):
            if self.state.assignment() == "PL":
                break
            self._press_and_wait(press(ASSIGN_PLUGIN))   # D19 (4): was a fixed 0.6 s
        self._settle(0.2)
        return [c or "--" for c in self.state.cells(1)]

    def open_plugin(self, strip: int, slot: int = 1, home: bool = True) -> dict:
        """Open the parameter pages of the plug-in on insert ``slot`` of strip ``strip`` (0-based
        slot in view) at page 1. Returns its LCD name, the strip's name and the page count.

        Measured 2026-12-11 (Shelf Life song): a V-Pot push in the insert view on an Aux strip
        sometimes opened the selected track's plug-in instead (its Channel EQ for the Aux's
        ChromaVerb). The parameter pages always belong to the channel the channel view ("PL")
        lists, so after the push the harness checks that view against the strip's 8 inserts and
        opens the slot from there (a push on PL cell k edits that channel's insert k+1). If the
        wrong channel is focused it selects the strip (Select button; for an Aux after selecting
        a track first) and checks again. Selecting changes Logic's selected track or strip."""
        self.ensure_mode("P", slot)
        names = self.state.cells(0)
        lcd = self.state.cells(1)[strip]
        if lcd in ("", "--"):
            raise LookupError(f"Insert {slot} on that strip is empty (add a plug-in first).")
        expected = self._strip_inserts(strip)
        tracks = [j for j, n in enumerate(names) if n and j != strip and n not in ("St Out", "Master")
                  and not n.startswith("Aux")]
        got: list[str] = []
        for how in ("push", "select", "track then select", "select"):
            if how == "push":
                self.ensure_mode("P", slot)
                self._press_and_wait(press(VPOT_PUSH + strip))   # D19 (4): was a fixed 1.0 s
            else:
                if how == "track then select" and not tracks:
                    continue
                self.ensure_pan_mode()
                if how == "track then select":
                    self.send(press(BUTTON["select"] + tracks[0]))
                    self._settle(0.4)
                self.send(press(BUTTON["select"] + strip))
                self._settle(0.4)
            got = self._channel_view()
            if got == expected:
                break
        else:
            self.back_to_strips(slot, strip, names[strip] or None)
            raise RuntimeError(f"Logic did not focus strip {names[strip]!r} (its inserts {expected}; "
                               f"the channel view shows {got}).")
        # at least 1.0 s: a page press 0.4 s after this push got no "Page k/M" (2026-12-12)
        self._press_and_wait(press(VPOT_PUSH + slot - 1), minimum=OPEN_PAGES_MINIMUM)
        if self.state.assignment() != f"P{slot}" or self.state.cells(0)[0] == "Ins1Pl":
            self.back_to_strips(slot, strip, names[strip] or None)
            raise RuntimeError(f"The surface did not open {lcd!r}'s parameters (digits "
                               f"{self.state.assignment()!r}, row 1 {self.state.lcd_rows()[0]!r}).")
        if not home:                     # D19 (5): one press shows where Logic reopened it
            p = self._page_press(False)
            return {"plugin": lcd, "strip_name": names[strip] or None,
                    "pages": p[1] if p else 1, "at": p[0] if p else 1}
        return {"plugin": lcd, "strip_name": names[strip] or None, "pages": self._home()}

    def _home(self) -> int:
        """Page 1 of the open plug-in (Logic opens the page shown last); returns the page count."""
        pages = 1
        for _ in range(64):
            p = self._page_press(False)
            if p is None:
                break                    # no page text (not seen on 12.4): treat as one page
            pages = p[1]
            if p[0] == 1:
                break
        return pages

    def _remember(self, plugin: str, pages: int, page: int, offset: int, cells: list) -> None:
        """Keep a page's parameter names for the plug-in (D19 (5) page map)."""
        if self.page_cache is None:
            return
        entry = self.page_cache.get(plugin)
        if not entry or entry.get("pages") != pages:
            entry = self.page_cache[plugin] = {"pages": pages, "cells": {}}
        entry["cells"][str(page)] = {"offset": offset, "names": [n for n, _ in cells]}

    def _walk_pages(self, pages: int):
        """From page 1: yield (page, offset of its first parameter, [(name, value)] * 8)."""
        prev, offset = None, 0
        for page in range(1, pages + 1):
            if page > 1:
                self._page_press(True)
            self._wait_page_text()
            cells = list(zip(self.state.cells(0), self.state.cells(1)))
            if page > 1:
                shift = 8
                if page == pages:        # the last page ends at the last parameter
                    shift = next((k for k in range(1, 8) if cells[:8 - k] == prev[k:]), 8)
                offset += shift
            yield page, offset, cells
            prev = cells

    def plugin_params(self, strip: int, slot: int = 1) -> dict:
        """Every parameter of the plug-in on insert ``slot``: index (1-based, Logic's order),
        page, LCD name and value. Unused parameters ("-") are left out."""
        info = self.open_plugin(strip, slot)
        params: dict[int, dict] = {}
        try:
            for page, offset, cells in self._walk_pages(info["pages"]):
                self._remember(info["plugin"], info["pages"], page, offset, cells)
                for k, (name, value) in enumerate(cells):
                    if name and name != "-" and offset + k + 1 not in params:
                        params[offset + k + 1] = {"index": offset + k + 1, "page": page,
                                                  "name": name, "value": value}
        finally:
            self.back_to_strips(slot, strip, info["strip_name"])
        return {"slot": slot, "plugin": info["plugin"], "pages": info["pages"],
                "params": [params[i] for i in sorted(params)]}

    def _touched_param(self, cell: int) -> tuple[str, str]:
        """Name and value at ``cell`` right after a turn: the full name over this cell and the
        next ones, the value under it (wider than a cell: "24 dB/Oct"). A text that does not fit
        between the cell and column 55 is right-aligned to end there instead (measured: "High
        Shelf Gain" on cell 6 starts in cell 5, "-9.9 dB" on cell 7 starts in cell 6). A text
        ends where a later cell still shows its own name or value (measured: "Low Cut Slope"
        is followed by "Pea1Ga" after a single space)."""
        import re
        s, end = cell * LCD_CELL_WIDTH, LCD_ROW - 1
        r1, r2 = self.state.lcd_rows()
        page = getattr(self, "_page_cells", None) or []

        def cut(row: str, start: int, col: int) -> str:
            """``row`` from ``start``: up to two spaces or a later cell still showing its own text."""
            stop = len(row)
            for k in range(cell + 1, LCD_CELLS):
                own = page[k][col] if k < len(page) else ""
                at = k * LCD_CELL_WIDTH
                if own and at > start and row[at - 1] == " " and row[at:at + LCD_CELL_WIDTH].strip() == own:
                    stop = at
                    break
            t = row[start:stop].strip()
            return re.split(r"\s{2,}", t)[0] if t else ""

        def at_start(row: str) -> bool:
            return bool(row[s:s + 1].strip()) and (s == 0 or row[s - 1] == " ")

        if at_start(r1):
            name = cut(r1, s, 0)
        else:
            i = s                        # back to the gap of two spaces before the name
            while i > 1 and not (r1[i - 1] == " " and r1[i - 2] == " "):
                i -= 1
            name = " ".join(r1[i:end].split())
        value = cut(r2, s, 1)
        if r2[end - 1] != " ":           # a value right-aligned to column 55 that starts left of
            j = end                      # the cell ("36 dB/Oct" on cell 7) is the touched one
            while j > 1 and not (r2[j - 1] == " " and r2[j - 2] == " "):
                j -= 1
            if j < s:
                value = r2[j:end].strip()
        return name, value

    def _turn_param(self, cell: int, ticks: int) -> str:
        self.send(turn_vpot(cell, ticks))
        self._settle(0.12, quiet=0.06)
        return self._touched_param(cell)[1]

    def set_plugin_param(self, strip: int, slot: int, param: str | int, value: str) -> dict:
        """Set parameter ``param`` (its LCD name as `fx params` lists it, e.g. "Pea1Ga", or its
        index) of the plug-in on insert ``slot`` to ``value``: a number (in the unit Logic shows)
        is reached by closed-loop V-Pot turns and lands on the nearest step; text ("Off",
        "24 dB/Oct") is browsed to. Read back from the LCD."""
        r = self.set_plugin_params(strip, slot, [(param, value)])
        one = r["set"][0]
        if "error" in one:
            raise LookupError(one["error"])
        return {"slot": slot, "plugin": r["plugin"], **one}

    def set_plugin_params(self, strip: int, slot: int, pairs: list[tuple[str | int, str]]) -> dict:
        """Set several parameters of the plug-in on insert ``slot`` in one opening (D19): every
        name is found first (an unknown one fails before anything turns), then each is set on
        its page, as `set_plugin_param` does, and read back. A value that cannot be set (no such
        text value) is reported in its entry with ``error`` and the rest still go ahead. They are
        set page by page (the highest first), so pairs that depend on each other's order belong in
        separate calls.

        With ``page_cache`` holding the plug-in's pages (D19 (5)), the harness goes straight from
        the page Logic reopens to each needed page; the names Logic shows there are checked
        against the cache before any turn, and a miss falls back to homing and walking."""
        if not pairs:
            raise ValueError("Give at least one parameter and value.")
        self.ensure_mode("P", slot)
        entry = (self.page_cache or {}).get(self.state.cells(1)[strip])
        info = self.open_plugin(strip, slot, home=entry is None)
        try:
            if entry is not None:
                try:
                    return self._set_from_cache(info, entry, pairs, slot)
                except _CacheMiss:
                    self.page_cache.pop(info["plugin"], None)
                    info["pages"], info["at"] = self._home(), 1
            return self._set_walking(info, pairs, slot)
        finally:
            # leave the parameter pages also on an error: left with Pan, the next Plug-in press
            # can return to them (Shelf Life song: a value was then read as an insert name)
            self.back_to_strips(slot, strip, info["strip_name"])

    @staticmethod
    def _match(page: int, offset: int, cells: list, want, by_index: bool):
        for k, (name, cur) in enumerate(cells):
            if (offset + k + 1 == want) if by_index else (name and _same_text(name, want)):
                return page, offset + k + 1, k, name, cur
        return None

    @staticmethod
    def _wanted(param):
        by_index = isinstance(param, int) or str(param).strip().isdigit()
        return (int(param) if by_index else str(param).strip()), by_index

    def _set_from_cache(self, info: dict, entry: dict, pairs, slot: int) -> dict:
        if entry.get("pages") != info["pages"]:
            raise _CacheMiss()
        pages = {int(pg): (c["offset"], [(n, "") for n in c["names"]])
                 for pg, c in entry["cells"].items()}
        wanted = []
        for param, value in pairs:
            want, by_index = self._wanted(param)
            hit = next((h for h in (self._match(pg, off, cells, want, by_index)
                                    for pg, (off, cells) in sorted(pages.items())) if h), None)
            if hit is None:
                raise _CacheMiss()       # not on a cached page: walk (nothing turned yet)
            wanted.append((hit, value))
        try:
            return self._set_wanted(info, wanted, pages, info["at"], slot)
        except _PageMismatch:
            raise _CacheMiss() from None

    def _set_walking(self, info: dict, pairs, slot: int) -> dict:
        pages: dict[int, tuple[int, list]] = {}      # page -> (offset, cells as first seen)
        seen: list[str] = []
        at = info.get("at", 1)
        wanted = []
        walk = self._walk_pages(info["pages"])
        for param, value in pairs:
            want, by_index = self._wanted(param)
            hit = next((h for h in (self._match(pg, off, cells, want, by_index)
                                    for pg, (off, cells) in sorted(pages.items())) if h), None)
            while hit is None:
                nxt = next(walk, None)
                if nxt is None:
                    break
                page, offset, cells = nxt
                at = page
                pages[page] = (offset, cells)
                self._remember(info["plugin"], info["pages"], page, offset, cells)
                seen += [n for n, _ in cells if n and n != "-"]
                hit = self._match(page, offset, cells, want, by_index)
            if hit is None:
                raise LookupError(f"No parameter {param!r} on {info['plugin']!r} ({len(set(seen))} "
                                  f"seen: {', '.join(dict.fromkeys(seen))}).")
            wanted.append((hit, value))
        return self._set_wanted(info, wanted, pages, at, slot)

    def _set_wanted(self, info: dict, wanted: list, pages: dict, at: int, slot: int) -> dict:
        """Page by page from ``at``, highest needed page first, so each page is shown once; the
        results keep the order given."""
        results: list[dict] = [{}] * len(wanted)
        for n in sorted(range(len(wanted)), key=lambda n: -wanted[n][0][0]):
            (page, index, cell, name, was), value = wanted[n]
            at = self._goto_page(at, page, info["pages"], pages[page][1])
            cells = list(zip(self.state.cells(0), self.state.cells(1)))
            was = cells[cell][1] or was      # an earlier move in this call may have changed it
            self._page_cells = cells         # neighbours keep their own text while one is touched
            try:
                target = parse_number(str(value))
                if target is not None and parse_number(was) is not None:
                    r = self._seek_number(cell, was, target)
                else:
                    r = self._seek_text(cell, name, was, str(value).strip())
                full = self._touched_param(cell)[0] if r["turns"] else name
                results[n] = {"param": name, "full_name": full, "index": index, "page": page,
                              "was": was, "target": value, **r}
            except LookupError as exc:
                results[n] = {"param": name, "index": index, "page": page, "was": was,
                              "target": value, "verified": False, "error": str(exc)}
                self._wait_page_text()
        return {"slot": slot, "plugin": info["plugin"], "set": results,
                "verified": all(x["verified"] for x in results)}

    def _goto_page(self, at: int, page: int, total: int, cells: list) -> int:
        """From page ``at`` to ``page`` with Cursor Left/Right; checks Logic shows "Page page/total"
        and, once the page text clears, the parameter names first seen there."""
        while at != page:
            p = self._page_press(page > at)
            if p is None or p[1] != total:
                raise RuntimeError(f"Paging the plug-in showed {self.state.lcd_rows()[0]!r}, not a page of {total}.")
            at = p[0]
        self._wait_page_text()
        # a turn shows the full name and value over the cells for ~2 s (LOGIC.md §6): wait for
        # the page's own names (and so the values under them) to come back
        names = [c[0] for c in cells]
        deadline = self._time.monotonic() + PAGE_TEXT_SECONDS
        while self.state.cells(0) != names and self._time.monotonic() < deadline:
            self.pump(0.1)
        if self.state.cells(0) != names:
            raise _PageMismatch(f"Page {page} shows {self.state.cells(0)}, not the {names} first seen there.")
        return at

    def _seek_number(self, cell: int, was: str, target: float) -> dict:
        """Proportional turns with the rate (units per tick) learned from the last turn, growing
        at most 4x a turn (values such as frequency are logarithmic), then single ticks while
        they get closer."""
        cur, turns, rate, push, last = parse_number(was), 0, None, 1, 1
        shown = was
        while turns < 60 and cur != target:
            diff = target - cur
            if rate:
                ticks = round(diff / rate)
                if abs(ticks) <= 1:
                    break                # close: single ticks from here
                ticks = max(-63, min(63, max(-4 * last, min(4 * last, ticks))))
            else:
                ticks = push if diff > 0 else -push
            new_text = self._turn_param(cell, ticks)
            turns += 1
            new = parse_number(new_text)
            if new is None:
                break
            if new == cur:               # no step yet: the knob needs more ticks, or an end
                rate, push = None, push * 2
                if push > 16:
                    break
                continue
            rate = (new - cur) / ticks if (new - cur) * ticks > 0 else None
            cur, shown, push, last = new, new_text, 1, abs(ticks)
        step = None
        for _ in range(32):              # single ticks while they get closer
            if cur == target:
                break
            d = 1 if target > cur else -1
            new_text = self._turn_param(cell, d)
            turns += 1
            new = parse_number(new_text)
            if new is not None and abs(target - new) < abs(target - cur):
                step, cur, shown = abs(new - cur), new, new_text
                continue
            if new is not None and new != cur:
                step = abs(new - cur)
                shown = self._turn_param(cell, -d)     # one tick too far: back
                turns += 1
                cur = parse_number(shown)
            break
        tol = 0.0 if cur == target else (step or 0.0)
        ok = cur is not None and abs(cur - target) <= tol + 1e-9
        return {"value": shown, "number": cur, "tolerance": round(tol, 4), "turns": turns,
                "verified": ok}

    def _settled_value(self, cell: int, name: str, limit: float = 4.0) -> str:
        """The cell's own (abbreviated) value once the turn's full name has gone (~2 s)."""
        deadline = self._time.monotonic() + limit
        while self._time.monotonic() < deadline and self.state.cells(0)[cell] != name:
            self.pump(0.1)
        return self.state.cells(1)[cell]

    def _seek_text(self, cell: int, name: str, was: str, target: str) -> dict:
        """Browse single ticks up, then down, until the value reads ``target``. If it never does,
        put the old value back (step up from the low end until the cell reads ``was`` again)
        and fail."""
        if _same_text(was, target):
            return {"value": was, "turns": 0, "verified": True}
        turns, seen = 0, [was]
        for d in (1, -1):
            last, same = None, 0
            for _ in range(256):
                now = self._turn_param(cell, d)
                turns += 1
                if _same_text(now, target):
                    return {"value": now, "turns": turns, "verified": True}
                if now == last:
                    same += 1
                    if same >= 3:
                        break            # an end of the range
                    continue
                last, same = now, 0
                if now not in seen:
                    seen.append(now)
        for _ in range(len(seen) + 2):   # now at the low end
            if self._settled_value(cell, name) == was:
                break
            self._turn_param(cell, 1)
        raise LookupError(f"No value {target!r} for this parameter ({len(seen)} seen: "
                          f"{', '.join(seen[:24])}{', ...' if len(seen) > 24 else ''}).")

    def close(self, extra_gap: float = 0.0) -> None:
        """Close the port; ``extra_gap`` s more before the next connection (unconfirmed state)."""
        try:
            self.port.close()
        finally:
            if self._owns_port:
                _note_close(extra_gap)
                _release_owner(self)
            before = getattr(self, "_windows_before", None)
            if before is not None:
                # the surface can open a plug-in window and leave it (Missing Eight: `mix
                # status`); one left open blocks a close or a bounce. Ones open before stay.
                self._windows_before = None
                try:
                    from cli_anything.logic_pro.utils import macos_bridge as mb
                    mb.close_plugin_windows(keep=before)
                except Exception:  # noqa: BLE001 - the bounce and close checks still catch one
                    pass


# Logic ignores a port with the surface's name that appears within a fraction of a second of
# the previous one closing (measured: back-to-back CLI calls 0.3 s apart got no traffic for
# 60 s; gaps of 1 s and 2 s always worked). The close time is shared between processes.
PORT_GAP = 2.0
LEAVE_RECOVERY = 5.0     # more pumping when the teardown's names did not come back (X1 C8)
LEAVE_EXTRA_GAP = 5.0    # and then this much longer before the next connection
OWNER_WAIT = 120.0       # one surface owner across processes (X1 C9); a second waits this long
RETRY_SILENT = 10.0
HOME_PRESSES = 64        # bank-left presses that home any view (measured: 64 = 512 strips)
STEP_WAIT = 0.3          # Logic answers a move in ~25 ms; silence after this means no move
MAX_STRIPS = 1024


def _close_marker():
    from cli_anything.logic_pro.core.session import harness_home
    return harness_home() / "mcu-last-close"


def _note_close(extra_gap: float = 0.0) -> None:
    """Record the close time (pushed ``extra_gap`` s later when the close was unclean)."""
    import time as _time
    try:
        path = _close_marker()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(_time.time() + extra_gap))
    except OSError:
        pass


def _wait_after_last_close() -> None:
    import time as _time
    try:
        last = float(_close_marker().read_text())
    except (OSError, ValueError):
        return
    wait = PORT_GAP - (_time.time() - last)
    if 0 < wait <= PORT_GAP + LEAVE_EXTRA_GAP:
        _time.sleep(wait)


class SurfaceBusyError(RuntimeError):
    """Another harness process holds the Mackie Control port."""


def _take_owner(bridge_) -> None:
    """Hold ``mcu.lock`` (flock) for the life of the port, so one process at a time opens it
    and the close-gap check cannot race (X1 C9)."""
    import fcntl
    import time as _time
    path = _close_marker().with_name("mcu.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a")
    deadline = _time.monotonic() + OWNER_WAIT
    while True:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            bridge_._owner = f
            return
        except BlockingIOError:
            if _time.monotonic() >= deadline:
                f.close()
                raise SurfaceBusyError(
                    f"Another harness command is using the Mackie Control surface (waited "
                    f"{OWNER_WAIT:g} s); retry when it has finished.") from None
            _time.sleep(0.1)


def _release_owner(bridge_) -> None:
    f = getattr(bridge_, "_owner", None)
    if f is not None:
        bridge_._owner = None
        f.close()                        # closing the file releases the flock


# ── one-shot operations (CLI) ───────────────────────────────────────────

SETUP_WINDOW = "Control Surface Setup"


def _open(timeout: float) -> tuple["McuBridge", dict]:
    bridge_ = McuBridge()
    try:
        from cli_anything.logic_pro.utils import macos_bridge as mb
        bridge_._windows_before = set(mb.plugin_windows())
    except Exception:  # noqa: BLE001 - unknown: close() then leaves every window alone
        bridge_._windows_before = None
    seconds = bridge_.connect(timeout)
    info = {"port": bridge_.port.name, "connect_seconds": seconds}
    # the first time, Logic installs the surface and opens its setup window: close it
    try:
        from cli_anything.logic_pro.utils import macos_bridge as mb
        if SETUP_WINDOW in mb.run_applescript(
                f'tell application "System Events" to tell {mb.LOGIC_PROCESS} to get name of windows'):
            mb._close_window(SETUP_WINDOW)
            info["closed_setup_window"] = True
    except Exception:  # noqa: BLE001 - cosmetic only; the surface works either way
        pass
    return bridge_, info


def surface_status(timeout: float = 45.0, levels: bool = True, sends: bool = False,
                   inserts: bool = False) -> dict:
    """Every strip's name (as Logic abbreviates it for the LCD), fader level and mute/solo/rec,
    numbered 1..total (tracks, then St Out and Master), read from what Logic sends to the
    Mackie Control. No Accessibility."""
    b, info = _open(timeout)
    try:
        return {**info, "strips": b.scan(levels, sends=sends, inserts=inserts)}
    finally:
        b.close()


@contextlib.contextmanager
def surface_session(timeout: float = 45.0):
    """One connection for several moves (D19): yields ``(bridge, info)`` and closes the port
    afterwards. Each connection costs the port gap, Logic's initial dump and a re-home."""
    b, info = _open(timeout)
    try:
        yield b, info
    finally:
        b.close()


def set_fader(b: "McuBridge", strip: int, db: float) -> dict:
    """Set global strip ``strip``'s (1-based) fader to ``db`` over an open bridge and read it
    back from Logic."""
    i = b.goto(strip, rehome=False)
    name = b._names[i]

    def attempt() -> dict:
        r = b.set_db(i, db)
        r["readback_db"] = b.read_db(i, settle=0.3, poll=True)
        r["verified"] = r["readback_db"] is not None and abs(r["readback_db"] - db) <= 0.05
        return r

    result = attempt()
    result["retried"] = False
    if not result["verified"]:
        # Rise Line (2026-12-12): one fader ended on -8.1 for -8.0 once in a build (late level
        # text from a busy Logic, never reproduced). Search again from what Logic shows now,
        # with the curve learned in this session forgotten; the readback still decides.
        b._curve.clear()
        result = {**attempt(), "retried": True}
    result["strip"] = strip
    result["name"] = name
    return result


def surface_fader(strip: int, db: float, timeout: float = 45.0) -> dict:
    """Set strip ``strip``'s (1-based, global) fader to ``db`` and read it back from Logic."""
    with surface_session(timeout) as (b, info):
        return {**info, **set_fader(b, strip, db)}


def surface_button(strip: int, kind: str, on: bool, timeout: float = 45.0) -> dict:
    """Set strip ``strip``'s mute/solo/rec to ``on``, judged by the LED Logic sends back."""
    if kind not in ("mute", "solo", "rec"):
        raise ValueError("kind must be mute, solo or rec")
    b, info = _open(timeout)
    try:
        i = b.goto(strip)
        after, before = b.set_button(i, kind, on)
        return {**info, "strip": strip, "name": b.state.cells(0)[i], kind: after, "was": before,
                "verified": after == on}
    finally:
        b.close()


def surface_pan(strip: int, value: int, timeout: float = 45.0) -> dict:
    """Set strip ``strip``'s (1-based, global) pan to ``value`` (-64..63) and read it back."""
    b, info = _open(timeout)
    try:
        i = b.goto(strip)
        result = b.set_pan(i, value)
        result.update(strip=strip, name=b.state.cells(0)[i], verified=result["pan"] == value)
        return {**info, **result}
    finally:
        b.close()
