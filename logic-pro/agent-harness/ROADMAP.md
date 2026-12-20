# Roadmap: cli-anything-logic-pro → expert Logic Pro harness

**Current plan · 2026-12-19** · [Suggested order](#suggested-order) · [X1 tracker](X1_FINDINGS.md) · [Listening log](LISTENING.md)

**Goal** — Turn a brief into an emotionally convincing instrumental in Logic Pro 12.4.
Deliver editable tracks, a stereo mix and aligned stems. Let the listener keep a take,
change a few bars and recover the original. Focus on hip hop, trap and R&B. Vocal
generation is outside scope.

**Resume here.** X1 batches 1–4 and [score correctness](#score-correctness) (X2, X3) are done and
merged. Step 2 has begun: the user kept Answer Late B, the take with `phrasing: answer` (first of three blind comparisons; two are done). Still to decide:
whether new songs use it by default; today they do not. In the voicing pair
(Half Light) the user kept `close`; heartbroken briefs use `open` today. Next compare the pickup kick.
The first listening milestone is an eight-bar hook the user wants to replay. The order below
supersedes older “resume here” notes in the historical progress log.

**Repository** — [logic-pro-agent-harness](https://github.com/conman688/logic-pro-agent-harness),
under `logic-pro/agent-harness/`. Follow the [review protocol](../../reviews/PROTOCOL.md)
for review commits. Ask the user before other commits and pushes.

## Historical baseline (2026-12-08, Logic Pro 11.2.2)

| Area | At baseline | Main limits then |
|---|---|---|
| Projects | new/open/save/close/info, close-before-open guard | One project at a time; no templates/alternatives |
| Tracks | live AX list, add (audio/instrument/ext-MIDI), select (real click), rename | No delete/reorder/stacks; no patch choice by name |
| Sounds | GM program → patch on MIDI import (measured table) | Only GM-mapped patches; Producer/DMD/808 kits unreachable; 2 of 6 kits are kick-only |
| MIDI | deterministic SMF writer (notes/chords/drums, multi-kit), import new/current, export | No placement at a bar/track; no swing/humanize; no region editing |
| Transport | play/stop/toggle/record, goto + **readback** of position | Play state not read back; default key commands assumed |
| Audio | import, bounce (verified header + peak/RMS), inspect | Bounce settings controlled since 1.6; no loudness |
| Verification | 132 tests (117 unit, 15 real-Logic E2E) | No per-part audibility check (caused the missing-snare incident); E2E takes ~3.5 min and drives the user's Logic |
| CLI-Anything SOP | package layout, `--json`, REPL, SKILL.md, TEST.md | **No `preview` command group** (preview-bundle/v1) |

Lessons that shape this roadmap (details in `LOGIC.md` §4):
1. Opening Logic's menus via AX crashed it twice, so the harness presses menu *items* directly and never opens menus.
2. Rapid close → open crashed Logic's audio thread, so every close waits and settles.
3. Modal alerts silently swallow input; disabled menu items accept presses silently.
4. GM kit choice is a trap: the "808" and "Tough Kit" patches are kick-only.
5. "Not silent" is not proof. Every claim about sound needs an isolated, like-for-like measurement.

## Principles for every item below

- **Readback over belief.** Each command reports state read *from Logic* (AX tree, export
  readback, plist, rendered audio), with any mismatch in `warnings`.
- **Measured proof.** Sound-producing features ship with an isolated-stem E2E check:
  per-part level, frequency-band presence, timing.
- **Never destroy.** Unsaved work blocks actions; replacements go to the Trash; no bundle writes.
- **Crash budget zero.** A new GUI path ships only after N=20 repeated runs without a Logic crash report.
- **Test song at every milestone** (rule from the user, 2026-12-10). When a roadmap item is
  finished (marked ✅), and before its branch is merged, make a test song with the harness that
  uses as many features as possible, and above all the one just added. Use only harness commands,
  as an agent would. Save it in `~/Music/Logic/<Song Name>/` (`.logicx`, a bounced WAV and MP3,
  stems, and a `report.json` listing every command run, its result and each feature exercised).
  Every bug the song finds is fixed before the merge: a failing unit test first, then the fix,
  then the song step re-run in Logic. Record the song and its findings in the Progress log.
  Example: "Concrete Proof" (2026-12-10) found six bugs (LOGIC.md hazard 18).
- **Token budget (agent sessions).** Status updates only when needed: one line at a phase change,
  a real finding, a blocker or a decision for the user. No per-command narration, no recaps, no
  re-reading files already in context; trim command output (`tail`, `grep`) before it lands.

---

## Phase X: Codex adversarial review fixes (X1, 2026-12-16; do these first)

Codex's adversarial review found 33 defects (22 high) and audited the harness against the goal
(a full command suite for Logic and an on-command producer). **Tracker: [X1_FINDINGS.md](X1_FINDINGS.md)**
(every finding, its fix batch and status; Part 2's ten next steps and the missing Logic
capabilities). Full evidence: `reviews/X1-adversarial-review.md`. Batches, one PR each:
1 safety ✅ (PR #33), 2 verification ✅ (PR #34), 3 brief and song bugs ✅ (PR #35),
4 replayability ✅ (PR #37), 5 played feel (C31, C32) open. Then Part 2's
steps become milestones here.

## Phase 0: Hardening

| # | Item | How | Done when |
|---|---|---|---|
| 0.1 | ✅ **Per-part audibility verifier** (done 2026-11-21) | `audio verify [--midi] [--strict]`: one *All Tracks as Audio Files* export (instead of solo + bounce per track) + numpy per-piece/pitch checks; `audio stems`, `audio analyze` | Done: real-Logic E2E `test_kick_only_kit_is_caught` fails the Tough Kit beat (exit 4, snare + hat) and passes SoCal |
| 0.2 | Key-command independence | Read the user's key-command assignments (Logic key-command file / *Key Commands* window), or use menu items where they exist (Navigate > Go To, Edit > Undo) | Transport works with a customized key-command set |
| 0.3 | Play-state readback | AX: Control Bar play/record buttons expose a pressed state (needs probe) | `transport status` source = `logic` |
| 0.4 | Scrolled/hidden tracks | Navigate > *Scroll to Selection* + AX scroll area; handle Track Stacks (expand/collapse) | `track select 40` works in a 60-track project |
| 0.5 | Alert registry | Table of known Logic alerts → safe default answer (`No input source` → OK, `Import Tempo` → flag, `close current project` → guarded) + unknown → fail | Every alert seen in testing has a row and a test |
| 0.6 | Localization | Menu strings looked up from `<lang>.lproj/Localizable.strings` instead of hard-coded English | Suite passes with Logic set to German |
| 0.7 | 🟡 Faster, isolated E2E (markers, smoke tier, shared project in `TestLogicGUIE2E` done 2026-12-09; other classes, isolation open) | Reuse one project per class, parallel-safe temp dirs, `pytest -m gui` markers; optional dedicated macOS user for tests | E2E < 90 s; never touches the user's open project |
| 0.8 | Crash watchdog | Snapshot `~/Library/Logs/DiagnosticReports` before/after each E2E test; fail with the crash stack if Logic crashed | Crashes surface as test failures with symbols |
| 0.9 | ✅ Tidy side effects (done 2026-12-07: every close deletes a file-less `.logicx` shell; 173 old stubs moved to Trash) | `cli-anything-logic-pro doctor --cleanup` lists (and Trash-moves on request) the empty `Untitled N.logicx` stubs Logic leaves | Stub count reported, cleanup is opt-in |

## Phase 1: Sound selection and mixing (biggest musical gap)

| # | Item | How | Done when |
|---|---|---|---|
| 1.1 | ✅ **Load any patch by name** (done as C2: `sounds load`) | Library pane (key `Y`) AX: search field → result list → load on the selected track. Unlocks Producer Kits, Drum Machine Designer (boom-bap, trap, 808 kits), Alchemy, Sampler, Studio Horns/Strings | `track patch 3 "Boom Bap"` loads it; `track list` shows the new name; isolated bounce has snare/hat band energy |
| 1.2 | Patch catalogue | Index Logic's patch library on disk (`/Library/Application Support/Logic/Patches`, `~/Music/Audio Music Apps/Patches`) into searchable JSON, with category tags (kit, bass, keys) | `sounds search "808"` returns real patch names the agent can load |
| 1.3 | ✅ Channel-strip basics (done 2026-12-10 over the Mackie Control, not AX: `mix set TRACK --volume --pan --mute --solo`, `mix status`, `surface pan`; proved in a bounce) | Track-header AX already exposes **Mute, Solo, Record Enable, Input Monitoring, Volume slider, Pan knob**: read all; set via AX value where honored, else CG drag | `mix set 2 --volume -6 --pan -20 --mute` with readback |
| 1.4 | ✅ Sends and buses (done 2026-12-10 over the Mackie Control, not AX: `mix send TRACK --bus N --level DB [--slot]`, `mix insert TRACK\|"Aux N" PLUGIN`, sends and inserts in `mix status`; Logic creates the Aux itself) | Mixer window (`X`) AX; create aux, set send level | Reverb bus on keys, verified by tail energy after note-off |
| 1.5 | ✅ Plug-ins (done 2026-12-11 over the Mackie Control, not AX: `fx add`, `fx params`, `fx set TRACK\|"Aux N" PARAM VALUE [--slot]`, numbers and text values read back; a −24 dB high shelf proved in the bounce spectrum) | *Mix > Search and Add Plug-in…* (present in 11.2.2) + plug-in window AX for a whitelist of Logic stock plug-ins (Channel EQ, Compressor, ChromaVerb, Limiter) | `fx add 1 "Channel EQ"`; bounce spectrum shows the EQ change |
| 1.6 | ✅ Deterministic bounces (done 2026-12-07) | Drive the bounce dialog: format (WAV/AIFF/CAF/MP3), bit depth, sample rate, **normalize off/on**, range | Done: `audio bounce --format/--bit-depth/--sample-rate/--normalize/--mp3/--start/--end`; settings read back from the dialog and checked against the file header; real-Logic E2E writes one 16-bit/48 kHz WAV, not normalized |
| 1.7 | Loudness and mastering | Song builds leave −6 dB headroom on St Out (2026-12-11; peaks −9.5 to −4.7 dBFS). LUFS-I, true peak, LRA in `audio inspect` (ITU-R BS.1770, numpy); *Mix > Mastering Assistant…* automation | `audio master --target -14` hits −14 ±0.5 LUFS, measured |

## Phase 2: Arrangement and editing

| # | Item | How | Done when |
|---|---|---|---|
| 2.1 | ✅ **Project readback** (done 2026-12-09 via the AX region tree: `project regions`; export menu routes ignored on 12.4) | *File > Export > Project to Final Cut Pro XML…* / *Project as AAF File…* / *Score as MusicXML…*, then parse regions, track order, positions and tempo map | `project inspect --regions` lists every region with start/length/track |
| 2.2 | ✅ Place MIDI at bar N on track T (`midi import --at --track`, proved by readback), done 2026-12-09. Two Logic crashes during its development (LOGIC.md hazard 14), guarded since; soak 10/10 with no crash. Open: the emptied import track stays (*Delete Track* ignored over AX) | Select track + set playhead (`goto`) + *Import > MIDI File…*; confirm via 2.1 | `midi import x.mid --track 3 --at 9` verified by readback |
| 2.3 | Tempo, meter, key changes | Global Tracks (*Track > Global Tracks*) or LCD AX; tempo maps via MIDI conductor import (*Import Tempo*) | `project set --tempo 92 --key "C minor"` reflected in MetaData.plist |
| 2.4 | Markers and sections | *Navigate > Create/Rename/Delete Marker* (present), Arrangement track | `arrange markers "Intro:1 Verse:5 Hook:13"` |
| 2.5 | Region ops | Duplicate/loop/delete/quantize/transpose via Edit menu + region inspector AX | Loop the drum region 4×; readback shows 4 regions |
| 2.6 | Track management | delete, reorder, color, icon, Track Stacks (*Create Track Stack…*), hide | Readback order matches the request |
| 2.7 | Undo bridge | Map `session undo` optionally to *Edit > Undo* (present) with Undo History readback | Undo of a track add removes it in Logic |
| 2.8 | Templates and alternatives | *Save as Template…*, *Project Alternatives* | `project new --template "Hip Hop Starter"` |

## Phase 3: Musicianship layer

| # | Item | How | Done when |
|---|---|---|---|
| 3.1 | **Groove engine** in `midi create` | Swing (16th/8th %), humanize (timing ±ms, velocity ±), ghost notes, accent maps; genre presets (boom-bap 58 % swing, trap 16th hats with rolls, house 4-on-floor) | Swing measurable in exported MIDI; A/B renders sound different |
| 3.2 | Song description file | `song.yaml`: sections, chords per bar, instrumentation (patch names), drum patterns, then MIDI per part, then Logic build, then bounce. One command from brief to mix | `song build song.yaml` produces project + stems + report |
| 3.3 | Logic 11 Session Players | *Track > New Session Player SI Track…* (present): drummer, bass player, keyboard player following the chord track | Session Player bass follows a 4-chord progression (verified by pitch analysis) |
| 3.4 | Drummer track, Step Sequencer, Live Loops | Drummer region settings via AX; Step Sequencer patterns; Live Loops cells | One example each with readback |
| 3.5 | Music theory helpers | Key/scale validation, voice leading for chord voicings, bass-line generation from chords, melody contour checks | Unit-tested theory module; generated parts stay in key |

## Phase 4: Audio and delivery

| # | Item | How | Done when |
|---|---|---|---|
| 4.1 | **Stems** (export done via 0.1: `audio stems DIR`) | *File > Export > All Tracks as Audio Files…* + file-panel driver | Remaining: sum of stems ≈ mix (null test within −40 dB), export-option control |
| 4.2 | Bounce in place / freeze | *File > Bounce > Regions/Tracks in Place…* (present) | Audio region replaces MIDI; readback confirms |
| 4.3 | Recording | Arm track, count-in, record N bars from input; check input permission (`NSMicrophoneUsage`) | Recorded region exists with non-silent audio |
| 4.4 | Audio analysis suite | Per-stem LUFS, spectrum, onset/tempo detection, pitch tracking (for checking basslines/melodies) | `audio analyze` JSON used by every sound E2E test |
| 4.5 | Delivery profiles | Streaming (−14 LUFS, −1 dBTP), club, podcast; MP3/AAC/WAV; metadata tags | `audio deliver --profile streaming` passes its own checks |

## Phase 5: CLI-Anything compliance and agent experience

| # | Item | How | Done when |
|---|---|---|---|
| 5.1 | **`preview` command group** (SOP requirement) | `preview recipes/capture/latest/diff` → preview-bundle/v1: short bounce (bars N–M), waveform + spectrogram PNGs, JSON summary (tracks, levels) | `cli-hub previews inspect` renders it |
| 5.2 | Live preview + trajectory | `preview live start/push/status/stop`; `session.json` head + append-only `trajectory.json` | Agent sees the command-to-render history cheaply |
| 5.3 | Dry-run and plans | `--dry-run` on every mutating command shows the exact menu/key/click plan | Plans are logged and replayable |
| 5.4 | Structured error codes | Stable `error_code` values (`TCC_ACCESSIBILITY`, `LOGIC_ALERT`, `MENU_DISABLED`, `KIT_KICK_ONLY`…) with fix hints | SKILL.md documents each |
| 5.5 | Publish | Add to the CLI-Anything monorepo (`logic-pro/agent-harness`), `registry.json`, PyPI `cli-anything-logic-pro`, `npx skills add` | Installs cleanly on a fresh Mac |
| 5.6 | Agent eval | 10 benchmark briefs (lo-fi, boom-bap, house, ballad…) run end-to-end by an agent using only the CLI; scored on success, verification pass rate and crash count | Tracked per release |

---

## Phase C: Creative engine (multi-genre, the whole library)

Added 2026-12-07 after a read-only survey of the installed library. **Goal:** an agent says
"dusty boom-bap, 88 BPM, G minor" or "deep house, 122" and gets a genre-authentic, verified
track built from Logic's *real* kits, patches and loops, not GM approximations.

### What is installed (measured, read-only)

The full Logic library (~105 GB) is installed. Samples and loops live on `/Volumes/External`
behind symlinks at `/Library/Application Support/Logic`, `…/GarageBand` and
`/Library/Audio/Apple Loops/Apple`.

| Asset | Where | How many | Searchable by |
|---|---|---|---|
| Instrument patches | `Logic Pro.app/Contents/Resources/Patches/Instrument/…` (`.patch` bundles, `data.plist`) | 6,638 (+550 Aux, 368 Audio) | name, category = folder path; genre/mood tags on only 397 |
| Drum Machine Designer kits | `Patches/Instrument/Drum Machine/` | 218 kits + 4,237 single pieces | name: Boom Bap, Trap Door, Trap Heat, Dusty Fingers, Crate Digger, 808 Flex, Roland TR-808/909, Lo-Fi Feels, Ibiza, Deep Tech, Big Room… |
| Drum Kit Designer + Producer Kits | `Patches/Instrument/Drum Kit/` | 20 kits + 32 "+" kits (+7 percussion) | name (SoCal, Neo Soul, Brooklyn, Old School+, Studio R&B+, Vintage Breaks+…) |
| Apple Loops | 30,970 `.caf`, indexed in `~/Music/Audio Music Apps/Databases/LogicLoopsDatabaseV10.db` (SQLite) | 29,431 rows: 22,332 audio, 6,466 MIDI | **genre, instrument, key + major/minor, tempo, beats, mood descriptors, MIDI vs audio** |
| Session Player styles | `Logic Pro.app/…/GI/SessionPlayer.glibb/genreCharacterMap.plist` | 46 styles (Electronic Drummer: Boom Bap, Trap, Modern Hip Hop, Tech House…; Bass; Piano) | style → **default kit patch + default tempo** (e.g. Boom Bap → Dusty Fingers, 86 BPM) |
| Step Sequencer patterns | `…/Resources/Step Sequencer Settings/*.pattern` (XML) | 233 (52 drums, 50 bass, 38 melodic, 32 chords) | name/category: "Deep Dembow Beat", "Hype Beat", "808 Flex"… |
| Templates and Live Loops grids | `…/Resources/Project Templates/` | 6 new-project templates (Hip Hop, Electronic…), 32 grids | name |
| Plug-in presets | `.pst` / Alchemy `.acp` | ~10,000 (Alchemy 3,748) | folder path |

Loadability: `~/Library/Caches/com.apple.musicapps/Logic/PatchesFileChecksV1000` marks each
patch Complete / MissingFiles (5,859 complete, 321 not: 17 DMD kits lack samples). The
library has some quirks: skip exFAT `._*` files, drop `isWebLoop=1` loop rows, and note
that `13 Drummer` loops are not in the loop database.

### Milestones (in order; each ends with real-Logic proof via `audio verify`)

| # | Milestone | How | Done when |
|---|---|---|---|
| C1 | ✅ **Sound catalogue** (`sounds index / search / info / stats`), done 2026-12-07 | Read-only crawler → harness-owned SQLite at `~/.cli-anything-logic-pro/catalog.db`: patches (path category, `data.plist`, tags, completeness), kits, loops (attach Logic's loop DB read-only, join `Keywords`), Session Player styles, step patterns, templates. Unified genre ontology (loop genres + patch tags + Session Player styles). `doctor` checks `/Volumes/External` is mounted. | `sounds search "trap 808" --type kit` returns Trap Heat / 808 Flex (complete only); `sounds search --type loop --genre "Hip Hop" --instrument Keyboards --key "G minor" --bpm 80-95` returns rows with file paths |
| C2 | ✅ **Load any patch or kit by name** (`sounds load ITEM --track N`), done 2026-12-07 | Probe result: the Library pane is plain AX: select track (CG click; resets the pane) → show pane (`Y`) → set the search field's AX value + `AXConfirm` → AX-select the exact-name row in the results table → read back the pane's patch-name header. No typing, no fallbacks needed. | Done: Tough Kit beat fails `audio verify`; after `sounds load "Dusty Fingers" --track 2` it passes kick/snare/hat (real-Logic E2E) |
| C3 | ✅ **Apple Loops in songs** (`sounds place LOOP --bar N`), done 2026-12-07 | Probe result: *File > Import > Audio File…* tempo-follows Apple Loops (not key-follows) and drops the region on the selected track at the playhead's bar. Audio loops: `audio import` at bar N on a chosen track (needs 2.2 placement), then check Logic tempo-follows Apple Loops (probe). MIDI loops: extract the embedded `MThd` from the `.caf`, transpose/re-time in Python, feed `midi create`/import, and load the loop's own patch via C2. | A G-minor hip hop keys loop at 90 BPM lands on bar 5 in a G-minor, 90 BPM song; verify shows onsets on the grid and pitch in key |
| C4 | ✅ **Pattern and groove library** (= 3.1 + 3.5): done 2026-12-09 (live proof on 12.4: export identical, swing 55.83 % → 56.24 % in audio); **Logic oracle ✅ 2026-12-10** (session 12): every rendering rule measured against Logic 12.4 (41 patterns C major, 7 A major), ported with unit tests, 14 exports as offline fixtures, `midi pattern-region` / `midi pattern-diff`, real-Logic E2E; `SWING_TOL` 1.5 | Parse the 233 `.pattern` files into our grammar; per-genre drum, bass and chord-rhythm patterns; swing/humanize/ghost notes; key/scale helpers; chord-progression bank per genre. | `midi create --pattern "Deep Dembow Beat" --swing 56` round-trips; swing measurable in output |
| C5 | ✅ **Genre profiles** (done 2026-12-09: `genres list/show`, 10 profiles, all resolve on 12.4; trap's kit + 808 pass `audio verify`) | `genres/*.yaml`: tempo range, swing, kit candidates, bass/keys/lead patch candidates, loop queries, patterns, progressions, arrangement template, mix balance. Seeded from library data (Session Player default kit/tempo, loop tempo/key statistics per genre) and then curated. First set: boom-bap, trap, lo-fi, house, techno, R&B/neo-soul, pop, rock, reggaeton/dembow, cinematic. | `genres show trap` lists real, complete patches and loops |
| C6 | ✅ **Brief → track** (= 3.2): done 2026-12-09 (10/10 genres; full suite green) | `song.yaml` (sections, chords, parts with sound queries) + `song build`: render MIDI, build project, load patches (C2), place loops (C3), verify, bounce, report. `song brief "dusty boom-bap, 88, G minor"` fills a `song.yaml` from the genre profile. | One command produces a project + bounce + verify report for each starter genre |
| C7 | **Session Players** (= 3.3) | New Session Player track with a genre style (drummer/bass/keys following chords) as a "human player" option inside `song.yaml`. | Bass player follows the chord track (pitch analysis) |

Verification additions: patch-loaded check (AX track name = requested patch), loop
grid alignment (onset vs bar lines), key consistency (chroma vs song key), genre fit
(measured tempo and swing).

Main risks: ~~Library-pane automation may fight AX~~ (resolved: plain AX works, C2); Apple
~~Loops may not tempo-follow when imported through *File > Import*~~ (resolved: they do, C3); the external
volume must be mounted; all GUI work keeps crash budget zero.

## Phase D: Producer workflow and the "wow" layer (added 2026-12-08)

From a feature survey of the installed Logic 11.2.2 (app bundle: control-surface modules,
frameworks, `Localizable.strings`) and Apple's release notes for 11.0-13.0.1 (support.apple.com
109503, 126835, 149604), read from the point of view of a working producer. Items marked
"extends" absorb or widen an earlier item instead of duplicating it. Every item still ends with
real-Logic proof, and sampling/reference items only use material the user owns or has licensed.

### Foundations

| # | Item | How | Done when |
|---|---|---|---|
| D0 | 🟡 **Control-surface bridge** (done 2026-12-09; banks done 2026-12-10 (session 15: any strip, track 10 −6 dB proved in a bounce); open: the locked-screen test: `surface status/fader/set`, −6 dB proved in a bounce; LOGIC.md §6) | Logic ships `Logic Control.bundle` (Mackie Control), `HUI.bundle` and `TouchOSC.bundle` in `Contents/PlugIns/MIDI Device Plug-ins`; 11.2 added an OSC tab to Controller Assignments. Pose as a Mackie Control over a virtual MIDI port (IAC Driver; `mido` + a real-time backend): Logic then sends track names (LCD text), fader/pan/mute/solo state and plug-in parameters, and accepts the same as commands. One-time setup: add the control surface in Logic. Could replace AX for the whole mixer (1.3-1.5) and may keep working with the screen locked (hypothesis). | Read every track's name and fader level without AX; set track 2 to −6 dB and confirm by stem level; result of the same test with the screen locked recorded |
| D1 | 🟡 Logic upgrade evaluation (11.2.2 → 12.x / 13.x): **12.4 installed by the user 2026-12-08, full suite green 2026-12-09**; 13.x needs macOS 26.1 (user's call) | Per release notes: 12.0 *Allow multiple open projects* (solves 0.7 isolation), **Chord ID**, AI Session Players (Synth Player, 808 Bass, Pump Bass…), Step Sequencer Wander/Shuffle/Random; 12.4 *Merge Custom Key Commands* (0.2); 13.0 Stem Splitter *Drums (Individual Kit Pieces)*, Unified Browser, Assistant (Creator Studio subscription, macOS 27). The user decides; then rerun the full suite and re-probe the AX paths. | Decision recorded; on upgrade, full suite green on the new version |
| D2 | Mastering and delivery targets (extends 1.7 + 4.5) | ITU-R BS.1770 LUFS-I / true peak / LRA in numpy; *Mastering Assistant* (11.0+) applied and its result measured; profiles streaming (−14 LUFS, −1 dBTP), Apple Music (−16), club, podcast | `audio master --profile streaming` measures −14 ±0.5 LUFS, ≤ −1 dBTP on the bounce |
| D3 | ✅ **Session Players + Chord Track** (extends 3.3 / C7): done 2026-12-10 (sessions 12-13): `track session-player`, `track chords-fill`, `project chords`; Bass and Keyboard Players follow a harness-filled Chord Track bar by bar; Drummer per-piece checks pass | Global Chord Track from `--notes` chords or the progression bank; Drummer / Bass / Keyboard Session Player tracks with a style that follow it | A Session Player bass follows a 4-chord progression (pitch analysis per bar) |
| D4 | ✅ **`project explain` and project diff** (done 2026-12-09: tracks, patches, plug-ins with presets, regions, notes, tempo/key from saved ProjectData; routing, chords, markers not decoded yet; LOGIC.md §3 D4) (extends 2.1) | Readback of tracks, sounds, plug-ins, routing, chords, markers, tempo/key; diff two saves or two Project Alternatives ("git for music") | `project explain` matches a hand-checked project; diff lists a changed patch and a moved region |

### Producer tools

| # | Item | How | Done when |
|---|---|---|---|
| D5 | `sample flip FILE` | Stem Splitter (vocals/drums/bass/other; 11.2 adds guitar/piano) → chop on transients (Quick Sampler *Slice*, Sampler "Create Zones split at Transients", Beat Breaker) → pads → new pattern | A flipped loop plays 8 new bars from the slices; every slice audible |
| D6 | ✅ **Sections and transitions** (extends 2.4 / C6): markers + measured hook rise done 2026-12-10 (session 12, all 10 genres); transitions done 2026-12-12: `fx` parts (cymbal swell, riser, filter sweep via CC11/CC74), checked per stem by `audio verify` (Progress log "D6 transitions"); test song Rise Line | Arrangement markers (intro, verse, hook, bridge, drop, outro); automatic transitions: risers, reverse cymbals, drum fills on 8-bar boundaries, filter sweeps (region automation via MIDI CC), cuts before drops | `song build` output has markers per section and a measurable energy rise into each hook |
| D7 | `capture` | Flashback Capture (11.2): keep what was just played without recording | The last N bars played over a virtual MIDI port land as a region |
| D8 | Retained takes and scoped edits (2.8, H5) | Save the chosen score, sounds, source takes and controller events. Preview affected bars and tracks, then render a new version. Defer in-place Logic changes until manual edits, undo and readback are proven. | Change keys in bars 15–16 only. Restore the previous take and prove locked material is identical, including events crossing the edit boundaries. |
| D9 | Instrumental delivery (4.1 / 4.5) | Package the editable Logic session, markers, multitrack MIDI, mix, named aligned stems, resolved spec, take history, actual patches and verification report. Label audio-only parts. | Check common start and length, isolated evidence for every part and contribution to the bounce. Test muted parts and shared returns. Use a null test only for repeatable linear renders. |

### The "wow" layer

| # | Item | How | Done when |
|---|---|---|---|
| D10 | **Reference → original track** | Analyse a user-supplied reference: tempo, key, swing, drum density, section lengths, energy curve, loudness, spectral balance → a one-off genre profile (C5 format) → C6 builds a *new* song with that feel. Copies style measurements only, never melody or audio. | The new song's measured tempo/swing/loudness/section lengths are within tolerance of the reference; no melodic overlap (interval-sequence check) |
| D11 | Mix doctor + scorer | Per-stem analysis: masking (kick/bass, vocal/keys overlap by band), mono compatibility, harshness (2-5 kHz), low-end build-up, loudness, groove; a score used by D8/D13 | Planted problems (bass masking the kick, phase-inverted stem) are found and named |
| D12 | Plain-English mix notes | "Drums hit harder in the chorus", "darker verse" → concrete moves (compression, EQ, automation) through D0/1.5; measured before/after, reverted if the measure got worse | 5 benchmark notes each produce a measurable change in the intended direction |
| D13 | Overnight beat factory | Batch C6 across genres and seeds; verify, score (D11), keep the best; a playlist and report in the morning | 30 renders unattended, zero crashes, top 5 pass `audio verify --strict` |
| D14 | Hum → song | Voice memo → pitch tracking → melody MIDI → harmony from the progression bank → arrangement with Session Players | A sung 8-bar melody becomes a full verified bounce whose lead matches the sung pitches |
| D15 | Listening preferences (E6, H5) | Learn from explicit blind choices and the listener’s words. Keep the genre, sound, bars and exact change with each choice. | Predict a choice on a held-out title before reveal. Record misses and ties. A single win stays specific to that context. |
| D16 | Live co-producer | Listen on a virtual MIDI port while the user plays; answer with bass, counter-melody or call-and-response (Scripter MIDI FX or the harness) | Played 4-bar phrase gets an in-key, on-grid answer within one bar |
| D17 | **Public release** (started 2026-12-10: MIT `LICENSE`, Apache-2.0 notice for the CLI-Anything `repl_skin.py` in `THIRD_PARTY_NOTICES.md`, not-affiliated-with-Apple notice in both READMEs, `setup.py` author/url, the C4 oracle tests skip when their fixtures are absent). Still to do before the repo goes public: (1) take the renders of Apple's factory Step Sequencer patterns out of the public tree: `tests/fixtures/c4_oracle/*.mid` (14) and `dev/c4_oracle/exports*` and `keyA.mid` (keep a private copy; the oracle tests skip without them); (2) clean the history, since those files and the personal commit email are in past commits: publish a fresh squashed repo, or `git filter-repo` the paths plus a mailmap to the GitHub noreply address, then set `user.email` to the noreply address; (3) decide what to do with the agent run prompts and session notes (`AUTONOMOUS_RUN_PROMPT.md`, `NEXT_SESSION_PROMPT.md`, local `/Users/...` and `~/Documents/logic-harness-preserved` paths in ROADMAP/LOGIC.md): trim, generalize or keep private; (4) check the `tests/fixtures/d4` ProjectData saves (harness-made test projects, Apple patch and plug-in names only) are fine to ship; (5) merge the open branches (`d0-banks`, `auto/song-run-fixes`) first; (6) the user switches the repository to public on GitHub **When:** postponed by the user on 2026-12-11 (was: right after 1.5): more features and more testing first; the user picks the time. Still **v0.1.0**, not 1.0. **Release gates:** (a) the clean-up above; (b) a fresh-machine check: `git clone` + `pip install`, unit tier green with no Logic, and a README Quickstart (install, the two macOS permissions, `doctor`, a first `song build`); (c) honest limitations in the README: measured on Logic 12.4 / macOS 15 only, English UI only (0.6), default key commands plus the Chord Track keys (0.2), the Mac must be unlocked, runs take over the mouse; (d) `setup.py` version `1.0.0` → `0.1.0`, a `CHANGELOG.md`, tag `v0.1.0` and a GitHub Release from it; (e) optional: a GitHub Actions job running the unit tier on a macOS runner | Apple content checks run clean on the public tree and its history (`git log --all -- '*c4_oracle*'` empty, no personal email in `git log --format=%ae`); `pip install` from a fresh clone and the unit tier pass with no Logic oracle files; the user has flipped the visibility; the `v0.1.0` GitHub Release is published |
| D18 | 🟡 **Drum variety** (done 2026-12-11; listened 2026-12-12: Night Shift and Slow Burn liked, Two Step Lights generic, Corner Store not heard yet; modern drums continue as E3: `source: drummer\|pattern\|grid` per drums part, 30 Drummer styles recorded once per style/tempo, 17 grids, `song drums`; Progress log "D18"); first asked by the user 2026-12-11 after the Shelf Life song: "the drum beat is very standard"; wants electronic, hip hop, R&B and other kinds of beats) | Today `song build` writes drums from one hand-written 2-bar grid per genre (`song.py` `GROOVES`, 10 genres; only a snare fill varies). Add: (1) a drum `source` per part in `song.yaml`: `drummer` (Session Player Drummer style, D3: 46 styles such as Boom Bap, Trap, Modern Hip Hop, Tech House; fills and section changes by Logic), `pattern` (an Apple Step Sequencer pattern by name, C4, Logic-exact) or `grid` (ours); (2) **Drummer as the default** for genres that have a style; (3) more genres in the grid: UK garage / 2-step, drill, afrobeats, drum & bass, jersey club, dancehall, neo-soul, plus richer existing ones (4-8 bar variations, ghost notes, hat rolls, open hats, sparse verse / busy hook, section fills); (4) a kit list per genre; (5) `song brief` picks source and style from the text ("electronic", "hip hop", "R&B") | One test song per family (electronic, hip hop, R&B, + one new genre), each `audio verify` green; the beats measurably differ (kick positions, hat density per bar, swing, fills at section ends) and a song with the Drummer source changes between verse and hook; the user listens and judges |
| D19 | **Speed** (asked by the user 2026-12-11; the Shelf Life build took 132 s without the bounce: import + save 15 s, 3 sound loads 49 s, 2 faders 17 s, marker readback 7 s, verify 37 s; `fx set` 30-60 s a call). **Rule: no feature or check is lost**: every value is still read back, `verify` stays on by default, and the crash count must not rise | (1) **One Mackie Control connection per command** (`song build`, `mix`, `fx`): every fader, pan, send and plug-in step over one session instead of a reconnect (and the forced pause after each close) per move; each move still read back. (2) **One stem export feeds both `verify` and `stems/`**, and the marker readback uses the same export; `--no-verify` only as an opt-in for drafts (the report then says "not verified"). (3) **Keep the Library pane open** across sound loads in one build; each loaded name still read back. (4) **Poll instead of fixed waits** where a readback exists (wait until Logic shows the expected value), keeping a minimum settle where hazards 1-2 (crashes after fast actions) apply. (5) **`fx` page map cache** per plug-in (name → page, index) so `fx set` jumps to its page; the names on that page are checked before a turn, and a mismatch falls back to walking the pages | A `song build` of Shelf Life's spec (verify on) in ≤ 80 s (from 132 s), faders ≤ 2 s each, `fx set` on a cached plug-in ≤ 15 s; same `report.json` checks, same unit and full-suite results, crash count unchanged. **(1) done 2026-12-11** (PR #11): faders 0.3-0.8 s each, `fx set` takes several pairs per call. **(2)-(5) done 2026-12-12**, targets partly met: Shelf Life spec 143 → 109.5 s (target 80 s not reached: Logic's own render, loads and file panels), cached `fx set` 25.9 → 23.9 s, uncached 37.9 → 34.2 s (target 15 s not reached: port connect, page text, names after Pan and the kept focus check); no check dropped, crash count unchanged (Progress log) |

---

## Phase E: Emotion engine (the centrepiece, added 2026-12-12)

The user, after listening to the D18 songs (2026-12-12): Slow Burn "my favorite so far"
("beautiful keys and chord selection", neo-soul ii7 V7 Imaj7 IVmaj7 on Classic Suitcase Mk IV
with Drummer Neo Soul); Two Step Lights the least ("very generic and didn't evoke any emotion":
plain i VI III VII triads, stock house sounds, grid drums). They asked for this to be the
centrepiece: **songs that evoke all kinds of emotions in listeners.** Every Phase E item is judged
first by what the user feels on a listen; the automatic checks only prove the devices are present.

| # | Item | How | Done when |
|---|---|---|---|
| E1 | ✅ **Harmony and voicing** (code 2026-12-12; blind listen 2026-12-12: heartbroken → "chill, jazz club" (loved), hopeful → "happy", dark → "chill and kind of sad"; all three "too simple, too repetitive"; LISTENING.md) | `core/emotion.py`: 11 emotions (heartbroken, hopeful, nostalgic, euphoric, romantic, dark, tense, triumphant, peaceful, dreamy, angry) with aliases, mode, place in the genre's tempo range, voicing style and 3-4 curated progressions each with a `why`; never the plain i VI III VII loop. `song brief "heartbroken r&b"` takes key, chords, tempo and voicing from it. `theory.voice_lead`: least-motion voice leading, common tones held, smooth top line, close or open, 9th chords drop the 5th, no 2nds under C4, no semitone rubs where avoidable; every chord part uses it. New chords: 9, maj9, m9, 7sus4, madd9 | One test song per 3 emotions (e.g. heartbroken, hopeful, dark), verify green; the user names the feeling each one gives without being told |
| E2 | **Sound character** | Measure every genre sound's brightness, attack and sustain from stems (Mac); tag warm / dark / bright / intimate / huge; each emotion prefers its character (nostalgic: a worn electric piano, not a house organ) | `song brief "nostalgic house"` picks a warm sound; the measured tags match a hand check of 10 sounds |
| E3 | **Modern drums that serve the feeling** (asked 2026-12-12) | Per-role drum tracks from the 3,594 single kit pieces in the catalogue (436 kicks, 628 snares, 309 claps, 569 hats, 298 cymbals): a kick from the genre's family, varied per song (asked 2026-12-12: trap/hip-hop kicks for trap and hip hop, electronic kicks for electronic, live-sounding kicks for rock and, when it fits, R&B; all 436 single kicks sit in Logic's Electronic Drums folder with weak genre tags, so the family comes from the parent kit's genres ("Kick 1 - Trap Heat" → Trap Heat → trap) plus a measured sound check (sub length, click); live kicks come from the acoustic kits, as no acoustic single pieces are installed), snare/clap and hats chosen by seed, open hats closing phrases, pedal hats in the hat pattern (asked 2026-12-12: "808 pedals are good too"; catalogue: 10 pedal pieces, of them Hi-Hat Pedal - Tight Trap and - Platinum), a crash marking a lift; 16th hats with 1/32 and triplet rolls and velocity ramps, clap on 2 and 4 or half-time 3; "hip hop"/"rap" brief the modern sound (boom bap by name), pop and R&B default to it (a named Drummer style still wins); density by emotion (sparse for heartbreak, busy for hype) | One test song each for pop, hip hop and R&B; each drum role isolated and audible; the user hears the modern sound |
| E4 | **Shape across the song** | Sparse verses, parts entering as the song grows, a breakdown that strips back before the last chorus, dynamics by emotion (extends D6) | Measured energy curve follows the plan per emotion |
| E5 | **Melody** | A singable hook over the chords: appoggiaturas that resolve, rising sequences, an unexpected chord at the peak; range and contour by emotion | The hook stays in key and range; the user hums it back after one listen |
| E6 | **Listening log** | `song.yaml` carries the intended emotion; a log of what the user felt per song, so the banks are tuned by real reactions | Every Phase E test song has an entry |

## Phase H: Hip hop and R&B (the main track, added 2026-12-12)

The user (2026-12-12): **"from now on we will focus on hip hop and R&B, and add more genres when we
master those."** The bar is the listener: a hook they want to replay and a feeling they can name
without being told. The research brief is `HIPHOP_RNB.md` (9 production pillars, recipes for hype,
sadness, hope, longing and love, and an audit of this repo whose bug claims were checked true). Phase E (emotion) continues inside Phase H: emotion
is how a hip hop or R&B beat is judged.

**Scope:** `rnb` (neo-soul, slow jam, modern R&B), and hip hop: `trap`, `boom-bap`, and a modern
"hip hop"/"rap" brief (drill later). The other 13 genres are frozen: their tests keep passing, but
no new work goes into them until the user says these two are mastered. **Originality:** the harness
learns the techniques and aesthetics (filtered underwater keys, negative space, 808 bounce, soul-chop
feel, sparse 808 minimalism); it never copies a song's melody, chords-plus-arrangement or
samples.

**What the E1 listen taught:** harmony moves the mood but cannot carry it alone (the heartbroken
song read as a cool jazz drive because of its groove and warm EP); every song was "too simple, too
repetitive" (one 4-chord loop for 3 minutes, one Keys track); the one-shot Apple Loop was hated
(dropped from briefs 2026-12-12).

Every item ends with a hip hop and an R&B test song and the user's blind listen (LISTENING.md);
`verify` only proves the parts are there.

| # | Item | How | Done when |
|---|---|---|---|
| H1 | 🔶 **Quick musical fixes** (offline; code done 2026-12-12, waiting on the blind listen) | `emotion.py`: `hype` its own emotion (trap bounce / stadium: `i–bVI–bVII`, `i–bII–i–bVII`, 135-155 half-time), not an alias of angry; `longing` its own (borrowed `iv6`, deceptive `IVmaj7–V7–iii7–vi7`, Dorian `i9–IV13`), not nostalgic; sadness/love/hope banks take the brief's §3 progressions; slash chords (`I/3`, `V/7`) and `11`, `m11`, `13`, `maj7#11` in `theory`; trap's bank loses `i VI III VII`; rnb's `pre` pulls back (`DEFAULT_PLAY` knows `pre`); boom-bap stops naming the dembow pattern; lifts double chords by register (no `+12` copy of every note). Done as asked except: the emotion plan does not set pocket, drum density or brightness (moved to H3 and H6, where the drums and mix templates live); 1 hip hop or R&B song per emotion, not 2 (3 songs: hype trap, heartbroken rnb, longing boom bap). The hook-energy check missed on 2 of 3 (trap: the 808 rises 0.5 dB into the hook; boom bap: the harvested Drummer kit plays the verse at 0.8 velocity no quieter): verse/hook contrast moves to H3/H4/H5 | Unit tests; a hip hop and an R&B brief per emotion validate; the user hears the 5 emotions apart |
| H2 | 🔶 **Beyond one Keys track: motif, counter-melody, pad** (code done 2026-12-14, waiting on the blind listen: Late Bloom, High Ground) | Chords on their own track (EP or piano, kept below the vocal: top note ≤ ~C5 in verses), a 2-4 bar **motif** (2-4 notes, bell/piano/pluck ostinato, the Metro / Boi-1da way) and a register-separated **counter-melody** that answers in the gaps a vocal leaves (call and response), a pad for width in hooks; the genres' `lead`/`pad`/`pluck` parts stop collapsing into Keys (extends E5) | Each part its own track and stem, isolated and audible; the user hears a hook idea, not a chord loop |
| H3 | 🔶 **Briefs that count** (step 1 of the 2026-12-15 reorder; done 2026-12-15, test song Late Pocket, waiting on Codex's review and the blind listen) | Drum feel words change the notes: `hats: sparse\|busy` (8ths / quarters, or accented 16ths), `backbeat: early\|late` (snares and claps on 2 and 4 moved 20 ms); a Drummer style named in the brief wins over a genre alias, longest name first ("modern hip hop" = the Modern Hip Hop style, "dark trap with boom bap drums" = trap with Boom Bap); the first genre named is the genre; every leftover word that is not filler is named in a `not followed` warning before the build | At a fixed title, "hype trap", "...sparse hats and late claps" and "...busy hats and early claps" give different drums and the same bass and keys (they were identical, Codex 2026-12-15); a test song with the Modern Hip Hop style, every part audible |
| H4 | 🔶 **One rhythm section** (step 1 done 2026-12-15: 808 on the kicks, accented hats, lift crash; step 2: planned hat rolls) (was H3 modern drums + H4 808s; Codex 2026-12-15: kick and 808 were written by two generators that never saw each other, the 808 covered 30.4 of 32 hook beats, all 66 hook hats velocity 121-127) | Kick, snare or clap, hats, open hats and 808 planned together for each bar, then split onto their own tracks: the 808 lets go before each clap and leaves a kick alone now and then (the silence is the bounce); hat accents and velocity ramps, 1/32 and triplet rolls; per-piece pocket (kick tight, clap +5-10 ms, neo-soul/boom-bap snare +10-25 ms); single kit pieces (kick family per genre, snare/clap/rim by seed; closed, pedal ("808 pedals are good too") and open hats); a Drummer performance is one source of candidate phrases, not the plan; glides and octave jumps after a probe of which 808 patches answer pitch bend; crashes kept where asked (verify says "inconclusive" for a cymbal it cannot isolate, the music is not changed for the check) | Drums and 808 isolated: 808 hits end before each clap; hat velocities spread (not one level); the user feels the bounce |
| H5 | 🔶 Blind eight-bar auditions (command done 2026-12-19; first comparison logged: the user kept Answer Late B, `phrasing: answer`, and Half Light A, `voicing: close`; 2 of 3) | `song audition` builds two anonymous, level-matched takes differing in one decision (`phrasing`, `voicing`; groove still to add) and keeps the key in its own file. Retain both and record preference separately from emotion in LISTENING.md. | Log phrasing, voicing and groove comparisons, then predict a pick on a new title before reveal. |
| H5b | 🔶 Parts that hear each other (H2, E4, D6, beat drops implemented; `phrasing: answer` 2026-12-19, picked blind on Answer Late; still off by default) | Reserve space for answers before writing the motif. Plan each section occurrence and report it separately. A returning hook keeps its identity and changes a named detail. | In call and response, both lines play and the reply fits the rest. Intentional layering remains possible. Verify the planned return and ask whether the song still feels repetitive. Treat level changes as diagnostic unless requested. |
| H6 | **Vocal pocket and producer mix templates** | With `mix` and `fx` (MCU, both done): per-role Channel EQ (high-pass non-bass 100-180 Hz, cut 250-450 Hz on keys/pads, a 1-3.5 kHz dip on midrange parts), pan (counter-melody and pad off centre, sub/808/kick centre), a reverb send with its return high-passed ≥ 250 Hz; presets: **underwater** (EP and pads low-passed 400-900 Hz, dark reverb), **808s minimal** (dry 808 rim/clap, long sub, cold pad, sparse piano), **trap bounce**, **soul warmth** (tape saturation, swung MPC feel) | The mix bounce measures the carve (H7); the user hears room for a rapper or singer |
| H7 | **Listening tools** (part of D11) | `analysis`: LUFS-I and true peak (BS.1770), stereo correlation and mono sub < 120 Hz, a 200-500 Hz mud band, a 1-4 kHz vocal-pocket score, kick and 808 fundamental (do they clash or match the key?), section contrast; fed into `audio verify` and the bounce checks | Each measure checked against hand-made test signals and one real song |
| H8 | 🔶 **Producer playbook in SKILL.md** (first version 2026-12-12: 9 pillars, 5 emotion recipes, a post-build polish recipe; every command and flag checked against `--help`) | Keep the CLI and hazard rules; add the 9 pillars, EQ/compression/send recipes and the 5 emotion recipes, so an agent composing by hand (`midi create`, `mix`, `fx`) knows *what* to build | Both SKILL.md copies identical; an agent following it alone makes a beat the user likes |
| H9 | **DAW gaps (probe first, GUI risk)** | Sidechain (kick → 808, music → vocal) via the plug-in's Side Chain menu; Drum Machine Designer pads as their own strips (today `collapse_track_stacks` hides them); replace or bypass a patch's own inserts; track automation (filter sweeps, volume rides, send throws); later D5 sampling for soul chops | Each measured in a mix bounce |

---

## Suggested order

This is the instrumental producer plan from the 2026-12-18 research synthesis. The steps
below extend the existing milestones. Source: the "Instrumental producer blueprint"
(2026-12-18, outside the repository). Its offline probes (key, pad 53, counter starts, open
voicings, hat accents) were run again on 2026-12-19 against `9be91c1` and gave the same
numbers. Only the observations marked as checked have been reproduced offline. New playback claims are **unverified: needs Logic**.

**X1 first.** Batches 1–4 are done. Batch 4 (2026-12-19) pins Drummer takes and protects
octave-cache writes (C17/C18): Recall Lane replays byte-identical MIDI after a cache change.
A chorus the drums carry alone now rises 1.6–1.7 dB (One Twenty 3).
Keep C31/C32 on the separate played-feel branch covered before adopting its timing changes.

### Score correctness

**1. ✅ Start with two independent regressions (H1, H4).** Done 2026-12-19 (PR #38). Write failing tests first. Read the
exported MIDI with `mido` against explicit expected notes, independent of the generator.

| # | First changes | Checked at `9be91c1` | Done when |
|---|---|---|---|
| X2 ✅ | Resolve key and mode once for chords, motif and MIDI signature | Pop, 90 BPM, seed 1, four-bar hook, `I V vi IV`. Both files report C major. At tick 360 (480 ticks/beat), `C` plays 75 (E♭5), `C major` plays 76 (E5). | Both play 76. Explicit minor still plays 75 in the equivalent minor fixture. Show the inferred major default and flag ambiguous legacy specs before changing a saved take. |
| X3 ✅ | Share kit roles across drum generation, kick-only breaks, bass, statistics and verification | Synthetic Modern Hip Hop take, Platinum Cuts, trap at 140 BPM, eight-bar hook, one downbeat kick per bar, `follow: kick`. Both MIDI files contain eight kicks. Pad 36 gives eight bass starts and pad 53 gives zero. Seen in recorded takes too (2026-12-19): the 94 BPM Modern Hip Hop take plays pad 53 ("Kick 2") and the 141 BPM Trap take plays pad 52 ("Snare 3"), which General MIDI calls cymbals. | Both give eight aligned bass starts. Pad 53 mapped to a ride on another kit gives none. Cover side stick 37, unknown pads, kit fallback and a deliberate kick without bass. |

Keep exact chords, permission to borrow and strict scale membership separate. Preserve
slash bass and requested colors. Check written pitches and glide targets. Explain an
impossible combination such as exact B7 with strict E natural minor (D♯) before rendering.

### One score and an eight-bar hook

**2. 🔶 Plan the phrase and audition it (H2, H5, H5b, E2, E6).** Done so far (PR #39): the motif
leaves room for the reply, and `song audition` builds blind pairs. Phrasing and voicing are
compared; groove is not. One shared plan for every part is still to build. Extend `song.yaml` and
`timeline` so every part reads the same chord, bass, foreground, drum and transition
decisions by beat. Retain the original brief and distinguish requirements, exclusions,
suggestions and unsupported directions. Give each part and section occurrence a stable
identity. Preserve title-based seeds and pinned performances.

- **Phrasing.** In the C-major hook above with keys, pad, motif and counter, seeds 1–5
  put 28 of 28 counter starts under a playing motif. In four seeds the entire second bar
  was occupied. Reserve the reply first so suppressing collisions cannot erase it.
  Compare a held lead with an earlier release over the same answer. Start with eight
  bars of R&B at 78 BPM, E minor, warm keys, late side stick, no guitar.
- **Voicing.** Fit exposed melody notes to the active chord. Allow passing notes and
  planned resolutions. Check keys, guitar, pad and sweep together in sounding register.
  Open Cmaj9 in MIDI 55–72 can produce B3–C5. Cm9 and F13 can both lose D. Compare
  redistributing that color with omitting a doubled root when bass supplies it.
- **Groove.** At 155 BPM in half-time trap, compare a pickup kick alone with the same
  pickup doubled by a short 808. Fix the next bass entrance and beat-three clap.

Keep the baseline and try up to three deterministic variations of one choice. Reject
broken requirements or locks. Rank the survivors for the requested feel, motif continuity,
voice motion and unresolved tensions. Explain any unsatisfied request. Present two distinct
valid takes when possible. For a direct full-song request, continue with the best valid
take and retain the alternative. Match listening levels and label substitute preview sounds.

**Done when** unchanged tracks match, the listener wants to replay a hook and H5 records
three blind comparisons. Log the brief, bars, fixed settings, single change, anonymous
order, keep/tie/neither, emotion match, location and listener words. [Copper Wire](LISTENING.md)
shows why liking a take and hearing the requested feeling need separate answers.

### From the hook to an editable song

**3. Develop the winning take (H4, H5b, E3–E5).** Give each occurrence a purpose.
Let the verse hint at the motif and the next hook change its answer, ending or orchestration.
Preserve performed swing, apply programmed pocket once and keep explicit timing requests.
Compare source hat dynamics with the current pulse. At `9be91c1`, `accent_hats` turns
115, 40, 88, 55, 120, 32, 95, 48 into four repetitions of 88, 70 before jitter.

**Done when** `drum_stats` reports every occurrence and distinguishes soft hats from snare
ghosts. Plan bass releases from backbeats surviving fills and breaks. Test rolls, chokes,
flams, bends, protected silence and the returning downbeat after timing changes. Count
requested stops from an active groove. Keep free bass independent where specified.

**4. Revise and replay (D8, D15, D19).** “Keep the beat and melody. Make bars 15–16
ache more.” Show affected parts, propose a keys change in context and flag any conflict
with a locked bass. Keep each version recoverable. Measure cold and repeat preview times
separately. Try a two-second repeat preview as an experiment.

**Done when** locked tracks match byte for byte, locked spans match in absolute events
and controller state, and adding a part leaves existing performances unchanged. Check
sustains, pedal, bends and automation on both sides of the edit. Restore the original take.

**5. Prove playback and deliver (E2, H7, H6, D9).** Start patch checks with the first
auditions. Record written MIDI, intended register, actual patch and observed pitch separately.
Check fallback octave, bend range and kit map. Report coverage and uncertainty. Test
detuned, transposed, slow-attack and muted controls, plus a loop that fits the scale but
clashes with the chord. Keep calibrated checks until new measurements justify a change.

**Done when** loudness, true peak, mono bass, stereo correlation and kick–808 masking are
measured before and after mixing. Read back mixer moves. Verify isolated stems and mix
contribution separately. Keep missing-part failures. Move the current 1 dB rise check out
of build failure unless the brief requires it. Deliver the D9 package with incomplete
or skipped checks visible.

### Evaluation and later work

Freeze a baseline before tuning. Compare on **12 held-out briefs**, four each in hip hop/trap,
R&B and pop. Pop checks generalization while new genre work stays paused. Include exact
chords, borrowing, exclusions, drum feel and locked edits. For each version report delivery,
all requirements met and complete verification separately out of 12, including failures.
Report preserved edits out of attempts, preview times, blind wins, losses, ties, neither
and emotion matches. Compare the selected take with the original to test whether ranking helps.

Keep H8 current as commands land. Revisit H9, more Session Players, Scripter, reference
analysis, live input and learned MIDI proposals against this baseline. D0 locked-screen
proof remains open. D17 publication is a separate user decision.

## Open questions and risks

- **AX setters on Logic's custom views** (volume, pan, track name) were ignored in v1. Mixing may
  need CoreGraphics drags, which move the user's pointer and need the window on screen.
  Mitigation: prefer menu/inspector paths and accept slower, visible automation.
- **Library browser automation (1.1)** may hit the same AX limits as track headers. Needs a probe
  before committing; fallback is loading `.patch` / channel-strip settings files via *Open*.
- **Logic updates** can rename menus or change AX trees. Mitigation: string lookup from
  Localizable.strings (0.6), plus a nightly smoke test on the installed Logic version.
- **Crash risk** grows with GUI depth. Mitigation: crash watchdog (0.8) and crash budget zero.
- **No headless mode.** Every GUI feature needs a logged-in session with Logic on screen; CI needs
  a dedicated Mac (self-hosted runner) with TCC permissions pre-granted.

---

## Progress log

### 2026-12-09: session 7, autonomous run (Logic 12 regression run)

**End-of-run report** (run 00:45-04:35):
- **Finished:** Logic 12 regression run (12.4: 397 → 444 tests green), test tiers (smoke 7 tests in
  ~2 min), C4 (done-when met on 12.4), D0 Mackie Control bridge 🟡 (all but the locked-screen check),
  C5 genre profiles, 2.1 project readback. **Started/partial:** 2.2 placement 🟡, 0.7 (markers +
  one shared project). **Parked:** C4 Logic oracle (pattern region; second pass done, no new route),
  deleting the emptied import track (Delete Track ignored over AX and ⌘⌫).
- **Tests:** unit tier **408 passed** (2.9 s); final full real-Logic run **444 passed in 15 min 46 s**
  (408 unit + 36 E2E/library); smoke 7/7 in 2 min 7 s.
- **Logic crashes: 2** (03:44:05 and 03:45:40, SIGSEGV in an AX-pressed menu action while
  developing 2.2: *Edit > Paste* over an existing region raised a modal inside the action). I did not
  check DiagnosticReports right after those runs and only found them after the final full run, so GUI
  work went on for about 50 minutes after the first crash (two full runs and the 2.1/2.2/flake fixes).
  GUI work stopped as soon as they were found. Stack and mitigation: LOGIC.md hazard 14.
- **Decisions waiting for you:** sound library repair; C4 oracle route; library drive speed (below).
- **Your files:** the "Untitled" open at the start was copied (with its unsaved track) to
  `~/Documents/logic-harness-preserved/Untitled-open-at-run-start-2026-12-09.logicx`; `~/Music/Logic`
  matches the start (Untitled.logicx restored from a copy after Logic removed it on close).
  `com.apple.logic.pro.cs` was backed up before Logic installed the Mackie Control
  (`~/Documents/logic-harness-preserved/com.apple.logic.pro.cs.before-D0-2026-12-09`; the surface stays
  installed; remove it in *Logic Pro > Control Surfaces > Setup…* or restore the file if unwanted).
- **Changed files** (nothing committed): modified `LOGIC.md`, `NEXT_SESSION_PROMPT.md`, `ROADMAP.md`,
  `setup.py`, `skills/cli-anything-logic-pro/SKILL.md`, `cli_anything/logic_pro/{README.md,
  logic_pro_cli.py, skills/SKILL.md}`, `core/{analysis,audio,catalog,library,loops,midi,project}.py`,
  `utils/macos_bridge.py`, `tests/{TEST.md,conftest.py,test_analysis,test_catalog,test_core,
  test_full_e2e,test_library,test_loops}.py`; new `pytest.ini`, `core/{genres,mcu}.py`,
  `utils/coremidi.py`, `genres/*.yaml` (10), `tests/{test_genres,test_mcu}.py` (plus the earlier
  untracked `AUTONOMOUS_RUN_PROMPT.md`, `core/{patterns,theory}.py`, `tests/test_patterns.py`).

**Report** (run started ~00:45, scheduled task "logic-harness-autonomous-run"): milestones finished:
**D0** control-surface bridge (all but the locked-screen check, 🟡), **C5** genre profiles, **C4**
(its done-when met on 12.4), **2.1** project readback, **2.2** placement; and
**Logic 12 regression run** (full suite **397 passed in 11 min 21 s** on 12.4: 368 unit + 29 E2E)
and **test tiers** (smoke tier 7 tests in 2 min 8 s); C4's `TestPatternE2E` now passes on 12.4. No Logic crash
(DiagnosticReports unchanged). `~/Music/Logic` matches the start snapshot. One decision waits for
the user (sound library repair, below). Nothing committed. Changed files: see "Files" at the end of
this entry.

**Found at start:** Logic was open with a modified, never-named "Untitled" (`~/Music/Logic/
Untitled.logicx`, created 00:25 by 12.4, one unsaved track). It blocked every test (the harness
refuses to open a project over unsaved work) and is the most likely cause of the earlier
`test_new_project_tempo_and_meter` failure, which passes alone, warm and cold. Its unsaved state was
saved as a copy to `~/Documents/logic-harness-preserved/Untitled-open-at-run-start-2026-12-09.logicx`
before closing it; closing without saving made the folder in `~/Music/Logic` disappear, so it was
restored byte-for-byte from a copy taken first.

**What broke on 12.4 and the fixes** (details: `LOGIC.md` hazard 13 and §5):
1. **Logic blocks for 3-6 minutes** when a patch's samples are missing from 12's
   `Logic Pro Library.bundle`: it walks the whole library on its main thread (measured with
   `sample`), answers no AppleEvents and shows Accessibility no menu bar. Trigger: Logic's default
   patch for a channel-2 MIDI track, "Epic Cloud Formation" (10 of 22 samples missing). Fixes:
   every melodic track `midi create` writes (and every MIDI loop) carries a program change;
   `LogicBusyError` instead of a false "Accessibility denied"; `midi import` waits up to 10 min.
2. **File > Import > Audio File…**: the AX press opens nothing on 12.4; the default key command
   ⇧⌘I does. `audio import` falls back to it (this also made `audio import` add a stray audio
   track, which failed the track-count test).
3. **Library pane lists the bundle's patches, not the app's.** The C1 catalogue now reads
   `Logic Pro Library.bundle/Patches`, the V11 loop index, both drum-folder layouts, and checks
   completeness against the bundle ((folder, stem) then stem; `.exs` moved to `Plug-In Settings`).
   12.4 counts: 233 kits, 2,138 patches, 3,594 kit pieces, 24,382 loops; 117 patches incomplete.
   "Throaty Clavinet" and 2,811 other app-only patch names are unreachable.
4. Session Player map still names 11.x paths: resolved by patch name (Boom Bap → Dusty Fingers).
5. Catalogue build ~150 s (the library is on a USB ExFAT drive, ~10-20 ms per small file): the
   E2E suite shares one catalogue (`CLI_ANYTHING_LOGIC_PRO_CATALOG`).
6. `audio verify`: Logic 12.4's "Pulse Bass" sounds an octave below the written notes; the notes
   check now passes such a patch and reports `octave_shift: -1` (a fifth-off patch still fails).
7. `--as-midi` loops pick a plain patch (not `…/Processed`, no effect words): "Smooth Echo Clav"
   smeared attacks by 339 ms; "Seventies Clav" is on the grid (−2 ms, 76 %).
8. `sounds load` waits up to 30 s for the Tracks window (once per fresh project, AX listed none).

**D0 control-surface bridge (🟡, all but the locked-screen check):** the harness creates a
virtual CoreMIDI port with stdlib `ctypes` (`utils/coremidi.py`) and answers Logic's Mackie scan as an
MCU; Logic 12.4 installs the "Mackie Control" by itself (prefs backed up first to
`~/Documents/logic-harness-preserved/com.apple.logic.pro.cs.before-D0-2026-12-09`). New CLI group
`surface`: `status` (LCD names, Logic's own dB readout per strip, mute/solo/rec LEDs), `fader STRIP DB`
(bisection on Logic's readout), `set STRIP mute|solo|rec on|off`. Measured: connect ~2 s; 0 dB = 12443;
max +6 dB = 14845; names abbreviated (`StdGrn`); a port re-created < ~0.3 s after the last closed is
ignored by Logic (fixed: 2 s gap + one retry). **Done criterion:** names and levels read without AX;
track 2 set to −6 dB (read back −6.0); with track 1 muted over the surface the mix bounce fell from
−22.41 to −28.40 dBFS RMS (−5.99 dB). Stems are pre-fader, so the proof uses the mix. Open: the
locked-screen test (the run cannot lock the Mac), banks beyond 8 strips, full track names.
Unit tests: `test_mcu.py` (17, fake Logic behind a fake port). E2E `TestSurfaceE2E` (`gui`, `d0`,
`slow`; 78 s) passed.

**C4 ✅:** its done-when (dembow round-trips through Logic, swing measurable) was met by
`TestPatternE2E` in the 12.4 full run; the oracle for the provisional rules stays a follow-up.

**C5 genre profiles ✅:** `genres list`, `genres show NAME` (`core/genres.py`, `genres/*.yaml`: boom-bap,
trap, lo-fi, house, techno, rnb, pop, rock, reggaeton, cinematic). Each candidate kit/patch is looked
up in the catalogue and kept only if it exists, is complete and is an instrument patch; loop queries
return totals and example files; Session Player defaults, loop tempo/key statistics (same genre rule
as `sounds search`), progressions, arrangement and mix come with it. All 10 resolve on 12.4 (`ok`);
unavailable candidates are reported with the reason ("Studio", "String Ensemble"). Trap lists 6 kits
(Trap Heat, 808 Flex, …), 5 808 basses, loops 171 / 1,311 / 14. Proof in Logic: Trap Heat + 808 Bass
loaded with `sounds load` pass `audio verify --strict` (kick, snare, hat, notes). Also: catalogue
version 3 (rebuild with bundle-aware completeness), PyYAML added to `install_requires` (already
installed). Tests: `test_genres.py` 13 unit; `TestGenresReal` (2, `library`, `c5`), `TestGenreSoundsE2E`
(1, `gui`, `c5`, 43 s). Unit tier 398 passed; smoke 7/7 in 2 min 7 s.

**2.1 project readback ✅:** `project regions` lists every region per track (kind, Logic's text,
quarter-note start/end/length). Finding: positions follow the meter, Logic's Length text is in 4/4
units, so lengths come from the positions. The FCPXML/AAF export routes open nothing on 12.4 (AX press
ignored, like Import > Audio File…). E2E `TestRegionsE2E` (`readback`) passed in 4/4 and 6/8: MIDI
regions 0-8 / 0-6 quarters, a 1 s sine at 120 BPM placed at bar 3 / bar 2 reads 8.0 / 3.0 + 2.0
quarters. 4 new unit tests (402 total). Open: regions scrolled out of view.

**2.2 placement 🟡 (crashes, see report):** `midi import FILE --at BAR [--track T]` (`midi.place_midi`): import at the
playhead, then *Edit > Cut* / select track / *Edit > Paste*, all confirmed by readback. Found: a
paste over an existing region makes Logic split it and raise the modal "Notes Crossing Split Point"
(blocked the next test's import with −1712 until cancelled); overlapping placements are now refused
before cutting. *Delete Track* is ignored over AX and with ⌘⌫, so the emptied import track stays
(warning). E2E `TestPlacementE2E` (`placement`, `slow`, 79 s) passed: region on track 2 at bar 3
(beat 8, 4 beats long) and Logic's MIDI export has G4/A4 at beats 8 and 10. 4 new unit tests
(406 total).

**Test tiers (started):** `pytest.ini` registers markers `gui`, `library`, `smoke`, `slow`, `core`,
`verify`, `bounce`, `c1`-`c4` (`--strict-markers`); every E2E test is tagged (checked by a unit test);
the smoke tier (7 tests) fails the run if it takes over 300 s (`conftest.py`). `TestLogicGUIE2E`
builds one project for its 8 tests (ROADMAP 0.7, cheap part). Smoke tier measured: 7 passed in
2 min 8 s.

**Measured:** unit suite 368 passed in ~2.6 s. Full run 1 (as found): 241 passed, 7 failed, 5
errors; run 2: 382 passed, 5 failed; run 3: **397 passed** (11 min 21 s). Smoke 7/7 in 2 min 8 s.
`TestPatternE2E`: Logic's export has the same notes; swing 55.83 % MIDI → 56.24 % audio.

**C4 Logic oracle: parked** (needs a pattern region in Logic; ~20 min, 2 routes):
(1) *Window > Open Step Sequencer* (menu-item press) on a track with a MIDI region opens the editor
with an empty default grid (C3…C2, 16 steps, "C - Major (Ionian)") but creates no region; its views
expose no AX controls (`entire contents` empty). (2) A real click on step 1 lit the step, but the
Tracks area still lists only the MIDI region (raw AX text checked): the editor edits no region.
Remaining routes all open a menu over AX (Tracks-area context menu *Create Pattern Region*, the Step
Sequencer's local *Edit/Functions* menus), the class that crashed Logic (hazard 1), or need a key
command (none known in the default set; `Default.logikcs` is binary). Best next hypothesis: assign
a key command to *Create Pattern Region* (12.4 can merge custom key commands) or probe one local
menu once with the crash watchdog; both are the user's call ("Decisions for the user").

**Session 8 (2026-12-09, 14:21-14:33): 2.2 soak.** `-m placement` run 10 times in a row against
real Logic 12.4: **10/10 passed** (61-65 s each), no new `Logic Pro*` report in DiagnosticReports
(checked after every run; still the two from 03:44/03:45), Logic up throughout. **2.2 ✅.**
`~/Music/Logic` unchanged apart from the file-less `Untitled 1.logicx` stub of the unsaved, unmodified
new project Logic had open at the start (removed by the hazard 9 cleanup when the first run closed it;
no files in it). Committed work before the soak: `0d2b143`.

**Session 9 (2026-12-09): D4.** The `ProjectData` format was decoded from controlled saves, each
differing by one change (LOGIC.md §3 "Explain and diff a saved project"). New: `core/projectdata.py`,
`project explain [PATH] [--notes]` and `project diff A [B]`. With no path, the open document is read
through a temporary `save document N in` copy; it stays unsaved. 23 unit tests on 4 real-save fixtures
plus synthetic data; E2E `-m d4` 1 passed (117 s); unit + library 443 passed; smoke 7 passed. No new
crash report (still 2). **D4 ✅.** Not decoded: sends/buses, chord track, markers, tempo changes,
fader/pan (`surface status` covers the last live).

**Session 10 (2026-12-09, evening): C6 brief → track, in progress (not committed).** New
`core/song.py` + `song brief TEXT [--out yaml] [--length full|short] [--seed] [--title]`,
`song render SPEC OUT.mid`, `song build SPEC|"BRIEF" --out DIR [--length] [--seed] [--no-mix]
[--no-loops] [--no-bounce] [--no-verify] [--close]` (exit 4 if not ok; `DIR/report.json` always
written). Boom-bap built end to end and verified (bass, keys, kick/snare/hat/swing, loop on grid and
in key; 66.7 s bounce). Fixes in shared GUI code found on the way (LOGIC.md "Brief to track"):
DMD kit Track Stack closed after `sounds load`/new audio tracks/`audio verify`
(`bridge.collapse_track_stacks`); bounce range sliders step one bar per AX set
(`_set_range_slider`); off-bar range readback "14 4 4 70 ."; bounce dialog that reads as an alert
while laying out; a late bounce dialog is cancelled, never left open (hazard 15); Go to Folder close
wait 45 s; `launch` clears macOS's crash notice and the project chooser; 12.4 plays imported loops at
their **own tempo** (song picks loops at the song tempo, `sounds place` warns); loops checked for key
from audio; tracks map to Mackie strips by visible order (Logic numbers count closed stack members:
the track after a kit on 3 is 28); bass patches that sound two octaves down are written up an octave
(`song.SOUNDING_SHIFT`, 42-patch probe); `audio verify` names ±2-octave patches.
**First C6 E2E run: 0/10** (before most of those fixes): stack fader skip → 0 dBFS mix; range end
25 ≠ 26; late pop bounce dialog left open, which blocked rock/rnb/cinematic and ended in
**crash 3** (hazard 15, 17:19:12); 808/slap/FM basses two octaves down; lo-fi loop key tag wrong;
reggaeton Dembow load timed out (30 s osascript) then cascaded. All but the Dembow timeout are
fixed in code; none re-run yet. Unit tier: 482 passed. Crash reports: 3.

**Session 10, later (2026-12-09, 18:08-19:40): C6 E2E green, 10/10 over two runs.** Run 2 (all 10,
38 min): **3/10** (reggaeton, pop, rnb). Four causes, each reproduced offline with a failing test
first, then fixed (LOGIC.md "Brief to track"):
- **Loop grid check (lo-fi, rock, cinematic):** the stems were sample-identical to the loop files
  (cross-correlation lag +0.1 ms, same RMS), yet onset detection found other attacks (not
  shift-invariant). A loop at the project tempo is now matched by normalized cross-correlation
  (`analysis.xcorr_offset`, `LOOP_MATCH_MIN` 0.8; 0.91-0.99 on all 10 stems, ≤ 0.21 stretched 2 %).
- **Techno's "Deep Techno FM Bass":** plays the written notes two octaves down, but only 0.787 of its
  energy sits on the 8 shifted harmonics (bright FM). `OCTAVE_MATCH_MIN` 0.8 → 0.7 (true shifts
  0.93-1.00, wrong octaves ≤ 0.46).
- **Boom-bap stall + slow `place loop`:** `click_track_header` clicked the kit stack's disclosure
  triangle, which opened the stack (24 pad lanes) and did not select the track; every AX walk then
  took ~23 s. It now clicks the track-number column (x+12). Profile of one placement: **115 s →
  24 s**. `track add` used the same click.
- **Trap, house:** test bug: the bounce length (exactly the song) was compared rounded to 3
  decimals; now compared in frames.
Run 3 (`-m c6 --lf`, the 7 failed, 21 min): **7/7 passed**. Per-genre build 144-205 s (was
164-342 s); `place loop` mean 79 s → 36 s (35 % → 20 % of the run). Smoke: 7 passed in 2 min 12 s.
Faster runs (user request): `-m c6_quick` (boom-bap, trap, reggaeton, ~10 min), `-m c6 --lf` after a
fix, and a "C6 step times" table at the end of every C6 run (`tests/timings.py`). The real-library
loop tests use the cached catalogue (was a ~150 s rebuild per test). Unit tier: **488 passed**;
unit + library: 509. No new crash report (still **3**). C4 oracle route (b) chosen by the user.
⌃⌥⇧⌘P assigned to *Create Pattern Region/Cell* (by Claude, computer use, user's request).
**Full suite** (41 min): 522 passed, 22 failed, all because the key-command session (keys sent with
no document open) left *File > Bounce/Export* stuck "disabled" over AX: reproduced, cleared by a
Logic relaunch (LOGIC.md hazard 16). `--lf` after the relaunch (40 min): 21 passed; the last one
(`TestLoopsE2E` audio loop) read the old `onsets_found` field: now asserts the audio match
(1.0 at 0 ms), passed. **544/544 green; C6 ✅.** Crash reports: still 3.

**Session 11 (2026-12-09, 20:30-22:40): C4 Logic oracle, measuring done; port not started.**
Nothing in `cli_anything/` changed yet. The renderer with every measured rule is
`dev/c4_oracle/pv2.py` (a copy of `core/patterns.py`; `dev/c4_oracle/port.diff` is the exact
diff to port). Tools and the 41 Logic exports are in `dev/c4_oracle/` (untracked; not committed).
- **Route (no Convert needed):** ⌃⌥⇧⌘P on an empty track at bar 1 makes a 4-bar pattern region
  and shows the Step Sequencer. The Pattern Browser is all AX: *Show/Hide Pattern Browser*
  checkbox, set the "Search Patterns" field + AXConfirm, then select the result row (set
  `selected` false, wait 0.3 s, then true: setting true on an already-selected index is a no-op).
  `midi export --scope all` writes the pattern region's notes directly (PPQ 480), so *Convert to
  MIDI Region* is not needed. Script: `dev/c4_oracle/oracle_loop.py NAME...`.
- **Result: 41 patterns exported** (C-major project). `diff3.py` (note-on/off events as
  multisets, 1 tick at 480): **34/41 exact**; the other 7 contain random-order rows, checked by
  `diff4.py`: deterministic rows exact, every random-row note one the row can produce (0
  impossible). Probability steps are left out of all diffs (Logic rolls them with its own
  generator per loop pass; seeded steps give byte-identical exports, unseeded also drop).
- **Rules measured** (each still needs a failing unit test, then the port):
  1. Velocity 100 / gate 1.0 defaults: confirmed.
  2. Gate and offset are quantised **up** to 1/64 of the step (`q64`).
  3. Swing: fixed grid from `SwingTiming` (0 → 1/8, else 1/16), delay `2·grid·(pct−50)/100`,
     applied to a step's **first hit only**, and only if its final position (after offset) is an
     odd grid line. Exact at 52-73 %, so `SWING_TOL` can tighten to export resolution.
  4. Scale snap ties resolve **up**.
  5. Ties join step i → i+1 **by index** (any play direction); joined steps never retrigger;
     a disabled tied head silences the steps it joins; length = tied span × head gate; repeats
     subdivide the whole tied span; a tie run that crosses the region end holds to the end
     (render one cycle past the end, then clip); in reverse play the run sounds from the first
     visited member.
  6. Notes are cut at the next note of the **same pitch in the same row** (rows overlap freely).
  7. NextStepMode: 0 forward, 1 reverse, 2 ping-pong **with both end steps repeated**, 3 random
     (picks with replacement: one full 16-step cycle hit 15 of 16 distinct steps). Factory content
     uses only 0-3. A row without the key falls back to the sequence-level key.
  8. Key: `ScaleMode` (1 major, 2 minor, 3 neither) decides the stored mode, not the name. A
     pattern with **no stored scale snaps every note to the project key's scale**. A stored
     major/minor scale moves by the **raw root difference** plus a degree map (A minor → C major
     = −9; one data point, see next).
  Known noise: repeat hits on a 2/3-beat subdivision land 1 tick (at 480) late in 2 places
  (Majestic Movement): Logic's float rounding; within export tolerance.
- **Unfinished probe:** project-key direction. Raw difference (+9) vs nearest/always-down (−3)
  for a C-major pattern needs a non-C project. An A-major project (`midi create keyA.mid --notes
  "r:32 A3:1" --key "A major"` + `midi import --new-project`, track 2 + ⌃⌥⇧⌘P) was built and then
  closed unsaved at the user's stop request; nothing was exported from it.
No crash (count still **3**). Logic left with no document open.

### 2026-12-10: 1.3 channel strips (branch `auto/1.3-channel-strip`)

- Full real-Logic suite on `main` after PRs #5-#7: **630 passed** (59 min 13 s), no crash (count 3).
- `mix set TRACK [--volume DB] [--pan -64..63] [--mute/--unmute] [--solo/--unsolo]` and `mix status`
  (`core/mix.py`): Logic track numbers mapped to mixer strips (one AX read of the track list),
  everything else over the Mackie Control with Logic's own readback; exit 4 if a value does not
  read back. `surface pan STRIP VALUE`; `surface status` now reports `pan`. `song build` shares the
  track→strip map.
- Pan measured (LOGIC.md §6 "Pan"): row-2 text `0`/`-20`/`+37`, one tick per unit, mode digits `PN`.
- Tests: `test_mix.py` (9) and `TestPan` in `test_mcu.py` (FakeLogic gained V-Pots, solo, the
  assignment digits); unit tier **598 passed**. Real Logic `-m mix` 1/1 (1 min 45 s): right channel
  −240 dBFS with track 2 hard left, left −5.98 dB for −6 dB. No crash (count 3).
- Next: 1.4 sends and buses.

### 2026-12-10: 1.4 sends and buses (branch `auto/1.4-sends`)

- Measured in Logic first (LOGIC.md §6 "Sends", "Plug-ins"): the Mackie Control can do all of it.
  Send (0x29) / Plug-in (0x2B) multichannel views `S1`..`S8` / `P1`..`P8`; held Send + V-Pot push
  picks Dest or Level; a Dest turn browses `--`, Output 1-2, Bus N and a push commits it; **Logic
  creates the Aux strip itself** (no plug-in); the send knob is 0..128 ticks on 6 + 40·log10(k/128) dB;
  a turn on an empty insert browses all 141 plug-ins and a push inserts one with no window. No AX, no
  menus, no mixer window.
- Built (failing unit tests first): `mix send TRACK [--bus N] [--level DB|-inf] [--slot 1-8] [--remove]`
  with readback, `created_strips` and `aux_strips`; `mix insert TRACK|"Aux N" PLUGIN [--slot]`
  (empty slots only); `sends`, `inserts` and `kind` in `mix status`; `McuBridge.ensure_mode`,
  `send_param`, `set_send_dest`, `set_send_level`, `read_sends`, `insert_plugin`, `read_inserts`,
  `wait_names`; `scan` now starts in pan mode. FakeLogic models every measured behaviour.
- Real-Logic bugs found while building, each modelled in the fake first: the ~2.1 s
  "… parameter: -" text over row 1 after a mode change (strip names "Pan/S", "urround"), send levels
  without their unit (`-78.4`), and the plug-in's parameter page after an insert while the digits still read `P1`.
- Proof: `TestSendsE2E` (`-m sends`, 2 min 18 s, passed twice with the same numbers): Studio Grand
  bounced dry and with `mix send 1 --bus 1 --level 0` + `mix insert "Aux 1" ChromaVerb`; after note-off
  (+0.25 to +1.25 s) the send adds **+16.0 dB** against +5.9 dB during the notes.
- **Test song "Bus Ride"** (`~/Music/Logic/Bus-Ride/`: `bus-ride.logicx`, `Bus Ride.wav` + `.mp3`,
  `stems/` from the build, `stems-mixed/`, `verify-stems/`, `report.json` with 29 commands, results,
  features and bugs). Neo-soul, 76 BPM, Eb major, 24 bars; drums (Soul Fire kit), bass, keys (Classic
  Suitcase). Sends: keys → Bus 1 (the patch's own reverb Aux `LR/Lar`) −8 dB and → Bus 12 (Aux 5,
  Stereo Delay) −14 dB; drums → Bus 13 (Aux 6: ChromaVerb, Channel EQ, High Pass Filter) −16 dB, bass
  → Bus 13 −22 dB; a fourth bass send added and removed; pans, volumes, solo round trip; refusals
  (occupied slot, unknown plug-in, the kit's Bus 2) checked; `audio verify` passed. Bugs found, all
  fixed with a failing unit test first and the step re-run in Logic:
  1. `song brief` ignored spelled-out accidentals ("E flat major", "F sharp minor" became the genre's
     E minor). Re-run: Eb major.
  2. **A Drum Machine Designer kit owns buses behind Auxes that are not strips**: a send to Bus 2/3/4
     read back as set, created nothing and fed the kit's sub-mix; a patch's own Aux (`LR/Lar`) was not
     recognisable. Now `mix send` puts such a send back and fails, `mix status` marks `kind`,
     `mix send` lists `aux_strips`, `--remove` exists. Re-run: Bus 2 refused, Bus 12 created Aux 5.
  3. On strips in view slots 6-8 Logic moves a long browsed plug-in name left ("ow Pass Filter"), so it
     never matched. Re-run: High Pass Filter on Aux 6 (`HiPass`).
  Not proved: that each bus is audible in the song's bounce (only the E2E proves a bus by measurement).
- **Blocker found at the end (LOGIC.md hazard 19):** Logic installed a second "Mackie Control" on the
  harness's port during a later `-m "sends or mix or d0"` run (mix and d0 passed, sends failed); since then
  Logic ignores V-Pots, faders and mute from the surface, also after a relaunch. The harness did not
  change Logic's surface setup. **Decision for the user:** delete "Mackie Control #2" in *Logic Pro >
  Control Surfaces > Setup…*, relaunch Logic, then re-run `-m sends` and the full suite.
- Tests: unit tier **631 passed**; smoke **7 passed** (2 min 30 s); `-m sends` passed twice before the
  duplicate surface appeared. The full suite was not run (blocked). No crash (count 3).
- Next: remove the duplicate surface, re-run `-m sends`, the full suite; 1.5 plug-ins can reuse
  `insert_plugin` (parameter pages are reachable the same way).

### 2026-12-14: full suite after H1, stem fix, and H2 motif / counter-melody / pad

- **Full suite on `main` a2aeb13** (the first since PR #16): **983 passed, 4 failed, 7 skipped**
  in 46 min 29 s; no new crash report (still 3); `~/Music/Logic` unchanged.
  - 2 Session Player tests: stems read as 32-bit float. Logic 12.4 writes a float stem first and
    converts it in place after a pause longer than the settle window. Fixed (wait until PCM,
    float reader; LOGIC.md "Verification"); both pass on re-run.
  - c6_quick trap: a verify AppleScript timed out while Logic was still converting stems. Gone on
    re-run, same fix.
  - c6_quick trap and boom-bap: hook rise +0.86 / +0.93 dB (minimum 1.0), as H1 predicted (the
    808 and drums carry those mixes and play the verse as loud as the hook). **Open: H3/H4/H5**
    (thinner verse drums, 808 dropouts). `main` has this failure since PR #21.
- **H2** (`song.py`, `genres.py`, trap/drill/rnb/boom-bap profiles): profiles with `layers:` get
  three parts besides Keys, each its own track and stem.
  - **Motif**: a 2-bar bell/mallet ostinato of tonic-triad degrees, about C5-E6, the same cell over
    every chord, seeded rhythm and shape. It plays in the intro, hooks and outro, and every other
    2 bars of a verse.
  - **Counter**: a 2-4 note answer on beats 3-4 of every second bar, D4-G5, stepping to the next
    chord's tone, falling then rising.
  - **Pad**: open whole-bar chords D3-D5 in lifts and bridges only.
  - With layers, Keys stay at or under C5 outside lifts (a 5-note chord falls back to F5) and
    drop the lift's octave double. Sounds come from new `motif`/`counter` profile parts (Music
    Box, Gentle Sine Bells, Vibraphone, Marimba; Flute Solo, Mellotron Flute), falling back to
    `pluck`/`lead`/`strings`. Mix: motif -9, counter -10, pad -12 dB.
- **Verify**: a chord held 1 s or more is also judged at +0.5 s (slow-attack pads). Cinematic
  Suspense sounds an octave down (`SOUNDING_SHIFT`).
- **Test songs** (`~/Music/Logic/`, MP3s sent blind):
  - Late Bloom (longing rnb, Bb major, `Iadd9 I/3 IVmaj7 V7sus4`, 77 BPM): every part verified
    (Marimba motif, Smooth and Gentle counter, Classic Pad). Hook rises +3.9, +2.4, +6.9 dB.
  - High Ground (hype trap, C minor, `i bII i VII`, 155 BPM): every part verified (Music Box,
    Bleepy Lead, Classic Analog Pad). Hooks after verses rise +0.8 / +0.76 dB: the same H3/H4
    gap. Two earlier builds failed the pad: Dark Abyss and Cinematic Suspense, the slow-attack
    finding.
- **Unit tier: 935 passed; library tier: 27 passed.** Code on branch `auto/h2-parts` (worktree
  `~/logic-harness-h2`), uncommitted. Next: the user's listen, then H3 modern drums,
  which also owns the trap hook rise.


### 2026-12-15: H4 one rhythm section, step 1

- Hip hop and R&B profiles get `rhythm_section` (trap, boom-bap: `kick`, the bass is an 808 on
  the kicks; rnb: `free`, its bass keeps its line). The 808 is planned from the drums as they
  play: a root on each kick, held to the next kick (2 beats at most), let go a 16th before the
  next backbeat; a kick too close to one stands alone. Backbeats are read from the source (the
  Trap Drummer's snare is on 3, so H3's late/early claps did nothing on it). Hats: quarters at the
  bar's level, 8ths at 0.8, 16ths and rolls under the 8th before. Lifts open with a crash;
  Drummer crashes on kicks are kept (verify: inconclusive).
- Found in Logic: the 808 patches ring ~300 ms past note-off (808 only 3.5 dB down at the clap).
  CC11 fades each 808 note out over its last 32nd: silent 10 ms after note-off on all five trap
  808 patches; a hard step clicked. Details in LOGIC.md.
- Test song Let Go (hype trap, 155, C minor): verify green (cymbal inconclusive), 808 silent at
  all 70 claps, 808 covers 0.43 of the hook (High Ground 0.95), hook hats 59-127 in 31 levels
  (High Ground: 121-127), hook rises +1.82 / +1.79 dB (step-1 build without the fade: +1.21).
- Left for H4: per-piece pocket, 1/32 and triplet rolls by plan, kit pieces by seed, the Drummer
  as candidate phrases, glides after a pitch-bend probe. Boom bap at 83 needs its Drummer
  recorded (`song drummer 'Boom Bap' --tempo 83`). Unit 974, library 43.
- Codex review round 1 (C1-C7, all fixed): one 808 per kick flam; 808 stops read from the source
  class (full voice vs ghost), not the jittered velocity; no doubled lift crash; no bass where the
  drums rest; busy-hat gap 17 (survives quiet scaling); downbeat snares count as backbeats;
  boom-bap docs say its bass keeps soul sounds. Let Go rebuilt (silent at all 70 full claps,
  worst -162 dB); a programmed boom-bap probe: Vintage Soul -82 dB at its claps. Unit 981.
- Round 2 (C8-C10, fixed): flams deduplicated once for starts and ends; busy 8ths at least 18 so
  the gap holds above the velocity floor; an early snare on a drop's downbeat stays on it. Let
  Go's and the boom-bap probe's MIDI are byte-identical after these fixes. Unit 986.
- Round 3 (C11, fixed): soft rhythm-section quarters at least the gap over the 8ths (35/18/1).
  Let Go and the probe still byte-identical. Unit 987.

### 2026-12-15: Beat drops (from H5b)

- The user, after Fast Lane and High Ground: "hardly a single break in the beat"; the best part
  of hip hop and R&B is "when the beat drops and comes back strong"; and "two drops: one after
  the first main build and a second one later in the song (often slightly longer or with a
  twist)". Trap, boom-bap and rnb set `breaks: true`; `break_plan(spec)` places them, by seed:
  drop 1 stops drums and bass in the build bar before the first lift from beat 3 or 4; drop 2,
  before the last lift, silences that whole bar or plays a kick-only bar then stops at beat 3
  (a drumless section before it is the drop already); every 8th bar inside a verse or pre
  breaks (no drums or bass, a stop at beat 3, or the kick alone). Applied to the finished
  drums and bass, after swing (a swung 16th crossed a cut). Old specs have no `breaks`: Let Go
  and Fast Lane re-render byte-identical.
- Next test songs are love songs (the user: "heartfelt emotional r&b or pop"). Pop is back in
  scope for them.
- Codex round 1 (C1, C2, fixed): an early snare returning after a break stays on the downbeat;
  a kick-only bar ends the drum notes ringing into it. Hat-roll follow-ups (C6, C7, fixed): a
  roll ends by the next hat on its pitch; a late source run keeps its 8th anchors. Unit 1057.


- Trap sets `hat_rolls: true` (needs `rhythm_section`). The plan places the rolls: one 8th of
  1/32s (3 hits) or 16th-note triplets (2 hits) after an 8th hat, before a backbeat or the next
  bar (half time: 1.5 or 3.5), ramping up into it or down from it in steps of BUSY_ACCENT_GAP
  (17: the ramp survives the jitter and a verse's scaling). Every other hook bar; the end of each
  4-bar phrase elsewhere (a fill bar: before beat 4). Place, grid and direction by seed, from a
  stream of their own: crc32 % 2 (`_index`) gave every hook bar of seed 7 the same roll. The
  source's own rolls give way; `sparse` hats get none; kicks, claps and the 808 do not move.
  Review round 1 (Codex C1-C5, fixed; a self review found C1 and C2 too): swing leaves the
  roll hits on their grid; only close hats off the 16th grid count as the source's rolls (a
  boom-bap Drummer's late 8ths were deleted); the lead is found within 0.05 beat; an early
  next beat stays; a lead on the roll's pitch ends at the first hit (19 overlapping notes in
  Fast Lane's MIDI). Unit 1030.
- Test song Fast Lane (hype trap, 155, F minor, Let Go's kit and 808): verify green (cymbal
  inconclusive), 19 rolls, 44 of 52 roll hits clear onsets (0 of 736 empty spots), the other 8
  are first 1/32s in the 8th hat's tail; every ramp in order; 808 silent at all 70 claps; hook
  rises +1.57 / +1.60 dB. Details in LOGIC.md. Unit 1021.
- Left for H4: per-piece pocket, kit pieces by seed, the Drummer as candidate phrases, glides
  after a pitch-bend probe.

### 2026-12-15: Full suite on H3 + H4 + beat drops; love-song keys

- The user on **Stay Close**: likes the drops and the beat; "the chords with the organ sound
  off ... maybe it's just that instrument choice". Its seed picked rnb's `Soul Organ`. An emotion
  may now rule out genre sounds (`avoid_sounds`); romantic avoids organs, so love-song briefs
  play chords on electric piano or Wurli (`song.brief`, `_without_avoided`). Measured on the
  stems: the organ's pitch match was 0.297 (just over the 0.25 floor), Deluxe Modern 0.999, at
  the same level (-24.9 / -25.2 dB). Test song **Stay Close 2** (`~/Music/Logic/Stay-Close-2/`):
  the old spec with only the keys sound swapped; verify green. The user: "sounds way better".
- Full suite on `main` 4156d84 (with the romantic change in the checkout): **1138 passed, 2
  failed, 7 skipped** in 45 min 52 s, no crash. Both c6_quick:
  - trap: the `Dark Abyss` pad sounds an octave down (24 chords: harmonics 0.63 and fundamental
    0.49 at -12, 0.12 as written; under OCTAVE_MATCH_MIN 0.7, so not rescued). Added to
    SOUNDING_SHIFT (-12), like Cinematic Suspense.
  - boom-bap: verify passed, but H4's lift crash only plays with a kick, so the cymbal was
    inconclusive. Layered cymbals are now judged by their ring: > 5 kHz level in 50 ms ending
    0.2 s after the hit (or 15 ms before the next), against kick/snare hits without a cymbal.
    Dusty Fingers rang 31.1 dB above, Neo Soul (Stay Close 2) 29.1 dB; CYMBAL_RING_MIN_DB 12. A
    kit that plays the crash as a kick now fails instead of reading inconclusive.
- Unit tier 1064 passed.

### 2026-12-19: H5, H5b first audition

Merged as PR #39. On `auto/audition`, failing tests first (`tests/test_audition.py`). `phrasing: answer` ends the
motif a 32nd before each reply of the counter (12 seeds: no reply starts under the motif, and the
replies are unchanged); a song without the choice plays as before. `song audition` builds the pair.
- **Answer Late** (heartbroken r&b, 78 BPM, E minor, late backbeat, no guitar, 8-bar hook): both
  takes `verified`, 6 of 6 parts, crash count 0, levels within 0.01 dB. Under the replies the motif
  stem is at -58 to -63 dB in one take and -30 to -31 dB in the other. The other five parts have
  the same notes. **The user kept B, which is `answer`** (A is `layered`). The pick was committed
  before the key was opened. The emotion heard was not asked, so it is not logged.
- **Half Light** (2026-12-19, second comparison, `voicing`): the Answer Late B hook without the pad,
  which would cover the chords. Both takes `verified`, 5 of 5 parts, crash count 0, one level. Only
  the keys differ. In the mix the moved low note differs by 7-17 dB in most bars. **The user kept A,
  which is `close`** (B is `open`); the pick was committed before the key was opened. Heartbroken
  briefs ask for `open`, so this is evidence against that setting, from one song.
- First built on Glass Bells, where the choice was hardly there: bells decay by themselves and leave
  a tail, 1-4 dB apart. A CC11 fade did not help and was taken out. Every r&b motif patch is struck
  or plucked, so the choice will matter little there; the pair uses Mellotron Violins.
- Found on the way: an audition of a Drummer style not recorded yet failed before it began. It is
  now recorded once, for both takes.
- "late side stick" in a brief is still `not followed`; "late snares" is.

### 2026-12-19: X2, X3 score correctness

Merged as PR #38. On `auto/score-correctness`, failing tests first (`tests/test_score_correctness.py`, notes read
back with `mido`). A key without a mode is major for every part, with a warning. Kick, snare and
hat roles come from the kit's pad names, for the 808, breaks, hats, fills, backbeats and
`drum_stats`; the build keeps them in `song.yaml` as `pads`. A fallback kit that plays a pad in
another role is named in a warning, and so is a bass left without a kick to follow.
- **Open Window** (hopeful hip hop, 94 BPM, key written as bare "Bb", the kick of bars 5-8 of the
  recorded take moved to Platinum Cuts' "Kick 2" by hand): 6 of 6 parts pass, hooks rise 1.40 and
  1.46 dB. The bass plays 62 notes on pad 53, -19.4 dB median, -22.5 dB at the quietest. The code
  before wrote none of them, and put 40 of 160 motif notes outside the key.
- **Second Kick** (trap, Modern Hip Hop drums): 8 of 8 parts pass. In the real takes (88 and 94 BPM)
  pad 53 sits just before a backbeat, where the 808 stays out by rule, so this song does not
  show the fix.
- Of 38 saved specs only Missing Eight renders differently (Trap Heat's pad 52 is "Snare 3").
- 29 of 181 kits with a pad map play no cymbal on 49 (Soul Fire: an open hat), 27 no snare or clap
  on 39, 13 no hat on 46. The parts the harness adds itself (lift crash, open hats) still use
  those pads. Open.

### 2026-12-19: X1 batch 4, replayable songs (C17, C18)

Merged as PR #37. On `auto/x1-replay`, failing tests first (`tests/test_x1_replay.py`, `tests/test_beat_drops.py`).
The build copies the Drummer performance into `song.yaml`, and `sound_shifts.json` writes are
locked. Live: Recall Lane and Recall Lane 2 have the same MIDI hash, though the Trap style was
recorded again in between and gave other notes. One Twenty 2 showed that open hats and crashes
brighten a drums-only chorus without raising it (0.95 / 0.91 dB); one more kick a bar does
(One Twenty 3: 1.72 / 1.63 dB). Crash count 0.

### 2026-12-17: X1 batch 3, brief and song bugs (C20-C30)

On `auto/x1-briefs` (stacked on `auto/x1-verification`), each finding with a failing test first
(`tests/test_x1_briefs.py`): an explicit BPM wins past "808", and glides/808 are followed or
explained (C20); a "no" list stops at a comma and leaves out whole instrument names (C21); two
instruments for one part each get a part (C22); left-out roles need no installed sound (C23);
a drums-only beat drops the sections no part plays (C24); pop's in-key filter never restores
the rejected chords (C25); inversions find the bass by interval (C26); glide specs need one
measured bend range (C27); FX parts honour `play` and `transpose` (C28); empty progressions,
sections and parts fail validation (C29); the organ test uses the shipped palette (C30).
Test songs One Twenty and Nylon Letter. Nylon Letter sounded off key: the voicer kept a
semitone (D4 against Eb4) in 42 of 72 guitar chords under the verse ceiling, and minor 9ths in
the full range. Voicings now drop a tone rather than keep a rub (0 of 72 in Nylon Letter 2).

### 2026-12-17: Missing Eight, X1 batches 1 and 2 live

Test song **Missing Eight** (`~/Music/Logic/Missing-Eight/`, trap, 141 BPM, Eb major): verified,
8 of 8 parts, mix check passed, crash count 0. Planted omissions in Logic (808, keys and counter
muted, re-bounced) and offline (tail cut, 8 bars dropped) found three holes in C33's check,
fixed with failing tests first: a dropped half-section passed on the section average, a muted
808 passed the -40 dB floor, and a faint muted part went unreported. Bars are now judged, each
stem against its fader plus St Out, and unjudged stems become warnings; 26 built songs still
pass. `mix status` left a plug-in window open that blocked `project close`; surface connections
now close the plug-in windows they opened. Live checks for C4, C8 and C9 passed.

### 2026-12-16: X1 batch 2, verification (Codex adversarial review)

C10-C16 and C33, on `auto/x1-verification` (stacked on batch 1). `audio verify` now reports a
`state` (verified, incomplete, failed, audible only), and `--strict` refuses an incomplete one.
Truncated or partly silent stems fail. A held low tone is no kick, and a hat is not a crash. The
octave probe caches only an agreed, audible, on-pitch octave. `song build` reports
`verification` (including "not verified"), `problems`, failed fader readbacks, and bounce and
loop warnings. The new `mix_contribution` check proves that the bounce holds what the stems
played. The thresholds were calibrated offline on the 24 built songs, and none of them gained
a failure (X1_FINDINGS.md, "Calibration"). Not yet run live in Logic.

### 2026-12-16: X1 batch 1, safety (Codex adversarial review)

Codex's X1 review (`reviews/X1-adversarial-review.md`, tracker `X1_FINDINGS.md`) found ten ways the
harness could lose work or leave Logic unsafe. Fixed on `auto/x1-safety`, each with a failing test
first (`tests/test_x1_safety.py`): `project close` never guesses a document and refuses unsaved
changes without `--save`/`--discard` (C1); `song build` needs an empty `--out` folder and MIDI is
published through a private temp file, without overwrite by an exclusive link (C2, C3); the Go To
Position readout checks for a document before any key (C4); Import Audio goes by its key command
only and Export All Tracks presses a checked item (C5); a failed export cancels a panel that opens
late, and no document closes under an open panel (C6); safety errors (locked screen, alert, no
document, stale menu, failed scratch close) stop the octave probe and the sound fallback (C7); the
Mackie teardown waits for the strip names and an owned port holds a cross-process lock (C8, C9);
session updates re-read under a lock and write atomically (C19). Live (crash count 3 throughout):
`transport position` with no document refused before any key; an octave probe (Studio Grand)
exported its stem through the checked press and closed its scratch project by path (the first run
hit a Library-pane timing miss in `load_sound`, pre-existing; the retry passed). Unit tier 1153.

### 2026-12-16: Ballad briefs; pop love ballad test song

- "ballad" in a brief (any genre) was not followed: pop gave 106 BPM and no drops. Now a ballad
  is BALLAD_TEMPO 72 (70-74 by seed; an explicit tempo wins) with `breaks: true`.
- Test song **Hold On To Me** (`~/Music/Logic/Hold-On-To-Me/`, "heartfelt pop love ballad"):
  74 BPM, C major, romantic walk-up `Imaj9 I7/3 IVmaj7 iv6`, Amplified Piano, Agile Synth Bass,
  Drummer Indie Pop (Portland). Verify green (no inconclusive); chorus rises +5.96 / +4.62 /
  +2.39 dB. First drop (bar 16 from beat 3, after a snare build): drums -89 to -143 dB; the
  drumless bridge is the second. Bounce peak -7.7 dBFS. MP3 sent; awaits the user's listen.
- The user: "good", but the bass "sounds wayyyyy too low" and the first chord "odd ... can't tell
  if it's out of key". Measured: Agile Synth Bass sounds two octaves down (harmonics 0.95 at -24,
  0.33 as written; C2 came out ~16 Hz); verify had passed it at 0.33 (>= 0.25), a gap. Cmaj9 was
  voiced C4 D4 E4 B4 (a cluster, no 5th), then C7/E and Fm6 left the key.
- Fixes: `SOUNDING_SHIFT["Agile Synth Bass"] = -24`; no three voices within a major 3rd
  (`theory.CLUSTER`), a close voicing may stretch to a 9th to avoid one; profiles with
  `diatonic: true` (pop) take only an emotion's in-key progressions (`theory.scale_pcs`).
- **Hold On To Me 2** (`~/Music/Logic/Hold-On-To-Me-2/`): same brief, `IVmaj9 iii7 vi9 ii9`, bass
  Retro Crunch at F1 = 44 Hz for written F2; verify green; rises +6.12 / +4.77 / +3.55 dB; drop
  drums -97.9 dB. MP3 sent.
- Next (the user said yes): measure an unmeasured sound's octave before placing it (probe +
  cache), and make verify fail a part that sounds an octave or more off its written notes.
- Unit tier 1071 passed.

### 2026-12-16: Instrument words; more varied sounds and layers

- The user: "im hearing a lot of vibraphone and keyboard songs ... a user should be able to say,
  'make a guitar r&b song', or 'make a piano hip hop song'". Every profile's chords were keys,
  R&B, trap and boom-bap motif lists held Vibraphone, every song had motif + counter + pad, and
  "guitar" was "not followed".
- Instrument words (`INSTRUMENT_WORDS` -> `INSTRUMENT_SOUNDS` families -> `INSTRUMENT_ROLE`):
  guitar, acoustic/nylon/spanish/flamenco guitar, piano, electric piano/e-piano/rhodes, wurli,
  organ, strings, harp, bells, pluck, kalimba, koto, flute, vibes, marimba. The word sets that
  part's sound (checked installed with the profile's), in its register; a layer the genre lacks
  is added; an uninstalled family warns.
- Probed in Logic (C4, stems): Acoustic, Classical Acoustic, Plucked Nylon and Spanish Flamenco
  Guitar, Phasing Guitar Plucks, Harp, Celtic Harp, Studio Strings, Glass Bells, Sweet
  Overdrive Kalimba, Warm Intro Plucks, Big String Plucks, Koto all sound where written;
  Delicate Bells measured -24 (sounding 42: a sub layer) and is left out.
- Profiles: guitars in the R&B, trap, boom-bap and pop chord lists; bells, harp, kalimba, koto,
  plucks lead the motif lists (Vibraphone fourth). Chords: the seed picks, then the fallbacks
  keep its register. Layers by seed (`LAYER_SETS`; seed 1 keeps all three).
- Test songs from the user's words: **Guitar Love** (`~/Music/Logic/Guitar-Love/`, R&B,
  Classical Acoustic Guitar chords) and **Piano Cypher** (`~/Music/Logic/Piano-Cypher/`, boom
  bap, Studio Grand); verify green, no vibraphone.
- "no strings", "without guitar": the family stays off every part (self-review: the word had
  added it). Unit tier 1121 passed.

### 2026-12-16: Brief words choose the parts; no genre needed

- The user asked whether "make a song with no drums" or "make a drums beat at 120 bpm" would
  work: neither did ("No genre" stopped both; "no drums" built drums, "not followed: no").
- "no X" / "without X" / "minus X" leaves parts out (drums, bass/808, keys/piano/chords,
  melody/lead = motif and counter, pads, fx), "no drums or bass" too; "drum beat", "just drums",
  "only drums", "drums only" keep the drums alone ("a beat" alone is still the instrumental).
  Without drums, the bass stops following kicks and the rhythm-section flags go.
- No genre named: the first of rnb, boom-bap, trap, pop whose tempo range holds the brief's
  tempo (R&B without one), with a warning naming it.
- Test songs, built from the user's exact words: **No Drums** (`~/Music/Logic/No-Drums/`, R&B,
  6 parts, no drum track) and **Drum Beat 120** (`~/Music/Logic/Drum-Beat-120/`, pop, SoCal
  kit only, 120 BPM); verify green on both.
- Unit tier 1095 passed.
### 2026-12-16: 808 glides and octave hops (H4)

- Probe first: no trap 808 glides on overlapping notes; pitch bend works, range per patch
  (`BEND_RANGE`: 808 Bass, Mutation, Crushed +-2; Deep 808 Bass +-12; Chrome 808 Bass +-48).
- `midi.Bend` writes pitchwheel. `glide_bends`: a note whose pitch differs from the note before
  (within a bar, within the patch's range, longer than the slide) starts bent to the previous
  pitch and bends home over a 16th. In lifts every other bar's last 808 hits an octave up.
  Spec `glides` (needs `rhythm_section`); trap profile `glides: true`, and the brief then picks
  an 808 whose bend reaches an octave (fallbacks with the same range), else warns.
- Test song **Slide Away** (`~/Music/Logic/Slide-Away-2/`, dark trap, 146 BPM, Deep 808 Bass):
  53 glides, verify green; all 25 glides of 5+ semitones measured sliding in the stem. The
  first build (`Slide-Away/`, slides only after gaps under half a beat) had 14: the 808 lets go
  before each clap, so the reach became a bar.
- Unit tier 1092 passed.

### 2026-12-16: Octave check before placing, and in verify

- The user, after Hold On To Me's bass: "is there a way the harness can check if an instrument is
  lower than expected before placing it". Two parts:
- **Probe before placing** (`core/octave.py`, `sounds octave ITEM --role R`): a melodic part whose
  first sound is not in `SOUNDING_SHIFT` nor the cache is played once in a scratch project (4
  one-beat notes at 120 BPM, written C2 for bass, C4 otherwise; stems exported), its sounding
  octave measured (`analysis._sounding_note`) and cached in the harness home
  (`sound_shifts.json`). `song build` probes before writing `song.yaml`, so the spec records the
  `transpose`; `brief` uses the cache too. Measured: Agile Synth Bass -24 (sounding 12.0 for 36),
  Cloud Bass -12, Amplified Piano 0; ~38-40 s each, once.
- **Verify** reports `sounding_note` (the lowest written note's octave with >= 10 % of the
  strongest one's energy, 0.5 s window) and fails a part under MIDI 21 (A0). On 69 song stems only
  Agile (16) failed; every liked bass sat at 24 or above (808s at C1).
- Test song **Hold On To Me 3** (`~/Music/Logic/Hold-On-To-Me-3/`): Hold On To Me 2 with Agile
  Synth Bass and no transpose; the build transposed it +12 itself (a warning says so), probed
  Amplified Piano; bass sounds MIDI 29 (44 Hz), verify green. E2E `-m octave` passed (39 s).
- Unit tier 1079 passed.

### 2026-12-15: Codex production review; Phase H reordered; H3 briefs that count

- **Codex's review** (the user shared it; brief and an A/B/C High Ground comparison in the user's
  Codex outputs). Checked here on the code and the saved High Ground files: brief words such as
  "sparse hats" and "late claps" changed nothing (same spec, same MIDI at title High Ground);
  "modern hip hop" gave Boom Bap at 83 BPM and dropped "modern"; all 66 first-hook hats are
  velocity 121-127; 23 of the song's 77 counter-melody notes start inside a held motif note (all
  of them in the hooks); `_drop_layered_crashes` removes crashes only because verify cannot
  isolate them. The root cause: each part has its own generator and none sees the others.
- **Phase H reordered:** H3 briefs that count, H4 one rhythm section (old H3 drums + H4 808s), H5
  blind 8-bar auditions, H5b parts that hear each other, then listening tools and mix templates.
  One 8-bar hip hop loop the user wants to keep playing comes before whole songs.
- **H3 code** (`song.py`): drum parts take `hats: sparse|busy` and `backbeat: early|late`; brief
  words set them; a Drummer style named in the brief wins (longest first, said when it is not the
  genre's); the first genre named is the genre; leftover words go into a `not followed` warning.
  Tests: `test_brief_controls.py` (14).
- **Test song Late Pocket** (`~/Music/Logic/Late-Pocket/`, "hype modern hip hop with busy hats and
  late claps": boom-bap profile, Modern Hip Hop Drummer on Platinum Cuts, 94 BPM, G minor,
  `i bII i VII`; Vintage Soul, Bright Suitcase, Marimba motif, Dusty Strings counter, Cymbal Swell;
  no pad: none installed for boom-bap). Modern Hip Hop recorded at 94 BPM (46.8 s). First build:
  every part passed but the drums' cymbal check: the Drummer plays note 53, Platinum Cuts' "Kick
  2", which verify read as General MIDI's ride bell. Fixed: verify classes drum notes by the kit's
  pad map (LOGIC.md "Verification"). Rebuild (230 s): verify green on all 6 tracks. Measured:
  claps 19.5 ms behind the grid in the drum stem (91 kick-free backbeat claps; 20 ms asked); hook
  hats 73, velocity 44-127, median 71 (High Ground: 66 at 121-127). Hook rises +1.15 / +1.17 dB,
  peak -7.06 dBFS. No crash (count 3). MP3 sent blind.
- **Unit tier: 965 passed; library tier: 27 passed.**
- **Codex review round 1** (PR #23, six findings, all fixed): unjudged pads still layer a hat;
  unit tests isolated from the real home and library (21 had been reading it); early backbeat no
  longer adds a fifth fill hit; busy hats fill all 16ths with accents; "laid-back snares" is a
  drum feel before an emotion; matched words consumed once. Late Pocket rebuilt in Logic: verify
  green, hook hats 16/16 steps, velocity 60-127. Unit 955, library 43.
### 2026-12-12: H1 quick musical fixes and the producer playbook

- **Harmony** (`midi.py`, `theory.py`): chord qualities `11` (no 3rd), `m11`, `13`, `m13`,
  `maj7#11`; slash chords (`E/G#`, `Am7/G`: the bass note sits just under the root) and Roman
  inversions `X/3`, `X/5`, `X/7`. Voicings ignore the slash bass, and 11th/13th chords drop the
  root because the bass plays it. The bass part plays the slash note with no 5th above it.
- **Emotions** (`emotion.py`): `hype` is its own minor bank (`i bII i VII`, `i i VI VII`,
  `i VI i VI`), no longer an alias of angry. `longing` is its own bank (`Imaj7 IVmaj7 iv6 Imaj7`,
  `IVmaj7 V7 iii7 vi7`, `Iadd9 I/3 IVmaj7 V7sus4`), no longer nostalgic. New `chill` emotion with
  Copper Wire's `iiø7 V7 i9 VImaj7`, which felt chill, not sad. Heartbroken gets the lament
  `i9 V/3 i7/7 VImaj7`. Romantic gets `ii9 V13 Imaj9 IVmaj9` and `Imaj9 I7/3 IVmaj7 iv6`.
  Hopeful gets `Imaj7#11 IVmaj7 vi7 V7sus4`.
- **Banks and arrangement**: trap and hip hop lose `i VI III VII`. Boom-bap names no pattern
  (Deep Dembow Beat is reggaeton). `pre` plays drums and keys only. A lift doubles only the top
  voice an octave up, not every chord note.
- **SKILL.md** (both copies): a Producer Playbook section before Examples.
- **Test songs** (`~/Music/Logic/`, MP3s sent blind):
  - Glass Ceiling: hype trap, C minor, `i bII i VII`, 157 BPM.
  - Paper Crown: heartbroken rnb, E minor, `i9 VImaj7 iv7 V7`, 72 BPM. Its hook rises 4.7 dB
    from the thinned pre-chorus.
  - Tin Roof: longing boom bap, Bb major, `IVmaj7 V7 iii7 vi7`, 87 BPM.

  Every part verified audible. The hook-energy check missed on Glass Ceiling (+0.6 dB) and Tin
  Roof (+0.8 dB). Stems showed why. In Glass Ceiling the 808 carries the mix (-16.8 dB, against
  piano at -32), and the old doubling of every note could not have moved it. In Tin Roof the
  harvested Drummer kit is no quieter at 0.8 velocity (0.0 dB), while keys add +3.5 and bass
  +2.2. Verse/hook contrast belongs to H3/H4/H5.
- **Unit tier: 920 passed; `-m "not gui"` (unit + library): 947 passed.**

### 2026-12-12: E1 test songs, the blind listen, and the hip hop / R&B focus

- **Test songs** (`~/Music/Logic/`, MP3s sent blind): Copper Wire (heartbroken rnb, E minor,
  iiø7 V7 i9 VImaj7), Field Notes (hopeful pop, C major, vi7 IVmaj7 Iadd9 V), Room 214 (dark lo-fi,
  A minor, i VI iv V7). The user felt: Copper Wire "jazz club, chill, driving down my favorite
  road. I love it" (a miss on heartbreak, but loved: kept read-only); Field Notes "happy" (near);
  Room 214 "chill and kind of sad, which I love" (near), its placed loop "absolutely horrendous".
  All three "too simple, too repetitive". Log: LISTENING.md.
- **Bugs found and fixed** (failing unit test first each time):
  1. `drummer.harvest` exported from an unsaved scratch project, so with Logic's File menu stale
     (hazard 16, after the user closed a document by hand) the recovery refused to relaunch and
     every uncached Drummer style failed; it now saves the scratch project first.
  2. lo-fi's full arrangement has no lift, yet the brief added swell and sweep tracks that stayed
     empty (verify failed: no stems); fx parts now come only with a lift to lead into (a warning
     otherwise).
  3. verify's snare check measured hits stacked on kicks (Field Notes: 125 of 131) and its floor
     (0.02) failed Hollywood Haze's own fat 80s "Snare 1" (0.015 kick-free; kicks 0.003, the
     kick-only Tough kit 0.0003): it now uses kick-free hits and a 0.01 floor.
  4. verify's hat check measured soft Motown hats over a kick tail that rings for seconds (95 % of
     the energy < 120 Hz): it now measures the air share of the energy each hit *adds*.
  5. The one Apple Loop a brief placed played once for its own length and vanished; Room 214's was
     a detuned tape EP (A# 0.13, C# 0.07 over A minor chords) that the key check passed. The user:
     drop them. `song brief` places no loop (a loop written into song.yaml is still placed);
     looped, chord-fitting loops may come back later.
- **New direction:** the user's research brief `HIPHOP_RNB.md` and Phase H (hip hop and R&B
  first; other genres frozen until these are mastered).
- Unit tier 884 passed. Room 214's rebuild verified green in Logic; Copper Wire's and Field Notes'
  report.json still say `ok: false` from the old checks (their stems pass the new ones). Full
  suite not run (C6 E2E now expects no loop).

### 2026-12-12: E1 emotion engine, harmony and voicing (offline)

- **Why:** the user's listen (Phase E): Slow Burn moved them, Two Step Lights felt generic. Its spec
  explains it: the plain i VI III VII triad loop (also behind Rise Line and Night Shift), stock house
  sounds, grid drums; Slow Burn had 7th chords with a ii-V cadence on a warm electric piano.
- **Done:** `core/emotion.py` (11 emotions, aliases, mode, tempo place, voicing, 3-4 progressions with
  a `why`; `find`, `plan`). `song brief` reads the first emotion word: key (the genre's usual key in
  that mode, else the relative), progression, tempo (loop sought within ±2 BPM of it first, even at
  seed 1), voicing; the spec gains `emotion`, `voicing`, `progression_why`. A key of the other mode in
  the brief keeps the genre's chords (warning). `theory.voice_lead` replaces the close-position
  centroid voicing for every chord part (keys and the sweep): least motion with the top voice weighted
  1.5, common tones held, `close` (≤ 12) or `open` (13-22 semitones), ≤ 4 voices (a 9th drops the 5th),
  no 2nd under C4, no semitone between voices when another voicing fits (Cmaj7 was E G B C). Chord
  qualities 9, maj9, m9, 7sus4, madd9; `iadd9` now spells a minor add 9 (it was major).
- Bug caught: "heartbroken r&b" warned "no minor r&b progression in the bank" although the emotion's
  chords were used. Fixed test-first.
- Real-library briefs checked: heartbroken r&b (E minor, iiø7 V7 i9 VImaj7, open, Classic Suitcase
  Mk IV), nostalgic lo-fi (F major, Imaj7 IVmaj7 iv6 Imaj7), euphoric house (C major 125), dark trap
  (C minor, i bII VII i), dreamy pop (Imaj9 II7), romantic r&b (Bb major, Imaj9 vi9 ii9 V7sus4).
- Tests: `test_emotion.py` (38), `test_song.py::TestEmotionBrief` (8) and `TestVoicing` (3). Unit tier
  **883 passed**, library brief tier 16 passed. No Logic run (the user was using the Mac); test songs
  next.

### 2026-12-12: song seeds from the title (same-genre songs differ)

- **Why:** the user heard Rise Line and Night Shift (both house, seed 1) as near twins: same tempo,
  key, chords, drum style and sounds.
- **Done:** `song brief` / `song build "BRIEF"` default `--seed` to `seed_for(title or brief)` (crc32
  of the slug, 1..10000, stable across runs). The seed picks key, progression, tempo (default first,
  then every integer BPM in the genre's range), Drummer style, and the first bass and chord sound (the
  other two stay as fallbacks), each by its own hash (`_index`), so choices are not tied to each other.
  `--seed 1` keeps the old genre defaults. A tempo or key in the brief wins. With a seeded tempo the
  loop is sought within ±2 BPM first (`LOOP_TEMPO_NEAR`), then across the range. `song build` gained
  `--title`. The C6 E2E pins `--seed 1` so it keeps testing the same risk sounds.
- Bug caught while checking the real catalogue: a `(seed - 1) * 3` index over rnb's 3 Drummer styles
  always gave Modern R&B. Fixed with per-choice hashes, with a test for it.
- Tests: `test_song.py::TestSeed` (9). Unit tier **834 passed**; library tier 27 passed. Offline only:
  no Logic run, no E2E (the user was using the Mac).

### 2026-12-12: D6 transitions (swells, risers, filter sweeps)

- **Done:** `fx` parts in `song.yaml` (`role: fx`, `effect: swell|riser|sweep`) lead into every
  lift entered from a non-lift section; `song brief` adds the genre's new `transitions` key (all 16
  genres: swell; electronic: riser + sweep; lo-fi: sweep; drill: no CC74 sound, so no sweep, warned).
  `midi.build_midi` writes CC events. `audio verify` checks `FX - ` tracks for a ≥ 6 dB rise and,
  under CC74, ≥ 1.5× brightness. C6 E2E asserts them.
- **Measured (LOGIC.md "Transition effects"):** Apple Loop risers cannot land on a downbeat on 12.4
  (played at the loop's own tempo, bar-snapped), so transitions are MIDI. Cymbal Swell and Noise
  Sweep peak exactly 2 beats after note-on at any tempo. Riser patches keep a flat level: CC11 0 →
  127 gives +18-22 dB. CC74 opens 23 of 59 genre sounds ≥ 2×; `song.CC74_HOME` keeps 14 with home values.
  An SMF track with no program change makes Logic load Alchemy for minutes (program 0 fixes it).
- **Test song:** Rise Line (`~/Music/Logic/Rise-Line/`); MP3 sent. Bugs: riser CC11 from 40 (4.8 dB,
  failed verify; now 0 → 127, 11.4 dB); a late fader level once left −8.1 for −8.0 (`set_fader` now
  ignores unchanged levels in its curve and retries once). Both fixed test-first.
- **Tests:** unit 825, smoke 7 (2 min 6 s), `-m c6_quick` 3 passed (13 min 16 s), crash count 3.
- **Risk:** hook rises stay thin (1.13-1.32 dB vs the 1.0 bar); the riser and sweep add level to the
  section before the lift. Full suite not yet run on this branch.

### 2026-12-12: D19 steps 2-5, speed (kept header path, stem polls, Logic-paced waits, fx page map)

- **Track headers:** the `Tracks header` group's AX path is kept (process and `ax_paths.json`),
  checked on every read, searched again when it moved; rows read in bulk. 1.3 s → 0.24 s a read.
- **Stem export:** `verify` polls every 0.25 s once the expected stem count is there.
- **Waits follow Logic** for pushes and Plug-in presses (0.15 s quiet, 0.2 s minimum). Kept as
  before after trials: a slot step's 0.3 s minimum (one full-suite `fx add` failure, most likely a
  stale row 2), the 1.0 s opening push, and the ~2 s wait for the strip names when leaving.
- **fx page map** (`fx_pages.json`): a cached plug-in jumps from the page Logic reopens on; the
  page's names are checked first; any mismatch falls back to homing and walking.
- **Hazard 19 again** (04:25): a second "Mackie Control #2" after a trial that closed the port
  during Logic's Pan text. Fixed as on 2026-12-11 with the user's OK (pre-D0 prefs copied back with
  Logic quit); the trial was reverted. LOGIC.md hazard 19.
- **Measured:** Shelf Life spec `song build --no-bounce` 143.4 → 109.5 s (target 80 s not reached);
  test song **Quick Turn** (`~/Music/Logic/Quick-Turn/`) 108.8 s + 32.1 s bounce, verify, markers
  and St Out −6 dB pass. `fx set` Master Gain (page 6 of 6) uncached 37.9 → 34.2 s, cached
  25.9 → 23.9 s (target 15 s not reached: port connect, page text, names after Pan, the kept
  14-step focus check).
- Tests: unit tier **806 passed** (`test_speed.py`, cache tests in `test_mcu.py` / `test_mix.py`;
  `test_mix`'s `logic` fixture uses a temporary harness home). Real Logic `-m "gui and (fx or sends
  or mix or d0 or d19)"`: 6 passed, the cached-fx timing bound then set to the measured numbers.
  Full suite **866 passed, 7 skipped, 1 failed** (43 min): the boom-bap song's header read met a
  track added between the bulk reads; now the list sizes are compared and the read made again,
  and that song passed alone. Crash count 3.

### 2026-12-11: D18 drum variety (branch `auto/d18-drums`)

- **Done:** the Drums part of `song.yaml` has a `source`: `drummer` (`style`: one of the 30 Session
  Player Drummer styles; `track session-player drummer --style S` picks it in the Create New Track
  sheet's popup and reads it back), `pattern` (`style`: an Apple drum step pattern, rendered as
  Logic plays it, C4) or `grid` (`style`: one of 17 grooves; new: uk-garage, drill, afrobeats,
  drum-and-bass, jersey-club, dancehall, neo-soul; every grid now has 4-bar variations, ghosts, open
  hats, rolls incl. triplets `t`). A Drummer region plays one setting and its editor has no AX
  controls (LOGIC.md "Drummer styles"), so `song drummer STYLE --tempo` (and `song build` itself)
  records the style's 8 bars once in a scratch project closed unsaved (~40 s) and caches them. Every
  source: hook/chorus/drop in full; other sections without ghosts, open hats closed, hats on 8ths
  only; a snare fill on the last bar of a 4+ bar section; the build before a lift. `song brief`
  takes the genre's Drummer style (a style named in the brief wins; the kit is the style's own),
  else its grid; "programmed"/"grid" forces the grid. Six new genre profiles (UK Garage, Drill,
  Afrobeats, Drum & Bass, Jersey Club, Dancehall); aliases hip hop → boom-bap, electronic → house.
  `song drums SPEC` and `report.drums` measure kick steps, hats and ghosts per bar, swing, fill and
  build bars per section.
- **Test songs** (`~/Music/Logic/`, each `.logicx`, `<Title>.wav` + `.mp3`, `stems/`, `report.json`;
  `--length short`, 24 bars; all `audio verify` green, every drum piece passed):

  | Song | Brief | Drums | Hook kick steps | Hats/bar verse → hook | Ghosts/bar verse → hook | Swing |
  |---|---|---|---|---|---|---|
  | Night Shift | electronic, 124, F minor | Drummer Modern House (House Heads) | 0 3 4 8 12 | 3.5 → 6.75 | 0.75 → 0 | 61 % |
  | Corner Store | hip hop, 90, G minor | Drummer Boom Bap (Dusty Fingers) | 0 7 8 15 | 6.25 → 7.0 | 0.75 → 0.25 | 50 % |
  | Slow Burn | neo soul, 88, Eb major | Drummer Neo Soul (Neo Soul kit) | 0 6 8 11 13 | 5.0 → 7.25 | 1.75 → 5.62 | 56 % |
  | Two Step Lights | uk garage, 132, F minor | grid uk-garage (House Heads) | 0 7 10 13 | 3.5 → 5.5 | 0.25 → 2.12 | 62 % |

  Each has a fill on the hook's last bar and a build on the verse's. Bugs found, each with a
  failing unit test first and the song rebuilt:
  1. Night Shift's verse had **0 hats**: the verse dropped open hats, and Modern House plays all its
     offbeat hats open. Now quiet sections play open hats closed.
  2. Two Step Lights' bass failed verify: **Deep Groove Synth Bass sounds two octaves down** (−23.8
     st on 12 notes). Added to `SOUNDING_SHIFT` (written 12 up).
- **Open:** the user's listen. Section energy (`report.energy`) is measured only when `song build`
  bounces; these used `--no-bounce` plus `audio bounce --mp3`.
- Tests: see TEST.md "D18 drum variety". No crash (count 3).

### 2026-12-11: D19 step 1, one Mackie Control connection per command; hazard 16 guard (PR #11)

- **`song build`** sets every fader over one `mcu.surface_session()` (step `connect surface`, then
  one `fader …` step each, `mcu.set_fader` over the open bridge). `mix`/`fx` commands already used
  one connection per call.
- **Measured: the connection was not the cost.** A Shelf Life fader took 7.5 s; in one session it
  still took 5-6 s: 0.35 s fixed waits per bisection step (~9 steps), 0.6 s readback, and a re-home
  per fader waiting out `Volume`. Logic answers in ~25 ms and keeps the level text live 2.04 s after
  release (LOGIC.md §6). Now: polled moves, interpolated between the levels Logic showed (halving when
  a side repeats), polled readback, no re-home for a strip already in view. **Faders 0.3-0.8 s each**
  (8 moves on a probe; a fresh connection's `surface status` read the same −7.3/−1.6 dB). Shelf Life's
  spec rebuilt in the scratchpad: faders 3.8 s in all (connect 2.5 + 0.9 + 0.4) vs 16.6 s; verify and
  markers passed. Its total was 167 s only because the first sound load took 69 s cold after a Logic
  relaunch (19.9 s in the original): D19 (3).
- **`fx set TARGET P1 V1 [P2 V2 …]`**: several pairs in one opening of the plug-in. Every name is
  found first (an unknown one turns nothing); pairs are set page by page from the highest; a text
  value not found is reported in its entry and the rest go ahead. Channel EQ: one parameter
  24.6-27.6 s, two 30-35 s, four on two pages 38 s (four calls ~100 s). The opening (12.8 s: 8
  insert views read, ~1 s per mode change) and `Page k/M` (~1.75 s a page) are D19 (4)/(5).
- **Hazard 16 found, reproduced and guarded.** Seen twice in a Logic left running since the last
  session (`File > Bounce`, then `File > Export > All MIDI Tracks` read disabled). Reproduced with one
  Escape sent with no document open. AX presses on the item do nothing; ⌘B still opens the bounce
  dialog; only a relaunch clears it (LOGIC.md hazard 16). Now: key scripts refuse with no document
  open (`NoDocumentError`); `audio bounce` uses the item's key equivalent, checked before the
  metronome moves; `midi export` relaunches Logic and reopens the project (one saved document only,
  else `StaleMenusError`). Proved on the stale instance: bounce by ⌘B, export after a relaunch (37 s).
- **Smoke budget** now counts only tests marked smoke (a mixed `-m "mix or fx or smoke"` run had
  failed it on its 389 s total).
- Tests: unit tier **680 passed** (12 new: one session for several faders, faders wait only for
  Logic, several fx pairs in one opening with no page shown twice, an unknown name turns nothing, a
  bad value is reported while the rest are set, keys refused with no document, bounce by key
  equivalent, recovery before the metronome moves, relaunch-and-retry, unsaved work never thrown
  away, a really disabled item reported as before, smoke time counted per test; `test_song` one
  surface connection per build; `test_mix` CLI pairs and a missing value → exit 2). `FakeLogic` keeps a
  released fader's level text live for 2.04 s. Real Logic: `-m "mix or fx or smoke"` 9 passed;
  **full suite 744 passed** (65 min). No crash (count 3). Logic left with no document.

### 2026-12-11: 1.5 plug-ins (branch `auto/1.5-plugins`)

- **Done:** `fx add` (= `mix insert`), `fx params TARGET [--slot]` (every parameter: index, page, LCD
  name, value) and `fx set TARGET PARAM VALUE [--slot]` (by LCD name or index; numbers by a closed
  loop with `tolerance`, text values by name; an unknown value puts the old one back), all over the
  Mackie Control's plug-in parameter pages (LOGIC.md §6 "Plug-in parameters"). Exit 4 if unverified.
- **Proof:** E2E `TestFxE2E` (`-m fx`, 115 s): Studio Grand, `fx add 1 "Channel EQ" --slot 4`, `fx set
  HiShF 1000`, `HiShGa -24`: the bounce's 2-12 kHz band −14.59 → −37.31 dB, 60-400 Hz 6.54 → 5.26 dB.
- **Test song "Shelf Life"** (`~/Music/Logic/Shelf-Life/`: `shelf-life.logicx`, `Shelf Life.wav` +
  `.mp3`, `stems/`, `stems-mixed/`, `verify-stems/`, `report.json` with 69 commands, 57 features, 7
  bugs). Bass (Vintage Soul), keys (Worn Tape Piano), drums (Dusty Fingers kit). Keys: Channel EQ
  (low cut 176 Hz 18 dB/Oct, high shelf −8.1 dB, peak 2 +2.9 dB at 895 Hz) and Compressor (3.1:1,
  −24 dB, Vintage VCA); bass Compressor 4.1:1 on the patch's own; drums: the kit's EQ high shelf −4 dB,
  Bitcrusher 12 bit / mix 34.8 % (by index); keys → Bus 12 (Aux 4) with ChromaVerb Dry 0 %, Wet
  100 %, decay 2.4 s; pans and volumes; refusals (unknown parameter, unknown value, empty slot,
  occupied slot). `audio verify --strict` passed every part. Bugs, each with a failing unit test
  first and the step re-run in Logic:
  1. `fx add` read a parameter page (`Post Q`) as an insert: Logic was still on a plug-in's pages,
     which also read `P<n>`. Now the insert view is reached from pan mode and must show the strip names.
  2. Full names and long values on cells 6-7 were cut wrong (`Low Cut Slope Pea1Ga`,
     `Platinum Digit`): Logic right-aligns them to column 54. Now cut by the neighbour cells.
  3. A 3-page Compressor read as 1 page: the `Page k/M` text came late. Now waited for up to 1.5 s.
  4. **`fx params "Aux 4"` listed a track's Channel EQ:** a push on the Aux strip opened the
     selected track's plug-in. Now the channel view (`PL`) must list the strip's inserts; else the
     strip is selected (a track first, then the Aux) and the slot is opened from `PL`.
  5. A refused `fx set` left Logic on the parameter pages. Now `finally`.
  6. The next run read a value (`-24.0`) as an insert: fixed by 1 (Cursor Up/Down on a page switch
     the channel's insert).
  7. A plug-in window opened by the surface stayed open and blocked `audio bounce` as an alert. Now
     the alert check closes plug-in windows first.
- Public release (D17) postponed by the user (more features and testing first).
- Tests: see TEST.md "1.5 plug-ins". No crash (count 3).

### 2026-12-10: song-run fixes (branch `auto/song-run-fixes`)

Building "Concrete Proof" (boom-bap, 15 harness commands) found six bugs; all fixed with failing
unit tests first, then checked in Logic (LOGIC.md hazard 18): bounce dialog read before layout
(−1719 reported as an Accessibility denial; new `UIElementNotFoundError`), default bounce range
(now the whole song; `--logic-range` keeps Logic's), `--track` positions vs Logic numbers below a
kit (`sounds load`, `track select`, `midi import --track`, `song build`), off-screen track headers
(scrolled into view with a real wheel event), `project diff` pairing tracks by number (now an
alignment by name) and `project explain` swapping audio region names (decoded the `AuRg` id link),
and region readback after *Analyze Chords*. Tests: unit 558 passed; smoke 7/7; E2E placement,
bounce settings, sound load, regions, explain/diff, GUI classes passed; `-m c6_quick` 3/3 (10 min);
crash count 3 → 3.

### 2026-12-10: session 15, D0 banks implemented (scheduled run, branch `d0-banks`)

- `McuBridge.home()/step()/goto()/scan()`; `surface status/fader/set` take global strip numbers
  (1…total, then St Out and Master). Design as in LOGIC.md §6 "Banks".
- Two real-Logic findings while testing (both in LOGIC.md §6):
  - A touched fader writes `Volume` over two name cells, restored ~2.1 s after release. The first
    E2E read strips 1, 3, 5, 7 only. Fix: names first, levels in a second pass.
  - The last cell's level is right-aligned into cell 7 (`-10.9 dB` read as `0.9`), so a fader on
    slot 8 never converged. This was a latent bug in the 1-8 code too. Fix: `McuState.level(7)`
    reads the last level token from cell 7 on.
- `FakeLogic` (test_mcu.py) models offset, clamp, diff-only output, reconnect persistence, the
  `Volume` overlay and the right-aligned last cell. 10 new unit tests; unit tier **554 passed**.
- E2E `-m d0` 2/2 (3 min 21 s): 12 strips read on an all-`StdGrn` project (silent steps); track 10
  soloed and set to −6 dB over the surface; mix RMS −33.06 → −39.05 dBFS (−5.99 dB). Smoke 7/7 (2 min 30 s).
- Full suite not run (no shared GUI code changed). Merged with the song-run fixes; after the merge:
  unit tier and the d0 E2E re-run (see the PR).
- No crash (count 3). Logic left with no document.

### 2026-12-10: session 14, D0 banks (paused before code)

- Started D0 rest (banks beyond 8 strips). The user stopped the session after the measurements,
  before any code. Nothing is committed. LOGIC.md §6 "Banks" and this file were edited on main.
- Measured on 12.4 with a 10-track project (12 strips: tracks, `St Out`, `Master`):
  - Bank buttons move the view 8 strips, channel buttons move it 1.
  - The offset is clamped to 0…(total − 8).
  - **The offset persists across port reconnects.** This is a latent bug: today's `surface`
    strip 1-8 is relative to the last view. Every operation must home first.
  - Logic sends only diffs. A move between identical strips sends nothing (all `StdGrn`), but Logic
    still moved.
  - A 64-press bank-left burst homes reliably. Moves answer in ~25 ms.
  - Touch is surface-bound. The assignment digits show the mode (`PN`), not the bank.
- Design:
  1. Home with the bank-left burst.
  2. Step right with channel right.
  3. Count a step as moved if traffic arrived, or if all 8 visible strips display identically.
     The end view always holds `St Out` and `Master`, so an all-identical view is never the end.
  4. Strip numbers become global (1…total). `status` reads every strip.
- Probe scripts: `~/Documents/logic-harness-preserved/d0-bank-probes/` (probe.py-probe4.py).
- No crash (count 3). Logic was left with no document. The probe projects are in the session scratchpad only.

### 2026-12-10: session 13, D3 finished

**D3 Session Players + Chord Track ✅** (branch `auto/d3-chord-track`).
- The user had Claude assign ⌃⌥⇧⌘A = *Analyze Chords* and ⌃⌥⇧⌘Y = *Apply Region Chords to Chord
  Track* (computer use, Key Commands window via ⌥K, no document open; read back after a relaunch).
- **Built:** `track chords-fill N` (select track N's regions, Analyze, Apply; Apply resent every 3 s
  until the Chord Track reads back: sent 0.4 s after Analyze it did nothing in a fresh project) and
  `project chords` (readback from the Tracks time ruler's "Chords" group, LOGIC.md D3).
- **Measured:** Am F C G at bars 1-4 → Bass Player A, F, C, G; Keyboard Player has each root in its
  bar; Drummer exports on channel 1 as "Drummer - Pop Rock" with GM notes.
- **`audio verify` fixes** (failing tests first): held/pedalled notes count at each onset (Keyboard
  Player pitch match 0.096 → 0.804); drum hits within 30 ms group (hats 2 ms before a kick had no air;
  solo hats 0.47-0.86); "Drummer - …" tracks are drums.
- Tests: `-m d3` 3/3 (~3 min). Full real-Logic suite **604 passed in 55 min 44 s**. No Logic crash (count 3).

### 2026-12-10: session 12, autonomous run

**End-of-run report** (run ~00:45-04:30, 2026-12-10):
- **Finished:** C4 Logic oracle ✅ (A-major key rule measured, every rule ported with a failing test
  first, offline Logic-export regression, `midi pattern-region` / `midi pattern-diff`, `SWING_TOL`
  1.5).
- **Started / partial:** D6 🟡 (markers read back from Logic, build bars, hook rise 1.09-4.36 dB in
  all 10 genres; risers, reverse cymbals, filter sweeps open). D3 🟡 (`track session-player`;
  chord-following proof blocked on two key commands, see Decisions for the user).
- **Tests:** unit tier **533 passed** (5 s); full real-Logic suite **591 passed in 53 min 38 s**
  (after a Logic relaunch); smoke 7 passed (2 min 14 s).
- **Logic crashes: none** (count 3 before and after). `~/Music/Logic` matches the start snapshot.
- **Decisions waiting for you:** D3 Chord Track key commands (new); sound library repair and library
  drive speed (unchanged).
- **PRs:** #1 C4 oracle (merge `8ac2c94`), #2 D6 (merge `17a9253`), #3 D3 (merged at the end of the
  run; its merge SHA is in `git log` / `gh pr view 3`).
- **Parked:** cinematic's Dark Drone Bass `notes` check is flaky with identical MIDI (f0 share
  0.434 vs 0.202 against `OCTAVE_F0_MIN` 0.2); second pass: no new route this run.
- **Left uncommitted:** `dev/c4_oracle/*.log`, `dev/c4_oracle/oracle.logicx` (scratch, ignored).

**C4 Logic oracle ✅** (branch `auto/c4-oracle-port`).
- **A-major probe** (`dev/c4_oracle/exportsA/`, 7 patterns, `keyA.py`): a stored C major pattern
  moves **+9** (raw root difference; nearest/always-down −3 ruled out: Running Wild Bass, Turning
  Point Ostinato, Hope For Renewal exact at +9). A pattern with **no stored scale** acts as C major:
  snap to C major, then +9 (Back Again: every note = C-project note + 9). Scale Off / ScaleMode 3
  patterns do not move (Galloping Chordal Figures, In Constant Motion exact at 0). The old
  "estimate the key and move it" rule was wrong for Logic; the estimated key is now only reported
  (`key_moved: false`). Not measured: no-scale pattern in a minor project (assumed C major + degree map).
- **Port:** `dev/c4_oracle/port.diff` applied to `core/patterns.py`, plus the A-major rules and a fix
  (the one-cycle-past-the-end render counted probability drops past the end). 17 new/rewritten
  unit tests were red before the port, green after. Old tests rewritten to the measured rules
  (ping-pong 60 61 62 62 61 60, raw +7 for C → G, 808 Bass into G minor = G3, snap ties up, ...).
- **Offline regression:** `patterns.compare_with_export` + 14 Logic exports in
  `tests/fixtures/c4_oracle` (swing 68 %, SwingTiming 0, ties, repeats, reverse, ping-pong, key
  moves, A major). Over all 48 stored exports: 41 exact, 7 random-row patterns (expected).
- **Logic route in the CLI:** `core/stepseq.py`, `midi pattern-region NAME --track T --at BAR`
  (⌃⌥⇧⌘P + Pattern Browser, readback of the new region and the rows) and `midi pattern-diff`.
  E2E `TestPatternOracleE2E` (A major project, 3 regions at bars 1/5/9, one export): **3/3 exact**,
  63 s (marked `slow`).
- **SWING_TOL 3.0 → 1.5:** 8 real renders (Deep Dembow Beat 53/56/56/60/66/71 %, Lightly Swung
  58/64 %): |audio − MIDI| 0.06-0.75 points. New unit test: a 62 % render of 60 % MIDI fails.
- Tests: unit tier **517 passed** (4.7 s); `-m c4` E2E 2/2; smoke **7 passed in 2 min 48 s**. No
  crash (count **3**). `~/Music/Logic` unchanged.

**D6 sections and transitions 🟡** (branch `auto/d6-sections-transitions`).
- **Markers:** `build_midi(markers=...)` writes SMF marker events; measured: Logic 12.4 imports them
  as arrangement markers and its *Export > All MIDI Tracks* writes them back at the same beats.
  `song build` reads them back from that export (`report.markers`); 10/10 genres: Intro, Verse,
  Hook, Outro at bars 1/5/13/21.
- **Transitions:** the bar before a hook/chorus/drop is a snare build (8ths → 16ths, 40 → 124);
  outside lifts 0.8 velocity and the bass at half gate (never below half a beat); chord parts double
  their voicing an octave up in lifts; a half-beat cut before a drop.
- **Measured** (`analysis.section_energy` on the bounce, rise into the hook, must be ≥ 1 dB):
  velocity alone gave 0.5-1.2 dB (kits and basses hardly follow velocity: drum stem −21.73 → −21.55
  dB); a crash on the hook downbeat made verify's cymbal check inconclusive (always on a kick) and was
  dropped; half-gate bass broke techno's FM-bass pitch check (55 ms notes vs a 180 ms analysis window,
  fit 0.625) until the half-beat floor. Rises on the final code (all 10 genres): boom-bap 1.13,
  trap 1.09, reggaeton 1.28, pop 1.30, lo-fi 1.40, rock 1.51, house 1.66, techno 2.11, rnb 3.75,
  cinematic 4.36 dB. Section levels repeat to 0.01 dB between runs, so the thin boom-bap/trap
  margins are not noise, but a mix change could tip them.
- **Flaky (pre-existing, parked):** cinematic's "Dark Drone Bass" failed `notes` once with the
  same MIDI that passed before and after: the −24 fundamental's share of the 150 ms window was 0.434
  in one run and 0.202 in the other (`OCTAVE_F0_MIN` 0.2; a median of 16 notes just under it). The
  patch varies from run to run (drone modulation). Next: measure f0 share over the note's sustain
  (longer window) or the spread over ~5 renders before moving the threshold.
- **Open:** risers, reverse cymbals, filter sweeps (MIDI CC automation); a bigger lever for
  drum-dominated genres (e.g. a verse drum arrangement, or the loop level in the hook).
- Tests: unit **526 passed**; `-m c6` on the final code: 10/10 (boom-bap + trap run, the other 8
  run: 7 passed + cinematic's flaky bass, cinematic rerun passed); smoke 7 passed in 2 min 14 s. No crash
  (count **3**). `~/Music/Logic` unchanged.

**D3 Session Players 🟡** (branch `auto/d3-session-players`).
- **Probe:** *Track > New Session Player SI Track…* sheet decoded (unlabelled radio buttons 5/6/7 =
  Drummer/Bass/Keyboard Player; "Use Default Chord Progression for New Regions" checkbox; Create/
  Cancel by AX title). Session Player regions read back (`kind: session_player`; the help-text regex
  took one word). *Edit > Convert > To MIDI Region* works once the track is selected (the Session
  Player Editor takes key focus and hides *Convert*).
- **Measured:** empty Chord Track → the Bass Player plays the tonic (31 × A2); after filling the
  Chord Track by hand (context menu: Analyze Chords → Apply Region Chords to Chord Track; Logic
  detected Am F C G ×2 from the MIDI) a new Bass Player followed it: A, F, C, G per bar. The context
  menu is not in the AX tree and blocks AppleScript while open (hazard 17): Escape timed out; a real
  click on the empty Tracks area closed it. No crash.
- **Built:** `track session-player drummer|bass|keyboard [--default-chords] [--to-midi]`
  (`tracks.add_session_player`, `tracks.session_player_to_midi`). Two races found by the E2E and
  fixed: the sheet's buttons appear after the sheet; the Tracks window is briefly not found after
  Create (−1719, reported as an AX permission error), 2 of 7 runs failed before, 4/4 after.
- **Done-when not met:** the chord-following proof needs the Chord Track filled by the harness →
  Decisions for the user (key commands). Drummer and Keyboard Player not exercised in an E2E.
- Tests: unit **533 passed**; `-m d3` E2E 1 test (~51 s, bass + `audio verify` passed); full suite 591 passed.

**Resume here (recommended next)**: updated 2026-12-10 (session 15).
0. Keep checking DiagnosticReports for `Logic Pro*` before and after every GUI step (count is **3**).
1. D0 banks ✅ (session 15, branch `d0-banks`, uncommitted: commit + PR after the user's OK and a
   full-suite run). Still open: `surface status` with the screen locked (needs the user).
2. Onward through the Suggested order (1.3-1.5 mixing via D0, D2, D9, D11...). D6 open items
   (risers, reverse cymbals, filter sweeps) whenever convenient; C6 could use `track chords-fill`
   + Session Players as an alternative to its own bass/keys parts.
3. C4 leftovers (not blocking): no-scale pattern in a minor project; Logic's random-row and
   probability dice are not reproducible (by design).

**Previous resume list** (session 12): updated 2026-12-10 (session 12).
0. Keep checking DiagnosticReports for `Logic Pro*` before and after every GUI step (count is **3**).
1. **D3 rest** (Chord Track keys assigned 2026-12-10: ⌃⌥⇧⌘A = *Analyze Chords*, ⌃⌥⇧⌘Y = *Apply Region
   Chords to Chord Track*, group *Various Windows*): chord
   region → Analyze Chords → Apply to Chord Track → Bass/Keyboard Player → convert → per-bar root
   check; Drummer E2E. Meanwhile: D0 rest (banks), then 1.3-1.5 mixing. D6 open items (risers,
   sweeps) whenever convenient.
2. D0 rest: banks (0x2E/0x2F); `surface status` with the screen locked (needs the user).
3. Onward through the Suggested order (1.3-1.5 mixing via D0, D2, D9, D11...).
4. C4 leftovers (not blocking): no-scale pattern in a minor project; Logic's random-row and
   probability dice are not reproducible (by design).

**Previous resume list** (session 11): updated 2026-12-09 (session 11).
0. Keep checking DiagnosticReports for `Logic Pro*` before and after every GUI step (count is **3**).
   After any crash run `launch` first (clears the crash notice and project chooser). Session 11
   sent keystrokes only with a document open; a relaunch before the next full run is still wise.
1. **Finish the C4 Logic oracle** (session 11 entry above has the rules):
   a. Probe the project-key rule in an A-major project: export one C-major stored-scale pattern
      (e.g. *Midtown Summer 01*), one A-minor stored pattern (*Laid Back Soul Bass 02* or the one
      session 11 used) and one no-scale pattern; `dev/c4_oracle/diff3.py` takes the key via
      `compare(name, key="A major")`. Close the project unsaved afterwards.
   b. Port `dev/c4_oracle/port.diff` into `core/patterns.py` rule by rule, a failing test in
      `tests/test_patterns.py` first for each. Existing tests that encode the old rules will fail
      and must be rewritten to the measured rule: `test_tie_holds_through_disabled_steps`,
      `test_tie_into_enabled_step_is_legato`, `test_reverse_and_pingpong` (ping-pong now
      60 61 62 62 61 60), `test_stored_swing_and_override`/`test_swing_follows_row_grid` (swing grid
      is pattern-level from SwingTiming), `test_stored_key_transposes_nearest_way`,
      `test_key_estimated_when_scale_off`, `test_808_bass_into_g_minor`,
      `test_map_mode_and_snap_helpers` (tie resolves up). Check callers: `midi create --pattern
      --key`, `song build`, and run the C6 unit tests.
   c. Add a real-Logic E2E (`gui` marker, scratchpad `--basetemp`): new project, ⌃⌥⇧⌘P, load ~5
      patterns via the Pattern Browser, `midi export`, diff with `render_pattern` (move the
      Pattern Browser AX steps into a core helper, e.g. `patterns.load_in_logic`). Tighten
      `SWING_TOL`.
   d. Docs: LOGIC.md §3 Step Sequencer + oracle route, both SKILL.md copies, README, TEST.md,
      this log. Unit tier, smoke, then tell the user before the full suite; ask before commit.
1. ~~**Finish C6**~~ ✅ (full suite green 2026-12-09). Before any run after manual Logic work:
   quit and relaunch Logic (hazard 16). Still open (not blocking): Dembow's 30 s load timeout did not recur (reggaeton passed twice);
   bass patches Deep Groove Synth Bass, Agile Synth Bass, Cloud Bass unmeasured; Dark Glide/Acid
   Etched ambiguous. Library move to APFS: the internal disk is too small (bundle 93 GB, 54 GB
   free); a read-only disk-image speed test is the next step if the user wants it.
2. ~~C4 Logic oracle start~~ (session 11 measured it; finish = item 1 above). Old plan: (route (b): ⌃⌥⇧⌘P is assigned to *Create Pattern Region/Cell*, 2026-12-09;
   ready to start). Plan: select a track with no region, playhead to bar 1, press ⌃⌥⇧⌘P
   (fail if `project regions` shows no new pattern region: key not assigned); load a factory
   pattern into the region (probe: Library pane or the Step Sequencer's pattern browser, AX only);
   *Convert to MIDI Region* (probe for a key-command route the same way if it is menu-only);
   `midi export`; diff note times, lengths, velocities with `render_pattern`; repeat over a sample of
   the 233 patterns (all swing values, step rates, note-repeat/ratchet steps) and tighten
   `SWING_TOL` from the measured spread. Done when: ≥ 20 patterns diffed, every provisional rule
   confirmed or corrected by a failing test first.
3. D3 Session Players + Chord Track and D6 sections/transitions on top of C6.
4. D0 rest: `surface status` with the screen locked (needs the user), banks (0x2E/0x2F).

**Previous resume list** (session 9):
0. Keep checking DiagnosticReports for `Logic Pro*` before and after every GUI step (session 7 missed two).
1. **C4 Logic oracle** (parked above): pattern region → load factory pattern → *Convert to MIDI
   Region* → `midi export` → diff with `render_pattern`. `SWING_TOL` calibration: one real render
   measured 56.24 % for 55.83 % MIDI (0.4 points; tolerance 3 points stays until more renders).
2. **C6** brief → track (start from `genres show`, place parts with `midi import --at --track`,
   loops with `sounds place`; check each step with `project explain` / `project diff`) with D3 and D6. **1.3-1.5 mixing** can build on `core/mcu.py` (pan via V-Pots, plug-in pages,
   sends) instead of AX.
3. D0 rest: run `surface status` with the screen locked (needs the user), banks (0x2E/0x2F).
4. 0.7 rest: share one project in the other E2E classes; isolation.

**Decisions for the user**
- ~~**D3: key commands to fill the Chord Track**~~ **Done 2026-12-10, 09:45** (by Claude with computer use, at
  the user's request): ⌃⌥⇧⌘A → *Analyze Chords*, ⌃⌥⇧⌘Y → *Apply Region Chords to Chord Track* (group
  *Various Windows*; no default keys; Conflicts stayed 5). Opened with ⌥K, no document open, learned
  with *Learn by Key Label*, window closed; both keys read back after a quit and relaunch. Crash count 3.
  Original note: (2026-12-10). Logic 12.4 offers *Analyze Chords*
  and *Apply Region Chords to Chord Track* (and "Fill Chord Track from selected Regions") only in a
  region context menu, which AX cannot see and which blocks AppleScript while open (LOGIC.md
  hazard 17). Options: (a) **recommended:** assign two key commands, e.g. ⌃⌥⇧⌘A = *Analyze
  Chords*, ⌃⌥⇧⌘Y = *Apply Region Chords to Chord Track* (as you did for ⌃⌥⇧⌘P); the harness then
  selects the chord region, sends them, and a Bass Player follows the chords (measured by hand: A,
  F, C, G per bar); (b) let the harness drive the context menu by screen coordinates (fragile,
  breaks with window layout and blocks Logic if a click misses); (c) skip the Chord Track and keep
  the C6 bass. Quit and relaunch Logic after assigning (hazard 16).
- **Repair the Logic 12 sound library?** 1,711 of the 18,326 Alchemy samples in the 11.x folder are
  missing from `Logic Pro Library.bundle`; 117 patches are incomplete, and loading one blocks Logic for
  minutes. Options: (a) let Logic download the missing content (12.4: *Logic Pro > Sound Library…* opens the
  Sound Library Manager; menu names checked over AX without opening the menu); (b) leave it: the
  harness now refuses incomplete patches (`sounds load` without `--allow-incomplete`) and never
  leaves a track on Logic's channel default. Recommendation: (a), when convenient (it downloads
  several GB and needs the drive mounted); the run did not do it (no downloads allowed).
- ~~**C4 oracle route**~~ **decided 2026-12-09: (b)**, a custom key command. **Done 2026-12-09 20:03**
  (by Claude with computer use, at the user's request): **⌃⌥⇧⌘P → "Create Pattern Region/Cell"**
  (group *Main Window Tracks and Various Editors*; no default key; Conflicts stayed 5). The window
  was opened with ⌥K (no menu press), no document was open, and it was closed with no dialog left;
  `com.apple.logic10.plist` was rewritten at 20:03. The harness itself never edits key commands.
  Route (a), a local menu over AX, stays ruled out (hazard 1).
- The library drive is USB ExFAT; a catalogue build takes ~2.5 min instead of ~13 s. Moving the
  library to an APFS volume (or the internal disk) would speed up builds and patch loads. Your call.

### 2026-11-21: session 1 (pause point)

**Done**
- v1.0.0 harness built, installed (`python3 -m pip install -e .`), documented
  (`LOGIC.md`, `SKILL.md`, `README.md`, `TEST.md`).
- Music features added while making real tracks: `midi create --drums` (GM channel 10,
  named hits), `--track-program` per track, `--drum-kit` (repeatable, layered kits),
  close-before-open guard for Logic's "close current project?" dialog.
- Measured Logic patch/kit map (GM program → patch), including the finding that the
  808 / Tough Kit GM kits are **kick-only** (see `LOGIC.md`).
- **Phase 0.1 complete:** `audio verify|stems|analyze` with per-drum-piece and pitch checks;
  real-Logic E2E proves a kick-only kit fails and SoCal passes.
- Stem export (first half of 4.1) done as part of 0.1.
- Final full suite: **161 passed** (144 unit + 17 real-Logic E2E) in 4 min 25 s; no Logic crash
  since 19:25:59 (three crashes during development, all mitigated: see `LOGIC.md` §4).
- Songs made and verified: `~/Music/Logic/First Light.logicx`,
  `First Light (Full).logicx`, `Late Night Cipher.logicx` (+ WAV/MP3 in `Bounces/`).

### 2026-12-07: session 4 (C3)

**Done**
- **C3 Apple Loops in songs:** `sounds place LOOP --bar N [--track N] [--as-midi [--patch]
  [--transpose]]` (`core/loops.py`). Probe (scratch project, 70 BPM C major): imported Apple
  Loops follow the project tempo, are not transposed, and land on the selected track at the
  playhead's bar. MIDI loops: SMF from the CAF `midi` chunk (all 6,466 extract; loop-length
  window origin rule, SMPTE-meta stripping), anchored so Logic keeps leading rests, imported at
  the playhead bar, then a library patch (embedded name or category match).
- `audio import --track N --bar N` with region read-back (`bridge.logic_regions()`: Tracks-area
  AX layout items); `midi create --key` (key signature becomes the project key);
  `audio verify --key` + loop checks (region bar, onsets on the grid, chroma key share).
- Fixed: the Open/Import panel's second blind Return could be lost in big folders (import
  reported OK, nothing imported). Panels are now confirmed by AX-pressing their button
  (`LOGIC.md` hazard 10). Unit tests can no longer reach real Logic (`conftest.py` blocks
  `osascript`; before, two import tests silently drove Logic).
- Done criterion met (real-Logic E2E): "Cop Show Clav 04" (G minor, 90 BPM) on bar 5 of a
  G-minor 90 BPM song: region 5-7, onsets +3 ms (67 % found), key share 0.76 (best G minor);
  `--key "F# major"` control fails with exit 4. MIDI loop "Right Vibe Wah Clav 01" `--as-midi`:
  region 5-9, "Throaty Clavinet", −1 ms / 76 %, G-minor share 0.79 (best D minor 0.80, within the 0.08 margin).
- Full suite: **260 passed in 9 min 24 s (233 unit + 27 real-Logic/real-library E2E), `~/Music/Logic` unchanged, no Logic crash**.

### 2026-12-07: session 5 (1.6)

**Done**
- **1.6 Deterministic bounces:** `audio bounce OUT [--format wav|aiff|caf] [--bit-depth 8|16|24|32]
  [--sample-rate HZ] [--normalize off|on|overload-only] [--mp3] [--start BAR] [--end BAR]`. AX probe of the
  bounce dialog (`LOGIC.md` §3 "Bounce dialog"): destination rows with checkboxes, PCM pop-ups shown for the
  selected row, Normalize/Mode pop-ups, raw-position range sliders. Only differing controls are changed;
  the dialog is read back and cancelled on mismatch; the file header is checked (`audio inspect` now
  reports `header`, also for AIFF/CAF/32-bit float). Defaults: one PCM file, 24-bit, normalize off.
- **Found: Logic printed the metronome click into every bounce** (Control Bar Metronome Click on: about −0.9 dBFS
  per beat). Bounce now mutes it for the render and restores it (`LOGIC.md` hazard 12). Earlier song bounces
  in `~/Music/Logic/Bounces` very likely contain the click; re-bounce them if they matter.
- Dialog pop-ups open late and ignore presses while the previous menu closes (hazard 11): polled.
  Crash budget met: 20/20 real bounces cycling every pop-up, no crash report.
- Done criterion (real-Logic E2E): one `mix.wav`, 16-bit / 48 kHz, peak −21.86 dBFS = stem −21.87 dBFS;
  normalized control −0.10 dBFS.
- Full suite: **315 passed in 10 min 43 s (287 unit + 28 E2E), `~/Music/Logic` unchanged, no Logic crash**.

### 2026-12-08: session 6 (C4, offline part; the Mac was locked, so no GUI work)

**Done**
- **C4 decoding:** all 202 factory `.pattern` files parse and render (`core/patterns.py`; format table in
  `LOGIC.md` §3 "Step Sequencer patterns"). Pitch = Note + NoteTranspose + 12·OctaveTranspose with step → row
  fallback; rates are 32.32 fixed point at 960 PPQ, per sequence/row/step; rows loop independently.
- `midi create --pattern NAME… [--bars] [--swing] [--humanize MS] [--humanize-velocity] [--ghost-notes P]
  [--seed] [--probability seeded|all]`; `midi pattern NAME`; `midi progressions [--genre] [--key]`;
  Roman-numeral chords (`@i @VI @V7`, with `--key`); `midi inspect` reports `swing_16th`.
- Melodic patterns move into `--key`: nearest-way transposition plus major ↔ minor by scale degree.
  Source key = stored scale (78 patterns) or **Krumhansl–Schmuckler estimate** (57, e.g. "Back Again" =
  A major; it would otherwise have been treated as C).
- `audio verify` swing check for swung drum tracks (stem attacks, full band + >5 kHz, latency removed).
  The existing onset detector misses quiet hats under kick tails; the >5 kHz pass finds them.
- Unit run: **351 passed** (64 new). E2E `TestPatternE2E` written, not yet run.

**Open (needs the Mac unlocked)**
1. Run `TestPatternE2E` (the done criterion: export from Logic gives the same notes; the verify swing
   check passes on a real SoCal render). Calibrate `SWING_TOL` (3 points, provisional).
2. **Logic oracle for the provisional rules:** create a pattern region, load a factory pattern via the
   Library pane (same AX path as C2; `kBrowserItemURLKey` suggests patterns are Library items), *Convert
   to MIDI Region* (`Localizable.strings`: "Convert to MIDI Region", "Create Pattern Region"; find which
   menu holds them with `list_menu_items`, press items only, never open menus), `midi export`, diff with
   `render_pattern`. Settle the default velocity and gate, the tie rule, repeats, `NextStepMode`, scale
   snapping and `SwingTiming`; make it an E2E over ~5 patterns (drums with swing, 808 bass with ties and
   ratchets, a chord pattern, a reverse/ping-pong row).
3. Chord-rhythm patterns (apply a pattern's rhythm to a `--notes` progression) were left for C6.

**Resume here (recommended next)**: updated 2026-12-08 (end of session 6).

Also added **Phase D** (producer workflow and the "wow" layer, D0-D16) from a survey of Logic
11.2.2's own features and Apple's 11.0-13.0.1 release notes; "Suggested order" updated.

**Upgrade in progress (2026-12-08):** macOS updated 15.0.1 → 15.8.3; Logic 12 (the last version for
macOS 15; Logic 13.0.1 needs macOS 26.1) being downloaded as "last compatible version" after the
11.2.2 app was moved to the Trash. Backups of 11.2.2 (app, `~/Music/Logic`, `~/Music/Audio Music
Apps`, Logic preferences) are verified zips in `/Volumes/External/Backups/pre-logic-12/`. First job
next session: check the Logic version, run `doctor` and the full suite on Logic 12, fix what broke
(expect AX paths, menu strings, bounce dialog, Step Sequencer play modes), then continue below.
The C4 live proof was not run on 11.2.2, so it is now proved on 12.

Next, in order:
1. **Logic 12 regression run** (above), then the **C4 live proof** (open items 1-2 above).
2. **D0 control-surface probe** (Mackie Control over a virtual MIDI port: mixer readback/control
   without AX, maybe with the screen locked) and the **D1** upgrade decision (user's call).
3. **C5** genre profiles (can now cite patterns and `midi progressions`), **2.1 / D4 readback**,
   **C6 brief → track** with D3 and D6.
4. **0.2 / 0.3** key-command independence and play-state readback.

**Previous resume note** (2026-12-07, end of session 5).

Done so far: v1.0.0 harness, Phase 0.1 (`audio verify`), C1 (`sounds` catalogue: 277 kits,
3,066 patches, 4,237 kit pieces, 29,247 loops, 46 Session Player styles, 233 patterns,
42 templates, 9,076 presets), **C2** (`sounds load ITEM --track N`: any catalogue kit/patch onto
a track through the Library pane, all AX, ~10 s, confirmed by the pane's patch-name header and
`audio verify`), 0.9 (file-less `Untitled N.logicx` shells removed on close), locked-screen
detection (`ScreenLockedError`, `doctor.screen_locked`), **C3** (`sounds place LOOP --bar N`: Apple
Loops on bar N, audio or `--as-midi`, checked on the grid and in key by `audio verify`), **1.6**
(`audio bounce` with explicit, read-back settings; metronome muted for the render).
**Full suite: 315 passed in 10 min 43 s (287 unit + 28 real-Logic/real-library E2E), `~/Music/Logic` unchanged, no Logic crash**.

Next, in order:
1. **C4 / C5** patterns and genre profiles, then **2.1 project readback**, **C6 brief → track**
   (C6 can now place loops with `sounds place` and print with `audio bounce`).
2. **0.2 / 0.3** key-command independence and play-state readback.
3. **1.7 loudness** (`audio bounce` now gives unnormalized, click-free renders to measure).

**Known open items**
- GUI commands need the Mac unlocked and the Logic window on screen.
- E2E suite runs in the user's live Logic (opens/closes projects, posts real clicks, moves the
  mouse); isolate it (0.7) before running it routinely.
- `sounds load` without `--track` does not report which track it hit; C3 found the header's
  "Has Focus" radio marks the selected track, so this can now be read back. Same-name patches
  in one track type load the first Library row (warned).
- `sounds place --as-midi` cannot reproduce a MIDI loop's embedded channel strip (only 703 of
  6,466 name a library patch); it loads a category match. The audio default keeps the exact sound.
- Loops are placed only inside the project's current length (`goto` clamps): build the song first.
- `audio bounce` range is set in whole bars only; the MP3 encoder settings are reported by Logic's
  dialog but not set (the dialog's current MP3 settings are used with `--mp3`).
- Not a git repository yet: nothing is committed. (Superseded: see **Repository** at the top.)
