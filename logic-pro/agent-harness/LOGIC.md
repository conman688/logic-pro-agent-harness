# Logic Pro: Harness Analysis & SOP

Target: **Logic Pro 12.4** (`com.apple.logic10`) on macOS 15.8.3 (built on 11.2.2; §5 lists what changed). Everything below
was probed on the real app; nothing is assumed from documentation.

## 1. What Logic exposes

| Surface | Available? | Notes |
|---|---|---|
| Scripting dictionary (`.sdef`) | **No** | No `.sdef`/`.scriptSuite` in the bundle. `sdef` itself needs full Xcode. |
| Cocoa Standard Suite | **Yes** (`NSAppleScriptEnabled = 1`) | `documents` (`name`, `path`, `modified`), `open`, `save … in`, `close … saving`, `windows`, `activate`. Needs **Automation**. |
| Accessibility (AX) tree | **Yes** | Menus, dialogs, Tracks-area headers, Go To Position window. Needs **Accessibility**. |
| CLI / headless renderer | **No** | All rendering (bounce) goes through Logic's own engine via the GUI. |
| Project bundle `.logicx` | Read-only use | `Alternatives/NNN/MetaData.plist` and `Resources/ProjectInformation.plist` are plists. `ProjectData` is proprietary binary, decoded read-only by `core/projectdata.py` (D4, below). **The harness never writes inside a bundle.** |

## 2. macOS permissions (TCC)

| Tier | Permission | Where to grant | Unlocks |
|---|---|---|---|
| 0 | none | — | `midi create/inspect`, `audio inspect`, `session *`, bundle metadata in `project info` |
| 1 | Automation → Logic Pro | System Settings → Privacy & Security → **Automation** → (your terminal/IDE) → Logic Pro, System Events | `project new/open/save/close/list`, `midi import --new-project` |
| 2 | Accessibility | System Settings → Privacy & Security → **Accessibility** → enable your terminal/IDE, restart it | `transport *`, `track *`, `midi import` (into current), `midi export`, `audio import/bounce` |

The permission belongs to the app that runs the CLI (Terminal, iTerm, VS Code, Claude…).
`cli-anything-logic-pro doctor` probes each tier for real (it runs a harmless
`count documents` and a harmless menu-bar count) and never launches Logic.

osascript error mapping (`utils/macos_bridge.py`):

| Code / text | Meaning | Raised as |
|---|---|---|
| `-1719` "not allowed assistive access", `-25211`, `1002` "not allowed to send keystrokes" | Accessibility denied | `PermissionError` (exit code 3) with the System Settings fix |
| `-1743` "Not authorized to send Apple events" | Automation denied | `PermissionError` (exit code 3) with the fix + `tccutil reset AppleEvents` |
| `-1712` | AppleEvent timeout (usually a modal dialog) | `TimeoutError` |
| `-1728` | Menu item / element not found | `MenuItemNotFoundError` (lists the real item names) |
| `9001` (ours) | Menu item exists but is greyed out | `MenuItemDisabledError` |
| `9003` (ours) | A key was about to go to Logic with no document open (hazard 16) | `NoDocumentError` |
| (ours) | File-menu items stale (hazard 16) and no safe relaunch (unsaved changes, untitled or several documents) | `StaleMenusError` |
| `-609` | Connection invalid: Logic quit or crashed | `AppleScriptError` |

## 3. Operation mappings

### Project (Automation only)

| Command | Mechanism |
|---|---|
| `project new PATH --tempo --time-signature` | Write a seed SMF (conductor: tempo + meter; one track with a single GM program change) → `open` it → Logic builds a project → `save document N in POSIX file PATH` → close the untitled copy → reopen `PATH`. Result is verified by reading back `BeatsPerMinute` / `SongSignature*` from Logic's `MetaData.plist`. |
| `project open PATH` | `open POSIX file` for `.logicx/.logic/.band/.mid`. Idempotent: already-open bundles are not reopened. |
| `project save [PATH]` | `save document N` (in place) or the save-copy-and-reopen dance for save-as. |
| `project close [--save|--discard]` | Only the session's document (or the only one open); a modified one needs `--save` or `--discard` (X1 C1). `close document N saving yes/no`, then wait until Logic has released it, then settle 2 s. |
| `project info [PATH]` | Read-only parse of `MetaData.plist` (tempo, meter, key, sample rate, `NumberOfTracks`, `AudioFiles`) + live document list. |

Probed behaviours:

* `save … in` is **save a copy**: the live document keeps its untitled path, so the
  harness closes it and reopens the saved bundle.
* A seed MIDI whose only track has **no channel events** is ignored, and Logic then
  also drops the tempo map (project comes back 120 BPM 4/4). One `program_change`
  fixes it. This is why `project new` creates one empty instrument track.
* Opening a file can replace an unmodified *untitled* project. With a *saved* project
  open, Logic instead shows a modal "Do you want to close the current project before
  opening a new project?" (Close / Don't Close / Cancel) that blocks the AppleEvent
  (`-1712` timeout). The harness closes unmodified documents itself before any open,
  and refuses when a document has unsaved changes.
* GM program changes in an imported SMF choose Logic patches: 0 Studio Grand,
  4 Classic Electric Piano, 38 Pulse Bass, 48 String Ensemble, 73 Flute Solo. Channel-10
  kit programs: 0 SoCal, 8 Retro Rock, 16 Tough Kit, 24/25 Drum Synth Kit, 26/32 Roots,
  40 Orchestral Kit. **Measured with isolated hats/snare bounces:** only SoCal (0) and
  Retro Rock (8) are full kits (hats 87 % / 80 % of energy above 5 kHz). "Sub Kick 1 -
  Drum Synth Kit" (24/25) and "Kick 1 - Tough Kit" (16) are **kick-only** patches: every
  note plays a kick (0 % above 5 kHz). Roots' hat note is not a hat either. `midi create`
  can layer several `--drums` tracks, but the 808 sub kick is ~17 dB hotter than the SoCal
  snare and buried it in a mix. Without a program change, Logic picks defaults (e.g. ch 1
  Studio Grand, ch 2 Epic Cloud Formation, which has MIDI FX; see hazard 2).
* Before 1.6, bounces used whatever the dialog held (here: WAV + MP3, normalized to a peak of
  exactly 0 dBFS) and **included the metronome click** (hazard 12). `audio bounce` now sets normalize Off unless asked. Brief flat tops on the
  Drum Synth Kit's sub kick are that synth's own waveform, not output overload.
* Every MIDI-as-new-project leaves an empty undo stub `~/Music/Logic/Untitled N.logicx`
  (just `Alternatives/4294967295/Undo Data.nosync`). Logic creates these, not the harness.

### Tracks (Accessibility)

| Command | Mechanism |
|---|---|
| `track list` | AX: `Tracks header` group → one `AXLayoutItem` per track, described `Track N “Name”[, flags]` (flags: `muted`, `solo`, `input monitoring`, …). Geometry + visibility are read too. |
| `track select N` | **Real CoreGraphics click** on the header's icon area (between the focus strip and the name field). |
| `track add KIND [--name] [--count]` | `Track > New Audio Track / New Software Instrument Track / New External MIDI Track`. If greyed out, the last visible track is selected first (Logic inserts below the selection). Creation is confirmed by the header count; `--name` selects the new track, runs `Track > Rename Track`, types, Return, and is confirmed from the header list (a mismatch is returned in `warnings`). |

Menu strings are copied from Logic 11's `en.lproj/Localizable.strings` and the live
Track menu. There is **no** "New Drummer Track" item.

