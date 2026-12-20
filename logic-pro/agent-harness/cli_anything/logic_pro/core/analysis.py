"""Audio analysis for verification: is each part really audible, and does it
sound like what the MIDI asked for?

Born from a real failure: Logic's "Tough Kit" and "Drum Synth Kit" patches play a
kick for *every* drum note, so a beat with snare and hi-hat notes rendered with no
snare or hats at all, while a bounce-level check said "not silent".

Checks are measured per piece at the MIDI note-on times:

* kick   -- energy share below 250 Hz at its hits.
* snare  -- crack: share of 1-8 kHz energy at snare hits must clearly exceed the
            same share at kick hits (a kick-only kit fails: same sound both times).
* hat / cymbal -- share of energy above 5 kHz at hits where no kick/snare plays.
            Pieces that only ever play together with a kick/snare (e.g. a crash on
            the downbeat) are reported as *inconclusive* (``passed: None``): in a
            real Logic render a layered SoCal crash measured within 0.4 dB of the
            ordinary kick+hat hits, so no honest pass/fail is possible.
* toms   -- audible (energy rise).
* melodic notes -- audible at the notes, and *pitch*: the share of energy on the
            harmonics of the notes that start there (so legato parts with no
            attack still pass, and a wrong or unpitched patch fails).

Thresholds were calibrated on Logic Pro 11.2.2 renders (see LOGIC.md): real SoCal
hats put ~87 % of their energy above 5 kHz, kick-only kits put ~0 %.
"""

from __future__ import annotations

import os
import re
import struct
import wave
from dataclasses import dataclass

import mido
import numpy as np

SILENCE_DBFS = -70.0
WINDOW = 0.05  # seconds analysed after (and before) each onset

DRUM_CLASSES = {
    "kick": {35, 36},
    "snare": {37, 38, 39, 40},   # rim, snare, clap, electric snare
    "hat": {42, 44, 46},
    "cymbal": {49, 51, 52, 53, 55, 57, 59},
    "tom": {41, 43, 45, 47, 48, 50},
}
BANDS = {"sub": (20, 60), "low": (60, 250), "low_mid": (250, 2000),
         "presence": (2000, 5000), "air": (5000, 20000)}

# Pass thresholds (calibrated, see module docstring).
HAT_AIR_MIN = 0.10          # share of energy > 5 kHz at hat-only hits
# A cymbal that only ever plays with a kick or snare (the H4 lift crash) is judged by its ring:
# the > 5 kHz level in a short window before the next hit, against the same window after the
# kicks and snares without one. Full suite 2026-12-15, c6 boom-bap (Dusty Fingers): the crash
# rang -44 dB at +0.15 s, kick+hat hits -82 dB median, -71 dB loudest (27-38 dB apart).
CYMBAL_RING_MIN_DB = 12.0
RING_END_S = 0.2            # the window ends here after the hit, or 15 ms before the next hit
RING_LEN_S = 0.05
SNARE_CRACK_MIN = 0.01      # share of 1-8 kHz energy at (kick-free) snare hits; measured: SoCal
                            # 0.049, Hollywood Haze's fat 80s snare 0.015, kicks ~0.003, the
                            # kick-only Tough kit 0.0003
SNARE_VS_KICK_MIN = 3.0     # ...and at least 3x the kick's 1-8 kHz share
KICK_LOW_MIN = 0.5          # share of energy < 250 Hz at kick hits
KICK_RISE_MIN_DB = 3.0      # ...and an energy rise at them: a held low tone is no kick (X1 C12)
RISE_MIN_DB = 3.0           # energy rise at hits (toms)
NOTE_LEVEL_MIN_DBFS = -55.0 # melodic notes: level in the 150 ms after note-on
LATE_GAP = 1.0             # s: a chord held this long is also judged later in the note
LATE_AT = 0.5              # s after the onset: where a slow-attack pad has come in
PITCH_MATCH_MIN = 0.25      # share of energy on the notes' harmonics (median)
SILENT_NOTES_MAX = 0.1      # share of notes allowed silent or past the stem's end (X1 C11)
SILENT_RUN_MIN = 3          # ...and chords in a row: a section that did not play
# A part whose lowest notes sound below A0 (27.5 Hz) is too low to hear on most speakers. Every
# bass the user liked sounded at MIDI 24 or above (24 bass stems, 2026-12-16; 808s lowest, at
# C1); Agile Synth Bass in Hold On To Me sounded MIDI 16 and passed the harmonic check at 0.33.
SOUNDING_MIN_NOTE = 21
SOUNDING_WINDOW_S = 0.5     # long enough to resolve a 16 Hz fundamental
SOUNDING_NOTES = 40         # notes judged (the first ones)
# An octave-shifted patch must fit its shifted harmonics clearly. C6 run 2 (2026-12-09), bass stems:
# true shifts 0.93-1.00, except bright "Deep Techno FM Bass" 0.787 (22 % of its energy above the
# 8th harmonic); wrong octaves at most 0.46. Was 0.8.
OCTAVE_MATCH_MIN = 0.7
OCTAVE_F0_MIN = 0.2      # ... and its shifted fundamental must be a real partial


# ── audio I/O ──────────────────────────────────────────────────────────


@dataclass
class Audio:
    samples: np.ndarray  # mono float64 in [-1, 1]
    sr: int
    channels: int
    bit_depth: int


