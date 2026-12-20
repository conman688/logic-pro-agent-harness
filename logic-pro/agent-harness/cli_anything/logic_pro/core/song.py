"""C6: brief -> song.yaml -> a Logic project, a bounce and a verify report.

``brief("dusty boom-bap, 88, G minor")`` fills a song spec from the genre profile (C5): tempo,
key, swing, a progression from the bank, sections from the profile's arrangement, the first
installed and complete kit/patch per part (with fallbacks), and one Apple Loop in the song's key.

``render(spec)`` writes the parts as one type-1 MIDI file, fully reproducible for a seed:
drums from the genre's groove (16-step templates, a fill on each section's last bar), bass on
the chord roots in the genre's rhythm, keys as voice-led chords in the genre's rhythm. Each part
plays only in its sections.

``build(session, spec, out)`` drives Logic: import the MIDI as a new project, save it, load each
part's sound (C2), place the loop (C3), set the mix faders as a Mackie Control (D0), save, then
``audio verify`` every part (0.1), bounce the song (1.6), read the saved project back (D4) and
write ``report.json``. D6: the MIDI has one marker per section (read back from Logic's MIDI
export), transitions into lift sections (hook, chorus, drop), and the report measures each
section's level in the bounce (``energy``: the rise into every lift).
"""

from __future__ import annotations

import dataclasses
import json
import math
import os
import random
import re
import time
import zlib
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import yaml

from cli_anything.logic_pro.core import theory
from cli_anything.logic_pro.core.midi import Bend, Control, Note, build_midi, chord_to_midi, inspect_midi

STEPS = 16                      # grid steps per 4/4 bar (1/16 notes)
STEP = 0.25                     # beats per step
VEL = {"X": 112, "x": 92, "g": 44}
DRUM = {"kick": 36, "snare": 38, "clap": 39, "rim": 37, "hat": 42, "ohat": 46, "tom": 45}
HAT_PITCHES = (42, 44, 46)
SNARE_PITCHES = (37, 38, 39, 40)
KICK_PITCHES = (35, 36)


class Kit(NamedTuple):
    """The pads a drum kit plays each role on (X3). The default is General MIDI's; a kit with a
    pad map has its own: Platinum Cuts plays "Kick 2" on 53, GM's ride bell."""
    kick: frozenset = frozenset(KICK_PITCHES)
    snare: frozenset = frozenset(SNARE_PITCHES)
    hat: frozenset = frozenset(HAT_PITCHES)


GM_KIT = Kit()
# D6 sections and transitions: a lift section is where the song peaks. The bar before one is a
# build (snare 8ths then 16ths, crescendo, no hats); other sections play at QUIET_VELOCITY and
# their bass at QUIET_BASS_GATE of its note lengths (measured on Logic 12.4: kits and bass
# patches hardly follow velocity, so the bass opening up is what makes the hook louder); chord
# parts double their top voice an octave up in lifts. Before a drop everything stops for the
# last half beat (the cut). With a rhythm section (H4) each lift opens with a crash on its kick:
# verify cannot isolate a cymbal that only plays with a kick and says "inconclusive"; the music
# is not changed for the check.
LIFT_SECTIONS = ("hook", "chorus", "drop")
# Headroom: St Out goes to HEADROOM_DB before the bounce. Measured 2026-12-11: song bounces peaked
# at -3.7 to 0.0 dBFS (rnb's Drummer kit clipped) with every fader at the genre's level, so the
# mix itself leaves none; 1.7 mastering brings the level back up to a target.
HEADROOM_DB = -6.0
QUIET_VELOCITY = 0.8
QUIET_BASS_GATE = 0.5
BASS_MIN_BEATS = 0.5   # a quiet bass note is never cut below this (verify needs ~180 ms)
CUT_BEATS = 0.5
ROLES = ("drums", "bass", "keys", "motif", "counter", "pad", "fx")
# H2: parts beyond one Keys track, for profiles that list them under `layers` (hip hop and R&B):
# a motif (2-bar ostinato, bell/pluck/piano, above the chords), a counter-melody that answers in
# the gaps a vocal leaves (beats 3-4 of every second bar), and a pad for width in lifts.
LAYER_ROLES = ("motif", "counter", "pad")
LAYER_PARTS = {"motif": ("motif", "pluck", "lead"), "counter": ("counter", "lead", "strings"),
               "pad": ("pad", "strings")}       # profile parts each layer takes its sounds from
LAYER_MIX = {"motif": -9, "counter": -10, "pad": -12}
VERSE_TOP = 72                  # C5: chords stay under the vocal outside lifts when layers play
MOTIF_LOW = 72                  # motif from about C5 up an octave and a 4th
COUNTER_RANGE = (62, 79)        # D4..G5
PAD_RANGE = (50, 74)            # D3..D5, open voicing
# 2-bar motif rhythms (32 steps of 1/16; "x" = a note held to the next one, max 2 beats)
MOTIF_RHYTHMS = ("x..x..x...x.....x..x..x...x.x...",
                 "x.x...x.x...x...x.x...x.x.......",
                 "x...x..x..x.....x...x..x..x.x...",
                 "x..x...x..x..x..x..x...x........")
# scale degrees (0 = tonic, 7 = the octave) a motif cycles through: tonic-triad tones plus a step
MOTIF_SHAPES = ((4, 2, 0, 2), (7, 4, 2, 4), (2, 4, 0), (4, 7, 6, 4), (0, 2, 4, 2))
# counter-melody answers: (start beat in the bar, length) for a 2-4 note reply
COUNTER_RHYTHMS = (((2.5, 0.5), (3.0, 0.5), (3.5, 0.5)),
                   ((3.0, 0.25), (3.25, 0.25), (3.5, 0.5)),
                   ((2.0, 0.5), (2.5, 0.5), (3.0, 1.0)),
                   ((2.5, 0.5), (3.5, 0.5)))
# H5b: ``phrasing: answer`` has the motif let go this long before the counter's reply, so the two
# take turns; ``layered`` (and a song without the choice) lets it ring through. Every one of the
# 28 replies in five seeds' hooks began under a held motif note (2026-12-19)
PHRASINGS = ("answer", "layered")
# Only a motif that holds its notes shows it: Answer Late (2026-12-19) on Glass Bells, which decay
# by themselves and leave a tail, was 1-4 dB lower under the replies, and a CC11 fade did not help
ANSWER_RELEASE = 0.125
VOICINGS = ("close", "open")    # chord voicing styles (E1): within an octave, or spread wider
CHORD_PARTS = ("keys", "pad", "pluck", "strings", "guitar", "lead")   # profile parts that can play chords
BASS_RANGE = (36, 47)           # C2..B2 written; a normal bass patch sounds an octave lower
# Semitones a bass patch sounds from the written note, measured on Logic 12.4 (2026-12-09:
# written C3 and G3, the stems' fundamentals; LOGIC.md "Brief to track"). Most bass patches
# sound an octave down (the bass-clef convention, ROLE_SHIFT); these sound two octaves down,
# so written C2 came out at 16 Hz. A part whose first sound differs from its role's norm gets
# `transpose` = norm - shift. Unlisted sounds are taken as the norm.
ROLE_SHIFT = {"bass": -12, "keys": 0, "motif": 0, "counter": 0, "pad": 0}
SOUNDING_SHIFT: dict[str, int] = {
    "Vintage Soul": -12, "Solid Soul Electric Bass": -12, "Simple Foundation": -12,
    "Acid House Bass": -12, "Retro Crunch": -12, "Punchy Bottom": -12, "Contemporary Soul": -12,
    "808 Bass": -24, "Deep 808 Bass": -24, "Chrome 808 Bass": -24, "Classic Slap House Bass": -24,
    "Deep Techno FM Bass": -24, "Big Stadium Bass": -24, "Dark Drone Bass": -24,
    "Deep Groove Synth Bass": -24,   # D18 "Two Step Lights" stem, 2026-12-11: -23.8 st on 12 notes
    # "Hold On To Me" stem, 2026-12-16: harmonics 0.95 at -24, 0.33 as written; C2 sounded ~16 Hz
    "Agile Synth Bass": -24,
    # pads (H2 pad layer, norm 0): "High Ground" stem, 2026-12-14, 72 chords judged 1 octave down
    "Cinematic Suspense": -12,
    # c6 trap stem, full suite 2026-12-15: 24 chords fit 1 octave down (harmonics 0.63,
    # fundamental 0.49; as written 0.12)
    "Dark Abyss": -12,
}
VOICE_LOW, VOICE_TOP = theory.VOICE_RANGE   # chord voicings between G3 and F5
DEFAULT_PLAY = {"intro": ["keys", "motif"], "verse": ["drums", "bass", "keys", "motif", "counter"],
                "hook": ["drums", "bass", "keys", "motif", "counter", "pad"],
                "chorus": ["drums", "bass", "keys", "motif", "counter", "pad"],
                "drop": ["drums", "bass", "keys", "motif", "counter", "pad"],
                "bridge": ["bass", "keys", "counter", "pad"],
                "breakdown": ["keys", "pad"], "build": ["drums", "keys"],
                "outro": ["drums", "keys", "motif"],
                # H1: the pre-chorus drops the bass so the hook's low end lands heavier
                "pre": ["drums", "keys", "counter"]}
SHORT_ARRANGEMENT = [{"section": "intro", "bars": 4}, {"section": "verse", "bars": 8},
                     {"section": "hook", "bars": 8}, {"section": "outro", "bars": 4}]
FALLBACK_PROGRESSION = {"minor": "i7 iv7 VImaj7 V7", "major": "I V vi IV"}
# D6 transitions: "fx" parts that lead into every lift section (hook, chorus, drop) entered from a
# section that is not one. Each is its own instrument track, named FX_PREFIX + part name in the
# MIDI so verify checks it as an effect (it rises into the lift), not by pitch. Measured on Logic
# 12.4, 2026-12-12 (LOGIC.md "Transitions"):
# - swell (reverse cymbal): "Cymbal Swell" and "Noise Sweep" peak 2.00 beats after note-on at 88
#   and at 128 BPM (tempo-synced), so the note starts SWELL_BEATS before the downbeat. A note
#   shorter than the swell peaks 15 dB lower: it is held to the downbeat.
# - riser: the riser patches keep a flat level (their rise is in pitch and brightness, at their own
#   rate), so the harness makes the rise: one note held over the build with CC11 0 -> 127 (expression,
#   +18-22 dB on Alchemy patches) and CC74 (brightness) ramps in 16th steps.
# - sweep: a pad plays the progression's chords over the build while CC74 opens its filter from 0
#   to the patch's home value (CC74_HOME: the value that sounds like the patch with no CC) and
#   CC11 brings it in. Only sounds measured to answer CC74 (pianos, organs, Alchemy strings do not).
# FX parts play through the cut before a drop and are not humanized (the timing is the effect).
FX_ROLE = "fx"
FX_PREFIX = "FX - "
TRANSITIONS = ("swell", "riser", "sweep")
TRANSITION_SOUNDS = {"swell": ["Cymbal Swell", "Noise Sweep"],
                     "riser": ["Zippy Build-Up", "Forever Riser"]}
FX_PITCH = 60
FX_VELOCITY = 100
SWELL_BEATS = 2.0
BUILD_BARS = 2                 # riser and sweep length, capped by the section before the lift
RISE_CC11 = (0, 127)   # Rise Line: 40 -> 127 gave only ~5 dB; 0 -> 127 gives 18-22 dB
RISER_CC74 = (16, 127)
REPORT_CHECK_KEYS = ("reason", "note", "notes", "min_rise_db", "min_ratio", "end_level_db",
                     "silent_notes", "missing_notes")   # kept in report.json
FX_LEVEL_DB = -8.0             # fader for fx parts (their stems peak near -23 dBFS pre-fader)
# Sounds a sweep may use, with the CC74 value whose sound matches the patch without CC (its
# home). Measured 2026-12-12 (dev/d6_probe): probe 3 struck a chord every beat at 120 BPM under a
# 0 -> 127 ramp for all 59 genre chord sounds; kept: home >= 32 and >= 2x brighter at home than at
# CC74 0. Probe 1 (bar-long chords, 88 BPM) adds the slow or rhythmic patches that per-beat
# strikes understate (Classic Analog Pad 256 -> 795 Hz, House Chords 196 -> ~1,500 Hz).
CC74_HOME: dict[str, int] = {
    "80s Pop Synth Brass": 64, "Anthemic Lead": 64, "Authentic Strings": 64, "Bleepy Lead": 96,
    "Classic Analog Pad": 64, "Classic House Organ": 64, "Classic Rave Chord": 112, "Comfort": 96,
    "Dark Edge Lead": 104, "Deep Techno Chords": 64, "House Arp Plucks": 56, "House Chords": 64,
    "Main Room Pluck Lead": 64, "Way To Live Strings": 60}
SWEEP_PARTS = ("pad", "keys", "strings", "pluck", "lead", "guitar")   # a sweep's sound, in this order

