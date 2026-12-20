# cli-anything-logic-pro

Agent-usable CLI + REPL for **Apple Logic Pro** on macOS, built with the
[CLI-Anything](https://github.com/HKUDS/CLI-Anything) methodology. It drives the real
Logic Pro through AppleScript (Standard Suite) and macOS Accessibility, and verifies
results from the files Logic writes. It never edits `.logicx` internals.

## Requirements

1. macOS with **Logic Pro 11.x/12.x** installed (hard dependency; tested on 12.4, built on 11.2.2;
   see `LOGIC.md` §5 for what changed in 12):
   <https://apps.apple.com/app/logic-pro/id634148309>
2. Python ≥ 3.10.
3. Permissions for the app that runs the CLI (Terminal, iTerm, VS Code, Claude…):
   - **Automation** (System Settings → Privacy & Security → Automation): Logic Pro, System Events.
     Needed for project/document commands.
   - **Accessibility** (System Settings → Privacy & Security → Accessibility). Needed
     for transport, tracks, import/export and bounce. Restart the terminal app after enabling.
4. The Logic window must be on the visible screen for track selection (it posts real clicks),
   and the Mac must be unlocked (a locked screen hides all windows from Accessibility).

## Install

```bash
cd logic-pro/agent-harness
python3 -m pip install -e .
cli-anything-logic-pro doctor
```

## Usage

```bash
cli-anything-logic-pro                       # interactive REPL
cli-anything-logic-pro --json doctor         # permission + install check
cli-anything-logic-pro midi create song.mid --notes "@Am:2 @F:2 @C:2 @G:2" --notes "A2:2 F2:2 C3:2 G2:2" --tempo 92
cli-anything-logic-pro midi import song.mid --new-project
cli-anything-logic-pro project save ~/Music/Sketch.logicx
cli-anything-logic-pro track add instrument --name Pad
cli-anything-logic-pro transport goto 2
cli-anything-logic-pro audio bounce ~/Music/sketch.wav   # whole song, one 24-bit WAV, not normalized (settings read back)
cli-anything-logic-pro audio bounce ~/Music/sketch.aif --bit-depth 16 --sample-rate 48000 --mp3 --end 9
cli-anything-logic-pro audio verify --midi song.mid --strict   # prove every part is audible
cli-anything-logic-pro genres show trap                   # tempo, swing, real kits/patches/loops, arrangement
cli-anything-logic-pro mix set 2 --volume -6 --pan -20 --mute   # by Logic's track number; each value read back
cli-anything-logic-pro mix status                         # every track: volume, pan, mute, solo, sends, inserts
cli-anything-logic-pro mix send 2 --bus 1 --level -8      # send to Bus 1; Logic creates "Aux 1" (created_strips)
cli-anything-logic-pro mix insert "Aux 1" ChromaVerb      # a reverb on the bus (empty slot only; read back)
cli-anything-logic-pro fx params 2                         # every parameter of track 2's insert 1 (names, values)
cli-anything-logic-pro fx set 2 HiShGa -6                  # one parameter by its LCD name or index; read back
cli-anything-logic-pro fx set 2 LoCutF 180 HiShGa -6     # several pairs in one opening of the plug-in (faster)
#   page maps are kept in ~/.cli-anything-logic-pro/fx_pages.json: a second call on a plug-in skips the page walk
cli-anything-logic-pro surface status                     # every mixer strip as a Mackie Control: names, dB, mute (no AX)
cli-anything-logic-pro surface fader 10 -6                 # any strip (banks); Logic reads the level back
cli-anything-logic-pro sounds search "808" --type kit --genre trap   # search the installed library
cli-anything-logic-pro sounds load "Dusty Fingers" --track 2         # put that kit on track 2
cli-anything-logic-pro midi create gm.mid --key "G minor" --tempo 90 --notes "G2:16 F2:16"   # 8 bars; key -> project key on import
cli-anything-logic-pro sounds place "Cop Show Clav 04" --bar 5        # Apple Loop on bar 5 (12.4 plays it at its own tempo)
cli-anything-logic-pro audio verify --midi gm.mid --key "G minor" --strict   # loops on the grid and in key
cli-anything-logic-pro midi create dembow.mid --pattern "Deep Dembow Beat" --swing 56 --bars 4 --tempo 95   # Logic step pattern, swung
cli-anything-logic-pro midi create trap.mid --key "G minor" --pattern "808 Bass Machine 01" --notes "@i:4 @VI:4 @III:4 @VII:4"   # pattern moved to G minor + Roman chords
cli-anything-logic-pro midi pattern-region "Running Wild Bass" --track 2 --at 1   # real Logic pattern region (needs ⌃⌥⇧⌘P = Create Pattern Region/Cell)
cli-anything-logic-pro midi pattern-diff "Running Wild Bass" out.mid --key "A major" --beats 16   # Logic's export vs the rendering, note for note
cli-anything-logic-pro midi progressions --genre lofi --key D   # progression bank per genre
cli-anything-logic-pro --json project info
cli-anything-logic-pro project explain ~/Music/Sketch.logicx   # tracks, patches, plug-ins, regions from the file
cli-anything-logic-pro project diff before.logicx               # what changed in the open document since that save
cli-anything-logic-pro song brief "dusty boom-bap, G minor" --out song.yaml   # brief -> editable song.yaml
cli-anything-logic-pro song brief "house" --title "Night Shift" --out ns.yaml  # seed from the title: key, chords, tempo, drum style, sounds vary per song (--seed 1 = genre defaults)
cli-anything-logic-pro song brief "heartbroken r&b" --title "Last Call" --out lc.yaml  # an emotion word sets mode, key, chords (7ths, 9ths, suspensions), tempo and voicing
cli-anything-logic-pro song build song.yaml --out ~/Desktop/beat --close     # project + verified parts + section markers + bounce + report.json (hook louder than verse)
#   song.yaml fx parts lead into each hook/drop: swell (Cymbal Swell, peaks on the downbeat), riser (CC11 + CC74 ramp), filter sweep (CC74 0 -> the patch's measured home); verify checks each rises
cli-anything-logic-pro song drums song.yaml                   # drums per section: kick steps, hats/ghosts per bar, swing, fills
cli-anything-logic-pro song drummer "Neo Soul" --tempo 88     # record a Drummer style's 8 bars once (drums `source: drummer`)
cli-anything-logic-pro track chords-fill 1                   # fill the Chord Track from track 1's regions (needs ⌃⌥⇧⌘A / ⌃⌥⇧⌘Y)
cli-anything-logic-pro project chords                         # read the Chord Track back
cli-anything-logic-pro track session-player bass --to-midi   # Session Player track (follows the Chord Track), region converted to MIDI
cli-anything-logic-pro track session-player drummer --style "Modern R&B"   # a Drummer with a chosen style (and its kit)
```

Exit codes: `0` ok, `1` error, `2` usage, `3` macOS permission denied, `4` `audio verify --strict` failed or `song build` not ok.
See `LOGIC.md` for every AppleScript/AX mapping and known Logic hazards, and
`skills/cli-anything-logic-pro/SKILL.md` for the agent guide.

## Tests

```bash
python3 -m pytest cli_anything/logic_pro/tests -m "not gui and not library"   # unit tier, seconds, no Logic GUI
CLI_ANYTHING_FORCE_INSTALLED=1 python3 -m pytest cli_anything/logic_pro/tests -m smoke -v -s   # < 5 min
CLI_ANYTHING_FORCE_INSTALLED=1 python3 -m pytest cli_anything/logic_pro/tests -m c3 -v -s      # one milestone
CLI_ANYTHING_FORCE_INSTALLED=1 python3 -m pytest cli_anything/logic_pro/tests/ -v -s           # everything
```

Markers (`pytest.ini`): `gui`, `library`, `smoke`, `slow`, `core`, `verify`, `bounce`, `readback`, `placement`, `c1`-`c5`, `d0`.
The E2E suite shares one sound catalogue (`~/.cli-anything-logic-pro/e2e-catalog.db`, set with
`CLI_ANYTHING_LOGIC_PRO_CATALOG`); its first build takes ~2.5 min with the library on an external drive.

The E2E suite opens, saves and closes projects in the running Logic Pro (in temp
directories) and moves the mouse pointer. Do not use Logic while it runs.

## License

MIT (see `LICENSE` at the repository root); `utils/repl_skin.py` is Apache-2.0 (CLI-Anything).
Not affiliated with or endorsed by Apple Inc. Logic Pro is a trademark of Apple Inc.