Why clicks and not AX actions: Logic's custom track views ignore `AXPress`,
`AXSelected=true` and setting the name field's `AXValue`, and System Events
`click at` only AX-presses the element under the point. Arrow keys ("Select
Previous/Next Track") only work while the Tracks area holds key focus, and
menu-driven actions take that focus away. A HID-level click (`CGEventPost`) is the
deterministic option. It moves the user's pointer and needs the Logic window on the
visible screen. A track scrolled out of view is refused with an explanation.

### Transport (Accessibility, default key commands)

| Command | Key | Logic key command |
|---|---|---|
| `toggle` | Space (49) | Play or Stop |
| `play` | keypad Enter (76) | Play |
| `stop` | keypad 0 (82) | Stop |
| `record` | R (15) | Record |
| `goto 1` | Return (36) | Go to Beginning |
| `goto N[ B[ D[ T]]]` | `/` (44), type `N B D T`, Return | Go to Position… |
| `position` | `/`, read, Escape | Go To Position window |

**Position is read back from Logic**: the *Go To Position* window exposes the current
playhead as AX groups (`"\t2\t3\t1\t1"` and SMPTE `"00:00:03:22.66"`; the "Current"
pair comes before "New"). `goto` re-reads after moving and warns if Logic clamped it.
Positions past the project end are clamped (bar 5 in a 2-bar project lands on 3 1 1 1).
Play/stop/record state is harness-tracked; Logic does not report it.

### MIDI

| Command | Mechanism |
|---|---|
| `midi create` | Pure Python (`mido`): deterministic type-1 SMF, PPQ 480, conductor track + one track per `--notes` (channels 1-9, 11-16) + optional `--drums` track on GM channel 10 with named drum hits (no program change; Logic 11.2.2 assigns its **SoCal** kit on import). Grammar: `C4:1 E4+G4:2:80 r:1 @Am:2`. `--middle-c C3` matches Logic's note naming (Logic shows MIDI 60 as C3). |
| `midi create --pattern/--swing/--humanize/--ghost-notes` | Phase C4, below: Step Sequencer patterns as tracks, groove on any track, Roman-numeral chords (`@i @VI @V7`, needs `--key`). |
| `midi inspect` | Header check (`MThd`) + tempo/meter/tracks/notes/duration, and per track `swing_16th` (median position of off-beat 1/16 notes inside their 1/8 pair; 50 = straight). |
| `midi pattern NAME`, `midi progressions [--genre] [--key]` | Decoded pattern (rows, pitches, step grid); chord-progression bank per genre (`core/theory.py`). |
| `midi import --new-project` | AppleScript `open` (Automation only). |
| `midi import` | `File > Import > MIDI File…` + open panel (⌘⇧G path, Return, Return). Logic may then ask **"Import Tempo"** (buttons No / Import Tempo / Cancel). The harness answers `No` by default, or `Import Tempo` with `--import-tempo`, and confirms new tracks appeared. |
| `midi export --scope all/selection` | `File > Export > All MIDI Tracks as MIDI File…` / `Selection as MIDI File…` + save panel; output verified as SMF. |

### Audio

| Command | Mechanism |
|---|---|
| `audio import [--track N] [--bar N]` | With `--bar`, `transport goto N` first (refused if Logic clamps the playhead: the project ends earlier). Select `--track N`, else the last track (real click), press `File > Import > Audio File…`, and judge by effect: the "Open File" panel opens (an audio track was selected), Logic alerts "No input source selected!", or nothing happens (an instrument track was selected). Without `--track` the last two cases create an audio track (Logic selects it), press again, and report `created_audio_track`; with `--track` they raise `LookupError` (no track is created). The panel is confirmed by AX-pressing **Open** until it closes (hazard 10). The new region is read back from the Tracks area (`region`: track, name, start/end bar). Submenu `enabled` flags are not trusted: AppKit re-validates submenu items only when the submenu opens. |
| `audio bounce OUT [--format wav\|aiff\|caf] [--bit-depth 8\|16\|24\|32] [--sample-rate HZ] [--normalize off\|on\|overload-only] [--mp3] [--start BAR] [--end BAR]` | `File > Bounce > Project or Section…`, then the dialog is **read, set and read back** over AX (1.6, below), *OK* is AX-pressed, and the save panel is confirmed by AX-pressing **Bounce**. Only differing controls are touched. Defaults: PCM only (MP3, M4A, Burn unticked), WAV (or the extension's type), 24-bit, normalize **Off**, *Add to Project* / *Add to Music* off, and the Control Bar's **Metronome Click** switched off for the render and restored afterwards, also on failure (hazard 12); sample rate and range keep the dialog's proposal (the project rate; cycle area or whole project). A readback mismatch cancels the dialog and fails. Result: `settings` (what Logic bounced with), `settings_changed`, `outputs`, `header`, `metronome`; the file's header must match the requested type/bit depth/rate (else `warnings`), and any extra file Logic wrote is warned. |
| `audio inspect` | Header sniffing (RIFF/WAVE, FORM/AIFF/AIFC, caff, ID3/MPEG, ftyp) + `header` (channels, rate, bit depth, int/float from the `fmt `/`COMM`/`desc` chunk, also 32-bit float) + WAV analysis (8/16/24/32-bit integer PCM: duration, peak/RMS dBFS, silence flag). |

**Bounce dialog (Logic 11.2.2 AX probe, 1.6).** Destinations are rows of `table 1 of scroll
area 1` (Uncompressed, MP3, M4A: AAC, Burn to CD / DVD), each with an AXPress-able checkbox.
The selected row decides what `group 1` shows: the harness selects *Uncompressed* before it
reads or sets File Type (AIFF/WAVE/CAF), Bit Depth (8/16/24-bit, 32-bit float), Sample Rate
(11.025-192 kHz), Dithering and Format. *Normalize:* (Off / Overload Protection Only / On) and
*Mode* (Automatic/Offline/Realtime) sit on the window. Pop-up values are not AX-settable, so a
pop-up is AX-pressed, its menu awaited, the item AX-pressed and the menu awaited closed (hazard
11). Range: `group 2`/`group 3` (Start/End, "bar beat div tick"); the slider AXValue is a raw
position, ticks × 2³², with bar 1 = tick 38400 at 4/4 (3840 ticks per bar; other meters are
learned from the current readout). AXIncrement/AXDecrement are unusable (clamped / jump to bar 1).
*Cancel* keeps changes made in the dialog, and Logic resets the sample rate to the project rate
and the range to its proposal each time the dialog opens; the other settings persist.

### Sound catalogue (Phase C1)

`sounds index|search|info|stats` (`core/catalog.py`) crawls the installed library read-only
into `~/.cli-anything-logic-pro/catalog.db` (SQLite + FTS5; ~30-40 s cold, ~8 s warm;
searches ~0.2 s; rebuilt automatically when a source's mtime changes).

| Source | Path | Notes |
|---|---|---|
| Patches | `Logic Pro.app/Contents/Resources/Patches/**.patch` (+ `~/Music/Audio Music Apps/Patches`) | name = root channel `Channel_name`; category = folder path (numeric `z01 `/`03 ` prefixes stripped); `Drum Machine/<kit>.patch` = DMD kit with pads from channels' `Channel_metaPluginNoteNrInput` + `Channel_name`; `Drum Kit/*.patch` = Drum Kit Designer; `…/z01 Multi-Channel Kits/` = Producer Kits; `Drum Machine/z01 Kit Pieces/**` = single pieces. Tags from `com.apple.musicapps.tags.plist` `MASKTagging` (only ~400 patches). |
| Completeness | `~/Library/Caches/com.apple.musicapps/Logic/PatchesFileChecksV1000` (keyed by full patch path) | falls back to `stat` of the patch's `com.apple.musicapps.metadata.plist` `FileChecks`. 2026-12-07: 17 kits / 263 pieces / 41 patches incomplete. |
| Apple Loops | `~/Music/Audio Music Apps/Databases/LogicLoopsDatabaseV10.db`, opened `mode=ro&immutable=1` | `Loops` + `LoopsKeywords` + `JamPacks`; `key` 48-59 = C-B; `keyType` **1 minor, 2 major, 3 neither, 4 both** (verified against the files' CAF `uuid` strings); `hasMidi` 0 audio / 1 MIDI / 6 step; `fileType` 2 = one-shot; `isWebLoop=1` rows dropped. All 29,247 files present on `/Volumes/External`. |
| Session Players | `…/GI/SessionPlayer.glibb/genreCharacterMap.plist` → `Genres[].Characters[]` | `Name`, `Type`, `DefaultPatchLogic` (relative patch path), `DefaultTempo`; the default kit/patch inherits the style's genres. |
| Patterns, templates, presets | `Step Sequencer Settings/**.pattern`, `Project Templates/**.logicx`, `Plug-In Settings/**.{pst,acp,cst}` (app + `/Library/Application Support/Logic` + user) | indexed by name/folder; parsing patterns is C4. |

Genres are a curated ontology (`catalog.GENRES`) mapping the loop database's 33 genre
labels, patch/kit name terms, tags and Session Player styles to canonical names. The
sample library itself lives behind `/Library/Application Support/Logic` →
`/Volumes/External/...`; `doctor` reports `library_ok` (is the volume mounted).

### Loading a kit or patch by name (Phase C2)

`sounds load ITEM [--track N]` (`core/library.py`) resolves ITEM (catalogue id or exact
name) to a kit, patch or kit piece, then drives the **Library pane** entirely over
Accessibility (probed on Logic 11.2.2):

| Step | Mechanism |
|---|---|
| select track | real CG click on the track header (as `track select`). This **resets the Library pane** (clears the search), so it comes first. |
| show Library | `AXGroup "Library"` in the Tracks window; if absent, key command **Y** (Show/Hide Library), confirmed from the AX tree. |
| search | `AXTextField` "search text field" under the pane's split group: set its AX **value** and perform `AXConfirm`. No keystrokes are typed. Results fill an `AXTable` (columns Name, Date) asynchronously; the harness waits for the row count to settle, then reads all names in one bulk AX query (~8 ms per row; real names match ≤ ~80 rows, capped at 2,000). |
| pick | set AX `selected` of the row whose name equals ITEM exactly (search also returns that kit's pieces, e.g. "Kick 1 - Dusty Fingers"). This loads the patch like a click. |
| readback | the pane's header text = the selected track's current patch; wait until it equals ITEM (≤ 20 s). The search is cleared afterwards. |

The pane lists only sounds for the selected track's type: `Instrument/…` patches on
software instrument tracks, `Audio/…` on audio tracks (`Aux/` and `Output/` patches are
refused). An unrenamed track takes the patch's name. Measured: ~10 s per load including the
search. Proof: a beat on the kick-only Tough Kit fails `audio verify`; after
`sounds load "Dusty Fingers" --track 2` the same MIDI passes kick, snare and hat checks.

### Placing Apple Loops (Phase C3)

`sounds place LOOP --bar N [--track N] [--as-midi [--patch P] [--transpose N]]` (`core/loops.py`).
Probed on Logic 11.2.2 in a 70 BPM, C-major scratch project with 90/91 BPM G-minor loops:

| Question | Answer (measured) |
|---|---|
| Does an imported Apple Loop follow the project tempo? | **11.2.2: yes**, through plain *File > Import > Audio File…*: "Cop Show Clav 04" (8 beats @ 90 BPM, 5.333 s) rendered 6.83 s = 2 bars at 70 BPM, and its onsets matched the source scaled by 90/70. **12.4: no** (measured 2026-12-09 in an 88 BPM project): "Cop Show Clav 04" (90), "Tape Repeat Clavinet" (91) and "Tenacious Piano 02" (84) each matched their **own** tempo within 2 ms (recall 0.81 / 0.84 / 0.57) and drifted −54 / −74 / +111 ms against the project grid. `sounds place` warns when the tempos differ; `song brief` picks loops at the song tempo (or sets the song tempo from the loop). |
| Is it transposed to the project key? | **No**: the stem's chroma was identical to the source's (A#, A, G, C, F) in a C-major project. Pick loops in the song's key (or `--as-midi --transpose`). |
| Where does the region go? | On the selected audio track, at the playhead, **snapped to the bar** (playhead at 7 3 1 1 gave a region at bar 7). So placement is per bar: `transport goto N` + select track + import. |
| MIDI loops? | Also CAFs with a rendered audio part: the same import gives their audio (exact sound, tempo-following; "Tape Repeat Clavinet" 16 beats → 4 bars). Their notes are an SMF in the CAF `midi` chunk (PPQ 480). The sound is an embedded channel strip (e.g. "Inst 3": Clav plug-in → Pedalboard "Dark Octafuzz" → Channel EQ); the FF 04 instrument name is a library patch for only **703 of 6,466** MIDI loops (most say "AudioInst 1"). |
| MIDI import position? | *File > Import > MIDI File…* puts the region at the **playhead bar** on a new track and **drops leading empty bars** (a file shifted to bar 5, imported at bar 3, starts at bar 3). `--as-midi` therefore writes the loop from tick 0 with anchor events (CC 110 = 0, undefined) at the first and last tick: the region is exactly the loop (16 beats at bar 5 → bars 5-9). |
| Where is a MIDI loop's start inside its SMF? | Tick 0 for most, but ~3 % put the notes in a later loop-length window (tick 7680 "Right Vibe Wah Clav 01", 15360 "Neon Dreams Synth Bass 02", 249600 "Disco Heat Staccato Strings 01"). The loop is the loop-length window holding the first note; all 6,466 MIDI loops extract. 22 carry an out-of-range SMPTE offset (FF 54) that mido rejects; it is stripped. |
| Region readback? | Each region is an `AXLayoutItem` in `Tracks contents` → one `AXLayoutArea` per track ("Track 2 “Audio 1”"). Its `AXHelp` reads "Region starts at 5 bars  and ends at 7 bars , Audio region. …" and `AXSizeDescription` "2 bars". `bridge.logic_regions()` parses this (~2 s). Track headers also have a "Has Focus" radio (1 on the selected track). |

`sounds place` (audio, default; any loop): `audio import CAF --bar N [--track N]` (new audio track by
default), then checks the read-back region: starts at bar N and ends at N + beats/beats-per-bar (else
"did it follow the tempo?"). Warns when the loop's key differs from the project key (saved
`MetaData.plist` `SongKey`; `midi create --key` writes a key signature that Logic takes as the project
key, measured "G minor"). `--as-midi` (MIDI loops): extract + anchor the SMF (optionally transposed),
playhead to bar N, `midi import`, then `sounds load` a patch: `--patch`, else the embedded name if it is a
library patch, else the first `Instrument/` patch matching the loop's sub-category (e.g. Clavinet →
"Throaty Clavinet"), reported as `patch_source`. Each placement is recorded in the session (`loops`: track,
bar, file, key, project) for `audio verify`; save-as carries them to the new project path.

Catalogue caveat: Apple's key tags are not always right. "Tape Repeat Clavinet" is tagged G minor but its
notes are G, G#, A# (its own SMF key signature says C minor); `audio verify` reports it as off-key.

### Step Sequencer patterns and groove (Phase C4)

`core/patterns.py` reads Logic's `.pattern` files (XML plists; 202 factory patterns in
`Logic Pro.app/Contents/Resources/Step Sequencer Settings/Patterns/{Drums,Bass,Chords,Melodic,
Experimental}`, plus 35 scale templates under `Templates/`). Decoded from all 202 files:

| Field | Where / meaning |
|---|---|
| Rows | `kSessionDataKey.kSequenceDataKey.kStepSequenceRowsKey[]`, each with its own loop range `StartIndex`..`EndIndex` (rows loop independently: 3-, 6- and 16-step rows in one pattern). |
| Pitch | `Note + NoteTranspose + 12·OctaveTranspose`, each field falling back step → row → default (Note 60). Drums: Deep Dembow Beat rows = 36 kick, 38 snare, 40 snare 2, 42 hat (GM, so DMD kits and SoCal play them). Melodic rows often keep the pitch per step. |
| Rate | `ClockPerStep`: 32.32 fixed point in Logic ticks (960/quarter): 240 = 1/16 (default), 480 = 1/8, 160 = 1/16T, 120 = 1/32. On the sequence, the row or **each step** (steps can have their own length). |
| Step values | `StepEnabled`, `TieEnabled`, `Velocity`, `NoteLength` (gate, fraction of the step), `StartOffset` (fraction of the step, ±), `NoteRepeats` (extra hits in the step), `Probability` (%), `Recurrence` (1 file, ignored). |
| Row values | `NextStepMode` (0 forward, 1 reverse, 2 ping-pong, 3 random; a row without it uses the sequence's), `MidiChannel`, `RowName`, `SwingNode`. |
| Swing | `kStepSequenceSwingNodeKey.kStepSequencerSwingPercentKey` (50-73 %) on the sequence or a row; `kStepSequencerSwingTimingKey` on the sequence sets the swing grid (0 = 1/8, 1 or absent = 1/16); the older `kStepSequenceSwingKey` 0-4 is ignored. |
| Scale | `NoteScaleKey.ScaleName` + `ScaleIntervals` (semitones) + `NoteScaleRoot` + `ScaleMode` (1 major, 2 minor, 3 neither: decides the mode, not the name); per-note `NoteScaleQuantize`. 69 of 149 melodic patterns say "Off". |

Rendering (`render_pattern`), **measured against Logic 12.4** (the oracle below; every rule has a
unit test): rows step through their range in play order (ping-pong plays both end steps twice:
0 1 2 2 1 0; random picks with replacement) until the requested length. Gate and offset are
quantised **up** to 1/64 of the step; velocity 100 and gate 1.0 are the defaults. A tie joins step
i to step i+1 **by index** (any play direction) and goes on while the joined step has its own tie
set: the run is one note from its first visited member, joined steps never retrigger, a disabled
head silences the run, its length is the tied span × the head's gate, repeats subdivide the whole
span, and a run crossing the region end holds to the end. A note is cut where the next note of the
**same pitch in the same row** starts (other pitches and other rows overlap freely). Probability is
rolled per `--seed` (or `--probability all`); Logic rolls its own dice, so dropped steps differ.
Swing (stored, or `--swing`) uses the pattern's swing grid (1/16, or 1/8 when `SwingTiming` is 0)
with delay `2·grid·(swing−50)/100` (MPC definition: 50 straight, 66.7 triplet), applied to a step's
**first hit only** and only when its final position (after the offset) is an odd grid line. Drum
patterns go on channel 10 after `--drums`; melodic ones after `--notes`. Scale snapping takes the
nearest scale tone, a tie resolving **up**.

Keys (`--key` = the key of the Logic project the pattern plays in): a melodic pattern with a stored
major/minor scale moves by the **raw root difference** (C major → A major = +9, A minor → C major =
−9; not the nearest way) and, when the modes differ, by scale degree (major ↔ natural minor). A
pattern with **no stored scale** acts as C major: every note snaps to C major, then moves like a
stored C major pattern ("Back Again" in A major: +9). A pattern whose scale is Off, `ScaleMode` 3
or a mode without a major/minor reading is **not moved** (Logic leaves it); its key is still
estimated from note durations (Krumhansl–Schmuckler) and reported as `source_key` with
`source_key_from: estimated` and `key_moved: false`. Not measured: a pattern with no stored scale in
a **minor** project (assumed: C major, then the degree map).

**Logic oracle** (`core/stepseq.py`, `midi pattern-region`, `midi pattern-diff`): *Create Pattern
Region/Cell* has no default key command; the harness expects it on **⌃⌥⇧⌘P** (assigned by the user
2026-12-09). On a selected track with no region at the playhead it makes a 4-bar pattern region and
shows the Step Sequencer. The Pattern Browser is all AX: the *Show/Hide Pattern Browser* checkbox,
the "Search Patterns" field (set value, then AXConfirm) and the result table (select a row: set
`selected` false, wait 0.3 s, then true; true on an already-selected row does nothing). `midi export
--scope all` writes the region's notes as played (PPQ 480): no *Convert to MIDI Region* needed.
`midi pattern-diff NAME EXPORT.mid --key K --beats 16 --start-bar B` compares note-ons (time, pitch,
velocity) and note-offs as multisets within 2 ticks at 960 PPQ, leaving probability steps out on
both sides. Measured: **41/41 patterns** in a C major project (34 exact; the 7 with random-order rows
have every deterministic row exact and every random-row note one the row can produce) and **7/7
exact** in an A major project. 14 of these exports are offline regression fixtures
(`tests/fixtures/c4_oracle`). Known noise: repeat hits on a 2/3-beat subdivision land 1 tick (at 480)
late in 2 places (Majestic Movement), inside the tolerance.

Groove on any `midi create` track (`ghost notes → swing → humanize`, all seeded): `--swing` (1/16
grid for `--notes`/`--drums`), `--ghost-notes P` (quiet snare, velocity 24-42, on free 1/16 steps next
to each snare hit with chance P %), `--humanize MS` / `--humanize-velocity N` (uniform). PPQ 480
quantises swing slightly: 56 % is written as 55.83 %.

### Project readback: regions (2.1)

`project regions` reads every region from the Tracks area's AX tree (`bridge.logic_regions`, C3):
lane index and name, region name, kind (MIDI/audio), Logic's own start/end/length text, plus
quarter-note beats. Measured on 12.4: **positions follow the project meter** (6/8: "3 bars" = 6
quarters, "2 bars" = 3 quarters), but the **Length text is always in 4/4 units** (a 2-bar 6/8
region reads "1 bar 2 beats"; a 1 s sine at 120 BPM reads "2 beats" in both meters), so
`length_beats` = end − start. Divisions are Logic's default /16, ticks 1/960 quarter.
Export routes were probed first: *File > Export > Project to Final Cut Pro XML…* (and every Export
item) reports AX `enabled` = false; pressing it anyway opens nothing on 12.4, saved project or not,
like *Import > Audio File…* (§5). Not measured: regions scrolled out of view.

### Placing MIDI at bar N on track T (2.2)

`midi import FILE --at BAR [--track T]`: playhead to BAR, *File > Import > MIDI File…* (Logic always
adds new track(s) and puts the region at the playhead, selected). With `--track`: *Edit > Cut*,
select track T (header click), playhead to BAR again, *Edit > Paste* (pastes on the selected track at
the playhead). Every step is confirmed by the region readback. Measured on 12.4:
* A paste over an existing region on track T splits that region (Tracks drag mode "No Overlap") and
  Logic asks **"Notes Crossing Split Point"** (Keep / Shorten / Split, Cancel / OK). It is modal and
  blocks later AppleEvents (a following `--new-project` import timed out with −1712). The harness
  refuses an overlapping placement before cutting, and cancels the dialog if it appears anyway.
* *Track > Delete Track* and *Delete Unused Tracks* read AX `enabled` = false and pressing them does
  nothing; ⌘⌫ did not delete the selected empty track either. The emptied import track stays and is
  reported in `warnings`.

### Explain and diff a saved project (D4)

`project explain [PATH]` and `project diff A [B]` read `Alternatives/NNN/ProjectData` offline.
Audio regions: the region record's u32 at 44 is its `AuRg` chunk id (file order differs from
region order), and the `AuRg` length is a u32 in samples at 22 (measured 2026-12-10). The diff
pairs tracks by an order-preserving alignment of names (same name +2, renamed 0, gap −1).
Code: `core/projectdata.py`; no Logic, no AX. With no PATH (or no B) the open document is saved as a
copy to a temp folder (`save document N in`, the same call `project save` uses): the document
keeps its path and stays modified, and the copy is removed after reading. Every rule was measured on
12.4 by saving one project before and after a single change; all 41 ProjectData files on this Mac
parse to their last byte.

* File: 24-byte header (`#G`…), then chunks. Chunk = 4-byte tag stored reversed (`qeSM` = MSeq),
  24-byte header (u16 version, u16 group, u32 at 6 = object id, u32 at 10 and 14 by tag), u64
  length at 28, payload. Tags seen: Song, MSeq, Trak, EvSq, Envi, AuCU, AuCO, AuCn, AuFl, AuRg,
  TxSt, Styl, Hypr, SngO, CorM, GenM, InSt, Layr, ScSt, Vide.
* Arrange folder = MSeq group 0x17, id 4. Its Trak children are the tracks (header u32 at 14 =
  order; payload byte 0: 1 = a track, 3 = Logic's hidden output track; u32 at 8 = the Envi object).
* Regions = the folder's EvSq, 80-byte records: byte 0 = 0x20 MIDI / 0x24 audio, u32 at 4 =
  position in ticks (960 per quarter; bar 1 = 34560), byte 20 = track number (1-based), u32 at 32 =
  the region's MSeq (MIDI). Region MSeq: name = u16 length at 16 + text (padded to even length);
  length (ticks) 60 bytes after the padded name. Its EvSq: 16-byte events, notes 0x9n with
  position at 4 (region start = 38400), velocity at 11, pitch at 12, length in the next record at 12.
* Channel strip: Envi name = u16 at 158 + text (padded); the next byte = channel + 1. AuCU header
  u32 at 10 = channel, 14 = slot. Payload u16 at 4: 1 = plug-in (preset at 14, name at 120, byte
  118: 0 instrument, 1 MIDI FX, 2 audio FX), 5 = patch (name at 16, category at 80), 7 = blob.
* Audio regions (one sample measured): AuRg name = u16 at 74 + text; matched to 0x24 events in
  order. Provisional.
* Not decoded: tempo/meter changes (MetaData gives the first), markers, chord track, sends/buses,
  fader/pan/mute (use `surface status`). Edited notes show as region removed + added (regions are
  paired by kind, name and a hash of their notes).

### Genre profiles (Phase C5)

`cli_anything/logic_pro/genres/*.yaml` (10 profiles) name candidates; `core/genres.py` keeps only
items the installed catalogue has **and** marks complete, and that are instrument patches (not
Aux/Audio). On 12.4 every profile resolves (`ok`); unavailable: "Studio" (Pop percussion Session
Player sound, not a kit) and "String Ensemble" (not an instrument patch in the bundle). Loop
statistics use the same genre rule as `sounds search` (trap counts its parent, hip hop: 4,635 loops,
median 89 BPM). Proof in Logic: trap's first kit (Trap Heat) and bass (808 Bass) loaded with
`sounds load` pass `audio verify --strict` (kick, snare, hat, bass notes).

### Brief to track (Phase C6)

`song brief TEXT` / `song build SPEC --out DIR` (`core/song.py`). The brief resolves a genre profile
(C5), a tempo (brief, else the loop's, else the profile default) and key, a progression from the
bank, sections, Drums/Bass/Keys parts written from 16-step genre templates (seeded humanize, profile
swing; fills on the last bar of a section) and one Apple Loop. Measured on 12.4 while building it:

| Question | Answer (measured 2026-12-09) |
|---|---|
| Headroom (2026-12-11) | With every fader at the genre level, bounces peaked at −3.7 to 0.0 dBFS; rnb's Drummer Modern R&B (Slow Jam kit) clipped. `song build` now sets St Out to −6 dB (`HEADROOM_DB`, found by LCD name on the surface, same connection): rnb −4.73, cinematic −9.53 dBFS peak, verify and energy rise unchanged |
| Loop choice | Sustained loops (organ, pad, strings) failed the old onset-based loop grid check even when placed right: "Sundays Child Organ 01" had 43 % of its attacks found. Cause (C6 run 2): onset detection is not shift-invariant (256-sample frames, global thresholds), so a stem that is a **sample-identical** copy of the file (cross-correlation lag +0.1 ms, same RMS) gave other attacks: "Bluesy Guitar Chords 01" 14 vs 7. A loop at the project tempo is now checked by normalized cross-correlation of the file with the stem (`analysis.xcorr_offset`: 0.91-0.99 on the 10 C6 stems, ≤ 0.21 for a copy stretched 2 %; `LOOP_MATCH_MIN` 0.8, lag ≤ 40 ms); onsets only for MIDI-rendered or off-tempo loops. `song` ranks clear-attack categories first (piano, clav, guitar, mallets, plucks), then the profile's query order, then tempo. Loops must also be at the song's tempo (12.4 does not stretch them, see C3) |
| Drum kit tracks | A Drum Machine Designer kit ("Dusty Fingers") loads as an expanded **Track Stack** with 24 pad sub-tracks (Kick 1 … Shaker 2), which shifts every later track number and gives `audio verify` 24 stems with no MIDI. The stack's AXDisclosureTriangle ignores AXPress and value sets; a real click (`post_click`) at its centre closes it after the Tracks area's vertical scroll bar is set to 0. The pads appear a moment after the Library reports the patch loaded, so `sounds load` waits for the track count to hold 1 s, then `bridge.collapse_track_stacks()` closes every open stack; `audio verify` does too. **What reopened it:** `click_track_header` clicked between x+20 and the name field, which on a stack header is the disclosure triangle (header x 914, triangle 941-963, click 954): the click opened the stack and did not select it (`AXSelected` read back; the AX setter is ignored). With 24 pad lanes every AX walk of the Tracks area took ~23 s instead of ~3 s, and one `sounds place` took 115 s. It now clicks the track-number column (x+12), which selects instrument, audio and stack tracks alike: the same placement took 24 s |
| Track numbers with a closed stack | Logic keeps numbering the stack's members: with "Dusty Fingers" closed on track 3, the next track is **Track 28** in both the header and the lane AX descriptions (and Logic's own number column). The harness uses Logic's numbers (`--track 28`). Mackie strips follow the mixer, i.e. the visible order (Audio 1 = strip 4), so `song build` maps track → strip by position in `logic_track_headers()` |
| Bounce range | 12.4's range sliders move **one bar per AX value set** toward the value (13 → 12 → 11 …), not to it. `_set_range_slider` sets until the readback is within the tolerance or stops moving. An off-bar position reads e.g. `14 4 4 70 .` (a trailing dot); the parser keeps the numbers only |
| Bounce dialog | can read as an "alert" while it lays out (its text includes "Normalize:"), and a single Cancel can be lost: `_wait_bounce_dialog` ignores that alert and `_cancel_bounce_dialog` presses Cancel until the window is gone. The bounce refuses an output whose name stem is already in the folder (the project's own `.mid`/`.logicx`), so the mix is `<title>-mix.wav` |
| Bass register | Probed 42 bass/keys patches (written C3, G3; stems' fundamentals). Most basses sound **an octave down** (Vintage Soul, Solid Soul Electric Bass, Simple Foundation, Acid House Bass, Retro Crunch, Punchy Bottom, Contemporary Soul); **two octaves down**: 808 Bass, Deep 808 Bass, Chrome 808 Bass, Classic Slap House Bass, Deep Techno FM Bass, Big Stadium Bass, Dark Drone Bass (written C2 sounded 16 Hz: `audio verify` failed them as "not on the written notes' harmonics"). Ambiguous (C3 −12, G3 −24): Dark Glide Bass, Acid Etched Bass. Not measured (stem name did not match): Deep Groove Synth Bass, Agile Synth Bass, Cloud Bass. `song.SOUNDING_SHIFT` holds the table; a part whose sound differs from the bass norm (−12) is written `transpose` 12. `audio verify` now names ±1 and ±2 octave patches (`octave_shift`). "Deep Techno FM Bass" fits its −24 harmonics at only 0.787 (22 % of its energy above the 8th harmonic; f0 0.227); other true shifts 0.93-1.00, wrong octaves ≤ 0.46, so `OCTAVE_MATCH_MIN` is 0.7 (was 0.8) |
| Loop key tags | "Dusty Springs Clav" is tagged A minor and measures C# minor (80 %). `song brief` checks each candidate loop's audio with `audio verify`'s key rule before picking it |
| Crash notice after a crash | macOS's "Logic Pro quit unexpectedly" (UserNotificationCenter) floats over the track headers, so the harness's real clicks hit it and every `sounds load` fails "No track is selected"; Logic also reopens with its "Choose a Project" window. `launch` now clicks Ignore on the notice (no report is sent) and closes the chooser |
| Go to Folder in the Open panel | for a loop in the legacy "Apple Loops for GarageBand" folder (thousands of CAFs) the sheet took **over 8 s** to close; it closed and the panel was in the folder. The close wait is 45 s |

### Sections and transitions (D6)

`song render` writes one SMF **marker** meta event per section on the conductor track (`midi
create`'s `build_midi(markers=...)`; `midi inspect` lists `markers`). Measured on 12.4: Logic imports
them as arrangement markers on `midi import --new-project`, and *Export > All MIDI Tracks as MIDI
File* writes them back at the same positions, so `song build` reads the markers back from an export
(`<title>-readback.mid`). Transitions into a lift section (hook, chorus, drop): the bar before is a
snare/clap build (8ths then 16ths, velocity 40 → 124, no hats); outside lifts every part plays at
0.8 velocity and the bass at half gate; chord parts double their voicing an octave up in lifts;
a drop gets a half-beat cut before it. Measured while building it (c6_quick, 2026-12-10): drum kits
and bass patches hardly follow velocity (drum stem −21.73 → −21.55 dB verse → hook at 0.8 vs 1.0;
keys +4 dB), so velocity alone gave a 0.5-1.2 dB rise; the bass at half gate lifts it to 1.1-1.5
dB. A crash on the lift downbeat was dropped: it always sits on a kick, so `audio verify` reports
the cymbal inconclusive. `analysis.section_energy` measures each section's RMS in the bounce; a
lift must be ≥ 1 dB (`LIFT_RISE_MIN_DB`) louder than the section before it.

**Drums alone into a lift (measured 2026-12-19, Portland, 120 BPM, pre to chorus).** The kick sets
the level. The verse's beat at full velocity rose 0.95 / 0.93 dB (One Twenty). Off-beat open hats
and a crash every 4 bars added 1.9 dB above 6 kHz and nothing to the level: 0.95 / 0.91 dB
(One Twenty 2). One more kick a bar (`ALONE_KICKS`) gave 1.72 / 1.63 dB (One Twenty 3).

**Transition effects (D6, measured 2026-12-12 on 12.4; probes in `dev/d6_probe/`).** Swells, risers
and filter sweeps are MIDI `fx` parts, each on its own instrument track, so they follow any tempo:
- **Apple Loop risers do not fit.** The library has 322 "Motions & Transitions" loops (risers,
  sweepers, reverse cymbals), but 12.4 plays an imported audio loop at its own tempo and an import
  snaps to a bar, so a riser ends on a downbeat (within 40 ms) only when its own length happens to
  fit: at 88 and 95 BPM no reverse cymbal or noise riser does.
- **Cymbal Swell and Noise Sweep are tempo-synced.** Both peak **2.00 beats** after note-on (88 BPM:
  1.36 s; 128 BPM: 0.93-0.94 s, four notes each), whatever the note length. Cymbal Swell rises
  ~35 dB to the peak (−58 → −23 dBFS) and decays after it. A 1/8-beat note peaks 15 dB lower (−38.5
  dBFS), a 1-beat note 5 dB lower, so the swell note is held from 2 beats before the downbeat to it.
- **Riser patches keep a flat level.** Forever Riser, Rise Above, Gritty Riser and Zippy Build-Up
  stay within ±2 dB over a 1-8 bar hold; their rise is in pitch and brightness, at their own rate
  (Zippy's centroid 4.0 → 5.8 kHz over 4 bars at 88 BPM). Pitch bend 0 → +8191 changed nothing
  measurable on Zippy. So the harness makes the rise: **CC11** (expression) 0 → 127 gives **+18 dB**
  on Zippy Build-Up and **+22 dB** on Classic Analog Pad (40 → 127 gives only ~5 dB: the Rise Line
  song's riser went −35 → −30 dBFS and failed verify's 6 dB, so the ramps start at 0); **CC74** 16 → 127 lifts Zippy's centroid
  0.7 → 5.6 kHz.
- **CC74 is a filter on synth patches only.** Over a 0 → 127 ramp the centroid of Classic Analog Pad
  went 256 → 4,472 Hz, House Chords 196 → 3,450, Deep Techno Chords 369 → 2,818, Anthemic Lead
  700 → 4,100; Mellow Vibe Piano, Pop Producer Keys, Dark Lo-Fi Piano, Classic Suitcase Mk IV, Worn
  Tape Piano, Classic House Organ and Dusty Strings (Alchemy) did not move. Retro Synth patches
  answer it, Alchemy patches only when their patch maps it. CC1 moved two pads a little (835 → 1,735
  Hz) and House Chords not at all. A patch with no CC74 sounds like CC74 at its **home** value
  (Classic Analog Pad ≈ 64), and the value a sweep leaves stays until the next CC74, so a sweep
  ends at the patch's home value (`song.CC74_HOME`, measured per sound in probe 3).
- **Probe 3 (all 59 genre chord sounds, 120 BPM, a chord every beat, CC74 0 → 127 over 8 bars;
  `dev/d6_probe/cc74-probe3.json`).** 23 move ≥ 2× between CC74 0 and 127 (House Arp Plucks 24×,
  Way To Live Strings 23×, 80s Pop Synth Brass 20×, Classic Pad 18×); every piano, electric piano,
  clav, guitar and Studio Grand stays within 2 %. Home values vary (Main Room Pluck Lead 64, Comfort
  96, Classic Rave Chord 112, Pumping Pluck and Detroit Chord Riff 0), so a fixed "64" is wrong for
  a third of them. Per-beat strikes understate slow or rhythmic patches: Classic Analog Pad read
  676 Hz at CC74 0 there but 256 Hz under bar-long chords (probe 1), House Chords read brighter at 0
  than without CC. `CC74_HOME` keeps 14 sounds: home ≥ 32 and ≥ 2× brighter at home than at 0
  (probe 3), plus Classic Analog Pad, House Chords and Deep Techno Chords (probe 1). "String
  Ensemble" in the cinematic profile is a plug-in preset, not a patch (it does not load on a track).
- **Verify.** An fx track (MIDI name `FX - …`) is checked as an effect, not by pitch: per note span
  the last 20 % must be ≥ 6 dB louder than the first 20 % (`rise`), and, under a rising CC74 ramp,
  ≥ 1.5 × brighter (`brightness`, spectral centroid). `song build` puts the swell before every lift
  entered from a section that is not one; risers and sweeps span the last 2 bars of that section.
- Importing a SMF whose tracks have **no program change** made Logic load its per-channel default
  (Alchemy) on 15 tracks for over 3 minutes (hazard 13); with program 0 on each, 7.8 s.

### Session Players and the Chord Track (D3)

Measured on 12.4 (2026-12-10). *Track > New Session Player SI Track…* opens the "Create New
Track" sheet: four cards (MIDI, Pattern, Session Player, Audio) whose buttons are **unlabelled** AX
radio buttons, in order MIDI 1-2, Pattern 3-4, Session Player 5 Drummer / 6 Bass Player / 7
Keyboard Player, Audio 8-9 (the labels are drawn, not exposed). The details show "<Player> Style:"
with the style popup (default Bass Player style "Pop Songwriter", patch "Simple Foundation") and,
for bass and keyboard, a checkbox whose AXDescription is "Use Default Chord Progression for New
Regions"; buttons Create/Cancel carry their label in the AX **title**. The sheet's radio buttons
appear a moment after the sheet, and right after Create the " - Tracks" window is briefly not found
(−1719): `track session-player` waits for both. The new track comes with an 8-bar **Session Player
region** (AX help "…, Session Player region."; `project regions` kind `session_player`), selected,
and the Session Player Editor takes key focus: Logic's Edit menu then has no *Convert*; selecting
the track gives it back. *Edit > Convert > To MIDI Region* turns the performance into notes
(`--to-midi`), which `midi export` writes.

What it plays: with the default progression off and an **empty Chord Track** the Bass Player
plays the key's tonic only (A minor project: 31 notes, all A2). With the Chord Track filled
(Am F C G ×2) a new Bass Player region follows it bar by bar: A, F (with a C anticipation on beat
4.4), C, G, repeated (MIDI of the converted region). Filling the Chord Track worked by hand:
region context menu *Chords > Analyze Chords* (runs a short "Bouncing Regions" pass, then shows
the region chords Am F C G) and *Chords > Apply Region Chords to Chord Track*. Both live only in the
context menu (hazard 17); Logic also has a "Fill Chord Track from selected Regions" command. None is
in the menu bar, so the user assigned key commands (2026-12-10, group *Various Windows*, no default
keys): **⌃⌥⇧⌘A = Analyze Chords**, **⌃⌥⇧⌘Y = Apply Region Chords to Chord Track**.

`track chords-fill N` (measured 2026-12-10): selecting track N's header selects its regions; ⌃⌥⇧⌘A
analyses them (the region footer then shows Am F C G); ⌃⌥⇧⌘Y copies the region chords to the
Chord Track. Sent 0.4 s after Analyze, Apply did nothing in a fresh project (the analysis was not
finished); the harness waits 1.5 s and resends Apply every 3 s until the readback shows chords
(applying again replaces the Chord Track). **Readback** (`project chords`): the Chord Track lives in
the *Tracks time ruler* > group "Chords" > AXLayoutItem "chord group a minor, f major, c major,
g major", AX help "Chord group starts at: 1 bar , a minor 1 bar , f major 2 bars , c major 3 bars ,
g major 3 bars 4 beats 4 divisions 240 ticks" (Logic put the last chord one tick before bar 4;
bars are reported after rounding to the 1/16 grid).

Measured with the harness filling the Chord Track (Am F C G, bars 1-4): the **Bass Player**
("Pop Songwriter") plays A, F, C, G in bars 1-4 and holds G on bars 5-8 (the last chord lasts);
the **Keyboard Player** ("Freely", Studio Grand) has each root in its bar (bar 1 A C E, bar 2 A C F,
bar 3 C D E G, bar 4 B D E G) and plays with the sustain pedal (CC64). The **Drummer** ("Pop Rock",
kit SoCal) exports on **MIDI channel 1**, not 10, as a track named "Drummer - Pop Rock"; its notes
are GM (36 kick, 38 snare, 42 hat, 47/48 toms, 49 crash) and it plays a hat ~2 ms before the kick
under it. Two `audio verify` fixes came from this: notes held by the key or the pedal count at each
onset (the Keyboard Player's pitch match was 0.096 against its onsets alone, 0.804 with them), and
drum hits closer than 30 ms are one hit (hats within 30 ms of a kick or snare had air share
0-0.12, solo hats 0.47-0.86). A track named "Drummer - …" is checked as drums.

### Drummer styles (D18)

Measured on 12.4 (2026-12-11). On the Create New Track sheet with the Drummer card pressed, the
details show "Drummer Style:" and an AXPopUpButton (description "pop up button", value "Pop Rock").
AXPress opens its menu; the items are, in order: heading "Acoustic Drummer", 20 styles (Pop Rock,
Retro Rock, Hard Rock, Punk Rock, Funk Rock, Psychedelic Rock, Funky Songwriter, Pop Songwriter,
Experimental Songwriter, Roots Songwriter, 60s Songwriter, Roots Brush, Pop Brush, Indie Pop, Indie
Disco, Indie Rock, Garage Rock, Modern R&B, Neo Soul, Modern Motown), a separator, heading
"Electronic Drummer", 10 styles (Big Room EDM, Tech House, Dubstep, Electro Trap, Modern House,
Trap, Modern Hip Hop, Boom Bap, Modern 80s, Synthpop), a separator, heading "Percussionist", Latin,
Pop, Songwriter. AXPress on an item chooses it (the popup's value reads it back at once); Escape
closes the menu. Create then makes a track named after the style's **default kit** (Modern R&B →
"Slow Jam", Trap → "Trap Heat", Neo Soul → "Neo Soul"; the catalogue's Session Player
`default_patch`) with an 8-bar Session Player region named "Drummer - <style>".

What a style plays (converted, exported): Modern R&B at 100 BPM, 113 notes in 8 bars: kick 36 (1,
2.4, 3.3 and a pickup), **side stick 37** as the backbeat (vel 106-118) with ghosts (15-34) on the
"e" of 1, hats 42 on 8ths with soft offbeats (26-54), open hat 46 on beat 4 of even bars, pitch 33
(4 hits); its 16ths measure 55 % swing. Neo Soul at 88 BPM: 126 notes, pitches 34, 36, 38, 40, 42,
43, 47, 48; recorded in 39.7 s (new scratch project, track, convert, export, close). The Session
Player Editor (complexity, loudness, fills) shows only buttons with the region's style and
"Pattern 2" in the AX tree, no sliders, so a region's settings cannot be changed by the harness:
D18 records the 8 bars once per style and tempo (`song drummer`, cached in the harness home) and
writes the song's sections from them (full in lifts, thinned elsewhere, a fill at section ends).
Two recordings of one style and tempo differ (Trap at 150 BPM, 2026-12-18/19), so the build keeps
the performance in `song.yaml` (X1 C17).
`verify` counts 37 as a snare (its crack band check passed on Slow Jam); 33/34 are in no class.

### Verification (Phase 0.1)

Slow-attack pads (H2, 2026-12-14): "Cinematic Suspense" was -42 dB 0.1 s after a chord and -32 dB at
0.5 s, so the 30-180 ms pitch window scored 0.09 and failed it as "not on the written notes'
harmonics". A chord held >= 1 s (LATE_GAP) is also judged at +0.5 s (LATE_AT), and the better
window counts: 0.72, an octave down (recorded in `song.SOUNDING_SHIFT`, so the pad layer writes it
up an octave).

Instrument probe (2026-12-16, `octave.measure`, written C4): Acoustic Guitar, Classical
Acoustic Guitar, Plucked Nylon Guitar, Spanish Flamenco Guitar, Phasing Guitar Plucks, Harp,
Celtic Harp, Studio Strings, Glass Bells, Sweet Overdrive Kalimba, Warm Intro Plucks, Big
String Plucks and Koto sound where written (0); Delicate Bells read sounding 42 (-24 after
rounding: a sub layer under the bell), so it is not used. ~38 s each.

808 glides (H4, 2026-12-16): no trap 808 patch glides on overlapping notes (no portamento; the
second note starts on its own pitch). Pitch bend moves them, by a range per patch (stems' f0
with a full and a quarter wheel, written C3): 808 Bass, 808 Mutation Bass and Crushed 808 Bass
+-2 semitones; Deep 808 Bass +-12 (quarter +2.9); Chrome 808 Bass +-48 (quarter +12.1).
`song.BEND_RANGE`; trap (`glides: true`) picks Deep or Chrome. A glide starts the note bent to
the previous pitch and bends home over a 16th. Logic keeps the pitchwheel on import (Slide
Away: 477 written, 901 read back). The 808's own attack drop covers ~60 ms, so a 16th slide is
heard from ~70 ms: in Slide Away all 25 glides of 5+ semitones were still sliding at 70-110 ms
and on the note by 170 ms (cycle-by-cycle pitch, low-passed at 120 Hz); the same notes without
a bend: 11 of 25, where the attack drop happens to fall the same way.

808 release (H4, 2026-12-15): the 808 patches ring well past note-off. In Let Go (hype trap, "808
Bass") the note-offs came a 16th before each clap, yet the 808 stem sat only 3.5 dB under the
note's body at the clap (median of 70); 300 ms after note-off it was still -7.7 dB from its peak.
CC11 (expression) closes it: in a probe of the five trap 808 patches (808 Bass, Deep, Chrome, 808
Mutation, Crushed) CC11 0 at note-off left digital silence 10 ms later (Chrome: -37 dB). A step
from 127 to 0 clicked (up to +20 dB above 1 kHz at note-off); a 6-step fade over the note's last
32nd keeps 808 Bass's energy above 1 kHz near note-off where the same patch has it with no CC
(-18.8 vs -17.7 dB under the body). Let Go rebuilt with the fade: the 808 at each of the 70
claps is -163 dB under its body (silent). All five patches still pass the notes check.

Hat rolls (H4 step 2, 2026-12-15): Trap Heat answers 1/32 rolls at 155 BPM (48 ms apart). In Fast
Lane (19 rolls, 52 hits) each hit's onset in the drums stem's >6 kHz band, at the bounce's offset
(+5.3 ms, from 379 isolated hats): 44 of 52 rise at least 6 dB over the 11 ms before them, and 0
of 736 empty 32nd spots do. The 8 below 6 dB (+1.7 to +5.0) are all the first 1/32 of a roll,
48 ms after the louder 8th hat it follows, in that hat's tail; every triplet hit (65 ms apart) and
every later 1/32 clears 6 dB. The peak levels of all 19 rolls rise or fall in the MIDI's order.
The Trap Drummer itself plays 4 1/32 hats in 8 bars, all at 127 (cache trap-155.json).

Kit pad maps (H3, 2026-12-15; since X3, 2026-12-19, the song engine reads drum roles from them too, as `audio verify` does): Drum Machine Designer kits do not follow General MIDI above the
basic pieces. The Modern Hip Hop Drummer on its kit Platinum Cuts plays note 53, which GM calls a
ride bell; the kit's pad 53 is "Kick 2 - Platinum Cuts" (also 52 "Snare 2", 55 "Sublevel Bass",
57 "White Noise", 60 "Kick 3"). Measured in Late Pocket at its 7 hits: +15 dB over the noise
before, peak 100 Hz, 0.1 % of the energy above 5 kHz, so the cymbal check failed a kit playing
as Logic means it to. `audio verify` now classes each drum note by the kit's pad name from the
catalogue (`catalog.kit_pads`, `analysis.pad_class`), General MIDI only for kits without a map;
pads named perc, shaker, snap, bass or noise are not judged. Each such track reports `pad_map`.

| Command | Mechanism |
|---|---|
| `audio stems DIR` | `File > Export > All Tracks as Audio Files…` opens a folder panel titled **"Open"** with buttons *New Folder / Hide Options / Cancel / Export* and pop-ups (Logic 11.2.2 defaults): Range *Trim Silence at File End*, File Type *WAVE*, Multi-Output *One File per Track*, Bit Depth *24-bit*, Normalize *Overload Protection Only* (so stem levels stay comparable). The item is pressed checked (`trigger_menu_recovering`: a stale File menu relaunches Logic with one saved document, else stops; X1 C5). The settings are read and reported, and the panel is cancelled if they are unusable; on any failure a panel that opens up to 15 s late is cancelled too, and a document is never closed while a panel or sheet is open (X1 C6). Files appear first under temporary names and partial sizes and end as `<track name>_1.wav`, so the harness waits for 3 identical polls of names and sizes. About 8 s for 4 tracks × 45 s. **12.4 (2026-12-14):** each stem is first written as **32-bit float** WAV, then, after a pause longer than the 0.75 s settle, rewritten in place at the panel's bit depth. Two Session Player stems were read as float ("unknown format: 3") and a verify's next AppleScript timed out while Logic was still converting. With a 16/24-bit setting the wait now also needs every WAV to be PCM; `load_audio` reads float WAVs too. |
| `audio verify [--midi F] [--key K]` | stems → `core/analysis.py` (numpy FFT). Per drum class at MIDI hit times: kick share <250 Hz ≥ 0.5; snare 1-8 kHz share ≥ 0.01 and ≥ 3× the kick's, measured on kick-free snare hits when there are any (2026-12-12: Hollywood Haze's fat 80s "Snare 1" measured 0.015 kick-free, 0.016 over all hits with 125 of 131 on a kick; kicks ~0.003); hat/cymbal: share >5 kHz ≥ 0.10 of the energy each hit **adds** over the 50 ms before it, on hits without kick/snare, otherwise *inconclusive* (2026-12-12: Motown Revisited's soft hats sit ~20 dB under a kick that rings for seconds; the plain share was 0.088, 95 % of it the kick tail). Melodic: level ≥ −55 dBFS and median share of energy on the written notes' first 8 harmonics ≥ 0.25. MIDI note track *i* maps to the *i*-th Logic track **without placed loops**. |
| swing check (C4) | Drum tracks whose MIDI swing (from the note times) is ≥ 52 %: swing of the stem's attacks (full-band onsets merged with >5 kHz onsets, since hats hide under kick tails), after removing the render latency (median offset of attacks near even grid lines). Pass if within 1.5 points of the MIDI (8 Logic 12.4 renders at 53-71 % were within 0.75). Synthetic: a straightened render of 62 % MIDI fails, and so does a 62 % render of 60 % MIDI. |
| loop checks (C3) | For each loop `sounds place` recorded on a track: (1) Logic's region readback starts on its bar; (2) **on the grid**: the loop's own attacks (CAF decoded with `afconvert` + onset detection, scaled by loop tempo / project tempo; MIDI loops: their note times) are aligned with the stem's onsets: a coarse 5 ms scan within ±1 beat, then the median residual of the matches = `offset_ms`; pass if \|offset\| ≤ 40 ms and ≥ 50 % of the attacks are found within 40 ms; (3) **key**: share of the loop segment's chroma (55 Hz-2.5 kHz) on the scale of `--key` (else the loop's key) ≥ 0.6 and within 0.08 of the best-fitting key. Real renders: +3 ms / 67 % (audio loop), −1 ms / 76 % (MIDI loop); the same stems shifted ¼, ½, 1 beat measure +165/+334/+665 ms and fail. Key share 0.76 (G-minor clav, best key) vs 0.35 for the mis-tagged loop. |

Calibration on real Logic renders: SoCal hats 0.90 / Retro Rock 0.87 / Tough 0.00 / Drum Synth
0.00 / Roots 0.01 (share above 5 kHz). Snare crack SoCal 0.049 vs Tough 0.0003. Pitch match: correct
parts 0.979-0.996, deliberately mismatched stem/MIDI pairs 0.000-0.002. A layered SoCal
crash measured within 0.4 dB of ordinary kick+hat hits, hence *inconclusive* rather than a
guess. That was at the attack. The ring tells them apart (2026-12-15): > 5 kHz level in the 50 ms
ending 0.2 s after the hit (or 15 ms before the next hit), Dusty Fingers' H4 lift crash -44 dB vs
kick+hat -82 dB median / -71 dB loudest (31.1 dB by the check), Neo Soul's crashes 29.1 dB; pass
>= 12 dB (`CYMBAL_RING_MIN_DB`). Layered cymbals are judged that way; layered hats, and cymbals
with no reference, stay *inconclusive*. Since X1 C13 a reference must play every other note of
the cymbal hit (an open hat under a crash rings too), and a hat or cymbal counts as solo only
alone. X1 batch 2 (2026-12-16), offline on the 24 built songs (about 160 stems): every kick rises
>= 3 dB at its hits; Drummer kits play note 34 (no pad name) and Trap Heat 47/55 under other
pieces only, so they show as `other`, not verified. Bounce vs stems (`mix_contribution`):
stems and bounce are separate renders, and a free-running synth's waveform differs between
them (a sample-level fit left -1 to -3 dB residuals on half the songs), so energy is compared
per 100 ms and 4 bands; the worst section gap was 3.9 dB (pass <= 6 dB). Missing Eight
(2026-12-17, trap, live): planted omissions in Logic. A section average hid 8 silent bars in a
16-bar verse (2.9 dB), so bars are judged too, for a band that falls short (worst on 26 built
songs -6.6 dB, Fast Lane; pass >= -8 dB; the dropped bars read -14.3 dB). A bar can also hold
more than the fit where a faint stem got no weight (Fast Lane's riser, +16 dB in one intro band),
so a bar is not failed for holding more. With the 808 muted, the fit still gave it -31 dB
(its stem shares the kick's low band), above the old -40 dB floor: each stem is now judged
against its fader readback plus St Out (149 stems on 26 songs fit -4.9..+5.1 dB from it; muted
808 25 dB under, muted keys 14.5; fail at 10 dB under). A muted counter (2 % of the energy)
gets no weight and is reported "not judged". Two clean bounces of one project fit within
1.6 dB of each other. `mix status` (inserts) left the drum track's plug-in window ("Trap
Heat", `View:`) open, which blocked the next `project close`; a surface connection now closes
the plug-in windows it opened and keeps those open before it (live: kept, then closed by Logic
when the next connection left plug-in mode). Pad `Dark Abyss` sounds an octave below
the written notes (c6 trap stem, 24 chords: harmonics 0.63 / fundamental 0.49 at -12, 0.12 as
written), so it is in `SOUNDING_SHIFT`; `Soul Organ` chords read pitch match 0.297 against
Deluxe Modern's 0.999 (Stay Close, same notes). Exporting stems marks the project modified. Nylon Letter
(2026-12-17, rnb, live) sounded off key with every part on its written notes (each stem
95-100 % in the bar's chord, within 2 cents). The cause was the voicing: under the verse
ceiling (C5, layers playing) Cm9, F13 and Ebmaj9 have no 4-note voicing without a semitone,
so the guitar played D4 against Eb4 in 42 of 72 chords; the full range also gave minor 9ths
(Ebmaj9 D4..Eb5, Cmaj9 B3..C5). Voicings now leave out a tone instead (top extension, then the
root). Rebuilt from the same seed: 0 of 72 chords with a rub, and the guitar stem's strongest
semitone pair went from a median 15.4 % to 0.1 % of each bar's 150-1200 Hz energy.

## 4. Hazards found while building this harness

1. **Logic crashes when its menus are opened via AX.** Pressing a menu bar item or
   submenu parent over Accessibility starts an AppKit menu-tracking session. On
   dismissal AppKit performs a "post-tracking action", and Logic 11.2.2 crashed
   there twice (`NSMenuItem accessibilityPerformAction → NSCocoaMenuImpl openWithOptions
   → _performPostTrackingDismissalActions → SIGSEGV`). The harness therefore
   AX-presses menu *items* directly and never opens menus.
2. **Rapid close → open can crash Logic's audio thread** (use-after-free in a MIDI FX
   plug-in, `CMidiScriptsBaseShell`, on the `com.apple.audio.IOThread.client` thread).
   `_close_document` waits for Logic to release the document and then settles 2 s.
3. **Esc is "Show Tool Menu"** in Logic. Never send a stray Escape to the main window.
4. **Modal alerts swallow input.** While any alert is open, Logic ignores clicks and
   menus. The harness auto-dismisses the informational "No input source selected!"
   alert (OK only) and raises `LogicAlertError` with the alert text for anything else.
5. **Disabled menu items accept AX presses silently.** Every press checks `enabled`
   first and fails loudly (`MenuItemDisabledError`).
6. Key commands assume Logic's **default key command set**.
7. Session undo/redo rewinds **harness state only**; it does not send ⌘Z to Logic.
8. **A locked screen hides every window from Accessibility.** System Events then answers
   `-1719` (looks like a permission denial). The harness reads `CGSSessionScreenIsLocked`
   from the IORegistry (`ioreg -n Root`) and raises `ScreenLockedError` instead;
   `doctor` reports `screen_locked`. Automation (open/save) keeps working while locked.
9. **Unsaved new projects leave empty `~/Music/Logic/Untitled N.logicx` folders**
   (only an empty `Alternatives/…/Undo Data.nosync` tree). Every close now deletes such a
   folder if it contains no files; a real project always has files and is never touched.
10. **A blind Return in a file panel can be lost.** In the Apple Loops folder (thousands of files) the
   second Return of the go-to-folder dance fired while the panel was still selecting the file: the
   panel stayed open and `audio import` reported success without importing. Panels with a named
   button (Open / Import / Export / Bounce) are now confirmed by AX-pressing that button once a second until
   the panel closes (≤ 20 s; then *Cancel* + error). While the panel is open its own file-info text
   ("CAFF | 44.1 kHz | …") must not be read as an alert, so alerts are checked only after it closes.
11. **Dialog pop-up menus open late and ignore presses while closing.** A bounce-dialog
   pop-up's menu exists in the AX tree only while open, and can take > 0.5 s to appear after
   AXPress; a press sent while the previous pop-up's menu is still closing is ignored (the
   menu never opens). `bridge.choose_popup_item` polls for the menu (≤ 6 s, one re-press),
   presses the item, then waits until the menu has closed, and reads the value back. Nothing is
   pressed when the value already matches. These are dialog pop-ups, not menu-bar menus
   (hazard 1 still applies to those): 20 bounces cycling every pop-up showed no crash.
12. **Logic prints the metronome click into bounces.** With the Control Bar's *Metronome
   Click* on (the user's setting here), *Bounce Project or Section* rendered a click on every
   beat at about −0.9 dBFS, louder than a velocity-40 piano at −21.9 dBFS. Its peaks looked like
   the music's own, so it went unnoticed. Stem export (*All Tracks as Audio Files*) is not
   affected. `audio bounce` reads the button (`AXCheckBox` "Metronome Click" in the Control
   Bar), AX-presses it off for the render, restores it afterwards (also on failure), and
   reports `metronome`. If the button has been customized out of the Control Bar, the
   bounce warns. Proof: the 1.6 E2E bounce peaks at −21.86 dBFS against the stem's −21.87.
13. **Logic 12.4 blocks for minutes on a patch with missing samples.** Logic 12 keeps its
   sound library in `Logic Pro Library.bundle` (here on `/Volumes/External`, samples converted
   to `.caf`). Presets still name the old paths (`/Library/Application Support/Logic/Alchemy
   Samples/…/*.wav`); Logic maps them into the bundle, and when a file is not there it walks
   the whole library (`AlchemyLoadManager::findAudioFile → MADirCache::searchDirTree`, measured
   with `sample`) **on its main thread**: no AppleEvents, and System Events sees **no menu bar
   and no windows** (`-1719`, which looks like an Accessibility denial). Measured: 2.7 and
   6.3 minutes for one load; the search is not cached between loads. The trigger in the suite was
   Logic's default patch for a MIDI channel-2 track without a program change, "Epic Cloud
   Formation" (Alchemy): 10 of its 22 samples ("Big Multi Layer" C3-C8/G3-G7) are missing
   from the bundle. On this Mac **1,711 of the 18,326 Alchemy samples** in the old 11.x folder
   are missing from 12.4's bundle (largest gaps: Solo Vocals/Sustain, Dark Strike, Bandura).
   A Session Player kit can block too: after Create, Drummer Modern House blocked Logic while
   its House Heads kit loaded (0.3 s to minutes); `track session-player` waits it out
   (`wait_logic_responsive`) before reading the new track (2026-12-11).
   Mitigations: `midi create` writes a program change on every melodic track (default 0, Studio
   Grand) and MIDI loops get one too, so Logic never picks a channel default;
   `bridge.run_applescript` raises `LogicBusyError` (not `PermissionError`) when Finder has a
   menu bar but Logic has none; `midi import` (into the current project) waits up to 10 minutes
   for Logic to answer again (`logic_busy_seconds` in its result). The library itself is the
   user's to repair (ROADMAP "Decisions for the user").

14. **Logic 12.4 crashed twice (SIGSEGV) during 2.2 development, 2026-12-09.** Reports
   `~/Library/Logs/DiagnosticReports/Logic Pro-2026-12-09-034423.ips` and `…-034543.ips`:
   `EXC_BAD_ACCESS` on the main thread, both inside a menu-item action started by an AX press
   (`NSMenuItem(Accessibility) accessibilityPerformAction → _NSMenuItemSimulateDefaultAction →
   NSMenu performActionForItemAtIndex → _corePerformAction → MAToolKit → Logic`), identical Logic
   frames (offsets 0x198B490, 0x199D1EC, 0x6413D0, 0x5E1A14, 0xBDD840, 0xBDD9FC). Context: an
   *Edit > Paste* pressed over AX onto a track that already had a region raised the modal "Notes
   Crossing Split Point" **inside** the pressed menu action; the document was then closed by test
   cleanup or the dialog cancelled while that action was still on the stack (03:44:05, then
   03:45:40 after the harness relaunched Logic at 03:44:06). Mitigation: `midi import --at
   --track` refuses an overlapping placement before *Cut*, so the paste never raises the dialog;
   if it appears anyway the harness cancels it and fails. The two full runs afterwards (444 tests,
   incl. the placement test) caused no crash, nor did a 10-run soak of `-m placement` (session 8,
   10/10 passed). Not proved: which of cancel/close triggered it.

15. **Logic 12.4 crashed a third time (SIGSEGV), 2026-12-09 17:19:12, during the first C6 E2E
   run.** `~/Library/Logs/DiagnosticReports/Logic Pro-2026-12-09-171912.ips`: `EXC_BAD_ACCESS`
   (possible pointer authentication failure) on the main thread inside an AX-pressed menu action
   (`NSMenuItem(Accessibility) accessibilityPerformAction → … → NSMenu performActionForItemAtIndex`
   → Logic), the same class as hazard 14. Context: the pop build pressed *File > Bounce > Project or
   Section…*; the dialog appeared after the harness's 10 s wait had given up, so nothing cancelled
   it. It stayed modal **inside the pressed menu action** for ~25 min while the test cleanup tried to
   close documents and three further builds' AppleEvents timed out (−1712). The crash came about
   when the dialog was cancelled at the end (17:19). Pattern of 14 and 15: a modal that runs inside
   an AX-pressed menu action, kept open while the documents change, then ended. Mitigations: the
   bounce dialog wait is 30 s, and a dialog that comes later still is cancelled at once (30 s grace)
   before the error is raised; `song build` refuses to start while a document is open. Not proved:
   whether the cleanup's close attempts or the cancel itself triggered it.

16. **Keystrokes into Logic with no document open leave File-menu items stuck "disabled" over AX
   (2026-12-09, 20:03).** Assigning a key command by hand (⌥K to open Key Commands, then the
   combination in *Learn by Key Label*) with no project open: the next full suite failed 22 tests,
   every one because `File > Bounce > Project or Section…` and `File > Export > All MIDI Tracks as
   MIDI File…` read **disabled** (`MenuItemDisabledError`) or the export panel never came, while
   `File > Import > MIDI File…` and `File > Save` read enabled. Reproduced on a fresh project with a
   MIDI region (both False); after quitting and relaunching Logic, the same check gave both True.
   Cause (consistent with all of it, not proved inside AppKit): key events make AppKit validate the
   menus; with no document those items validate as disabled, and submenu items are only
   re-validated when their submenu opens, which the harness never does (the stale-flag behaviour
   already seen for *Import > Audio File…*). No crash. Rule: never send keys to Logic with no
   document open; after any manual key-command or menu session, quit and relaunch Logic before a
   run. The key command itself persisted (`lastSelectedKeyCommandsTouched` in the prefs).
   **Reproduced and guarded 2026-12-11 (D19 session).** Seen twice in a Logic left running from the
   previous session (`File > Bounce` in the `-m fx` E2E, then `File > Export > All MIDI Tracks` in a
   `song build`). Reproduced with **one Escape** (`send_shortcut(53)`) and no document open: every
   later document read `Bounce > Project or Section…` and `Export > All MIDI Tracks…` disabled (top
   level items such as `File > Save` stayed enabled). An AX press on the item then did nothing (no
   dialog); Escape or an unused ⌘ key with a document open, and closing and reopening documents, did
   not clear it; **⌘B (the item's own key equivalent) opened the bounce dialog**; a relaunch cleared
   it. The harness now: (a) refuses every key script with no document open (`send_shortcut`,
   `send_keystroke`: the check runs in the same script, `NoDocumentError`, code 9003); (b) `audio
   bounce` checks the item before it touches the metronome and, when it reads disabled, sends the key
   equivalent read from the item (`AXMenuItemCmdChar`/`Modifiers`; result `menu` and a warning); (c)
   `midi export` (and any `project.trigger_menu_recovering` caller), when the item reads disabled and
   `Bounce` does too with a document open (`project.menus_stale`), quits and relaunches Logic, reopens
   the document and presses once more, only if exactly one saved, unmodified document is open; else
   `StaleMenusError`. Proved on the stale instance: bounce by ⌘B (audible), export after a relaunch
   (37 s), then a key with no document was refused and the next document's menus were fine.
17. **A region context menu (real right-click) is invisible to AX and blocks AppleScript
   (2026-12-10, D3 probe).** Its items (*Chords > Analyze Chords*, *Apply Region Chords to Chord
   Track*) could only be found from screenshots; neither the process nor the window lists a menu.
   While it is open, every `osascript` call into Logic hangs (a 30 s timeout on `send_shortcut`
   Escape; `project list` timed out too). A real left-click on an empty part of the Tracks area
   closed it; no crash. Rule: the harness never opens context menus; a route that needs one needs
   a key command instead (ROADMAP "Decisions for the user"; the Chord Track keys ⌃⌥⇧⌘A / ⌃⌥⇧⌘Y
   were assigned 2026-12-10).
18. **Song-run bugs (Concrete Proof, 2026-12-10), all fixed.** (a) *Bounce dialog read too early*:
   Logic names the "Bounce …" window before it has built the range groups; reading `group 3` gave
   osascript −1719 "Invalid index", which the harness mapped to "Accessibility denied". Now −1719
   that names a missing element while `AXIsProcessTrusted()` is true raises
   `UIElementNotFoundError`, and the dialog read retries for 10 s. (b) *Default bounce range*:
   Logic's proposal followed a selected 2-bar loop and rendered 5 s of a 2:35 song; the default is
   now bar 1 to the end of the last region. Logic's range slider stops at the project end (a tail
   bar past it read back unchanged). (c) *Track numbers vs positions*: below a Drum Machine Designer
   kit the two differ (tracks 1-4, 20, 21, 46-48 at positions 1-9). `sounds load`/`track select`
   took positions and `midi import --track` compared a position with lane numbers; all take Logic's
   number now. (d) *Off-screen headers*: a header half under the Tracks area's bottom edge (the
   horizontal scroll bar overlays the last ~20 px) took the click for the track above. The Tracks
   area ignores `AXScrollToVisible` and AX writes to its scroll bar value; a real scroll-wheel
   event over the header column scrolls it 1:1 in pixels (`post_scroll`). (e) After `sounds load`
   key focus stays in the Library's search field and *Edit > Cut* reads disabled; `midi import
   --track` clicks the import track's header first. (f) After *Analyze Chords* a region's AX help
   lists its chords between the end position and the kind; the end is now matched as position
   words only.

19. **Logic installed a second Mackie Control on the harness's port (2026-12-10, ~22:10).** After
   a real-Logic run of `-m "sends or mix or d0"` (mix and d0 passed; sends then failed with "Strip 1
   does not exist (the surface shows 0 strips)"), the surface stopped taking channel input: V-Pot
   turns, fader touches and mute presses got no answer, while the assignment buttons (Send, Pan)
   still changed the digits. A Logic quit and relaunch did not help. *Control Surface Setup* shows
   **two units in Control Surface Group 1, "Mackie Control" and "Mackie Control #2"**, both on
   "Logic Harness MCU" (the prefs file `com.apple.logic.pro.cs` names both; copy kept in
   `~/Documents/logic-harness-preserved/com.apple.logic.pro.cs.two-units-2026-12-10`). With two
   units in a group the second covers strips 9-16, and both answer as model 0x14 on one port, so
   the harness cannot tell them apart. Likely trigger, not proved: the d0 tests that re-create the
   port quickly, or `connect`'s one re-creation after 10 s of silence, made Logic install the
   surface again. No crash (count 3). Fix (the user's, in Logic): *Logic Pro > Control Surfaces >
   Setup…*, select the second "Mackie Control", press Delete, then quit and relaunch Logic. The
   harness did not change it. Open: make `doctor` detect two units (read the prefs file) and
   find what installs the second one.
   **Fixed 2026-12-11 without the GUI** (the user was away): `com.apple.logic.pro.cs` is not a
   plist but Logic's own chunk format (`MROF…FCSS`), so it was not edited. Instead, with Logic quit
   (no document open), the pre-D0 copy (`…cs.before-D0-2026-12-09`, no units) was copied over it;
   the two-unit file is kept as `…cs.before-delete-unit2-2026-12-11`. On the next connection Logic
   installed one "Mackie Control" by itself, as on 2026-12-09, and `-m sends` passed again with the
   same numbers (+16.0 dB tail). Check for a second unit with
   `strings ~/Library/Preferences/com.apple.logic.pro.cs | grep -c "Mackie Control #2"` (0 = fine).
   **Again 2026-12-12 (04:25)**, during D19 trials that closed the port without waiting for the
   strip names after Pan: the next connections saw 0 strips, an empty insert list ("1 seen: --"),
   digits "EQ" and plug-ins read as one page; the committed `main` failed the same way, so the
   state was Logic's. Fixed as on 2026-12-11 (the two-unit files are kept as
   `…cs.two-units-2026-12-12` and `…cs.two-units-at-quit-2026-12-12`). Likely trigger: a close
   during Logic's own Pan text, then silence on the next connection and `connect`'s port
   re-creation. That close was reverted; `_leave` waits for the names again.

## 5. Logic 11.2.2 → 12.4 (measured 2026-12-09)

| Area | 11.2.2 | 12.4 |
|---|---|---|
| Sound library | `/Library/Application Support/Logic` (symlink to `/Volumes/External/…/Logic`), `.wav` | `/Volumes/External/Library/Application Support/Logic Pro Library.bundle` (`Apple Loops`, `Patches`, `Plug-In Settings`, `Samples`, …), samples as `.caf`; the old folder is still there but Logic 12 resolves preset paths into the bundle (hazard 13) |
| Launch | as before | `launch` opens no document (`startupAction = 3`, welcome window hidden); 15.6 s cold |
| AppleScript `save document N in` | saves a copy; the document stays at its old path | same (verified with a modified "Untitled": the copy held the unsaved track, the document stayed "Untitled", modified) |
| Closing an untitled project without saving | leaves an empty `Untitled N.logicx` shell (hazard 9) | the "Untitled" found open at run start (`~/Music/Logic/Untitled.logicx`, 9 files written by 12.4, document still untitled and modified) **disappeared** on *close saving no* (folder gone; restored from a copy taken first). Either Logic removed it, or Logic emptied it and hazard 9's empty-shell cleanup removed the empty tree; not yet told apart. Copy any untitled bundle before closing it |
| Menu names used by the harness | File > Import > MIDI File…, etc. | unchanged (`File > Import`: Logic Projects…, Live Loops Grid…, Audio File…, MIDI File…, MusicXML…, Final Cut Pro XML…, AAF…, Create Project from ADM BWF…, Other…) |
| MIDI import into the current project | asks whether to import the file's tempo | no tempo alert when the tempo matches (checked: same 120 BPM) |
| Library pane contents | patches in `Logic Pro.app/Contents/Resources/Patches` | patches in the bundle's `Patches` (5,965 bundles, 5,964 names). The app still ships 7,803 patches in `Resources/Patches`, but 2,812 of those names are **not** in the Library: searching "Throaty Clavinet", "Fingerstyle Bass" or "Liverpool Bass" gives 0 rows; bundle-only "Hidden Geology" and "Disco Percussion+" are found |
| Patch folders | `Instrument/Drum Machine` (DMD kits; `z01 Kit Pieces`), `Instrument/Drum Kit` (DKD), `…/Multi-Channel Kits` | `Instrument/Drums & Percussion/{Electronic Drums, Acoustic Drums, Percussion}`; DMD kits in `Electronic Drums` (pieces in `z01 Kit Pieces`), DKD kits in `Acoustic Drums` (Producer Kits in `z02 Multi-Channel Kits`); other families `Bass, Brass & Woodwind, Guitar, Keyboard, Mallet, Strings, Synthesizer, z_Legacy`. Example: Studio Grand is `Instrument/Keyboard/Acoustic Piano` |
| Loop index | `~/Music/Audio Music Apps/Databases/LogicLoopsDatabaseV10.db` (29,431 rows) | `LogicLoopsDatabaseV11.db` (24,382 rows; same `Loops` columns, file URLs into the bundle) plus a new `ContentDatabaseV01.db` folder (`index.db` + FTS) not used yet |
| Patch completeness | `PatchesFileChecksV1000` cache, else `FileChecks` paths exist | the cache only has 11.x app paths; `FileChecks` still name `/Library/Application Support/Logic/…wav`, which exist in the old folder although Logic 12 loads `<bundle>/Samples/…/<same folder>/<same stem>.caf`. The catalogue now matches (folder, stem) against the bundle: **658 of 5,965 patch bundles are incomplete** (58 kits, 407 patches, 193 kit pieces) |
| Catalogue build | ~13 s (patches on the internal SSD) | ~150 s: the bundle is on a USB ExFAT drive, ~10-20 ms per small file (6,000 `data.plist` = 66-118 s with `cat`). The catalogue is cached by fingerprint; the E2E suite shares one via `CLI_ANYTHING_LOGIC_PRO_CATALOG` |
| Catalogue counts | 277 kits, 3,066 patches, 4,237 kit pieces, 29,247 loops | 233 kits, 2,138 patches, 3,594 kit pieces, 24,382 loops, 233 patterns, 13,899 presets, 46 Session Player styles, 43 templates |
| File > Import > Audio File… | AX press of the item opened "Open File" (its AX `enabled` flag was stale) | the AX press opens **nothing**; the default key command ⇧⌘I opens "Open File" (buttons Play, Hide Options, Cancel, Open). `audio import` sends ⇧⌘I only (X1 C5, 2026-12-16: the unchecked press is gone) |
| AX windows after a project opens | listed at once | sometimes System Events lists **no windows** for a while although the Tracks window is on screen (menu bar present); hit 3 times in full runs (`sounds load` > 30 s, `transport goto`'s 3 s window check). Every project open now waits (≤ 30 s) until AX lists the Tracks window, activating Logic on the first miss (`bridge.wait_tracks_window`); `sounds load` also polls |
| Go to Folder sheet in file panels | opened in time for the typed path | can open **late** and keeps the last path it was given: a full run typed the path before the sheet was up, the sheet showed an older path and the MIDI export wrote nothing (120 s timeout; the open panel then blocked the next test's `open` with −1712). `fill_file_panel` now waits for the sheet (≤ 8 s), selects its text before typing, and waits for it to close before confirming |

## 6. Mackie Control surface (Phase D0, measured 2026-12-09 on 12.4)

The harness can pose as a **Mackie Control** on a virtual CoreMIDI port it creates itself
(`utils/coremidi.py`, stdlib `ctypes`, no MIDI package and no IAC Driver needed) and drive the
mixer the way hardware does (`core/mcu.py`, CLI `surface`). No Accessibility is used.

| Step | What Logic does |
|---|---|
| A port appears | Logic sends device queries at once (`F0 00 00 66 <model> 00 F7`, models 0x10, 0x11, 0x14, 0x15, 0x17) and version requests (`… 13 00 F7`); it repeats the scan at launch and every ~20 s |
| Harness answers as MCU (0x14) | host connection query (`01` + serial `HARNES1` + 4-byte challenge) and version `V1.02`. Logic never sends the `02` host reply; it **installs a "Mackie Control" by itself** (module Logic Control, version 1.02, ports "Logic Harness MCU") and opens *Control Surface Setup* once (the harness closes it). Backup of the surface prefs before: `~/Documents/logic-harness-preserved/com.apple.logic.pro.cs.before-D0-2026-12-09` |
| Connected | initial dump within ~2 s: meter modes `20`/`21`, click `0A`, touch sensitivity `0E`, LCD `12`, LEDs (note-on ch 1), faders (pitch bend ch 1-9), V-Pot rings (CC 0x30-37), timecode/assignment digits (CC 0x40-4B) |
| LCD row 1 | strip names, abbreviated by Logic to ≤ 7 characters ("Studio Grand" → `StdGrn`, "Simple Foundation" → `SimFou`, `St Out`, `Master`); the strip being touched shows `Volume` instead |
| LCD row 2 | V-Pot values (`0` = pan centre); while a fader is **touched** (note 0x68 + strip, vel 7F) Logic prints its exact level, starting in that strip's cell and running past 7 characters (`-10.9 dB`, `+0.0 dB`, `-oo dB`) |
| Faders | pitch bend per strip; 0 dB = 12443, full-scale 16383 is clamped to 14845 (+6.0 dB); a move without touch is still taken; Logic echoes its quantized value (9916 sent → 9874, −6.0 dB) |
| Buttons | mute 0x10+strip toggles; Logic answers with the LED (note-on, 7F/00) |
| Re-creating the port | Logic **ignores** a port with the same name that appears within ~0.3 s of the previous one closing (no traffic for 60 s); gaps of 1-2 s always worked. The bridge waits 2 s after the last close (time kept in the harness home) and re-creates the port once if Logic stays silent for 10 s |

Proof (E2E `TestSurfaceE2E`): track 1 muted over the surface, track 2 set to −6 dB (Logic reads back
−6.0 dB); mix bounce RMS −22.41 → −28.40 dBFS (**−5.99 dB**, peak −5.98 dB).
*All Tracks as Audio Files* stems are **pre-fader** (unchanged by the fader), so they cannot prove
a fader move; the mix bounce can.

Not measured: whether the surface keeps working with the screen locked (the run cannot lock the
Mac); full track names (the LCD only carries Logic's abbreviations; match them against
`track list`).

**Banks (measured 2026-12-10 on 12.4, 10-track project = 12 strips: tracks, `St Out`, `Master`;
in the code since session 15: `McuBridge.home/step/goto/scan`):**
- Bank left/right (0x2E/0x2F) moves the view by 8 strips. Channel left/right (0x30/0x31) moves it by 1.
- The view offset is clamped to 0…(total − 8). With 12 strips, bank right from 0 lands on offset 4, not 8.
- **The offset persists across port reconnects.** Today's `surface` strip 1-8 is relative to wherever
  the view was left, so every operation must home first.
- Logic sends only diffs. A move that changes nothing displayed (8+ identical strips, for example a
  raw MIDI import of all "Studio Grand" = `StdGrn`) produces **no traffic**, but Logic did move.
  A press at an edge also produces none. Moves answer in ~25 ms.
- A burst of 64 bank-left presses homes reliably (sent in 1.5 s).
- Touch is bound to the surface strip, not the channel, so it cannot mark a position.
- No bank or offset LEDs are sent. The assignment digits (CC 0x4A/0x4B) show the mode (`PN`), not the bank.

- **Touching a fader writes `Volume` over two name cells** (its own and the next; for the last cell,
  the previous one) and blanks the neighbour. Logic restores the names only ~2.1 s after the release.
- **Timing of a fader move (measured 2026-12-11, D19):** a touch or a move is answered in ~25 ms
  (the new level on row 2). After the release the level text **stays and stays live** (an untouched
  move still updates it) for **2.04 s**, then names and V-Pot values come back; a touch that changes
  nothing on the LCD sends nothing. So `set_fader` polls instead of fixed waits: each move returns as
  soon as the level changes (at most 0.3 s), the next move is interpolated between the levels Logic
  has shown in this session (halving when one side repeats), the readback is the level shown on a
  new touch right after the release, and a strip already in the homed view is not re-homed (names
  come from the view as it was reached). Per fader 0.3-0.8 s (was 5-7.5 s: 0.35 s per bisection step,
  0.6 s readback, a re-home waiting out `Volume`); a fresh connection's `surface status` read the same
  levels (−7.3, −1.6 dB). `scan` keeps its fixed 0.6 s touch (a neighbour's live text can sit in the
  last cell's search range).
- **A busy Logic can print a level late** (seen 2026-12-12, D6 Rise Line build, twice on the same
  strip, never in 12 later tries): one fader's search took 2.4 s instead of 0.3 s and ended on −8.1
  for −8.0. A move whose level does not change within 0.3 s is no longer added to the learned curve
  (it may be the old text), and `set_fader` searches once more with the curve forgotten when the
  readback misses (`retried` in the result and the build report).
- **The last cell's level is right-aligned:** `-10.9 dB` starts in cell 7's last character
  (`"     -10.9 dB "`), so reading it from cell 8's start gave `0.9`. Cells 1-7 start in their cell.

**Pan (measured 2026-12-10 on 12.4; `mix set --pan`, `surface pan`):**
- The V-Pots start in pan mode: the assignment digits (CC 0x4B/0x4A, MCU seven-segment codes)
  read `PN`. The harness presses *Pan/Surround* (0x2A) only if they read otherwise.
- Row 2 holds each strip's pan as text in its cell: `0`, `-20`, `+37`, `-64`, `+63`.
- A V-Pot turn is CC 0x10 + strip: bit 6 = counter-clockwise, low 6 bits = ticks (max 63). One
  tick moved the knob one unit in every probe (0 → −20 in one turn; +37 → −64 in two, 63 + 38
  ticks). The ring (CC 0x30 + strip) is coarse; the row-2 text is the readback.
- Proof (E2E `TestMixE2E`): track 1 muted, track 2 (Studio Grand) set to −64 and −6 dB: right
  channel −240 dBFS (silent), left −32.86 → −38.84 dBFS (−5.98 dB; the stereo balance pan keeps
  the left at unity).

Design (implemented):
1. `home()`: the bank-left burst, then wait (≤ 3 s) until no `Volume` is left in the name row.
2. `step()`: channel right; moved if traffic arrived within 0.3 s, or if all 8 visible strips were
   display-identical (name, row 2, fader, V-Pot, rec/solo/mute/select LEDs). The end view always
   holds `St Out` and `Master`, so an all-identical view is never the end.
3. `goto(n)`: home, step until strip n is in view; `LookupError` past the end.
4. `scan()`: names first (home + steps, no touches), then levels in a second pass that steps the
   now-known count, because touches leave `Volume` behind.
5. Strip numbers are global (1…total) in `surface status/fader/set`.
6. Cost: one step per strip past 8 (~0.3 s), so `status` on 100 tracks needs ~30 s of steps plus
   ~0.8 s per strip for levels. Bank-right jumps could cut that; not needed yet.

**Sends (measured 2026-12-10 on 12.4; `mix send`, `mix status`):**
- *Send* (0x29) puts the V-Pots on sends. Each press toggles between two views: the
  **multichannel view** (one send slot across the 8 strips; digits `S1`..`S8`) and the
  **channel view** of the selected channel (digits `SE`, row 1 `-` in all 8 cells). The view
  persists across reconnects; from pan mode a press can land on either one. The harness uses the
  multichannel view only and presses until the digits read `S` + a digit (≤ 4 presses).
- *Cursor Down / Up* (0x61 / 0x60) select the send slot: `S1` → `S2` … `S8`.
- **Holding** *Send* shows the parameter labels on row 2 (digits `S_`):
  `Dest   Level  Pos    Mute   CStrip CStr2  Ds/LvM Ds/LvC`. Pushing V-Pot 1 (note 0x20) while
  holding it picks **Dest**, V-Pot 2 (0x21) picks **Level**; on release the view stays `S1`. Logic keeps
  the choice across slots and reconnects. In Dest, row 2 holds each strip's destination (`--` = no
  send, `Bus 2`); in Level, its level (`+5.1dB`, `-oodB`, and `-78.4` without the unit when
  it does not fit; blank = no send in that slot).
- A mode change writes a **transient** right-aligned text over the end of row 1 for ~2.1 s
  (`Send 1 Parameter: - `, `Pan/Surround parameter: - `); a V-Pot push in the held view writes it
  from the pushed strip's cell. It covers strip names (a first `mix status` listed strips "Pan/S",
  "urround", … and lost St Out/Master), so the harness waits for names after every mode change
  (`McuBridge.wait_names`) and never reads row 1 for names right after one.
- **Destination:** in Dest, a V-Pot turn browses `--`, `Output 1`, `Output 2`, `Bus 1`, `Bus 2`, …
  (one tick per entry; 30 ticks from Bus 16 gave Bus 46; turned left past `--` it stays there).
  Row 1 shows `Send 1 Destination` over the strip's cell, and the candidate blinks after ~2 s.
  **Nothing changes without a push:** a V-Pot push (note 0x20 + strip) shows `Send 1 Instantiate`
  and commits it.
- **Logic creates the Aux by itself:** pointing a send at a bus with no Aux strip yet creates
  `Aux N` (numbered in creation order, not by bus). Its strip is placed after the tracks, before
  St Out, and it gets **no plug-in**. Re-pointing a send at a bus that already has an Aux creates
  nothing. The Aux does **not** appear in the Tracks area (`track list` is unchanged), so Logic's
  track numbers still map to the first strips.
- **A Drum Machine Designer kit owns buses of its own, behind Auxes that are not mixer strips**
  (found by the Bus Ride song, 2026-12-10). In a project with the Soul Fire kit, sends to Bus 2,
  3 and 4 showed `Instantiate`, read back as set, and created **no** strip; Bus 9 then created
  `Aux 7` (Aux 4-6 exist but are not shown). Such a send feeds the kit's internal sub-mix. The same
  sends in a project without the kit created Aux strips. Logic also numbers Auxes globally, so a
  gap in the `Aux N` numbers shows hidden Auxes. `mix send` therefore checks a new destination that
  created no strip: if no other strip already sends to that bus, it puts the send back as it was
  and fails ("Bus 4 already feeds an Aux that is not a mixer strip …").
- **A patch can bring its own send and Aux.** Classic Suitcase Mk IV loads with send 1 → Bus 1 at
  −32.6 dB and an Aux strip named after its reverb, `LR/Lar` (ChromaVerb on insert 1), not `Aux N`.
  `mix status` marks strips that are not tracks with `kind` (`aux`, `output`, `master`) and
  `mix send` lists `aux_strips`.
- **Removing a send:** browse Dest to `--` and push; its Level cell then reads blank
  (`mix send --remove`).
- **Level:** a fresh send starts at `-oo`. Logic's readout after k ticks fits
  **6 + 40·log10(k/128)** dB, k = 0..128 (within 0.1 dB: 1 → −78.4, 2 → −66.3, 12 → −35.2,
  42 → −13.4, 105 → +2.5, 128 → +6.0). A tick is ~0.2 dB near 0 dB and ~2 dB near −40 dB, so
  0.0 dB itself is not reachable: `mix send --level 0` lands on the nearest tick and reports its
  `tolerance` (one tick at that level). The harness jumps by the model, then moves single ticks while
  they get closer, so the model's 0.1 dB error never matters.
- Proof: E2E `TestSendsE2E` (below).

**Plug-ins (measured 2026-12-10 on 12.4; `mix insert`, inserts in `mix status`):**
- *Plug-in* (0x2B) toggles the same way: multichannel `P1`..`P8` (one insert slot across the
  strips; row 2 holds Logic's abbreviations, `Cha EQ`, `Comprs`, `ChrVer`, `SilVer`, `--` = empty) and
  the channel view `PL`. Cursor Up/Down select the slot.
- A V-Pot turn on an **empty** insert browses Logic's whole insert list, two ticks per entry,
  full names on row 2 (`ChromaVerb (s/s)`), `Insert 1 Plug-in` on row 1: 141 entries here, from
  `Parametric EQ`, `Low Pass Filter`, … `SilverVerb`, `PlatinumVerb`, … `Space Designer`, …
  `ChromaVerb` (entry 108), … to `AUSoundIsolation`. A push inserts it. **No plug-in window opens**.
- After the insert, Logic shows the **new plug-in's parameter page** (row 1 `Predly RooSiz Reflct
  …`, row 2 its values, `Off` for ChromaVerb's first) while the digits **still read `P1`**. The first
  readback read `Off` as the insert's name for this reason. One *Plug-in* press brings the strips back
  (`McuBridge.back_to_strips`, which checks the strip's name on row 1).
- The harness never browses an occupied slot, so it never replaces a plug-in.
- Studio Grand's own channel strip already carries Channel EQ, Compressor and ChromaVerb on
  inserts 1-3, so a "dry" Studio Grand still has its own room. A send proof must compare like with
  like (same track, same take, with and without the send).
- Cost: `mix status` with sends and inserts reads 8 send slots and 8 insert slots per bank of 8
  strips: ~30 s for 6 strips (`--no-sends`/`--no-inserts` skip them). `mix send` with `--bus`
  scans the strips before and after (to name a created Aux): ~19 s. `mix insert` browses at
  ~0.15 s per entry: ~30 s to reach ChromaVerb.
- Not measured: Pos (pre/post), send mute, the channel views (`SE`/`PL`), or what happens past
  the end of the insert list (the harness stops when the name stops changing or repeats).

**Plug-in parameters (measured 2026-12-11 on 12.4; `fx params`, `fx set`):**
- **Opening:** in the multichannel `P<slot>` view a V-Pot push (0x20 + strip) on an occupied insert
  opens its parameter pages: row 1 holds 8 abbreviated names, row 2 their values, and the digits
  **still read `P<slot>`**. A Plug-in press goes back to the inserts; from pan mode a Plug-in
  press can return to the pages last shown, so the harness reaches the insert view from pan mode
  and checks that row 1 shows the strip names (a run once read `Post Q`, a parameter value, as an
  insert). On a page, Cursor Up/Down switch to the channel's other inserts, not the slot.
- **The pages belong to the focused channel.** A push on an **Aux** strip sometimes opened the
  selected track's plug-in instead (Shelf Life song: `fx params "Aux 4"` listed a Channel EQ for
  the Aux's ChromaVerb, again after reconnecting; track strips always opened their own). The
  channel view `PL` (row 1 `Ins1Pl … Ins8Pl`, row 2 the focused channel's 8 inserts) shows which
  channel that is, and a push on `PL` cell k opens its insert k+1. The *Select* button (0x18 +
  strip) focuses a strip and writes `Select` over its name for ~2 s. A second Select on an Aux
  that is already focused left it unfocused (the selected track came back). So `open_plugin`
  pushes, compares `PL` with the strip's 8 inserts (read in `P1`..`P8`), selects the strip if they
  differ (and a track then the Aux once more), and opens the slot from `PL`. Selecting changes
  Logic's selected strip.
- **A plug-in window opens** while the surface shows its pages (named after the track: an
  `AXDialog` whose first text is `View:`) and closes when the surface leaves them. One left open
  (after a run that failed on a page) reads as an alert and blocked `audio bounce`; the bridge's
  alert check closes it first (`close_plugin_windows`; its close button has no subrole, only the
  description `close`).
- **Paging:** Cursor Left/Right (0x62/0x63) page 8 at a time. Each press writes `Page k/M` over row
  1 (cols ~42-55) for ~1.5 s, at the ends too; the text can come late (a 3-page Compressor once
  read as 1 page with a short wait), so the harness waits up to 1.5 s. The last page is aligned to
  the end and overlaps the one before: Channel EQ has 42 parameters on 6 pages (page 6 = 35-42),
  ChromaVerb 9 pages, Compressor 3 (20), Bitcrusher `Page 1/1` (6). Logic reopens the page shown
  last, and the first view can be off the grid (a kit's EQ opened at parameter 13); a page press
  snaps to the grid. The harness homes to page 1 first.
- **Turning:** a V-Pot turn changes the value and shows the **full name and value** for ~2 s on
  that cell. Text that does not fit before column 55 is right-aligned to end at column 54
  (`High Shelf Gain` on cell 6 starts at column 40), and the cells it covers are blanked; a full
  name can be followed by the next cell's own name after one space (`Low Cut Slope Pea1Ga`).
- **Steps:** frequency is logarithmic (~16 Hz a tick near 250 Hz, ~80 Hz near 1.3 kHz); gain 0.3
  dB a tick; Q nonlinear; enums step through text (`CirTyp`: Platinum Digital, Studio VCA, Studio
  FET, Classic VCA, Vintage VCA, Vintage FET, Vintage Opto; slopes `6/12/18/24/36/48 dB/Oct`).
  `fx set` turns proportionally with a learned rate (capped growth), then single ticks with a
  step back; `tolerance` is the last step. A text value that is not found puts the old one back.
- Unused parameters read `-` and are skipped (ChromaVerb 24, 36-43).
- **Several parameters in one call (D19, measured 2026-12-11):** `fx set T P1 V1 P2 V2 …` opens the
  plug-in once, finds every name first (walking only as far as the last one needed), then sets them
  page by page from the highest down, checking each page's names before a turn (and waiting out the
  ~2 s full-name text a turn leaves). Channel EQ on a one-track project: one parameter 24.6-27.6 s
  (opening 12.8 s of it: reading the 8 insert views ~5.4 s, ~1 s per mode change), two 35 s, four on
  two pages 38 s (four single calls ~100 s). `Page k/M` costs ~1.75 s per page shown.
- Proof: E2E `TestFxE2E`: `fx add 1 "Channel EQ"`, `fx set HiShF 1000`, `HiShGa -24`; the bounce's
  2-12 kHz band fell from −14.6 to −37.3 dB, 60-400 Hz within 1.3 dB.
- **Page map cache (D19 (5), measured 2026-12-12):** each plug-in's pages (LCD name → page count,
  then per page its first index and the 8 names) are kept in `fx_pages.json` in the harness home.
  With the plug-in cached, `fx set` does not home to page 1: one Cursor Left shows the page Logic
  reopened on, then it goes straight to the page needed. The names Logic shows there are checked
  against the cache before any turn; a different page count, a name not in the map, or other names
  on the page fall back to homing and walking (and the map is rewritten). Channel EQ, Master Gain
  (page 6 of 6), one parameter per CLI call: uncached 34.2 s, cached 23.9 s (37.9 / 25.9 s
  before D19; 30.1 / 17.7 s with the faster slot, open and leave waits that were taken back). A broken or missing file only costs the walk.
- **Answer times (measured 2026-12-12, 12.4):** Cursor Up/Down between insert slots is answered
  with the new digits and row 2 in one burst 0.02-0.28 s after the press; a V-Pot push 0.02-0.03 s;
  a Plug-in press 0.03-0.05 s. After a push or a Plug-in press the harness waits for the digits or
  the LCD to change, then 0.15 s of quiet (at least 0.2 s), instead of the fixed 0.6 / 1.0 s waits.
  A slot step keeps at least 0.3 s from the press plus 0.15 s quiet (as before): with only 0.1 s
  quiet after the digits, one full-suite run failed `fx add` on slot 4, most likely by reading
  slot 3's row 2 (row 2 can trail the digits). The push that opens a plug-in's pages keeps its
  1.0 s (as before). Leaving the surface still switches to Pan and waits ~2 s for the strip names
  before closing: a trial that closed during the "Pan/Surround parameter" text was followed by
  hazard 19 (a second Mackie Control), so it was reverted. What is left of a cached `fx set` (~24 s) is Logic's own: port connect
  ~2.8 s (its initial state, then 0.6 s quiet), the `Page k/M` text ~1.7 s, the names after Pan
  ~2 s (on entry and on leaving), the kept insert-view focus check ~6 s (14 slot steps of at least
  0.3 s + quiet), the 1.0 s opening push, and the V-Pot turns 0.5-3 s.

## 7. Speed (D19, measured 2026-12-12 on 12.4)

Rule: no check is lost; every value is still read back and `verify` stays on.

- **Track headers:** finding the `Tracks header` group walks the window's AX tree (`findByDesc`):
  1.3 s of a 1.5 s read on a 3-track project. The group's path (child indices from the Tracks
  window, e.g. `8,2,1,2,1,1`; it was `9,2,…` with another window layout) is kept for the process and
  in `ax_paths.json` in the harness home; every read checks the element's description is still
  `Tracks header` and searches again if not. The rows are read in bulk (`description of every UI
  element`, `position of every …`): 0.24 s a read, same rows. A track added between those bulk
  reads leaves the lists of different sizes (full suite, boom-bap song: "Can't make item 3 of
  {…}", -1700), so the sizes are compared and the read is made again (up to 5 tries). A song build reads the headers 15+
  times; sound loads went from 68.6 s to 42.5 s for three.
- **Stem export:** Logic renders every track's stem at once; with the track count known, `verify`
  polls the files every 0.25 s once that many are there (three 1 s polls before). Verify 36.5 →
  34.0 s on Shelf Life's spec.
- **Song build of Shelf Life's spec (verify on, no bounce):** 143.4 s → 109.5 s (the D19 target of
  80 s was not reached). What is left: import + save 14 s, three sound loads ~42 s, surface and
  faders ~7 s, marker readback 8 s (a MIDI export through the file panel), verify ~34 s (the stem
  render ~20 s), close 3 s. The test song Quick Turn (same parts, D minor, 88 BPM) took 108.8 s
  without its 32 s bounce.
- **Markers:** the saved `ProjectData` holds each marker's name as an RTF block (`{\rtf…\cf2 Intro}`),
  516 bytes apart; where it keeps the positions was not found, so the readback still exports MIDI.
