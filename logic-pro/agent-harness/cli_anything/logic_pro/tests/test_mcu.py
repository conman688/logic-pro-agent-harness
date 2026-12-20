"""D0: the Mackie Control bridge, against a fake Logic (no MIDI, no Logic)."""

from __future__ import annotations

import math
from unittest import mock

import pytest

from cli_anything.logic_pro.core import mcu
from cli_anything.logic_pro.utils import coremidi

HDR = bytes([0xF0, 0x00, 0x00, 0x66, 0x14])


def lcd(pos: int, text: str) -> bytes:
    return HDR + bytes([0x12, pos]) + text.encode("latin-1") + b"\xF7"


class TestProtocol:
    def test_split_messages_sysex_channel_and_running_status(self):
        data = HDR + b"\x20\x00\x07\xF7" + bytes([0xB0, 0x49, 0x20, 0x48, 0x20, 0xE1, 0x1B, 0x61])
        msgs = mcu.split_messages(data)
        assert msgs == [HDR + b"\x20\x00\x07\xF7", bytes([0xB0, 0x49, 0x20]),
                        bytes([0xB0, 0x48, 0x20]), bytes([0xE1, 0x1B, 0x61])]

    def test_handshake_replies_as_measured_on_12_4(self):
        q = mcu.handshake_replies(HDR + b"\x00\xF7")[0]
        assert q.startswith(HDR + b"\x01") and len(q) == 5 + 1 + 7 + 4 + 1 and q.endswith(b"\xF7")
        assert mcu.handshake_replies(HDR + b"\x13\x00\xF7") == [HDR + b"\x14V1.02\xF7"]
        assert mcu.handshake_replies(bytes([0xF0, 0, 0, 0x66, 0x10, 0x00, 0xF7])) == []  # Logic Control
        assert mcu.handshake_replies(bytes([0x90, 0x10, 0x7F])) == []

    def test_state_lcd_faders_leds(self):
        st = mcu.McuState()
        st.feed(lcd(0, "StdGrn SimFou St Out Master"))
        st.feed(lcd(56, "0      -10.9 dB"))
        st.feed(bytes([0xE1, 12443 & 0x7F, 12443 >> 7]))
        st.feed(bytes([0x90, 0x10, 0x7F]))
        assert st.connected and st.cells(0)[:4] == ["StdGrn", "SimFou", "St Out", "Master"]
        assert st.faders[1] == 12443 and st.led(0x10) and not st.led(0x11)
        assert st.level(1) == -10.9          # overflows its 7-character cell
        assert st.level(0) is None           # "0" is a pan value, not a level
        st.feed(lcd(56, "0      0      0      0      0      0           -10.9 dB "))
        assert st.level(7) == -10.9          # last cell: right-aligned into cell 6 (measured)
        st.feed(lcd(56, "0      0      0      0      0      0            -5.8 dB "))
        assert st.level(7) == -5.8

    @pytest.mark.parametrize("text,value", [("-6.0 dB", -6.0), ("+6.0 dB", 6.0), ("-oo dB", -math.inf),
                                            ("0.0dB", 0.0), ("Volume", None), ("0", None)])
    def test_parse_db(self, text, value):
        assert mcu.parse_db(text) == value

    def test_move_fader_touches_around_the_move(self):
        assert mcu.move_fader(1, 9916) == [bytes([0x90, 0x69, 0x7F]), bytes([0xE1, 9916 & 0x7F, 9916 >> 7]),
                                           bytes([0x90, 0x69, 0x00])]
        with pytest.raises(ValueError):
            mcu.move_fader(9, 0)

    def test_packet_list_round_trip(self):
        pl = coremidi._packet_list(b"\x90\x10\x7F")
        assert coremidi.parse_packet_list(bytes(pl)) == [b"\x90\x10\x7F"]
        two = ((2).to_bytes(4, "little") + bytes(8) + (3).to_bytes(2, "little") + b"\x90\x10\x7F"
               + bytes(3) + bytes(8) + (2).to_bytes(2, "little") + b"\xD0\x10")   # 4-byte aligned
        assert coremidi.parse_packet_list(two) == [b"\x90\x10\x7F", b"\xD0\x10"]


# a few names from Logic 12.4's insert browser, in its order (LOGIC.md §6 "Plug-ins")
PLUGINS = ["Parametric EQ", "Low Pass Filter", "High Pass Filter", "SilverVerb", "Compressor",
           "Linear Phase EQ",
           "Channel EQ", "Limiter", "ChromaVerb", "Space Designer"]
SEND_LABELS = "Dest   Level  Pos    Mute   CStrip CStr2  Ds/LvM Ds/LvC "


def _gain(v):
    return ("0.0 dB", "0.0 dB") if abs(v) < 1e-9 else (f"{v:+.1f}dB", f"{v:+.1f} dB")


def _fake_params(plugin: str) -> list[dict]:
    """Parameters as the surface shows them (LOGIC.md §6 "Plug-in parameters"): LCD name, full
    name, short (cell) and long (touched) value per step, and the starting step. Channel EQ has
    42 (6 pages, the last overlapping the 5th by 6); any other plug-in 10 (2 pages)."""
    def p(name, full, values, start=0):
        short, long_ = zip(*values) if isinstance(values[0], tuple) else (values, values)
        return {"name": name, "full": full, "short": list(short), "long": list(long_), "v": start}
    gains = [_gain(-24 + 0.5 * i) for i in range(97)]                  # -24 .. +24 dB, 0.5 dB a tick
    freqs = [(f"{f:.0f}Hz" if f < 10000 else f"{f:.0f}", f"{f:.0f} Hz")
             for f in (20 * 1.08 ** i for i in range(91))]               # 20 Hz .. ~22 kHz
    qs = [f"{0.1 * 1.1 ** i:.2f}" for i in range(49)]
    slopes = [(str(n), f"{n} dB/Oct") for n in (6, 12, 18, 24, 36, 48)]
    onoff = ["Off", "On"]
    if plugin != "Channel EQ":
        return [p(f"Prm{i}", f"Parameter {i}", [(f"{v} %", f"{v} %") for v in range(101)], 50)
                for i in range(1, 11)]
    bands = ["LoCut", "LoSh", "Pea1", "Pea2", "Pea3", "Pea4", "HiSh", "HiCut"]
    full = ["Low Cut", "Low Shelf", "Peak 1", "Peak 2", "Peak 3", "Peak 4", "High Shelf", "High Cut"]
    out = [p("LoCutS", "Low Cut Slope", slopes, 2)]
    out += [p(f"{b}Ga"[:6], f"{f} Gain", gains, 48) for b, f in zip(bands[1:7], full[1:7])]
    out += [p("HiCutS", "High Cut Slope", slopes, 3)]
    out += [p(f"{b}F"[:6], f"{f} Frequency", freqs, 10 + 9 * i) for i, (b, f) in enumerate(zip(bands, full))]
    out += [p(f"{b}Q"[:6], f"{f} Q-Factor", qs, 20) for b, f in zip(bands, full)]
    out += [p(f"{b}On"[:6], f"{f} On/Off", onoff, 1) for b, f in zip(bands, full)]
    out += [p(n, n, ["Peak", "RMS"]) for n in ("AnOn/O", "AnlrMd", "AnlzrD", "AnlPos", "AnlRes", "AnlTop")]
    out += [p("-", "-", ["", ""]), p("-", "-", ["", ""])]
    out += [p("Ga-QCo", "Gain-Q Couple", onoff, 1), p("MasGai", "Master Gain", gains, 48)]
    return out


def _abbrev(name: str) -> str:   # a stand-in for Logic's 6-character LCD names ("ChrVer")
    import re
    parts = re.findall(r"[A-Z][a-z]*|[a-z]+|\d+", name)
    return "".join(p[:3] for p in parts[:2])[:7]