# Drum grooves (the "grid" source): one 16-step string per bar, a list = bars in turn (up to 4,
# so every groove varies inside 4 bars). X accent, x hit, g ghost, r = two 1/32 hits, t = three
# 1/48 hits (a triplet roll), . rest. The rows are the full (hook) groove; quiet sections thin
# them (``section_feel``). Hats/claps never on every kick, so verify can isolate them.
GROOVES: dict[str, dict[str, list[str]]] = {
    "boom-bap": {"kick": ["X.....x...X.....", "X.........x..x..", "X.....x...X.....", "X......x..x..x.x"],
                 "snare": ["....X.......X...", "....X..g....X...", "....X.......X..g", "....X..g....X.g."],
                 "hat": ["x.x.x.x.x.x.x.xg", "x.x.x.x.x.x.x.x.", "x.x.x.x.x.x.x.xg", "x.x.x.x.x.x.x..."],
                 "ohat": ["................", "................", "................", "..............x."]},
    "lo-fi": {"kick": ["X......x..x.....", "X.......x.......", "X......x..x.....", "X.......x..x...."],
              "snare": ["....X.......X...", "....X.......X..g", "....X.......X...", "....X..g....X.g."],
              "hat": ["x.g.x.g.x.g.x.g.", "x.g.x.g.x.g.x.g.", "x.g.x.g.x.g.x.g.", "x.g.x.g.x.g.x..."],
              "ohat": ["................", "................", "................", "..............x."]},
    "trap": {"kick": ["X......X..X.....", "X.....X.......X.", "X......X..X.....", "X.....X...X..X.."],
             "clap": ["........X.......", "........X.......", "........X.......", "........X.....x."],
             "hat": ["x.x.x.x.x.x.x.x.", "x.x.x.x.x.xxrrrr", "x.x.x.x.xxx.x.x.", "x.x.x.x.x.x.tttt"]},
    "house": {"kick": ["X...X...X...X..."], "clap": ["....X.......X..."],
              "hat": ["..xg..xg..xg..xg", "..xg..xg..xg..xg", "..xg..xg..xg..xg", "..xg..xg..xg...."],
              "ohat": ["................", "................", "................", "..............x."]},
    "techno": {"kick": ["X...X...X...X..."], "clap": ["....x.......x..."],
               "hat": ["..X..gX...X..gX.", "..X...X...X.x.X.", "..X..gX...X..gX.", "..X.g.X.g.X.xgX."]},
    "reggaeton": {"kick": ["X...X...X...X...", "X...X...X...X...", "X...X...X...X...", "X...X...X...X.X."],
                  "snare": ["...x..x....x..x.", "...x..x....x..x.", "...x..x....x..x.", "...x..x....x.xx."],
                  "hat": ["x.xgx.x.x.xgx.x.", "x.x.x.x.x.x.x.x.", "x.xgx.x.x.xgx.x.", "x.x.x.x.x.x.x.xg"]},
    "pop": {"kick": ["X.....x.X.......", "X.....x.X.x.....", "X.....x.X.......", "X.....x.X...x.x."],
            "snare": ["....X.......X...", "....X.......X...", "....X.......X...", "....X.......X.gg"],
            "hat": ["x.x.x.x.x.x.x.xg", "x.x.x.x.x.x.x...", "x.x.x.xgx.x.x.xg", "x.x.x.x.x.x.x..."],
            "ohat": ["................", "..............x.", "................", "..............x."]},
    "rock": {"kick": ["X.....x.X.x.....", "X.....x.X.x...x.", "X.....x.X.x.....", "X.....x.X.x.x..."],
             "snare": ["....X.......X...", "....X.......X...", "....X.......X...", "....X.......XgXX"],
             "hat": ["X.x.X.x.X.x.X.xg", "X.x.X.x.X.x.X...", "X.x.X.xgX.x.X.xg", "X.x.X.x.X.x....."],
             "ohat": ["................", "..............x.", "................", "............x..."]},
    "rnb": {"kick": ["X.......x..x....", "X......x.x......", "X.......x..x....", "X......x.x....x."],
            "snare": ["....X.......X...", "....X.......X..g", "....X..g....X...", "....X.......X.g."],
            "hat": ["x.g.x.g.x.g.x.g.", "x.g.x.g.x.g.x.x.", "x.g.x.g.x.g.x.g.", "x.g.x.g.x.g.x..."],
            "ohat": ["................", "................", "................", "..............x."]},
    "cinematic": {"kick": ["X.......x.......", "X.....x.........", "X.......x.......", "X.....x...x....."],
                  "snare": ["........X.......", "........X.......", "........X.......", "........X......."],
                  "hat": ["..x..gx...x..gx.", "..x...x...x...x.", "..x..gx...x..gx.", "..x...x........."],
                  "tom": ["................", "...........x.xx.", "................", "................"]},
    # D18 grids
    "uk-garage": {"kick": ["X.........X.....", "X.........x..x..", "X.........X.....", "X......x..x....."],
                  "snare": ["....X.......X...", "....X.......X...", "....X.......X..g", "....X..g....X..."],
                  "hat": ["..x.g.x...x.g.x.", "..x...x...x.g.x.", "..x.g.x...x.g.x.", "..x.g.x...x.g..."],
                  "ohat": ["................", "................", "................", "..............x."]},
    "drill": {"kick": ["X.........X.....", "..X.......X..X..", "X.........X.....", "..X....X..X....."],
              "snare": ["........X.......", "........X.....x.", "........X.......", "...x....X......."],
              "hat": ["x..x..x.x..x..x.", "x..x..x.x.tt..x.", "x..x..x.x..x..x.", "x..x..x.x..xtttt"]},
    "afrobeats": {"kick": ["X.....X...X.....", "X.....X...X..x..", "X.....X...X.....", "X..x..X...X..x.."],
                  "rim": ["...x..x....x..x.", "...x..x....x..x.", "...x..x....x..x.", "...x..x....x.xx."],
                  "clap": ["....X.......X...", "....X.......X...", "....X.......X...", "....X.......X..."],
                  "hat": ["x.xgx.xgx.xgx.xg", "x.xgx.xgx.xgx.xg", "x.xgx.xgx.xgx.xg", "x.xgx.xgx.xgx..."],
                  "ohat": ["................", "................", "................", "..............x."]},
    "drum-and-bass": {"kick": ["X.........X.....", "X.........X..x..", "X.........X.....", "X.x.......X....."],
                      "snare": ["....X.......X...", "....X..g....X..g", "....X.......X...", "....X..g.g..X.XX"],
                      "hat": ["x.x.x.x.x.x.x.x.", "x.x.x.xgx.x.x.x.", "x.x.x.x.x.x.x.xg", "x.x.x.xgx.x.x.x."]},
    "jersey-club": {"kick": ["X..X..X...X.X...", "X..X..X...X.X.X.", "X..X..X...X.X...", "X.XX.XX.X.XX.XX."],
                    "clap": ["....X.......X...", "....X.......X...", "....X.......X...", "....X.......X..."],
                    "hat": ["..x...x...x...x.", "..x.g.x...x.g.x.", "..x...x...x...x.", "..x.g.x...x.g..."],
                    "ohat": ["................", "................", "................", "..............x."]},
    "dancehall": {"kick": ["X..X....X..X....", "X..X....X..X..X.", "X..X....X..X....", "X..X....X.XX...."],
                  "snare": ["....X.......X...", "....X.......X...", "....X.......X...", "....X.......X.x."],
                  "hat": ["x.xxx.xxx.xxx.xx", "x.x.x.xxx.x.x.xx", "x.xxx.xxx.xxx.xx", "x.x.x.xxx.x.x..."],
                  "ohat": ["................", "................", "................", "..............x."]},
    "neo-soul": {"kick": ["X......x.xX.....", "X.......x..x....", "X......x.xX.....", "X.......x.x..x.."],
                 "snare": ["....X..g....X.g.", "....X.g.....X...", "....X..g....X.g.", "....X..g.g..X..."],
                 "hat": ["x.gxx.g.x.gxx.g.", "x.gxx.g.x.gxx.g.", "x.gxx.g.x.gxx.g.", "x.gxx.g.x.gx...."],
                 "ohat": ["................", "................", "................", "............x..."]},
}
for _g, _rows in GROOVES.items():
    for _piece, _bars in _rows.items():
        if len(_bars) > 4 or any(len(r) != 16 for r in _bars):
            raise ValueError(f"GROOVES[{_g!r}][{_piece!r}]: 1-4 bars of 16 steps")
DRUM_SOURCES = ("grid", "pattern", "drummer")
GHOST_MAX = 50        # a source hit softer than this is a ghost: quiet sections drop it
# Drum feel words in a brief (H3 step 1). hats: sparse = 8ths in lifts, quarters elsewhere;
# busy = 16ths everywhere, the added ones softer than the 8ths (an accent, not a wall).
# backbeat: the snares and claps on beats 2 and 4 moved BACKBEAT_MS late or early; 20 ms is
# inside verify's ONSET_TOL (40 ms), so a moved clap still matches its MIDI.
HAT_FEELS = ("sparse", "busy")
BACKBEAT_FEELS = ("early", "late")
BACKBEAT_MS = 20.0
BUSY_HAT_SHARE = 0.6  # an added 16th hat: this share of the hat before it (at least GHOST_MAX)
DRUM_HUMANIZE_VEL = 6  # drums' seeded velocity jitter (+-), applied after the bar is written
# a 16th between the 8ths stays this far under the 8th before it, so the jitter (+-6 each) can
# never turn the accent round (Codex C8, H3 review: a hook 8th of 44 got a 16th of 50), also
# after a quiet section scales both by QUIET_VELOCITY (Codex C5, H4 review: 42/29 became 34/23,
# then 29/29): 17 scales to 13.6, at least 13 after rounding
BUSY_ACCENT_GAP = math.ceil((2 * DRUM_HUMANIZE_VEL + 1) / QUIET_VELOCITY)
# an 8th with hats between it and the next needs room for the gap above the velocity floor of 1
# (Codex C9, H4 review: an offbeat of 9 over a 16th of 1 played 4 under 5 after the jitter)
BUSY_EIGHTH_MIN = 1 + BUSY_ACCENT_GAP
# H4 one rhythm section (hip hop and R&B profiles: `rhythm_section:` kick | free). Codex's review
# of High Ground (2026-12-15): the 808 covered 30.4 of the hook's 32 beats, kick and 808 came from
# two generators that never saw each other, and all 66 hook hats were velocity 121-127.
RHYTHM_SECTION_BASS = ("kick", "free")   # kick: the bass plays on the kicks, in its own sound
FOLLOWS = ("kick",)
RELEASE_BEATS = 0.25     # the 808 lets go a 16th before each backbeat: the clap lands alone
EIGHT08_MAX_BEATS = 2.0  # and holds half a bar at most (trap: beat 1 rings to just before 3)
EIGHT08_FADE_BEATS = 0.125  # CC11 closes the 808 over its last 32nd (its patch rings ~300 ms)
EIGHT08_FADE_STEPS = 6
# H4 glides (profiles with `glides: true`), probed 2026-12-16: no trap 808 patch glides on
# overlapping notes (no portamento), but pitch bend moves them, by a range per patch (stems, f0
# with a full and a quarter wheel). A glide is a slide into the next 808 note: it starts bent to
# the previous pitch and bends home over GLIDE_BEATS. In lifts, every other bar's last 808 hits
# an octave up (and the next note slides back down).
BEND_RANGE: dict[str, int] = {
    "808 Bass": 2, "808 Mutation Bass": 2, "Crushed 808 Bass": 2,   # full wheel +2.1, -2.0
    "Deep 808 Bass": 12,      # quarter wheel +2.9 semitones; full +11.9
    "Chrome 808 Bass": 48,    # quarter wheel +12.1 semitones
}
GLIDE_MIN_RANGE = 12   # an octave: room for the octave hop and any root move under it
GLIDE_BEATS = 0.25     # a 16th: ~107 ms at 140 BPM
GLIDE_STEPS = 8
GLIDE_GAP = 4.0        # a slide reaches back a bar (the 808 lets go before each clap: Slide Away
                       # chord changes came 2.3-3.2 beats after the last note; 0.5 gave 14 slides)
EIGHTH_HAT_SHARE = 0.8   # rhythm-section hats: the 8ths between the quarters at this share
LIFT_CRASH = 49
ALONE_CRASH_BARS = 4    # drums alone in a lift: a crash this often
ALONE_KICKS = (2.5, 1.5, 3.5)   # ...and one more kick a bar, on the first of these with room
# H4 step 2 (profiles with `hat_rolls: true`): the plan's hat rolls. The Trap Drummer plays 4
# 32nd hats in 8 bars, all at 127 (cache trap-155.json): the rolls come from the plan. A roll
# fills one 8th after the 8th hat it leads from, as 1/32s (3 hits) or a 16th-note triplet (2),
# ramping up into the next hat or down from its own, a step of BUSY_ACCENT_GAP so the ramp
# survives the jitter and a verse's scaling
ROLL_BEATS = 0.5
ROLL_STEPS = (0.125, 1 / 6)
ROLL_LEAD = 0.05   # the 8th hat a roll leads from: as near its 8th as accent_hats reads an 8th
ROLL_RUN = 0.15    # a source hat off the 16th grid this near another hat is a roll (1/32: 0.125
                   # apart, 1/48: 0.083); a swung 16th (boom bap: x.29-x.33) or a late 8th is not
# Beat drops (profiles with `breaks: true`). The user (2026-12-15, after Fast Lane and High
# Ground): "hardly a single break in the beat ... the best parts of hip hop and r&b are when the
# beat drops and comes back strong." Then: "two drops: one after the first main build and a
# second one later in the song (often slightly longer or with a twist)". Drums and bass stop in
# the build bar before the first lift (from beat 3 or 4) and before the last (the whole bar, or
# the kick alone for a bar, then a stop at beat 3); every 8th bar inside a verse or pre breaks;
# keys, pads and the motif play on
STOP_BEATS = (2.0, 3.0)                  # the build plays to here, then nothing until the lift
SECOND_DROPS = ("long", "twist")
BREAK_KINDS = ("drop", "half", "kick")   # no drums or bass / both stop at beat 3 / the kick alone
BREAK_CUT = {"drop": 0.0, "half": 2.0, "kick": 0.0}
BREAK_EVERY = 8
_HAT = r"(?:hi[\s-]?)?hats?"
_BACK = r"(?:claps?|snares?|backbeats?)"
DRUM_FEEL_WORDS = (
    ("hats", "sparse", rf"\b(?:sparse|minimal|few|light|simple|less)\s+{_HAT}\b"),
    ("hats", "busy", rf"\b(?:busy|fast|rolling|rapid|16th|sixteenth|skittering|skippy|more)\s+{_HAT}\b"),
    ("backbeat", "late", rf"\b(?:late|lazy|laid[\s-]?back|behind|dragging|dragged)\s+{_BACK}\b"),
    ("backbeat", "early", rf"\b(?:early|pushed|rushed|rushing|ahead|tight)\s+{_BACK}\b"),
)
# "ballad" in a brief (any genre): slow, and the beat drops out (beat drops). Pop love ballads sit
# around 65-80 BPM; the user asked for heartfelt R&B and pop love songs with drops (2026-12-15).
# An explicit tempo in the brief wins.
BALLAD_WORDS = ("ballad", "ballads")
BALLAD_TEMPO = 72
BALLAD_TEMPOS = [BALLAD_TEMPO, 70, 71, 73, 74]   # the seed's pick; seed 1 = BALLAD_TEMPO
# Words a brief may carry without asking for anything; any other leftover word is named in a
# "not followed" warning, so a direction the harness cannot follow is never dropped silently.
FILLER_WORDS = frozenset("a an the with and of in on for to some beat beats song track tracks type "
                         "vibe vibes instrumental style feel drums drum make create me please "
                         "at".split())
# A brief without a genre (2026-12-16: "make a drums beat at 120 bpm" stopped with "No genre"):
# the focus genres first (hip hop and R&B), the first whose tempo range holds the brief's tempo
DEFAULT_GENRES = ("rnb", "boom-bap", "trap", "pop")
# Brief words that choose the parts (2026-12-16: "make a song with no drums" built drums and
# warned "not followed: no"). "no X" / "without X" leaves X out; "drum beat", "just drums",
# "only drums", "drums only" keep the drums alone. "a beat" alone is the whole instrumental.
PART_WORDS: dict[str, tuple[str, ...]] = {
    "drums": ("drums",), "drum": ("drums",), "percussion": ("drums",), "beat": ("drums",),
    "beats": ("drums",), "bass": ("bass",), "808": ("bass",), "808s": ("bass",),
    "keys": ("keys",), "piano": ("keys",), "chords": ("keys",),
    "melody": ("motif", "counter"), "melodies": ("motif", "counter"), "lead": ("motif", "counter"),
    "pad": ("pad",), "pads": ("pad",), "fx": ("fx",), "effects": ("fx",), "risers": ("fx",),
}
# Instrument words (2026-12-16: "make a guitar r&b song", "make a piano hip hop song"): the word
# chooses the sound of one part, from these families (checked installed and complete; octaves in
# SOUNDING_SHIFT, probed in Logic). A layer the genre lacks is added.
INSTRUMENT_SOUNDS: dict[str, list[str]] = {
    "Guitar": ["Classical Acoustic Guitar", "Acoustic Guitar", "Plucked Nylon Guitar"],
    "Flamenco Guitar": ["Spanish Flamenco Guitar"],
    "Piano": ["Studio Grand", "Mellow Vibe Piano", "Dark Lo-Fi Piano", "Worn Tape Piano"],
    "Electric Piano": ["Classic Suitcase Mk IV", "Deluxe Modern", "Bright Suitcase"],
    "Wurlitzer": ["Wurlitzer Classic"],
    "Organ": ["Soul Organ"],
    "Strings": ["Smooth and Gentle", "Way To Live Strings", "Studio Strings"],
    "Harp": ["Harp", "Celtic Harp"],
    "Bells": ["Glass Bells", "Gentle Sine Bells"],   # Delicate Bells probed -24 (a sub layer)
    "Pluck": ["Warm Intro Plucks", "Big String Plucks", "Phasing Guitar Plucks"],
    "Kalimba": ["Sweet Overdrive Kalimba"],
    "Koto": ["Koto"],
    "Flute": ["Flute Solo", "Mellotron Flute"],
    "Vibraphone": ["Vibraphone", "Lullaby Vibes"],
    "Marimba": ["Marimba"],
}
INSTRUMENT_ROLE = {"Guitar": "keys", "Flamenco Guitar": "keys", "Piano": "keys",
                   "Electric Piano": "keys", "Wurlitzer": "keys", "Organ": "keys",
                   "Strings": "pad", "Harp": "motif", "Bells": "motif", "Pluck": "motif",
                   "Kalimba": "motif", "Koto": "motif", "Flute": "counter",
                   "Vibraphone": "motif", "Marimba": "motif"}
INSTRUMENT_WORDS: dict[tuple[str, ...], str] = {
    ("spanish", "guitar"): "Flamenco Guitar", ("flamenco", "guitar"): "Flamenco Guitar",
    ("flamenco",): "Flamenco Guitar", ("acoustic", "guitar"): "Guitar", ("nylon", "guitar"): "Guitar",
    ("guitar",): "Guitar", ("guitars",): "Guitar",
    ("electric", "piano"): "Electric Piano", ("e-piano",): "Electric Piano",
    ("rhodes",): "Electric Piano", ("wurli",): "Wurlitzer", ("wurlitzer",): "Wurlitzer",
    ("piano",): "Piano", ("organ",): "Organ", ("strings",): "Strings", ("string",): "Strings",
    ("harp",): "Harp", ("bells",): "Bells", ("bell",): "Bells", ("pluck",): "Pluck",
    ("plucks",): "Pluck", ("kalimba",): "Kalimba", ("koto",): "Koto", ("flute",): "Flute",
    ("vibes",): "Vibraphone", ("vibraphone",): "Vibraphone", ("marimba",): "Marimba",
}
# H2 layers by seed (2026-12-16: every song had motif, counter and pad): seed 1 keeps them all
LAYER_SETS = (None, ("motif", "pad"), ("counter", "pad"), ("motif", "counter"))
LEAVE_OUT_WORDS = ("no", "without", "minus")
GLIDE_WORDS = ("glide", "glides", "gliding", "glided")
ONLY_WORDS = ("just", "only")
# Bass rhythms: R root, 5 fifth, O octave, - hold, . rest.
BASS_STYLES: dict[str, list[str]] = {
    "boom-bap": ["R-----.R--...R-."], "lo-fi": ["R-------5-------"],
    "trap": ["R---------R-----", "R-----R-------R-"], "house": ["..R-..R-..R-..R-"],
    "techno": [".RR..RR..RR..RR."], "reggaeton": ["R--R--R-R--R--R-"],
    "pop": ["R-R-R-R-R-R-R-R-"], "rock": ["R-R-R-R-R-R-R-R-"], "rnb": ["R-----.5--R---.O"],
    "cinematic": ["R---------------"],
    "uk-garage": ["R-..R-....R-.5-."], "drill": ["R-------..R-----", "R-----R-------5-"],
    "afrobeats": ["R--R--R-..R-.R-."], "drum-and-bass": ["R-----------R---", "R---------R---5-"],
    "jersey-club": ["R..R..R...R.R..."], "dancehall": ["R--R----R--R----"],
    "neo-soul": ["R-----.5--R---.O"],
}
# Chord rhythms: C chord, - hold, . rest.
KEYS_STYLES: dict[str, list[str]] = {
    "boom-bap": ["C-----.C--------"], "lo-fi": ["C---------------"],
    "trap": ["C---------------"], "house": ["..C-..C-..C-..C-"], "techno": ["..C.......C....."],
    "reggaeton": ["...C..C....C..C."], "pop": ["C---C---C---C---"], "rock": ["C-C-C-C-C-C-C-C-"],
    "rnb": ["C---------------"], "cinematic": ["C---------------"],
    "uk-garage": ["..C-......C-...."], "drill": ["C---------------"],
    "afrobeats": ["C--C--C-..C-...."], "drum-and-bass": ["C---------------"],
    "jersey-club": ["C-......C-......"], "dancehall": ["..C-..C-..C-..C-"],
    "neo-soul": ["C-------.C------"],
}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "song"


