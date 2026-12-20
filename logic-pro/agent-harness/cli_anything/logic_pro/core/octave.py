"""Measure a sound's octave before placing it.

A patch can sound one or two octaves away from its written notes (Logic 12.4: most bass patches
an octave down, "808 Bass" and "Agile Synth Bass" two). The measured ones are in
``song.SOUNDING_SHIFT``. Any other sound a part starts with is played once in a scratch project
(four notes, stems exported, ``analysis._sounding_note``), and the shift is cached in the harness
home (``sound_shifts.json``) like the Drummer recordings. ``prepare`` then transposes the part
before the MIDI is written. Hold On To Me (2026-12-16): Agile Synth Bass, unmeasured, sounded
~16 Hz and the user heard it "wayyyyy too low".
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

PROBE_NOTE = {"bass": 36}       # C2, where the bass is written; other roles C4
PROBE_DEFAULT = 60
PROBE_TEMPO = 120.0
MAX_SHIFT = 36                  # three octaves: more is a damaged entry, not a patch
PROBE_STARTS = (0.0, 2.0, 4.0, 6.0)   # beats: one-beat notes a beat apart (0.5 s at 120 BPM)


def cache_path() -> Path:
    from cli_anything.logic_pro.core.session import harness_home
    return harness_home() / "sound_shifts.json"


def _usable(entry) -> bool:
    """Whole octaves within MAX_SHIFT that agree with the pitch they were measured from."""
    if not isinstance(entry, dict) or type(entry.get("shift")) is not int:
        return False
    shift, written, sounding = entry["shift"], entry.get("written"), entry.get("sounding")
    if shift % 12 or abs(shift) > MAX_SHIFT:
        return False
    if type(written) in (int, float) and type(sounding) in (int, float):
        return shift_from_sounding(written, sounding) == shift
    return written is None and sounding is None


def _read() -> tuple[dict, list[str], bool]:
    """(usable entries, what is wrong with the rest, whether the file itself is unreadable).
    A damaged entry counts as unmeasured, so it is probed again, never trusted (X1 C18)."""
    path = cache_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except FileNotFoundError:
        return {}, [], False
    except (ValueError, OSError) as exc:
        return {}, [f"{path} is unreadable ({exc}); the octaves in it are measured again"], True
    good = {k: v for k, v in data.items() if _usable(v)}
    bad = sorted(set(data) - set(good))
    return good, ([f"{path}: bad entries for {', '.join(bad)}; measured again when used"]
                  if bad else []), False


def cache_problems() -> list[str]:
    """Warnings about the cached measurements (none when the file is sound)."""
    return _read()[1]


def save(sound: str, shift: int, written: int, sounding: float) -> None:
    from cli_anything.logic_pro.core.session import _atomic_save_json, _file_lock
    path = cache_path()
    with _file_lock(path):       # read and write as one step: a second writer waits (X1 C18)
        data, _problems, unreadable = _read()
        if unreadable:
            path.rename(path.with_name(f"{path.name}.corrupt-{int(time.time())}"))
        data[sound] = {"shift": int(shift), "written": written, "sounding": sounding,
                       "measured": time.strftime("%Y-%m-%d")}
        _atomic_save_json(path, data, indent=1, sort_keys=True)


def known_shift(sound: str) -> int | None:
    """Semitones ``sound`` plays from its written notes: the measured table, else the cache."""
    from cli_anything.logic_pro.core import song
    if sound in song.SOUNDING_SHIFT:
        return song.SOUNDING_SHIFT[sound]
    entry = _read()[0].get(sound)
    return None if entry is None else int(entry["shift"])


def shift_from_sounding(written: int, sounding: float) -> int:
    return 12 * round((sounding - written) / 12)


class ProbeCleanupError(RuntimeError):
    """The scratch project could not be closed: Logic's state is unknown, so nothing goes on."""