def _pcm_to_float(raw: bytes, width: int, big_endian: bool) -> np.ndarray:
    if width == 1:
        a = np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0
        return a / 128.0
    if width == 3:
        b = np.frombuffer(raw[: len(raw) // 3 * 3], dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        if big_endian:
            b = b[:, ::-1]
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        v = np.where(v & 0x800000, v - 0x1000000, v)
        return v.astype(np.float64) / 2 ** 23
    dtype = {2: "i2", 4: "i4"}[width]
    a = np.frombuffer(raw, dtype=(">" if big_endian else "<") + dtype).astype(np.float64)
    return a / float(2 ** (8 * width - 1))


def _read_aiff(path: str) -> Audio:
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"FORM" or data[8:12] not in (b"AIFF", b"AIFC"):
        raise ValueError(f"{path} is not AIFF")
    pos, channels, width, sr, sound = 12, None, None, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack(">I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"COMM":
            channels, _frames, bits = struct.unpack(">hIh", body[:8])
            exp, mant = struct.unpack(">HQ", body[8:18])  # 80-bit extended float
            sr = int(round(mant * 2.0 ** ((exp & 0x7FFF) - 16383 - 63)))
            width = (bits + 7) // 8
            if data[8:12] == b"AIFC" and body[18:22] not in (b"NONE", b"twos"):
                raise ValueError(f"Compressed AIFC ({body[18:22]!r}) is not supported")
        elif cid == b"SSND":
            offset = struct.unpack(">I", body[:4])[0]
            sound = body[8 + offset:]
        pos += 8 + size + (size & 1)
    if None in (channels, width, sr, sound):
        raise ValueError(f"{path}: missing COMM/SSND chunk")
    return Audio(_mono(_pcm_to_float(sound, width, True), channels), sr, channels, width * 8)


def _mono(interleaved: np.ndarray, channels: int) -> np.ndarray:
    if channels == 1:
        return interleaved
    n = len(interleaved) // channels * channels
    return interleaved[:n].reshape(-1, channels).mean(axis=1)


_FLOAT_GUID_TAIL = bytes.fromhex("000000001000800000aa00389b71")   # KSDATAFORMAT_SUBTYPE_*


def _read_float_wav(path: str) -> Audio | None:
    """A 32/64-bit IEEE float WAV (format 3, or EXTENSIBLE with the float subtype), which the
    ``wave`` module refuses. Logic 12.4 writes these when its export dialog was last left at
    "32-bit Float" (full suite, 2026-12-14: Session Player stems). None if it is not one."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    pos, fmt, sound = 12, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            fmt = body
        elif cid == b"data":
            sound = body
        pos += 8 + size + (size & 1)
    if fmt is None or sound is None:
        return None
    tag, channels, sr = struct.unpack("<HHI", fmt[:8])
    bits = struct.unpack("<H", fmt[14:16])[0]
    if tag == 0xFFFE and len(fmt) >= 40 and fmt[26:40] == _FLOAT_GUID_TAIL:
        tag = struct.unpack("<H", fmt[24:26])[0]
    if tag != 3 or bits not in (32, 64):
        return None
    x = np.frombuffer(sound[: len(sound) // (bits // 8) * (bits // 8)],
                      dtype="<f4" if bits == 32 else "<f8").astype(np.float64)
    return Audio(_mono(x, channels), sr, channels, bits)


def load_audio(path: str) -> Audio:
    """Load a PCM WAV or AIFF file (or an IEEE float WAV) as mono float64."""
    with open(path, "rb") as f:
        head = f.read(12)
    if head[:4] == b"FORM":
        return _read_aiff(path)
    try:
        with wave.open(path, "rb") as w:
            channels, width, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
            raw = w.readframes(w.getnframes())
    except wave.Error as exc:
        audio = _read_float_wav(path)
        if audio is not None:
            return audio
        raise ValueError(f"{path}: unsupported WAV ({exc}); export 16/24-bit PCM or float WAVE") from exc
    return Audio(_mono(_pcm_to_float(raw, width, False), channels), sr, channels, width * 8)


# ── measurements ───────────────────────────────────────────────────────


def _db(power: float) -> float:
    return float(10 * np.log10(power)) if power > 0 else float("-inf")


def _spectrum(seg: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    if len(seg) < 16:
        return np.zeros(1), np.zeros(1)
    win = seg * np.hanning(len(seg))
    return np.fft.rfftfreq(len(win), 1 / sr), np.abs(np.fft.rfft(win)) ** 2


def band_share(seg: np.ndarray, sr: int, lo: float, hi: float) -> float:
    f, p = _spectrum(seg, sr)
    total = p.sum()
    return float(p[(f >= lo) & (f < hi)].sum() / total) if total > 0 else 0.0


def added_band_share(x: np.ndarray, sr: int, t: float, lo: float, hi: float) -> float:
    """Share of [lo, hi) Hz in the energy a hit at ``t`` adds over the WINDOW before it: a soft
    hat over a ringing kick tail adds air, a kick played for the hat adds lows."""
    after, before = _seg(x, sr, t), _seg(x, sr, t - WINDOW)
    if t < WINDOW or len(before) != len(after):
        return band_share(after, sr, lo, hi)
    f, pa = _spectrum(after, sr)
    added = np.clip(pa - _spectrum(before, sr)[1], 0, None)
    total = added.sum()
    return float(added[(f >= lo) & (f < hi)].sum() / total) if total > 0 else 0.0


def profile(audio: Audio) -> dict:
    x, sr = audio.samples, audio.sr
    rms = float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    hop = int(0.05 * sr) or 1
    frames = x[: len(x) // hop * hop].reshape(-1, hop) if len(x) >= hop else x.reshape(1, -1)
    frame_db = 20 * np.log10(np.sqrt(np.mean(frames ** 2, axis=1)) + 1e-12)
    f, p = _spectrum(x, sr) if len(x) else (np.zeros(1), np.zeros(1))
    total = p.sum() or 1.0
    return {
        "duration_seconds": round(len(x) / sr, 3),
        "rms_dbfs": round(20 * np.log10(rms), 2) if rms > 0 else float("-inf"),
        "peak_dbfs": round(20 * np.log10(peak), 2) if peak > 0 else float("-inf"),
        "active_fraction": round(float(np.mean(frame_db > SILENCE_DBFS)), 3),
        "silent": bool(peak == 0 or 20 * np.log10(peak) < SILENCE_DBFS),
        "band_share": {k: round(float(p[(f >= lo) & (f < hi)].sum() / total), 4)
                       for k, (lo, hi) in BANDS.items()},
        "centroid_hz": round(float((f * p).sum() / total), 1),
    }


def _seg(x: np.ndarray, sr: int, start: float, length: float = WINDOW) -> np.ndarray:
    a = max(0, int(start * sr))
    return x[a: a + int(length * sr)]


def _rise_db(x: np.ndarray, sr: int, t: float) -> float:
    after = _seg(x, sr, t)
    before = _seg(x, sr, t - WINDOW)
    pa = float(np.mean(after ** 2)) if len(after) else 0.0
    pb = float(np.mean(before ** 2)) if len(before) else 0.0
    if pa <= 0:
        return float("-inf")
    return _db(pa) - _db(max(pb, 1e-14))


def _band_power(seg: np.ndarray, sr: int, lo: float, hi: float) -> float:
    f, p = _spectrum(seg, sr)
    return float(p[(f >= lo) & (f < hi)].sum() / max(len(seg), 1))


def _median(values: list[float]) -> float | None:
    vals = [v for v in values if v is not None and np.isfinite(v)]
    return float(np.median(vals)) if vals else None


# ── MIDI timing ────────────────────────────────────────────────────────


HIT_GROUP_S = 0.03           # drum hits closer than this are one hit (Session Drummer timing)

# measured 2026-12-10: a converted Session Drummer region exports on channel 1, not 10
SESSION_DRUMMER_PREFIX = "Drummer - "
FX_PREFIX = "FX - "            # song fx parts (D6 transitions): checked as effects, not pitches


def midi_note_onsets(path: str) -> list[dict]:
    """Per MIDI track (conductor excluded when it has no notes): note-on times in seconds.

    Returns [{"midi_track": i, "name", "channel", "is_drum", "onsets": [(seconds, note)]}],
    honouring every tempo change in the file.
    """
    mf = mido.MidiFile(path)
    tempo_events = []  # (tick, tempo)
    for track in mf.tracks:
        tick = 0
        for msg in track:
            tick += msg.time
            if msg.type == "set_tempo":
                tempo_events.append((tick, msg.tempo))
    tempo_events.sort()
    if not tempo_events or tempo_events[0][0] > 0:
        tempo_events.insert(0, (0, 500000))

    def to_seconds(tick: int) -> float:
        seconds, last_tick, tempo = 0.0, 0, tempo_events[0][1]
        for t, tmp in tempo_events:
            if t > tick:
                break
            seconds += mido.tick2second(t - last_tick, mf.ticks_per_beat, tempo)
            last_tick, tempo = t, tmp
        return seconds + mido.tick2second(tick - last_tick, mf.ticks_per_beat, tempo)

    first_bpm = round(mido.tempo2bpm(tempo_events[0][1]), 3)
    result = []
    for i, track in enumerate(mf.tracks):
        tick, name, onsets, channels, cc74 = 0, None, [], set(), []
        notes, open_notes, pedal_ups, pedal = [], {}, [], False   # notes: [on, off, note]
        for msg in track:
            tick += msg.time
            if msg.type == "track_name" and name is None:
                name = msg.name
            elif msg.type == "note_on" and msg.velocity > 0:
                onsets.append((to_seconds(tick), msg.note))
                channels.add(msg.channel)
                open_notes.setdefault(msg.note, []).append(len(notes))
                notes.append([tick, None, msg.note, pedal])
            elif msg.type in ("note_off", "note_on") and open_notes.get(msg.note):
                k = open_notes[msg.note].pop(0)
                notes[k][1], notes[k][3] = tick, pedal
            elif msg.type == "control_change" and msg.control == 74:
                cc74.append((to_seconds(tick), msg.value))
            elif msg.type == "control_change" and msg.control == 64:
                if pedal and msg.value < 64:
                    pedal_ups.append(tick)
                pedal = msg.value >= 64
        if onsets:
            result.append({"midi_track": i, "name": name, "channel": min(channels),
                           "is_drum": channels == {9} or (name or "").startswith(SESSION_DRUMMER_PREFIX),
                           "is_fx": (name or "").startswith(FX_PREFIX),
                           "onsets": onsets,
                           "spans": sorted((to_seconds(on), to_seconds(off)) for on, off, _, _ in notes
                                           if off is not None),
                           "cc74": cc74,
                           "sounding": _sounding(notes, pedal_ups, to_seconds),
                           "tempo_bpm": first_bpm})
    return result


def _sounding(notes: list[list], pedal_ups: list[int], to_seconds) -> dict[float, list[int]]:
    """Per onset time (seconds, rounded to ms): the notes started earlier that still sound,
    held by the key or by the sustain pedal (CC64) until the next pedal release."""
    import bisect
    spans = []
    for on, off, note, pedal_at_off in notes:
        if off is None:
            end = float("inf")
        elif pedal_at_off:
            k = bisect.bisect_right(pedal_ups, off)
            end = pedal_ups[k] if k < len(pedal_ups) else float("inf")
        else:
            end = off
        spans.append((on, end, note))
    out: dict[float, list[int]] = {}
    for on in sorted({on for on, _, _ in spans}):
        held = sorted({n for s, e, n in spans if s < on < e})
        if held:
            out[round(to_seconds(on), 3)] = held
    return out


# ── checks ─────────────────────────────────────────────────────────────


# A kit pad's class from its name (Drum Machine Designer pad maps, `catalog.kit_pads`): Late
# Pocket (2026-12-15) showed a Drummer kit's pad 53 is "Kick 2", not General MIDI's ride bell.
# Pads named for nothing below (perc, shaker, snap, bass, noise) are not judged, like a GM note
# outside DRUM_CLASSES.
PAD_WORDS = (("hat", ("hi-hat", "hihat", "hat")), ("kick", ("kick",)),
             ("snare", ("snare", "clap", "rim")), ("cymbal", ("crash", "ride", "cymbal", "splash", "china")),
             ("tom", ("tom",)))


def pad_class(name: str) -> str | None:
    words = re.split(r"[^a-z-]+", name.lower())
    for cls, keys in PAD_WORDS:
        if any(w == k or w.startswith(k) for w in words for k in keys):
            return cls
    return None


def _classify(note: int, pads: dict[int, str] | None = None) -> str | None:
    """The drum class of ``note``: from the kit's pad name when its pad map has the note, else
    General MIDI."""
    if pads and note in pads:
        return pad_class(pads[note])
    for cls, notes in DRUM_CLASSES.items():
        if note in notes:
            return cls
    return None


def check_drums(audio: Audio, onsets: list[tuple[float, int]],
                pads: dict[int, str] | None = None) -> list[dict]:
    """Per drum class: is it audible and does it sound like that class? ``pads``: the kit's pad
    map (note -> pad name) when known; notes it names are classed by that name."""
    x, sr = audio.samples, audio.sr
    by_time: dict[float, set[str]] = {}
    notes_at: dict[float, set[int]] = {}
    group, group_t = None, None
    for t, note in sorted(onsets):
        # a note not judged (a GM note outside DRUM_CLASSES, a perc/snap/bass pad) still layers
        # what it plays with: a hat under it is not a solo hat (Codex C1, H3 review)
        cls = _classify(note, pads) or "other"
        # hits within HIT_GROUP_S are one hit (humanized drummers play a hat 2 ms off its kick)
        if group_t is None or t - group_t > HIT_GROUP_S:
            group_t = t
            group = by_time.setdefault(round(t, 3), set())
            notes_at[round(t, 3)] = set()
        group.add(cls)
        notes_at[round(group_t, 3)].add(note)
    times = {cls: sorted(t for t, c in by_time.items() if cls in c) for cls in (*DRUM_CLASSES, "other")}
    kick_low = _median([band_share(_seg(x, sr, t), sr, 0, 250) for t in times["kick"]])
    kick_crack = _median([band_share(_seg(x, sr, t), sr, 1000, 8000) for t in times["kick"]])
    checks = []
    for cls, ts in times.items():
        if not ts:
            continue
        rise = _median([_rise_db(x, sr, t) for t in ts])
        item: dict = {"piece": cls, "hits": len(ts), "rise_db": None if rise is None else round(rise, 1)}
        if cls == "other":
            # notes no class judges (a GM note outside DRUM_CLASSES, a perc/snap pad): heard at
            # their own hits, or listed as not verified, never silently left out (X1 C10)
            heard = sorted({n for t in ts for n in notes_at[round(t, 3)]
                            if (_classify(n, pads) or "other") == "other"})
            solo = [t for t in ts if by_time[round(t, 3)] == {"other"}]
            lone = _median([_rise_db(x, sr, t) for t in solo])
            item.update(notes=heard, solo_hits=len(solo))
            if lone is not None and lone >= RISE_MIN_DB:
                item.update(passed=True, note=f"notes {heard}: audible at their own hits; "
                                              "which instrument plays them is not judged")
            else:
                item.update(passed=None, reason=f"notes {heard} are no judged drum class and are "
                                                "not heard on hits of their own: not verified")
            checks.append(item)
            continue
        if cls == "kick":
            item["low_share"] = None if kick_low is None else round(kick_low, 3)
            ok = kick_low is not None and kick_low >= KICK_LOW_MIN
            reason = "kick energy is not low-frequency" if not ok else ""
            if ok and (rise is None or rise < KICK_RISE_MIN_DB):
                ok, reason = False, ("no energy rise at the kick hits: a held low tone, "
                                     "not a kick")
        elif cls == "snare":
            # kick-free hits when there are any: a kick under the snare brings its own spectrum
            free = [t for t in ts if "kick" not in by_time[round(t, 3)]]
            item["kick_free_hits"] = len(free)
            crack = _median([band_share(_seg(x, sr, t), sr, 1000, 8000) for t in free or ts])
            item["crack_share"] = None if crack is None else round(crack, 4)
            item["kick_crack_share"] = None if kick_crack is None else round(kick_crack, 4)
            ok = crack is not None and crack >= SNARE_CRACK_MIN and (
                kick_crack is None or crack >= SNARE_VS_KICK_MIN * max(kick_crack, 1e-6))
            reason = "" if ok else ("snare hits have no 1-8 kHz crack beyond the kick's: "
                                    "the kit is probably playing a kick for snare notes")
        elif cls in ("hat", "cymbal"):
            # alone: a hat and a crash on one hit share one burst of air (X1 C13)
            solo = [t for t in ts if by_time[round(t, 3)] == {cls}]
            if not solo and cls == "cymbal":
                ring = _cymbal_ring(x, sr, notes_at, ts, pads)
                if ring is not None:
                    item["ring_db"] = round(ring, 1)
                    item["passed"] = ring >= CYMBAL_RING_MIN_DB
                    if not item["passed"]:
                        item["reason"] = ("cymbal hits leave no ring above 5 kHz beyond the "
                                          "kick/snare's: the kit is probably playing a drum for them")
                    checks.append(item)
                    continue
            if not solo:
                item.update(passed=None, reason=(f"every {cls} hit is layered with another "
                                                 "piece, and no hit without it plays the same "
                                                 "pieces; cannot be isolated in this stem "
                                                 "(inconclusive)"))
                checks.append(item)
                continue
            air = _median([added_band_share(x, sr, t, 5000, 20000) for t in solo])
            item["air_share"] = None if air is None else round(air, 4)
            item["solo_hits"] = len(solo)
            ok = air is not None and air >= HAT_AIR_MIN
            reason = "" if ok else (f"{cls} hits have almost no energy above 5 kHz: "
                                    "the kit is probably playing a kick/low drum for them")
        else:
            ok = rise is not None and rise >= RISE_MIN_DB
            reason = "" if ok else "no audible energy rise at hits"
        if ok and (rise is None or rise == float("-inf")):
            ok, reason = False, "silent at hits"
        item["passed"] = bool(ok)
        if reason:
            item["reason"] = reason
        checks.append(item)
    return checks


def _cymbal_ring(x: np.ndarray, sr: int, notes_at: dict[float, set[int]],
                 cymbals: list[float], pads: dict[int, str] | None = None) -> float | None:
    """dB by which layered cymbal hits ring above 5 kHz beyond the hits without a cymbal that
    play every other note of the cymbal hit (medians of the per-hit differences). X1 C13: an
    open hat under the crash rings too, so a reference must hold it as well; a reference with
    more pieces only rings more, which makes the test harder, never easier. Each level is
    judged in RING_LEN_S ending RING_END_S after the hit or 15 ms before the next hit; None
    when no cymbal hit has such a reference with room for the window."""
    air = highpass(x, sr, 5000.0)
    starts = sorted(notes_at)

    def level(t: float) -> float | None:
        later = [u for u in starts if u > t]
        end = min(t + RING_END_S, later[0] - 0.015) if later else t + RING_END_S
        if end - RING_LEN_S < t + 0.05:    # no room before the next hit
            return None
        seg = _seg(air, sr, end - RING_LEN_S, RING_LEN_S)
        return _db(float(np.mean(seg ** 2))) if len(seg) else None

    def is_cymbal(n: int) -> bool:
        return _classify(n, pads) == "cymbal"

    refs = [(ns, v) for t, ns in notes_at.items()
            if ns and not any(is_cymbal(n) for n in ns) and (v := level(t)) is not None]
    diffs = []
    for t in cymbals:
        rest = {n for n in notes_at[round(t, 3)] if not is_cymbal(n)}
        same = [v for ns, v in refs if rest and ns >= rest]
        if same and (v := level(t)) is not None:
            diffs.append(v - _median(same))
    return _median(diffs)


def _harmonic_share(seg: np.ndarray, sr: int, notes: list[int], harmonics: int = 8) -> float:
    """Share of the window's energy (above 30 Hz) within +-3 % (min 1.5 bins) of the
    first ``harmonics`` partials of ``notes``."""
    f, p = _spectrum(seg, sr)
    keep = f >= 30
    f, p = f[keep], p[keep]
    total = p.sum()
    if total <= 0 or len(f) < 2:
        return 0.0
    bin_hz = f[1] - f[0]
    mask = np.zeros(len(f), dtype=bool)
    for n in notes:
        f0 = 440.0 * 2 ** ((n - 69) / 12)
        for k in range(1, harmonics + 1):
            fk = k * f0
            if fk > sr / 2:
                break
            tol = max(0.03 * fk, 1.5 * bin_hz)
            mask |= np.abs(f - fk) <= tol
    return float(p[mask].sum() / total)


SOUNDING_BAND = 0.03         # a fundamental's band: +-3 % (half a semitone is 2.9 %)
SOUNDING_AGREE = 0.7         # share of the measured chords that must sound the same octave
SOUNDING_SUPPORT_MIN = 0.1   # share of a chord's energy on the shifted notes' harmonics: noise
                             # and a wrong pitch hold ~0.001, the built songs' pads >= 0.1
SOUNDING_UP_MAX = 0.01       # an octave up only when the written fundamental holds < 1 % of it


def _sounding_octaves(x: np.ndarray, sr: int,
                      chords: dict[float, list[int]]) -> list[tuple[int, int]]:
    """Per chord with evidence: (written lowest note, octave shift it sounds at). The shift is
    the lowest of +24..-36 whose fundamental band holds >= 10 % of the strongest one's energy
    (SOUNDING_WINDOW_S from 30 ms in). A chord counts only when it is audible and the shifted
    chord's harmonics hold its energy (X1 C14: noise, a wrong pitch or a near-silent stem
    otherwise named an octave). An upward shift needs the written fundamental and every lower
    one nearly empty (SOUNDING_UP_MAX), and is not looked for when the chord itself holds that
    octave: a held low note that has faded is not an octave jump."""
    out = []
    for t in sorted(chords)[:SOUNDING_NOTES]:
        seg = _seg(x, sr, t + 0.03, SOUNDING_WINDOW_S)
        if len(seg) < sr // 10 or _db(float(np.mean(seg ** 2))) < NOTE_LEVEL_MIN_DBFS:
            continue
        notes = chords[t]
        n = min(notes)
        size = max(len(seg), 1 << 16)
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), size)) ** 2
        freqs = np.fft.rfftfreq(size, 1 / sr)
        energy = {}
        for d in (24, 12, 0, -12, -24, -36):
            if d > 0 and any(m > n and (m - n) % 12 == 0 for m in notes):
                continue
            hz = 440 * 2 ** ((n + d - 69) / 12)
            tol = max(SOUNDING_BAND * hz, 1.5 * (freqs[1] - freqs[0]))
            energy[d] = float(spec[(freqs > hz - tol) & (freqs < hz + tol)].sum())
        top = max(energy.values())
        if top <= 0:
            continue
        down = max(e for k, e in energy.items() if k <= 0)
        pool = {k: e for k, e in energy.items() if k <= 0} if down >= SOUNDING_UP_MAX * top \
            else energy
        d = min(k for k, e in pool.items() if e >= 0.1 * max(pool.values()))
        if _harmonic_share(seg, sr, [m + d for m in notes]) >= SOUNDING_SUPPORT_MIN:
            out.append((n, d))
    return out


def _sounding_note(x: np.ndarray, sr: int, chords: dict[float, list[int]],
                   agree: bool = True) -> float | None:
    """Median MIDI note the lowest written note of each chord sounds at (``_sounding_octaves``).
    With ``agree`` (the octave probe, whose notes are all one pitch) None unless at least half
    the judged chords have evidence and SOUNDING_AGREE of those sound the same octave (X1 C14);
    without, the median of the chords with evidence (a song part, for the too-low check)."""
    measured = _sounding_octaves(x, sr, chords)
    if not measured:
        return None
    if not agree:
        return float(np.median([n + d for n, d in measured]))
    if len(measured) * 2 < min(len(chords), SOUNDING_NOTES):
        return None
    shifts = [d for _, d in measured]
    mode = max(set(shifts), key=shifts.count)
    if shifts.count(mode) < SOUNDING_AGREE * len(shifts):
        return None
    return float(np.median([n + d for n, d in measured if d == mode]))


def _longest_run(times: list[float], marked: set[float]) -> int:
    best = cur = 0
    for t in times:
        cur = cur + 1 if t in marked else 0
        best = max(best, cur)
    return best


def check_melodic(audio: Audio, onsets: list[tuple[float, int]],
                  sounding: dict[float, list[int]] | None = None) -> list[dict]:
    """Audible at the notes, and the energy sits on the notes' harmonics.

    ``sounding`` (from ``midi_note_onsets``) adds the notes still ringing at each onset, held
    or under the sustain pedal (measured 2026-12-10: a Session Keyboard Player's pedalled part
    scored 0.096 against its onsets alone)."""
    x, sr = audio.samples, audio.sr
    chords: dict[float, list[int]] = {}
    struck: dict[float, int] = {}
    for t, n in onsets:
        chords.setdefault(round(t, 3), []).append(n)
        struck[round(t, 3)] = struck.get(round(t, 3), 0) + 1
    for t, held in (sounding or {}).items():
        if t in chords:
            chords[t] = sorted(set(chords[t]) | set(held))
    levels, matches = [], []
    # whole-octave patch transpositions measured on 12.4: "Pulse Bass" -12; "808 Bass",
    # "Classic Slap House Bass", "Deep Techno FM Bass" -24 (C3 sounds C1)
    shifted: dict[int, list[float]] = {-24: [], -12: [], 12: [], 24: []}
    shifted_f0: dict[int, list[float]] = {-24: [], -12: [], 12: [], 24: []}
    times = sorted(chords)
    end = len(x) / sr
    missing = silent = 0          # notes past the stem's end / silent where they are written
    silent_at: list[float] = []
    for i, t in enumerate(times):
        notes = chords[t]
        if t + 0.03 >= end:       # Logic trims a stem's silent end: past it is silent too
            missing += struck[t]
            silent_at.append(t)
            continue
        gap = times[i + 1] - t if i + 1 < len(times) else float("inf")
        # A slow-attack pad is still swelling 30-180 ms in ("Cinematic Suspense": -42 dB at
        # 0.1 s, -32 dB at 0.5 s; pitch 0.09 early, 0.77 at +0.5 s; H2, 2026-12-14). A chord held
        # LATE_GAP or more is also judged at +LATE_AT, and the better-fitting window counts.
        starts = [t + 0.03] + ([t + LATE_AT] if gap >= LATE_GAP else [])
        best, loudest = None, float("-inf")
        for at in starts:
            seg = _seg(x, sr, at, 0.15)
            if len(seg) == 0:
                continue
            loudest = max(loudest, _db(float(np.mean(seg ** 2))))
            fit = {d: _harmonic_share(seg, sr, [n + d for n in notes]) for d in (0, *shifted)}
            if best is None or max(fit.values()) > max(best[1].values()):
                best = (seg, fit)
        if best is None:
            continue
        seg, fit = best
        levels.append(_db(float(np.mean(seg ** 2))))
        if loudest < SILENCE_DBFS:
            silent += struck[t]
            silent_at.append(t)
        matches.append(fit[0])
        for d in shifted:
            shifted[d].append(fit[d])
            shifted_f0[d].append(_harmonic_share(seg, sr, [n + d for n in notes], harmonics=1))
    level, match = _median(levels), _median(matches)
    audible = level is not None and level >= NOTE_LEVEL_MIN_DBFS
    pitched = match is not None and match >= PITCH_MATCH_MIN
    octave_shift = 0
    if audible and not pitched:
        # A patch that sounds a whole octave off still plays the written notes (Logic 12.4's
        # "Pulse Bass" sounds an octave down: 94-99 % of its energy on the harmonics of f0/2).
        # Name it instead of failing it as a wrong/unpitched patch.
        # A lower octave's harmonic series contains the higher one's, so the harmonics alone
        # cannot choose; of the shifts that fit, take the one whose fundamental holds most energy.
        fits = [d for d in shifted if (_median(shifted[d]) or 0.0) >= OCTAVE_MATCH_MIN
                and (_median(shifted_f0[d]) or 0.0) >= OCTAVE_F0_MIN]
        if fits:
            best = max(fits, key=lambda d: _median(shifted_f0[d]) or 0.0)
            octave_shift, match, pitched = best // 12, _median(shifted[best]), True
    item = {"piece": "notes", "hits": len(onsets),
            "level_db": None if level is None else round(level, 1),
            "pitch_match": None if match is None else round(match, 3),
            "missing_notes": missing, "silent_notes": silent,
            "passed": bool(audible and pitched)}
    low = _sounding_note(x, sr, chords, agree=False) if audible else None
    if audible and pitched and not octave_shift:
        # the written notes' harmonics include the octave above: only the fundamentals tell a
        # patch that sounds an octave up from one at pitch (X1 C14); a shift down is found above
        up = _sounding_note(x, sr, chords)
        firsts = sorted(chords)[:SOUNDING_NOTES]
        written = float(np.median([min(chords[t]) for t in firsts]))
        if up is not None and up - written >= 6:
            octave_shift, low = round((up - written) / 12), up
    if octave_shift:
        item["octave_shift"] = octave_shift
        n = abs(octave_shift)
        item["note"] = (f"sounds {n} octave{'s' if n > 1 else ''} "
                        f"{'below' if octave_shift < 0 else 'above'} the written notes")
    if low is not None:
        item["sounding_note"] = low
    run = _longest_run(times, set(silent_at))
    if missing + silent > SILENT_NOTES_MAX * len(onsets) or run >= SILENT_RUN_MIN:
        item["passed"] = False
        item["reason"] = (f"{missing + silent} of {len(onsets)} notes are silent or past the "
                          f"stem's end ({end:.1f} s), {run} in a row from {silent_at[0]:.1f} s: "
                          "part of it did not play or the stem is truncated")
    elif not audible:
        item["reason"] = "notes are not audible"
    elif not pitched:
        item["reason"] = ("energy is not on the written notes' harmonics: wrong/unpitched "
                          "patch, wrong octave mapping, or heavy effects")
    elif low is not None and low < SOUNDING_MIN_NOTE:
        item["passed"] = False
        item["reason"] = (f"too low: the notes sound around MIDI {low:g} "
                          f"({440 * 2 ** ((low - 69) / 12):.0f} Hz), under A0; the patch sounds "
                          "lower than its written notes (add it to SOUNDING_SHIFT)")
    return [item]


def highpass(x: np.ndarray, sr: int, cutoff: float) -> np.ndarray:
    """Zero-phase FFT high-pass (brick wall): isolates hats/cymbals from kick tails."""
    spec = np.fft.rfft(x)
    spec[np.fft.rfftfreq(len(x), 1 / sr) < cutoff] = 0
    return np.fft.irfft(spec, len(x))


def attack_times(audio: Audio, merge: float = 0.02) -> list[float]:
    """Onsets of the full band plus the >5 kHz band (quiet hats hide under kick tails in
    the full band), merged when closer than ``merge`` seconds."""
    times = sorted([*onset_times(audio.samples, audio.sr),
                    *onset_times(highpass(audio.samples, audio.sr, 5000.0), audio.sr)])
    out: list[float] = []
    for t in times:
        if not out or t - out[-1] > merge:
            out.append(float(t))
    return out


SWING_MIN = 52.0       # MIDI swing (%) from which the rendered swing is checked
SWING_TOL = 1.5        # percentage points between MIDI and audio swing: 8 Logic 12.4 renders
                       # (53-71 %, two patterns, 2026-12-10) were within 0.75 points


def swing_from_times(times: list[float], tempo_bpm: float, grid: float = 0.25) -> float | None:
    """Swing % of event times (seconds) on a ``grid``-beat grid, after removing a constant
    latency (median offset of the events nearest the even grid lines)."""
    from cli_anything.logic_pro.core.midi import measure_swing

    pair = 2 * grid
    beats = [t * tempo_bpm / 60.0 for t in times]
    near = [b - round(b / pair) * pair for b in beats if abs(b - round(b / pair) * pair) < 0.2 * grid]
    lag = float(np.median(near)) if near else 0.0
    return measure_swing([b - lag for b in beats], grid)


def check_swing(audio: Audio, midi_track: dict) -> dict | None:
    """Rendered swing vs the MIDI's, for swung drum tracks (None when straight)."""
    tempo = midi_track.get("tempo_bpm")
    want = swing_from_times([t for t, _ in midi_track["onsets"]], tempo) if tempo else None
    if want is None or want < SWING_MIN:
        return None
    got = swing_from_times(attack_times(audio), tempo)
    check = {"piece": "swing", "midi_swing": want, "audio_swing": got}
    if got is None:
        return {**check, "passed": None, "reason": "no off-beat attacks found in the stem"}
    ok = abs(got - want) <= SWING_TOL
    return {**check, "passed": ok,
            **({} if ok else {"reason": f"rendered swing {got} % vs MIDI {want} %"})}


LIFT_RISE_MIN_DB = 1.0   # a lift section (hook, chorus, drop) must be this much louder than the one before


def section_energy(audio: Audio, tempo_bpm: float, sections: list[dict],
                   lifts: tuple[str, ...] = ("hook", "chorus", "drop")) -> dict:
    """RMS level (dBFS) of each section of a song bounce (4/4; ``sections`` as
    ``song.timeline``) and the rise into every lift section from the section before it."""
    spb = 60.0 / tempo_bpm
    levels = []
    for sec in sections:
        a = int(round(sec["start_beat"] * spb * audio.sr))
        b = int(round((sec["start_beat"] + 4 * sec["bars"]) * spb * audio.sr))
        x = audio.samples[a:b]
        levels.append({"name": sec["name"], "start_bar": sec.get("start_bar"),
                       "rms_db": round(max(-120.0, _db(float(np.mean(x * x)))) if len(x) else -120.0, 2)})
    rises = []
    for prev, cur in zip(levels, levels[1:]):
        if cur["name"] in lifts and prev["name"] not in lifts:
            rise = round(cur["rms_db"] - prev["rms_db"], 2)
            rises.append({"section": cur["name"], "start_bar": cur["start_bar"], "from": prev["name"],
                          "rise_db": rise, "passed": rise >= LIFT_RISE_MIN_DB})
    return {"sections": levels, "rises": rises, "min_rise_db": LIFT_RISE_MIN_DB,
            "passed": all(r["passed"] for r in rises) if rises else None}


MIX_FRAME_S = 0.1           # energy frames compared between the bounce and its stems
MIX_BANDS = ((20, 250), (250, 2000), (2000, 6000), (6000, 20000))
MIX_BAND_TOL_DB = 6.0       # per section and band: bounce vs the weighted stems (calibrated:
                            # see X1_FINDINGS.md); a band counts when it holds >= 1 % of either
MIX_BAR_TOL_DB = 8.0        # per bar, how far a band may fall under the stems (26 built songs:
                            # worst -6.6 dB, Fast Lane; Missing Eight's 8 dropped bars -14.3 dB)
MIX_GAIN_MIN_DB = -40.0     # a stem weighted below this is not in the delivered mix...
MIX_GAIN_DROP_DB = 10.0     # ...or this far under the level the build set for it (26 built
                            # songs, 149 stems: fitted -4.9..+5.1 dB from fader + St Out; Missing
                            # Eight, 2026-12-17: muted 808 fitted 25 dB under, muted keys 14.5)
MIX_STEM_SHARE_MIN = 0.05   # ...when it holds this share of the stems' energy; a quieter one
                            # cannot be told apart (the 24 built songs: six stems < 1 % got 0)


def band_frames(x: np.ndarray, sr: int) -> np.ndarray:
    """Mean power per MIX_FRAME_S frame in each of MIX_BANDS, in full-scale units (a full-scale
    sine is 0.5, -3 dBFS): (frames, bands)."""
    n = int(MIX_FRAME_S * sr)
    frames = len(x) // n
    f = np.fft.rfftfreq(n, 1 / sr)
    masks = [(f >= lo) & (f < hi) for lo, hi in MIX_BANDS]
    out = np.zeros((frames, len(MIX_BANDS)))
    for c in range(0, frames, 256):                    # chunks: bounded memory
        block = x[c * n:min(frames, c + 256) * n].reshape(-1, n)
        p = 2 * np.abs(np.fft.rfft(block, axis=1)) ** 2 / n ** 2      # Parseval, one-sided
        out[c:c + len(block)] = np.stack([p[:, m].sum(axis=1) for m in masks], axis=1)
    return out


def _nnls(A: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Non-negative least squares for a few columns: least squares on the active set, dropping
    the most negative weight until none is."""
    active = list(range(A.shape[1]))
    g = np.zeros(A.shape[1])
    while active:
        sol, *_ = np.linalg.lstsq(A[:, active], y, rcond=None)
        if (sol >= 0).all():
            g[active] = sol
            break
        active.pop(int(np.argmin(sol)))
    return g


def mix_contribution(bounce: Audio, stems, tempo_bpm: float, sections: list[dict],
                     expected_db: list | None = None) -> dict:
    """Does the bounce hold what the stems played (X1 C33)? A Logic mix is the stems weighted
    by their faders. Stems and bounce are separate renders, and a free-running synth renders a
    new waveform each time, so the comparison is of energy: per MIX_FRAME_S frame and band,
    one non-negative weight per stem is fitted, then each section's band energies in the bounce
    are compared with the weighted stems'. A section fails when the stems play there and the
    bounce is silent, or when a band differs by more than MIX_BAND_TOL_DB; a stem that plays
    but weighs under MIX_GAIN_MIN_DB is missing from the mix. ``stems``: an iterable of Audio
    (a generator keeps one stem in memory at a time). ``expected_db``: per stem, the level the
    build set for it (fader plus St Out, dB), or None; a stem fitted MIX_GAIN_DROP_DB under it
    is missing from the mix (a muted 808 still fits -31 dB through the kick's low band)."""
    Eb = band_frames(bounce.samples, bounce.sr)
    cols = []
    for st in stems:
        e = band_frames(st.samples, st.sr)[:len(Eb)]
        cols.append(np.pad(e, ((0, len(Eb) - len(e)), (0, 0))))
    if not cols:
        return {"passed": None, "reason": "no stems to compare", "sections": [], "stems": []}
    S = np.stack(cols, axis=2)                          # frames, bands, stems
    scale = 1.0 / np.maximum(Eb.mean(axis=0), 1e-20)    # every band weighs alike in the fit
    # a frame where the bounce is silent and the stems play is a failure in itself; fitted, it
    # pulls the weight of every stem playing there toward 0 and blames other bars
    quiet = 10 ** (SILENCE_DBFS / 10)
    keep = ~((Eb.sum(axis=1) <= quiet) & (S.sum(axis=(1, 2)) > quiet))
    if not keep.any():
        keep[:] = True
    g = _nnls((S[keep] * scale[None, :, None]).reshape(-1, S.shape[2]),
              (Eb[keep] * scale[None, :]).reshape(-1))
    fit = S @ g
    spf = 60.0 / tempo_bpm / MIX_FRAME_S

    def db(e: float) -> float:
        return round(max(-120.0, _db(e)), 1)

    def judge(a: int, e: int, tol: float, short_only: bool = False) -> dict:
        """One span of frames: the bounce's band energies against the weighted stems'. With
        ``short_only`` only a band the bounce holds less of fails."""
        held, explained = Eb[a:e].sum(axis=0), fit[a:e].sum(axis=0)
        frames = max(e - a, 1)
        played = db(float(S[a:e].sum(axis=1).max(initial=0.0)) / frames)
        item = {"bounce_db": db(held.sum() / frames), "stems_db": db(explained.sum() / frames)}
        if played <= SILENCE_DBFS:
            item["passed"] = bool(item["bounce_db"] <= SILENCE_DBFS) or None   # an empty bar
        elif item["bounce_db"] <= SILENCE_DBFS:
            item.update(passed=False, reason="the stems play here but the bounce is silent")
        else:
            floor = 0.01 * max(held.sum(), explained.sum())
            diffs = [10 * np.log10((h + 1e-20) / (x + 1e-20))
                     for h, x in zip(held, explained) if max(h, x) >= floor]
            worst = min(diffs) if short_only else max(diffs, key=abs)
            item["mismatch_db"] = round(float(worst), 1)
            item["passed"] = bool(worst >= -tol if short_only else abs(worst) <= tol)
            if not item["passed"]:
                item["reason"] = (f"a band of the bounce is {worst:+.1f} dB off the stems' mix: "
                                  "parts are missing from the mix or replaced")
        return item

    out_sections = []
    for sec in sections:
        a = int(round(sec["start_beat"] * spf))
        e = int(round((sec["start_beat"] + 4 * sec["bars"]) * spf))
        item = {"name": sec["name"], "start_bar": sec.get("start_bar"),
                **judge(a, e, MIX_BAND_TOL_DB)}
        # a section's average hides a dropped bar (Missing Eight: 8 silent bars in a 16-bar
        # verse were 2.9 dB off), so every bar is judged too, for a shortfall only: a bar can
        # hold more than the stems' fit where a faint stem got no weight (Fast Lane's riser,
        # +16 dB in one band of one intro bar), and that is not a missing part
        bars = []
        for i in range(int(sec["bars"])):
            j = judge(int(round((sec["start_beat"] + 4 * i) * spf)),
                      int(round((sec["start_beat"] + 4 * i + 4) * spf)), MIX_BAR_TOL_DB,
                      short_only=True)
            if j["passed"] is False:
                bars.append({"bar": (sec.get("start_bar") or 1) + i, **j})
        if bars:
            item["failed_bars"] = bars
            if item["passed"] is not False:
                b = bars[0]
                item.update(passed=False, reason=f"bar {b['bar']}: {b['reason']}"
                            + (f" (and {len(bars) - 1} more bars)" if len(bars) > 1 else ""))
        out_sections.append(item)
    out_stems = []
    totals = S.sum(axis=(0, 1))
    for i in range(S.shape[2]):
        audible = db(float(S[:, :, i].sum(axis=1).max(initial=0.0))) > SILENCE_DBFS
        share = float(totals[i] / max(totals.sum(), 1e-20))
        gain_db = round(float(10 * np.log10(g[i])), 1) if g[i] > 0 else None
        item = {"stem": i, "gain_db": gain_db, "energy_share": round(share, 3)}
        want = expected_db[i] if expected_db and i < len(expected_db) else None
        if want is not None:
            item["expected_db"] = round(float(want), 1)
        floor = MIX_GAIN_MIN_DB if want is None else float(want) - MIX_GAIN_DROP_DB
        if not audible or (gain_db is not None and gain_db >= floor):
            item["passed"] = True
        elif share < MIX_STEM_SHARE_MIN:
            item.update(passed=None, reason="too quiet among the stems to tell apart in the "
                                            "bounce; not judged")
        elif gain_db is not None and want is not None:
            item.update(passed=False, reason=f"plays in its stem but sits {want - gain_db:.0f} dB "
                                             "under its fader in the bounce (muted or missing)")
        else:
            item.update(passed=False, reason="plays in its stem but not in the bounce")
        out_stems.append(item)
    passed = all(x["passed"] is not False for x in out_sections + out_stems)
    return {"passed": passed, "band_tol_db": MIX_BAND_TOL_DB,
            "sections": out_sections, "stems": out_stems}


FX_EDGE = 0.2              # share of an effect's span compared at its start and its end
FX_RISE_MIN_DB = 6.0       # an effect's end must be this much louder than its start
FX_BRIGHT_MIN = 1.5        # ...and, under a rising CC74 ramp, this much brighter (centroid ratio)
FX_CC74_RISE = 32          # a CC74 ramp counts when it rises at least this much inside a span


def _centroid(x: np.ndarray, sr: int) -> float:
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    f = np.fft.rfftfreq(len(x), 1 / sr)
    return float((spec * f).sum() / (spec.sum() + 1e-12))


def check_fx(audio: Audio, midi_track: dict) -> list[dict]:
    """A transition effect rises into its end (the lift's downbeat): per note span, the last
    FX_EDGE of it is FX_RISE_MIN_DB louder than the first; where a CC74 ramp rises inside the
    span, the end is also FX_BRIGHT_MIN brighter (spectral centroid)."""
    x, sr = audio.samples, audio.sr
    rises, ratios, levels, groups = [], [], [], []
    # chords (a sweep's voicing) share a span: one group per (start, end)
    for a, b in sorted(set((round(on, 3), round(off, 3)) for on, off in midi_track.get("spans", []))):
        if groups and a < groups[-1][1] - 1e-3:      # a sweep's chords tile the build
            groups[-1] = (groups[-1][0], max(b, groups[-1][1]))
        elif groups and abs(a - groups[-1][1]) < 1e-3:
            groups[-1] = (groups[-1][0], b)
        else:
            groups.append((a, b))
    missing = 0
    for a, b in groups:
        edge = (b - a) * FX_EDGE
        head, tail = _seg(x, sr, a, edge), _seg(x, sr, b - edge, edge)
        if b > len(x) / sr + 0.05 or len(head) == 0 or len(tail) == 0:
            missing += 1           # past the stem's end: no evidence, not a pass (X1 C11)
            continue
        lh, lt = (max(-120.0, _db(float(np.mean(seg ** 2)))) for seg in (head, tail))
        levels.append(lt)
        rises.append(lt - lh)
        ramp = [v for t, v in midi_track.get("cc74", []) if a - 1e-3 <= t < b]
        if ramp and max(ramp) - ramp[0] >= FX_CC74_RISE:
            ratios.append(_centroid(tail, sr) / max(1.0, _centroid(head, sr)))
    if missing:
        return [{"piece": "rise", "hits": len(rises), "missing_spans": missing, "passed": False,
                 "reason": f"the stem ends at {len(x) / sr:.1f} s, before {missing} effect "
                           "notes end: it is truncated"}]
    if not rises:
        return [{"piece": "rise", "passed": None, "reason": "no effect notes to check"}]
    audible = min(levels) >= NOTE_LEVEL_MIN_DBFS
    item = {"piece": "rise", "hits": len(rises), "min_rise_db": round(min(rises), 1),
            "end_level_db": round(min(levels), 1), "missing_spans": 0,
            "passed": bool(audible and min(rises) >= FX_RISE_MIN_DB)}
    if not audible:
        item["reason"] = "the effect is not audible at the end of its notes"
    elif not item["passed"]:
        item["reason"] = f"the effect does not rise into the downbeat (min {min(rises):.1f} dB)"
    out = [item]
    if ratios:
        bright = {"piece": "brightness", "hits": len(ratios), "min_ratio": round(min(ratios), 2),
                  "passed": min(ratios) >= FX_BRIGHT_MIN}
        if not bright["passed"]:
            bright["reason"] = "CC74 rises but the sound does not brighten: the patch ignores CC74"
        out.append(bright)
    return out


def analyze_stem(path: str, midi_track: dict | None = None,
                 pads: dict[int, str] | None = None) -> dict:
    """Profile a stem; with its MIDI track, also run per-piece checks (drums: ``pads``, the kit's
    pad map when known)."""
    audio = load_audio(path)
    result = {"stem": os.path.abspath(path), "profile": profile(audio), "checks": []}
    if result["profile"]["silent"]:
        result["checks"].append({"piece": "stem", "passed": False, "reason": "stem is silent"})
    elif midi_track and midi_track.get("is_fx"):
        result["checks"] = check_fx(audio, midi_track)
    elif midi_track:
        result["checks"] = (check_drums(audio, midi_track["onsets"], pads) if midi_track["is_drum"]
                            else check_melodic(audio, midi_track["onsets"], midi_track.get("sounding")))
        swing = check_swing(audio, midi_track) if midi_track["is_drum"] else None
        if swing:
            result["checks"].append(swing)
    result["passed"] = all(c["passed"] is not False for c in result["checks"])
    return result


# ── placed loops (Phase C3) ────────────────────────────────────────────
#
# Calibrated on Logic 11.2.2 renders (E2E, 90 BPM G-minor song, loops on bar 5):
# audio loop "Cop Show Clav 04" offset +3 ms, 67 % of its attacks found; MIDI loop
# "Right Vibe Wah Clav 01" offset -1 ms, 76 %. The same stems shifted by 1/4, 1/2 and
# 1 beat measure +165/+334/+665 ms (fail). A G-minor clav puts 76 % of its chroma
# energy on the G-minor scale (its best key); "Tape Repeat Clavinet", which Apple tags
# G minor but whose notes are in C minor, scores 35 % (best key 82 %).

ONSET_TOL = 0.04            # s: a reference onset counts if the stem has one this close
LOOP_LAG_MAX = 0.04         # s: best alignment of reference onsets vs the stem
LOOP_RECALL_MIN = 0.5       # share of reference onsets found at the best lag
# A loop at its own tempo is matched by its audio: normalized cross-correlation of the file with
# the stem. Measured on the 10 C6 stems (2026-12-09): 0.91-0.99 at lag ≤ 0.5 ms; the same files
# stretched 2 % scored ≤ 0.21. Onset matching failed 3 of those 10 although their stems were
# sample-identical to the files: the detector's frames fall on another phase in the stem.
LOOP_MATCH_MIN = 0.8
KEY_SHARE_MIN = 0.6         # share of chroma energy on the expected scale
KEY_MARGIN = 0.08           # ...and within this of the best-fitting key's share
MAJOR_STEPS = (0, 2, 4, 5, 7, 9, 11)
MINOR_STEPS = (0, 2, 3, 5, 7, 8, 10)
PITCHES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def decode_audio(path: str) -> Audio:
    """Load WAV/AIFF directly; anything else (CAF/AAC Apple Loops) through macOS ``afconvert``."""
    import subprocess
    import tempfile

    with open(path, "rb") as f:
        head = f.read(12)
    if head[:4] == b"FORM" or (head[:4] == b"RIFF" and head[8:12] == b"WAVE"):
        return load_audio(path)
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "decoded.wav")
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16", path, out],
                       check=True, capture_output=True, timeout=60)
        return load_audio(out)


def onset_times(x: np.ndarray, sr: int, min_gap: float = 0.08) -> np.ndarray:
    """Note attacks: rises of the log energy envelope (5.8 ms hops at 44.1 kHz)."""
    hop = max(1, int(sr * 256 / 44100))
    frames = len(x) // hop
    if frames < 3:
        return np.zeros(0)
    env = np.sqrt((x[: frames * hop].reshape(frames, hop) ** 2).mean(axis=1))
    rise = np.maximum(np.diff(np.log(env + 1e-5)), 0)
    active = env[1:] > env.max() * 0.003
    if not active.any():
        return np.zeros(0)
    thr = rise[active].mean() + 2 * rise[active].std()
    out, last = [], -1e9
    dt = hop / sr
    for i in np.nonzero(active & (rise > thr))[0]:
        if (i - last) * dt > min_gap:
            out.append((i + 1) * dt)
            last = i
    return np.array(out)


def chroma(x: np.ndarray, sr: int) -> np.ndarray:
    """Share of spectral energy per pitch class (55 Hz-2.5 kHz)."""
    f, p = _spectrum(x, sr)
    m = (f > 55) & (f < 2500)
    c = np.zeros(12)
    if m.any():
        np.add.at(c, np.round(12 * np.log2(f[m] / 440) + 69).astype(int) % 12, p[m])
    return c / c.sum() if c.sum() > 0 else c


def scale_share(c: np.ndarray, pc: int, scale: str | None) -> float:
    steps = MAJOR_STEPS if scale == "major" else MINOR_STEPS
    return float(sum(c[(pc + s) % 12] for s in steps))


def best_key(c: np.ndarray) -> tuple[str, float]:
    """Best-fitting key by scale share (a minor key ties with its relative major)."""
    scores = {(pc, s): scale_share(c, pc, s) for pc in range(12) for s in ("minor", "major")}
    (pc, s), share = max(scores.items(), key=lambda kv: kv[1])
    return f"{PITCHES[pc]} {s}", share


def align_onsets(stem_onsets: np.ndarray, reference: np.ndarray, start: float, length: float,
                 search: float) -> tuple[float, float]:
    """Offset (s) of the stem's attacks from ``start + reference``, and the share found.

    A coarse scan (5 ms steps within ±``search``) finds the lag where most reference
    onsets have a stem onset within ``ONSET_TOL``; the offset is then the median
    residual of those matches. (The middle of the best-recall plateau alone was biased
    by a few early notes: -25 ms on a render whose true offset is -0.6 ms.)
    """
    if not len(stem_onsets) or not len(reference):
        return 0.0, 0.0
    window = stem_onsets[(stem_onsets >= start - search - ONSET_TOL)
                         & (stem_onsets < start + length + search)]
    if not len(window):
        return 0.0, 0.0
    expected = start + reference
    lags = np.arange(-search, search + 1e-9, 0.005)
    recalls = [float(np.mean(np.abs(window[None, :] - (expected + lag)[:, None]).min(axis=1)
                             <= ONSET_TOL)) for lag in lags]
    coarse = float(lags[int(np.argmax(recalls))])
    # residuals of the stem onsets nearest to the coarse-shifted prediction
    nearest = window[np.abs(window[None, :] - (expected + coarse)[:, None]).argmin(axis=1)]
    residual = nearest - expected
    matched = residual[np.abs(residual - coarse) <= ONSET_TOL]
    offset = float(np.median(matched)) if len(matched) else coarse
    lagged = np.abs(window[None, :] - (expected + offset)[:, None]).min(axis=1)
    return offset, float(np.mean(lagged <= ONSET_TOL))


def xcorr_offset(stem: np.ndarray, ref: np.ndarray, sr: int, start: float,
                 search: float) -> tuple[float, float]:
    """Where ``ref`` sits in ``stem`` relative to ``start`` (s), and its normalized
    cross-correlation there (1.0 = an exact copy), searching ±``search``. (0.0, 0.0) if
    either is silent. One FFT correlation; the energy of each stem window by cumulative sum."""
    n = len(ref)
    lo = int(round((start - search) * sr))
    pad = max(0, -lo)
    seg = stem[max(lo, 0): int(round((start + search) * sr)) + n]
    if pad:
        seg = np.concatenate([np.zeros(pad), seg])
    ref_norm = float(np.linalg.norm(ref))
    if n == 0 or len(seg) < n or ref_norm == 0.0 or not np.any(seg):
        return 0.0, 0.0
    size = 1 << (len(seg) + n - 1).bit_length()
    corr = np.fft.irfft(np.fft.rfft(seg, size) * np.conj(np.fft.rfft(ref, size)), size)
    corr = corr[: len(seg) - n + 1]
    energy = np.concatenate([[0.0], np.cumsum(seg ** 2)])
    window = np.sqrt(np.maximum(energy[n:] - energy[:-n], 0.0))
    ncc = np.where(window > 0, corr / (window * ref_norm + 1e-12), 0.0)
    k = int(np.argmax(ncc))
    return k / sr - search, float(ncc[k])


def loop_reference_onsets(loop: dict, seconds_per_beat: float) -> np.ndarray:
    """Where the loop's attacks fall, in seconds from its start, at the project tempo."""
    beats = float(loop["beats"])
    if loop["kind"] == "midi":
        from cli_anything.logic_pro.core import loops as loops_mod
        mf = loops_mod.loop_midi(loop["path"], beats, loop.get("transpose", 0))["midi"]
        ticks, t = set(), 0
        for msg in mf.tracks[1]:
            t += msg.time
            if msg.type == "note_on" and msg.velocity:
                ticks.add(t)
        rel = np.array(sorted(ticks)) / mf.ticks_per_beat * seconds_per_beat
    else:
        src = decode_audio(loop["path"])
        native_spb = 60.0 / float(loop["loop_tempo"])
        rel = onset_times(src.samples, src.sr) * (seconds_per_beat / native_spb)
    return rel[rel < beats * seconds_per_beat]


def check_loop(audio: Audio, loop: dict, tempo_bpm: float, beats_per_bar: float,
               key: str | None = None) -> list[dict]:
    """Is the placed loop audible, on its bar (onsets aligned) and in ``key``?"""
    from cli_anything.logic_pro.core import catalog

    spb = 60.0 / tempo_bpm
    start = (loop["bar"] - 1) * beats_per_bar * spb
    length = float(loop["beats"]) * spb
    x, sr = audio.samples, audio.sr
    seg = x[int(start * sr): int((start + length) * sr)]
    label = f"loop {loop['name']} @ bar {loop['bar']}"
    level = _db(float(np.mean(seg ** 2))) if len(seg) else float("-inf")
    if level < NOTE_LEVEL_MIN_DBFS:
        return [{"piece": label, "passed": False, "level_dbfs": round(level, 1),
                 "reason": f"silent where the loop should play ({level:.1f} dBFS)"}]
    src = None
    if loop["kind"] == "audio" and loop.get("loop_tempo") \
            and abs(float(loop["loop_tempo"]) - tempo_bpm) <= 0.01:
        src = decode_audio(loop["path"])
    if src is not None and src.sr == sr:
        # played at its own tempo (Logic 12.4): the stem holds a copy of the file
        lag, match = xcorr_offset(x, src.samples[: int(length * sr)], sr, start, search=spb)
        ok = abs(lag) <= LOOP_LAG_MAX and match >= LOOP_MATCH_MIN
        checks = [{"piece": label, "passed": ok, "level_dbfs": round(level, 1), "method": "audio match",
                   "offset_ms": round(lag * 1000), "match": round(match, 3),
                   **({} if ok else {"reason": (
                       f"loop audio best matches {lag * 1000:+.0f} ms from bar {loop['bar']} "
                       f"(correlation {match:.2f}): not on the grid at the project tempo")})}]
    else:
        ref = loop_reference_onsets(loop, spb)
        lag, recall = align_onsets(onset_times(x, sr), ref, start, length, search=spb)
        ok = abs(lag) <= LOOP_LAG_MAX and recall >= LOOP_RECALL_MIN
        checks = [{"piece": label, "passed": ok, "level_dbfs": round(level, 1), "method": "onsets",
                   "offset_ms": round(lag * 1000), "onsets_found": round(recall, 2),
                   "reference_onsets": int(len(ref)),
                   **({} if ok else {"reason": (
                       f"loop attacks best match {lag * 1000:+.0f} ms from bar {loop['bar']} "
                       f"({recall:.0%} found): not on the grid at the project tempo")})}]
    want = key or loop.get("key")
    if want:
        pc, scale = catalog.parse_key(want)
        c = chroma(seg, sr)
        share = scale_share(c, pc, scale)
        best, best_share = best_key(c)
        ok = share >= KEY_SHARE_MIN and share >= best_share - KEY_MARGIN
        checks.append({"piece": f"{label} key", "passed": ok, "key": want,
                       "scale_share": round(share, 2), "best_key": best,
                       "best_share": round(best_share, 2),
                       **({} if ok else {"reason": (
                           f"{share:.0%} of its energy is on the {want} scale; it sounds like "
                           f"{best} ({best_share:.0%})")})})
    return checks