# ── brief ──────────────────────────────────────────────────────────────


def _bare(word: str) -> str:
    """A brief word as compared: lower case, without the punctuation kept on it."""
    return word.lower().strip(",.!;/:")


def _ends_clause(word: str) -> bool:
    """A brief word that ends a clause ("pads," in "no pads, guitar"): a list stops there."""
    return word[-1:] in (",", ";", "/")


def _instrument_at(low: list[str], ends: list[bool], j: int) -> tuple[str | None, int]:
    """(the instrument family whose words start at ``j``, how many words): the longest first,
    never across a clause end ("acoustic guitar" is Guitar; "acoustic, guitar" is not)."""
    for n in (2, 1):
        if j + n <= len(low) and not any(ends[j:j + n - 1]):
            fam = INSTRUMENT_WORDS.get(tuple(low[j:j + n]))
            if fam:
                return fam, n
    return None, 0


def _part_words(words: list[str]) -> tuple[set[str] | None, set[str], set[str], list[str]]:
    """(roles to keep alone or None, roles to leave out, instrument families to avoid, the other
    words) from a brief's words: "no drums or bass", "without pads", "no guitar" (a family: its
    sounds are kept off every part), "drum beat", "just drums", "drums only". A "no" list runs
    until a word that is neither a part, an instrument nor "or"/"and" before one, or until a
    clause ends ("no pads, guitar" keeps the guitar); instrument words are matched first, so
    "no acoustic guitar" and "no piano" leave out a family, not a whole role (X1 C21, C22)."""
    low = [_bare(w) for w in words]
    ends = [_ends_clause(w) for w in words]
    used: set[int] = set()
    only: set[str] | None = None
    drop: set[str] = set()
    avoid: set[str] = set()

    def named(k: int) -> bool:
        return low[k] in PART_WORDS or _instrument_at(low, ends, k)[0] is not None

    for i, w in enumerate(low):
        if i in used:
            continue
        if w in LEAVE_OUT_WORDS and not ends[i]:
            j = i + 1
            while j < len(low) and not (j > i + 1 and ends[j - 1]):
                fam, n = _instrument_at(low, ends, j)
                if fam:
                    avoid.add(fam)
                    used |= set(range(j, j + n))
                    j += n
                elif low[j] in PART_WORDS:
                    drop |= set(PART_WORDS[low[j]])
                    used.add(j)
                    j += 1
                elif (low[j] in ("or", "and", "&") and j > i + 1 and not ends[j]
                      and j + 1 < len(low) and named(j + 1)):
                    used.add(j)
                    j += 1
                else:
                    break
            if j > i + 1:
                used.add(i)
        elif w in ONLY_WORDS and i + 1 < len(low) and low[i + 1] in ("drums", "drum"):
            only, used = {"drums"}, used | {i, i + 1}
        elif w in ("drums", "drum") and i + 1 < len(low) and low[i + 1] in ("beat", "beats", "only"):
            only, used = {"drums"}, used | {i, i + 1}
    return only, drop, avoid, [w for i, w in enumerate(words) if i not in used]


def _glide_words(words: list[str]) -> tuple[bool | None, list[str]]:
    """(True for "glides", False for "no glides", None when unsaid; the other words) (X1 C20)."""
    low = [_bare(w) for w in words]
    ask, used = None, set()
    for i, w in enumerate(low):
        if w in GLIDE_WORDS:
            neg = i > 0 and low[i - 1] in LEAVE_OUT_WORDS
            ask = False if neg or ask is False else True
            used |= {i - 1, i} if neg else {i}
    return ask, [w for i, w in enumerate(words) if i not in used]


def _instrument_words(words: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """([(family, the words), ...], the other words): "guitar r&b" -> [("Guitar", "guitar")]."""
    low = [_bare(w) for w in words]
    ends = [_ends_clause(w) for w in words]
    found, used, i = [], set(), 0
    while i < len(low):
        fam, n = _instrument_at(low, ends, i)
        if fam:
            found.append((fam, " ".join(_bare(w) for w in words[i:i + n])))
            used |= set(range(i, i + n))
            i += n
        else:
            i += 1
    return found, [w for k, w in enumerate(words) if k not in used]


def _asked_key(fam: str) -> str:
    """The profile part an instrument word is looked up under: one per family (X1 C22), ending
    in its role, which genres.resolve reads as the part's type ("asked Guitar keys")."""
    return f"asked {fam} {INSTRUMENT_ROLE[fam]}"


def _asked_part(names: list[str], role: str, seed: int) -> dict:
    """A part for an instrument word: the seed's pick of ``names``, the fallbacks in its register."""
    norm = ROLE_SHIFT[role]
    names = _rotate(names, seed, f"asked {role}")
    shift = _shift(names[0], norm)
    part = {"name": role.capitalize(), "role": role,
            "sound": [n for n in names if _shift(n, norm) == shift][:3]}
    if shift != norm:
        part["transpose"] = norm - shift
    return part


def parse_brief(text: str) -> dict:
    """'dusty boom-bap, 88, G minor' -> {genre, tempo, key, words}. No genre named: the first of
    DEFAULT_GENRES whose tempo range holds the brief's tempo (``genre_default``)."""
    from cli_anything.logic_pro.core import genres

    out: dict = {"text": text}
    # accidentals as signs ("Eb", "F#", "B♭") or words ("E flat", "F sharp", "B-flat")
    m = re.search(r"\b([A-G])(?:(#|b|♯|♭)|[\s-]*((?i:flat|sharp)))?\s*(major|minor|maj|min|m)\b", text)
    if m:
        acc = m.group(2) or {"flat": "b", "sharp": "#"}.get((m.group(3) or "").lower(), "")
        out["key"] = f"{m.group(1)}{acc.replace('♯', '#').replace('♭', 'b')} " \
                     f"{'minor' if m.group(4) in ('minor', 'min', 'm') else 'major'}"
        text = text[:m.start()] + " " + text[m.end():]
    # X1 C20: every number is a candidate ("808" is out of range, not the end of the search),
    # and one marked "bpm" beats a bare one
    hits = [m for m in re.finditer(r"\b(\d{2,3}(?:\.\d+)?)\s*(bpm)?\b", text, re.I)
            if 40 <= float(m.group(1)) <= 250]
    t = next((m for m in hits if m.group(2)), hits[0] if hits else None)
    if t:
        out["tempo"] = float(t.group(1))
        text = text[:t.start()] + " " + text[t.end():]
    # each word keeps the punctuation after it ("pads,"): a clause end stops a "no" list (C21)
    words = re.findall(r"[^\s,;/]+[,;/]*", text)
    profiles = genres.all_profiles()
    names = {}
    for p in profiles:
        for alias in [p["name"], p["title"], *p.get("aliases", [])]:
            names[_slug(alias)] = p["name"]
            names[_slug(alias).replace("-", "")] = p["name"]
    # the first genre named wins ("dark trap with boom bap drums" is trap; the boom bap is its
    # Drummer style), the longest phrase at that place: "boom bap" before "bap"
    for i in range(len(words)):
        for n in (3, 2, 1):
            phrase = _slug(" ".join(words[i:i + n]))
            hit = names.get(phrase) or names.get(phrase.replace("-", ""))
            if hit:
                out["genre"] = hit
                out["genre_words"] = " ".join(words[i:i + n])
                words = words[:i] + words[i + n:]
                break
        if "genre" in out:
            break
    if "genre" not in out:   # the first focus genre whose range holds the tempo, else R&B
        by_name = {p["name"]: p for p in profiles}
        tempo = out.get("tempo")
        fits = [g for g in DEFAULT_GENRES
                if tempo is None or by_name[g]["tempo"]["min"] <= tempo <= by_name[g]["tempo"]["max"]]
        if tempo is not None and not fits:
            fits = [p["name"] for p in profiles
                    if p["tempo"]["min"] <= tempo <= p["tempo"]["max"]] or [DEFAULT_GENRES[0]]
        out["genre"] = fits[0]
        out["genre_default"] = True
    out["words"] = words
    return out


GRID_WORDS = ("programmed", "grid", "step-sequenced", "drum-machine")


def _drum_choice(profile: dict, b: dict, db_path=None, seed: int = 1) -> dict:
    """The drum source for a brief: the genre's Drummer style when Logic has one (a style named in
    the brief wins; else the seed picks among the genre's styles, seed 1 = the first), else the
    genre's grid; "programmed"/"grid" in the brief forces the grid."""
    from cli_anything.logic_pro.core import drummer

    text = _slug(b["text"])
    grid = profile.get("groove") or (profile["name"] if profile["name"] in GROOVES else "pop")
    if any(re.search(rf"(^|-){w}(-|$)", text) for w in GRID_WORDS):
        b["words"] = [w for w in b["words"] if _slug(w) not in GRID_WORDS]
        return {"source": "grid", "style": grid}
    styles = [st for st in profile.get("session_players", []) if st in drummer.DRUMMER_STYLES]
    # a Drummer style the brief names wins, the longest name first ("modern hip hop" is the
    # Modern Hip Hop style, not "hip hop" = Boom Bap), even one from another genre (said)
    named = sorted((st for st in drummer.DRUMMER_STYLES
                    if re.search(rf"(^|-){_slug(st)}(-|$)", text)), key=len, reverse=True)
    if named:
        style = named[0]
        whole = _remove_phrase(b["words"], style)
        # the genre may have taken part of the name ("modern hip hop": "hip hop" is boom-bap's);
        # when the whole name is still there it is its own phrase ("trap with electro trap drums")
        rest = "" if whole != b["words"] else _slug(style)
        genre = _slug(b.get("genre_words", ""))
        if genre and re.search(rf"(^|-){genre}(-|$)", rest):
            rest = re.sub(rf"(^|-){genre}(-|$)", "-", rest).strip("-")
        b["words"] = whole if not rest else _remove_phrase(b["words"], rest.replace("-", " "))
        out = {"source": "drummer", "style": style,
               "kit": drummer.default_kit(style, db_path=db_path)}
        if style not in styles:
            out["warning"] = (f"Drummer style {style} is not one of {profile['title']}'s usual "
                              f"{styles or 'grid grooves'}; used as the brief asks")
        return out
    if not styles:
        return {"source": "grid", "style": grid}
    style = _choose(styles, seed, "drums")
    return {"source": "drummer", "style": style, "kit": drummer.default_kit(style, db_path=db_path)}


def _remove_phrase(words: list[str], phrase: str) -> list[str]:
    """``words`` without the first run of words that spells ``phrase`` (compared as slugs:
    "modern R&B" matches "Modern R&B", "boom-bap" matches "Boom Bap"); unchanged if none does."""
    target = _slug(phrase)
    for i in range(len(words)):
        for j in range(i + 1, len(words) + 1):
            got = _slug(" ".join(words[i:j]))
            if got == target:
                return words[:i] + words[j:]
            if not target.startswith(got):
                break
    return list(words)


def _drum_feel(b: dict) -> dict:
    """Drum feel words in the brief -> {hats, backbeat}; the matched words leave ``b["words"]``
    once (a second "busy" elsewhere stays, e.g. "busy bass")."""
    out: dict = {}
    for field, value, pattern in DRUM_FEEL_WORDS:
        m = re.search(pattern, b["text"], re.I)
        if m and field not in out:
            out[field] = value
            b["words"] = _remove_phrase(b["words"], m.group(0))
    return out


def _index(n: int, seed: int, what: str) -> int:
    """The seed's pick among ``n`` options for one choice (``what``): 0 for seed 1 (the genre's
    defaults); otherwise each choice hashes on its own, so key, chords, tempo, drum style and
    sounds vary independently (a shared seed * k would tie them, and k = 3 over 3 options
    always gives 0)."""
    return 0 if seed == 1 or n <= 1 else zlib.crc32(f"{what}:{seed}".encode()) % n


def _choose(seq: list, seed: int, what: str):
    return seq[_index(len(seq), seed, what)] if seq else None


def seed_for(text: str) -> int:
    """A stable seed (1..SEED_RANGE) from a song title or brief: the same words give the same
    song on every run and machine (crc32, not Python's per-process hash())."""
    return zlib.crc32(_slug(text).encode("utf-8")) % SEED_RANGE + 1


def _shift(sound: str, norm: int) -> int:
    """Semitones ``sound`` plays from its written notes: measured (SOUNDING_SHIFT), else probed
    and cached (core/octave.py), else its role's norm."""
    from cli_anything.logic_pro.core import octave
    known = octave.known_shift(sound)
    return norm if known is None else known


def _without_avoided(names: list[str], mood: dict | None) -> list[str]:
    """``names`` without the sounds the brief's emotion avoids (emotion ``avoid_sounds``, whole
    words in the name: "Organ" drops Soul Organ, not Organic Bells), unless that would leave none."""
    avoid = (mood or {}).get("avoid_sounds") or []
    kept = [n for n in names
            if not any(re.search(rf"\b{re.escape(a)}\b", n, re.IGNORECASE) for a in avoid)]
    return kept or names


def _rotate(names: list, seed: int, what: str) -> list:
    """The first three names, starting at the seed's pick: its first choice, the others kept
    as fallbacks."""
    head = names[:3]
    k = _index(len(head), seed, what)
    return head[k:] + head[:k]


SEED_RANGE = 10000     # seed_for() gives 1..SEED_RANGE


def _fx_parts(profile: dict, res: dict, warnings: list[str]) -> list[dict]:
    """The profile's transitions (default: a swell) as fx parts. A sweep takes the profile's
    first chord sound measured to answer CC74; without one there is no sweep (a warning)."""
    out = []
    for effect in profile.get("transitions", ["swell"]):
        if effect not in TRANSITIONS:
            raise ValueError(f"{profile['name']}: transition {effect!r} is not one of {TRANSITIONS}")
        if effect == "sweep":
            names = [r["name"] for pp in SWEEP_PARTS
                     for r in res["parts"].get(pp, {}).get("resolved", []) if r["name"] in CC74_HOME]
            if not names:
                warnings.append(f"no {profile['title']} chord sound is measured to answer CC74; "
                                "no filter sweep")
                continue
        else:
            names = TRANSITION_SOUNDS[effect]
        out.append({"name": effect.capitalize(), "role": FX_ROLE, "effect": effect,
                    "sound": list(dict.fromkeys(names))[:3]})
    return out


def brief(text: str, length: str = "full", seed: int | None = None, title: str | None = None,
          db_path=None) -> dict:
    """A complete song spec from a one-line brief and the genre profile.

    ``seed`` (default: from the title, else the brief text) picks the key, progression, tempo,
    Drummer style and first bass and chord sound within the genre; seed 1 = the genre's defaults.
    """
    from cli_anything.logic_pro.core import emotion, genres

    if length not in ("full", "short"):
        raise ValueError("length must be 'full' or 'short'")
    if seed is None:
        seed = seed_for(title or text)
    b = parse_brief(text)
    glide_ask, b["words"] = _glide_words(b["words"])
    only, leave_out, avoid, b["words"] = _part_words(b["words"])
    asked, b["words"] = _instrument_words(b["words"])
    feel = _drum_feel(b)   # before the emotion: "laid-back snares" is a drum feel, not chill
    ballad = any(_bare(w) in BALLAD_WORDS for w in b["words"])
    b["words"] = [w for w in b["words"] if _bare(w) not in BALLAD_WORDS]
    feeling, b["words"] = emotion.find(b["words"])
    profile = genres.load_profile(b["genre"])
    mood = emotion.plan(profile, feeling, seed) if feeling else None
    mood_note = mood.get("note") if mood else None
    if asked:   # the families' sounds are checked against the library with the profile's
        profile = {**profile, "parts": {**profile["parts"], **{
            _asked_key(f): INSTRUMENT_SOUNDS[f] for f, _ in asked}}}   # per family (X1 C22)
    res = genres.resolve(profile, db_path=db_path, examples=1)
    warnings: list[str] = []
    if mood_note:
        warnings.append(mood_note)
    from cli_anything.logic_pro.core import octave
    warnings += octave.cache_problems()     # X1 C18
    if b.get("genre_default"):
        warnings.append(f"no genre named; using {profile['title']} (name one: "
                        f"{', '.join(DEFAULT_GENRES)}, ...)")
    t_lo, t_hi, t_default = (profile["tempo"][k] for k in ("min", "max", "default"))
    tempo_options = [t_default] + [t for t in range(int(math.ceil(t_lo)), int(t_hi) + 1)
                                   if t != t_default]
    tempo = b.get("tempo") or (_choose(BALLAD_TEMPOS, seed, "ballad tempo") if ballad else None) \
        or (mood["tempo"] if mood else _choose(tempo_options, seed, "tempo"))
    if not profile["tempo"]["min"] <= tempo <= profile["tempo"]["max"]:
        warnings.append(f"{tempo:g} BPM is outside {profile['title']}'s usual "
                        f"{profile['tempo']['min']}-{profile['tempo']['max']}")
    key = b.get("key") or (mood["key"] if mood else
                           _choose(profile.get("key", {}).get("common") or ["C minor"], seed, "key"))
    mode = theory.key_spelling(key)[1]
    if mood and mode != mood["mode"]:
        warnings.append(f"{key} is not {mood['mode']}, as {feeling} asks; the {profile['title']} "
                        f"chords are used, with {feeling}'s tempo and voicing")
    bank = [p for p in theory.progressions(profile["progressions"]) if p["mode"] == mode]
    if mood and mode == mood["mode"]:   # the emotion brings its own chords
        bank = [{"name": mood["progression_name"], "romans": mood["progression"], "why": mood["why"]}]
    if not bank:   # e.g. r&b in a minor key: the bank's r&b entries are all major
        bank = [{"name": f"{mode} fallback", "romans": FALLBACK_PROGRESSION[mode]}]
        warnings.append(f"no {mode} {profile['progressions']} progression in the bank; "
                        f"using {FALLBACK_PROGRESSION[mode]}")
    prog = _choose(bank, seed, "progression")
    parts = []
    bass_names: list[str] = []

    def left_out(role: str) -> bool:   # X1 C23: such a role needs no installed sound
        return (only is not None and role not in only) or role in leave_out

    for role, profile_parts in (("drums", ["drums"]), ("bass", ["bass"]), ("keys", list(CHORD_PARTS))):
        if left_out(role):
            continue
        names: list[str] = []
        for pp in profile_parts:
            names += [r["name"] for r in res["parts"].get(pp, {}).get("resolved", [])]
        if not names:
            raise LookupError(f"{profile['title']}: no installed, complete sound for {role} "
                              f"(profile parts {profile_parts})")
        part = {"name": role.capitalize(), "role": role}
        if role != "drums":
            names = _without_avoided(names, mood)
            # fall back only to sounds in the same register as the first choice
            # the seed picks first, then the fallbacks in its register (a guitar among keys
            # sounds an octave apart from them)
            norm = ROLE_SHIFT[role]
            names = _rotate(names, seed, role)
            shift = _shift(names[0], norm)
            names = [n for n in names if _shift(n, norm) == shift]
            if shift != norm:
                part["transpose"] = norm - shift
            if role == "bass":
                bass_names = names
        else:
            choice = _drum_choice(profile, b, db_path, seed)
            part.update(source=choice["source"], style=choice["style"], **feel)
            if choice.get("warning"):
                warnings.append(choice["warning"])
            if choice.get("kit"):
                names = [choice["kit"]] + [n for n in names if n != choice["kit"]]
        parts.append({**part, "sound": names[:3]})
    layer_set = _choose(list(LAYER_SETS), seed, "layers")
    chord_sound = next((p["sound"][:1] for p in parts if p["role"] == "keys"), [])
    for role in profile.get("layers", []):
        if (layer_set and role not in layer_set) or left_out(role):
            continue
        names = [r["name"] for pp in LAYER_PARTS[role]
                 for r in res["parts"].get(pp, {}).get("resolved", [])]
        names = _without_avoided([n for i, n in enumerate(names) if n not in names[:i]
                                  and n not in chord_sound], mood)   # not the chord sound
        if not names:
            warnings.append(f"{profile['title']}: no installed sound for the {role} layer "
                            f"(profile parts {LAYER_PARTS[role]}); left out")
            continue
        norm = ROLE_SHIFT[role]
        shift = _shift(names[0], norm)
        names = [n for n in names if _shift(n, norm) == shift]
        part = {"name": role.capitalize(), "role": role}
        if shift != norm:
            part["transpose"] = norm - shift
        parts.append({**part, "sound": _rotate(names, seed, role)[:3]})
    taken: set[str] = set()   # roles an instrument word already chose this brief
    for fam, said in asked:   # a brief's instrument word: that part's sound (added if missing)
        role = INSTRUMENT_ROLE[fam]
        names = [r["name"] for r in res["parts"].get(_asked_key(fam), {}).get("resolved", [])
                 if r["name"] in INSTRUMENT_SOUNDS[fam]]
        if not names:
            warnings.append(f"{said}: none of {INSTRUMENT_SOUNDS[fam]} is installed; the "
                            f"{role} keeps the genre's sound")
            continue
        new = _asked_part(names, role, seed)
        old = next((k for k, p in enumerate(parts) if p["role"] == role), None)
        if role in taken:   # "guitar and piano": a second instrument for the role, its own part
            parts.append({**new, "name": fam})
        elif old is None:
            parts.append(new)
        else:
            parts[old] = {**{k: v for k, v in parts[old].items() if k not in ("sound", "transpose")},
                          **{k: v for k, v in new.items() if k in ("sound", "transpose")}}
        taken.add(role)
    avoided = {n for f in avoid for n in INSTRUMENT_SOUNDS[f]}
    for p in parts:   # "no guitar": its sounds off every part that has another
        kept = [n for n in p["sound"] if n not in avoided]
        if p["role"] != "drums" and kept and kept != p["sound"]:
            norm = ROLE_SHIFT.get(p["role"], 0)
            shift = _shift(kept[0], norm)
            p["sound"] = [n for n in kept if _shift(n, norm) == shift]
            p.pop("transpose", None)
            if shift != norm:
                p["transpose"] = norm - shift
        elif p["role"] != "drums" and not kept:
            warnings.append(f"{p['name']}: every sound is one the brief leaves out; kept")
    arrangement = profile["arrangement"] if length == "full" else SHORT_ARRANGEMENT
    sections = [{"name": a["section"], "bars": int(a["bars"])} for a in arrangement]
    for p in parts:
        p["play"] = sorted({s["name"] for s in sections if p["role"] in DEFAULT_PLAY.get(s["name"], ROLES)})
    if transition_points({"sections": sections}):
        parts += _fx_parts(profile, res, warnings)
    elif profile.get("transitions"):   # fx parts play only into a lift: they would stay silent
        warnings.append(f"the {profile['title']} arrangement has no hook, chorus or drop to lead "
                        "into; no transition effects")
    loops: list[dict] = []   # none by default: a one-shot loop clashed and vanished (E1 listen)
    mix = {"drums": profile["mix"].get("drums", 0), "bass": profile["mix"].get("bass", -3),
           "keys": next((profile["mix"][p] for p in CHORD_PARTS if p in profile["mix"]), -6),
           **{r: profile["mix"].get(r, LAYER_MIX[r]) for r in LAYER_ROLES},
           "loops": -8, FX_ROLE: FX_LEVEL_DB}
    extra = ({"emotion": feeling, "voicing": mood["voicing"], "progression_why": prog.get("why", "")}
             if mood else {})
    if only or leave_out:
        parts = [p for p in parts if (only is None or p["role"] in only)
                 and p["role"] not in leave_out]
        if not parts:
            raise ValueError(f"{text!r} leaves no part to play")
        # X1 C24: a section no part plays any more ("drum beat": the intro and bridge carry no
        # drums) would be empty bars at the start or in the middle; breaks inside a section stay
        playing = {n for p in parts if p["role"] != FX_ROLE for n in p.get("play", [])}
        if any(x["name"] in playing for x in sections):
            sections = [x for x in sections if x["name"] in playing]
    rs = profile.get("rhythm_section") if any(p["role"] == "drums" for p in parts) else None
    if rs:
        if rs not in RHYTHM_SECTION_BASS:
            raise ValueError(f"genre {profile['name']}: rhythm_section must be one of "
                             f"{RHYTHM_SECTION_BASS}")
        for p in parts:
            if p["role"] == "bass" and rs in FOLLOWS:
                p["follow"] = rs
    glides = False
    bass = next((p for p in parts if p["role"] == "bass"), None)   # "no bass", "drum beat": none
    if glide_ask and not (bass and rs in FOLLOWS and profile.get("glides")):
        warnings.append("glides: " + (
            "no bass part to glide" if not bass else
            f"{profile['title']} writes no glides (trap does)" if not profile.get("glides") else
            "the bass does not follow the kick here") + "; none written")
    if bass and rs in FOLLOWS and profile.get("glides") and glide_ask is not False:
        wide = [n for n in bass["sound"] if BEND_RANGE.get(n, 0) >= GLIDE_MIN_RANGE]
        if not wide:   # rotate in a wide 808 from the profile's whole list, same register
            wide = [n for n in bass_names if BEND_RANGE.get(n, 0) >= GLIDE_MIN_RANGE]
        if wide:   # fallbacks slide the same distance, or the wheel would overshoot
            wide = _rotate(wide, seed, "glide bass")
            bass["sound"] = [n for n in wide if BEND_RANGE[n] == BEND_RANGE[wide[0]]][:3]
            glides = True
        else:
            warnings.append(f"no 808 with a measured bend range of {GLIDE_MIN_RANGE}+ semitones "
                            "(BEND_RANGE); no glides")
    # "808" asked for (X1 C20): followed when the bass is one, else said
    said_808 = [w for w in b["words"] if _bare(w) in ("808", "808s")]
    if said_808:
        b["words"] = [w for w in b["words"] if w not in said_808]
        if not bass:
            warnings.append("808: no bass part plays")
        elif "808" not in bass["sound"][0]:
            warnings.append(f"808: the bass is {bass['sound'][0]}, not an 808")
    left = [w for w in b["words"] if _bare(w) not in FILLER_WORDS]
    if left:
        warnings.append("not followed (no control for these words yet): "
                        + ", ".join(w.strip(",;/") for w in left))
    return {
        **({"glides": True} if glides else {}),
        **({"rhythm_section": True} if rs else {}),
        **({"hat_rolls": True} if rs and profile.get("hat_rolls") else {}),
        **({"breaks": True} if profile.get("breaks") or ballad else {}),
        "title": title or f"{profile['title']} in {key}",
        "genre": profile["name"], "tempo": float(tempo), "key": key, "time_signature": "4/4",
        "swing": float(profile.get("swing", 50)), "seed": seed,
        "progression": prog["romans"], "progression_name": prog["name"], **extra,
        "sections": sections, "parts": parts, "loops": loops, "mix": mix,
        "brief": {"text": text, "unused_words": [w.strip(",;/") for w in b["words"]],
                  "length": length},
        "warnings": warnings,
    }


# ── spec ───────────────────────────────────────────────────────────────


def load_spec(path: str) -> dict:
    with open(os.path.expanduser(path), encoding="utf-8") as f:
        spec = yaml.safe_load(f) or {}
    return validate(spec)


class _SpecDumper(yaml.SafeDumper):
    """song.yaml's style: a recorded drum note ([start, length, pitch, velocity]) stays on one
    line, several to a line."""


class _Inline(list):
    pass


_SpecDumper.add_representer(_Inline, lambda d, data: d.represent_sequence(
    "tag:yaml.org,2002:seq", data, flow_style=True))


def save_spec(spec: dict, path: str) -> None:
    """Write the spec as song.yaml (without the brief's warnings)."""
    def inline(p: dict) -> dict:
        perf = p.get("performance")
        return p if not perf else {**p, "performance": {**perf, "notes": _Inline(perf["notes"])}}
    data = {k: v for k, v in spec.items() if k != "warnings"}
    data["parts"] = [inline(p) for p in spec["parts"]]
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f, Dumper=_SpecDumper, sort_keys=False, allow_unicode=True, width=100)


