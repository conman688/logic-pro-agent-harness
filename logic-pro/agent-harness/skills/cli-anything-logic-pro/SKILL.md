---
name: "cli-anything-logic-pro"
description: >-
  Control Apple Logic Pro on macOS from the command line: create projects with a
  given tempo/meter, generate MIDI from note/chord text, import MIDI and audio,
  add/list/select/rename tracks, move and read the playhead, play/stop/record,
  export MIDI and bounce audio with verified output. JSON output for agents.
---

# cli-anything-logic-pro

CLI harness for **Apple Logic Pro** (macOS). It drives the real app through
AppleScript (Standard Suite) and Accessibility, and verifies results from Logic
itself: saved `MetaData.plist`, the live track headers, the Go To Position window,
and rendered files. It never edits `.logicx` internals.

## Prerequisites

- macOS + Logic Pro (hard dependency). Python ≥ 3.10.
- Install: `cd logic-pro/agent-harness && python3 -m pip install -e .`
- Permissions for the app running the CLI:
  - **Automation** → Logic Pro, System Events: project/document commands.
  - **Accessibility**: transport, tracks, import/export, bounce.
- Always start with: `cli-anything-logic-pro --json doctor`. Check
  `ready_project_ops` and `ready_gui_ops`, and relay `hints` to the user if false.

## Command groups

| Group | Commands | Permission |
|---|---|---|
| `doctor` | environment + permission probe | none |
| `project` | `new PATH [--tempo] [--time-signature]`, `open PATH`, `save [PATH]`, `close [--save]`, `info [PATH]`, `list`, `regions`, `explain [PATH] [--notes]`, `diff A [B]` | Automation (`regions`: Accessibility; `explain`/`diff` with paths: none) |
| `transport` | `play`, `stop`, `toggle`, `record`, `goto POS`, `position`, `status` | Accessibility |
| `track` | `add audio\|instrument\|external-midi [--name] [--count]`, `session-player drummer\|bass\|keyboard [--style S] [--default-chords] [--to-midi]`, `chords-fill N`, `list`, `select N` | Accessibility |
| `midi` | `create OUT --notes SPEC… [--key K] [--track-program N…] [--drums SPEC [--drum-kit KIT] [--drum-name NAME]]… [--pattern NAME…] [--bars N] [--swing PCT] [--humanize MS] [--humanize-velocity N] [--ghost-notes PCT] [--seed N] [--probability seeded\|all]`, `inspect FILE`, `pattern NAME`, `pattern-region NAME --track T [--at BAR]`, `pattern-diff NAME EXPORT.mid [--key K] [--beats N] [--start-bar B]`, `progressions [--genre G] [--key K]`, `import FILE [--new-project] [--import-tempo] [--at BAR [--track T]]`, `export OUT [--scope all\|selection]` | create/inspect/pattern/progressions: none; import --new-project: Automation; others: Accessibility |
| `audio` | `import FILE [--track N] [--bar N]`, `bounce OUT [--format wav|aiff|caf] [--bit-depth 16|24|32] [--sample-rate HZ] [--normalize off|on|overload-only] [--mp3] [--start BAR] [--end BAR]`, `inspect FILE`, `stems DIR`, `verify [--midi FILE] [--key K] [--strict]`, `analyze FILE [--midi FILE --midi-track N]` | import/bounce/stems/verify: Accessibility; inspect/analyze: none |
| `sounds` | `index`, `search [TEXT] [--type] [--genre] [--instrument] [--key] [--bpm] [--loop-kind]`, `info ID\|NAME`, `stats` | none (reads the installed library) |
| `sounds load` | `load ID\|NAME [--track N] [--allow-incomplete]` | Accessibility (Library pane) |
| `sounds place` | `place LOOP --bar N [--track N] [--as-midi [--patch P] [--transpose N]]` | Accessibility |
| `mix` | `status [--no-levels] [--no-sends] [--no-inserts]`, `set TRACK [--volume DB] [--pan -64..63] [--mute\|--unmute] [--solo\|--unsolo]`, `send TRACK [--bus N] [--level DB\|-inf] [--slot 1-8] [--remove]`, `insert TRACK\|"Aux N" PLUGIN [--slot 1-8]` | Accessibility (track list only) + the Mackie Control |
| `surface` | `status [--no-levels]`, `fader STRIP DB`, `pan STRIP -64..63`, `set STRIP mute\|solo\|rec on\|off` | none (virtual MIDI port as a Mackie Control) |
| `genres` | `list`, `show NAME [--examples N]` | none (reads the catalogue) |
| `song` | `brief TEXT [--out YAML] [--length full\|short] [--seed N] [--title T]`, `render SPEC OUT.mid`, `drums SPEC`, `drummer STYLE --tempo BPM [--force]`, `build SPEC\|"BRIEF" --out DIR [--length] [--seed] [--title] [--no-mix] [--no-loops] [--no-bounce] [--no-verify] [--close]` | brief/render/drums: none; drummer, build: Automation + Accessibility |
| `launch` | start Logic and close launch popups | Automation + Accessibility |
| `session` | `status`, `undo`, `redo`, `history`, `reset` | none |
| `repl` | interactive mode (default with no subcommand) | — |

### MIDI note grammar (`midi create --notes`)

Tokens separated by spaces/commas: `HEAD[:BEATS[:VELOCITY]]`.
`HEAD` = `C4` / `F#3` / `Bb2` / `60`, a chord `C4+E4+G4`, a chord symbol `@Am`,
`@G7`, `@Fmaj7`, `@Bdim`, `@Dsus4`, a Roman numeral in `--key` (`@i @VI @ii7 @V7 @bVII
@vii° @iiø7`; in a minor key `VI` = the 6th of natural minor, `V` = major), or a rest `r`.
Each `--notes` becomes one track.
Default naming is C4 = MIDI 60; pass `--middle-c C3` to match Logic's display.
`--key "G minor"` writes a key signature; `midi import --new-project` makes it the
project key (needed for loop key checks).

`--drums SPEC` adds one drum track on General MIDI channel 10 (Logic assigns a drum
kit, e.g. SoCal). Same grammar, with drum names: `kick`, `snare`, `rim`, `clap`,
`hat`, `ohat`, `pedalhat`, `crash`, `ride`, `ridebell`, `splash`, `tom_lo`, `tom_mid`,
`tom_hi`, `floortom`, `tamb`, `cowbell`, `shaker`, `clave` (or GM note numbers).
Example 1-bar groove: `kick+hat:0.5:100 hat:0.5:55 snare+hat:0.5:95 hat:0.5:55 hat:0.5:65 kick+hat:0.5:90 snare+hat:0.5:95 hat:0.5:55`.
`--notes` and `--drums` must cover the same number of beats if they should end together.

Choosing sounds: Logic picks patches from General MIDI program changes on import.
`--track-program N` (one per `--notes`, in order) sets each track's GM program, and
`--drum-kit` picks the kit (`808`, `standard`, `room`, `power`, `electronic`, `dance`,
`jazz`, `brush`, `orchestra`, or a number). Every melodic track gets a program change
(default 0, Studio Grand): Logic's own default for MIDI channel 2, "Epic Cloud Formation", blocks
Logic 12.4 for minutes because samples are missing. Observed mapping (11.2.2, same on 12.4): 0 → Studio
Grand, 4 → Classic Electric Piano, 38 → Pulse Bass (on 12.4 it sounds an octave below the written notes), 48 → String Ensemble, 73 → Flute Solo;
kits: standard → SoCal, room → Retro Rock, power → Tough Kit (kick only), 808/electronic →
Drum Synth Kit (kick only), dance/jazz → Roots, brush → Orchestral Kit. Confirm with `track list`.
Better: import, then `sounds load KIT --track N` any kit from the library (see below).

