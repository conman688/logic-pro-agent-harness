"""D6 probe (2026-12-12): transition FX patches and filter CCs on Logic 12.4.

Questions:
1. FX patches (risers, cymbal swell): how does each one's level move over a held note of
   1, 2, 4 and 8 bars at 88 BPM? Does it rise to the note-off (so a note ending on the hook
   downbeat peaks there at any tempo)? How long is the tail after note-off?
2. Filter sweeps: do the genre pad/keys patches answer CC74 or CC1 (mod wheel) from an
   imported region? (spectral centroid over an 8-bar 0->127 ramp vs the same part without CC)

Run with Logic open and no document: python3 probe.py OUT_DIR
"""
import json
import sys
import time
from pathlib import Path

import mido

TEMPO = 88.0
PPQ = 480
FX = ["Cymbal Swell", "Noise Sweep", "Forever Riser", "Rise Above", "Gritty Riser", "Zippy Build-Up"]
CC_PATCHES = ["Classic Analog Pad", "House Chords", "Deep Techno Chords"]
HOLDS = [(2, 1), (5, 2), (9, 4), (15, 8)]   # (start bar, bars held)
CHORD = [50, 57, 62, 65]                    # D minor, D3 A3 D4 F4


def t(beat: float) -> int:
    return round(beat * PPQ)


def track(name: str, events: list[tuple[int, mido.Message]]) -> mido.MidiTrack:
    tr = mido.MidiTrack()
    tr.append(mido.MetaMessage("track_name", name=name, time=0))
    now = 0
    for at, msg in sorted(events, key=lambda e: (e[0], e[1].type == "note_on")):
        tr.append(msg.copy(time=at - now))
        now = at
    tr.append(mido.MetaMessage("end_of_track", time=0))
    return tr


def build(path: str) -> list[str]:
    mf = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    cond = mido.MidiTrack()
    cond.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0))
    cond.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(TEMPO), time=0))
    cond.append(mido.MetaMessage("end_of_track", time=t(24 * 4)))
    mf.tracks.append(cond)
    names = []
    ch = 0
    for name in FX:
        ev = []
        for bar, held in HOLDS:
            on, off = (bar - 1) * 4.0, (bar - 1 + held) * 4.0
            ev += [(t(on), mido.Message("note_on", channel=ch, note=60, velocity=100)),
                   (t(off), mido.Message("note_off", channel=ch, note=60, velocity=0))]
        mf.tracks.append(track(name, ev))
        names.append(name)
        ch += 1
    for patch in CC_PATCHES:
        for cc in (74, 1, None):
            ev = []
            for bar in range(8):
                for p in CHORD:
                    ev += [(t(bar * 4.0), mido.Message("note_on", channel=ch, note=p, velocity=90)),
                           (t(bar * 4.0 + 3.9), mido.Message("note_off", channel=ch, note=p, velocity=0))]
            if cc is not None:
                ev.append((0, mido.Message("control_change", channel=ch, control=cc, value=0)))
                for k in range(1, 8 * 16 + 1):          # 16th steps, 0 -> 127 over 8 bars
                    ev.append((t(k * 0.25), mido.Message("control_change", channel=ch, control=cc,
                                                          value=min(127, round(127 * k / 128)))))
                ev.append((t(8 * 4.0 + 1), mido.Message("control_change", channel=ch, control=cc,
                                                         value=0)))
            mf.tracks.append(track(f"{patch} cc{cc or 'none'}", ev))
            names.append(patch)
            ch += 1
            if ch == 9:
                ch = 10
    mf.save(path)
    return names


def main(out_dir: str) -> None:
    from cli_anything.logic_pro.core import audio, library, midi, project
    from cli_anything.logic_pro.core.session import Session
    from cli_anything.logic_pro.utils import macos_bridge as bridge

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    session = Session(None)
    mid = str(out / "d6-probe.mid")
    names = build(mid)
    log = {"names": names, "steps": []}

    def step(label, fn, *a, **kw):
        t0 = time.monotonic()
        r = fn(*a, **kw)
        log["steps"].append({"step": label, "seconds": round(time.monotonic() - t0, 1)})
        print(label, round(time.monotonic() - t0, 1), flush=True)
        return r

    if not project.list_documents():   # an earlier run may have timed out while Alchemy loaded
        step("import", midi.import_midi, session, mid, new_project=True)
    step("save", project.save_project, session, str(out / "d6-probe.logicx"))
    for i, name in enumerate(names, 1):
        number = bridge.logic_track_headers()[i - 1]["index"]
        r = step(f"load {name} on {number}", library.load_sound, session, name, number)
        log.setdefault("loaded", []).append(r.get("loaded"))
    step("save", project.save_project, session)
    step("stems", audio.export_stems, session, str(out / "stems"), expected=len(names))
    (out / "log.json").write_text(json.dumps(log, indent=2))


if __name__ == "__main__":
    main(sys.argv[1])