def _kit_names(part: dict) -> dict:
    """The drum part's ``pads``: {"kit": its first sound, "names": {note: pad name}}, only the
    pads that kit plays in another role than General MIDI's. The part's own when they are for
    that kit, so a saved song keeps its roles without the catalogue; else from the catalogue."""
    from cli_anything.logic_pro.core import analysis, catalog

    kit = _sounds(part)[0]
    have = part.get("pads")
    if have and have["kit"] == kit:
        return have
    names = catalog.kit_pads(kit) or {}
    return {"kit": kit, "names": {n: name for n, name in sorted(names.items())
                                  if analysis.pad_class(name) != analysis._classify(n)}}


def kit_roles(part: dict) -> Kit:
    """The roles of the pads of the drum part's kit: by pad name, else by General MIDI, read as
    ``audio verify`` reads them."""
    from cli_anything.logic_pro.core import analysis

    names = _kit_names(part)["names"]
    of = {n: analysis._classify(n, names) for n in range(128)}
    return Kit(*(frozenset(n for n, cls in of.items() if cls == role) for role in Kit._fields))


def pad_conflicts(part: dict, loaded: str, pitches) -> list[str]:
    """What ``loaded`` (a fallback kit) plays in another role than the kit the part was written
    for, among ``pitches``. Empty when it is that kit, or one without a pad map."""
    from cli_anything.logic_pro.core import analysis, catalog

    pads, other = _kit_names(part), catalog.kit_pads(loaded)
    if loaded == pads["kit"] or not other:
        return []
    said = lambda cls: f"a {cls}" if cls else "no drum role"
    roles = [(n, analysis._classify(n, pads["names"]), analysis._classify(n, other))
             for n in sorted(pitches)]
    return [f"pad {n} is {said(a)} on {pads['kit']}, {said(b)} on {loaded}"
            for n, a, b in roles if a != b]


def pin_performances(spec: dict) -> dict:
    """The spec with its drum part holding its kit's pad names (``_kit_names``) and, from a
    Drummer, its recorded performance (a copy; a part that has them keeps them). The song then
    owns its groove: a re-recorded cache, or one replaced while a song is rendered, cannot
    change it (X1 C17)."""
    from cli_anything.logic_pro.core import drummer

    def pinned(p: dict) -> dict:
        if p["role"] == "drums":
            p = {**p, "pads": _kit_names(p)}
        if p["role"] != "drums" or p.get("source") != "drummer" or p.get("performance"):
            return p
        perf = drummer.performance(p["style"], float(spec["tempo"]))
        return {**p, "performance": {k: perf.get(k) for k in
                                     ("style", "tempo", "bars", "kit", "notes")}}
    return {**spec, "parts": [pinned(p) for p in spec["parts"]]}


def record_performances(session, spec: dict, step=lambda name, fn, *a: fn(*a)) -> dict:
    """``pin_performances``, after recording in Logic any Drummer style not recorded at this tempo."""
    from cli_anything.logic_pro.core import drummer

    tempo = float(spec["tempo"])
    for p in spec["parts"]:
        if p["role"] == "drums" and p.get("source") == "drummer" and not p.get("performance") and \
                not drummer.cached(p["style"], tempo):
            step(f"record Drummer {p['style']} at {tempo:g} BPM", drummer.harvest,
                 session, p["style"], tempo)
    return pin_performances(spec)