**Kit caveat (measured):** only `standard` (SoCal) and `room` (Retro Rock) load full kits
with real snare and hats. `808`/`electronic` (Drum Synth Kit) and `power` (Tough Kit) load
**kick-only** patches: every note, snare and hats included, plays a kick. Put the whole
beat on `--drum-kit standard`. `--drums`/`--drum-kit`/`--drum-name` can repeat to layer
kits, but an 808 sub-kick layer is ~17 dB hotter than the SoCal snare and buries it.
Verify drums with a drums-only bounce (`audio inspect` shows level; check >5 kHz for hats).

## Step patterns, groove and progressions (`midi create --pattern`)

Logic's 202 factory Step Sequencer patterns (drums, bass, chords, melodic) render to MIDI
tracks by name: list them with `sounds search --type pattern [--genre G]`, read one with
`midi pattern NAME --json` (rows, pitches, step grid `x..x`, rate, swing, scale).

```bash
cli-anything-logic-pro --json midi create beat.mid --pattern "Deep Dembow Beat" --swing 56 \
    --bars 4 --tempo 95 --drum-kit standard
cli-anything-logic-pro --json midi create song.mid --key "G minor" --tempo 140 \
    --pattern "808 Bass Machine 01" --notes "@i:4 @VI:4 @III:4 @VII:4" --bars 4
cli-anything-logic-pro --json midi progressions --genre trap --key "G minor"
```

- Drum patterns become channel-10 tracks (load a real kit afterwards with `sounds load`);
  melodic patterns become melodic tracks and, with `--key`, move the way Logic moves them
  in a project in that key: by the raw root difference (C major → A major = +9), major ↔
  minor by scale degree; no stored scale = C major; scale Off is not moved (its key is
  estimated and reported, `key_moved: false`). `patterns[]` in the result reports
  `source_key`, `source_key_from`, `transpose`, `mode_mapped`, dropped notes.
- `--bars` sets the pattern length (default: its loop, in whole bars). Steps with a chance
  are rolled per `--seed` (same seed, same file); `--probability all` plays every step.
- Groove for every track, in this order: `--ghost-notes P` (quiet snares next to snare
  hits, drum tracks), `--swing 50-75` (1/16 grid; patterns on their swing grid, 1/8 or 1/16),
  `--humanize MS` / `--humanize-velocity N`. `midi inspect` shows `swing_16th` per track.
- The rendering matches Logic 12.4's own pattern playback note for note (41 patterns in a
  C major project, 7 in A major; probability steps and random-order rows excepted).
- A real Logic pattern region: `midi pattern-region NAME --track 2 --at 1` (needs *Create
  Pattern Region/Cell* on ⌃⌥⇧⌘P in Logic's Key Commands; the track needs no region at that
  bar). `midi export` then `midi pattern-diff NAME out.mid --key K --beats 16 --start-bar 1`
  checks it against the rendering (`exact`, plus the unmatched note-ons/offs).

## Find real sounds in the installed library (`sounds`)

`sounds search` queries one catalogue of everything Logic installed: Drum Machine /
Drum Kit Designer / Producer **kits** (with pad maps), **patches** (by category path and
tags), **Apple Loops** (genre, instrument, key + major/minor, tempo, mood descriptors,
audio vs MIDI), **Session Player** styles (style → default kit + tempo), Step Sequencer
**patterns**, project **templates** and plug-in **presets**. Results hide items whose
samples are missing (`--include-incomplete` shows them, `complete: false`). On Logic 12 the
catalogue reads `Logic Pro Library.bundle` (what the Library pane lists; 233 kits, 2,138
patches, 24,382 loops on 12.4) and checks samples against the bundle: 117 patches are incomplete
there and loading one blocks Logic for minutes, so never force them with `--allow-incomplete`.
The first build takes ~2.5 min when the library is on an external drive; it is cached after
that (`CLI_ANYTHING_LOGIC_PRO_CATALOG` points several homes at one catalogue).

```bash
cli-anything-logic-pro --json sounds search "808" --type kit --genre trap
cli-anything-logic-pro --json sounds search --type loop --genre "hip hop" --instrument Keyboards --key "G minor" --bpm 80-95
cli-anything-logic-pro --json sounds search --type session_player --genre "boom bap"   # -> Dusty Fingers @ 86 BPM
cli-anything-logic-pro --json sounds info "Dusty Fingers"                              # pad map: note -> piece
```

Genres: hip hop, boom bap, trap, lofi, r&b, house, techno, edm, electronic, pop, rock,
funk, jazz, reggaeton, cinematic, ambient, world, country, songwriter (aliases such as
hip-hop, rnb, lo-fi, dembow). Sub-genres (boom bap, trap) also return their parent's
loops. Use a kit's **pad map** (`sounds info`) to write drum notes that hit the right
pads. The catalogue rebuilds itself when the library changes (`sounds index` forces it).
Put loops into a song with `sounds place` (below).

## Put a real kit or patch on a track (`sounds load`)

```bash
cli-anything-logic-pro --json sounds load "Dusty Fingers" --track 2   # kit by exact name
cli-anything-logic-pro --json sounds load "Byte Bass" --track 1       # synth patch
```

Loads through Logic's Library pane and confirms the patch name it shows (`loaded`,
`previous`, `track_name`, and the kit's `pads`). Use it to replace the GM kits that MIDI
import picks: import with any `--drum-kit`, then `sounds load` a real kit onto the drum
track and run `audio verify`. Rules: `Instrument/…` sounds need a software instrument
track, `Audio/…` sounds an audio track (else `LookupError`, exit 1); kits with missing
samples are refused unless `--allow-incomplete`. Without `--track` the sound goes to the
track selected in Logic. Write drum notes from the kit's `pads` (most Drum Machine kits
use 36 kick, 38 snare, 42 closed hat).

## Put an Apple Loop on bar N (`sounds place`)

```bash
cli-anything-logic-pro --json sounds search --type loop --genre "hip hop" --instrument Keyboards --key "G minor" --bpm 85-95
cli-anything-logic-pro --json sounds place "Cop Show Clav 04" --bar 5               # audio, new audio track
cli-anything-logic-pro --json sounds place "Right Vibe Wah Clav 01" --bar 5 --as-midi # MIDI notes + library patch
```

- Logic 12.4 plays an imported loop at **its own tempo** (11.2.2 stretched it) and does **not**
  transpose it: search with `--bpm` equal to the project tempo and `--key` matching the song.
  Result `warnings` flag a tempo or key mismatch and a region that did not end where the tempo
  says it should.
- Default (any loop): imports the loop's audio (MIDI loops too: their exact sound) on a new
  audio track, or on `--track N` if that is an audio track (else `LookupError`, nothing created).
- `--as-midi` (MIDI loops only): new instrument track with the loop's notes, then loads a
  library patch (`--patch`, else the loop's own if it is one, else a category match;
  see `patch` / `patch_source`). `--transpose N` shifts the notes. The original loop's
  plug-in chain is not reproduced, so the sound can differ from the preview.
- The result's `region` is Logic's read-back (`start_bar`, `end_bar`). The project must
  already reach bar N (else `ValueError`): build the song first, then place loops.
- Apple's key tags can be wrong; `audio verify` measures the key.

## Start from a genre profile (`genres`)

