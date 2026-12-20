"""D6 probe 3 (2026-12-12), 120 BPM: CC74 on every genre chord sound.

Each track: a D minor chord every beat for 40 beats; beats 0-8 without CC (the patch's own
sound), then CC74 0 -> 127 in 16th steps over beats 8-40. The analysis gives each sound's
response (centroid at CC74 0 vs 127) and its home value (the CC74 whose centroid matches beats
0-8). Run with Logic open and no document: python3 probe3.py OUT_DIR BATCH (0-3)
"""
import json
import sys
import time
from pathlib import Path

import mido

TEMPO = 120.0
PPQ = 480
CHORD = [50, 57, 62, 65]
RAMP_START, RAMP_BEATS = 8, 32
BATCH = 15


def sounds() -> list[str]:
    from cli_anything.logic_pro.core import genres, song
    s = set()
    for p in genres.all_profiles():
        for k, v in p["parts"].items():
            if k in song.CHORD_PARTS or k == "fx":
                s.update(v if isinstance(v, list) else [v])
    return sorted(s)


def t(beat: float) -> int:
    return round(beat * PPQ)


def build(path: str, names: list[str]) -> None:
    mf = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    cond = mido.MidiTrack()
    cond.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0))
    cond.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(TEMPO), time=0))
    cond.append(mido.MetaMessage("end_of_track", time=t(44)))
    mf.tracks.append(cond)
    channels = [c for c in range(16) if c != 9]
    for name, ch in zip(names, channels):
        ev = []
        for b in range(RAMP_START + RAMP_BEATS):
            for p in CHORD:
                ev += [(t(b), mido.Message("note_on", channel=ch, note=p, velocity=90)),
                       (t(b + 0.95), mido.Message("note_off", channel=ch, note=p, velocity=0))]
        for k in range(RAMP_BEATS * 4):
            ev.append((t(RAMP_START + k * 0.25),
                       mido.Message("control_change", channel=ch, control=74,
                                    value=round(127 * k / (RAMP_BEATS * 4 - 1)))))
        tr = mido.MidiTrack()
        tr.append(mido.MetaMessage("track_name", name=name, time=0))
        tr.append(mido.Message("program_change", channel=ch, program=0, time=0))  # hazard 13
        now = 0
        for at, msg in sorted(ev, key=lambda e: (e[0], e[1].type == "note_on")):
            tr.append(msg.copy(time=at - now))
            now = at
        tr.append(mido.MetaMessage("end_of_track", time=0))
        mf.tracks.append(tr)
    mf.save(path)


def main(out_dir: str, batch: int) -> None:
    from cli_anything.logic_pro.core import audio, library, midi, project
    from cli_anything.logic_pro.core.session import Session
    from cli_anything.logic_pro.utils import macos_bridge as bridge

    names = sounds()[batch * BATCH:(batch + 1) * BATCH]
    out = Path(out_dir) / f"batch{batch}"
    out.mkdir(parents=True, exist_ok=True)
    session = Session(None)
    mid = str(out / "probe3.mid")
    build(mid, names)
    loaded = []

    def headers():   # Logic may be busy for minutes (hazard 13): wait for it
        for _ in range(60):
            try:
                return bridge.logic_track_headers()
            except Exception:
                time.sleep(10)
        return bridge.logic_track_headers()

    if not project.list_documents():
        midi.import_midi(session, mid, new_project=True)
        project.save_project(session, str(out / f"probe3-{batch}.logicx"))
    for i, name in enumerate(names, 1):
        for attempt in range(2):
            number = headers()[i - 1]["index"]
            try:
                library.load_sound(session, name, number)
                loaded.append(name)
                break
            except Exception as exc:   # busy or an incomplete patch: retry once, then note it
                if attempt:
                    loaded.append(f"FAILED {name}: {exc}")
                time.sleep(10)
        print("loaded", loaded[-1], flush=True)
    project.save_project(session)
    audio.export_stems(session, str(out / "stems"), expected=len(names))
    (out / "log.json").write_text(json.dumps({"names": names, "loaded": loaded}, indent=2))
    project.close_project(session, False)
    time.sleep(3)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