def validate(spec: dict) -> dict:
    for k in ("genre", "tempo", "key", "progression", "sections", "parts"):
        if k not in spec:
            raise ValueError(f"song spec: missing {k!r}")
    # X1 C29: an empty progression divided by zero in part_notes, after the build had begun
    prog = spec["progression"]
    if not (prog if isinstance(prog, list) else str(prog).strip()):
        raise ValueError("song spec: progression needs at least one chord")
    if not spec["sections"]:
        raise ValueError("song spec: sections needs at least one section")
    if not spec["parts"]:
        raise ValueError("song spec: parts needs at least one part")
    if spec.get("time_signature", "4/4") != "4/4":
        raise ValueError("song spec: only 4/4 is supported so far")
    theory.parse_key(spec["key"])
    if not 40 <= float(spec["tempo"]) <= 250:
        raise ValueError("song spec: tempo must be 40-250")
    names = [s["name"] for s in spec["sections"]]
    for s in spec["sections"]:
        if int(s.get("bars", 0)) < 1:
            raise ValueError(f"song spec: section {s.get('name')!r} needs bars >= 1")
    roles = [p.get("role") for p in spec["parts"]]
    for p in spec["parts"]:
        t = p.get("transpose", 0)
        if not isinstance(t, int) or abs(t) > 48 or (t and p.get("role") == "drums"):
            raise ValueError(f"song spec: part {p.get('name')!r} transpose must be a whole number "
                             "of semitones (-48..48), and drums are not transposed")
        if p.get("role") not in ROLES:
            raise ValueError(f"song spec: part {p.get('name')!r} role must be one of {ROLES}")
        if p["role"] == "drums":
            _check_drum_source(p, float(spec["tempo"]))
        if "follow" in p and (p["role"] != "bass" or p["follow"] not in FOLLOWS
                              or "drums" not in roles):
            raise ValueError(f"song spec: part {p['name']!r} follow must be one of {FOLLOWS}, "
                             "on a bass part, with a drums part to follow")
        if p["role"] == FX_ROLE and p.get("effect") not in TRANSITIONS:
            raise ValueError(f"song spec: fx part {p['name']!r} effect must be one of {TRANSITIONS}")
        if not p.get("sound"):
            raise ValueError(f"song spec: part {p['name']!r} needs a sound (name or list)")
        play = p.get("play", "all")
        bad = [x for x in (names if play == "all" else play) if x not in names]
        if bad:
            raise ValueError(f"song spec: part {p['name']!r} plays unknown sections {bad}")
    if len(set(p["name"] for p in spec["parts"])) != len(spec["parts"]):
        raise ValueError("song spec: part names must be unique")
    if not isinstance(spec.get("rhythm_section", False), bool):
        raise ValueError("song spec: rhythm_section must be true or false")
    if not isinstance(spec.get("glides", False), bool) or (
            spec.get("glides") and not spec.get("rhythm_section")):
        raise ValueError("song spec: glides must be true or false, and needs rhythm_section")
    if spec.get("glides"):   # X1 C27: a hand-edited spec gets the brief's guarantees, or a refusal
        basses = [p for p in spec["parts"] if p.get("role") == "bass"]
        if not basses or not all(p.get("follow") for p in basses):
            raise ValueError("song spec: glides need a bass part that follows the kick "
                             "(follow: kick)")
        for p in basses:
            sounds = _sounds(p)
            ranges = {BEND_RANGE.get(n) for n in sounds}
            if None in ranges or len(ranges) != 1 or min(ranges) < GLIDE_MIN_RANGE:
                raise ValueError(
                    f"song spec: glides need every sound of part {p['name']!r} to share one "
                    f"measured bend range of {GLIDE_MIN_RANGE}+ semitones (BEND_RANGE), so a "
                    f"fallback slides as far: {[(n, BEND_RANGE.get(n)) for n in sounds]}")
            if len({SOUNDING_SHIFT.get(n, 0) for n in sounds}) != 1:
                raise ValueError(f"song spec: glides need part {p['name']!r}'s sounds in one "
                                 f"register (SOUNDING_SHIFT): {sounds}")
    if not isinstance(spec.get("hat_rolls", False), bool) or (
            spec.get("hat_rolls") and not spec.get("rhythm_section")):
        raise ValueError("song spec: hat_rolls must be true or false, and needs rhythm_section")
    if not isinstance(spec.get("breaks", False), bool):
        raise ValueError("song spec: breaks must be true or false")
    if roles.count("drums") > 1:
        raise ValueError("song spec: one drums part")
    for lp in spec.get("loops", []):
        if lp.get("section") not in names:
            raise ValueError(f"song spec: loop {lp.get('name')!r} section must be one of {names}")
    if spec.get("voicing", "close") not in VOICINGS:
        raise ValueError(f"song spec: voicing must be one of {VOICINGS}")
    if spec.get("phrasing", "layered") not in PHRASINGS:
        raise ValueError(f"song spec: phrasing must be one of {PHRASINGS}")
    if "emotion" in spec:
        from cli_anything.logic_pro.core import emotion
        if spec["emotion"] not in emotion.EMOTIONS:
            raise ValueError(f"song spec: emotion must be one of {sorted(emotion.EMOTIONS)}")
    chords(spec)  # progression must parse in the key
    return spec


def _check_drum_source(part: dict, tempo: float) -> None:
    from cli_anything.logic_pro.core import drummer

    source, style = part.get("source", "grid"), part.get("style")
    if source not in DRUM_SOURCES:
        raise ValueError(f"song spec: drum source must be one of {DRUM_SOURCES}, not {source!r}")
    if part.get("hats") not in (None, *HAT_FEELS):
        raise ValueError(f"song spec: drum hats must be one of {HAT_FEELS}, not {part['hats']!r}")
    if part.get("backbeat") not in (None, *BACKBEAT_FEELS):
        raise ValueError(f"song spec: drum backbeat must be one of {BACKBEAT_FEELS}, "
                         f"not {part['backbeat']!r}")
    pads = part.get("pads")
    if pads is not None and not (
            isinstance(pads, dict) and isinstance(pads.get("kit"), str)
            and isinstance(pads.get("names"), dict)
            and all(type(n) is int and 0 <= n <= 127 and isinstance(name, str)
                    for n, name in pads["names"].items())):
        raise ValueError("song spec: drum pads must be {kit: name, names: {note 0-127: pad name}}; "
                         "leave pads out to read them from the catalogue")
    if source == "drummer":
        try:
            drummer.check_style(style or "")
            if "performance" in part:
                drummer.check_performance(part["performance"], style, tempo)
        except ValueError as exc:
            raise ValueError(f"song spec: {exc}") from None
    elif source == "pattern" and not style:
        raise ValueError("song spec: a pattern drum source needs style: <Apple drum pattern name>")
    elif source == "grid" and style and style not in GROOVES:
        raise ValueError(f"song spec: grid style {style!r} is not one of {sorted(GROOVES)}")


def drum_stats(spec: dict) -> dict:
    """What the drums play, per section (first use of each name), measured from the notes:
    kick steps (1/16 positions in the bars without a fill or build), hats and ghosts per bar,
    swing, and the bars (1-based in the section) holding a fill or a build."""
    spec = pin_performances(validate(spec))
    part = next((p for p in spec["parts"] if p["role"] == "drums"), None)
    if part is None:
        return {"source": None, "sections": {}}
    from cli_anything.logic_pro.core import analysis
    notes, kit = part_notes(spec, part), kit_roles(part)
    names = part["pads"]["names"]
    out: dict = {"source": part.get("source", "grid"),
                 "style": part.get("style") or (spec["genre"] if part.get("source", "grid") == "grid" else None),
                 # pads the plan cannot use as a kick, snare, hat, cymbal or tom: perc, fx, unknown
                 "no_role": {n: names.get(n) for n in sorted({n.pitch for n in notes})
                             if analysis._classify(n, names) is None},
                 "sections": {}}
    for sec in timeline(spec):
        if sec["name"] in out["sections"] or not _plays(part, sec["name"]):
            continue
        kicks: set[int] = set()
        hats = ghosts = 0
        fills, builds, starts = [], [], []
        for b in range(sec["bars"]):
            at = sec["start_beat"] + b * 4.0
            bar = [n for n in notes if at - 1e-6 <= n.start < at + 4.0 - 1e-6]
            starts += [n.start for n in bar]
            snares = [n for n in bar if n.pitch in kit.snare]
            hats += sum(n.pitch in kit.hat for n in bar)
            ghosts += sum(n.velocity < 56 for n in bar)
            if len(snares) >= 8:
                builds.append(b + 1)
                continue
            if sum(n.start - at >= 3.0 - 1e-6 for n in snares) >= 4:
                fills.append(b + 1)
                continue
            kicks |= {round((n.start - at) / STEP) % STEPS for n in bar if n.pitch in kit.kick}
        from cli_anything.logic_pro.core.midi import measure_swing
        out["sections"][sec["name"]] = {
            "bars": sec["bars"], "kick_steps": sorted(kicks),
            "hats_per_bar": round(hats / sec["bars"], 2), "ghosts_per_bar": round(ghosts / sec["bars"], 2),
            "swing": measure_swing(starts), "fill_bars": fills, "build_bars": builds}
    return out


def chords(spec: dict) -> list[str]:
    prog = spec["progression"]
    syms = prog if isinstance(prog, list) else re.split(r"[\s,]+", prog.strip())
    out = []
    for s in syms:
        out.append(theory.roman_to_chord(s, spec["key"]) if theory.is_roman(s) else s)
    for c in out:
        chord_to_midi(c)
    return out


def timeline(spec: dict) -> list[dict]:
    """Sections with their first bar (1-based) and beat offsets."""
    bar, out = 1, []
    for s in spec["sections"]:
        out.append({"name": s["name"], "bars": int(s["bars"]), "start_bar": bar,
                    "start_beat": (bar - 1) * 4.0})
        bar += int(s["bars"])
    return out


def total_bars(spec: dict) -> int:
    return sum(int(s["bars"]) for s in spec["sections"])


# ── rendering ──────────────────────────────────────────────────────────


def _style(table: dict, genre: str) -> list[str]:
    return table.get(genre) or table["pop"]


def _plays(part: dict, section: str) -> bool:
    play = part.get("play", "all")
    return play == "all" or section in play


def drum_bar(genre: str, bar_in_section: int, fill: bool) -> list[Note]:
    """One bar of the genre's groove from beat 0 (fill: snare 16ths on the last beat)."""
    groove = _style(GROOVES, genre)
    notes = []
    for piece, bars in groove.items():
        row = bars[bar_in_section % len(bars)]
        for i, ch in enumerate(row):
            if fill and i >= 12 and piece in ("hat", "ohat"):
                continue
            if ch == "r":
                notes += [Note(i * STEP, STEP / 2, DRUM[piece], 80),
                          Note(i * STEP + STEP / 2, STEP / 2, DRUM[piece], 70)]
            elif ch == "t":
                notes += [Note(i * STEP + k * STEP / 3, STEP / 3, DRUM[piece], 78 - 8 * k)
                          for k in range(3)]
            elif ch in VEL:
                notes.append(Note(i * STEP, STEP, DRUM[piece], VEL[ch]))
    if fill:
        notes = fill_bar(notes, _groove_snare(groove))
    return notes


def _groove_snare(groove: dict) -> int:
    return DRUM["clap"] if "clap" in groove and "snare" not in groove else DRUM["snare"]


def fill_bar(notes: list[Note], snare: int = DRUM["snare"], kit: Kit = GM_KIT) -> list[Note]:
    """The last beat becomes a fill: hats and snares there give way to snare 16ths, rising."""
    notes = [n for n in notes if not (n.start >= 3.0 - 1e-6 and
                                      (n.pitch in kit.hat or n.pitch in kit.snare))]
    return notes + [Note(3.0 + k * STEP, STEP, snare, 60 + 14 * k) for k in range(4)]


def section_feel(notes: list[Note], lift: bool, keep_16ths: bool = False,
                 kit: Kit = GM_KIT) -> list[Note]:
    """A lift (hook/chorus/drop) plays the source as it is. Other sections thin it: no ghosts,
    open hats played closed (a house Drummer's offbeat hats are all open), and hats only on the
    8ths (16th hats and rolls dropped) unless ``keep_16ths`` (busy hats)."""
    if lift:
        return list(notes)
    out = []
    for n in notes:
        if n.velocity < GHOST_MAX:
            continue
        if n.pitch == DRUM["ohat"] and n.pitch in kit.hat:
            n = replace(n, pitch=DRUM["hat"])
        if not keep_16ths and n.pitch in kit.hat and abs(n.start * 2 - round(n.start * 2)) > 0.1:
            continue
        out.append(n)
    return out


def _on_grid(start: float, per_beat: int) -> bool:
    return abs(start * per_beat - round(start * per_beat)) <= 0.1