`genres list` shows the 10 starter profiles (boom-bap, trap, lo-fi, house, techno, rnb, pop, rock,
reggaeton, cinematic; aliases such as "boom bap", "neo soul", "dembow" work). `genres show trap`
returns the profile checked against the installed library: `tempo` (min/default/max, `feel`),
`swing`, `key` (mode, common keys), `session_players` (style, default kit/sound and tempo),
`parts` (drums/bass/keys/lead/pad/pluck/strings/guitar/fx: `resolved` = real, complete kits and
instrument patches in order of preference; `unavailable` with the reason), `loops` (queries with
totals and example files), `patterns`, `progressions` (bank entries; add `--key` via
`midi progressions`), `arrangement` (sections and bars), `mix` (relative dB per part), `library`
(loop tempo quartiles and top keys for the genre). Use `parts.*.resolved[0].name` with
`sounds load`, the loop queries with `sounds search --type loop` / `sounds place`, and check `ok`.

## Brief to finished track (`song`)

```bash
cli-anything-logic-pro --json song brief "dusty boom-bap, G minor" --out song.yaml   # edit it if you like
cli-anything-logic-pro --json song build song.yaml --out ~/Desktop/beat --close       # or: song build "house track" --out DIR
```

- `song brief` reads a genre (any profile name or alias), an optional tempo ("88", "88 bpm") and key
  ("G minor", "Bb"), and writes a `song.yaml`: sections (intro/verse/hook… or `--length short` =
  4+8+8+4 bars), a progression from the bank, parts Drums/Bass/Keys (plus fx parts, below; plus
  Motif/Counter/Pad layers for hip hop and R&B, next item) with a `sound` list (real,
  complete library patches, first choice first) and the sections each plays, and a `mix` (relative
  dB). `warnings` say what was substituted. **No Apple Loop** (2026-12-12): a placed loop played
  once and vanished, and one clashed with the chords; `loops:` stays empty unless you write a loop
  (`{name, id, section}`) into song.yaml yourself, which `song build` still places.
- **Layers (H2)**: profiles with `layers:` (trap, drill, rnb, boom-bap) add three parts, each its
  own track and stem: **Motif** (a 2-bar bell/mallet ostinato from the key's tonic-triad tones, about
  C5-E6, the same cell over every chord; intro, hooks, outro, and every other 2 bars of a verse),
  **Counter** (a 2-4 note answer on beats 3-4 of every second bar, stepping to the next chord's tone,
  D4-G5: the gap a vocal leaves) and **Pad** (open whole-bar chords D3-D5, lifts and bridges only).
  With layers the Keys stay at or under C5 outside lifts and lose the lift's octave double. Sounds
  come from the profile's `motif`/`counter`/`pad` parts (falling back to `pluck`/`lead`/`strings`);
  levels `mix: {motif: -9, counter: -10, pad: -12}` unless the profile sets them. Other genres keep
  one Keys track.
- **Pass `--title` for every new song** (`song brief TEXT --title "Night Shift"`, `song build "BRIEF"
  --title T`). With no `--seed` the seed comes from the title (else the brief text), and it picks the
  key, progression, tempo, Drummer style and first bass and chord sound within the genre, so two
  house songs no longer come out alike; the same title rebuilds the same song. `--seed 1` = the
  genre's defaults (first key, first progression, default tempo, first style and sounds). A tempo
  or key in the brief always wins.
- **Instrument words pick sounds.** "guitar r&b", "piano hip hop", "trap with strings",
  "boom bap, harp": the word sets that part's sound (`song.INSTRUMENT_WORDS`: guitar, piano,
  e-piano/rhodes, wurli, organ, strings, harp, bells, pluck, kalimba, koto, flute, vibes,
  marimba), adding the layer if the genre has none. Layers vary by seed.
- **Brief words choose the parts.** "no drums", "without bass or pads" leave parts out;
  "drum beat", "just drums", "drums only" keep only the drums. No genre named: one that holds
  the tempo (rnb, boom-bap, trap, pop; R&B without a tempo), with a warning. A "no" list ends at
  a comma ("rnb, no pads, guitar" keeps the guitar); instrument names in it leave out that
  family, not the whole part ("no acoustic guitar", "no piano"). Two instruments for one part
  ("guitar and piano") each get a part. A left-out part needs no installed sound, and sections
  no part plays are dropped (a drum beat starts on bar 1). A number marked "bpm" is the tempo
  wherever "808" stands; "glides" / "no glides" and "808" are followed or the warning says why.
