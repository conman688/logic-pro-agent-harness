"""Virtual CoreMIDI ports from the standard library (ctypes), for the D0 control-surface bridge.

No third-party MIDI backend is installed (no python-rtmidi), and none is needed: CoreMIDI's C
API is reachable through ctypes. A ``VirtualPort`` creates one virtual *source* (this process
sends, other apps such as Logic receive) and one virtual *destination* (other apps send to
it, ``received`` collects the bytes). Ports live as long as the process.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import threading
import time

_cm = None
_cf = None

# MIDIReadProc(const MIDIPacketList *pktlist, void *readProcRefCon, void *srcConnRefCon)
_READ_PROC = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
_UTF8 = 0x08000100


def _libs():
    global _cm, _cf
    if _cm is None:
        _cm = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreMIDI"))
        _cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
        _cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        _cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        _cm.MIDIClientCreate.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                         ctypes.POINTER(ctypes.c_uint32)]
        _cm.MIDISourceCreate.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        _cm.MIDIDestinationCreate.argtypes = [ctypes.c_uint32, ctypes.c_void_p, _READ_PROC,
                                              ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        _cm.MIDIReceived.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        _cm.MIDIEndpointDispose.argtypes = [ctypes.c_uint32]
        _cm.MIDIClientDispose.argtypes = [ctypes.c_uint32]
    return _cm, _cf


def _cfstr(text: str):
    _, cf = _libs()
    return ctypes.c_void_p(cf.CFStringCreateWithCString(None, text.encode(), _UTF8))


def _check(status: int, what: str) -> None:
    if status != 0:
        raise OSError(f"CoreMIDI {what} failed (OSStatus {status})")


def parse_packet_list(raw: bytes) -> list[bytes]:
    """The data bytes of each packet in a serialized ``MIDIPacketList``.

    Layout: UInt32 numPackets, then packets of {UInt64 timeStamp, UInt16 length, Byte
    data[length]}; on arm64 each next packet starts on a 4-byte boundary.
    """
    if len(raw) < 4:
        return []
    count = int.from_bytes(raw[:4], "little")
    out, off = [], 4
    for _ in range(count):
        if off + 10 > len(raw):
            break
        length = int.from_bytes(raw[off + 8:off + 10], "little")
        out.append(raw[off + 10:off + 10 + length])
        off = (off + 10 + length + 3) & ~3
    return out


def _packet_list(data: bytes) -> ctypes.Array:
    """A one-packet ``MIDIPacketList`` (timestamp 0 = now) holding ``data``."""
    body = (1).to_bytes(4, "little") + (0).to_bytes(8, "little") + len(data).to_bytes(2, "little") + data
    return ctypes.create_string_buffer(body, len(body) + 4)


class VirtualPort:
    """A virtual MIDI source + destination pair named ``name`` (" Out" / " In" suffixes are not
    added: both endpoints carry the same name, as hardware surfaces do)."""

    def __init__(self, name: str):
        cm, _ = _libs()
        self.name = name
        self.received: list[tuple[float, bytes]] = []
        self._lock = threading.Lock()
        self.client = ctypes.c_uint32()
        self.source = ctypes.c_uint32()
        self.dest = ctypes.c_uint32()
        _check(cm.MIDIClientCreate(_cfstr(f"{name} client"), None, None, ctypes.byref(self.client)),
               "MIDIClientCreate")
        _check(cm.MIDISourceCreate(self.client, _cfstr(name), ctypes.byref(self.source)), "MIDISourceCreate")

        def on_packets(pktlist, _ref, _src):
            # read enough of the list for the common case (<= 4 KiB per callback)
            raw = ctypes.string_at(pktlist, 4096)
            stamp = time.monotonic()
            with self._lock:
                for data in parse_packet_list(raw):
                    if data:
                        self.received.append((stamp, bytes(data)))

        self._proc = _READ_PROC(on_packets)  # keep a reference: CoreMIDI calls it from its thread
        _check(cm.MIDIDestinationCreate(self.client, _cfstr(name), self._proc, None, ctypes.byref(self.dest)),
               "MIDIDestinationCreate")

    def send(self, data: bytes) -> None:
        """Send ``data`` (one or more complete MIDI messages) from the virtual source."""
        cm, _ = _libs()
        _check(cm.MIDIReceived(self.source, _packet_list(bytes(data))), "MIDIReceived")

    def drain(self) -> list[tuple[float, bytes]]:
        with self._lock:
            out, self.received = self.received, []
        return out

    def close(self) -> None:
        cm, _ = _libs()
        cm.MIDIEndpointDispose(self.dest)
        cm.MIDIEndpointDispose(self.source)
        cm.MIDIClientDispose(self.client)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