def hat_density(notes: list[Note], hats: str | None, lift: bool,
                kit: Kit = GM_KIT) -> list[Note]:
    """``hats: sparse``: hats on the 8ths in a lift, on the quarters elsewhere. ``busy``: a hat
    on every 16th step (missing 8ths at the bar's usual hat level, the median), and every hat
    between the 8ths at least BUSY_ACCENT_GAP under the 8th before it: accented 8ths, not a
    wall, after the humanize jitter too."""
    if hats == "sparse":
        grid = 2 if lift else 1
        return [n for n in notes if n.pitch not in kit.hat or _on_grid(n.start, grid)]
    if hats != "busy":
        return list(notes)
    hat_notes = [n for n in notes if n.pitch in kit.hat]
    level = (sorted(n.velocity for n in hat_notes)[len(hat_notes) // 2] if hat_notes
             else VEL["x"])
    length = min((n.length for n in hat_notes), default=STEP / 2)
    have = {round(n.start / STEP) for n in hat_notes if _on_grid(n.start, 4)}
    notes = list(notes) + [Note(step * STEP, length, DRUM["hat"], level)
                           for step in range(0, STEPS, 2) if step not in have]
    notes = [replace(n, velocity=max(n.velocity, BUSY_EIGHTH_MIN))   # room for the gap (C9)
             if n.pitch in kit.hat and _on_grid(n.start, 2) else n for n in notes]
    eighths = sorted((n for n in notes if n.pitch in kit.hat and _on_grid(n.start, 2)),
                     key=lambda n: n.start)

    def cap(at: float) -> int:   # a hat between the 8ths: under the 8th before it
        before = [e for e in eighths if e.start < at]
        return _between_cap(before[-1].velocity if before else level)

    notes = [replace(n, velocity=min(n.velocity, cap(n.start)))
             if n.pitch in kit.hat and not _on_grid(n.start, 2) else n for n in notes]
    return notes + [Note(step * STEP, length, DRUM["hat"], cap(step * STEP))
                    for step in range(1, STEPS, 2) if step not in have]


def backbeats(bars: list[list[Note]], kit: Kit = GM_KIT) -> tuple[float, ...]:
    """The beats the source's backbeat sits on: a full-voice snare or clap (not a ghost) on that
    beat in at least half the bars, the downbeat included (Codex C6, H4 review). Half-time trap (the Trap Drummer): (2.0,); none: 2 and 4."""
    count: dict[int, int] = {}
    for bar in bars:
        for b in {round(n.start) for n in bar if n.pitch in kit.snare
                  and n.velocity >= GHOST_MAX and abs(n.start - round(n.start)) <= 0.05}:
            count[b] = count.get(b, 0) + 1
    found = tuple(float(b) for b in sorted(count) if b in (0, 1, 2, 3) and 2 * count[b] >= len(bars))
    return found or (1.0, 3.0)


def accent_hats(notes: list[Note], kit: Kit = GM_KIT) -> list[Note]:
    """Rhythm-section hats: a pulse, not one level. Quarters at the bar's hat level (the median
    of its 8ths), the 8ths between at EIGHTH_HAT_SHARE of it; each at least BUSY_ACCENT_GAP
    under the one before, above the velocity floor (soft hats: 35, 18, 1), and every hat between the 8ths
    (16ths, rolls) at least BUSY_ACCENT_GAP under the 8th before it, as busy hats are."""
    hats = sorted((n for n in notes if n.pitch in kit.hat), key=lambda n: n.start)
    on8 = sorted(n.velocity for n in hats if _on_grid(n.start, 2))
    if not on8:
        return list(notes)
    level = on8[len(on8) // 2]
    off = max(BUSY_EIGHTH_MIN, min(round(level * EIGHTH_HAT_SHARE), level - BUSY_ACCENT_GAP))
    level = max(level, off + BUSY_ACCENT_GAP)   # the quarter keeps its gap too (Codex C11)
    out, ref = [], level
    for n in hats:
        if _on_grid(n.start, 1):
            ref = level
        elif _on_grid(n.start, 2):
            ref = off
        else:
            out.append(replace(n, velocity=min(n.velocity, _between_cap(ref))))
            continue
        out.append(replace(n, velocity=ref))
    return [n for n in notes if n.pitch not in kit.hat] + out


def roll_plan(notes: list[Note], beats: tuple[float, ...], lift: bool, bar: int,
              until: float, seed: int, what: str,
              kit: Kit = GM_KIT) -> list[tuple[float, float, bool]]:
    """Where a bar rolls: in a lift every other bar (the odd ones), elsewhere at the end of each
    4-bar phrase. A roll fills the 8th before a backbeat or before the next bar (half time: 1.5
    or 3.5) that has a hat on it, and ends by ``until`` (a fill bar passes 3.0). A lift picks
    the place, the 1/32 or the triplet and the ramp's direction by seed; a quieter section
    rolls on its last place, in 1/32s, up into the next bar. Returns (start, step, rising)."""
    if bar % (2 if lift else 4) != (1 if lift else 3):
        return []
    starts = sorted({b - ROLL_BEATS for b in beats if b >= ROLL_BEATS} | {4.0 - ROLL_BEATS})
    starts = [s for s in starts if s + ROLL_BEATS <= until + 1e-6 and _roll_lead(notes, s, kit)]
    if not starts:
        return []
    if not lift:
        return [(starts[-1], ROLL_STEPS[0], True)]
    # its own stream, not _index: crc32's low bits barely move when one digit of ``what``
    # changes, so % 2 gave every hook bar of seed 7 the same place, step and direction
    rng = random.Random(f"roll:{seed}:{what}")
    return [(rng.choice(starts), rng.choice(ROLL_STEPS), rng.choice((True, False)))]


def _roll_lead(notes: list[Note], at: float, kit: Kit = GM_KIT) -> Note | None:
    """The hat a roll at ``at`` leads from: the nearest within ROLL_LEAD (a Drummer's 8th can
    sit 0.01-0.02 late; Codex C5, H4 step-2 review: 1.51 got no roll)."""
    near = [n for n in notes if n.pitch in kit.hat and abs(n.start - at) <= ROLL_LEAD]
    return min(near, key=lambda n: abs(n.start - at)) if near else None


def source_rolls(notes: list[Note], kit: Kit = GM_KIT) -> list[Note]:
    """The bar without the source's own rolls (the plan owns them): hats off the 16th grid
    within ROLL_RUN of another hat. A swung 16th or a late 8th stays (Codex C2: a boom-bap
    Drummer's offbeats 0.04 late were all deleted by an off-the-16th filter), and so do a late
    run's 8th anchors, as accent_hats reads them (C7: a run from 1.54 to 2.04 lost both ends)."""
    hats = [n.start for n in notes if n.pitch in kit.hat]
    return [n for n in notes if n.pitch not in kit.hat or _on_grid(n.start, 4)
            or _on_grid(n.start, 2) or not any(0 < abs(n.start - t) <= ROLL_RUN for t in hats)]


def hat_rolls(notes: list[Note], plan: list[tuple[float, float, bool]],
              kit: Kit = GM_KIT) -> list[Note]:
    """The planned rolls (``roll_plan``) in place of the hats inside their 8th: the hits under
    the 8th hat they lead from (``_between_cap``), each BUSY_ACCENT_GAP from the next, rising to
    that cap or falling from it. No roll without its 8th hat or room for the ramp above 1."""
    out = list(notes)
    for start, step, rising in plan:
        lead = _roll_lead(out, start, kit)
        if lead is None:
            continue
        k = round(ROLL_BEATS / step) - 1
        top = _between_cap(lead.velocity)
        vel = [top - BUSY_ACCENT_GAP * (k - 1 - i) for i in range(k)]
        if min(vel) < 1:
            continue
        if not rising:
            vel.reverse()
        pitch = DRUM["hat"] if lead.pitch == DRUM["ohat"] else lead.pitch
        first = start + step
        # the hats between the 8ths give way; the lead and an early next beat (1.99) stay (C3)
        out = [n for n in out if not (n.pitch in kit.hat and start < n.start < start + ROLL_BEATS
                                      and not _on_grid(n.start, 2))]
        # one note per pitch at a time: a lead on the roll's pitch ends at the first hit (C4)
        out = [replace(n, length=min(n.length, first - n.start)) if n is lead and n.pitch == pitch
               else n for n in out]
        # and the roll ends by the next hat on its pitch (C6: an early beat at 1.99 kept by C3)
        after = [n.start for n in out if n.pitch == pitch and n.start > start + 1e-6]
        out += [Note(t, min([step] + [a - t for a in after if a > t + 1e-6]), pitch, v)
                for t, v in ((start + (i + 1) * step, v) for i, v in enumerate(vel))]
    return out


def _between_cap(ref: int) -> int:
    """A hat between the 8ths: under the 8th before it (``ref``), by the jitter-proof gap."""
    return max(1, min(max(GHOST_MAX, round(ref * BUSY_HAT_SHARE)), ref - BUSY_ACCENT_GAP))


def move_backbeat(notes: list[Note], backbeat: str | None, tempo: float,
                  until: float = 4.0, beats: tuple[float, ...] = (1.0, 3.0),
                  floor: float = -math.inf, kit: Kit = GM_KIT) -> list[Note]:
    """``backbeat: late|early``: the snares and claps on the backbeat (``beats``, from
    ``backbeats``: 2 and 4, or 3 in half time) move BACKBEAT_MS; only those before ``until``
    (a fill bar passes 3.0: its last beat is the fill's), and none before ``floor`` (a drop's
    first bar passes 0.0: the cut before it would delete an early downbeat, Codex C10)."""
    if backbeat not in BACKBEAT_FEELS:
        return list(notes)
    shift = (1 if backbeat == "late" else -1) * BACKBEAT_MS / 1000 * tempo / 60
    beats = [b for b in beats if b < until - 1e-6]
    return [replace(n, start=max(floor, n.start + shift))
            if n.pitch in kit.snare and any(abs(n.start - b) <= 0.05 for b in beats)
            else n for n in notes]


def drum_source_bars(spec: dict, part: dict) -> list[list[Note]]:
    """The drum part's source as bars (notes from beat 0), cycled through each section:
    a grid's 1-4 bars, an Apple step pattern's loop, or a Drummer performance's 8 bars."""
    source = part.get("source", "grid")
    if source == "grid":
        style = part.get("style") or spec["genre"]
        n = max(len(b) for b in _style(GROOVES, style).values())
        return [drum_bar(style, b, fill=False) for b in range(n)]
    if source == "pattern":
        from cli_anything.logic_pro.core import patterns as pat_mod
        pattern = pat_mod.resolve_pattern(part["style"])
        if not getattr(pattern, "is_drums", True):
            raise ValueError(f"{part['style']!r} is not a drum pattern")
        bars = max(1, math.ceil(round(pattern.loop_beats, 3) / 4))
        notes, _info = pat_mod.render_pattern(pattern, beats=bars * 4.0)
    else:
        from cli_anything.logic_pro.core import drummer
        perf = part.get("performance") or drummer.performance(part["style"], float(spec["tempo"]))
        bars = int(perf.get("bars") or drummer.HARVEST_BARS)
        notes = [Note(float(s), float(l), int(p), int(v)) for s, l, p, v in perf["notes"]]
    out: list[list[Note]] = [[] for _ in range(bars)]
    for n in notes:
        b = min(bars - 1, max(0, int(n.start // 4)))
        out[b].append(replace(n, start=max(0.0, n.start - 4 * b)))
    return out


def _source_snare(bars: list[list[Note]]) -> int:
    """The source's backbeat sound for fills and builds (a side stick plays as a snare)."""
    hits = [n.pitch for bar in bars for n in bar if n.pitch in (DRUM["snare"], DRUM["clap"])]
    return max(set(hits), key=hits.count) if hits else DRUM["snare"]


def _bass_pitch(root_pc: int) -> int:
    return BASS_RANGE[0] + (root_pc - BASS_RANGE[0]) % 12


def _root_pc(symbol: str) -> int:
    """The bass part's note: a slash chord's bass ('E/G#' -> G#), else the root."""
    return chord_to_midi(symbol)[0] % 12


def _rhythm(row: str, symbol_for: dict) -> list[tuple[float, float, str]]:
    """(start, length, symbol) for a row like 'R---.5--'."""
    out = []
    i = 0
    while i < len(row):
        ch = row[i]
        if ch in symbol_for:
            j = i + 1
            while j < len(row) and row[j] == "-":
                j += 1
            out.append((i * STEP, (j - i) * STEP * 0.95, ch))
            i = j
        else:
            i += 1
    return out


def eight_oh_eight(kicks: list[float], stops: list[float], at: float, chord: str,
                   hop: bool = False) -> list[Note]:
    """The 808 for the bar at ``at``, from the drums as they play: a root on each kick, held to
    the next kick, at most EIGHT08_MAX_BEATS, and let go RELEASE_BEATS before the next backbeat
    (``stops``). A kick too close to a backbeat for that stands alone: the gap is the bounce.
    ``hop`` (glides): the bar's last 808 note, when there are two or more, an octave up."""
    root = _bass_pitch(_root_pc(chord))
    onsets: list[float] = []   # a flam is one onset (Codex C1/C8, H4 review): one decision,
    for k in sorted(kicks):    # used for both starts and ends, with a float tolerance
        if not onsets or k - onsets[-1] > LAYER_BEATS + 1e-6:
            onsets.append(k)
    out = []
    for t in [k for k in onsets if at - 1e-6 <= k < at + 4.0 - 1e-6]:
        nxt = [k for k in onsets if k > t + 1e-6]
        stop = [x for x in stops if x > t + 1e-6]
        end = min(at + 4.0, t + EIGHT08_MAX_BEATS, nxt[0] if nxt else math.inf,
                  stop[0] - RELEASE_BEATS if stop else math.inf)
        if end - t >= STEP - 1e-6:
            out.append(Note(t - at, (end - t) * 0.95, root, 100))
    if hop and len(out) >= 2:
        out[-1] = replace(out[-1], pitch=root + 12)
    return out


def glide_bends(notes: list[Note], bend_range: int) -> list[Bend]:
    """Slides into each note whose pitch differs from the note before, when that note ended at
    most GLIDE_GAP before, the move fits the patch's ``bend_range`` and the note outlasts the
    slide: the wheel starts at the previous pitch and comes home over GLIDE_BEATS."""
    out: list[Bend] = []
    ordered = sorted(notes, key=lambda n: n.start)
    for prev, n in zip(ordered, ordered[1:]):
        move = prev.pitch - n.pitch
        if (not move or abs(move) > bend_range or n.length < GLIDE_BEATS
                or n.start - (prev.start + prev.length) > GLIDE_GAP + 1e-6):
            continue
        first = max(-8192, min(8191, round(move / bend_range * 8192)))
        out += [Bend(n.start + GLIDE_BEATS * k / GLIDE_STEPS,
                     round(first * (1 - k / GLIDE_STEPS))) for k in range(GLIDE_STEPS + 1)]
    return out


def part_bends(spec: dict, part: dict) -> list[Bend]:
    """The 808's glides (spec ``glides``, a bass on the kicks with a measured BEND_RANGE)."""
    rng = BEND_RANGE.get(_sounds(part)[0])
    if not (spec.get("glides") and part.get("follow") and rng):
        return []
    return glide_bends(part_notes(spec, part), rng)


LAYER_BEATS = 0.05   # two hits this close are one (a kick and its flam)


def bass_bar(genre: str, chord: str, bar_in_section: int) -> list[Note]:
    rows = _style(BASS_STYLES, genre)
    root = _bass_pitch(_root_pc(chord))
    tones = chord_to_midi(chord)
    fifth = next((p - tones[0] for p in tones if p - tones[0] in (6, 7, 8)), 7)  # dim/aug too
    if "/" in chord:     # a 5th above a slash bass (G# under E) is no chord tone: repeat the bass
        fifth = 0
    intervals = {"R": 0, "5": fifth, "O": 12}
    vel = {"R": 100, "5": 88, "O": 84}
    return [Note(s, ln, root + intervals[c], vel[c])
            for s, ln, c in _rhythm(rows[bar_in_section % len(rows)], intervals)]


def voice(chord: str, previous: tuple[int, ...] | None, style: str = "close",
          top: int = VOICE_TOP) -> tuple[int, ...]:
    """The chord voice-led from ``previous`` in VOICE_LOW..``top`` (theory.voice_lead, E1):
    common tones held, least motion, smooth top line; ``open`` spreads past an octave."""
    try:
        return theory.voice_lead(chord, previous, style=style, low=VOICE_LOW, high=top)
    except ValueError:   # a 5-note chord (m9) has no open voicing under C5: use the full range
        if top == VOICE_TOP:
            raise
        return theory.voice_lead(chord, previous, style=style, low=VOICE_LOW, high=VOICE_TOP)


def _layered(spec: dict) -> bool:
    return any(p["role"] in LAYER_ROLES for p in spec["parts"])


def _scale_pitch(key: str, degree: int, low: int) -> int:
    """Scale ``degree`` (0 = tonic; 7 = the octave) of ``key``, the tonic placed at or just above
    ``low`` - 6, so a motif sits around ``low``."""
    pc, mode = theory.key_spelling(key)   # X2: a bare tonic is major, as for the chords
    scale = theory.MINOR_SCALE if mode == "minor" else theory.MAJOR_SCALE
    tonic = low - 6 + (pc - (low - 6)) % 12
    return tonic + 12 * (degree // 7) + scale[degree % 7]


def motif_cell(spec: dict) -> list[Note]:
    """The song's 2-bar motif (H2): one of MOTIF_RHYTHMS carrying one of MOTIF_SHAPES (scale
    degrees, cycled), chosen by the seed; the same cell over every chord, as an ostinato."""
    seed = int(spec.get("seed", 1))
    row = _choose(list(MOTIF_RHYTHMS), seed, "motif rhythm")
    shape = _choose(list(MOTIF_SHAPES), seed, "motif shape")
    starts = [i for i, c in enumerate(row) if c == "x"] + [len(row)]
    out = []
    for k, (a, b) in enumerate(zip(starts, starts[1:])):
        out.append(Note(a * STEP, min((b - a) * STEP, 2.0),
                        _scale_pitch(spec["key"], shape[k % len(shape)], MOTIF_LOW), 90))
    return out


def counter_rhythm(spec: dict, phrase: int) -> tuple:
    """The (start, length) pairs of the counter's reply in its ``phrase``-th bar."""
    first = _index(len(COUNTER_RHYTHMS), int(spec.get("seed", 1)), "counter")
    return COUNTER_RHYTHMS[(first + phrase) % len(COUNTER_RHYTHMS)]


def _make_room(bar: list[Note], answer_at: float) -> list[Note]:
    """The motif's bar, ended ANSWER_RELEASE before the reply that starts at ``answer_at``."""
    end = answer_at - ANSWER_RELEASE
    return [replace(n, length=min(n.length, end - n.start)) for n in bar if n.start < end - 1e-6]


def counter_bar(spec: dict, chord: str, next_chord: str, phrase: int) -> list[Note]:
    """A 2-4 note answer in the second half of a bar (H2): chord tones in COUNTER_RANGE stepping
    toward the next chord, falling on even phrases and rising on odd ones."""
    rhythm = counter_rhythm(spec, phrase)
    lo, hi = COUNTER_RANGE
    tones = sorted({p for pc in theory.chord_tones(chord) for p in range(lo, hi + 1) if p % 12 == pc})
    target = min((p for pc in theory.chord_tones(next_chord) for p in range(lo, hi + 1) if p % 12 == pc),
                 key=lambda p: abs(p - (lo + hi) // 2))
    falling = phrase % 2 == 0
    above = [p for p in tones if (p > target if falling else p < target)]
    line = (sorted(above, key=lambda p: abs(p - target))[:len(rhythm) - 1][::-1] if above else [])
    line = (line + [target])[-len(rhythm):]
    while len(line) < len(rhythm):
        line.insert(0, line[0])
    return [Note(at, ln, p, 84) for (at, ln), p in zip(rhythm, line)]


def pad_bar(voicing: tuple[int, ...]) -> list[Note]:
    return [Note(0.0, 4.0, p, 64) for p in voicing]


def keys_bar(genre: str, voicing: tuple[int, ...], bar_in_section: int) -> list[Note]:
    rows = _style(KEYS_STYLES, genre)
    return [Note(s, ln, p, 78) for s, ln, _ in _rhythm(rows[bar_in_section % len(rows)], {"C": 0})
            for p in voicing]


def section_markers(spec: dict) -> list[dict]:
    """One marker per section: its name in title case, numbered from the second use."""
    seen: dict[str, int] = {}
    out = []
    for sec in timeline(spec):
        seen[sec["name"]] = seen.get(sec["name"], 0) + 1
        n = seen[sec["name"]]
        text = sec["name"].replace("-", " ").title() + (f" {n}" if n > 1 else "")
        out.append({"beat": sec["start_beat"], "bar": sec["start_bar"], "text": text})
    return out


def build_bar(genre: str, snare: int | None = None) -> list[Note]:
    """The bar before a lift: snare (or clap) 8ths, then 16ths, rising from 40 to 124."""
    if snare is None:
        snare = _groove_snare(_style(GROOVES, genre))
    starts = [k * 0.5 for k in range(4)] + [2.0 + k * STEP for k in range(8)]
    notes = [Note(0.0, STEP, DRUM["kick"], 100)]
    notes += [Note(t, STEP / 2, snare, round(40 + 84 * i / (len(starts) - 1)))
              for i, t in enumerate(starts)]
    return notes


def break_plan(spec: dict) -> dict[tuple[int, int], tuple[str, float]]:
    """The song's beat drops, by (section index, bar) -> (kind, cut). Two drops: ("stop", cut)
    on the build bar before the first lift; before the last lift a longer one, by seed: "long"
    ("stop", 0.0) or "twist" (("kick", 0.0), then ("stop", 2.0)). A drop needs drums in the
    section before its lift: a drumless one (a bridge) is the drop already. Lifts between keep
    their build. A BREAK_KINDS break, with its cut, on every BREAK_EVERY-th bar inside a section
    that is not a lift (not its last: that bar holds the fill or the build). Empty without
    ``breaks``."""
    if not spec.get("breaks"):
        return {}
    drums = next((p for p in spec["parts"] if p["role"] == "drums"), None)
    if drums is None:
        return {}
    seed, secs, plan = int(spec.get("seed", 1)), timeline(spec), {}
    lifts = [k for k in range(1, len(secs)) if secs[k]["name"] in LIFT_SECTIONS]
    for n, k in enumerate(lifts[:1] + lifts[1:][-1:]):
        before, last = secs[k - 1], secs[k - 1]["bars"] - 1
        if not _plays(drums, before["name"]):
            continue
        rng = random.Random(f"drop:{seed}:{k}")
        if n == 0:
            plan[(k - 1, last)] = ("stop", rng.choice(STOP_BEATS))
        elif rng.choice(SECOND_DROPS) == "long" or last == 0:
            plan[(k - 1, last)] = ("stop", 0.0)
        else:
            plan[(k - 1, last - 1)] = ("kick", 0.0)
            plan[(k - 1, last)] = ("stop", 2.0)
    for k, sec in enumerate(secs):
        if not _plays(drums, sec["name"]):
            continue
        last = sec["bars"] - 1
        if sec["name"] in LIFT_SECTIONS:
            continue
        for b in range(BREAK_EVERY - 1, last, BREAK_EVERY):
            if (k, b) not in plan:   # a twist's kick bar is the drop's
                kind = random.Random(f"break:{seed}:{k}:{b}").choice(BREAK_KINDS)
                plan[(k, b)] = (kind, BREAK_CUT[kind])
    return plan


def _after_break(plan: dict, secs: list[dict], k: int, b: int) -> bool:
    """The bar after a break (the bar before it in this section, or the last of the section
    before): an early backbeat on its downbeat stays on it, or the break's silence deletes it
    (Codex C1, beat-drops review: 48 moved to 47.956, inside the break)."""
    return (k, b - 1) in plan if b else k > 0 and (k - 1, secs[k - 1]["bars"] - 1) in plan


def _alone(spec: dict, part: dict, section: str) -> bool:
    """No other part but fx plays in ``section``."""
    return not any(_plays(p, section) for p in spec["parts"]
                   if p["name"] != part["name"] and p["role"] != FX_ROLE)


def alone_lift(bar: list[Note], b: int, hats: str | None, kit: Kit = GM_KIT) -> list[Note]:
    """A lift bar the drums play alone. Bass and chords make other lifts louder; here the
    off-beat hats open (not when the brief asked for sparse hats) and a crash marks every
    ALONE_CRASH_BARS bars. One Twenty (2026-12-17) rose only 0.9 dB into its chorus without, and
    One Twenty 2 (2026-12-19) with them: they brighten it, but the kick sets the level, so each
    bar that has kicks gets one more."""
    off = lambda n: (n.pitch in (DRUM["hat"], DRUM["ohat"]) and abs(n.start % 1 - 0.5) < STEP / 2)
    if hats != "sparse":
        kept = [n for n in bar if not off(n)]
        opened = {int(n.start): n.start for n in bar if off(n)}     # the source's own timing
        bar = kept + [Note(opened.get(beat, beat + 0.5), 0.5, DRUM["ohat"], VEL["x"])
                      for beat in range(4)]
    if b % ALONE_CRASH_BARS == 0 and not any(n.pitch == LIFT_CRASH and n.start < LAYER_BEATS
                                             for n in bar):
        bar = bar + [Note(0.0, 1.0, LIFT_CRASH, VEL["X"])]
    kicks = [n for n in bar if n.pitch in kit.kick]
    taken = [n.start for n in bar if n.pitch in kit.snare]
    room = [t for t in ALONE_KICKS if all(abs(t - n.start) > STEP + LAYER_BEATS for n in kicks)
            and all(abs(t - s) > LAYER_BEATS for s in taken)]
    if kicks and room:
        level = sorted(n.velocity for n in kicks)[len(kicks) // 2]
        bar = bar + [Note(room[0], STEP / 2, kicks[0].pitch, level)]
    return bar


def _breaks(notes: list[Note], plan: dict, secs: list[dict], drums: bool,
            kit: Kit = GM_KIT) -> list[Note]:
    """The drums or the bass under ``break_plan``, on the finished notes (after swing: a swung
    16th moved 1.75 to 1.78, past a cut at 2): from each break's cut to its bar's end nothing
    sounds (notes there go, notes running in end at the cut); a "kick" break keeps the kicks."""
    for (k, b), (kind, cut) in plan.items():
        at = secs[k]["start_beat"] + 4 * b
        lo, hi = at + cut, at + 4
        if kind == "kick":
            if drums:   # the kick alone: other pieces running in end at the bar (Codex C2)
                notes = [replace(n, length=min(n.length, lo - n.start))
                         if n.start < lo - 1e-6 and n.pitch not in kit.kick else n
                         for n in notes if not (lo - 1e-6 <= n.start < hi - 1e-6)
                         or n.pitch in kit.kick]
            continue
        notes = [replace(n, length=min(n.length, lo - n.start)) if n.start < lo - 1e-6 else n
                 for n in notes if not (lo - 1e-6 <= n.start < hi - 1e-6)]
    return notes


def _cut_before(notes: list[Note], at: float) -> list[Note]:
    """Silence [at - CUT_BEATS, at): drop notes starting there, shorten notes running into it."""
    lo = at - CUT_BEATS
    out = []
    for n in notes:
        if lo <= n.start < at:
            continue
        if n.start < lo < n.start + n.length:
            n = replace(n, length=lo - n.start)
        out.append(n)
    return out


def transition_points(spec: dict) -> list[dict]:
    """Every lift entered from a section that is not one: its first beat, name, and the beats
    of the section before it (the room a build has)."""
    secs = timeline(spec)
    return [{"beat": cur["start_beat"], "section": cur["name"], "before": prev["bars"] * 4.0}
            for prev, cur in zip(secs, secs[1:])
            if cur["name"] in LIFT_SECTIONS and prev["name"] not in LIFT_SECTIONS]


def fx_points(spec: dict, part: dict) -> list[dict]:
    """The transition points an fx part leads into: every one, or (X1 C28) only those into a
    section its ``play`` names; notes and controller ramps both come from here."""
    play = part.get("play", "all")
    points = transition_points(spec)
    return points if play == "all" else [p for p in points if p["section"] in play]


def _build_beats(point: dict) -> float:
    return min(BUILD_BARS * 4.0, point["before"])


def _ramp(control: int, start: float, beats: float, lo: int, hi: int) -> list[Control]:
    """``control`` from ``lo`` to ``hi`` in 16th steps over [start, start + beats)."""
    steps = max(1, round(beats * 4))
    return [Control(start + k * 0.25, control, round(lo + (hi - lo) * k / max(1, steps - 1)))
            for k in range(steps)]


def cc74_home(part: dict) -> int:
    """The sweep's last CC74 value: where the part's first sound sounds like itself."""
    return CC74_HOME.get(_sounds(part)[0], 64)


def fx_notes(spec: dict, part: dict) -> list[Note]:
    """An fx part's notes: one effect per transition point (see TRANSITIONS)."""
    effect = part["effect"]
    prog = chords(spec)
    secs = {s["start_beat"]: s for s in timeline(spec)}
    notes: list[Note] = []
    for point in fx_points(spec, part):
        t = point["beat"]
        if effect == "swell":
            start = max(0.0, t - SWELL_BEATS)
            notes.append(Note(start, t - start, FX_PITCH, FX_VELOCITY))
        elif effect == "riser":
            span = _build_beats(point)
            notes.append(Note(t - span, span, FX_PITCH, FX_VELOCITY))
        else:   # sweep: the chords the section before plays over its last bars
            prev = next(s for b, s in secs.items() if b + s["bars"] * 4.0 == t)
            previous = None
            span = _build_beats(point)
            for k in range(int(span // 4)):
                b = prev["bars"] - int(span // 4) + k
                previous = voice(prog[b % len(prog)], previous, spec.get("voicing", "close"))
                at = t - span + 4.0 * k
                notes += [Note(at, 4.0, p, 80) for p in previous]
    up = int(part.get("transpose", 0))   # X1 C28: validated, so honoured like any part's
    if up:
        notes = [dataclasses.replace(n, pitch=n.pitch + up) for n in notes]
    return sorted(notes, key=lambda n: (n.start, n.pitch))


def part_controls(spec: dict, part: dict) -> list[Control]:
    """Controller ramps for an fx part (riser, sweep); an 808 on the kicks (``follow``) closes
    with CC11 at each note-off; none for other parts."""
    if part.get("follow"):
        # Let Go (2026-12-15): the 808 Bass patch rang ~300 ms past note-off, only 3.5 dB under
        # its body when the clap hit. CC11 0 at note-off ends it; 127 opens the next note
        # A step to 0 clicked (808 tail probe: up to +20 dB above 1 kHz at note-off): the last
        # EIGHT08_FADE_BEATS fade in EIGHT08_FADE_STEPS
        out = []
        for n in part_notes(spec, part):
            fade = min(EIGHT08_FADE_BEATS, n.length / 2)
            end = n.start + n.length
            out.append(Control(n.start, 11, 127))
            out += [Control(end - fade + fade * k / EIGHT08_FADE_STEPS, 11,
                            round(127 * (1 - k / EIGHT08_FADE_STEPS) ** 2))
                    for k in range(1, EIGHT08_FADE_STEPS + 1)]
        return sorted(out, key=lambda c: (c.start, c.value))
    if part.get("role") != FX_ROLE or part["effect"] == "swell":
        return []
    out: list[Control] = []
    for point in fx_points(spec, part):
        span = _build_beats(point)
        start = point["beat"] - span
        out += _ramp(11, start, span, *RISE_CC11)
        hi = RISER_CC74 if part["effect"] == "riser" else (0, cc74_home(part))
        out += _ramp(74, start, span, *hi)
    return sorted(out, key=lambda c: (c.start, c.control))


def _answers(spec: dict, part: dict) -> list[float]:
    """The beats where the counter's replies start while ``part`` (the motif) plays the section:
    the moments it makes room for. Empty unless the song's phrasing is ``answer``."""
    if spec.get("phrasing") != "answer" or part["role"] != "motif":
        return []
    counters = [p for p in spec["parts"] if p["role"] == "counter"]
    return [sec["start_beat"] + 4 * b + counter_rhythm(spec, b // 2)[0][0]
            for sec in timeline(spec)
            if _plays(part, sec["name"]) and any(_plays(p, sec["name"]) for p in counters)
            for b in range(1, sec["bars"], 2)]


def part_notes(spec: dict, part: dict, stops: list[float] | None = None) -> list[Note]:
    """``stops`` (drums): filled with the beats of the full-voice snares and claps (source velocity
    >= GHOST_MAX, before a quiet section's scaling and the jitter), on the 16th grid: the
    backbeats a following 808 lets go before (Codex C2, H4 review: a cutoff on the played
    velocity stopped for a jittered ghost and missed a scaled verse snare)."""
    from cli_anything.logic_pro.core import patterns as pat_mod

    if part["role"] == FX_ROLE:
        return fx_notes(spec, part)
    genre, seed = spec["genre"], int(spec.get("seed", 1))
    prog = chords(spec)
    notes: list[Note] = []
    previous = None
    secs = timeline(spec)
    drums = part["role"] == "drums"
    source = part.get("source", "grid") if drums else None
    rhythm = bool(spec.get("rhythm_section"))
    kit = kit_roles(part) if drums else GM_KIT
    if drums:
        source_bars = drum_source_bars(spec, part)
        snare = (_groove_snare(_style(GROOVES, part.get("style") or genre)) if source == "grid"
                 else _source_snare(source_bars))
        beats = backbeats(source_bars, kit)
        rolled: set[tuple[float, int]] = set()   # the plan's roll hits: swing leaves them (C1)
    follow = part.get("follow") == "kick"
    if follow:    # H4: the 808 is planned from the drums as they play (after swing and fills)
        dpart = next(p for p in spec["parts"] if p["role"] == "drums")
        found: list[float] = []
        played = part_notes(spec, dpart, found)
        kick_pads = kit_roles(dpart).kick
        kicks = sorted({round(n.start, 4) for n in played if n.pitch in kick_pads})
        # on the 16th grid: the plan comes first, the pocket (late or early claps) moves the clap
        backbeat_at = sorted({round(t / STEP) * STEP for t in found})
    plan = break_plan(spec) if part["role"] in ("drums", "bass") else {}
    answers = _answers(spec, part)
    for k, sec in enumerate(secs):
        if not _plays(part, sec["name"]):
            previous = None
            continue
        lift = sec["name"] in LIFT_SECTIONS
        next_lift = k + 1 < len(secs) and secs[k + 1]["name"] in LIFT_SECTIONS
        scale = 1.0 if lift else QUIET_VELOCITY
        for b in range(sec["bars"]):
            at = sec["start_beat"] + b * 4.0
            chord = prog[b % len(prog)]
            last = b == sec["bars"] - 1
            if drums:
                if last and next_lift:
                    built = build_bar(genre, snare)
                    if stops is not None:
                        stops += [at + n.start for n in built
                                  if n.pitch in kit.snare and n.velocity >= GHOST_MAX]
                    notes += [replace(n, start=n.start + at) for n in built]
                    continue
                bar = section_feel(source_bars[b % len(source_bars)], lift,
                                   keep_16ths=part.get("hats") == "busy", kit=kit)
                bar = hat_density(bar, part.get("hats"), lift, kit)
                fill = sec["bars"] >= 4 and last
                if rhythm:
                    bar = accent_hats(bar, kit)
                    # the plan owns the rolls (the source's give way); sparse hats: none
                    if spec.get("hat_rolls") and part.get("hats") != "sparse":
                        bar = source_rolls(bar, kit)
                        before = set(bar)
                        bar = hat_rolls(bar, roll_plan(bar, beats, lift, b, 3.0 if fill else 4.0,
                                                       seed, f"{k} {b}", kit), kit)
                        rolled |= {(round(at + n.start, 6), n.pitch) for n in bar
                                   if n not in before and n.pitch in kit.hat
                                   and not _on_grid(n.start, 2)}
                    if lift and b == 0 and not any(n.pitch == LIFT_CRASH and n.start < LAYER_BEATS
                                                   for n in bar):   # the source's own: one crash
                        bar = bar + [Note(0.0, 1.0, LIFT_CRASH, VEL["X"])]
                if lift and _alone(spec, part, sec["name"]):
                    bar = alone_lift(bar, b, part.get("hats"), kit)
                if fill:
                    bar = fill_bar(bar, snare, kit)
                # after the fill: an early beat-4 clap would survive it as a fifth fill hit
                bar = move_backbeat(bar, part.get("backbeat"), float(spec["tempo"]),
                                    until=3.0 if fill else 4.0, beats=beats,
                                    floor=0.0 if (sec["name"] == "drop" and b == 0)
                                    or _after_break(plan, secs, k, b) else -math.inf, kit=kit)
            elif part["role"] == "bass":
                if follow:   # no drums in this section: no kicks to follow (Codex C4, H4 review)
                    bar = (eight_oh_eight(kicks, backbeat_at, at, chord,
                                          hop=bool(spec.get("glides")) and lift and b % 2 == 1)
                           if _plays(dpart, sec["name"]) else [])
                else:
                    bar = bass_bar(genre, chord, b)
                if not lift:
                    bar = [replace(n, length=max(n.length * QUIET_BASS_GATE, min(n.length, BASS_MIN_BEATS)))
                           for n in bar]
            elif part["role"] == "motif":
                if not lift and sec["name"] == "verse" and b % 4 >= 2:
                    continue        # verses: the motif every other 2 bars, room for the vocal
                half = (b % 2) * 4.0
                bar = [replace(n, start=n.start - half) for n in motif_cell(spec)
                       if half <= n.start < half + 4.0]
                for reply in answers:
                    if at <= reply < at + 4:
                        bar = _make_room(bar, reply - at)
            elif part["role"] == "counter":
                if b % 2 == 0:
                    continue        # it answers in the second bar of each pair
                bar = counter_bar(spec, chord, prog[(b + 1) % len(prog)], b // 2)
            elif part["role"] == "pad":
                previous = theory.voice_lead(chord, previous, style="open", low=PAD_RANGE[0],
                                             high=PAD_RANGE[1])
                bar = pad_bar(previous)
            else:
                top = VOICE_TOP if lift or not _layered(spec) else VERSE_TOP
                previous = voice(chord, previous, spec.get("voicing", "close"), top)
                bar = keys_bar(genre, previous, b)
                if lift and not _layered(spec):   # top voice an octave up: a shine (H1); with
                    # H2 layers the motif and pad carry the lift, and the double would hit the motif
                    bar += [replace(n, pitch=n.pitch + 12) for n in bar
                            if n.pitch == previous[-1] and n.pitch + 12 <= 96]
            if drums and stops is not None:
                stops += [at + n.start for n in bar
                          if n.pitch in kit.snare and n.velocity >= GHOST_MAX]
            notes += [replace(n, start=n.start + at, velocity=max(1, round(n.velocity * scale)))
                      for n in bar]
    swing = float(spec.get("swing", 50))
    # a pattern or a Drummer keeps its own feel; an 808 on the kicks has the drums' already
    if swing != 50 and source in (None, "grid") and not follow:
        keep = [n for n in notes if drums and (round(n.start, 6), n.pitch) in rolled]
        notes = pat_mod.apply_swing([n for n in notes if n not in keep], swing) + keep
    if plan:
        notes = _breaks(notes, plan, secs, drums, kit)
    # small, seeded human feel; drums get velocity only (timing stays on the grid for verify)
    i = [p["name"] for p in spec["parts"]].index(part["name"])
    if part["role"] == "drums":
        notes = pat_mod.humanize(notes, 0.0, DRUM_HUMANIZE_VEL, seed * 31 + i)
    else:
        notes = pat_mod.humanize(notes, 0.0, 5, seed * 31 + i)
        t = int(part.get("transpose", 0))
        if t:
            notes = [replace(n, pitch=n.pitch + t) for n in notes]
    for sec in secs[1:]:
        if sec["name"] == "drop":
            notes = _cut_before(notes, sec["start_beat"])
    return sorted(notes, key=lambda n: (n.start, n.pitch))


def score_warnings(spec: dict) -> list[str]:
    """What the spec leaves open or cannot play as written. A key that names no mode is read as
    major (X2); before 2026-12-19 its motif played the minor scale over major chords, so an old
    song with one sounds different when built again. A bass on the kicks of a kit that plays no
    kick (X3) has no notes."""
    out = []
    if not theory.parse_key(spec["key"])[1]:
        out.append(f"the key {spec['key']!r} names no mode: read as {spec['key']} major "
                   f"(write '{spec['key']} minor' for minor)")
    drums = next((p for p in spec["parts"] if p["role"] == "drums"), None)
    for p in spec["parts"]:
        if p.get("follow") == "kick" and not part_notes(spec, p):
            out.append(f"{p['name']} follows the kick, but {_sounds(drums)[0]} plays no kick "
                       f"where {p['name']} plays: {p['name']} is empty")
    return out


def render(spec: dict, output: str, overwrite: bool = False) -> dict:
    """Write the song's parts to ``output`` (type-1 SMF). Melodic parts first, drums last:
    Logic's tracks come in the same order."""
    spec = pin_performances(validate(spec))   # every part reads one take (X1 C17)
    output = os.path.abspath(os.path.expanduser(output))
    if os.path.exists(output) and not overwrite:
        raise FileExistsError(f"{output} exists")
    melodic = [p for p in spec["parts"] if p["role"] != "drums"]
    drums = [p for p in spec["parts"] if p["role"] == "drums"]
    end = total_bars(spec) * 4.0
    mf = build_midi([part_notes(spec, p) for p in melodic], float(spec["tempo"]), "4/4",
                    spec.get("title") or "song",
                    track_names=[(FX_PREFIX if p["role"] == FX_ROLE else "") + p["name"] for p in melodic],
                    controls=[part_controls(spec, p) + part_bends(spec, p) for p in melodic],
                    drums=[part_notes(spec, p) for p in drums], drum_names=[p["name"] for p in drums],
                    drum_kits=[0 for _ in drums], key=spec["key"], end_beats=end,
                    markers=[(m["beat"], m["text"]) for m in section_markers(spec)])
    from cli_anything.logic_pro.core.midi import _atomic_save
    try:
        _atomic_save(mf, output, overwrite=overwrite)
    except FileExistsError:
        raise FileExistsError(f"{output} exists") from None
    info = inspect_midi(output)
    info["track_order"] = [p["name"] for p in melodic + drums]
    info["bars"] = total_bars(spec)
    info["chords"] = chords(spec)
    info["markers"] = section_markers(spec)
    info["warnings"] = score_warnings(spec)
    return info


# ── build in Logic ─────────────────────────────────────────────────────


def _sounds(part: dict) -> list[str]:
    s = part["sound"]
    return [s] if isinstance(s, str) else list(s)


def set_level(report: dict, track) -> float | None:
    """The level the build left TRACK at in the bounce: its fader (read back; 0 dB when the
    build did not move it) plus St Out. None when a move did not take or the track is unknown."""
    if track is None:
        return None
    def took(d: dict) -> bool:     # reports before X1 C16 carry "verified" only
        return d.get("applied", d.get("verified") is not False)
    out = report.get("headroom") or {"readback_db": 0.0}
    if not took(out):
        return None
    fader = next((f for f in report.get("mix") or [] if f.get("track") == track), None)
    if fader is not None and not took(fader):
        return None
    def shown(d: dict):
        return d["readback_db"] if d.get("readback_db") is not None else d.get("db")
    level = 0.0 if fader is None else shown(fader)
    head = shown(out)
    if level is None or head is None:
        return None
    return float(level) + float(head)


def build(session, spec: dict, out_dir: str, mix: bool = True, loops: bool = True,
          bounce: bool = True, verify: bool = True, close: bool = False) -> dict:
    """Make the song in Logic and report on it (see module docstring). ``report.json`` is
    written in ``out_dir`` also when a step fails (``error`` and the steps so far)."""
    from cli_anything.logic_pro.core import project as project_mod

    spec = validate(spec)
    out = Path(os.path.realpath(os.path.expanduser(out_dir)))
    slug = _slug(spec.get("title") or spec["genre"])
    bundle = out / f"{slug}.logicx"
    # a song gets a folder of its own (X1 C2): song.yaml, the MIDI and report.json would
    # overwrite whatever is there before the build had even started
    if out.exists() and any(p.name != ".DS_Store" for p in out.iterdir()):
        raise FileExistsError(f"{out} is not empty; choose a new --out folder "
                              "(nothing in it was changed)")
    open_docs = project_mod.list_documents()
    if open_docs:
        raise RuntimeError("Close the open Logic project(s) first: "
                           + ", ".join(d["name"] for d in open_docs))
    out.mkdir(parents=True, exist_ok=True)
    steps: list[dict] = []
    warnings = list(spec.get("warnings", []))
    report: dict = {"title": spec.get("title"), "genre": spec["genre"], "tempo": spec["tempo"],
                    "key": spec["key"], "bars": total_bars(spec), "project": str(bundle)}
    try:
        _build(session, spec, out, slug, bundle, report, steps, warnings, mix, loops, bounce,
               verify, close)
    except Exception as exc:
        report.update(ok=False, error=f"{type(exc).__name__}: {exc}", steps=steps,
                      warnings=warnings)
        with open(out / "report.json", "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, default=str)
        raise
    report["report"] = str(out / "report.json")
    return report


def _build(session, spec, out, slug, bundle, report, steps, warnings, mix, loops, bounce, verify,
           close) -> None:
    from cli_anything.logic_pro.core import audio as audio_mod
    from cli_anything.logic_pro.core import library
    from cli_anything.logic_pro.core import loops as loops_mod
    from cli_anything.logic_pro.core import midi as midi_mod
    from cli_anything.logic_pro.core import project as project_mod
    from cli_anything.logic_pro.core import projectdata

    problems: list[str] = []     # why the build is not ok (X1 C15, C16, C33)

    def step(name, fn, *a, **kw):
        t0 = time.monotonic()
        try:
            result = fn(*a, **kw)
            steps.append({"step": name, "ok": True, "seconds": round(time.monotonic() - t0, 1)})
            return result
        except Exception as exc:
            steps.append({"step": name, "ok": False, "seconds": round(time.monotonic() - t0, 1),
                          "error": f"{type(exc).__name__}: {exc}"})
            raise

    # an unmeasured first sound is played once and its octave cached, so the part is written
    # where it sounds right (core/octave.py); before song.yaml, which then has the transpose
    from cli_anything.logic_pro.core import octave
    found = octave.prepare(spec, lambda sound, role: step(
        f"measure {sound}'s octave", octave.measure, session, sound, role))
    warnings += [w for w in found if w not in warnings]     # the brief may have said it
    save_spec(spec, str(out / "song.yaml"))     # kept even when a step below fails
    spec = record_performances(session, spec, step)  # the song owns its drums from here (X1 C17)
    save_spec(spec, str(out / "song.yaml"))
    midi_path = str(out / f"{slug}.mid")
    info = step("render MIDI", render, spec, midi_path, overwrite=True)
    warnings += [w for w in info.get("warnings", []) if w not in warnings]
    report["drums"] = drum_stats(spec)
    order = info["track_order"]
    step("import into a new project", midi_mod.import_midi, session, midi_path, new_project=True)
    step("save project", project_mod.save_project, session, str(bundle))
    loaded = []
    for i, name in enumerate(order, 1):
        part = next(p for p in spec["parts"] if p["name"] == name)
        errors = []
        for sound in _sounds(part):
            # the i-th imported track by position; a kit loaded above renumbers it (24 pads)
            from cli_anything.logic_pro.utils import macos_bridge as bridge
            number = bridge.logic_track_headers()[i - 1]["index"]
            try:
                r = step(f"load {sound} on track {number} ({name})", library.load_sound, session,
                         sound, number)
                loaded.append({"part": name, "track": number, "sound": r["loaded"], "tried": errors})
                break
            except bridge.SAFETY_ERRORS:
                raise           # not a missing sound: Logic must not be driven further (X1 C7)
            except (LookupError, RuntimeError, ValueError, TimeoutError) as exc:
                errors.append(f"{sound}: {exc}")
        else:
            raise RuntimeError(f"no sound loaded for {name}: {errors}")
        if errors:
            warnings.append(f"{name}: fell back after {errors}")
            if part["role"] == "drums":
                clash = pad_conflicts(part, loaded[-1]["sound"],
                                      {n.pitch for n in part_notes(spec, part)})
                warnings += [f"{name}: {c}" for c in clash]
    placed = []
    if loops:
        starts = {s["name"]: s["start_bar"] for s in timeline(spec)}
        for lp in spec.get("loops", []):
            bar = starts[lp["section"]]
            r = step(f"place loop {lp['name']} at bar {bar}", loops_mod.place_loop, session,
                     lp.get("id") or lp["name"], bar)
            placed.append({"name": lp["name"], "bar": bar, "track": r.get("track"),
                           "warnings": r.get("warnings", [])})
            warnings += [f"loop {lp['name']}: {w}" for w in r.get("warnings", [])]   # X1 C16
    faders = []
    if mix:
        from cli_anything.logic_pro.core import mcu
        from cli_anything.logic_pro.core import mix as mix_mod
        levels = spec.get("mix", {})
        targets = [(l["track"], levels.get(next(p["role"] for p in spec["parts"] if p["name"] == l["part"])))
                   for l in loaded]
        targets += [(p["track"], levels.get("loops")) for p in placed if p.get("track")]
        # Logic numbers tracks counting a closed Track Stack's members (a DMD kit's 24 pads make
        # the next track 28); Mackie strips follow the mixer, i.e. the order of the visible tracks.
        strips = {t: v["strip"] for t, v in mix_mod.track_strips().items()}
        moves = []
        for track, db in targets:
            if db is None or float(db) == 0.0:   # 0 dB is Logic's default
                continue
            strip = strips.get(track)   # global strip number: the surface banks to it (D0)
            if strip is None:
                warnings.append(f"track {track} has no mixer strip in the track list; "
                                f"its fader stays at 0 dB (wanted {db} dB)")
                continue
            moves.append((track, strip, db))
        # D19: one surface connection for every fader, each still read back
        t0 = time.monotonic()
        with mcu.surface_session() as (b, _info):
            steps.append({"step": "connect surface", "ok": True,
                          "seconds": round(time.monotonic() - t0, 1)})
            for track, strip, db in moves:
                r = step(f"fader {strip} (track {track}) to {db} dB", mcu.set_fader, b, strip,
                         float(db))
                # shown_db: what Logic printed while the fader moved (Rise Line, 2026-12-12: one
                # fader read back -8.1 for -8.0 once, not reproduced; this tells search from readback)
                applied = r.get("verified") is not False
                faders.append({"track": track, "strip": strip, "db": db, "shown_db": r.get("db"),
                               "readback_db": r.get("readback_db"), "verified": r.get("verified"),
                               "applied": applied, "retried": r.get("retried", False)})
                if not applied:     # X1 C16: a move Logic did not take is not a mix
                    problems.append(f"fader {strip} (track {track}): wanted {db} dB, Logic shows "
                                    f"{r.get('readback_db')} dB")
            out_strip = step("find St Out strip", mix_mod.output_strip, b)
            r = step(f"St Out (strip {out_strip}) to {HEADROOM_DB:g} dB", mcu.set_fader, b, out_strip,
                     HEADROOM_DB)
            report["headroom"] = {"strip": out_strip, "db": HEADROOM_DB,
                                  "readback_db": r.get("readback_db"), "verified": r.get("verified"),
                                  "applied": r.get("verified") is not False}
            if not report["headroom"]["applied"]:
                problems.append(f"St Out (strip {out_strip}): wanted {HEADROOM_DB:g} dB, Logic "
                                f"shows {r.get('readback_db')} dB")
    step("save project", project_mod.save_project, session)
    report.update(chords=info["chords"], midi=midi_path, sounds=loaded, loops=placed, mix=faders)
    # D6: the section markers as Logic holds them (File > Export writes the marker track)
    back = step("read markers back", midi_mod.export_midi, session, str(out / f"{slug}-readback.mid"),
                "all")
    found = {(round(m["beat"], 3), m["text"]) for m in back["midi"].get("markers", [])}
    missing = [m["text"] for m in info["markers"] if (round(m["beat"], 3), m["text"]) not in found]
    report["markers"] = {"expected": info["markers"], "found": back["midi"].get("markers", []),
                         "missing": missing, "passed": not missing}
    if verify:
        v = step("verify every part", audio_mod.verify, session, midi_path, str(out / "stems"),
                 key=spec["key"])
        report["verify"] = {
            "state": v.get("state", "verified" if v["passed"] else "failed"),
            "passed": v["passed"], "failures": v["failures"], "inconclusive": v["inconclusive"],
            "unverified": v.get("unverified", []),
            "tracks": [{"track": t.get("index"), "name": t.get("name"),
                        "midi_track": t.get("midi_track"), "passed": t.get("passed"),
                        "checks": [{"piece": c["piece"], "passed": c["passed"],
                                    **{k: c[k] for k in REPORT_CHECK_KEYS if c.get(k) is not None}}
                                   for c in t.get("checks", [])]} for t in v["tracks"]],
            "stems_dir": v["stems_dir"], "warnings": v["warnings"]}
    if bounce:
        wav = str(out / f"{slug}-mix.wav")   # bounce refuses a name stem already in the folder
        bnc = step("bounce", audio_mod.bounce, session, wav, start_bar=1,
                   end_bar=total_bars(spec) + 1)
        report["bounce"] = {"path": bnc.get("output"), "analysis": bnc.get("analysis"),
                            "settings": bnc.get("settings"), "warnings": bnc.get("warnings", [])}
        warnings += [f"bounce: {w}" for w in bnc.get("warnings", [])]     # X1 C16
        from cli_anything.logic_pro.core import analysis
        report["energy"] = step("measure section energy", analysis.section_energy,
                                analysis.load_audio(bnc.get("output")), float(spec["tempo"]),
                                timeline(spec))
        judged = [t for t in v["tracks"] if t.get("stem")] if verify else []
        stems = [t["stem"] for t in judged]
        if stems:
            # X1 C33: the stems prove each part plays; this proves the bounce delivers them,
            # each stem at the level the build set (Missing Eight: a muted 808 passed a floor)
            report["mix_contribution"] = step(
                "compare the bounce with the stems", analysis.mix_contribution,
                analysis.load_audio(bnc.get("output")),
                (analysis.load_audio(p) for p in stems), float(spec["tempo"]), timeline(spec),
                expected_db=[set_level(report, t.get("index")) for t in judged])
            mc = report["mix_contribution"]
            for st, path in zip(mc["stems"], stems):
                st["stem"] = path
            warnings += [f"bounce: {os.path.basename(st['stem'])} {st['reason']}"
                         for st in mc["stems"] if st["passed"] is None and st.get("reason")]
            if mc["passed"] is False:
                problems += [f"bounce, {sec['name']} (bar {sec['start_bar']}): {sec['reason']}"
                             for sec in mc["sections"] if sec["passed"] is False] + \
                            [f"bounce: {os.path.basename(st['stem'])} {st['reason']}"
                             for st in mc["stems"] if st["passed"] is False] or \
                            ["the bounce does not hold the stems' parts (mix_contribution)"]
    e = step("explain saved project", projectdata.explain, str(bundle))
    report["explain"] = e["summary"]
    if close:
        # the build's own project, already saved once: the bounce leaves it modified, and close
        # refuses a modified document without save or discard (X1 C1), so the build saves it
        step("close project", project_mod.close_project, session, save=True)
    # X1 C15: construction and verification are reported apart; no build passes unverified
    # silently, and a verification without evidence for every part is labelled "incomplete"
    # (C10), not "verified"; only failed checks make the build fail
    report["verification"] = report["verify"]["state"] if verify else "not verified"
    if verify and report["verify"]["state"] == "failed":
        problems.append("verification failed")
    if bounce and (report["bounce"].get("analysis") or {}).get("silent", True):
        problems.append("the bounce is silent")
    if not report["markers"]["passed"]:
        problems.append(f"section markers missing in Logic: {report['markers']['missing']}")
    if bounce and report["energy"]["passed"] is False:
        problems.append("a lift section does not rise (energy)")
    warnings += [p for p in problems if p.startswith(("fader", "St Out"))]
    ok = not problems
    report.update(ok=ok, problems=problems, steps=steps, warnings=warnings,
                  seconds=round(sum(s["seconds"] for s in steps), 1))
    with open(out / "report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)
