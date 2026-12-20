"""D6 probe 2 (2026-12-12), 128 BPM: is Cymbal Swell's peak tempo-synced (2 beats at 88 BPM in
probe 1)? Do CC11 and pitch bend work on Alchemy FX patches? Which genre keys answer CC74?

Run with Logic open and no document: python3 probe2.py OUT_DIR
"""
import json
import sys
import time
from pathlib import Path

import mido

TEMPO = 128.0
PPQ = 480
CHORD = [50, 57, 62, 65]
KEYS = ["Mellow Vibe Piano", "Pop Producer Keys", "Dark Lo-Fi Piano", "Classic Suitcase Mk IV",
        "Worn Tape Piano", "Classic House Organ", "Anthemic Lead", "Dusty Strings"]


def t(beat: float) -> int:
    return round(beat * PPQ)


def on_off(ch, start, length, pitches=(60,), vel=100):
    return [ev for p in pitches for ev in
            ((t(start), mido.Message("note_on", channel=ch, note=p, velocity=vel)),
             (t(start + length), mido.Message("note_off", channel=ch, note=p, velocity=0)))]


def ramp(ch, kind, start, beats, lo=0, hi=127):
    out = []
    for k in range(int(beats * 4) + 1):                     # 16th steps
        v = round(lo + (hi - lo) * k / (beats * 4))
        msg = (mido.Message("pitchwheel", channel=ch, pitch=min(8191, v)) if kind == "bend" else
               mido.Message("control_change", channel=ch, control=kind, value=v))
        out.append((t(start + k * 0.25), msg))
    reset = (mido.Message("pitchwheel", channel=ch, pitch=0) if kind == "bend" else
             mido.Message("control_change", channel=ch, control=kind,
                          value=64 if kind == 74 else 127 if kind == 11 else 0))
    out.append((t(start + beats + 2), reset))
    return out


def tracks() -> list[tuple[str, str, list]]:
    """(track name, sound, events) with channel filled in later."""
    spec = [
        ("Cymbal Swell", "Cymbal Swell",
         lambda ch: on_off(ch, 4, 4) + on_off(ch, 16, 8) + on_off(ch, 32, 0.125) + on_off(ch, 40, 1)),
        ("Noise Sweep", "Noise Sweep", lambda ch: on_off(ch, 4, 4) + on_off(ch, 16, 8)),
        ("Zippy cc11", "Zippy Build-Up", lambda ch: on_off(ch, 0, 16) + ramp(ch, 11, 0, 16)),
        ("Zippy cc74", "Zippy Build-Up", lambda ch: on_off(ch, 0, 16) + ramp(ch, 74, 0, 16)),
        ("Zippy bend", "Zippy Build-Up", lambda ch: on_off(ch, 0, 16) + ramp(ch, "bend", 0, 16, 0, 8191)),
        ("Pad cc11", "Classic Analog Pad",
         lambda ch: sum((on_off(ch, b * 4, 3.9, CHORD, 90) for b in range(8)), []) + ramp(ch, 11, 0, 32)),
        ("Forever cc74", "Forever Riser", lambda ch: on_off(ch, 0, 16) + ramp(ch, 74, 0, 16)),
    ]
    spec += [(f"{k} cc74", k, lambda ch: sum((on_off(ch, b * 4, 3.9, CHORD, 90) for b in range(8)), [])
              + ramp(ch, 74, 0, 32)) for k in KEYS]
    return spec


def build(path: str) -> list[str]:
    mf = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    cond = mido.MidiTrack()
    cond.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0))
    cond.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(TEMPO), time=0))
    cond.append(mido.MetaMessage("end_of_track", time=t(16 * 4)))
    mf.tracks.append(cond)
    sounds = []
    channels = [c for c in range(16) if c != 9]
    for (name, sound, make), ch in zip(tracks(), channels):
        tr = mido.MidiTrack()
        tr.append(mido.MetaMessage("track_name", name=name, time=0))
        tr.append(mido.Message("program_change", channel=ch, program=0, time=0))  # hazard 13
        now = 0
        for at, msg in sorted(make(ch), key=lambda e: (e[0], e[1].type == "note_on")):
            tr.append(msg.copy(time=at - now))
            now = at
        tr.append(mido.MetaMessage("end_of_track", time=0))
        mf.tracks.append(tr)
        sounds.append(sound)
    mf.save(path)
    return sounds


def main(out_dir: str) -> None:
    from cli_anything.logic_pro.core import audio, library, midi, project
    from cli_anything.logic_pro.core.session import Session
    from cli_anything.logic_pro.utils import macos_bridge as bridge

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    session = Session(None)
    mid = str(out / "d6-probe2.mid")
    sounds = build(mid)
    log = {"sounds": sounds, "names": [n for n, _, _ in tracks()], "steps": []}

    def step(label, fn, *a, **kw):
        t0 = time.monotonic()
        r = fn(*a, **kw)
        print(label, round(time.monotonic() - t0, 1), flush=True)
        return r

    if not project.list_documents():
        step("import", midi.import_midi, session, mid, new_project=True)
    step("save", project.save_project, session, str(out / "d6-probe2.logicx"))
    for i, name in enumerate(sounds, 1):
        number = bridge.logic_track_headers()[i - 1]["index"]
        step(f"load {name} on {number}", library.load_sound, session, name, number)
    step("save", project.save_project, session)
    step("stems", audio.export_stems, session, str(out / "stems"), expected=len(sounds))
    (out / "log.json").write_text(json.dumps(log, indent=2))


if __name__ == "__main__":
    main(sys.argv[1])