- **Trap 808s glide.** Spec `glides: true` (trap's default; needs `rhythm_section`): each new
  808 note slides in from the previous pitch (pitch bend over a 16th) and lifts hop an octave.
  Only 808s with a measured bend range of an octave glide (`song.BEND_RANGE`: Deep 808 Bass,
  Chrome 808 Bass); the brief picks one. A hand-edited spec with `glides: true` must give its
  bass `follow: kick` and sounds that share one measured range of 12+ semitones (validate).
- **Octaves are measured before placing.** `song build` plays an unmeasured sound once in a
  scratch project (~40 s, cached in `sound_shifts.json`) and transposes the part so it sounds in
  its role's register (bass an octave under the written notes). By hand:
  `sounds octave "Agile Synth Bass" --role bass` -> shift -24.
- **Name a feeling in the brief** (E1, the centrepiece: songs should make the listener feel
  something): `song brief "heartbroken r&b" --title T`. The first emotion word sets the harmony:
  heartbroken (sad, lonely, melancholy…), hopeful, nostalgic (bittersweet, wistful…), euphoric
  (happy, joyful…), romantic (love, smooth…), dark (sinister, eerie…), tense (anxious, suspense…),
  triumphant (epic, heroic…), peaceful (calm, mellow…), dreamy (ethereal, magical…), angry
  (aggressive, rage…), hype (turnt, energetic, banger…), longing (yearning, missing…), chill
  (laid-back, cruising…). It picks the mode and key (the genre's usual key in that mode, else the
  relative), one of 3-4 progressions written for that feeling (7ths, 9ths, suspensions, borrowed
  chords; `progression_why` says why), the tempo's place in the genre's range (sad slow, euphoric
  fast) and the `voicing` (`close` within an octave, intimate; `open` wider, airy). The genre still
  decides drums, sounds and tempo range, less any sound the emotion avoids (romantic: no organ
  under love-song chords; the user heard Stay Close's Soul Organ as "off"). A key of the other mode in the brief keeps the genre's
  chords (a warning says so). Without an emotion word the genre bank is used as before. All chord
  parts are voice-led (common tones held, smallest moves, smooth top line, no muddy low 2nds,
  no three voices within a major 3rd). Pop (`diatonic: true`) keeps an emotion's chords in key.
  Ask the user what they felt after a listen: that, not `verify`, is the test.
- `song build` (no open project allowed): renders the MIDI, imports it into a new project saved as
  `DIR/<title>.logicx`, loads each part's sound (falls back down the list), places any loop in the spec, sets
  faders over the Mackie Control (one connection for all, each read back, <1 s a fader) and St Out to −6 dB for headroom (`report.headroom`), saves, runs `audio verify` per part, bounces
  `DIR/<title>-mix.wav` and writes `DIR/report.json` (`ok`, `steps` with seconds, `sounds`, `loops`,
  `mix`, `verify`, `bounce.analysis`, `markers`, `energy`, `mix_contribution`, `explain`,
  `verification`, `problems`, `warnings`). `verification` is `verified`, `incomplete` (some part
  has no evidence: see `verify.unverified` / `verify.inconclusive`), `failed`, or `not verified`
  (`--no-verify`); the human output prints it. Exit code 4 when `ok` is false, with the reasons in
  `problems` (a failed part, a fader or St Out move Logic did not take, a silent bounce, a
  bounce that does not hold what the stems play (`mix_contribution`: per section, per bar for a
  band that falls short, and per stem against its fader plus St Out), a section marker Logic
  does not hold, or a hook/chorus/drop less than 1 dB louder than the section before it).
  Bounce warnings (a rendered format that differs from the request) are kept in
  `bounce.warnings` and `warnings`, and so is each stem too faint to judge in the bounce. On an exception the report
  has `error` and the steps so far.
- Sections (D6): the MIDI carries one marker per section ("Intro", "Verse", "Hook", "Verse 2" …),
  which Logic imports as arrangement markers; `report.markers` is read back from Logic's own MIDI
  export. Into each lift section (hook, chorus, drop) the bar before is a snare build (8ths, then
  16ths, crescendo, no hats); outside lifts parts play at 0.8 velocity and the bass at half gate;
  chord parts double their voicing an octave up in lifts; before a drop everything stops for half
  a beat. `report.energy` has each section's RMS (dBFS) in the bounce and the rise into each lift.
- **Transition effects (D6):** parts with `role: fx` and an `effect` lead into every lift entered
  from a section that is not one: `swell` (a reverse cymbal: "Cymbal Swell", tempo-synced, peaks on
  the downbeat), `riser` (a held "Zippy Build-Up" whose level and brightness the harness ramps
  with CC11 and CC74 over the last 2 bars) and `sweep` (a pad playing the chords while CC74 opens
  its filter to the patch's own sound and CC11 brings it in). `song brief` adds the genre's
  `transitions` (every genre a swell; electronic genres also a riser and a sweep; lo-fi a sweep),
  but only when the arrangement has a lift entered from a section that is not one (lo-fi's full
  `intro a b a outro` has none: no fx parts, a warning says so).
  A sweep needs a sound measured to answer CC74 (`song.CC74_HOME`: 14 synth pads, chords,
  leads, strings and Classic House Organ; never pianos, electric pianos, clavs or guitars), else the
  brief warns and leaves it out (drill today). Their faders use `mix.fx`. They play
  through the cut before a drop. `audio verify` checks an fx track (MIDI name `FX - …`) as an
  effect: it must rise ≥ 6 dB into the end of each note (`rise`) and, under a CC74 ramp, get 1.5 ×
  brighter (`brightness`); `report.verify.tracks[].checks` carry `min_rise_db` / `min_ratio`.
- **Drums (D18):** the Drums part has a `source`: `drummer` (`style:` a Session Player Drummer
  style such as "Modern R&B", "Neo Soul", "Boom Bap", "Trap", "Modern House", "Tech House"; the kit
  is the style's own, e.g. Slow Jam), `pattern` (`style:` an Apple drum step pattern such as "Slow
  Jam" or "Deep Dembow Beat", played as Logic plays it) or `grid` (`style:` one of the harness
  grooves; default the song's genre). `song brief` picks the Drummer where the genre has a style (a
  style named in the brief wins, even another genre's, longest name first: "modern hip hop" ->
  Modern Hip Hop, "dark trap with boom bap drums" -> trap with Boom Bap; the first genre named is
  the genre), else the genre's grid; "programmed" or "grid" in the brief forces the grid. Drum
  feel (H3), from brief words or set in the spec on the drums part: `hats: sparse` ("sparse/
  minimal hats": 8ths in lifts, quarters elsewhere) or `busy` ("busy/rolling/16th hats": 16ths
  everywhere, softer between the 8ths); `backbeat: late` ("late/lazy/laid back claps|snare") or
  `early` ("early/pushed claps"): the snares and claps on the backbeat (2 and 4, or 3 in half-time
  trap, read from the source) move 20 ms. Rhythm section (H4; trap, boom-bap, rnb profiles set
  `rhythm_section: true` in the spec): hats accented (quarters, 8ths at 0.8, 16ths and rolls under
  the 8th before), each hook/chorus/drop opens with a crash; on trap and boom-bap the bass part has
  `follow: kick`: a root on each kick, held to the next kick (2 beats at most), faded out
  with CC11 a 16th before the next backbeat, a kick too close to one left alone; no drums in a
  section, no bass there. Trap also sets `hat_rolls: true` (H4 step 2): the plan's hat rolls,
  one 8th of 1/32s or 16th-note triplets after an 8th hat, before a backbeat or the next bar,
  ramping up into it or down from it; every other hook bar, the end of each 4-bar phrase
  elsewhere; the source's own rolls (close hats off the 16th grid) give way, a swung 16th or a
  late 8th stays; swing leaves the rolls on their grid; `sparse` hats get none. Beat drops
  (trap, boom-bap, rnb set `breaks: true`; `song.break_plan(spec)` lists them): two drops,
  the drums and bass stopping in the build bar before the first hook (from beat 3 or 4) and
  before the last (the whole bar, or a kick-only bar then a stop at beat 3; a drumless
  section there, such as a bridge, is that drop already); one break in each verse or pre at
  every 8th bar (no drums or bass, a stop at beat 3, or the kick alone); keys, pads and the
  motif play through. The bass keeps the profile's sounds: trap's are 808 patches, boom-bap's
  soul basses (the sound is yours to choose). `ballad` in a brief, any genre: 70-74 BPM by
  seed (an explicit tempo wins; a tempo-range warning is expected) and `breaks: true`, e.g.
  `song brief "heartfelt pop love ballad"`. Any other brief word
  the harness cannot follow is named in a `not followed` warning: rephrase, or edit the spec. Grids: boom-bap, lo-fi, trap, house, techno, reggaeton, pop,
  rock, rnb, cinematic, uk-garage, drill, afrobeats, drum-and-bass, jersey-club, dancehall,
  neo-soul (4-bar variations, ghost notes, hat rolls incl. triplets, open hats). Every source:
  the hook/chorus/drop plays it in full; other sections drop ghosts, open hats and 16th hats; a
  section of 4+ bars ends on a snare fill; the bar before a lift is the build. A Drummer performance
  is recorded once per style and tempo (8 bars, scratch project closed unsaved, ~40 s) and cached:
  `song build` does it itself, or `song drummer "Neo Soul" --tempo 88` (no project open). The build
  writes the performance into `song.yaml`, so building that file again plays the same drums; delete
  the part's `performance` to record new ones. Drums playing alone lift into a hook or chorus with
  open off-beat hats, a crash every 4 bars and one more kick a bar. Kick, snare and hat roles come
  from the kit's own pad names (Platinum Cuts' "Kick 2" is pad 53), so an 808 on the kicks follows
  every kick the kit has; the build writes them as the drum part's `pads`, and `report.drums.no_role`
  lists pads with none (perc, fx). A key without a mode ("Bb") is major, with a warning. `song drums
  song.yaml` measures the drums per section (kick steps, hats and ghosts per bar, swing, fill and
  build bars); `song build` puts the same in `report.drums`. A grid or pattern keeps the song's
  swing only for grids; a Drummer or pattern keeps its own feel.
- A Drum Machine Designer kit is a Track Stack of 24 pad tracks; `sounds load` and `audio verify`
  close it. Logic still counts the pads, so the track after a kit on track 3 is **track 28**. Every
  `--track N` (and `track select N`, `chords-fill N`) is Logic's number, as `project regions` /
  `track list` report it, never a position; a track whose header is scrolled out of view (below
  the Tracks area or under an open editor) is scrolled into view first. `surface` strips are
  mixer positions (1…total, then St Out and Master).

### Blind auditions (`song audition`)

Let the listener choose instead of guessing. Two takes of one section, same title seed, sounds and
performances, that differ in one decision:

```bash
cli-anything-logic-pro song audition song.yaml --vary phrasing=answer,layered --out ~/Music/Logic/Two-Takes
```

- `phrasing=answer,layered`: the motif lets go before the counter's reply, or rings through it. It
  needs a motif and a counter, and shows only on a motif patch that holds its notes (strings,
  leads); bells, harp and marimba decay anyway. `voicing=close,open`: the chords.
- Writes `<Title> A.wav` and `<Title> B.wav` at one level, and `<Title> key.yaml`. Send the two WAVs
  only. Do not say or hint which is which: open the key after the listener has answered, then fill
  in its `listener` fields (keep: A, B, both or neither; the emotion; where; their words).
- Keep the choice in the song with `phrasing: answer` in song.yaml. One win holds for that song,
  not for every song.

## Session Player tracks (`track session-player`)

```bash
cli-anything-logic-pro --json track session-player bass --to-midi     # drummer | bass | keyboard
```

Adds a Session Player track with its default style (or, for the drummer, `--style "Modern R&B"`:
one of 30 Drummer styles, chosen in the sheet's style popup and read back before Create; the track
loads the style's kit) over the Create New Track sheet (AX only) and confirms it from the track list. Bass and keyboard follow the **Chord Track** (Logic's "Use Default
Chord Progression" is switched off; `--default-chords` keeps it). With an empty Chord Track the
Bass Player plays the key's tonic, so fill it first. `--to-midi` converts the new region to a MIDI
region so `midi export` can read the performance; `project regions` reports Session Player regions
as kind `session_player`.

```bash
cli-anything-logic-pro --json midi import chords.mid --new-project   # e.g. --notes "@i:4 @VI:4 @III:4 @VII:4"
cli-anything-logic-pro --json track chords-fill 1      # Analyze Chords + Apply Region Chords to Chord Track
cli-anything-logic-pro --json project chords           # the Chord Track: name, root, quality, bar
cli-anything-logic-pro --json track session-player bass --to-midi
```

`track chords-fill N` selects track N's regions and sends Logic's *Analyze Chords* (⌃⌥⇧⌘A) and
*Apply Region Chords to Chord Track* (⌃⌥⇧⌘Y). These key commands are not Logic defaults: they must
be assigned in *Key Commands > Edit* (a timeout error says so). Measured: the Bass and Keyboard
Players then play each chord's root in its bar; a converted Drummer region exports on channel 1 as
"Drummer - <style>", which `audio verify` checks as drums.

## Mix by track number (`mix`)

Prefer `mix` to `surface`: it takes Logic's track numbers (as `track list` reports them) and maps
each to its mixer strip, so a Drum Machine Designer kit above does not shift the target.

- `mix set 2 --volume -6 --pan -20 --mute --json`: any subset; one surface session; every value
  is read back from Logic (`set.volume/pan/mute/solo` with `value`, `was`, `verified`). Exits 4
  if any value does not read back as asked. Pan is Logic's knob, −64 (hard left) … 0 … +63.
- `mix status --json`: `tracks` (number, name, strip, `volume` dB, `pan`, `mute`, `solo`,
  `sends` [{`slot`, `dest` "Bus 1", `level` dB}], `inserts` [{`slot`, `plugin`}]) and
  `other_strips` (Aux N, St Out, Master, same fields, plus `kind`: `aux`/`output`/`master`). Insert names are Logic's LCD abbreviations
  (`ChrVer`, `Cha EQ`, `Comprs`). `--no-levels` skips the per-fader touch; `--no-sends` and
  `--no-inserts` skip the slot reads (each ~10 s per bank of 8 strips).
- `mix send 2 --bus 1 --level -8 --json`: points send slot 1 (`--slot`) of track 2 at Bus 1 and
  sets its level; any subset (`--level` alone needs an existing send; `-inf`/`off` turns it down).
  Logic creates an **Aux strip** for a bus that has none: `created_strips` names it (`["Aux 1"]`),
  with **no plug-in**. Levels land on the knob's nearest tick (~0.2 dB near 0 dB, ~2 dB near
  −40 dB): `set.level` has `value`, `was`, `tolerance`, `verified`. Max +6 dB. Exits 4 if a value
  does not read back. Auxes are not tracks: `track list` does not show them. `aux_strips` lists
  every Aux after the send: a patch may bring its own (Classic Suitcase: send 1 → Bus 1, Aux
  `LR/Lar` with a reverb), so `created_strips` is empty for a bus that already has an Aux.
  **A Drum Machine Designer kit owns low buses** behind Auxes that are not strips: a send there is
  put back and fails ("Bus 4 already feeds an Aux that is not a mixer strip"); use a higher bus
  (e.g. 12+). `--remove` deletes the send in `--slot`.
- `mix insert "Aux 1" ChromaVerb --json` (or a track number): inserts a plug-in by Logic's insert-list
  name (`ChromaVerb`, `SilverVerb`, `Space Designer`, `Stereo Delay`, `Channel EQ`, `Compressor`,
  …) into an **empty** slot (`--slot`, default 1); an occupied slot is refused, an unknown name
  lists what was seen. No plug-in window opens; `lcd` is the readback. Same as `fx add`.
- Reverb bus recipe: `mix send 2 --bus 1 --level -8` → `mix insert "<created_strips[0]>" ChromaVerb`
  → `mix send 3 --bus 1 --level -4` (same bus, no new Aux).
- Proof of a move is a mix `audio bounce` (stems are pre-fader and pre-pan).

## Stale File menu (LOGIC.md hazard 16)

- A key sent to Logic with no document open leaves File-menu submenu items (Bounce, Export)
  reading disabled until Logic is relaunched. The harness refuses such keys (`NoDocumentError`).
- `audio bounce` then opens the dialog with the item's own key equivalent (⌘B; `menu` in the
  result says so, plus a warning). `midi export` (and `song build`'s marker readback) quits and
  relaunches Logic and reopens the project, only when one saved, unmodified document is open; a
  warning says so. Otherwise it fails with `StaleMenusError`: save, quit and relaunch Logic.

## Plug-in parameters (`fx`)

- `fx add 1 "Channel EQ" --slot 4 --json`: same as `mix insert` (empty slot only).
- `fx params 1 --slot 1 --json` (track number or a strip name such as `"Aux 4"`): every parameter
  of the plug-in on that insert, in Logic's order: `index`, `page`, `name` (LCD abbreviation, e.g.
  `HiShGa`, `LoCutF`, `CirTyp`, `DcTime`) and `value` (`-4.0dB`, `176 Hz`, `Vintage VCA` shown as
  `VintgA`). `pages` is the page count. An empty slot fails ("Insert 7 on that strip is empty").
- `fx set 1 HiShGa -24 --slot 1 --json`: sets one parameter by its LCD name or `index`. A number
  (`1000`, `-24`, `2.4`, `3.1`, `1k`) is reached by turning and read back: `value`, `number`, `was`,
  `tolerance` (the last step: frequencies are logarithmic, gain moves 0.3 dB), `verified`,
  `full_name` (`High Shelf Gain`). Text values (`"Vintage VCA"`, `On`, `"18 dB/Oct"`) are matched
  by name; an unknown one puts the old value back and lists the values seen. Exits 4 if a value
  does not read back. Negative values need no `--`.
- **Several at once (faster):** `fx set 1 LoCutF 180 HiShGa -8 Pea2F 900 --json` sets every
  `PARAM VALUE` pair in one opening of the plug-in, in the order given; the result has `set` (one
  entry per pair, as above) and `verified` (all of them). Every name is found before anything
  turns, so an unknown one changes nothing; a text value that is not found is reported in its
  entry (`error`, `verified: false`) and the other pairs still go ahead. Prefer one call per
  plug-in over one call per parameter.
- The first call on a plug-in takes ~34 s (it opens the plug-in, homes to page 1 and walks the
  pages); its page map is then kept in the harness home (`fx_pages.json`), so later calls on the
  same plug-in go straight to the page (~24 s; the page's names are checked first, and a mismatch
  falls back to the walk). Each extra pair in the same call adds ~1-5 s. Pairs are set page by page (the highest page first), so
  put pairs whose order matters in separate calls. It selects the strip in Logic. A plug-in window opens while its pages show; it closes when the call ends.
- Proof of a change is a mix `audio bounce` and its spectrum (E2E: a high-shelf cut of −24 dB
  at 1 kHz dropped 2-12 kHz by 22 dB).

## Read and set the mixer as a Mackie Control (`surface`)

The harness poses as a Mackie Control on its own virtual MIDI port ("Logic Harness MCU"); Logic
installs the surface by itself the first time (its Control Surface Setup window opens once and is
closed). No Accessibility is used, and the readback is Logic's own.

- `surface status`: every strip, numbered 1…total (tracks, then St Out and Master): `name` as Logic
  abbreviates it for the LCD (≤ 7 characters, e.g. `StdGrn` for Studio Grand; match it with
  `track list`), `db` (Logic's own level readout), `mute`/`solo`/`rec` (LEDs).
- `surface fader 10 -6`: moves strip 10 until Logic reads back −6.0 dB (`verified`, `readback_db`).
- `surface set 1 mute on`: confirmed by the mute LED Logic sends back.
- `surface pan 1 -20`: turns strip 1's V-Pot until Logic shows −20 (pan mode is selected first).
- Any strip number works: each call homes the surface view and steps it until the strip is in
  view (~0.3 s per strip past 8), so `status` on a big project takes a while. A strip that does
  not exist raises "Strip N does not exist".
- Stems from `audio stems`/`audio verify` are **pre-fader**: a fader move shows in `audio bounce`,
  not in the stems.

## Verify that every part is really audible (do this before saying "done")

`audio verify --midi SONG.mid --strict --json` exports every track as a stem
(File > Export > All Tracks as Audio Files…, ~8 s) and measures each one:

- every stem: level, silence, band profile;
- with `--midi` (the file the project was built from; MIDI note track *i* = Logic track *i*):
  - drums per piece at its own hit times: **kick** low-frequency, **snare** 1-8 kHz crack
    beyond the kick's (on snare hits without a kick when there are any), **hat/cymbal** energy
    above 5 kHz in what each hit adds, on hits of that piece alone (a hat and a crash on one
    hit share one burst of air, so neither proves the other). A kick also needs an energy
    rise at its hits (≥ 3 dB): a held low tone is no kick.
    A cymbal that only ever plays with other pieces (a lift crash) is judged by its ring:
    `ring_db`, its > 5 kHz level just before the next hit against hits without a cymbal that
    play every other note of the cymbal hit (an open hat under the crash must be in the
    reference too; pass >= 12 dB; measured 29-31 dB). A hat that only plays with others, or a
    cymbal with no such reference, is reported as `passed: null` in `inconclusive`.
    Notes no class judges (a shaker, a snap, a note the kit has no pad name for) are a check
    `other` with their `notes`: passed when audible on hits of their own (which instrument is
    not judged), else `passed: null`.
  - melodic parts: audible at the notes and **pitch_match** (share of energy on the
    written notes' harmonics; right patch ≈ 0.98, wrong/unpitched ≈ 0). A patch that
    sounds a whole octave off still passes, with `octave_shift` (−1 / +1) and a `note`.
    A part whose notes sound under A0 (`sounding_note` < 21) fails as too low. More than
    10 % of the notes silent or past the stem's end, or 3 chords in a row, fails the part
    (`silent_notes`, `missing_notes`): a section that did not play or a truncated stem. An
    fx part whose notes end past the stem's end fails (`missing_spans`).
- swung drum tracks (MIDI swing ≥ 52 %): a `swing` check compares the swing of the
  stem's attacks with the MIDI's (`midi_swing`, `audio_swing`, ±1.5 points).
- placed loops (`sounds place`): region starts on its bar; the loop's attacks are **on the
  grid** at the project tempo (`offset_ms` within 40 ms, ≥ 50 % found); **in key** (share of
  energy on the `--key` scale, default the loop's key, ≥ 0.6 and near the best key).
  MIDI note track *i* maps to the *i*-th track **without** placed loops.
- `state`: `verified` (every check passed), `incomplete` (no failure, but a check could not
  decide, a track got no note check, or the MIDI and Logic track counts differ: see
  `unverified` and `inconclusive`), `failed`, or `audible only` (no `--midi`: levels only).
  `passed` is true for `verified` and `audible only`. Also `failures` (human-readable
  reasons), `stems_dir`, `export_settings`. With `--strict`, `failed` or `incomplete` exits
  with code **4**.

A kick-only kit (Logic's Tough Kit / Drum Synth Kit) fails with
"snare hits have no 1-8 kHz crack beyond the kick's" / "hat hits have almost no energy
above 5 kHz". Switch the drums to `--drum-kit standard` and rebuild.
`audio analyze FILE --midi SONG.mid --midi-track N` runs the same checks on one file, no Logic needed.

## Agent guidance

- Use `--json` (root or after the subcommand). Success: `{"ok": true, ...}`.
  Failure: `{"ok": false, "error", "error_type", "exit_code"}`.
- Exit code **4** = `audio verify --strict` found a failing part or incomplete evidence: read
  `failures`, `unverified`, `inconclusive`.
- Exit code **3** = macOS permission missing. Tell the user exactly which setting the
  `error` names; do not retry in a loop.
- `LogicAlertError`: Logic shows a modal alert (text included). Ask the user to
  dismiss it, or use the relevant option (e.g. `--import-tempo`).
- `MenuItemDisabledError`: the action is not possible in the current state (e.g. no
  tracks). Read `error` for the reason.
- `UIElementNotFoundError`: a control the harness looked for is not in Logic's AX tree right now
  (e.g. a dialog still laying out). Accessibility is granted: do not send the user to System
  Settings; retry, or read `error`.
- `LogicBusyError`: Logic's main thread is blocked (Logic 12.4 does this for minutes while it
  searches the library for missing samples); Accessibility itself is fine. Wait a few minutes,
  run `doctor`, retry. Do not tell the user to change permissions. `midi import` already waits
  (`logic_busy_seconds` in its result).
- Prefer verifiable state over assumptions:
  - `project info --json` → `metadata` (tempo, meter, key, `num_tracks`, `audio_files`,
    as of the last save) and `live.document`.
  - `track list --json` → `live_tracks` (real names/flags from Logic).
  - `midi import part.mid --at 9 --track 3` → the region starts at bar 9 on existing track 3
    (`region` read back). It refuses when track 3 already has a region there (Logic would split
    it); the import's own new track is left empty (see `warnings`).
  - `project regions --json` → every region per track: `kind`, Logic's `start`/`end`/`length`
    text and `start_beats`/`end_beats`/`length_beats` (quarter notes from bar 1; meter-aware).
  - `project explain [PATH] --json` → read from the saved file, no Logic needed: per track `name`,
    `patch`/`category`, `instrument`, `midi_fx`, `inserts` (with presets) and `regions` (`start`
    "bar beat", beats, `notes`, `pitch_range`; `--notes` lists every note), plus `summary` lines.
    No PATH = the open document now, unsaved changes included (it is not saved). Not decoded:
    markers, chord track, sends, fader/pan (use `mix status`).
  - `project diff before.logicx [after.logicx] --json` → `changes` and `summary`: tempo/key/meter,
    tracks added/removed, patch and plug-in changes, regions added/removed/moved/resized. No B =
    compare with the open document. Save a copy before a risky step, then diff to see what changed.
    Tracks are paired by name in order, so a track or kit inserted above only renumbers the rest
    (one "renumbered" summary line), and a sound load shows as that track's name/patch change.
  - `transport position --json` → real playhead (`position` "bar beat div tick", `smpte`).
  - `audio bounce --json` → `output`, `format`, `header` (channels, rate, bit depth, int/float),
    `analysis` (peak/RMS dBFS, `silent`), `settings` (destinations, file type, bit depth, sample
    rate, normalize, range, read back from Logic's bounce dialog), `settings_changed`, `outputs`.
    Defaults are deterministic: one PCM file (no MP3 unless `--mp3`), 24-bit, normalize **off**,
    project sample rate, range = the **whole song** (bar 1 to the end of the last region;
    `range_source` says so; `--logic-range` keeps Logic's proposal, which follows the cycle area or
    selection), metronome click muted for the render and
    restored (`metronome`; Logic otherwise prints the click into the bounce). A dialog that does not read back as requested is
    cancelled and the command fails.
- Check `warnings` in results (e.g. clamped `goto`, rename not confirmed, bounce format differs).
- Opening or creating a project first closes the open project(s) if they have no
  unsaved changes (this avoids Logic's blocking "close the current project?" dialog);
  with unsaved changes it refuses, so save or close first.
- `project new` refuses existing paths and `midi create` refuses to overwrite without
  `--overwrite`. Choose new paths instead of deleting.
- GUI commands bring Logic to the front and post real clicks/keys. Avoid running them
  while the user is working in Logic, and keep the Logic window on screen.
- `session undo/redo` rewinds the harness's own state only, not Logic (no ⌘Z).

## Producer Playbook (modern hip hop / R&B / pop)

How to make a track that makes a listener feel something, not just one that plays. The full brief
is `HIPHOP_RNB.md`; Drake and Kanye West records are the bar (ROADMAP Phase H). Be honest with
yourself about what the harness does for you and what you must write by hand.

### What `song brief` + `song build` do today, and what they do not

| Done for you | Not done (do it yourself, recipes below) |
|---|---|
| An emotion word sets mode, tempo place, progression and voicing (`core/emotion.py`): `heartbroken` (sad), `hopeful`, `nostalgic`, `longing`, `chill`, `euphoric`, `romantic` (love), `dark`, `tense`, `triumphant`, `peaceful`, `dreamy`, `angry`, `hype` (its own minor bank: `i bII i VII`, `i i VI VII`, `i VI i VI`) | A sung melody or topline; outside trap/drill/rnb/boom-bap, `lead`/`pad`/`pluck`/`strings`/`guitar` still collapse into **one block-chord `Keys` track** (those four get Motif/Counter/Pad layers, H2) |
| Drums (grid groove, factory pattern or a harvested Drummer), bass on the roots (a slash chord `V/3` puts the slash note in the bass), voice-led keys | Variation by occurrence: `play:` is per section **name**, so verse 2 is verse 1 again |
| Lifts (`hook`, `chorus`, `drop`): full velocity, full-length bass, keys add their top voice an octave up; a snare build bar before a lift; a half-beat cut before a `drop` | A lifted pre-chorus: `pre` only drops the bass. A name outside `DEFAULT_PLAY` (`break`, `peak`, `climax`) plays every part and lifts nothing |
| `fx` parts (cymbal swell, riser with CC11 and, on `CC74_HOME` patches, CC74) into a lift entered from a non-lift | Sidechain, automation lanes, pitch bend / 808 glides, synth parameter edits, Drum Machine Designer pad levels |
| Faders at the genre's mix levels, `St Out` at -6 dB | Pan, sends, inserts: `mix set --pan`, `mix send`, `mix insert` / `fx add` + `fx set` |
| Drum timing stays on the grid (velocity humanize only) | Late snares, pushed claps: write them in `--drums` (below) |

Chords take colour suffixes and inversions: `ii9 V13 Imaj9 IVmaj9`, `ii11`, `Imaj7#11`, `I7/3`,
`i7/7`, `V/3` (`midi progressions --genre trap --key "C minor"` lists each genre's bank).

### The 9 pillars beyond "beat + 808 + chorus + build + room for a vocal"

1. **Motif and counter-melody (call and response).** A 2-4 bar hook motif, plus a counter line in
   another register (chords C3-C4, counter pluck C4-C5) that answers in the vocal's rests, not
   nonstop. Write each as its own `--notes` track with `r` rests.
2. **4- and 8-bar micro-evolution.** Never loop 8 identical bars. Change bar 4 (turnaround chord,
   open hat or rim, fill) and bar 8 (verse A to B, chorus A to B: add or drop one layer, or rest
   kick and bass for 2 beats). After `song build`, add a layer with `midi import var.mid --at BAR
   --track T` (it adds a region, it does not replace one), or take a part out of a section with
   `play:` and write that section by hand.
3. **Contrast by bandwidth, density and width, not volume.** Strip the sub in the pre-chorus
   (`pre` does), keep verses narrow and dark, choruses wide and bright.
4. **Asymmetric pocket and truncated 808s.** Keep kicks on the grid. Nudge a snare or clap late
   with a tiny rest (`kick:1 r:0.02 snare:0.98`: the snare lands 13 ms late at 90 BPM). Cut
   808 notes before the clap so the silence bounces: `C2:0.75 r:0.25`.
5. **Harmonic colour and voice leading.** No plain `i VI III VII` triad loops (removed from the
   trap and hip hop banks in H1). Use 7ths, 9ths, 11ths, add9, sus2, 7sus4, borrowed `iv`, `bVI`,
   `bVII`, `bII`, and a stepwise or pedal bass (`i9 V/3 i7/7 VImaj7`: A G# G F in A minor).
6. **Band-stacked sound design.** Sub (<100 Hz, mono) plus a mid layer (200-700 Hz) on separate
   tracks, pads and plucks on their own tracks, each with its own `sounds load` patch.
7. **Transitions and strategic silence.** A 1-4 beat rest before the hook (`r:4` on every track,
   or a `drop` section's cut), snare ramps (8ths, 16ths, 32nds), fx swells and risers into lifts.
8. **The vocal pocket.** Leave rhythmic holes for the singer or rapper. In verses keep dense chord
   voicings out of 1-3.5 kHz; carve with `Channel EQ` (`fx add` + `fx set`).
9. **Translation and width.** Kick and 808 at pan 0; pan counter lines, hats and ear candy
   (`mix set N --pan -25`); reverb and delay on an Aux with a low cut; keep `St Out` at -6 dB.

### Reference blueprints (techniques, translated to this CLI)

- **Drake / 40, underwater and negative space.** 80-95 BPM (or 130-150 half-time). Sparse rim or
  clap, tight kick, truncated 808s (`r` rests). Rhodes or pad low-passed (`Channel EQ` `HiCutF`
  around 1-2 kHz, or `HiShGa -12`), sent to a dark `ChromaVerb` Aux. Keep 200 Hz-3 kHz open for
  the vocal. A beat switch: build the second half as its own MIDI (new tempo, kit, key) and import
  it with `midi import second.mid --at BAR`.
- **Kanye, emotional minimalism (*808s* era).** Long-decay 808, dry rim or clap, cold wide pad,
  a sparse minor piano motif. Weight comes from subtraction, not layers.
- **Kanye, baroque / stadium stacking (*MBDTF*, soul chop).** Start with a stark 4-bar motif,
  then add one contrapuntal track every 8 bars (keys, bass, drums, then wide lead, strings or
  brass) with `midi import part.mid --at BAR`, and resolve the tension into the chorus.

### Five emotions: recipes

| Emotion (brief word) | Harmony | BPM and pocket | Arrangement arc | Mix / FX move |
|---|---|---|---|---|
| **Hype** (`hype`, `turnt`, `energetic`) | Minor, phrygian `i bII i VII`, stadium `i i VI VII`, two-chord bounce; octaves, no muddy low 3rds | 135-155 half-time trap; locked kick, clap a hair late, 1/32 and triplet hat rolls, truncated 808s | 4-bar hook tease, tight verse, 4-8 bar build, 1-2 beat silence, hook | 808 grit: an `Overdrive`-type insert (check the name `mix insert` lists), keys `LoCutF` 250 so the 808 owns the low end |
| **Sadness** (`heartbroken`, `sad`) | `i9 VImaj7 iv7 V7`, lament bass `i9 V/3 i7/7 VImaj7`, unresolved `V7sus4`; open voicing | 65-88 BPM; rim or snare behind the beat (+10-20 ms), few hats, sparse kick | Solo keys intro, verse without sub/drums for 4 bars, chorus swell, empty outro | Keys `HiCutF` 500-1200 Hz; `ChromaVerb` Aux, long decay, its own `HiCutF` under 2 kHz |
| **Hope** (`hopeful`) | Off-tonic starts `IVmaj7 V7sus4 Iadd9 vi7`, `vi7 IVmaj7 Iadd9 V`, lydian `Imaj7#11`; rising top line | 95-124 BPM; swing 50-54, shaker or tamb enters in the chorus | Filtered verse, rising pre (bass out), wide chorus with the top voice doubled | Chorus counter lines panned wide; bright `Stereo Delay` Aux (1/4 or 1/8) |
| **Longing** (`longing`, `yearning`) | Borrowed `Imaj7 IVmaj7 iv6 Imaj7`, deceptive `IVmaj7 V7 iii7 vi7`, hang on `V7sus4`; `I/3` bass. Minor option: `chill`'s dorian `i9 IV9` | 75-105 BPM; swing 54-58, cross-stick, soft kick, space | Hazy intro, restrained verse, pre hangs on `V7sus4`, chorus blooms with no hard drop | Rhodes or Wurli low-passed; dotted-8th delay Aux with `LoCutF` 250 |
| **Love** (`romantic`, `love`) | Neo-soul `ii9 V13 Imaj9 IVmaj9`, `Imaj9 I7/3 IVmaj7 iv6`, `ii7 V7 Imaj7 IVmaj7`; close 9ths-13ths | 70-96 BPM; swing 56-62, ghost snares (`--ghost-notes`), snap behind the beat | Intimate keys intro, pocketed verse, lush wide chorus, bridge turnaround | Cut 250-350 Hz mud on keys (`Pea2F 300` `Pea2Ga -4`); short plate-style `ChromaVerb` |

`--swing` applies to `midi create` tracks and grid drums (`swing:` in a song spec); a factory
pattern or a Drummer keeps its own feel.

### Post-build polish (a multi-track arrangement)

```bash
# 1. Separate parts instead of one Keys block (here: 4 bars in C minor, 90 BPM)
D="kick:1 r:0.02 snare:0.98 kick:0.5 kick:0.5 r:0.02 snare:0.98"   # one bar, snares 13 ms late
cli-anything-logic-pro --json midi create ~/Music/lines.mid --key "C minor" --tempo 90 \
    --notes "@i9:4 @VImaj7:4 @iv9:4 @V7:4" --track-name Pad \
    --notes "r:1 G4:0.5 Bb4:0.5 C5:1 r:1  r:2 Ab4:1 G4:1  r:1 F4:0.5 G4:0.5 Ab4:1 r:1  r:2 G4:2" --track-name Counter \
    --notes "C2:0.75 r:0.25 C2:0.5 r:2.5  Ab1:0.75 r:3.25  F1:0.75 r:0.25 F1:0.5 r:2.5  G1:0.75 r:3.25" --track-name 808 \
    --drums "$D $D $D $D" --drum-kit standard
cli-anything-logic-pro --json midi import ~/Music/lines.mid --new-project
cli-anything-logic-pro --json track list            # here 1 Pad, 2 Counter, 3 808, 4 Drums
cli-anything-logic-pro --json sounds load "Chrome 808 Bass" --track 3
# 2. Width: counter line and pad off centre, 808 and drums centred
cli-anything-logic-pro --json mix set 2 --pan -24
cli-anything-logic-pro --json mix set 1 --pan 16
# 3. Reverb Aux with a low cut (created_strips names the Aux, e.g. "Aux 1")
cli-anything-logic-pro --json mix send 2 --bus 12 --level -8
cli-anything-logic-pro --json mix insert "Aux 1" "Channel EQ"
cli-anything-logic-pro --json fx set "Aux 1" LoCutF 250 --slot 1
cli-anything-logic-pro --json mix insert "Aux 1" ChromaVerb --slot 2
# 4. Vocal pocket on the pad: mud cut and a high cut (an empty slot; read the names first)
cli-anything-logic-pro --json fx add 1 "Channel EQ" --slot 4
cli-anything-logic-pro --json fx params 1 --slot 4
cli-anything-logic-pro --json fx set 1 Pea2F 300 Pea2Ga -4 HiCutF 3000 --slot 4
# 5. Prove it: every part audible in its stem, then the mix
cli-anything-logic-pro --json audio verify --midi ~/Music/lines.mid --strict
cli-anything-logic-pro --json audio bounce ~/Music/lines_mix.wav --mp3
```

- Use bus 12 or higher when a Drum Machine Designer kit is in the project (it owns low buses).
- `fx set` names are Logic's LCD abbreviations; seen on Channel EQ: `LoCutF`, `HiCutF`, `HiShF`,
  `HiShGa`, `Pea1Ga`, `Pea2F`, `Pea2Ga`. Run `fx params` once to see the rest.
- Pan, sends and inserts show only in the mix bounce: stems are pre-fader and pre-pan.
- Listen and ask a person how it made them feel; log it in `LISTENING.md`. Verify proves the parts
  sound, not that the song moves anyone.

## Examples

```bash
cli-anything-logic-pro --json doctor
cli-anything-logic-pro --json project new ~/Music/Cue.logicx --tempo 134 --time-signature 6/8
cli-anything-logic-pro --json midi create /tmp/prog.mid --notes "@Am:2 @F:2 @C:2 @G:2" \
    --notes "A2:2 F2:2 C3:2 G2:2" --track-name Chords --track-name Bass --tempo 92
cli-anything-logic-pro --json midi import /tmp/prog.mid --new-project
cli-anything-logic-pro --json project save ~/Music/Prog.logicx
cli-anything-logic-pro --json track add audio --name Vocals
cli-anything-logic-pro --json track list
cli-anything-logic-pro --json transport goto "2 3"
cli-anything-logic-pro --json audio bounce ~/Music/prog_mix.wav
cli-anything-logic-pro --json audio bounce ~/Music/prog_16_48.wav --bit-depth 16 --sample-rate 48000 --end 9
cli-anything-logic-pro --json project close        # a modified project needs --save or --discard
```

Safety (X1, 2026-12-16): `project close` closes only the session's project (or the only one
open) and refuses unsaved changes without `--save`/`--discard`; `song build` needs an empty
`--out` folder; a locked screen, a Logic alert, no document or a stale File menu stops a build
instead of trying the next sound; one process at a time drives the Mackie surface.

More detail (mappings, permission tiers, Logic hazards): `LOGIC.md` in the harness root.