def prepare(spec: dict, measure, known=known_shift) -> list[str]:
    """Probe (``measure(sound, role)``) each melodic part's unmeasured first sound, then set
    ``transpose`` where its shift differs from its role's norm. Parts with a ``transpose`` are
    the spec's decision and left alone. A failed probe is a warning: the part keeps the norm.
    Returns warnings naming each transposed or unmeasured part."""
    from cli_anything.logic_pro.core import song
    warnings = cache_problems()
    for part in spec["parts"]:
        role = part.get("role")
        if role not in song.ROLE_SHIFT or "transpose" in part:
            continue
        first = song._sounds(part)[0]
        if known(first) is None:
            from cli_anything.logic_pro.utils import macos_bridge as bridge
            try:
                measure(first, role)
            except (ProbeCleanupError, *bridge.SAFETY_ERRORS):
                raise                  # Logic is not in a state to go on (X1 C7)
            except Exception as exc:   # the build goes on with the norm; verify still checks
                warnings.append(f"{part['name']}: {first}'s octave could not be measured "
                                f"({type(exc).__name__}: {exc}); written for the {role} norm")
                continue
        shift = known(first)
        norm = song.ROLE_SHIFT[role]
        if shift is not None and shift != norm:
            part["transpose"] = norm - shift
            warnings.append(f"{part['name']}: {first} sounds {shift:+d} semitones from its "
                            f"written notes (the {role} norm is {norm:+d}); transposed "
                            f"{part['transpose']:+d}")
    return warnings


def measure(session, sound: str, role: str, timeout: float = 120.0) -> dict:
    """Play four notes of ``sound`` in a scratch project, measure where they sound, cache it.
    Needs Logic with no document open."""
    import mido
    from cli_anything.logic_pro.core import analysis, audio, library
    from cli_anything.logic_pro.core import midi as midi_mod
    from cli_anything.logic_pro.core import project as project_mod
    from cli_anything.logic_pro.utils import macos_bridge as bridge

    if project_mod.list_documents():
        raise RuntimeError("Close the open Logic project(s) first: the sound is measured in a "
                           "scratch project")
    written = PROBE_NOTE.get(role, PROBE_DEFAULT)
    slug = re.sub(r"[^a-z0-9]+", "-", sound.lower()).strip("-")
    work = cache_path().parent / "octave" / f"{slug}-{time.strftime('%Y%m%d-%H%M%S')}"
    work.mkdir(parents=True, exist_ok=True)
    mf = mido.MidiFile(type=1, ticks_per_beat=480)
    tempo = mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(PROBE_TEMPO))])
    track = mido.MidiTrack([mido.MetaMessage("track_name", name="Probe")])
    now = 0
    for start in PROBE_STARTS:
        on = int(start * 480)
        track += [mido.Message("note_on", note=written, velocity=100, time=on - now),
                  mido.Message("note_off", note=written, velocity=0, time=480)]
        now = on + 480
    mf.tracks += [tempo, track]
    mf.save(work / "probe.mid")
    t0 = time.monotonic()
    midi_mod.import_midi(session, str(work / "probe.mid"), new_project=True)
    try:
        project_mod.save_project(session, str(work / "probe.logicx"))
        number = bridge.logic_track_headers()[0]["index"]
        library.load_sound(session, sound, number)
        project_mod.save_project(session)
        stems = audio.export_stems(session, str(work / "stems"), timeout=timeout, expected=1)
    finally:
        try:
            project_mod.close_project(session, discard=True, path=str(work / "probe.logicx"))
        except Exception as exc:
            raise ProbeCleanupError(f"the scratch project for {sound} could not be closed "
                                    f"({type(exc).__name__}: {exc}); stopping") from exc
    stem = stems["stems"][0]
    au = analysis.load_audio(stem)
    seconds = 60.0 / PROBE_TEMPO
    sounding = analysis._sounding_note(au.samples, au.sr, {s * seconds: [written] for s in PROBE_STARTS})
    if sounding is None:
        # nothing cached (X1 C14): a guess here would be reused by every later song
        raise RuntimeError(f"{sound}: its octave could not be measured: the probe notes in "
                           f"{stem} were silent, off the written pitch, or disagreed on the "
                           "octave")
    shift = shift_from_sounding(written, sounding)
    save(sound, shift, written, sounding)
    return {"sound": sound, "role": role, "written": written, "sounding": sounding,
            "shift": shift, "stem": stem, "seconds": round(time.monotonic() - t0, 1)}