class FakeLogic:
    """Answers like Logic 12.4: handshake, then the 8 strips in view; prints a touched fader's level.

    Banks as measured 2026-12-10: bank buttons move the view 8 strips, channel buttons 1; the
    offset is clamped to 0..(total - 8) and survives a reconnect; only changed strips are sent.

    Sends and inserts as measured for 1.4 (LOGIC.md §6 "Sends", "Plug-ins"): Send (0x29) and
    Plug-in (0x2B) toggle between the multichannel view (digits "S1".."S8" / "P1".."P8") and
    the channel view ("SE" / "PL"); Cursor Up/Down pick the slot; holding Send shows the
    parameter labels and a V-Pot push picks Dest or Level; a V-Pot turn on Dest browses
    "--", Output 1, Output 2, Bus 1, ... (one tick each) and a push commits it, creating an
    "Aux N" strip (before St Out) for a bus that has none; Level turns move 0..128 ticks;
    a turn on an empty insert browses plug-ins (two ticks each) and a push inserts it and
    leaves the channel view ("PL")."""

    def __init__(self, names=("Piano", "Bass"), offset=0, mode="PN", ticks_per_unit=1,
                 last_send_view="S", curve=128.3):
        self.name = "fake"
        self.inbox: list[tuple[float, bytes]] = [(0.0, HDR + b"\x00\xF7")]
        self.names = list(names)
        self.faders = {i: mcu.ZERO_DB for i in range(len(self.names))}   # global strip (0-based)
        self.mute = {i: False for i in range(len(self.names))}
        self.solo = {i: False for i in range(len(self.names))}
        self.pan = {i: 0 for i in range(len(self.names))}
        self.mode = mode                   # "PN" pan, "S"/"SE"/"S_" sends, "P"/"PL" plug-ins
        self.ticks_per_unit = ticks_per_unit
        self.offset = offset
        self.touched: set[int] = set()                                     # surface slots
        self.lingering: dict[int, float] = {}       # released slot -> when its level text goes
        self.presses = 0
        self.last_send_view, self.last_plug_view = last_send_view, "P"
        self.send_slot = self.plug_slot = 1
        self.param = "dest"
        self.sends: dict[tuple[int, int], list[int]] = {}    # (strip, slot) -> [dest index, level ticks]
        self.inserts: dict[tuple[int, int], str] = {}         # (strip, slot) -> plug-in name
        self.aux_buses: dict[int, str] = {}
        self.hidden_buses: set[int] = set()                   # a DMD kit's own Auxes (not strips)
        self.browse = None                                    # (view slot, "dest"/"plug", value)
        self.held = None                                      # mode before Send was held
        self.curve = curve                                    # Logic's is ~128 (not exactly)
        self.pushes = self.commits = 0
        self.clock = None                                     # the bridge's FakeClock (set by _bridge)
        self._transient_until = None
        self._blank_until = None
        self.params: dict[tuple[int, int], list[dict]] = {}   # (strip, slot) -> parameters
        self.page_mem: dict[tuple[int, int], int] = {}        # Logic reopens the last page shown
        self.edit = None                                      # (strip, slot) on its parameter pages
        self.overlay = None                                   # ("page", until) / ("turn", cell, until)
        self.start_off: dict[tuple[int, int], int] = {}       # an off-grid first view (measured: 12)
        self.resume_edit = None                               # Plug-in from pan lands on these pages
        self.focus = None                                     # the channel "PL" shows (Select sets it)
        self.track_focus = None                               # the last selected track
        self.aux_push_bug = False                             # a push on an Aux edits the focus's plug-in
        self._select_until = None
        self.late_levels = 0                                  # fader moves whose level Logic prints late

    @staticmethod
    def db(value: int) -> float:  # a monotonic stand-in for Logic's curve
        return -math.inf if value == 0 else round(40 * math.log10(value / mcu.ZERO_DB), 1)

    def send_db(self, k: int) -> float:
        return -math.inf if k <= 0 else round(6 + 40 * math.log10(k / self.curve), 1)

    @staticmethod
    def dest_name(i: int) -> str:
        return "--" if i <= 0 else f"Output {i}" if i <= 2 else f"Bus {i - 2}"

    def _strip(self, slot):
        g = self.offset + slot
        return g if g < len(self.names) else None

    def _view(self):
        out = []
        for slot in range(8):
            g = self._strip(slot)
            out.append(None if g is None else (self.names[g], self.faders[g], self.mute[g]))
        return out

    def _send_slots(self, old, new):
        for slot, (a, b) in enumerate(zip(old, new)):
            name, fader, mute = b if b else ("", 0, False)
            oname, ofader, omute = a if a else (None, None, None)
            if name != oname:
                self.inbox.append((0.0, lcd(slot * 7, name.ljust(7)[:7])))
            if fader != ofader:
                self.inbox.append((0.0, bytes([0xE0 | slot, fader & 0x7F, fader >> 7])))
            if mute != omute:
                self.inbox.append((0.0, bytes([0x90, 0x10 + slot, 0x7F if mute else 0])))

    def _cell2(self, g):
        if g is None:
            return ""
        if self.mode == "PN":
            return str(self.pan[g])
        if self.mode == "S":
            s = self.sends.get((g, self.send_slot))
            if self.param == "dest":
                return self.dest_name(s[0]) if s else "--"
            if not s:
                return ""
            db = self.send_db(s[1])
            text = "-oodB" if db == -math.inf else f"{db:+.1f}dB"
            return text if len(text) <= 6 else text[:-2]      # "-78.4": no room for the unit
        if self.mode == "P":
            p = self.inserts.get((g, self.plug_slot))
            return _abbrev(p) if p else "--"
        return ""

    def _browse_text(self):
        slot, kind, v = self.browse
        if kind == "dest":
            return self.dest_name(v)
        i = (v + 1) // 2
        return "--" if i <= 0 else f"{PLUGINS[min(i, len(PLUGINS)) - 1]} (s/s)"

    def _level_row(self):
        if self.mode == "S_":
            return SEND_LABELS
        if self.mode == "PE":
            return self._pe_rows()[1]
        if self.mode == "PL":
            ins = [self.inserts.get((self.focus, k)) if self.focus is not None else None for k in range(1, 9)]
            return "".join((_abbrev(p) if p else "--").ljust(7) for p in ins)
        row = list("".join(self._cell2(g).ljust(7)[:7] for g in (self._strip(s) for s in range(8))))
        if self.browse:
            slot = self.browse[0]
            text = self._browse_text()
            start = slot * 7
            if self.browse[1] == "plug":   # a name that does not fit is moved left to end at 55 (measured)
                start = min(start, 55 - len(text))
            row[start:start + len(text)] = list(text)
            row = row[:56]
        for s in sorted(self.touched | set(self.lingering)):
            text = f"{self.db(self.faders[self._strip(s)]):+.1f} dB".replace("+-", "-")
            start = 55 - len(text) if s == 7 else s * 7   # the last cell is right-aligned (12.4)
            row[start:start + len(text)] = list(text)
        return "".join(row)

    def _row1(self):
        if self.mode == "PE":
            return self._pe_rows()[0]
        if self.mode == "PL":
            return "".join(f"Ins{k}Pl " for k in range(1, 9))
        if self.mode == "SE":
            return "-      " * 8
        if self.mode == "S_":
            return " " * 56
        row = list("".join(((self.names[g] if g is not None else "").ljust(7)[:7])
                           for g in (self._strip(s) for s in range(8))))
        if self.browse:
            slot, kind, _ = self.browse
            text = f"Send {self.send_slot} Destination" if kind == "dest" else f"Insert {self.plug_slot} Plug-in"
            row[slot * 7:slot * 7 + len(text)] = list(text)
        return "".join(row)[:56]

    def _edit_params(self):
        g, slot = self.edit
        if (g, slot) not in self.params:
            self.params[(g, slot)] = _fake_params(self.inserts[(g, slot)])
        return self.params[(g, slot)]

    def _pages(self):
        return max(1, -(-len(self._edit_params()) // 8))

    def _page_offset(self, page):
        n = len(self._edit_params())
        return min(8 * (page - 1), max(0, n - 8))      # the last page ends at the last parameter

    def _cur_off(self):
        if self.edit in self.start_off:
            return self.start_off[self.edit]
        return self._page_offset(self.page_mem.get(self.edit, 1))

    def _pe_rows(self):
        params, page = self._edit_params(), self.page_mem.get(self.edit, 1)
        off = self._cur_off()
        shown = params[off:off + 8]
        r1 = list("".join(q["name"].ljust(7)[:7] for q in shown).ljust(56))
        r2 = list("".join(q["short"][q["v"]].ljust(7)[:7] for q in shown).ljust(56))
        o = self.overlay
        if o and o[0] == "turn" and o[1] < len(shown):
            # the full name and value from the cell on; one that does not fit before column 55
            # is right-aligned to end there, and the cells it covers are blanked (measured)
            q, start = shown[o[1]], o[1] * 7
            name, value = q["full"], q["long"][q["v"]]
            span = max(7, -(-len(name) // 7) * 7)
            at = lambda t: start if start + len(t) <= 55 else 55 - len(t)
            lo = min(start, at(name), at(value)) // 7 * 7
            hi = max(start + span, at(name) + len(name), at(value) + len(value))
            hi = min(56, -(-hi // 7) * 7)
            r1[lo:hi], r2[lo:hi] = list(" " * (hi - lo)), list(" " * (hi - lo))
            r1[at(name):at(name) + len(name)] = list(name)
            r2[at(value):at(value) + len(value)] = list(value)
        if o and o[0] == "page":
            r1[42:56] = list(f"Page {page}/{self._pages()} ".rjust(14))
        return "".join(r1)[:56], "".join(r2)[:56]

    def _pe_show(self, overlay):
        self.overlay = overlay
        self.inbox += [(0.0, lcd(0, self._row1())), (0.0, lcd(56, self._level_row()))]

    page_delay = 0.0                         # seconds before Logic shows a page press (slow once)

    def _pe_page(self, d):
        if self.page_delay and self.clock is not None:
            self._pending_page = (self.clock.monotonic() + self.page_delay, d)
            self.page_delay = 0.0
            return
        self._do_pe_page(d)

    def _do_pe_page(self, d):
        if self.edit in self.start_off:      # a page press snaps to the grid (12 -> left -> 8)
            base = self.start_off.pop(self.edit) // 8 + 1
            page = max(1, min(self._pages(), base + (1 if d > 0 else 0)))
        else:
            page = max(1, min(self._pages(), self.page_mem.get(self.edit, 1) + d))
        self.page_mem[self.edit] = page
        self._pe_show(("page", self.clock.monotonic() + 1.5 if self.clock else 0))

    def _pe_turn(self, cell, ticks):
        params = self._edit_params()
        i = self._cur_off() + cell
        if i >= len(params) or params[i]["name"] == "-":
            return
        q = params[i]
        q["v"] = max(0, min(len(q["short"]) - 1, q["v"] + ticks))
        self._pe_show(("turn", cell, self.clock.monotonic() + 2.0 if self.clock else 0))

    def param_value(self, g, slot, name):
        """The value (long form) of parameter ``name`` of the plug-in on (strip, slot)."""
        key = (g, slot)
        if key not in self.params:
            self.params[key] = _fake_params(self.inserts[key])
        q = next(q for q in self.params[key] if q["name"] == name)
        return q["long"][q["v"]]

    def _transient(self, label):
        """Logic writes "<mode> parameter: -" right-aligned over row 1 for ~2.1 s (measured)."""
        text = f"{label} parameter: - "
        self.inbox.append((0.0, lcd(56 - len(text), text)))
        if self.clock is not None:
            self._transient_until = self.clock.monotonic() + 2.1

    def _refresh(self):
        if getattr(self, "_blank_until", None) is not None:
            self.inbox += [(0.0, lcd(56, self._level_row()))]
            self._digits()
            return
        self.inbox += [(0.0, lcd(0, self._row1())), (0.0, lcd(56, self._level_row()))]
        self._digits()

    def _move(self, delta):
        old, old_row = self._view(), self._level_row()
        self.offset = max(0, min(max(0, len(self.names) - 8), self.offset + delta))
        self._send_slots(old, self._view())          # diffs only: nothing if nothing changed
        if self._level_row() != old_row:
            self.inbox.append((0.0, lcd(56, self._level_row())))

    def _shown_mode(self):
        return {"S": f"S{self.send_slot}", "P": f"P{self.plug_slot}",
                "PE": f"P{self.plug_slot}"}.get(self.mode, self.mode)

    def _digits(self):
        code = lambda ch: ord(ch) - 0x40 if "A" <= ch <= "Z" else ord(ch)
        m = self._shown_mode()
        self.inbox += [(0.0, bytes([0xB0, 0x4B, code(m[0])])),
                       (0.0, bytes([0xB0, 0x4A, code(m[1])]))]

    def _insert_strip(self, pos, name):
        """A new mixer strip at global position ``pos``; later strips move one up."""
        self.names.insert(pos, name)
        for d, default in ((self.faders, mcu.ZERO_DB), (self.mute, False), (self.solo, False), (self.pan, 0)):
            shifted = {(g + 1 if g >= pos else g): v for g, v in d.items()}
            d.clear()
            d.update(shifted)
            d[pos] = default
        for d in (self.sends, self.inserts):
            shifted = {((g + 1 if g >= pos else g), s): v for (g, s), v in d.items()}
            d.clear()
            d.update(shifted)

    def _commit(self, slot):
        g = self._strip(slot)
        _, kind, v = self.browse
        self.browse = None
        self.commits += 1
        if g is None:
            return
        if kind == "dest":
            key = (g, self.send_slot)
            if v <= 0:
                self.sends.pop(key, None)
            else:
                self.sends[key] = [v, self.sends.get(key, [0, 0])[1]]
                bus = v - 2
                if bus >= 1 and bus not in self.aux_buses and bus not in self.hidden_buses:
                    self.aux_buses[bus] = f"Aux {len(self.aux_buses) + 1}"
                    pos = self.names.index("St Out") if "St Out" in self.names else len(self.names)
                    self._insert_strip(pos, self.aux_buses[bus])
                    if self.clock is not None:   # a new strip: row 1 goes blank, names come later
                        self.inbox.append((0.0, lcd(0, " " * 56)))
                        self._blank_until = self.clock.monotonic() + 3.0
                        return
        else:
            i = (v + 1) // 2
            if i > 0:
                self.inserts[(g, self.plug_slot)] = PLUGINS[min(i, len(PLUGINS)) - 1]
            self.mode = "PE"       # the new plug-in's parameter page; the digits still read "P1"
            self.edit, self.overlay = (g, self.plug_slot), None
        self._refresh()

    def _turn(self, slot, ticks):
        if self.mode == "PE":                # parameters map to the V-Pots, not to strips
            self._pe_turn(slot, ticks)
            return
        g = self._strip(slot)
        if g is None:
            return
        if self.mode == "PN":
            self.pan[g] = max(-64, min(63, self.pan[g] + ticks // self.ticks_per_unit
                                       if ticks > 0 else self.pan[g] - (-ticks) // self.ticks_per_unit))
        elif self.mode == "S":
            s = self.sends.get((g, self.send_slot))
            if self.param == "level":
                if s:
                    s[1] = max(0, min(128, s[1] + ticks))
            else:
                cur = self.browse[2] if self.browse and self.browse[0] == slot else (s[0] if s else 0)
                self.browse = (slot, "dest", max(0, cur + ticks))
        elif self.mode == "P" and not self.inserts.get((g, self.plug_slot)):
            cur = self.browse[2] if self.browse and self.browse[0] == slot else 0
            self.browse = (slot, "plug", max(0, min(2 * len(PLUGINS), cur + ticks)))
        else:
            return
        self.inbox.append((0.0, lcd(0, self._row1())))
        self.inbox.append((0.0, lcd(56, self._level_row())))

    def send(self, data: bytes):
        for m in mcu.split_messages(data):
            if m.startswith(HDR + b"\x01"):         # (re)connect: full dump of the current view
                self._send_slots([None] * 8, self._view())
                self.inbox.append((0.0, lcd(56, self._level_row())))
                self._digits()
            elif m[0] == 0x90 and m[1] == 0x29:     # Send: held -> parameter labels
                if m[2]:
                    self.held, self.held_pushed, self.mode = self.mode, False, "S_"
                elif self.held is not None:
                    before, self.held = self.held, None
                    if self.held_pushed:
                        self.mode = "S"
                    else:                           # a plain press toggles the two send views
                        self.mode = {"S": "SE", "SE": "S"}.get(before, self.last_send_view)
                        self.last_send_view = self.mode
                self._refresh()
                if not m[2] and self.mode == "S":
                    self._transient(f"Send {self.send_slot}")
            elif m[0] == 0x90 and m[1] == 0x2B and m[2] and self.mode == "PN" and self.resume_edit:
                self.edit, self.resume_edit = self.resume_edit, None   # seen once (Shelf Life song)
                self.mode, self.plug_slot, self.overlay = "PE", self.edit[1], None
                self._refresh()
            elif m[0] == 0x90 and m[1] == 0x2B and m[2]:
                self.mode = {"P": "PL", "PL": "P", "PE": "P"}.get(self.mode, self.last_plug_view)
                self.last_plug_view = self.mode
                self.browse = self.edit = self.overlay = None
                self._refresh()
            elif m[0] == 0x90 and m[1] in (0x62, 0x63) and m[2]:
                if self.mode == "PE":
                    self._pe_page(1 if m[1] == 0x63 else -1)
            elif m[0] == 0x90 and m[1] in (0x60, 0x61) and m[2]:
                d = 1 if m[1] == 0x61 else -1
                if self.mode == "S":
                    self.send_slot = max(1, min(8, self.send_slot + d))
                elif self.mode == "P":
                    self.plug_slot = max(1, min(8, self.plug_slot + d))
                self._refresh()
            elif m[0] == 0x90 and 0x20 <= m[1] <= 0x27 and m[2]:
                slot = m[1] - 0x20
                self.pushes += 1
                if self.mode == "S_":
                    if slot < 2:
                        self.param, self.held_pushed = ("dest", "level")[slot], True
                elif self.browse and self.browse[0] == slot:
                    self._commit(slot)
                elif self.mode == "P" and self._strip(slot) is not None \
                        and self.inserts.get((self._strip(slot), self.plug_slot)):
                    g = self._strip(slot)
                    if self.names[g].startswith("Aux") and self.aux_push_bug \
                            and self.focus is not None and self.focus != g \
                            and self.inserts.get((self.focus, self.plug_slot)):
                        g = self.focus      # measured: the selected track's plug-in opens instead
                    else:
                        self.focus = g
                    self.mode, self.edit, self.overlay = "PE", (g, self.plug_slot), None
                    self._refresh()
                elif self.mode == "PL" and self.focus is not None \
                        and self.inserts.get((self.focus, slot + 1)):
                    self.plug_slot = slot + 1
                    self.mode, self.edit, self.overlay = "PE", (self.focus, slot + 1), None
                    self._refresh()
            elif m[0] == 0x90 and 0x68 <= m[1] <= 0x6F:
                slot = m[1] - 0x68
                (self.touched.add if m[2] else self.touched.discard)(slot)
                if m[2]:
                    self.lingering.pop(slot, None)
                else:   # measured 2026-12-11: the level stays (live) and "Volume" too for 2.04 s
                    self.lingering[slot] = self.clock.monotonic() + 2.04
                self.inbox.append((0.0, lcd(56, self._level_row())))
                if m[2]:   # Logic writes "Volume" over two cells and restores them ~2 s after release
                    pos = (slot - 1 if slot == 7 else slot) * 7
                    text = "       Volume " if slot == 7 else "Volume        "
                    self.inbox.append((0.0, lcd(pos, text)))
            elif m[0] & 0xF0 == 0xE0:
                g = self._strip(m[0] & 0x0F)
                if g is not None:
                    self.faders[g] = min(mcu.FADER_MAX, (m[2] << 7) | m[1])
                    if self.late_levels:                  # busy: the level text comes later
                        self.late_levels -= 1
                    else:
                        self.inbox.append((0.0, lcd(56, self._level_row())))
            elif m[0] == 0x90 and m[2] and m[1] in (0x2E, 0x2F, 0x30, 0x31):
                self.presses += 1
                self._move({0x2E: -8, 0x2F: 8, 0x30: -1, 0x31: 1}[m[1]])
            elif m[0] == 0x90 and 0x18 <= m[1] <= 0x1F and m[2]:
                g = self._strip(m[1] - 0x18)
                if g is not None:
                    aux = self.names[g].startswith("Aux")
                    if aux and self.focus == g:          # a second Select leaves the Aux
                        self.focus = self.track_focus
                    else:
                        self.focus = g
                        if not aux:
                            self.track_focus = g
                    if self.mode == "PN" and self.clock is not None:
                        cell = (m[1] - 0x18) * 7         # "Select" and the full name for ~2 s
                        self.inbox += [(0.0, lcd(cell, "Select ")), (0.0, lcd(56 + cell, self.names[g][:7].ljust(7)))]
                        self._select_until = self.clock.monotonic() + 2.0
                    elif self.mode == "PL":
                        self._refresh()
            elif m[0] == 0x90 and 0x10 <= m[1] <= 0x17 and m[2]:
                g = self._strip(m[1] - 0x10)
                if g is not None:
                    self.mute[g] = not self.mute[g]
                    self.inbox.append((0.0, bytes([0x90, m[1], 0x7F if self.mute[g] else 0])))
            elif m[0] == 0x90 and 0x08 <= m[1] <= 0x0F and m[2]:
                g = self._strip(m[1] - 0x08)
                if g is not None:
                    self.solo[g] = not self.solo[g]
                    self.inbox.append((0.0, bytes([0x90, m[1], 0x7F if self.solo[g] else 0])))
            elif m[0] == 0x90 and m[1] == mcu.ASSIGN_PAN and m[2]:
                self.mode = "PN"
                self.browse = self.edit = self.overlay = None
                self._digits()
                self.inbox.append((0.0, lcd(0, self._row1())))
                self.inbox.append((0.0, lcd(56, self._level_row())))
                self._transient("Pan/Surround")
            elif m[0] == 0xB0 and 0x10 <= m[1] <= 0x17:
                ticks = (m[2] & 0x3F) * (-1 if m[2] & 0x40 else 1)
                self._turn(m[1] - 0x10, ticks)

    def drain(self):
        gone = [k for k, t in self.lingering.items() if self.clock.monotonic() >= t]
        for k in gone:
            del self.lingering[k]
        if gone and not self.lingering and not self.touched and self.mode in ("PN", "P", "S"):
            self.inbox.append((0.0, lcd(0, self._row1())))
            self.inbox.append((0.0, lcd(56, self._level_row())))
        if self._blank_until is not None and self.clock.monotonic() >= self._blank_until:
            self._blank_until = None
            self._refresh()
        if self._select_until is not None and self.clock.monotonic() >= self._select_until:
            self._select_until = None
            self._refresh()
        pend = getattr(self, "_pending_page", None)
        if pend and self.clock.monotonic() >= pend[0]:
            self._pending_page = None
            self._do_pe_page(pend[1])
        if self.overlay and self.mode == "PE" and self.clock.monotonic() >= self.overlay[-1]:
            self._pe_show(None)
        if self._transient_until is not None and self.clock.monotonic() >= self._transient_until:
            self._transient_until = None
            self.inbox.append((0.0, lcd(0, self._row1())))
        out, self.inbox = self.inbox, []
        return out

    def close(self):
        pass


class FakeClock:
    """Stands in for the time module inside McuBridge: sleep advances the clock at once."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, dt):
        self.now += dt


_McuBridge = mcu.McuBridge  # the real class, even while a test patches mcu.McuBridge


def _bridge(fake):
    b = _McuBridge(port=fake)
    b._time = FakeClock()
    fake.clock = b._time
    return b


@pytest.fixture
def bridge():
    b = _bridge(FakeLogic())
    b.connect(timeout=5)
    return b


class TestBridge:
    def test_connect_reads_names_and_faders(self, bridge):
        assert [s["name"] for s in bridge.strips()] == ["Piano", "Bass"]
        assert bridge.state.faders[0] == mcu.ZERO_DB

    def test_read_db_touches_without_moving(self, bridge):
        assert bridge.read_db(1) == 0.0
        assert bridge.port.faders[1] == mcu.ZERO_DB and not bridge.port.touched

    def test_set_db_converges_on_logics_readout(self, bridge):
        r = bridge.set_db(1, -6.0)
        assert r["db"] == pytest.approx(-6.0, abs=0.05) and bridge.read_db(1) == pytest.approx(-6.0, abs=0.05)
        assert not bridge.port.touched           # touch always released

    def test_a_level_logic_prints_late_is_not_learned(self, bridge):
        # Rise Line (2026-12-12): one fader in a build landed on -8.1 for -8.0 after 2.4 s of
        # moves (normally 0.3 s), not reproduced in 12 later tries: a level Logic prints late
        # must not enter the learned value->dB curve as the new position's level
        bridge.send([bytes([0x90, mcu.FADER_TOUCH_NOTE + 1, 0x7F])])
        bridge.pump(0.05)
        bridge.port.late_levels = 1
        shown = bridge._move_and_read(1, 5000)
        assert shown == 0.0 and 5000 not in bridge._curve
        assert bridge._move_and_read(1, 6000) == FakeLogic.db(6000) and 6000 in bridge._curve

    def test_set_fader_retries_when_the_readback_misses(self, bridge):
        real = bridge.set_db
        calls = []
        def first_off(i, db, **k):
            calls.append(db)
            r = real(i, db - 0.1 if len(calls) == 1 else db, **k)
            return r
        bridge.set_db = first_off
        r = mcu.set_fader(bridge, 2, -8.0)
        assert r["verified"] and r["retried"] and r["readback_db"] == pytest.approx(-8.0, abs=0.05)
        assert len(calls) == 2

    def test_one_shot_ops(self):
        fake = FakeLogic()
        with mock.patch.object(mcu, "McuBridge", side_effect=lambda *a, **k: _real_bridge(fake)):
            r = mcu.surface_fader(2, -6.0, timeout=5)
            assert r["verified"] and r["name"] == "Bass"
            m = mcu.surface_button(1, "mute", True, timeout=5)
            assert m["mute"] is True and m["was"] is False and m["verified"]
            with pytest.raises(LookupError, match="Strip 5"):
                mcu.surface_fader(5, 0.0, timeout=5)


def _real_bridge(fake):
    fake.inbox.append((0.0, HDR + b"\x00\xF7"))
    return _bridge(fake)


def test_new_port_waits_after_the_last_close(tmp_path, monkeypatch):
    """Logic ignores the surface's port if it reappears < ~1 s after it closed."""
    import time
    monkeypatch.setenv("CLI_ANYTHING_LOGIC_PRO_HOME", str(tmp_path))
    mcu._note_close()
    slept = []
    with mock.patch("time.sleep", side_effect=slept.append):
        mcu._wait_after_last_close()
    assert slept and 0 < slept[0] <= mcu.PORT_GAP
    (tmp_path / "mcu-last-close").write_text(str(time.time() - 60))
    slept.clear()
    with mock.patch("time.sleep", side_effect=slept.append):
        mcu._wait_after_last_close()
    assert slept == []


def test_cli_fader_takes_a_negative_level():
    from click.testing import CliRunner
    from cli_anything.logic_pro.logic_pro_cli import cli
    with mock.patch.object(mcu, "surface_fader", return_value={"verified": True}) as f:
        r = CliRunner().invoke(cli, ["--json", "surface", "fader", "2", "-6"])
    assert r.exit_code == 0, r.output
    f.assert_called_once_with(2, -6.0, 45.0)


# ── banks (measured 2026-12-10: LOGIC.md §6 "Banks") ──────────────────

TEN = [f"Trk{i}" for i in range(1, 11)] + ["St Out", "Master"]           # 12 strips
SAME = ["StdGrn"] * 10 + ["St Out", "Master"]                             # raw MIDI import


def _connected(fake):
    b = _bridge(fake)
    b.connect(timeout=5)
    return b


class TestBanks:
    def test_fake_clamps_and_sends_only_diffs(self):
        fake = FakeLogic(SAME)
        fake.drain()
        fake._move(1)
        assert fake.offset == 1 and fake.inbox == []        # identical strips: silence, but moved
        fake._move(8)
        assert fake.offset == 4                               # clamped to total - 8

    def test_home_from_a_view_left_elsewhere(self):
        b = _connected(FakeLogic(TEN, offset=4))              # offset survived a reconnect
        assert b.state.cells(0)[0] == "Trk5"
        b.home()
        assert b.offset == 0 and b.port.offset == 0 and b.state.cells(0)[0] == "Trk1"

    def test_step_reports_moves_and_the_end(self):
        b = _connected(FakeLogic(TEN))
        b.home()
        assert [b.step() for _ in range(5)] == [True] * 4 + [False]
        assert b.offset == 4 == b.port.offset

    def test_step_counts_silent_moves_between_identical_strips(self):
        b = _connected(FakeLogic(SAME))
        b.home()
        assert b.step() is True and b.offset == 1 == b.port.offset
        assert [b.step() for _ in range(4)] == [True] * 3 + [False]
        assert b.offset == 4 == b.port.offset

    def test_goto_brings_a_global_strip_into_view(self):
        b = _connected(FakeLogic(TEN, offset=3))
        slot = b.goto(10)
        assert b.state.cells(0)[slot] == "Trk10" and b.offset + slot + 1 == 10
        slot = b.goto(2)                                      # (goto before reading the cells)
        assert b.state.cells(0)[slot] == "Trk2"
        with pytest.raises(LookupError, match="Strip 13"):
            b.goto(13)
        with pytest.raises(LookupError):
            b.goto(0)

    def test_goto_identical_strips(self):
        b = _connected(FakeLogic(SAME))
        slot = b.goto(10)
        assert b.offset + slot == 9 and b.port.offset + slot == 9

    def test_scan_reads_every_strip_with_global_numbers(self):
        fake = FakeLogic(TEN, offset=2)
        fake.faders[9] = 9000
        b = _connected(fake)
        strips = b.scan(levels=True)
        assert [s["strip"] for s in strips] == list(range(1, 13))
        assert [s["name"] for s in strips] == TEN
        assert strips[9]["db"] == FakeLogic.db(9000) and strips[0]["db"] == 0.0

    def test_scan_names_survive_touching(self):
        b = _connected(FakeLogic(SAME))
        strips = b.scan(levels=True)
        assert [s["name"] for s in strips] == SAME and [s["db"] for s in strips[:10]] == [0.0] * 10

    def test_scan_empty_view_does_not_loop(self):
        b = _connected(FakeLogic([]))
        assert b.scan(levels=False) == []

    def test_one_session_sets_several_faders(self):
        # D19: `song build` set each fader over its own connection (connect, home, 2 s port gap)
        fake = FakeLogic(TEN, offset=4)
        made = []
        with mock.patch.object(mcu, "McuBridge",
                               side_effect=lambda *a, **k: made.append(1) or _real_bridge(fake)):
            with mcu.surface_session(timeout=5) as (b, info):
                r1 = mcu.set_fader(b, 2, -3.0)
                r2 = mcu.set_fader(b, 10, -6.0)
        assert len(made) == 1 and "connect_seconds" in info
        assert r1["verified"] and r1["name"] == "Trk2" and r1["strip"] == 2
        assert r2["verified"] and r2["name"] == "Trk10" and r2["readback_db"] == pytest.approx(-6.0, abs=0.05)
        assert FakeLogic.db(fake.faders[1]) == pytest.approx(-3.0, abs=0.05)

    def test_faders_in_one_session_wait_only_for_logic(self):
        # D19 (measured 2026-12-11): Logic answers a fader move or touch in ~25 ms and keeps the
        # level text live for 2.04 s after release; fixed waits (0.35 s a bisection step, 0.6 s
        # readback, a re-home per fader) made each fader 5-6 s
        fake = FakeLogic(TEN, offset=4)
        with mock.patch.object(mcu, "McuBridge", side_effect=lambda *a, **k: _real_bridge(fake)):
            with mcu.surface_session(timeout=5) as (b, info):
                mcu.set_fader(b, 3, -1.0)                 # first one homes the view
                for strip, db in ((2, -4.0), (5, -10.5), (2, 0.0), (8, 2.5)):
                    t0 = fake.clock.now
                    r = mcu.set_fader(b, strip, db)
                    took = fake.clock.now - t0
                    assert r["verified"] and r["name"] == f"Trk{strip}", r
                    assert FakeLogic.db(fake.faders[strip - 1]) == pytest.approx(db, abs=0.05)
                    assert took <= 1.5, (strip, db, took)
                    assert not fake.touched
        assert FakeLogic.db(fake.faders[1]) == 0.0 and FakeLogic.db(fake.faders[4]) == -10.5

    def test_one_shot_fader_and_mute_on_strip_10(self):
        fake = FakeLogic(TEN, offset=4)
        with mock.patch.object(mcu, "McuBridge", side_effect=lambda *a, **k: _real_bridge(fake)):
            r = mcu.surface_fader(10, -6.0, timeout=5)
            assert r["verified"] and r["name"] == "Trk10" and r["strip"] == 10
            assert FakeLogic.db(fake.faders[9]) == pytest.approx(-6.0, abs=0.05)
            assert fake.faders[1] == mcu.ZERO_DB
            m = mcu.surface_button(10, "mute", True, timeout=5)
            assert m["verified"] and fake.mute[9] and not any(fake.mute[i] for i in range(9))
            st = mcu.surface_status(timeout=5, levels=False)
            assert [s["strip"] for s in st["strips"]] == list(range(1, 13))
            assert st["strips"][9]["mute"] is True and st["strips"][8]["mute"] is False


class TestPluginWindowsLeft:
    # Missing Eight (2026-12-17, live): `mix status` left the drum track's plug-in window
    # ("Trap Heat", "View:") open after the surface session; the next close refused (X1 C6).
    # A connection closes the plug-in windows it opened and keeps the ones already open.
    def test_a_one_shot_closes_windows_it_opened_only(self):
        from cli_anything.logic_pro.utils import macos_bridge as mb
        fake = FakeLogic(TEN, offset=4)
        with mock.patch.object(mcu, "McuBridge", side_effect=lambda *a, **k: _real_bridge(fake)), \
                mock.patch.object(mb, "plugin_windows", return_value=["Mine"]), \
                mock.patch.object(mb, "close_plugin_windows", return_value=["Trap Heat"]) as close:
            mcu.surface_status(timeout=5, levels=False)
        close.assert_called_once_with(keep={"Mine"})

    def test_a_bridge_not_opened_by_a_one_shot_leaves_windows_alone(self, bridge):
        from cli_anything.logic_pro.utils import macos_bridge as mb
        with mock.patch.object(mb, "close_plugin_windows") as close:
            bridge.close()
        close.assert_not_called()


class TestPan:
    @pytest.mark.parametrize("text,value", [("0", 0), ("-20", -20), ("+20", 20), ("63", 63), ("L20", -20),
                                            ("R5", 5), ("<64", -64), (">63", 63), ("", None),
                                            ("Volume", None), ("-6.0 dB", None), ("-oo", None)])
    def test_parse_pan(self, text, value):
        assert mcu.parse_pan(text) == value

    def test_seven_segment_and_vpot_message(self):
        assert mcu.seven_segment(0x10) + mcu.seven_segment(0x0E) == "PN"
        assert mcu.seven_segment(0x31) == "1" and mcu.seven_segment(0x71) == "1"   # dot bit
        assert mcu.turn_vpot(2, 5) == [bytes([0xB0, 0x12, 0x05])]
        assert mcu.turn_vpot(2, -5) == [bytes([0xB0, 0x12, 0x45])]
        assert mcu.turn_vpot(0, -200) == [bytes([0xB0, 0x10, 0x7F])]   # at most 63 ticks
        with pytest.raises(ValueError):
            mcu.turn_vpot(8, 1)

    def test_state_reads_pan_and_assignment(self, bridge):
        assert bridge.state.assignment() == "PN" and bridge.state.pan(0) == 0 and bridge.state.pan(1) == 0
        assert bridge.state.pan(2) is None       # no strip there

    @pytest.mark.parametrize("ticks_per_unit", [1, 2, 4])
    def test_set_pan_converges_on_logics_value(self, ticks_per_unit):
        b = _bridge(FakeLogic(ticks_per_unit=ticks_per_unit))
        b.connect(timeout=5)
        r = b.set_pan(1, -20)
        assert r["pan"] == -20 and b.port.pan[1] == -20 and r["was"] == 0
        assert b.set_pan(1, 63)["pan"] == 63 and b.set_pan(1, 0)["pan"] == 0

    def test_set_pan_switches_vpots_to_pan_mode(self):
        b = _bridge(FakeLogic(mode="SN"))       # V-Pots on sends: row 2 shows no pan values
        b.connect(timeout=5)
        assert b.state.pan(0) is None
        assert b.set_pan(0, 10)["pan"] == 10 and b.state.assignment() == "PN"

    def test_set_pan_range(self, bridge):
        with pytest.raises(ValueError):
            bridge.set_pan(0, 64)

    def test_one_shot_pan_on_strip_10(self):
        fake = FakeLogic(TEN, offset=3)
        with mock.patch.object(mcu, "McuBridge", side_effect=lambda *a, **k: _real_bridge(fake)):
            r = mcu.surface_pan(10, 25, timeout=5)
            assert r["verified"] and r["name"] == "Trk10" and fake.pan[9] == 25
            assert not any(fake.pan[i] for i in range(9))
            st = mcu.surface_status(timeout=5, levels=False)
            assert st["strips"][9]["pan"] == 25 and st["strips"][8]["pan"] == 0


# ── sends and inserts (1.4, measured 2026-12-10: LOGIC.md §6 "Sends", "Plug-ins") ──

KEYS = ["Keys", "Bass", "St Out", "Master"]


class TestSendModel:
    def test_send_level_curve(self):
        # Logic's readout after k ticks from -oo: 1 -78.4, 2 -66.3, 12 -35.2, 42 -13.4, 105 +2.5
        for k, shown in [(1, -78.4), (2, -66.3), (12, -35.2), (42, -13.4), (105, 2.5)]:
            assert mcu.send_db(k) == pytest.approx(shown, abs=0.2)
            assert mcu.send_ticks(shown) == k
        assert mcu.send_db(0) == -math.inf and mcu.send_ticks(-math.inf) == 0
        assert mcu.send_ticks(6.0) == 128 and mcu.send_ticks(20) == 128

    @pytest.mark.parametrize("cell,dest", [("--", None), ("Bus 2", "Bus 2"), ("Bus 16", "Bus 16"),
                                           ("Output 1", "Output 1"), ("", None)])
    def test_parse_dest(self, cell, dest):
        assert mcu.parse_dest(cell) == dest


class TestSends:
    def test_ensure_mode_through_the_channel_view(self):
        b = _connected(FakeLogic(KEYS, last_send_view="SE"))
        b.ensure_mode("S", 3)
        assert b.state.assignment() == "S3"
        b.ensure_mode("P", 1)
        assert b.state.assignment() == "P1"
        b.ensure_mode("S", 1)
        assert b.state.assignment() == "S1"

    def test_set_send_dest_creates_an_aux_once(self):
        fake = FakeLogic(KEYS)
        b = _connected(fake)
        b.home()
        b.ensure_mode("S", 1)
        r = b.set_send_dest(0, 2)
        assert r["dest"] == "Bus 2" and r["was"] is None and r["verified"]
        assert fake.sends[(0, 1)][0] == 4 and fake.names == ["Keys", "Bass", "Aux 1", "St Out", "Master"]
        r2 = b.set_send_dest(1, 2)                 # the bus has its Aux: no new strip
        assert r2["dest"] == "Bus 2" and len(fake.names) == 5
        commits = fake.commits
        r3 = b.set_send_dest(0, 2)                 # already there: nothing committed
        assert r3["verified"] and r3["was"] == "Bus 2" and fake.commits == commits

    def test_set_send_dest_moves_down_the_list(self):
        fake = FakeLogic(KEYS)
        fake.sends[(0, 1)] = [9, 60]                # Bus 7
        b = _connected(fake)
        b.home()
        b.ensure_mode("S", 1)
        assert b.set_send_dest(0, 3)["dest"] == "Bus 3" and fake.sends[(0, 1)] == [5, 60]

    @pytest.mark.parametrize("target", [-6.0, 0.0, -20.0, 6.0, -40.0])
    def test_set_send_level_converges(self, target):
        fake = FakeLogic(KEYS)
        fake.sends[(0, 1)] = [4, 0]
        b = _connected(fake)
        b.home()
        b.ensure_mode("S", 1)
        r = b.set_send_level(0, target)
        assert r["verified"] and r["was"] == -math.inf, r
        assert abs(r["level"] - target) <= r["tolerance"] and fake.send_db(fake.sends[(0, 1)][1]) == r["level"]
        # no closer value: one tick either way is no better
        k = fake.sends[(0, 1)][1]
        assert all(abs(fake.send_db(j) - target) >= abs(r["level"] - target) for j in (k - 1, k + 1) if 0 < j <= 128)

    def test_set_send_level_to_off_and_without_a_send(self):
        fake = FakeLogic(KEYS)
        fake.sends[(0, 1)] = [4, 90]
        b = _connected(fake)
        b.home()
        b.ensure_mode("S", 1)
        assert b.set_send_level(0, -math.inf)["level"] == -math.inf and fake.sends[(0, 1)][1] == 0
        with pytest.raises(RuntimeError, match="no send"):
            b.set_send_level(1, -6.0)

    def test_read_sends_in_view(self):
        fake = FakeLogic(KEYS)
        fake.sends[(0, 1)] = [4, 91]
        fake.sends[(1, 3)] = [3, 0]
        b = _connected(fake)
        b.home()
        got = b.read_sends()
        assert got[0] == [{"slot": 1, "dest": "Bus 2", "level": fake.send_db(91)}]
        assert got[1] == [{"slot": 3, "dest": "Bus 1", "level": -math.inf}]
        assert got[2] == [] and got[3] == []

    def test_scan_with_sends_over_banks_ends_in_pan_mode(self):
        fake = FakeLogic(TEN, mode="S")
        fake.sends[(9, 2)] = [3, 50]                # Trk10, send 2 -> Bus 1
        b = _connected(fake)
        out = b.scan(levels=False, sends=True)
        assert len(out) == 12 and out[9]["sends"] == [{"slot": 2, "dest": "Bus 1", "level": fake.send_db(50)}]
        assert out[0]["sends"] == [] and out[0]["pan"] == 0        # pan read in pan mode
        assert b.state.assignment() == "PN"


class TestInserts:
    def test_insert_plugin_on_an_empty_slot(self):
        fake = FakeLogic(["Keys", "Aux 1", "St Out", "Master"])
        b = _connected(fake)
        b.home()
        r = b.insert_plugin(1, "ChromaVerb")
        assert r["verified"] and r["plugin"] == "ChromaVerb" and r["lcd"] == "ChrVer" and r["slot"] == 1
        assert fake.inserts == {(1, 1): "ChromaVerb"} and fake.mode == "P"   # back from its parameter page

    def test_insert_refuses_an_occupied_slot_and_unknown_names(self):
        fake = FakeLogic(["Keys", "Aux 1", "St Out", "Master"])
        fake.inserts[(0, 1)] = "Channel EQ"
        b = _connected(fake)
        b.home()
        with pytest.raises(RuntimeError, match="already holds"):
            b.insert_plugin(0, "ChromaVerb")
        with pytest.raises(LookupError, match="No plug-in"):
            b.insert_plugin(1, "Nonesuch Verb")
        assert (1, 1) not in fake.inserts
        assert b.insert_plugin(0, "Compressor", slot=2)["verified"] and fake.inserts[(0, 2)] == "Compressor"

    def test_read_inserts_in_view(self):
        fake = FakeLogic(["Keys", "Aux 1", "St Out", "Master"])
        fake.inserts[(1, 1)] = "ChromaVerb"
        b = _connected(fake)
        b.home()
        assert b.read_inserts(1) == {0: None, 1: "ChrVer", 2: None, 3: None}

    def test_insert_a_long_name_on_a_late_strip(self):
        # Bus Ride (2026-12-10): on the 6th strip "Low Pass Filter (s/s)" no longer fits after
        # the cell, so Logic moves it left: the cell read "ow Pass Filter" and no name matched
        fake = FakeLogic(["Bass", "Keys", "Kit", "LR/Lar", "Aux 5", "Aux 6", "St Out", "Master"])
        b = _connected(fake)
        b.home()
        assert b.insert_plugin(5, "Low Pass Filter")["verified"] and fake.inserts[(5, 1)] == "Low Pass Filter"
        assert b.insert_plugin(5, "High Pass Filter", slot=2)["verified"]
        assert b.insert_plugin(5, "Linear Phase EQ", slot=3)["verified"]
        assert b.insert_plugin(4, "Linear Phase EQ")["verified"] and fake.inserts[(4, 1)] == "Linear Phase EQ"


# ── plug-in parameters (1.5, measured 2026-12-11: LOGIC.md §6 "Plug-in parameters") ──

def _eq_fake(page=1):
    fake = FakeLogic(names=("Piano", "Bass", "St Out", "Master"))
    fake.inserts[(0, 1)] = "Channel EQ"
    fake.inserts[(1, 2)] = "Compressor"
    fake.page_mem[(0, 1)] = page
    b = _connected(fake)
    b.home()
    return fake, b


class TestPluginParams:
    @pytest.mark.parametrize("row,page", [
        ("LoCutS LoShGa Pea1Ga Pea2Ga Pea3Ga Pea4Ga      Page 1/6 ", (1, 6)),
        ("AnlzrD AnlPos AnlRes AnlTop        Ga-QCo      Page 6/6 ", (6, 6)),
        ("LoCutS LoShGa Pea1Ga Pea2Ga Pea3Ga Pea4Ga HiShGa HiCutS ", None)])
    def test_parse_page(self, row, page):
        assert mcu.parse_page(row) == page

    @pytest.mark.parametrize("text,value", [
        ("+2.2dB", 2.2), ("-3.1dB", -3.1), ("0.0 dB", 0.0), ("42.2Hz", 42.2), ("2.28kHz", 2280.0),
        ("20000", 20000.0), ("3.9:1", 3.9), ("100 %", 100.0), ("24 dB/Oct", 24.0), ("Off", None),
        ("StudoA", None), ("-oo", None), ("", None)])
    def test_parse_number(self, text, value):
        assert mcu.parse_number(text) == value

    def test_open_plugin_homes_to_page_1(self):
        fake, b = _eq_fake(page=6)          # Logic reopens the page it showed last
        info = b.open_plugin(0, 1)
        assert info == {"plugin": "ChaE", "strip_name": "Piano", "pages": 6}
        assert fake.mode == "PE" and fake.page_mem[(0, 1)] == 1

    def test_open_plugin_refuses_an_empty_slot(self):
        fake, b = _eq_fake()
        with pytest.raises(LookupError, match="empty"):
            b.open_plugin(1, 1)
        assert fake.mode == "P"

    def test_params_cover_every_page_once(self):
        fake, b = _eq_fake(page=3)
        r = b.plugin_params(0, 1)
        names = [q["name"] for q in r["params"]]
        assert r["pages"] == 6 and len(names) == 40 and len(set(names)) == 40   # two unused "-"
        assert r["params"][0] == {"index": 1, "page": 1, "name": "LoCutS", "value": "18"}
        assert r["params"][-1] == {"index": 42, "page": 6, "name": "MasGai", "value": "0.0 dB"}
        assert next(q for q in r["params"] if q["name"] == "Ga-QCo")["index"] == 41
        assert fake.mode == "P" and b.state.cells(0)[0] == "Piano"     # back on the strips

    def test_set_gain_exactly(self):
        fake, b = _eq_fake()
        r = b.set_plugin_param(0, 1, "pea1ga", "-6")
        assert r["verified"] and r["param"] == "Pea1Ga" and r["full_name"] == "Peak 1 Gain"
        assert r["number"] == -6.0 and r["tolerance"] == 0 and r["was"] == "0.0 dB" and r["index"] == 3
        assert fake.param_value(0, 1, "Pea1Ga") == "-6.0 dB" and fake.mode == "P"

    def test_set_frequency_lands_on_the_nearest_step(self):
        fake, b = _eq_fake()
        r = b.set_plugin_param(0, 1, "Pea2F", "1000")
        assert r["verified"] and r["page"] == 2 and 0 < r["tolerance"] < 100
        assert abs(r["number"] - 1000) <= r["tolerance"] / 2 + 1e-9
        assert fake.param_value(0, 1, "Pea2F") == r["value"]

    def test_set_text_values(self):
        fake, b = _eq_fake()
        r = b.set_plugin_param(0, 1, "LoCutS", "24 dB/Oct")
        # measured 2026-12-11: "Low Cut Slope" is followed by the next cell's "Pea1Ga" after a
        # single space; the name read "Low Cut Slope Pea1Ga Pea2Ga ..." (Shelf Life song)
        assert r["verified"] and r["full_name"] == "Low Cut Slope" and r["value"] == "24 dB/Oct"
        assert fake.param_value(0, 1, "LoCutS") == "24 dB/Oct"
        assert b.set_plugin_param(0, 1, "Pea1On", "off")["verified"]
        assert fake.param_value(0, 1, "Pea1On") == "Off"

    def test_set_by_index_on_the_last_page(self):
        fake, b = _eq_fake()
        r = b.set_plugin_param(0, 1, 42, "+3")
        assert r["verified"] and r["param"] == "MasGai" and r["page"] == 6
        assert fake.param_value(0, 1, "MasGai") == "+3.0 dB"

    def test_last_cells_read_right_aligned_text(self):
        # measured 2026-12-11: "High Shelf Gain" on cell 6 starts in cell 5; "-9.9 dB" on cell 7
        # starts in cell 6; reading from the cell gave "gh Shelf Gain" and "9.9 dB"
        fake, b = _eq_fake()
        r = b.set_plugin_param(0, 1, "HiShGa", "-12")
        assert r["verified"] and r["full_name"] == "High Shelf Gain" and r["number"] == -12.0
        r = b.set_plugin_param(0, 1, "MasGai", "-3")
        assert r["verified"] and r["full_name"] == "Master Gain" and r["value"] == "-3.0 dB"
        r = b.set_plugin_param(0, 1, "HiCutS", "48")
        assert r["verified"] and r["value"] == "48 dB/Oct"

    def test_logarithmic_values_converge_from_far(self):
        # measured 2026-12-11: 244 Hz -> 1000 overshot to 3140 Hz and single ticks stopped at 1290
        fake, b = _eq_fake()
        for target in (1000, 60, 12000, 250):
            r = b.set_plugin_param(0, 1, "Pea2F", str(target))
            assert r["verified"] and abs(r["number"] - target) <= r["tolerance"], (target, r)

    def test_an_off_grid_first_view_snaps_to_page_1(self):
        # measured 2026-12-11: the Dusty Fingers kit's Channel EQ opened at parameter 13
        # ("Peak3F Peak4F HiShF HiCutF LoCutQ ..."); one Left press showed page 2, the next page 1
        fake, b = _eq_fake()
        fake.start_off[(0, 1)] = 12
        r = b.plugin_params(0, 1)
        assert r["params"][0]["name"] == "LoCutS" and len(r["params"]) == 40
        fake.start_off[(0, 1)] = 12
        assert b.set_plugin_param(0, 1, "Pea1Ga", "2")["index"] == 3
        assert fake.param_value(0, 1, "Pea1Ga") == "+2.0 dB"

    def test_a_slow_first_page_answer_still_counts_the_pages(self):
        # Shelf Life song (2026-12-11): the bass patch's 3-page Compressor read as 1 page
        fake, b = _eq_fake()
        fake.page_delay = 0.8
        r = b.plugin_params(1, 2)
        assert r["pages"] == 2 and len(r["params"]) == 10

    def test_an_aux_is_opened_through_its_own_channel_view(self):
        # Shelf Life song (2026-12-11): `fx params "Aux 4"` listed a Channel EQ: a push on the
        # Aux strip in the insert view opened the selected track's plug-in instead
        fake = FakeLogic(names=("Piano", "Drums", "Aux 1", "St Out", "Master"))
        fake.inserts.update({(0, 1): "Channel EQ", (1, 1): "Channel EQ", (2, 1): "ChromaVerb"})
        fake.aux_push_bug, fake.focus, fake.track_focus = True, 1, 1
        b = _connected(fake)
        b.home()
        r = b.plugin_params(2, 1)
        assert r["plugin"] == "ChrVer" and r["pages"] == 2 and r["params"][0]["name"] == "Prm1"
        assert fake.focus == 2 and fake.mode == "P"
        fake.focus = 2                       # already the Aux: a Select would leave it, then return
        r = b.set_plugin_param(2, 1, "Prm1", "20")
        assert r["verified"] and fake.param_value(2, 1, "Prm1") == "20 %"

    def test_connecting_while_logic_shows_a_parameter_page(self):
        # Shelf Life song (2026-12-11): a run left Logic on a Compressor's page 3 (digits "P2");
        # the next one moved Cursor Up there, which switches the channel's insert, not the slot
        fake = FakeLogic(names=("Piano", "Bass", "St Out", "Master"), mode="PE")
        fake.inserts.update({(0, 1): "Channel EQ", (1, 2): "Compressor"})
        fake.edit, fake.plug_slot, fake.page_mem[(1, 2)] = (1, 2), 2, 2
        b = _connected(fake)
        b.home()
        r = b.plugin_params(0, 1)
        assert r["plugin"] == "ChaE" and len(r["params"]) == 40 and fake.mode == "P"

    def test_insert_view_landing_on_a_parameter_page_is_left(self):
        # Shelf Life song (2026-12-11): from pan mode the Plug-in button showed a Channel EQ's
        # page 6 (digits "P1"); `fx add` read its value "Post Q" as the insert on that strip
        fake, b = _eq_fake()
        fake.resume_edit = (0, 1)
        fake.page_mem[(0, 1)] = 6
        r = b.insert_plugin(1, "Compressor")
        assert r["verified"] and fake.inserts[(1, 1)] == "Compressor"
        assert fake.param_value(0, 1, "AnlPos") == "Peak"            # nothing on the EQ turned

    def test_several_params_in_one_opening(self):
        # D19: each `fx set` opened the plug-in and walked its pages again (Shelf Life: 20+ calls)
        fake, b = _eq_fake()
        opened = []
        real = b.open_plugin
        b.open_plugin = lambda *a, **k: opened.append(a) or real(*a, **k)
        presses = []
        real_press = b._page_press
        b._page_press = lambda right, *a: presses.append(right) or real_press(right, *a)
        r = b.set_plugin_params(0, 1, [("HiShGa", "-12"), ("Pea1Ga", "-6"), ("LoCutS", "24 dB/Oct"),
                                       (42, "+3"), ("Pea2F", "1000"), ("Pea1On", "off")])
        # homing to page 1, walk right to 6, then down page by page: no page shown twice
        assert presses.count(True) == 5 and presses[-4:] == [False] * 4, presses
        assert len(opened) == 1 and r["verified"] and r["plugin"] == "ChaE"
        assert [x["param"] for x in r["set"]] == ["HiShGa", "Pea1Ga", "LoCutS", "MasGai", "Pea2F", "Pea1On"]
        assert [x["page"] for x in r["set"]][:4] == [1, 1, 1, 6]
        assert fake.param_value(0, 1, "HiShGa") == "-12.0 dB" and fake.param_value(0, 1, "Pea1Ga") == "-6.0 dB"
        assert fake.param_value(0, 1, "LoCutS") == "24 dB/Oct" and fake.param_value(0, 1, "MasGai") == "+3.0 dB"
        assert fake.param_value(0, 1, "Pea1On") == "Off" and r["set"][2]["full_name"] == "Low Cut Slope"
        assert abs(r["set"][4]["number"] - 1000) <= r["set"][4]["tolerance"] / 2 + 1e-9
        assert fake.mode == "P" and b.state.cells(0)[0] == "Piano"

    def _counted(self, b):
        presses = []
        real_press = b._page_press
        b._page_press = lambda right, *a: presses.append(right) or real_press(right, *a)
        return presses

    def test_page_cache_jumps_from_the_page_logic_reopens(self):
        # D19 (5): Logic reopens a plug-in on the page shown last; without the cache the harness
        # homed to page 1 and walked back up, waiting for each page's text
        fake, b = _eq_fake()
        b.page_cache = {}
        assert b.set_plugin_params(0, 1, [(42, "+3")])["verified"]          # walks to page 6
        assert b.page_cache["ChaE"]["pages"] == 6 and "6" in b.page_cache["ChaE"]["cells"]
        assert fake.page_mem[(0, 1)] == 6
        presses = self._counted(b)
        r = b.set_plugin_params(0, 1, [("MasGai", "+1")])                   # also on page 6
        assert r["verified"] and r["set"][0]["page"] == 6 and r["set"][0]["index"] == 42
        assert len(presses) == 2, presses          # one press to read the page, one back to 6
        assert fake.mode == "P" and b.state.cells(0)[0] == "Piano"

    def test_uncached_open_still_homes_and_walks(self):
        fake, b = _eq_fake(page=6)
        presses = self._counted(b)
        assert b.set_plugin_params(0, 1, [("MasGai", "+1")])["verified"]
        assert len(presses) >= 10, presses        # 5 left to page 1, 5 right to page 6

    def test_a_stale_cache_falls_back_to_walking(self):
        fake, b = _eq_fake()
        b.page_cache = {"ChaE": {"pages": 6, "cells": {"2": {"offset": 8, "names": ["X"] * 8}}}}
        r = b.set_plugin_params(0, 1, [("Pea1Ga", "-6")])        # not in the cache: walk
        assert r["verified"] and fake.param_value(0, 1, "Pea1Ga") == "-6.0 dB"
        b.page_cache["ChaE"]["cells"]["1"]["names"][2] = "Wrong"   # names moved since cached
        r = b.set_plugin_params(0, 1, [("LoCutS", "24 dB/Oct")])  # cached on page 1: check fails
        assert r["verified"] and fake.param_value(0, 1, "LoCutS") == "24 dB/Oct"
        assert b.page_cache["ChaE"]["cells"]["1"]["names"][2] == "Pea1Ga"   # refreshed

    def test_params_listing_fills_the_cache(self):
        fake, b = _eq_fake()
        b.page_cache = {}
        b.plugin_params(0, 1)
        assert sorted(b.page_cache["ChaE"]["cells"], key=int) == ["1", "2", "3", "4", "5", "6"]

    def test_an_unknown_param_in_a_batch_turns_nothing(self):
        fake, b = _eq_fake()
        with pytest.raises(LookupError, match="No parameter 'Nonesuch'"):
            b.set_plugin_params(0, 1, [("Pea1Ga", "-6"), ("Nonesuch", "1")])
        assert fake.param_value(0, 1, "Pea1Ga") == "0.0 dB" and fake.mode == "P"

    def test_a_bad_value_in_a_batch_is_reported_and_the_rest_set(self):
        fake, b = _eq_fake()
        r = b.set_plugin_params(0, 1, [("Pea1On", "Maybe"), ("Pea1Ga", "-6")])
        assert not r["verified"] and "No value 'Maybe'" in r["set"][0]["error"]
        assert r["set"][0]["verified"] is False and r["set"][1]["verified"]
        assert fake.param_value(0, 1, "Pea1On") == "On" and fake.param_value(0, 1, "Pea1Ga") == "-6.0 dB"

    def test_numbers_stop_at_the_end_of_the_range(self):
        fake, b = _eq_fake()
        r = b.set_plugin_param(0, 1, "HiShGa", "+40")
        assert not r["verified"] and r["number"] == 24.0

    def test_unknown_parameter_and_value(self):
        fake, b = _eq_fake()
        with pytest.raises(LookupError, match="No parameter 'Nonesuch'.*LoCutS"):
            b.set_plugin_param(0, 1, "Nonesuch", "1")
        assert fake.mode == "P"
        with pytest.raises(LookupError, match="No value 'Maybe'"):
            b.set_plugin_param(0, 1, "Pea1On", "Maybe")
        assert fake.param_value(0, 1, "Pea1On") == "On"           # put back
        assert fake.mode == "P" and fake.edit is None               # and off the parameter pages

    def test_other_slot_and_strip(self):
        fake, b = _eq_fake()
        r = b.set_plugin_param(1, 2, "Prm3", "75")
        assert r["verified"] and fake.param_value(1, 2, "Prm3") == "75 %"
        assert fake.param_value(0, 1, "Pea1Ga") == "0.0 dB"       # untouched
